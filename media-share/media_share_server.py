#!/usr/bin/env python3
"""Range リクエスト対応の静的ファイル配信。

python -m http.server は Range を無視して常に全体を返す。動画をプレイヤーや
NLE が部分取得しようとしたときに壊れるので、206 Partial Content を返せるように
最小限だけ足した版を使う。

usage: media_share_server.py <port> <bind-addr> <directory>
"""
from __future__ import annotations

import json
import os
import re
import sys
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


class RangeRequestHandler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def send_head(self):
        self._accept_ranges_sent = False
        self._range_remaining = None

        rng = self.headers.get("Range")
        if not rng:
            return super().send_head()

        path = self.translate_path(self.path)
        if os.path.isdir(path):
            return super().send_head()

        m = RANGE_RE.match(rng.strip())
        if not m or (m.group(1) == "" and m.group(2) == ""):
            self.send_error(HTTPStatus.BAD_REQUEST, "Invalid Range")
            return None

        try:
            f = open(path, "rb")
        except OSError:
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return None

        size = os.fstat(f.fileno()).st_size
        start_s, end_s = m.group(1), m.group(2)

        if start_s == "":  # bytes=-N → 末尾 N バイト
            length = min(int(end_s), size)
            start, end = size - length, size - 1
        else:
            start = int(start_s)
            end = min(int(end_s), size - 1) if end_s else size - 1

        if start >= size or start > end:
            f.close()
            self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None

        f.seek(start)
        self._range_remaining = end - start + 1

        self.send_response(HTTPStatus.PARTIAL_CONTENT)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(self._range_remaining))
        self.end_headers()
        return f

    def send_header(self, keyword, value):
        if keyword.lower() == "accept-ranges":
            self._accept_ranges_sent = True
        super().send_header(keyword, value)

    def end_headers(self):
        if not getattr(self, "_accept_ranges_sent", False):
            self.send_header("Accept-Ranges", "bytes")
        super().end_headers()

    def copyfile(self, source, outputfile):
        remaining = self._range_remaining
        if remaining is None:
            return super().copyfile(source, outputfile)
        while remaining > 0:
            chunk = source.read(min(64 * 1024, remaining))
            if not chunk:
                break
            outputfile.write(chunk)
            remaining -= len(chunk)

    # --- Mac から書き戻す口 ---------------------------------------------
    # Palmier は Mac 上のアプリなので、書き出した動画は Mac のファイルシステムに
    # 落ちる。GX10 からは取りに行けないので、**Mac から押し込む**経路を用意する。
    # 受け先は inbox/ 配下に限る（配信中のファイルを上書きさせない）。

    INBOX = "inbox"
    MAX_UPLOAD = 4 * 1024 * 1024 * 1024      # 4GB
    ALLOWED_EXT = {".mp4", ".mov", ".m4v", ".webm", ".png", ".jpg", ".jpeg", ".wav", ".mp3"}

    DRAIN_LIMIT = 16 * 1024 * 1024           # これを超える本文は読み捨てず接続を切る

    def _reject(self, code: int, message: str):
        """拒否する。**本文を読み切ってから応答する。**

        送信中のクライアントに応答を返すと、相手はまだ送っている途中なので
        接続がリセットされ、エラー内容が届かない（実際に curl が
        「Empty reply from server」になった）。小さい本文は読み捨てる。
        大きすぎるものは諦めて接続を閉じる。
        """
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if 0 < length <= self.DRAIN_LIMIT:
            remaining = length
            while remaining > 0:
                chunk = self.rfile.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
        elif length > self.DRAIN_LIMIT:
            self.close_connection = True

        # **send_error は使えない。** 第 2 引数は HTTP のステータス行に入るので、
        # 日本語を渡すと latin-1 に encode できず、応答を返す前に例外で死ぬ
        # （クライアントからは「Empty reply from server」に見える）。
        body = json.dumps({"error": message}, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_PUT(self):
        rel = os.path.normpath(self.path.lstrip("/"))
        parts = rel.split(os.sep)
        if not parts or parts[0] != self.INBOX or len(parts) != 2:
            self._reject(HTTPStatus.FORBIDDEN,
                         f"書き込めるのは /{self.INBOX}/<ファイル名> だけです")
            return
        name = parts[1]
        if not name or name.startswith(".") or os.sep in name:
            self._reject(HTTPStatus.BAD_REQUEST, "ファイル名が不正です")
            return
        if os.path.splitext(name)[1].lower() not in self.ALLOWED_EXT:
            self._reject(HTTPStatus.BAD_REQUEST, "扱えない拡張子です")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._reject(HTTPStatus.BAD_REQUEST, "Content-Length が不正です")
            return
        if length <= 0 or length > self.MAX_UPLOAD:
            self._reject(HTTPStatus.BAD_REQUEST, "本文の長さが不正です")
            return

        root = self.translate_path("/")
        inbox = os.path.join(root, self.INBOX)
        os.makedirs(inbox, exist_ok=True)
        dest = os.path.join(inbox, name)
        # 一時ファイル名は毎回変える（固定名だと並行アップロードで奪い合う）
        import tempfile
        fd, tmp = tempfile.mkstemp(dir=inbox, prefix=name + ".", suffix=".part")
        remaining = length
        try:
            with os.fdopen(fd, "wb") as fh:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    fh.write(chunk)
                    remaining -= len(chunk)
            if remaining > 0:
                os.remove(tmp)
                self.send_error(HTTPStatus.BAD_REQUEST, "本文が途中で切れました")
                return
            os.replace(tmp, dest)
        except OSError as exc:
            if os.path.exists(tmp):
                os.remove(tmp)
            self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR, f"保存できません: {exc}")
            return

        body = json.dumps({"path": f"{self.INBOX}/{name}", "bytes": length},
                          ensure_ascii=False).encode()
        self.send_response(HTTPStatus.CREATED)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> int:
    port, bind, directory = int(sys.argv[1]), sys.argv[2], sys.argv[3]
    handler = partial(RangeRequestHandler, directory=directory)
    with ThreadingHTTPServer((bind, port), handler) as httpd:
        httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
