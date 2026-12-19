"""全局快捷键：按一下 = 立即提交（只在等待确认时生效）。

用 user32 的 RegisterHotKey，只注册一次，watch 退出时随之失效。
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000

VK = {
    "F6": 0x75, "F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B,
}


def start(name: str = "F8") -> tuple[threading.Event, dict]:
    """返回 (事件, 状态字典)。事件被 set 表示用户按下了快捷键。"""
    ev = threading.Event()
    state = {"ok": False, "name": name.upper()}
    vk = VK.get(state["name"], VK["F8"])

    def run():
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, MOD_NOREPEAT, vk):
            state["ok"] = False
            return
        state["ok"] = True
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam == 1:
                ev.set()
        user32.UnregisterHotKey(None, 1)

    threading.Thread(target=run, daemon=True).start()
    return ev, state
