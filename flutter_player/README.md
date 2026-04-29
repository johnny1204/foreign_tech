# flutter_player (Android first)

Local offline player for:
- `video.mp4` (optional)
- `audio.mp3`
- `subtitle.ja.srt`
- `metadata.json`

## Expected directory

Use the `episodes/` generated in `foreign_contents`:

```text
foreign_contents/
├─ episodes/
│  └─ <episode-id>/
│     ├─ video.mp4 (optional)
│     ├─ audio.mp3
│     ├─ subtitle.ja.srt
│     └─ metadata.json
└─ flutter_player/
```

## Run

```bash
flutter pub get
flutter run
```

If the episodes path is not detected, use `Browse` and point to `../episodes`.
