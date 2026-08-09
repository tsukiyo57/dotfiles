# 無効化した Bluetooth 補助ツールの退避場所

ここにあるものは**配置されない。** 親の `install.sh` はこのディレクトリを見ないので、
`setup.sh --bluetooth` を流しても復活しない。復活させたいときは下の手順を手で踏む。

## bt-a2dp-watchdog（2026-08-09 に削除）

A2DP トランスポートが壊れたのをログから検知して、`bt-c50i-reconnect` を自動で撃つ常駐。
BlueZ 5.72 に `org.bluez.MediaTransport1.Release` が無いのに WirePlumber 0.4.17 が
呼ぶ、という API 不整合への対症療法だった。設計の経緯は Obsidian の
`Knowledge/bluetooth-a2dp-transport-release-mismatch.md`。

**削除した理由**: 自動再接続が実害を出していたため、ユーザーの依頼で外した。
削除時点のログでは過去 7 日に 27 回発火して 12 回失敗しており、失敗は
「確立を検知できないまま 25 秒経過 → 保険で撃つ」経路に偏っていた。この経路は
`bt-c50i-reconnect` が 3 回リトライして 90 秒かけて失敗し、そのたびに
`notify-send` の通知だけが飛ぶ。

トップバーの**手動**再接続ボタン（`bt-c50i-tray` と `bt-c50i-reconnect`）は残してある。
自動で撃つ部分だけを外した。

### 戻すとき

```bash
cp bt-a2dp-watchdog "$HOME/.local/bin/bt-a2dp-watchdog"
chmod +x "$HOME/.local/bin/bt-a2dp-watchdog"
cp bt-a2dp-watchdog.service "$HOME/.config/systemd/user/bt-a2dp-watchdog.service"
systemctl --user daemon-reload
systemctl --user enable --now bt-a2dp-watchdog.service
```

戻す前に、失敗が偏っていた「保険」経路（`FALLBACK=25` で撃つ枝）を残すかどうかを
先に決める。ここを外すと、確立を検知できたときだけ撃つ動きになる。
