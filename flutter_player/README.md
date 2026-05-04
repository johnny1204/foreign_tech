# flutter_player (Android first)

オフライン視聴用プレイヤー。

- `video.mp4` (任意)
- `audio.mp3`
- `subtitle.ja.srt`
- `metadata.json`

## 画面構成

- 初期画面: エピソード一覧
- メニュー:
  - エピソード追加
  - 設定
  - 再読み込み
- 設定画面: 配布サーバーURLを保存
- 追加画面: `episodes.zip` をダウンロードしてインストール

## PC側（配布サーバー）

```bash
make export-episodes OVERWRITE=1
make pack-episodes
make serve-pack PORT=8090
```

`episodes.zip` が `http://<PC_IP>:8090/episodes.zip` で配布されます。

## アプリ側

1. 初期画面右上メニューから「設定」
2. 配布サーバーURLを保存（例: `http://192.168.11.32:8090`）
3. メニューから「エピソード追加」
4. 接続確認後にインストール
5. 初期画面の一覧から再生

## Run

```bash
flutter pub get
flutter run
```
