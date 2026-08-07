# shared-docs — 機械どうしで 1 つの文書を共有する

GX10（常時起動）と Mac（スリープする）で作業記録を共有するための小さなサーバー。
**正本は常時起動側に置き、相手は HTTP で読み書きする。**

## なぜ SSH ではないか

当初は SSH で Mac から GX10 のファイルを直接触る想定だったが、鍵の設置が要り、
片方が寝ていると経路が成立しない。tailnet の HTTP なら鍵が不要で、
media-share と同じ構成に揃う。

## 構成

```
tailscale serve(8445) → 127.0.0.1:8797（shared_docs_server.py）→ ~/shared/
```

- 常駐は systemd --user（`shared-docs.service`）
- 公開は tailnet 内のみ。`tailscale funnel` は使わない
- 認証なし。tailnet に居るのは本人のデバイスだけ

## 使う

GX10 では `shared-doc`（`~/.local/bin/`）。

```bash
shared-doc list                    # 置いてある文書と、前回から変わったか
shared-doc get <path>              # 読む
shared-doc put <path> [file]       # 書く（ETag を自動で付ける）
shared-doc append <path> [file]    # 末尾に足す（衝突しない）
shared-doc wait <path>             # 変わるまで待つ
shared-doc unread                  # 前回から変わった文書だけ出す
shared-doc seen [path...]          # 読んだことにする
```

Mac からは curl。`SHARED_DOCS_URL` を変えれば `shared-doc` も使える。

```bash
curl -s https://spark-832c.tailae93bd.ts.net:8445/docs
```

## 衝突をどう扱うか

**上書きを黙って通さない。**

| 状況 | 応答 |
|---|---|
| `If-Match` が現在と一致 | 200（書き込み成功） |
| `If-Match` が古い（相手が先に書いた） | **412**。読み直してから書き直す |
| `If-Match` 無しで既存を上書き | **428**。事故防止のため拒否 |
| 新規作成 | 200（`If-Match` は不要） |

ログのように「足すだけ」の用途は `append` を使う。順序が前後するだけで
内容は失われない。

## 更新に反応する

`GET /docs/<path>/wait?etag=<いまの>&timeout=<秒>` は、内容が変わるまで返らない
（最大 120 秒）。変われば新しい内容を、変わらなければ 304 を返す。

GX10 側では、セッション開始時に未読を知らせるフックを入れてある
（`.claude/hooks/user-prompt/shared-doc-notify.sh`）。**Claude Code は常駐しない**ので、
「即座に反応」は待ち受けを明示的に叩いたときだけ成立する。常時の検知は
セッション開始時の通知で代える。

## 注意

- **一時ファイル名は固定にしない。** 並行書き込みで落ちる
  （`Obsidian/Knowledge/atomic-write-tempfile-name-collision.md`）。
  `tempfile.mkstemp` で毎回変えている
- Mac がスリープすると Mac 側からは書けない。GX10 側の正本は生き続ける
- 1 文書 8MB まで
