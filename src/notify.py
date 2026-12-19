"""提醒：控制台 + 提示音 + 置顶提示框（在后台线程，不阻塞监听）。"""
from __future__ import annotations

import ctypes
import sys
import threading

try:
    import winsound
except Exception:  # 非 Windows
    winsound = None

STATUS_ICON = {
    "submitted": 0x40,
    "ok": 0x40,
    "unresolved": 0x30,
    "failed": 0x30,
    "not-open": 0x30,
}


def _box(title: str, text: str, icon: int) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(None, text, title, icon | 0x40000)  # 置顶
    except Exception:
        pass


def alert(status: str, message: str, raw: bool = False) -> None:
    """弹窗提醒但不等它关闭。"""
    if winsound:
        try:
            winsound.MessageBeep(winsound.MB_ICONASTERISK if status in ("ok", "submitted")
                                 else winsound.MB_ICONEXCLAMATION)
        except Exception:
            pass
    tag = {"submitted": "已报名", "ok": "已填写", "unresolved": "需要你选",
           "failed": "失败了", "not-open": "名额/页面已关闭"}.get(status, status)
    title = f"志愿抢单 · {tag}"
    if threading.current_thread() is threading.main_thread():
        threading.Thread(target=_box, args=(title, message, STATUS_ICON.get(status, 0x30)),
                         daemon=True).start()
    else:
        _box(title, message, STATUS_ICON.get(status, 0x30))
    print(f"[{tag}] {message}", file=sys.stderr)
