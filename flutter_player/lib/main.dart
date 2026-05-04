import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:archive/archive.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:just_audio/just_audio.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:video_player/video_player.dart';
import 'package:wakelock_plus/wakelock_plus.dart';

void main() {
  runApp(const EpisodePlayerApp());
}

class EpisodePlayerApp extends StatelessWidget {
  const EpisodePlayerApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Episode Player',
      theme: ThemeData.dark(useMaterial3: true),
      home: const EpisodeListPage(),
    );
  }
}

class AppPrefs {
  static const serverBaseKey = 'episode_server_base_url';
  static const defaultServerBase = 'http://192.168.11.32:8090';

  static Future<String> serverBase() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(serverBaseKey) ?? defaultServerBase;
  }

  static Future<void> setServerBase(String value) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(serverBaseKey, value.trim());
  }
}

class EpisodeListPage extends StatefulWidget {
  const EpisodeListPage({super.key});

  @override
  State<EpisodeListPage> createState() => _EpisodeListPageState();
}

class _EpisodeListPageState extends State<EpisodeListPage> {
  List<String> _episodeRoots = [];
  List<EpisodeEntry> _episodes = [];
  bool _loading = false;
  String _status = '';

  @override
  void initState() {
    super.initState();
    _init();
  }

  Future<void> _init() async {
    _episodeRoots = await _buildEpisodeRoots();
    await _scanEpisodes();
  }

  Future<List<String>> _buildEpisodeRoots() async {
    final roots = <String>[];
    final appDir = await getApplicationDocumentsDirectory();
    roots.add(p.normalize(p.join(appDir.path, 'episodes')));
    final extDir = await getExternalStorageDirectory();
    if (extDir != null) {
      roots.add(p.normalize(p.join(extDir.path, 'episodes')));
    }
    return roots.toSet().toList();
  }

  Future<void> _scanEpisodes() async {
    setState(() {
      _loading = true;
      _status = '';
    });
    try {
      final out = <EpisodeEntry>[];
      for (final rootPath in _episodeRoots) {
        final root = Directory(rootPath);
        if (!await root.exists()) continue;
        List<Directory> children;
        try {
          children = await root.list().where((e) => e is Directory).cast<Directory>().toList();
        } catch (_) {
          continue;
        }
        children.sort((a, b) => a.path.compareTo(b.path));

        for (final d in children) {
          final audio = File(p.join(d.path, 'audio.mp3'));
          final video = File(p.join(d.path, 'video.mp4'));
          final srt = File(p.join(d.path, 'subtitle.ja.srt'));
          final meta = File(p.join(d.path, 'metadata.json'));
          if (!await audio.exists() || !await srt.exists()) continue;

          EpisodeMeta metadata;
          if (await meta.exists()) {
            final raw = jsonDecode(await meta.readAsString()) as Map<String, dynamic>;
            metadata = EpisodeMeta.fromJson(raw);
          } else {
            metadata = EpisodeMeta(
              id: p.basename(d.path),
              title: p.basename(d.path),
              sourceType: 'unknown',
              sourceUrl: '',
              published: '',
              channel: '',
              description: '',
              durationSec: null,
            );
          }

          out.add(
            EpisodeEntry(
              dir: d,
              audio: audio,
              video: await video.exists() ? video : null,
              srt: srt,
              metadata: metadata,
            ),
          );
        }
      }

      setState(() {
        _episodes = out;
        _status = out.isEmpty ? 'エピソードがありません。メニューから追加してください。' : '${out.length}件のエピソード';
      });
    } catch (e) {
      setState(() {
        _episodes = [];
        _status = 'scan failed: $e';
      });
    } finally {
      setState(() {
        _loading = false;
      });
    }
  }

  Future<void> _openInstallPage() async {
    await Navigator.of(context).push(
      MaterialPageRoute(builder: (_) => const EpisodeInstallPage()),
    );
    await _scanEpisodes();
  }

  Future<void> _openSettingsPage() async {
    await Navigator.of(context).push(
      MaterialPageRoute(builder: (_) => const SettingsPage()),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('エピソード一覧'),
        actions: [
          PopupMenuButton<String>(
            onSelected: (v) async {
              if (v == 'install') {
                await _openInstallPage();
              } else if (v == 'settings') {
                await _openSettingsPage();
              } else if (v == 'reload') {
                await _scanEpisodes();
              }
            },
            itemBuilder: (context) => const [
              PopupMenuItem(value: 'install', child: Text('エピソード追加')),
              PopupMenuItem(value: 'settings', child: Text('設定')),
              PopupMenuItem(value: 'reload', child: Text('再読み込み')),
            ],
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _scanEpisodes,
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
              child: Row(
                children: [
                  if (_loading) const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                  if (_loading) const SizedBox(width: 8),
                  Expanded(child: Text(_status, style: const TextStyle(color: Colors.white70))),
                ],
              ),
            ),
            Expanded(
              child: ListView.separated(
                physics: const AlwaysScrollableScrollPhysics(),
                itemCount: _episodes.length,
                separatorBuilder: (_, __) => const SizedBox(height: 8),
                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                itemBuilder: (context, index) {
                  final ep = _episodes[index];
                  return Card(
                    child: ListTile(
                      title: Text(ep.metadata.title),
                      subtitle: Text('${ep.metadata.channel}  ${ep.metadata.published}'.trim()),
                      onTap: () {
                        Navigator.of(context).push(
                          MaterialPageRoute(builder: (_) => EpisodePlayerPage(entry: ep)),
                        );
                      },
                    ),
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class SettingsPage extends StatefulWidget {
  const SettingsPage({super.key});

  @override
  State<SettingsPage> createState() => _SettingsPageState();
}

class _SettingsPageState extends State<SettingsPage> {
  final TextEditingController _serverController = TextEditingController();
  String _status = '';
  bool _checking = false;

  @override
  void initState() {
    super.initState();
    _init();
  }

  @override
  void dispose() {
    _serverController.dispose();
    super.dispose();
  }

  Future<void> _init() async {
    final server = await AppPrefs.serverBase();
    setState(() {
      _serverController.text = server;
    });
  }

  Future<void> _save() async {
    final base = _serverController.text.trim();
    if (base.isEmpty) {
      setState(() {
        _status = 'URLを入力してください';
      });
      return;
    }
    await AppPrefs.setServerBase(base);
    setState(() {
      _status = '保存しました';
    });
  }

  Future<void> _testConnection() async {
    final base = _serverController.text.trim();
    if (base.isEmpty) return;
    setState(() {
      _checking = true;
      _status = '接続確認中...';
    });
    try {
      final ok = await _isServerAvailable(base);
      setState(() {
        _status = ok ? '接続OK' : '接続不可';
      });
    } catch (e) {
      setState(() {
        _status = '接続不可: $e';
      });
    } finally {
      setState(() {
        _checking = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('設定')),
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            TextField(
              controller: _serverController,
              decoration: const InputDecoration(
                labelText: '配布サーバーURL',
                hintText: 'http://192.168.11.32:8090',
              ),
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                FilledButton(onPressed: _save, child: const Text('保存')),
                const SizedBox(width: 8),
                OutlinedButton(
                  onPressed: _checking ? null : _testConnection,
                  child: const Text('接続確認'),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Text(_status, style: const TextStyle(color: Colors.white70)),
          ],
        ),
      ),
    );
  }
}

class EpisodeInstallPage extends StatefulWidget {
  const EpisodeInstallPage({super.key});

  @override
  State<EpisodeInstallPage> createState() => _EpisodeInstallPageState();
}

class _EpisodeInstallPageState extends State<EpisodeInstallPage> {
  String _serverBase = AppPrefs.defaultServerBase;
  bool _checking = false;
  bool _serverAvailable = false;
  bool _installing = false;
  String _status = '';

  @override
  void initState() {
    super.initState();
    _init();
  }

  Future<void> _init() async {
    _serverBase = await AppPrefs.serverBase();
    await _checkServer();
  }

  Future<void> _checkServer() async {
    setState(() {
      _checking = true;
      _status = '接続確認中...';
    });
    final ok = await _isServerAvailable(_serverBase);
    setState(() {
      _checking = false;
      _serverAvailable = ok;
      _status = ok ? '接続OK' : 'サーバーに接続できません';
    });
  }

  Future<void> _install() async {
    if (_installing) return;
    setState(() {
      _installing = true;
      _status = 'episodes.zip をダウンロード中...';
    });
    final base = _serverBase.trim().replaceAll(RegExp(r'/+$'), '');
    try {
      final uri = Uri.parse('$base/episodes.zip');
      final zipBytes = await _downloadBytes(uri);
      await _extractEpisodesZip(zipBytes);
      setState(() {
        _status = 'インストール完了';
      });
    } catch (e) {
      setState(() {
        _status = 'インストール失敗: $e';
      });
    } finally {
      setState(() {
        _installing = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('エピソード追加')),
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('取得先: $_serverBase', style: const TextStyle(color: Colors.white70)),
            const SizedBox(height: 8),
            Row(
              children: [
                OutlinedButton(
                  onPressed: _checking ? null : _checkServer,
                  child: const Text('接続確認'),
                ),
                const SizedBox(width: 8),
                FilledButton(
                  onPressed: _installing ? null : _install,
                  child: Text(_installing ? 'インストール中...' : 'インストール'),
                ),
                const SizedBox(width: 8),
                Icon(
                  _serverAvailable ? Icons.cloud_done : Icons.cloud_off,
                  color: _serverAvailable ? Colors.greenAccent : Colors.white38,
                ),
              ],
            ),
            const SizedBox(height: 12),
            Text(_status, style: const TextStyle(color: Colors.white70)),
            const SizedBox(height: 12),
            const Text('※ 取得先URLの変更は「設定」画面で行ってください。', style: TextStyle(color: Colors.white54)),
          ],
        ),
      ),
    );
  }
}

Future<bool> _isServerAvailable(String baseUrl) async {
  final base = baseUrl.trim().replaceAll(RegExp(r'/+$'), '');
  if (base.isEmpty) return false;
  try {
    final uri = Uri.parse('$base/episodes.zip');
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 8);
    try {
      final headReq = await client.openUrl('HEAD', uri).timeout(const Duration(seconds: 10));
      final headResp = await headReq.close().timeout(const Duration(seconds: 10));
      if (headResp.statusCode >= 200 && headResp.statusCode < 300) {
        return true;
      }
      if (headResp.statusCode != 405 && headResp.statusCode != 501) {
        return false;
      }
    } finally {
      client.close(force: true);
    }

    // Some servers do not support HEAD correctly. Fallback to lightweight GET.
    final getClient = HttpClient()..connectionTimeout = const Duration(seconds: 8);
    try {
      final getReq = await getClient.getUrl(uri).timeout(const Duration(seconds: 10));
      getReq.headers.set(HttpHeaders.rangeHeader, 'bytes=0-0');
      final getResp = await getReq.close().timeout(const Duration(seconds: 10));
      return getResp.statusCode >= 200 && getResp.statusCode < 300;
    } finally {
      getClient.close(force: true);
    }
  } catch (_) {
    return false;
  }
}

Future<Uint8List> _downloadBytes(Uri uri) async {
  final client = HttpClient()..connectionTimeout = const Duration(seconds: 8);
  try {
    final req = await client.getUrl(uri).timeout(const Duration(seconds: 10));
    final resp = await req.close().timeout(const Duration(minutes: 3));
    if (resp.statusCode < 200 || resp.statusCode >= 300) {
      throw Exception('HTTP ${resp.statusCode}');
    }
    final chunks = <int>[];
    await for (final chunk in resp) {
      chunks.addAll(chunk);
    }
    return Uint8List.fromList(chunks);
  } finally {
    client.close(force: true);
  }
}

Future<void> _extractEpisodesZip(Uint8List zipBytes) async {
  final appDir = await getApplicationDocumentsDirectory();
  final targetRoot = Directory(p.join(appDir.path, 'episodes'));
  await targetRoot.create(recursive: true);

  final archive = ZipDecoder().decodeBytes(zipBytes, verify: true);
  for (final entry in archive.files) {
    final rawName = entry.name.replaceAll('\\', '/');
    final trimmed = rawName.replaceFirst(RegExp(r'^\./'), '');
    if (trimmed.isEmpty || (entry.isFile == false && trimmed.endsWith('/'))) continue;

    var rel = trimmed;
    if (rel.startsWith('episodes/')) {
      rel = rel.substring('episodes/'.length);
    }
    rel = p.normalize(rel);
    if (rel.startsWith('..') || p.isAbsolute(rel) || rel.isEmpty) {
      continue;
    }

    final outPath = p.join(targetRoot.path, rel);
    if (entry.isFile) {
      final outFile = File(outPath);
      await outFile.parent.create(recursive: true);
      await outFile.writeAsBytes(entry.content as List<int>, flush: true);
    } else {
      await Directory(outPath).create(recursive: true);
    }
  }
}

class EpisodePlayerPage extends StatefulWidget {
  const EpisodePlayerPage({super.key, required this.entry});
  final EpisodeEntry entry;

  @override
  State<EpisodePlayerPage> createState() => _EpisodePlayerPageState();
}

class _EpisodePlayerPageState extends State<EpisodePlayerPage> {
  static const Duration _seekStep = Duration(seconds: 10);
  static const Duration _controlsHideDelay = Duration(seconds: 3);
  static const List<double> _speedOptions = [0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0];

  late final AudioPlayer _player;
  VideoPlayerController? _videoController;
  Timer? _ticker;
  Timer? _controlsTimer;
  List<SubtitleSegment> _segments = [];
  SubtitleSegment? _current;
  SubtitleSegment? _next;
  double _offsetSec = 0.0;
  StreamSubscription<Duration?>? _durSub;
  Duration _position = Duration.zero;
  Duration _duration = Duration.zero;
  String _status = 'loading...';
  bool _useVideo = false;
  double _playbackSpeed = 1.0;
  bool _controlsVisible = true;
  bool _forcedLandscape = false;
  bool _speedMenuOpen = false;

  String get _stateKey => 'playback_state_${widget.entry.metadata.id}';

  @override
  void initState() {
    super.initState();
    _player = AudioPlayer();
    _init();
  }

  @override
  void dispose() {
    _durSub?.cancel();
    _ticker?.cancel();
    _controlsTimer?.cancel();
    _videoController?.dispose();
    _player.dispose();
    WakelockPlus.disable();
    SystemChrome.setPreferredOrientations(DeviceOrientation.values);
    super.dispose();
  }

  Future<void> _init() async {
    try {
      _segments = parseSrt(await widget.entry.srt.readAsString());
      final prefs = await SharedPreferences.getInstance();
      final state = prefs.getString(_stateKey);
      Duration start = Duration.zero;
      if (state != null) {
        final data = jsonDecode(state) as Map<String, dynamic>;
        _offsetSec = (data['offset_sec'] as num?)?.toDouble() ?? 0.0;
        _playbackSpeed = (data['playback_speed'] as num?)?.toDouble() ?? 1.0;
        final posMs = (data['position_ms'] as num?)?.toInt() ?? 0;
        start = Duration(milliseconds: posMs);
      }

      if (widget.entry.video != null) {
        _useVideo = true;
        _videoController = VideoPlayerController.file(widget.entry.video!);
        await _videoController!.initialize();
        await _videoController!.seekTo(start);
        await _videoController!.setPlaybackSpeed(_playbackSpeed);
        _duration = _videoController!.value.duration;
      } else {
        _useVideo = false;
        await _player.setFilePath(widget.entry.audio.path);
        await _player.seek(start);
        await _player.setSpeed(_playbackSpeed);
        _duration = _player.duration ?? Duration.zero;
        _durSub = _player.durationStream.listen((d) {
          if (d != null) setState(() => _duration = d);
        });
      }
      _listenPosition();
      setState(() {
        _status = 'ready';
      });
    } catch (e) {
      setState(() {
        _status = 'init failed: $e';
      });
    }
  }

  void _listenPosition() {
    _ticker?.cancel();
    _ticker = Timer.periodic(const Duration(milliseconds: 120), (_) {
      final pos = _useVideo ? (_videoController?.value.position ?? Duration.zero) : _player.position;
      final dur = _useVideo ? (_videoController?.value.duration ?? Duration.zero) : (_player.duration ?? Duration.zero);
      final t = pos.inMilliseconds / 1000.0 + _offsetSec;
      SubtitleSegment? active;
      SubtitleSegment? next;

      for (var i = 0; i < _segments.length; i++) {
        final s = _segments[i];
        if (t >= s.start && t <= s.end) {
          active = s;
          if (i + 1 < _segments.length) next = _segments[i + 1];
          break;
        }
        if (t < s.start) {
          next = s;
          break;
        }
      }

      setState(() {
        _position = pos;
        _duration = dur;
        _current = active;
        _next = next;
      });
    });
  }

  Future<void> _savePlaybackState() async {
    final prefs = await SharedPreferences.getInstance();
    final payload = {
      'position_ms': _position.inMilliseconds,
      'offset_sec': _offsetSec,
      'playback_speed': _playbackSpeed,
    };
    await prefs.setString(_stateKey, jsonEncode(payload));
  }

  Future<void> _play() async {
    if (_useVideo) {
      await _videoController?.play();
    } else {
      await _player.play();
    }
    _showControlsTemporarily();
    await _syncWakeLock();
    if (mounted) setState(() {});
  }

  Future<void> _pause() async {
    if (_useVideo) {
      await _videoController?.pause();
    } else {
      await _player.pause();
    }
    _controlsTimer?.cancel();
    await _syncWakeLock();
    if (!mounted) return;
    setState(() {
      _controlsVisible = true;
    });
  }

  Future<void> _seek(Duration target, {bool keepControls = false}) async {
    final clamped = _clampPosition(target);
    if (_useVideo) {
      await _videoController?.seekTo(clamped);
    } else {
      await _player.seek(clamped);
    }
    if (!keepControls) {
      _showControlsTemporarily();
    }
  }

  Future<void> _seekRelative(Duration delta) async {
    await _seek(_position + delta, keepControls: true);
  }

  Future<void> _setPlaybackSpeed(double speed) async {
    if (_useVideo) {
      await _videoController?.setPlaybackSpeed(speed);
    } else {
      await _player.setSpeed(speed);
    }
    if (!mounted) return;
    setState(() {
      _playbackSpeed = speed;
      _speedMenuOpen = false;
    });
    _showControlsTemporarily();
  }

  void _toggleSpeedMenu() {
    _controlsTimer?.cancel();
    if (!mounted) return;
    setState(() {
      _controlsVisible = true;
      _speedMenuOpen = !_speedMenuOpen;
    });
    if (!_speedMenuOpen && _isPlaying) {
      _showControlsTemporarily();
    }
  }

  Future<void> _syncWakeLock() async {
    if (_isPlaying) {
      await WakelockPlus.enable();
    } else {
      await WakelockPlus.disable();
    }
  }

  void _showControlsTemporarily() {
    _controlsTimer?.cancel();
    if (!mounted) return;
    setState(() {
      _controlsVisible = true;
    });
    if (_isPlaying && !_speedMenuOpen) {
      _controlsTimer = Timer(_controlsHideDelay, () {
        if (!mounted || !_isPlaying || _speedMenuOpen) return;
        setState(() {
          _controlsVisible = false;
        });
      });
    }
  }

  void _handleSurfaceTap() {
    _controlsTimer?.cancel();
    if (!mounted) return;
    if (_speedMenuOpen) {
      setState(() {
        _speedMenuOpen = false;
      });
      if (_isPlaying) {
        _showControlsTemporarily();
      }
      return;
    }
    if (_controlsVisible) {
      setState(() {
        _controlsVisible = false;
        _speedMenuOpen = false;
      });
      return;
    }
    _showControlsTemporarily();
  }

  void _handleShowControlsTap() {
    if (_controlsVisible) return;
    _showControlsTemporarily();
  }

  Duration _clampPosition(Duration target) {
    if (target < Duration.zero) return Duration.zero;
    if (_duration > Duration.zero && target > _duration) return _duration;
    return target;
  }

  String _formatSpeed(double speed) {
    if (speed == speed.roundToDouble()) {
      return '${speed.toStringAsFixed(0)}x';
    }
    return '${speed.toStringAsFixed(2).replaceFirst(RegExp(r'0+$'), '').replaceFirst(RegExp(r'\.$'), '')}x';
  }

  bool get _isPlaying {
    if (_useVideo) return _videoController?.value.isPlaying ?? false;
    return _player.playing;
  }

  Future<void> _toggleOrientation() async {
    _showControlsTemporarily();
    if (_forcedLandscape) {
      await SystemChrome.setPreferredOrientations([
        DeviceOrientation.portraitUp,
      ]);
    } else {
      await SystemChrome.setPreferredOrientations([
        DeviceOrientation.landscapeLeft,
        DeviceOrientation.landscapeRight,
      ]);
    }
    if (!mounted) return;
    setState(() {
      _forcedLandscape = !_forcedLandscape;
    });
  }

  Widget _buildOverlayControls() {
    final maxMs = _duration.inMilliseconds <= 0 ? 1 : _duration.inMilliseconds;
    final value = _position.inMilliseconds.clamp(0, maxMs).toDouble();

    return IgnorePointer(
      ignoring: !_controlsVisible,
      child: AnimatedOpacity(
        duration: const Duration(milliseconds: 180),
        opacity: _controlsVisible ? 1.0 : 0.0,
        child: Stack(
          fit: StackFit.expand,
          children: [
            const DecoratedBox(
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: [
                    Color(0x22000000),
                    Color(0x11000000),
                    Color(0x66000000),
                  ],
                ),
              ),
            ),
            Positioned(
              left: 0,
              right: 0,
              top: 72,
              bottom: 0,
              child: Align(
                alignment: Alignment.topCenter,
                child: FractionallySizedBox(
                  widthFactor: 0.20,
                  heightFactor: 0.22,
                  child: GestureDetector(
                    behavior: HitTestBehavior.opaque,
                    onTap: _handleSurfaceTap,
                    child: const SizedBox.expand(),
                  ),
                ),
              ),
            ),
            Center(
              child: DecoratedBox(
                decoration: const BoxDecoration(
                  color: Color(0x88000000),
                  shape: BoxShape.circle,
                ),
                child: IconButton(
                  onPressed: _isPlaying ? _pause : _play,
                  iconSize: 44,
                  color: Colors.white,
                  icon: Icon(_isPlaying ? Icons.pause : Icons.play_arrow),
                ),
              ),
            ),
            Positioned(
              left: 12,
              right: 12,
              bottom: 12,
              child: DecoratedBox(
                decoration: BoxDecoration(
                  color: const Color(0x88000000),
                  borderRadius: BorderRadius.circular(14),
                ),
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(10, 8, 10, 8),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      SliderTheme(
                        data: SliderTheme.of(context).copyWith(
                          trackHeight: 3,
                          thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 6),
                          overlayShape: const RoundSliderOverlayShape(overlayRadius: 14),
                        ),
                        child: Slider(
                          min: 0,
                          max: maxMs.toDouble(),
                          value: value,
                          onChangeStart: (_) => _showControlsTemporarily(),
                          onChanged: (v) => _seek(Duration(milliseconds: v.toInt())),
                        ),
                      ),
                      Row(
                        children: [
                          Text(_fmt(_position), style: const TextStyle(color: Colors.white)),
                          const Spacer(),
                          Text(_fmt(_duration), style: const TextStyle(color: Colors.white)),
                        ],
                      ),
                    ],
                  ),
                ),
              ),
            ),
            Positioned(
              top: 12,
              left: 12,
              child: IconButton.filledTonal(
                onPressed: _toggleOrientation,
                tooltip: _forcedLandscape ? '縦向きに戻す' : '横向きにする',
                style: IconButton.styleFrom(
                  backgroundColor: Colors.black54,
                  foregroundColor: Colors.white,
                ),
                icon: Icon(
                  _forcedLandscape ? Icons.stay_current_portrait : Icons.stay_current_landscape,
                ),
              ),
            ),
            Positioned(
              top: 12,
              right: 12,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  GestureDetector(
                    onTap: _toggleSpeedMenu,
                    child: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                      decoration: BoxDecoration(
                        color: Colors.black54,
                        borderRadius: BorderRadius.circular(20),
                        border: Border.all(color: Colors.white24),
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          const Icon(Icons.settings, size: 18, color: Colors.white),
                          const SizedBox(width: 6),
                          Text(_formatSpeed(_playbackSpeed)),
                        ],
                      ),
                    ),
                  ),
                  if (_speedMenuOpen) const SizedBox(height: 8),
                  if (_speedMenuOpen)
                    Container(
                      padding: const EdgeInsets.symmetric(vertical: 6),
                      decoration: BoxDecoration(
                        color: const Color(0xDD111111),
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(color: Colors.white24),
                      ),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: _speedOptions
                            .map(
                              (speed) => InkWell(
                                onTap: () => _setPlaybackSpeed(speed),
                                child: Padding(
                                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                                  child: Text(
                                    _formatSpeed(speed),
                                    textAlign: TextAlign.right,
                                    style: TextStyle(
                                      color: speed == _playbackSpeed ? Colors.lightBlueAccent : Colors.white,
                                      fontWeight: speed == _playbackSpeed ? FontWeight.w600 : FontWeight.w400,
                                    ),
                                  ),
                                ),
                              ),
                            )
                            .toList(),
                      ),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildTapZones() {
    return Positioned.fill(
      child: Row(
        children: [
          Expanded(
            flex: 45,
            child: GestureDetector(
              behavior: HitTestBehavior.translucent,
              onTap: _handleShowControlsTap,
              onDoubleTap: () => _seekRelative(-_seekStep),
              child: AnimatedOpacity(
                duration: const Duration(milliseconds: 180),
                opacity: _controlsVisible ? 1.0 : 0.0,
                child: const Align(
                  alignment: Alignment.centerLeft,
                  child: Padding(
                    padding: EdgeInsets.all(16),
                    child: Icon(Icons.replay_10, color: Colors.white54, size: 32),
                  ),
                ),
              ),
            ),
          ),
          Expanded(
            flex: 10,
            child: GestureDetector(
              behavior: HitTestBehavior.translucent,
              onTap: _handleShowControlsTap,
              child: const SizedBox.expand(),
            ),
          ),
          Expanded(
            flex: 45,
            child: GestureDetector(
              behavior: HitTestBehavior.translucent,
              onTap: _handleShowControlsTap,
              onDoubleTap: () => _seekRelative(_seekStep),
              child: AnimatedOpacity(
                duration: const Duration(milliseconds: 180),
                opacity: _controlsVisible ? 1.0 : 0.0,
                child: const Align(
                  alignment: Alignment.centerRight,
                  child: Padding(
                    padding: EdgeInsets.all(16),
                    child: Icon(Icons.forward_10, color: Colors.white54, size: 32),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildSeekSurface() {
    final overlay = Stack(
      fit: StackFit.expand,
      children: [
        _buildTapZones(),
        _buildOverlayControls(),
      ],
    );

    if (_useVideo && _videoController != null && _videoController!.value.isInitialized) {
      return ClipRRect(
        borderRadius: BorderRadius.circular(12),
        child: AspectRatio(
          aspectRatio: _videoController!.value.aspectRatio,
          child: Stack(
            fit: StackFit.expand,
            children: [
              VideoPlayer(_videoController!),
              overlay,
            ],
          ),
        ),
      );
    }

    return AspectRatio(
      aspectRatio: 16 / 9,
      child: Container(
        decoration: BoxDecoration(
          color: Colors.white10,
          borderRadius: BorderRadius.circular(12),
        ),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(12),
          child: Stack(
            fit: StackFit.expand,
            children: [
              const Center(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(Icons.headphones, size: 56, color: Colors.white70),
                    SizedBox(height: 14),
                    Text('音声再生', style: TextStyle(fontSize: 20)),
                    SizedBox(height: 10),
                    Text(
                      '左ダブルタップ: 10秒戻る / 右ダブルタップ: 10秒進む',
                      style: TextStyle(color: Colors.white70),
                      textAlign: TextAlign.center,
                    ),
                  ],
                ),
              ),
              overlay,
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildSubtitlePanel({required bool showNext, required bool landscape}) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: Colors.white10,
            borderRadius: BorderRadius.circular(10),
          ),
          child: Text(
            _current?.text ?? '（字幕なし）',
            style: TextStyle(
              fontSize: landscape ? 22 : 20,
              height: 1.5,
            ),
          ),
        ),
        if (showNext) const SizedBox(height: 8),
        if (showNext)
          Text(
            _next != null ? '次: ${_next!.text}' : '',
            style: const TextStyle(color: Colors.white70),
          ),
      ],
    );
  }

  Widget _buildPortraitBody() {
    return SingleChildScrollView(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (_status != 'ready') Text(_status, style: const TextStyle(color: Colors.white70)),
          if (_status != 'ready') const SizedBox(height: 12),
          if (_status == 'ready') _buildSeekSurface(),
          const SizedBox(height: 12),
          _buildSubtitlePanel(showNext: true, landscape: false),
        ],
      ),
    );
  }

  Widget _buildLandscapeBody() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (_status != 'ready') Text(_status, style: const TextStyle(color: Colors.white70)),
        if (_status != 'ready') const SizedBox(height: 12),
        if (_status == 'ready')
          Expanded(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(
                  flex: 11,
                  child: Center(child: _buildSeekSurface()),
                ),
                const SizedBox(width: 12),
                Expanded(
                  flex: 9,
                  child: SingleChildScrollView(
                    child: _buildSubtitlePanel(showNext: false, landscape: true),
                  ),
                ),
              ],
            ),
          ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.entry.metadata.title),
        actions: [
          IconButton(
            onPressed: _savePlaybackState,
            icon: const Icon(Icons.save),
            tooltip: 'Save position',
          ),
        ],
      ),
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: OrientationBuilder(
          builder: (context, orientation) {
            if (orientation == Orientation.landscape) {
              return _buildLandscapeBody();
            }
            return _buildPortraitBody();
          },
        ),
      ),
    );
  }

  String _fmt(Duration d) {
    final h = d.inHours.toString().padLeft(2, '0');
    final m = (d.inMinutes % 60).toString().padLeft(2, '0');
    final s = (d.inSeconds % 60).toString().padLeft(2, '0');
    return '$h:$m:$s';
  }
}

class EpisodeEntry {
  EpisodeEntry({
    required this.dir,
    required this.audio,
    required this.video,
    required this.srt,
    required this.metadata,
  });
  final Directory dir;
  final File audio;
  final File? video;
  final File srt;
  final EpisodeMeta metadata;
}

class EpisodeMeta {
  EpisodeMeta({
    required this.id,
    required this.title,
    required this.sourceType,
    required this.sourceUrl,
    required this.published,
    required this.channel,
    required this.description,
    required this.durationSec,
  });

  final String id;
  final String title;
  final String sourceType;
  final String sourceUrl;
  final String published;
  final String channel;
  final String description;
  final double? durationSec;

  factory EpisodeMeta.fromJson(Map<String, dynamic> json) {
    return EpisodeMeta(
      id: (json['id'] ?? '').toString(),
      title: (json['title'] ?? '').toString(),
      sourceType: (json['source_type'] ?? '').toString(),
      sourceUrl: (json['source_url'] ?? '').toString(),
      published: (json['published'] ?? '').toString(),
      channel: (json['channel'] ?? '').toString(),
      description: (json['description'] ?? '').toString(),
      durationSec: (json['duration_sec'] as num?)?.toDouble(),
    );
  }
}

class SubtitleSegment {
  SubtitleSegment({
    required this.start,
    required this.end,
    required this.text,
  });
  final double start;
  final double end;
  final String text;
}

List<SubtitleSegment> parseSrt(String text) {
  final blocks = text.trim().split(RegExp(r'\r?\n\r?\n+'));
  final out = <SubtitleSegment>[];
  for (final block in blocks) {
    final lines = block.split(RegExp(r'\r?\n')).where((e) => e.trim().isNotEmpty).toList();
    if (lines.length < 2) continue;

    final timingLine = lines.firstWhere(
      (ln) => ln.contains('-->'),
      orElse: () => '',
    );
    if (timingLine.isEmpty) continue;
    final m = RegExp(r'(.+?)\s+-->\s+(.+)').firstMatch(timingLine);
    if (m == null) continue;
    final start = _parseTs(m.group(1)!);
    final end = _parseTs(m.group(2)!);
    if (start == null || end == null || end <= start) continue;
    final idx = lines.indexOf(timingLine);
    final subtitle = lines.skip(idx + 1).join('\n');
    if (subtitle.isEmpty) continue;
    out.add(SubtitleSegment(start: start, end: end, text: subtitle));
  }
  return out;
}

double? _parseTs(String ts) {
  final normalized = ts.trim().replaceAll('.', ',');
  final m = RegExp(r'^(\d{2}):(\d{2}):(\d{2}),(\d{1,3})$').firstMatch(normalized);
  if (m == null) return null;
  final h = int.parse(m.group(1)!);
  final min = int.parse(m.group(2)!);
  final sec = int.parse(m.group(3)!);
  final ms = int.parse(m.group(4)!.padRight(3, '0'));
  return h * 3600 + min * 60 + sec + ms / 1000.0;
}
