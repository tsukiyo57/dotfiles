#!/usr/bin/env python3
"""XTEST で X にキーを注入する。追加パッケージ不要（libX11 / libXtst を ctypes で叩く）。

  xkeys.py text '/compact'          文字列をそのまま打つ
  xkeys.py key Escape Return        キー名を順に打つ
  xkeys.py key ctrl+o shift+Tab     修飾つき
  xkeys.py key Next:3               ":n" で n 回繰り返す

キー名は X の keysym 名（Escape / Return / Tab / Up / Down / Left / Right /
Prior / Next / BackSpace など）。修飾子は ctrl / shift / alt / super。
"""

import ctypes
import sys
import time

x11 = ctypes.CDLL("libX11.so.6")
xtst = ctypes.CDLL("libXtst.so.6")

x11.XOpenDisplay.restype = ctypes.c_void_p
x11.XStringToKeysym.restype = ctypes.c_ulong
x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
x11.XKeysymToKeycode.restype = ctypes.c_ubyte
x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x11.XDisplayKeycodes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(ctypes.c_int)] * 2
x11.XGetKeyboardMapping.restype = ctypes.POINTER(ctypes.c_ulong)
x11.XChangeKeyboardMapping.argtypes = [
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_ulong),
    ctypes.c_int,
]
xtst.XTestFakeKeyEvent.argtypes = [
    ctypes.c_void_p,
    ctypes.c_uint,
    ctypes.c_int,
    ctypes.c_ulong,
]

MODS = {
    "ctrl": "Control_L",
    "control": "Control_L",
    "shift": "Shift_L",
    "alt": "Alt_L",
    "super": "Super_L",
}


class Injector:
    def __init__(self):
        self.dpy = x11.XOpenDisplay(None)
        if not self.dpy:
            raise SystemExit("X ディスプレイを開けない")
        lo, hi = ctypes.c_int(), ctypes.c_int()
        x11.XDisplayKeycodes(self.dpy, ctypes.byref(lo), ctypes.byref(hi))
        self.lo, self.hi = lo.value, hi.value
        self.scratch = None  # 未マップの keysym を一時的に載せる keycode

    # --- keysym -> keycode ------------------------------------------------
    def keysym(self, name):
        ks = x11.XStringToKeysym(name.encode())
        if ks == 0:
            raise SystemExit(f"未知のキー名: {name}")
        return ks

    def _find_scratch(self):
        """どの keysym も割り当たっていない keycode を1つ borrow する"""
        n = self.hi - self.lo + 1
        per = ctypes.c_int()
        m = x11.XGetKeyboardMapping(self.dpy, self.lo, n, ctypes.byref(per))
        w = per.value
        for i in range(n):
            if all(m[i * w + j] == 0 for j in range(w)):
                x11.XFree(m)
                return self.lo + i
        x11.XFree(m)
        raise SystemExit("空き keycode が無い")

    def code_for(self, ks):
        kc = x11.XKeysymToKeycode(self.dpy, ks)
        if kc:
            return kc, False
        # 現在のレイアウトに無い記号は空き keycode に一時的に載せる
        if self.scratch is None:
            self.scratch = self._find_scratch()
        arr = (ctypes.c_ulong * 2)(ks, ks)
        x11.XChangeKeyboardMapping(self.dpy, self.scratch, 2, arr, 1)
        x11.XSync(self.dpy, False)
        return self.scratch, True

    # --- 送出 -------------------------------------------------------------
    def tap(self, ks, mods=()):
        for m in mods:
            mk = x11.XKeysymToKeycode(self.dpy, self.keysym(MODS[m]))
            xtst.XTestFakeKeyEvent(self.dpy, mk, True, 0)
        kc, borrowed = self.code_for(ks)
        xtst.XTestFakeKeyEvent(self.dpy, kc, True, 0)
        xtst.XTestFakeKeyEvent(self.dpy, kc, False, 0)
        for m in reversed(mods):
            mk = x11.XKeysymToKeycode(self.dpy, self.keysym(MODS[m]))
            xtst.XTestFakeKeyEvent(self.dpy, mk, False, 0)
        x11.XSync(self.dpy, False)
        if borrowed:
            time.sleep(0.005)

    def char(self, c):
        ks = ord(c) if 0x20 <= ord(c) < 0x7F else 0x01000000 + ord(c)
        # ASCII は keysym 値と一致する。大文字と記号は shift が要る場合がある
        kc = x11.XKeysymToKeycode(self.dpy, ks)
        if kc:
            per = ctypes.c_int()
            m = x11.XGetKeyboardMapping(self.dpy, kc, 1, ctypes.byref(per))
            shifted = per.value > 1 and m[1] == ks and m[0] != ks
            x11.XFree(m)
            self.tap(ks, ("shift",) if shifted else ())
        else:
            self.tap(ks)

    def text(self, s):
        for c in s:
            self.char(c)
            time.sleep(0.004)

    def close(self):
        if self.scratch is not None:
            arr = (ctypes.c_ulong * 2)(0, 0)
            x11.XChangeKeyboardMapping(self.dpy, self.scratch, 2, arr, 1)
        x11.XSync(self.dpy, False)
        x11.XCloseDisplay(self.dpy)


class ClassHint(ctypes.Structure):
    _fields_ = [("res_name", ctypes.c_char_p), ("res_class", ctypes.c_char_p)]


def focus_class():
    """キーボードフォーカスを持つウィンドウの WM_CLASS を返す。

    送り先を間違えたまま撃つと、無関係なアプリに文字列や Enter が入る。
    実際にそれで別セッションを圧縮してしまったので、撃つ前の確認に使う。
    """
    x11.XGetClassHint.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(ClassHint),
    ]
    x11.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [
        ctypes.POINTER(ctypes.c_ulong)
    ] * 3 + [ctypes.POINTER(ctypes.c_uint)]
    d = x11.XOpenDisplay(None)
    if not d:
        return ""
    w = ctypes.c_ulong()
    rev = ctypes.c_int()
    x11.XGetInputFocus(d, ctypes.byref(w), ctypes.byref(rev))
    cur = w.value
    for _ in range(8):  # WM_CLASS を持つ祖先まで遡る
        hint = ClassHint()
        if x11.XGetClassHint(d, cur, ctypes.byref(hint)) and hint.res_class:
            return hint.res_class.decode("utf-8", "replace")
        root = ctypes.c_ulong()
        parent = ctypes.c_ulong()
        kids = ctypes.POINTER(ctypes.c_ulong)()
        n = ctypes.c_uint()
        if not x11.XQueryTree(
            d,
            cur,
            ctypes.byref(root),
            ctypes.byref(parent),
            ctypes.byref(kids),
            ctypes.byref(n),
        ):
            break
        if kids:
            x11.XFree(kids)
        if not parent.value or parent.value == root.value:
            break
        cur = parent.value
    return ""


def main(argv):
    if len(argv) >= 2 and argv[1] == "focusclass":
        print(focus_class())
        return
    if len(argv) < 3:
        raise SystemExit(__doc__)
    mode, args = argv[1], argv[2:]
    inj = Injector()
    try:
        if mode == "text":
            inj.text(" ".join(args))
        elif mode == "key":
            for spec in args:
                spec, _, rep = spec.partition(":")
                parts = spec.split("+")
                mods = [p.lower() for p in parts[:-1]]
                ks = inj.keysym(parts[-1])
                for _ in range(int(rep) if rep else 1):
                    inj.tap(ks, mods)
                    time.sleep(0.008)
        else:
            raise SystemExit(__doc__)
    finally:
        inj.close()


if __name__ == "__main__":
    main(sys.argv)
