from __future__ import annotations

import argparse
import http.server
import json
from html import escape
from pathlib import Path
from typing import Dict, List
from urllib.parse import urlparse


def _sorted_files(path: Path, pattern: str) -> List[str]:
    if not path.exists():
        return []
    return sorted([p.name for p in path.glob(pattern) if p.is_file()])


def _build_catalog(root: Path) -> Dict[str, object]:
    audio_dir = root / "audio"
    subtitles_dir = root / "subtitles"
    downloads_dir = root / "downloads"

    return {
        "audio": _sorted_files(audio_dir, "*.mp3"),
        "subtitles": _sorted_files(subtitles_dir, "*.srt"),
        "source_audio": _sorted_files(downloads_dir, "*.mp3"),
        "base_paths": {
            "audio": "/audio/",
            "subtitles": "/subtitles/",
            "source_audio": "/downloads/",
        },
    }


PLAYER_HTML = """<!doctype html>
<html lang="ja">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Bilingual Player</title>
  <style>
    :root {
      --bg: #f4f1eb;
      --card: #fffefb;
      --line: #d7cfc0;
      --text: #1f2a37;
      --muted: #617182;
      --accent: #116466;
      --accent-2: #f08a5d;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      color: var(--text);
      background:
        radial-gradient(1200px 400px at 10% -20%, #e9dfd0 20%, transparent 60%),
        radial-gradient(1200px 400px at 90% 120%, #d8e9e3 20%, transparent 60%),
        var(--bg);
      font-family: "Hiragino Kaku Gothic ProN", "Yu Gothic", "Meiryo", sans-serif;
    }
    .container {
      max-width: 1180px;
      margin: 18px auto;
      padding: 0 14px 24px;
    }
    .layout {
      display: grid;
      gap: 14px;
      grid-template-columns: 360px 1fr;
    }
    .card {
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 12px;
      box-shadow: 0 5px 18px rgba(0,0,0,0.06);
    }
    h1 {
      font-size: 20px;
      margin: 0 0 10px;
      letter-spacing: .02em;
    }
    h2 {
      font-size: 15px;
      margin: 0 0 8px;
    }
    .group { margin-bottom: 10px; }
    label {
      display: block;
      font-size: 12px;
      color: var(--muted);
      margin-bottom: 4px;
    }
    input, select, button {
      width: 100%;
      border-radius: 8px;
      border: 1px solid var(--line);
      padding: 8px 10px;
      font-size: 14px;
      background: #fff;
    }
    .row {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 8px;
    }
    button {
      cursor: pointer;
      border: none;
      color: #fff;
      background: linear-gradient(120deg, var(--accent), #1f7a8c);
    }
    button.secondary {
      background: linear-gradient(120deg, var(--accent-2), #f3a683);
      color: #212121;
    }
    .status {
      font-size: 12px;
      color: var(--muted);
      white-space: pre-wrap;
      min-height: 20px;
    }
    .viewer {
      display: grid;
      gap: 10px;
    }
    .youtube-wrap {
      position: relative;
      width: 100%;
      padding-top: 56.25%;
      border-radius: 12px;
      overflow: hidden;
      border: 1px solid var(--line);
      background: #111;
    }
    .youtube-wrap iframe {
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      border: 0;
    }
    .subbox {
      border: 1px solid var(--line);
      border-radius: 12px;
      min-height: 110px;
      padding: 12px;
      background: #fff;
    }
    .sub-current {
      font-size: 22px;
      line-height: 1.5;
      margin: 0;
    }
    .sub-next {
      margin-top: 8px;
      color: var(--muted);
      font-size: 15px;
      line-height: 1.4;
    }
    .audio-block audio {
      width: 100%;
      margin-bottom: 8px;
    }
    @media (max-width: 1000px) {
      .layout { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <div class="container">
    <h1>元コンテンツ + 日本語字幕プレイヤー</h1>
    <div class="layout">
      <div class="card">
        <div class="group">
          <h2>再生ソース</h2>
          <label for="sourceType">ソース種別</label>
          <select id="sourceType">
            <option value="youtube">YouTube URL</option>
            <option value="local">ローカルMP3 (output/downloads)</option>
          </select>
        </div>
        <div class="group" id="ytGroup">
          <label for="youtubeUrl">YouTube URL</label>
          <input id="youtubeUrl" type="text" placeholder="https://www.youtube.com/watch?v=..." />
        </div>
        <div class="group" id="localGroup" style="display:none">
          <label for="sourceAudio">元音声ファイル</label>
          <select id="sourceAudio"></select>
        </div>
        <div class="group">
          <h2>日本語字幕</h2>
          <label for="jaSubtitle">字幕ファイル (SRT)</label>
          <select id="jaSubtitle"></select>
        </div>
        <div class="group">
          <h2>同期調整</h2>
          <label for="subtitleOffsetMs">字幕オフセット (ms)</label>
          <input id="subtitleOffsetMs" type="number" value="0" step="100" />
        </div>
        <div class="row">
          <button id="btnLoad">読み込み</button>
          <button id="btnPlay" class="secondary">再生</button>
        </div>
        <div class="row" style="margin-top:8px;">
          <button id="btnPause">一時停止</button>
          <button id="btnReload" class="secondary">一覧を再読込</button>
        </div>
        <div class="group" style="margin-top:10px;">
          <div id="status" class="status"></div>
        </div>
      </div>
      <div class="viewer">
        <div id="youtubeWrap" class="youtube-wrap" style="display:none">
          <div id="ytPlayer"></div>
        </div>
        <div class="card audio-block" id="localAudioWrap" style="display:none">
          <h2>元音声</h2>
          <audio id="sourceAudioEl" controls preload="metadata"></audio>
        </div>
        <div class="subbox">
          <p id="subCurrent" class="sub-current">字幕を読み込むとここに表示されます</p>
          <div id="subNext" class="sub-next"></div>
        </div>
      </div>
    </div>
  </div>
  <script src="https://www.youtube.com/iframe_api"></script>
  <script>
    let catalog = null;
    let subtitleSegments = [];
    let lastActiveSegment = null;
    let ytPlayer = null;
    let ytReady = false;
    const SUBTITLE_HOLD_GAP_SEC = 0.9;

    const sourceType = document.getElementById("sourceType");
    const youtubeUrl = document.getElementById("youtubeUrl");
    const sourceAudioSel = document.getElementById("sourceAudio");
    const jaSubtitleSel = document.getElementById("jaSubtitle");
    const sourceAudioEl = document.getElementById("sourceAudioEl");
    const subtitleOffsetMs = document.getElementById("subtitleOffsetMs");
    const statusEl = document.getElementById("status");
    const subCurrent = document.getElementById("subCurrent");
    const subNext = document.getElementById("subNext");
    const ytGroup = document.getElementById("ytGroup");
    const localGroup = document.getElementById("localGroup");
    const youtubeWrap = document.getElementById("youtubeWrap");
    const localAudioWrap = document.getElementById("localAudioWrap");

    function setStatus(message) {
      statusEl.textContent = message;
    }

    function setOptions(selectEl, items) {
      selectEl.innerHTML = "";
      for (const item of items) {
        const opt = document.createElement("option");
        opt.value = item;
        opt.textContent = item;
        selectEl.appendChild(opt);
      }
    }

    async function loadCatalog() {
      const res = await fetch("/api/catalog");
      if (!res.ok) throw new Error("catalog load failed");
      catalog = await res.json();
      setOptions(jaSubtitleSel, catalog.subtitles || []);
      setOptions(sourceAudioSel, catalog.source_audio || []);
      setStatus("ファイル一覧を読み込みました");
    }

    function parseYouTubeId(url) {
      try {
        const u = new URL(url);
        if (u.hostname.includes("youtu.be")) {
          return u.pathname.replace("/", "").trim();
        }
        return u.searchParams.get("v");
      } catch (_err) {
        return null;
      }
    }

    window.onYouTubeIframeAPIReady = function () {
      ytReady = true;
    };

    function ensureYouTubePlayer(videoId) {
      return new Promise((resolve, reject) => {
        let wait = 0;
        const iv = setInterval(() => {
          wait += 100;
          if (!ytReady || !window.YT || !window.YT.Player) {
            if (wait > 10000) {
              clearInterval(iv);
              reject(new Error("YouTube API init timeout"));
            }
            return;
          }
          clearInterval(iv);
          if (ytPlayer) {
            ytPlayer.loadVideoById(videoId);
            resolve();
            return;
          }
          ytPlayer = new YT.Player("ytPlayer", {
            videoId: videoId,
            playerVars: { rel: 0, modestbranding: 1 },
            events: { onReady: () => resolve() },
          });
        }, 100);
      });
    }

    async function loadSubtitles() {
      subtitleSegments = [];
      const name = jaSubtitleSel.value;
      if (!name) {
        subCurrent.textContent = "字幕ファイルが選択されていません";
        subNext.textContent = "";
        return;
      }
      const res = await fetch("/subtitles/" + encodeURIComponent(name));
      const txt = await res.text();
      const lines = txt.split(/\\r?\\n/);
      let i = 0;
      while (i < lines.length) {
        const idx = lines[i].trim();
        if (!idx) { i += 1; continue; }
        if (!/^\\d+$/.test(idx)) { i += 1; continue; }
        const timing = (lines[i + 1] || "").trim();
        const match = timing.match(/(\\d\\d):(\\d\\d):(\\d\\d),(\\d\\d\\d)\\s+-->\\s+(\\d\\d):(\\d\\d):(\\d\\d),(\\d\\d\\d)/);
        if (!match) { i += 1; continue; }
        const start = (Number(match[1])*3600)+(Number(match[2])*60)+Number(match[3])+(Number(match[4])/1000);
        const end = (Number(match[5])*3600)+(Number(match[6])*60)+Number(match[7])+(Number(match[8])/1000);
        let j = i + 2;
        const textLines = [];
        while (j < lines.length && lines[j].trim() !== "") {
          textLines.push(lines[j]);
          j += 1;
        }
        subtitleSegments.push({ start, end, text: textLines.join("\\n") });
        i = j + 1;
      }
      setStatus(`字幕を読み込みました: ${subtitleSegments.length}件`);
    }

    function currentSourceTime() {
      if (sourceType.value === "youtube") {
        if (!ytPlayer || !ytPlayer.getCurrentTime) return 0;
        return Number(ytPlayer.getCurrentTime()) || 0;
      }
      return sourceAudioEl.currentTime || 0;
    }

    function subtitleClockTime() {
      const t = currentSourceTime();
      const offset = Number(subtitleOffsetMs.value || 0) / 1000;
      return Math.max(0, t + offset);
    }

    function renderSubtitle() {
      if (!subtitleSegments.length) return;
      const t = subtitleClockTime();
      let active = null;
      let next = null;
      for (let i = 0; i < subtitleSegments.length; i++) {
        const seg = subtitleSegments[i];
        if (t >= seg.start && t <= seg.end) {
          active = seg;
          next = subtitleSegments[i + 1] || null;
          break;
        }
        if (t < seg.start) {
          next = seg;
          break;
        }
      }
      // Keep previous subtitle briefly to hide tiny timing gaps between segments.
      if (!active && lastActiveSegment) {
        const inHoldWindow = t > lastActiveSegment.end && t <= (lastActiveSegment.end + SUBTITLE_HOLD_GAP_SEC);
        if (inHoldWindow) {
          active = lastActiveSegment;
        }
      }
      if (active) {
        lastActiveSegment = active;
      } else if (!next || t < (next.start - SUBTITLE_HOLD_GAP_SEC)) {
        lastActiveSegment = null;
      }
      subCurrent.textContent = active ? active.text : "（字幕なし）";
      subNext.textContent = next ? ("次: " + next.text) : "";
    }

    function toggleSourceInput() {
      const youtube = sourceType.value === "youtube";
      ytGroup.style.display = youtube ? "" : "none";
      localGroup.style.display = youtube ? "none" : "";
      youtubeWrap.style.display = youtube ? "" : "none";
      localAudioWrap.style.display = youtube ? "none" : "";
    }

    async function loadMedia() {
      toggleSourceInput();
      await loadSubtitles();
      if (sourceType.value === "youtube") {
        const id = parseYouTubeId(youtubeUrl.value.trim());
        if (!id) throw new Error("YouTube URLが不正です");
        await ensureYouTubePlayer(id);
      } else {
        const src = sourceAudioSel.value;
        if (!src) throw new Error("元音声ファイルが未選択です");
        sourceAudioEl.src = "/downloads/" + encodeURIComponent(src);
      }
      setStatus("メディアを読み込みました");
    }

    async function playBoth() {
      if (sourceType.value === "youtube") {
        if (ytPlayer && ytPlayer.playVideo) ytPlayer.playVideo();
      } else {
        await sourceAudioEl.play();
      }
    }

    function pauseBoth() {
      if (sourceType.value === "youtube") {
        if (ytPlayer && ytPlayer.pauseVideo) ytPlayer.pauseVideo();
      } else {
        sourceAudioEl.pause();
      }
    }

    document.getElementById("btnLoad").addEventListener("click", async () => {
      try {
        await loadMedia();
      } catch (err) {
        setStatus(String(err));
      }
    });
    document.getElementById("btnPlay").addEventListener("click", async () => {
      try {
        await playBoth();
      } catch (err) {
        setStatus("再生に失敗しました: " + String(err));
      }
    });
    document.getElementById("btnPause").addEventListener("click", pauseBoth);
    document.getElementById("btnReload").addEventListener("click", async () => {
      try {
        await loadCatalog();
      } catch (err) {
        setStatus(String(err));
      }
    });
    sourceType.addEventListener("change", toggleSourceInput);

    (async function boot() {
      try {
        toggleSourceInput();
        await loadCatalog();
      } catch (err) {
        setStatus(String(err));
      }
      setInterval(renderSubtitle, 100);
    })();
  </script>
</body>
</html>
"""


class OutputHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, directory: str, **kwargs) -> None:
        self._root = Path(directory).resolve()
        super().__init__(*args, directory=directory, **kwargs)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in {"/player", "/player.html"}:
            self._send_player()
            return
        if parsed.path == "/api/catalog":
            self._send_catalog()
            return
        super().do_GET()

    def _send_catalog(self) -> None:
        payload = _build_catalog(self._root)
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_player(self) -> None:
        body = PLAYER_HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def list_directory(self, path: str):  # type: ignore[override]
        if Path(path).resolve() == self._root:
            html = (
                "<!doctype html><html><head><meta charset='utf-8'><title>Output</title></head>"
                "<body style='font-family:sans-serif;padding:20px;'>"
                "<h2>出力サーバー</h2>"
                "<ul>"
                "<li><a href='/player'>/player</a> (字幕プレイヤー)</li>"
                "<li><a href='/api/catalog'>/api/catalog</a></li>"
                "<li><a href='/audio/'>/audio/</a></li>"
                "<li><a href='/subtitles/'>/subtitles/</a></li>"
                "<li><a href='/downloads/'>/downloads/</a></li>"
                "<li><a href='/feed.xml'>/feed.xml</a></li>"
                "</ul>"
                f"<p>Root: {escape(str(self._root))}</p>"
                "</body></html>"
            )
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return None
        return super().list_directory(path)


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve output directory for RSS podcast access")
    parser.add_argument("--dir", default="./output", help="Directory to serve")
    parser.add_argument("--port", type=int, default=8080, help="Port")
    args = parser.parse_args()

    root = Path(args.dir).resolve()
    root.mkdir(parents=True, exist_ok=True)

    def handler(*h_args, **h_kwargs):
        return OutputHandler(*h_args, directory=str(root), **h_kwargs)

    server = http.server.ThreadingHTTPServer(("0.0.0.0", args.port), handler)
    print(f"Serving {root} on http://0.0.0.0:{args.port}")
    print(f"Dual player: http://localhost:{args.port}/player")
    server.serve_forever()


if __name__ == "__main__":
    main()
