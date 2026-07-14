# dotfiles — DGX Spark (ARM64 Ubuntu 24.04)

OS 再インストール後の環境復元用リポジトリ。

## 構成

```
dotfiles/
  setup.sh                  # マスタインストールスクリプト
  lmstudio/
    models.md                # LM Studio モデル一覧（再DL用）
    install.sh               # PATH設定 + モデル再DL案内
  comfyui/
    custom_nodes.txt         # カスタムノード一覧
    install.sh               # インストール手順
  searxng/
    settings.yml             # SearXNG 設定（secret_key は要変更）
  vscode/
    settings.json            # VS Code 設定
    extensions.txt           # 拡張機能一覧
    install.sh               # 拡張機能インストーラ
  keyboard/
    keyboard                 # /etc/default/keyboard（JP レイアウト, ctrl:nocaps）
    ibus_config.textproto    # IBus/Mozc 設定
    xrdp_keyboard.ini        # XRDP キーボードマッピング
    install.sh               # 設定適用スクリプト
  docker/
    docker-compose.yml       # n8n
  whisper/
    launch.sh                # Whisper server 起動スクリプト
    install.sh               # 依存パッケージインストール（whisper-streaming, faster-whisper）
  browser/
    chromium-hw              # Chromium ハードウェアデコード wrapper
    firefox-hw               # Firefox ハードウェアデコード wrapper
  bluetooth/
    bt-c50i-reconnect        # soundcore C50i の切断→再接続ワンショット
    bt-c50i-tray             # yad --notification でトップバー常駐アイコン
    bt-c50i-tray.service     # systemd --user ログイン時自動起動ユニット
    install.sh               # yad インストール + 配置 + enable --now
```

## クイックスタート

```bash
git clone https://github.com/tsukiyo57/dotfiles.git ~/dotfiles
cd ~/dotfiles
chmod +x setup.sh
./setup.sh --all
```

個別に実行することも可能:

```bash
./setup.sh --vscode    # VS Code
./setup.sh --keyboard  # キーボード設定
./setup.sh --browser   # ブラウザスクリプト
./setup.sh --docker    # n8n Docker
./setup.sh --searxng   # SearXNG
./setup.sh --comfyui   # ComfyUI カスタムノード
./setup.sh --whisper   # Whisper サーバー（pip依存 + 起動スクリプト）
./setup.sh --lmstudio  # LM Studio PATH設定
./setup.sh --bluetooth # C50i 再接続トップバーアイコン(yad + systemd --user)
```

## 注意事項

### SearXNG
`searxng/settings.yml` の `secret_key` を新しいランダム値に変更すること:
```bash
openssl rand -hex 32
# → 生成された値を settings.yml の REPLACE_WITH_RANDOM_SECRET と置換
```

### n8n
`~/docker-services/.env` を作成して以下を設定:
```
NOTION_TOKEN=secret_...
NOTION_DATABASE_ID=...
NOTION_DIGEST_DATABASE_ID=...
GEMINI_API_KEY=...
```

### Whisper 音声入力
依存インストール後、`whisper-server` を起動してから VS Code の whisper-assistant 拡張を使う:
```bash
./setup.sh --whisper   # openai-whisper + flask インストール + スクリプト配置
whisper-server         # サーバー起動（ポート 4444）
```
モデル `large-v3-turbo` は `~/.cache/whisper/` に保存される。

### LM Studio
`lmstudio/models.md` に一覧あり。合計約 180 GB。  
再インストール後は LM Studio GUI または `lms get <model>` で再ダウンロード。

### ComfyUI
モデル（167GB）は手動で再ダウンロード。  
カスタムノードは ComfyUI-Manager の UI または `comfyui/install.sh` を参照。

### ハードウェアビデオデコード
XRDP + X11 + NVIDIA 環境では現時点（2026-04）でブラウザのハードウェアデコードは動作しない:
- Chromium (snap): VA-API がコンパイルされていない
- Firefox: バグ [1924578](https://bugzilla.mozilla.org/show_bug.cgi?id=1924578) (NVIDIA binary + X11 + DMA-BUF 非互換)

`browser/` スクリプトはベストエフォートとして残してある。

### nvidia-vaapi-driver
```bash
sudo apt install nvidia-vaapi-driver
# → /usr/lib/aarch64-linux-gnu/dri/nvidia_drv_video.so
# setup.sh --browser で ~/.local/lib/dri/ へコピーされる
```
