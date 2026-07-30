# media-share

GB10 で生成したクリップを Tailscale 越しに HTTP 配信する。用途は、Mac の Palmier Pro に
`import_media {url: ...}` で取り込ませること。ファイル共有のマウントは要らない（Mac 側が取りに来る）。

## 構成

| ファイル | 役割 |
|---|---|
| `media-share` | 起動スクリプト。`127.0.0.1:8795` にだけ bind する |
| `media_share_server.py` | Range 対応の静的配信。標準の `http.server` は Range を無視して常に全体を返すので置き換えている |
| `normalize-9x16` | クリップを 1080×1920 ちょうどに中央クロップする（LTX は 32 の倍数しか出せず 1088 になるため） |
| `publish-media` | 任意のファイルを配信下に置き、HTTPS の URL を出す。同一 FS ならハードリンクなので容量は増えない |
| `media-share.service` | systemd --user 常駐 |

- 内部ポート: 8795（`MEDIA_SHARE_PORT`）、公開ポート: 8443（`MEDIA_SHARE_PUBLIC_PORT`）
- 公開ルート: `~/media-share`（`MEDIA_SHARE_ROOT`）
  - `~/media-share/comfy` → `~/ComfyUI/output` への symlink（生成物がそのまま見える）
  - `~/media-share/published/` → `publish-media` が置く場所
- **tailnet への公開は `tailscale serve` の HTTPS 経由。** 配信本体は loopback にしか bind しない

```bash
tailscale serve --bg --https=8443 http://127.0.0.1:8795
```

**Palmier の `import_media` は https の url しか受け付けない**（平文 HTTP は `source.url must use https` で拒否）。そのため TLS 終端が必須。443 は File Browser が先に使っているので 8443 を使う。`tailscale serve` は sudo 不要。

## 導入

```bash
mkdir -p ~/.local/bin ~/.config/systemd/user ~/media-share
cp ~/dotfiles/media-share/media-share ~/dotfiles/media-share/publish-media ~/.local/bin/
cp ~/dotfiles/media-share/media_share_server.py ~/.local/bin/
chmod 755 ~/.local/bin/media-share ~/.local/bin/publish-media
cp ~/dotfiles/media-share/media-share.service ~/.config/systemd/user/
ln -sfn ~/ComfyUI/output ~/media-share/comfy
systemctl --user daemon-reload
systemctl --user enable --now media-share.service
```

## 使い方

```bash
normalize-9x16 ~/ComfyUI/output/video/clip_00001.mp4 /tmp/clip_1080x1920.mp4
publish-media /tmp/clip_1080x1920.mp4
# → https://spark-832c.tailae93bd.ts.net:8443/published/clip_1080x1920.mp4
```

出た URL を Palmier の `import_media` に渡す。

```json
{"url": "https://spark-832c.tailae93bd.ts.net:8443/published/clip_1080x1920.mp4"}
```

**解像度は必ず 1080×1920 に揃えてから渡す。** 1088 のまま持ち込むと、タイムライン解像度が
1088 に上書きされ、「1080p」書き出しが 1080×1906 になる。

## 注意

- URL は **MagicDNS の FQDN** を使う。短縮名 `spark-832c` は GB10 自身では `/etc/hosts` の
  `127.0.0.1` に解決されるため、ローカルでの疎通確認が偽陰性になる
- ディレクトリ一覧が出る。tailnet 内の自分のデバイスからは中身が見える前提で使う
- 動作確認:
  ```bash
  curl -sI "http://$(tailscale ip -4 | head -1):8795/published/<file>"
  curl -s -D - -o /dev/null -r 0-1023 "http://$(tailscale ip -4 | head -1):8795/published/<file>"
  ```
  それぞれ `200` と `206 Partial Content` が返れば正常。
