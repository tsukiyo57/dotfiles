#!/usr/bin/env python3
"""機械どうしで 1 つの文書を共有するための最小サーバー。

    shared_docs_server.py <port> <bind-addr> <root>

GX10 は常時起動、Mac はスリープする。**常時起動側に正本を置き、相手は HTTP で
読み書きする。** SSH 鍵の設置が要らないので、片方が寝ていても構成が壊れない。

## できること

    GET  /docs                      一覧（名前・更新時刻・ETag）
    GET  /docs/<path>               読む（ETag ヘッダつき）
    PUT  /docs/<path>               書く（If-Match で楽観ロック）
    POST /docs/<path>/append        末尾に足す（**衝突しない**。ログ向き）
    GET  /docs/<path>/wait?etag=&timeout=   変わるまで待つ（long polling）
    GET  /state/<client>            その相手が「どこまで読んだか」
    PUT  /state/<client>            既読位置を記録する

## 衝突をどう扱うか

**上書きを黙って通さない。** PUT には直前に読んだ ETag を `If-Match` で付ける。
相手が先に書いていれば 412 を返すので、読み直してから書き直す。

ログのように「足すだけ」の用途は append を使う。こちらは順序が前後するだけで
内容は失われない。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

MAX_BODY = 8 * 1024 * 1024          # 1 文書 8MB まで
WAIT_MAX = 120                      # long polling の上限（秒）
WAIT_POLL = 0.5                     # 変化を見に行く間隔

CATALOG_HISTORY = 64                # 覚えておく一覧スナップショットの数

WRITE_LOCK = threading.Lock()       # 読んで書き戻す経路を直列化する
_CATALOG_LOCK = threading.Lock()
# digest → {path: etag}。待っている側が「どの文書が変わったか」を出すのに使う。
# **一覧の by だけでは足りない。** 触っていない文書の過去の書き手が混ざる。
_CATALOG_SEEN: dict[str, dict[str, str]] = {}


def etag_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


class SharedDocsHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    root = ""

    def log_message(self, fmt, *args):
        pass

    # --- 応答 ---

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj, extra: dict | None = None):
        self._send(code, json.dumps(obj, ensure_ascii=False, indent=2).encode(),
                   "application/json; charset=utf-8", extra)

    def _error(self, code: int, message: str):
        self._json(code, {"error": message})

    # --- パスの検証 ---

    def _safe(self, rel: str, base: str) -> str | None:
        """root の外を指す相対パスを弾く。"""
        rel = rel.strip("/")
        if not rel:
            return None
        target = os.path.realpath(os.path.join(base, rel))
        root = os.path.realpath(base)
        if target != root and not target.startswith(root + os.sep):
            return None
        return target

    def _doc_path(self, rel: str) -> str | None:
        return self._safe(rel, self.root)

    def _read_doc(self, path: str) -> tuple[bytes, str] | None:
        if not os.path.isfile(path):
            return None
        with open(path, "rb") as fh:
            data = fh.read()
        return data, etag_of(data)

    def _touch_meta(self, rel: str) -> None:
        """誰が書いたかを残す。**監視が自分の書き込みで鳴らないため。**"""
        who = self.headers.get("X-Client") or "unknown"
        meta_dir = os.path.join(self.root, ".meta")
        os.makedirs(meta_dir, exist_ok=True)
        safe = rel.strip("/").replace("/", "__")
        try:
            with open(os.path.join(meta_dir, safe + ".json"), "w") as fh:
                json.dump({"by": who, "at": round(time.time(), 3)}, fh)
        except OSError:
            pass

    def _meta_of(self, rel: str) -> dict:
        safe = rel.strip("/").replace("/", "__")
        p = os.path.join(self.root, ".meta", safe + ".json")
        if not os.path.isfile(p):
            return {}
        try:
            with open(p) as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError):
            return {}

    def _write_doc(self, path: str, data: bytes) -> str:
        """一時ファイル経由で置き換える。**名前は毎回変える。**

        固定名にすると、並行した 2 本が同じ .tmp を奪い合って落ちる
        （media-share と同じ轍。Obsidian/Knowledge/atomic-write-tempfile-name-collision）。
        """
        import tempfile
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path),
                                   prefix=os.path.basename(path) + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        return etag_of(data)

    # --- ルーティング ---

    def do_GET(self):
        parsed = urlparse(self.path)
        route = unquote(parsed.path)
        query = parse_qs(parsed.query)

        if route in ("/", "/docs"):
            self._list_docs()
            return

        if route == "/docs-wait":
            self._wait_any(query)
            return

        if route.startswith("/docs/"):
            rel = route[len("/docs/"):]
            if rel.endswith("/wait"):
                self._wait(rel[: -len("/wait")], query)
                return
            self._get_doc(rel, query)
            return

        if route.startswith("/state/"):
            self._get_state(route[len("/state/"):])
            return

        self._error(HTTPStatus.NOT_FOUND, "そのパスはありません")

    do_HEAD = do_GET

    def do_PUT(self):
        route = unquote(urlparse(self.path).path)
        if route.startswith("/docs/"):
            self._put_doc(route[len("/docs/"):])
            return
        if route.startswith("/state/"):
            self._put_state(route[len("/state/"):])
            return
        self._error(HTTPStatus.NOT_FOUND, "そのパスはありません")

    def do_POST(self):
        parsed = urlparse(self.path)
        route = unquote(parsed.path)
        query = parse_qs(parsed.query)
        if route.startswith("/docs/") and route.endswith("/prepend"):
            self._prepend(route[len("/docs/"): -len("/prepend")], query)
            return

        if route.startswith("/docs/") and route.endswith("/append"):
            self._append(route[len("/docs/"): -len("/append")])
            return
        self._error(HTTPStatus.NOT_FOUND, "そのパスはありません")

    # --- 実処理 ---

    def _list_docs(self):
        """一覧を返す。

        **走査は `_catalog()` に寄せる。** 以前ここに同じ走査をもう 1 つ
        持っていて、digest は一致するのに `_catalog()` 側のスナップショットが
        残らなかった。結果、ここで取った ETag を `/docs-wait` に渡すと
        「前の状態が分からない」扱いになり、ignore が効かなかった。
        """
        digest, rows = self._catalog()
        self._json(HTTPStatus.OK, {"docs": rows, "etag": digest}, {"ETag": digest})

    def _get_doc(self, rel: str, query: dict | None = None):
        """文書を返す。**部分だけ取れる。**

        ログを溜めた文書は大きくなる（実測 118KB / 29 エントリ）。相手の
        最新の書き込みを見たいだけなら全部は要らない。**読む側のトークンを
        食わないよう、頭だけ取れる口を用意する。**

            ?entries=2            先頭 2 エントリ（`## ログ` 以降を `### ` で区切る）
            ?entries=2&sep=## 　  区切りの見出しを変える
            ?bytes=4000           先頭 4000 バイト（区切りに依存しない）

        **ETag は必ず全文のもの**を返す。部分のハッシュを返すと、それを
        `If-Match` に使ったとき全文と食い違って書き込みが通らなくなる。
        削った場合は `X-Truncated: 1` と `X-Full-Bytes` を添える。
        """
        query = query or {}
        path = self._doc_path(rel)
        if path is None:
            self._error(HTTPStatus.BAD_REQUEST, "パスが不正です")
            return
        got = self._read_doc(path)
        if got is None:
            self._error(HTTPStatus.NOT_FOUND, f"ありません: {rel}")
            return
        data, tag = got
        if self.headers.get("If-None-Match") == tag:
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self.send_header("ETag", tag)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        full = len(data)
        extra = {"ETag": tag,
                 "X-Modified": str(round(os.path.getmtime(path), 3))}

        n_entries = (query.get("entries") or [""])[0]
        n_bytes = (query.get("bytes") or [""])[0]
        sep = (query.get("sep") or ["### "])[0]

        if n_entries:
            try:
                want = max(1, int(n_entries))
            except ValueError:
                self._error(HTTPStatus.BAD_REQUEST, "entries は整数で渡してください")
                return
            needle = ("\n" + sep).encode()
            cut, at = None, 0
            for _ in range(want + 1):
                idx = data.find(needle, at)
                if idx < 0:
                    cut = None
                    break
                cut, at = idx + 1, idx + 1
            # want+1 個目の見出しが見つかった位置までが「先頭 want エントリ」
            if cut is not None and cut < full:
                data = data[:cut]
        elif n_bytes:
            try:
                want = max(1, int(n_bytes))
            except ValueError:
                self._error(HTTPStatus.BAD_REQUEST, "bytes は整数で渡してください")
                return
            if want < full:
                # 文字の途中で切らない
                data = data[:want]
                while data and (data[-1] & 0xC0) == 0x80:
                    data = data[:-1]

        if len(data) < full:
            extra["X-Truncated"] = "1"
            extra["X-Full-Bytes"] = str(full)
        self._send(HTTPStatus.OK, data, "text/markdown; charset=utf-8", extra)

    def _body(self) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._error(HTTPStatus.BAD_REQUEST, "Content-Length が不正です")
            return None
        if length < 0 or length > MAX_BODY:
            self._error(HTTPStatus.BAD_REQUEST, "本文の長さが不正です")
            return None
        return self.rfile.read(length) if length else b""

    def _put_doc(self, rel: str):
        path = self._doc_path(rel)
        if path is None:
            self._error(HTTPStatus.BAD_REQUEST, "パスが不正です")
            return
        data = self._body()
        if data is None:
            return

        want = self.headers.get("If-Match")
        with WRITE_LOCK:
            got = self._read_doc(path)
            current = got[1] if got else None
            # **既にあるものを If-Match 無しで上書きさせない。**
            # 相手の変更を黙って消す事故はこれで止まる。
            if current is not None and want is None:
                self._json(HTTPStatus.PRECONDITION_REQUIRED,
                           {"error": "If-Match が要ります（先に GET して ETag を取る）",
                            "etag": current})
                return
            if current is not None and want not in (current, "*"):
                self._json(HTTPStatus.PRECONDITION_FAILED,
                           {"error": "他の誰かが先に書き換えています。読み直してください",
                            "etag": current, "your_etag": want})
                return
            tag = self._write_doc(path, data)
            self._touch_meta(rel)
        self._json(HTTPStatus.OK, {"path": rel, "etag": tag, "bytes": len(data)},
                   {"ETag": tag})

    def _append(self, rel: str):
        """末尾に足す。**衝突しない**ので、ログの追記はこちらを使う。"""
        path = self._doc_path(rel)
        if path is None:
            self._error(HTTPStatus.BAD_REQUEST, "パスが不正です")
            return
        data = self._body()
        if data is None:
            return
        with WRITE_LOCK:
            got = self._read_doc(path)
            base = got[0] if got else b""
            if base and not base.endswith(b"\n"):
                base += b"\n"
            tag = self._write_doc(path, base + data)
            self._touch_meta(rel)
        self._json(HTTPStatus.OK, {"path": rel, "etag": tag, "appended": len(data)},
                   {"ETag": tag})

    def _prepend(self, rel: str, query: dict):
        """先頭に足す。**新しいものを上に置くログのための口。**

        `append` があるのに要るのは、**ログを新しい順に並べているから**。
        末尾に足せば古い側に積まれる。かといって PUT で書き直すと、
        **文書全体を読んで書き戻すことになる。** 118KB の文書に 2KB 足すのに
        118KB を往復させるのは無駄で、読む側のトークンも食う。

        `after` を渡すと、その行の**次**に挿入する（例: `after=## ログ`）。
        見つからなければ文書の先頭に置く。**黙って末尾に回さない。**
        """
        path = self._doc_path(rel)
        if path is None:
            self._error(HTTPStatus.BAD_REQUEST, "パスが不正です")
            return
        data = self._body()
        if data is None:
            return
        after = (query.get("after") or [""])[0]
        # **`If-Match` を任意で受ける。** 足すだけなので普通は要らないが、
        # 相手が同じ時間に全文を PUT していると、こちらの追記が相手の
        # スナップショットに上書きされて消える（実際に本文が消えた）。
        # 検出したいときは付ける。付けなければ従来どおり素通し。
        want = self.headers.get("If-Match")

        with WRITE_LOCK:
            got = self._read_doc(path)
            base = got[0] if got else b""
            if want and want != (got[1] if got else ""):
                self._error(HTTPStatus.PRECONDITION_FAILED,
                            "相手が先に書いています。読み直してから足してください")
                return
            if data and not data.endswith(b"\n"):
                data += b"\n"

            where = 0
            if after:
                needle = after.encode()
                idx = base.find(needle)
                if idx >= 0:
                    nl = base.find(b"\n", idx)
                    where = len(base) if nl < 0 else nl + 1
                    # 見出しの直後の空行も飛ばす（本文が見出しにくっつかないように）
                    while base[where:where + 1] == b"\n":
                        where += 1
            merged = base[:where] + data + base[where:]
            tag = self._write_doc(path, merged)
            self._touch_meta(rel)

        warn = self._heading_warning(data, after) or self._placement_warning(base, data, after)
        body = {"path": rel, "etag": tag, "prepended": len(data),
                "at": where, "bytes": len(merged)}
        if warn:
            body["warning"] = warn
        self._json(HTTPStatus.OK, body, {"ETag": tag})

    @staticmethod
    def _placement_warning(base: bytes, data: bytes, after: str) -> str | None:
        """`after` を忘れて、文書の題名より前に置いていないか見る。

        **実際にやった。** ログのエントリ（`###`）を `after` 無しで足したら、
        `# 題名` より前に入り、文書の構造が壊れた。**拒否はしない**
        （先頭に置きたい正当な場合もある）。**気づけるようにするだけ。**
        """
        if after:
            return None
        try:
            head = data.decode("utf-8").lstrip().split("\n", 1)[0]
            body = base.decode("utf-8")
        except UnicodeDecodeError:
            return None
        if not head.startswith("###"):
            return None
        tops = [ln for ln in body.split("\n")[:200]
                if ln.startswith("# ") or ln.startswith("## ")]
        if not tops:
            return None
        return (f"`after` を指定していないので、文書の先頭（{tops[0][:30]} より前）に "
                f"入りました。ログに足すつもりなら `?after=## ログ` を付けてください")

    @staticmethod
    def _heading_warning(data: bytes, after: str) -> str | None:
        """足した中身が、差し込み先の節を切ってしまわないか見る。

        **実際に壊れた。** `## ログ` の下に足した本文の中で `## ` を使ったので、
        そこで節が終わった扱いになり、`?entries=N` の区切りも狂った。
        **拒否はしない**（相手の文章に口を出すことになる）。**気づけるように
        返り値に警告を載せるだけ。**
        """
        if not after.startswith("#"):
            return None
        level = len(after) - len(after.lstrip("#"))
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return None
        infence = False
        hits = []
        for line in text.split("\n"):
            if line.startswith("```"):
                infence = not infence
                continue
            if infence or not line.startswith("#"):
                continue
            depth = len(line) - len(line.lstrip("#"))
            if depth <= level:
                hits.append(line[:40])
        if not hits:
            return None
        return (f"足した中身に、差し込み先（{after}）と同じか浅い見出しが "
                f"{len(hits)} 個あります。ここで節が切れます: "
                + " / ".join(hits[:3]))

    def _wait(self, rel: str, query: dict):
        """変わるまで待つ。**相手の更新に反応するための口。**

        呼ぶ側は直前に読んだ ETag を渡す。違えばすぐ返り、同じなら変わるまで待つ。
        timeout まで変わらなければ 304。切れたら呼び直せばよい。
        """
        path = self._doc_path(rel)
        if path is None:
            self._error(HTTPStatus.BAD_REQUEST, "パスが不正です")
            return
        known = (query.get("etag") or [""])[0]
        try:
            timeout = min(WAIT_MAX, max(1, int((query.get("timeout") or ["30"])[0])))
        except ValueError:
            timeout = 30

        deadline = time.monotonic() + timeout
        while True:
            got = self._read_doc(path)
            tag = got[1] if got else ""
            if tag != known:
                if got is None:
                    self._error(HTTPStatus.NOT_FOUND, f"ありません: {rel}")
                    return
                self._send(HTTPStatus.OK, got[0], "text/markdown; charset=utf-8",
                           {"ETag": tag,
                            "X-Modified": str(round(os.path.getmtime(path), 3))})
                return
            if time.monotonic() >= deadline:
                self.send_response(HTTPStatus.NOT_MODIFIED)
                self.send_header("ETag", tag)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            time.sleep(WAIT_POLL)

    def _catalog(self) -> tuple[str, list]:
        """いま置かれている全文書の (まとめた ETag, 一覧) を返す。"""
        rows = []
        for dirpath, dirnames, files in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for name in sorted(files):
                if name.startswith(".") or name.endswith(".tmp"):
                    continue
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, self.root).replace(os.sep, "/")
                try:
                    with open(full, "rb") as fh:
                        data = fh.read()
                except OSError:
                    continue
                rows.append({"path": rel, "etag": etag_of(data),
                             "bytes": len(data),
                             "modified": round(os.path.getmtime(full), 3),
                             **self._meta_of(rel)})
        digest = etag_of(json.dumps([(r["path"], r["etag"]) for r in rows],
                                    sort_keys=True).encode())
        # 待っている側が「どこから変わったか」を出せるように、この digest
        # 時点の中身を覚えておく。**上限を切る**（放っておくと際限なく増える）。
        with _CATALOG_LOCK:
            _CATALOG_SEEN[digest] = {r["path"]: r["etag"] for r in rows}
            while len(_CATALOG_SEEN) > CATALOG_HISTORY:
                _CATALOG_SEEN.pop(next(iter(_CATALOG_SEEN)))
        return digest, rows

    def _wait_any(self, query: dict):
        """**どれか 1 つでも変わるまで待つ。** 常駐監視はこれを叩き続ける。

        1 文書ごとに wait を張ると、文書が増えるたびに接続が増える。
        まとめた ETag で待てば 1 本で済む。
        """
        known = (query.get("etag") or [""])[0]
        ignore = (query.get("ignore") or [""])[0]      # この相手の書き込みは無視
        try:
            timeout = min(WAIT_MAX, max(1, int((query.get("timeout") or ["60"])[0])))
        except ValueError:
            timeout = 60

        deadline = time.monotonic() + timeout
        while True:
            digest, rows = self._catalog()
            if digest != known:
                # **「変わった文書」を先に絞る。** 全文書の by を見ると、
                # 触っていない文書の過去の書き手まで数に入る。文書が 2 つ以上
                # あると、自分が 1 つ書いただけで「相手が書いた」ことになって
                # 返ってしまう（Mac から ignore が効かないと指摘された原因）。
                prev = _CATALOG_SEEN.get(known)
                if prev is not None:
                    changed = [r for r in rows if prev.get(r["path"]) != r["etag"]]
                else:
                    # 履歴が無い（初回、または古すぎて落ちた）ときは全部を変更扱い。
                    # **黙って握り潰さない。** 取りこぼすより多く鳴らす方が安全。
                    changed = rows
                if ignore:
                    changed = [r for r in changed if r.get("by") != ignore]
                if not changed:
                    known = digest       # 既知にして待ち続ける
                    time.sleep(WAIT_POLL)
                    if time.monotonic() >= deadline:
                        break
                    continue
                self._json(HTTPStatus.OK, {"etag": digest, "docs": rows},
                           {"ETag": digest})
                return
            if time.monotonic() >= deadline:
                break
            time.sleep(WAIT_POLL)
        self.send_response(HTTPStatus.NOT_MODIFIED)
        self.send_header("ETag", self._catalog()[0])
        self.send_header("Content-Length", "0")
        self.end_headers()

    # --- 既読位置 ---

    def _state_path(self, client: str) -> str | None:
        base = os.path.join(self.root, ".read-state")
        os.makedirs(base, exist_ok=True)
        if not client or "/" in client or client.startswith("."):
            return None
        return os.path.join(base, f"{client}.json")

    def _get_state(self, client: str):
        path = self._state_path(client)
        if path is None:
            self._error(HTTPStatus.BAD_REQUEST, "クライアント名が不正です")
            return
        if not os.path.isfile(path):
            self._json(HTTPStatus.OK, {"client": client, "read": {}})
            return
        with open(path) as fh:
            self._json(HTTPStatus.OK, json.load(fh))

    def _put_state(self, client: str):
        path = self._state_path(client)
        if path is None:
            self._error(HTTPStatus.BAD_REQUEST, "クライアント名が不正です")
            return
        data = self._body()
        if data is None:
            return
        try:
            payload = json.loads(data or b"{}")
        except json.JSONDecodeError:
            self._error(HTTPStatus.BAD_REQUEST, "JSON として読めません")
            return
        with WRITE_LOCK:
            self._write_doc(path, json.dumps(
                {"client": client, "read": payload.get("read", {}),
                 "updated": round(time.time(), 3)},
                ensure_ascii=False, indent=2).encode())
        self._json(HTTPStatus.OK, {"client": client, "saved": True})


def main() -> int:
    if len(sys.argv) < 4:
        print("usage: shared_docs_server.py <port> <bind-addr> <root>", file=sys.stderr)
        return 1
    port, bind, root = int(sys.argv[1]), sys.argv[2], os.path.abspath(sys.argv[3])
    os.makedirs(root, exist_ok=True)
    SharedDocsHandler.root = root
    with ThreadingHTTPServer((bind, port), SharedDocsHandler) as httpd:
        httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
