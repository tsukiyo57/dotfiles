#!/bin/bash
# soundcore C50i 再接続用のトップバー常駐アイコン(yad --notification)を配置。
#   - ~/.local/bin/bt-c50i-reconnect  : 切断→再接続本体(bluetoothctl)
#   - ~/.local/bin/bt-c50i-tray       : yad で AppIndicator を出すランナー
#   - ~/.config/systemd/user/bt-c50i-tray.service : ログイン時に自動起動
#
# 依存: yad, GNOME + Ubuntu AppIndicators 拡張(Ubuntu 標準で有効)
# 対象デバイス: MAC 34:09:C9:EF:3B:7C (soundcore C50i)
# 別デバイスに転用する場合は bt-c50i-reconnect 内の MAC/NAME を差し替える。
set -e

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "[INFO] Installing yad if missing..."
if ! command -v yad >/dev/null 2>&1; then
  sudo apt-get install -y yad
fi

mkdir -p "$HOME/.local/bin" "$HOME/.config/systemd/user"

cp "$DOTFILES_DIR/bt-c50i-reconnect" "$HOME/.local/bin/bt-c50i-reconnect"
cp "$DOTFILES_DIR/bt-c50i-tray"      "$HOME/.local/bin/bt-c50i-tray"
chmod +x "$HOME/.local/bin/bt-c50i-reconnect" "$HOME/.local/bin/bt-c50i-tray"

cp "$DOTFILES_DIR/bt-c50i-tray.service" "$HOME/.config/systemd/user/bt-c50i-tray.service"

systemctl --user daemon-reload
systemctl --user enable --now bt-c50i-tray.service

echo "[INFO] Done. Look for the bluetooth icon in the GNOME top bar."
echo "[INFO] Test manually: bt-c50i-reconnect"
