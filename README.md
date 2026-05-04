# 技術動画・ポッドキャスト日本語化パイプライン (PoC)

## セットアップ

```bash
make install
```

外部ツール:
- `yt-dlp`
- `ffmpeg` (pydub/mp3結合用)
- `sox` (qwen-ttsの一部処理で使用)
- LM Studio (OpenAI互換API有効化)

LM Studioモデル制御:
- `config.yaml` の `lm_studio.strict_model_control: true` で、要約/翻訳の各ステージ直前に対象モデルを明示ロードし、完了直後にアンロードします。
- 明示ロード/アンロードAPIが使えない環境は `strict_model_control: false` にすると自動ロード任せにフォールバックします。
- `lm_studio.strict_unload` はアンロードAPI失敗時に停止するかの設定です。`false`（推奨）なら警告のみで続行します。

翻訳前セグメント結合:
- `pipeline.merge_segments_before_translate: true` で、短すぎるSTT/VTTセグメントを隣接結合してから翻訳します。
- 句の途中切れで翻訳品質が悪化する場合に有効です（`merge_min_chars`, `merge_max_chars`, `merge_max_gap_sec` で調整）。

## 実行

```bash
make run SOURCE="https://www.youtube.com/watch?v=..."
```

オプション:
- `make run-skip-tts SOURCE="..."`
- `make run-skip-publish SOURCE="..."`
- `make run-resume-stage3 SEGMENTS_EN="output/metadata/<title>.segments.en.json" SKIP_TTS=1`
- `make run-resume-stage3b SEGMENTS_EN="output/metadata/<title>.segments.en.json" SKIP_TTS=1` (要約をスキップして翻訳から再開)
- `make run-tts-only SEGMENTS_JA="output/metadata/<title>.segments.ja.json"` (翻訳済みJSONから音声のみ生成)
- `make tts-smoke SEGMENTS_JA="output/metadata/<title>.segments.ja.json" SMOKE_COUNT=20` (少量チャンクでTTS疎通確認)
- `CONFIG=config.yaml` で設定ファイルを上書き可能

## 配信

1. ローカルHTTPサーバー起動

```bash
make serve PORT=8080
```

同時再生ページ:

```text
http://localhost:8080/player
```

- 元ソース: YouTube URL または `output/downloads/*.mp3`
- 日本語字幕: `output/subtitles/*.ja.srt`
- `Play Source` で元ソース再生、`Subtitle Offset` で字幕の微調整が可能

2. Cloudflare Tunnel起動

```bash
make cloudflare PORT=8080
```

3. `https://<tunnel>/feed.xml` をポッドキャストアプリで購読

## 生成物

- `output/subtitles/*.ja.srt`
- `output/audio/*.ja.mp3`
- `output/metadata/*.summary.ja.txt`
- `output/feed.xml`

## Flutter向けエクスポート

`output/` と並列の `episodes/` を生成します（Androidオフライン再生向け）。

```bash
make export-episodes OVERWRITE=1
```

生成構造:

```text
episodes/
└─ <episode-id>/
   ├─ video.mp4 (optional)
   ├─ audio.mp3
   ├─ subtitle.ja.srt
   └─ metadata.json
```

APKに同梱して最初から一覧表示したい場合:

```bash
make bundle-episodes
```

### ローカルWi-Fi転送（USB不要）

1. エクスポートとzip化:

```bash
make export-episodes OVERWRITE=1
make pack-episodes
```

2. PC側で配布サーバー起動:

```bash
make serve-pack PORT=8090
```

3. Androidアプリ側:
- `import zip URL` に `http://<PCのLAN_IP>:8090/episodes.zip`
- `Import` を実行

## 注意点

- `stages/tts.py` は `qwen3_tts` 互換モジュール、または公式 `qwen-tts`（import名: `qwen_tts`）を利用します。
- 公式パッケージを使う場合の例: `pip install -U qwen-tts`
- `tts.model` には実在するモデルID（例: `Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice`）を指定してください。
- `tts.batch_size` を上げると（例: 4）、複数文の一括生成で速度改善が期待できます。
- `--skip-tts` 時はMP3が作られないため、RSS publishも自動でスキップされます。
- `make` が無い環境では従来どおり `python3 -m venv` + `pip install` + `python3 pipeline.py ...` でも実行できます。
