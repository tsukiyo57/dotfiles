#!/bin/bash
# Bluetooth オーディオの手当て一式を配置する。
#   - ~/.local/bin/bt-c50i-reconnect  : 切断→再接続本体(bluetoothctl)
#   - ~/.local/bin/bt-c50i-tray       : yad で AppIndicator を出すランナー
#   - ~/.local/bin/bt-a2dp-watchdog   : A2DP 障害を検知して自動再接続
#   - ~/.config/systemd/user/bt-c50i-tray.service     : ログイン時に自動起動
#   - ~/.config/systemd/user/bt-a2dp-watchdog.service : 同上
#
# 依存: yad, GNOME + Ubuntu AppIndicators 拡張(Ubuntu 標準で有効)
# 既定の対象デバイス: MAC 34:09:C9:EF:3B:7C (soundcore C50i)
# bt-c50i-reconnect は第1引数で対象 MAC を取れる(省略時は上記)。
#
# watchdog が必要な理由: BlueZ 5.72 と WirePlumber 0.4.17 の組み合わせでは
# org.bluez.MediaTransport1.Release が存在せず、再生中に接続した A2DP
# トランスポートが壊れたまま復帰しない。再接続が唯一の確実な復旧手段。
set -e

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "[INFO] Installing yad if missing..."
if ! command -v yad >/dev/null 2>&1; then
  sudo apt-get install -y yad
fi

mkdir -p "$HOME/.local/bin" "$HOME/.config/systemd/user"

cp "$DOTFILES_DIR/bt-c50i-reconnect" "$HOME/.local/bin/bt-c50i-reconnect"
cp "$DOTFILES_DIR/bt-c50i-tray"      "$HOME/.local/bin/bt-c50i-tray"
cp "$DOTFILES_DIR/bt-a2dp-watchdog"  "$HOME/.local/bin/bt-a2dp-watchdog"
chmod +x "$HOME/.local/bin/bt-c50i-reconnect" \
         "$HOME/.local/bin/bt-c50i-tray" \
         "$HOME/.local/bin/bt-a2dp-watchdog"

cp "$DOTFILES_DIR/bt-c50i-tray.service"     "$HOME/.config/systemd/user/bt-c50i-tray.service"
cp "$DOTFILES_DIR/bt-a2dp-watchdog.service" "$HOME/.config/systemd/user/bt-a2dp-watchdog.service"

systemctl --user daemon-reload
systemctl --user enable --now bt-c50i-tray.service
systemctl --user enable --now bt-a2dp-watchdog.service

echo "[INFO] Done. Look for the bluetooth icon in the GNOME top bar."
echo "[INFO] Test manually:  bt-c50i-reconnect"
echo "[INFO] Watchdog log:   journalctl --user -u bt-a2dp-watchdog -f"
