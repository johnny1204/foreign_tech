import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:file_selector/file_selector.dart';
import 'package:flutter/material.dart';
import 'package:just_audio/just_audio.dart';
import 'package:path/path.dart' as p;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:video_player/video_player.dart';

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

class EpisodeListPage extends StatefulWidget {
  const EpisodeListPage({super.key});

  @override
  State<EpisodeListPage> createState() => _EpisodeListPageState();
}

class _EpisodeListPageState extends State<EpisodeListPage> {
  static const _episodesDirKey = 'episodes_dir_path';
  final _episodesPathController = TextEditingController();
  List<EpisodeEntry> _episodes = [];
  bool _loading = false;
  String _status = '';

  @override
  void initState() {
    super.initState();
    _init();
  }

  @override
  void dispose() {
    _episodesPathController.dispose();
    super.dispose();
  }

  Future<void> _init() async {
    final prefs = await SharedPreferences.getInstance();
    final saved = prefs.getString(_episodesDirKey);
    final fallback = p.normalize(p.join(Directory.current.path, '..', 'episodes'));
    _episodesPathController.text = saved ?? fallback;
    await _scanEpisodes();
  }

  Future<void> _pickDirectory() async {
    final dirPath = await getDirectoryPath(confirmButtonText: 'Use this folder');
    if (dirPath == null) return;
    _episodesPathController.text = dirPath;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_episodesDirKey, dirPath);
    await _scanEpisodes();
  }

  Future<void> _scanEpisodes() async {
    setState(() {
      _loading = true;
      _status = '';
    });
    try {
      final root = Directory(_episodesPathController.text.trim());
      if (!await root.exists()) {
        setState(() {
          _episodes = [];
          _status = 'episodes directory not found';
        });
        return;
      }

      final children = await root.list().where((e) => e is Directory).cast<Directory>().toList();
      children.sort((a, b) => a.path.compareTo(b.path));

      final out = <EpisodeEntry>[];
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

        out.add(EpisodeEntry(dir: d, audio: audio, video: await video.exists() ? video : null, srt: srt, metadata: metadata));
      }

      setState(() {
        _episodes = out;
        _status = 'found ${out.length} episode(s)';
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

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Offline Episode Player')),
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          children: [
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _episodesPathController,
                    decoration: const InputDecoration(
                      labelText: 'episodes directory',
                      border: OutlineInputBorder(),
                    ),
                    onSubmitted: (_) => _scanEpisodes(),
                  ),
                ),
                const SizedBox(width: 8),
                OutlinedButton(onPressed: _pickDirectory, child: const Text('Browse')),
                const SizedBox(width: 8),
                FilledButton(onPressed: _scanEpisodes, child: const Text('Rescan')),
              ],
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                if (_loading) const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                if (_loading) const SizedBox(width: 8),
                Expanded(child: Text(_status, style: const TextStyle(color: Colors.white70))),
              ],
            ),
            const SizedBox(height: 12),
            Expanded(
              child: ListView.separated(
                itemCount: _episodes.length,
                separatorBuilder: (_, __) => const SizedBox(height: 8),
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

class EpisodePlayerPage extends StatefulWidget {
  const EpisodePlayerPage({super.key, required this.entry});
  final EpisodeEntry entry;

  @override
  State<EpisodePlayerPage> createState() => _EpisodePlayerPageState();
}

class _EpisodePlayerPageState extends State<EpisodePlayerPage> {
  late final AudioPlayer _player;
  VideoPlayerController? _videoController;
  Timer? _ticker;
  List<SubtitleSegment> _segments = [];
  SubtitleSegment? _current;
  SubtitleSegment? _next;
  double _offsetSec = 0.0;
  StreamSubscription<Duration>? _posSub;
  StreamSubscription<Duration?>? _durSub;
  Duration _position = Duration.zero;
  Duration _duration = Duration.zero;
  String _status = 'loading...';
  bool _useVideo = false;

  String get _stateKey => 'playback_state_${widget.entry.metadata.id}';

  @override
  void initState() {
    super.initState();
    _player = AudioPlayer();
    _init();
  }

  @override
  void dispose() {
    _posSub?.cancel();
    _durSub?.cancel();
    _ticker?.cancel();
    _videoController?.dispose();
    _player.dispose();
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
        final posMs = (data['position_ms'] as num?)?.toInt() ?? 0;
        start = Duration(milliseconds: posMs);
      }

      if (widget.entry.video != null) {
        _useVideo = true;
        _videoController = VideoPlayerController.file(widget.entry.video!);
        await _videoController!.initialize();
        await _videoController!.seekTo(start);
        _duration = _videoController!.value.duration;
      } else {
        _useVideo = false;
        await _player.setFilePath(widget.entry.audio.path);
        await _player.seek(start);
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
    };
    await prefs.setString(_stateKey, jsonEncode(payload));
  }

  Future<void> _play() async {
    if (_useVideo) {
      await _videoController?.play();
    } else {
      await _player.play();
    }
  }

  Future<void> _pause() async {
    if (_useVideo) {
      await _videoController?.pause();
    } else {
      await _player.pause();
    }
  }

  Future<void> _seek(Duration target) async {
    if (_useVideo) {
      await _videoController?.seekTo(target);
    } else {
      await _player.seek(target);
    }
  }

  bool get _isPlaying {
    if (_useVideo) return _videoController?.value.isPlaying ?? false;
    return _player.playing;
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
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (_status != 'ready') Text(_status, style: const TextStyle(color: Colors.white70)),
              if (_status != 'ready') const SizedBox(height: 12),
              if (_useVideo && _videoController != null && _videoController!.value.isInitialized)
                AspectRatio(
                  aspectRatio: _videoController!.value.aspectRatio,
                  child: VideoPlayer(_videoController!),
                ),
              if (_useVideo) const SizedBox(height: 12),
              Row(
                children: [
                  FilledButton.icon(
                    onPressed: _isPlaying ? _pause : _play,
                    icon: Icon(_isPlaying ? Icons.pause : Icons.play_arrow),
                    label: Text(_isPlaying ? 'Pause' : 'Play'),
                  ),
                  const SizedBox(width: 8),
                  OutlinedButton(
                    onPressed: () => _seek(Duration.zero),
                    child: const Text('Restart'),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Builder(
                builder: (context) {
                  final maxMs = _duration.inMilliseconds <= 0 ? 1 : _duration.inMilliseconds;
                  final value = _position.inMilliseconds.clamp(0, maxMs).toDouble();
                  return Column(
                    children: [
                      Slider(
                        min: 0,
                        max: maxMs.toDouble(),
                        value: value,
                        onChanged: (v) => _seek(Duration(milliseconds: v.toInt())),
                      ),
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          Text(_fmt(_position)),
                          Text(_fmt(_duration)),
                        ],
                      ),
                    ],
                  );
                },
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  const Text('Subtitle Offset (sec):'),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Slider(
                      min: -3.0,
                      max: 3.0,
                      divisions: 60,
                      value: _offsetSec,
                      onChanged: (v) => setState(() => _offsetSec = v),
                    ),
                  ),
                  SizedBox(width: 50, child: Text(_offsetSec.toStringAsFixed(1))),
                ],
              ),
              const SizedBox(height: 12),
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: Colors.white10,
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Text(
                  _current?.text ?? '（字幕なし）',
                  style: const TextStyle(fontSize: 20, height: 1.5),
                ),
              ),
              const SizedBox(height: 8),
              Text(
                _next != null ? '次: ${_next!.text}' : '',
                style: const TextStyle(color: Colors.white70),
              ),
            ],
          ),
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
