"""置顶提醒窗：显示活动时间 + 已填内容，不关闭、不打断浏览器里已填好的页面。

按 Esc 或点按钮关闭；点"切到浏览器"会把已打开的表单页提到最前，方便你自己点提交。
"""
from __future__ import annotations

import atexit
import ctypes
import gc
import threading

from ctypes import wintypes

TOP_WORDS = ("问卷星", "问卷", "wjx")


def _find_form_window() -> int | None:
    """找一个标题像问卷星/问卷的顶层窗口（不依赖具体浏览器进程）。"""
    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value
        if any(w in title for w in TOP_WORDS):
            found.append(hwnd)
            return False
        return True

    try:
        user32.EnumWindows(cb, 0)
    except Exception:
        return None
    return found[0] if found else None


def _focus_form_window() -> bool:
    hwnd = _find_form_window()
    if not hwnd:
        return False
    user32 = ctypes.windll.user32
    try:
        user32.ShowWindow(hwnd, 9)          # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _run_dialog(title: str, head: list[str], body: list[str] | None,
                hint: str, urgent: bool, dismissed: threading.Event, form_button=True) -> None:
    """在弹窗线程里创建并销毁 Tk 窗口；返回时所有 Tk 对象都只由本线程持有。"""
    import tkinter as tk
    if dismissed.is_set():
        return
    prev_fg = ctypes.windll.user32.GetForegroundWindow()
    root = tk.Tk()
    try:
        root.title(title)
        root.attributes("-topmost", True)
        root.resizable(False, False)
        try:
            root.configure(bg="#fffbe6" if urgent else "#f7f7f7")
        except Exception:
            pass

        pad = {"padx": 16, "pady": 4, "anchor": "w"}
        for line in head:
            big = line.startswith("时间")
            tk.Label(root, text=line, font=("Microsoft YaHei UI", 15 if big else 12,
                                            "bold" if big else "normal"),
                     fg="#c0392b" if big else "#222", justify="left").pack(**pad)
        if body:
            tk.Frame(root, height=1, bg="#ddd").pack(fill="x", padx=16, pady=6)
            for line in body:
                tk.Label(root, text=line, font=("Microsoft YaHei UI", 10),
                         fg="#444", justify="left").pack(padx=16, anchor="w")
        if hint:
            tk.Label(root, text=hint, font=("Microsoft YaHei UI", 11, "bold"),
                     fg="#1a7f37", justify="left", wraplength=440).pack(padx=16, pady=(10, 4))

        bar = tk.Frame(root)
        bar.pack(fill="x", pady=10)

        def go():
            _focus_form_window()
            root.destroy()

        def close():
            root.destroy()

        if form_button:
            tk.Button(bar, text="切到浏览器（自己点提交）", command=go, width=26, height=2,
                      font=("Microsoft YaHei UI", 10)).pack(side="left", padx=(16, 6))
        tk.Button(bar, text="知道了", command=close, width=10, height=2).pack(
            side="left" if form_button else "top")
        root.bind("<Escape>", lambda e: close())
        # 放右下角，不盖住浏览器中间；布局完成后再校正一次位置（首次量到的宽度可能偏小，窗口会跑出屏幕）
        root.update_idletasks()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = root.winfo_width(), root.winfo_height()
        root.geometry(f"+{max(0,sw-w-40)}+{max(0,sh-h-90)}")
        root.deiconify()
        root.update_idletasks()
        w, h = root.winfo_width(), root.winfo_height()
        root.geometry(f"+{max(0,sw-w-40)}+{max(0,sh-h-90)}")
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetAncestor(root.winfo_id(), 2)
        ctypes.windll.user32.ShowWindow(hwnd, 4)
        root.update()
        if not ctypes.windll.user32.IsWindowVisible(hwnd):
            raise RuntimeError("window hidden")
        print("[弹窗] 已显示", title, flush=True)
        ctypes.windll.user32.MessageBeep(0x40)
        root.attributes("-topmost", True)
        # 提醒窗只展示、不抢前台：抢走了就还给弹窗前的窗口，否则紧接着发送手机通知的点击会落空
        u = ctypes.windll.user32
        if prev_fg and prev_fg != hwnd and u.GetAncestor(u.GetForegroundWindow(), 2) == hwnd:
            u.SetForegroundWindow(prev_fg)

        def check_dismissed():
            if dismissed.is_set():
                root.destroy()
            else:
                root.after(80, check_dismissed)

        root.after(80, check_dismissed)
        root.mainloop()
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def show(title: str, head: list[str], body: list[str] | None = None,
         hint: str = "", urgent: bool = False, *, form_button=True) -> threading.Thread:
    """非阻塞弹窗。失败就退回系统消息框。"""
    dismissed = threading.Event()

    def run():
        try:
            _run_dialog(title, head, body, hint, urgent, dismissed, form_button)
        except Exception as exc:
            print("[弹窗] 切换到系统提醒", type(exc).__name__, flush=True)
            if not dismissed.is_set():
                ctypes.windll.user32.MessageBoxW(None, "\n".join(head + (body or []) + [hint]),
                                                title, 0x40 | 0x40000 | 0x10000)
        finally:
            # Tk 对象被闭包循环引用，必须在创建它的线程里回收，否则主线程退出时
            # Tcl_AsyncDelete 会以 -2147483645 崩溃。
            gc.collect()

    th = threading.Thread(target=run, daemon=True)
    th.dismissed = dismissed
    _LAST["t"] = th
    _ALL[:] = [x for x in _ALL if x.is_alive()]
    _ALL.append(th)
    th.start()
    return th


_LAST: dict = {}
_ALL: list = []


def _shutdown() -> None:
    """退出前让每个弹窗在自己的线程里销毁 Tk，避免 Tcl_AsyncDelete 崩溃。"""
    for th in list(_ALL):
        try:
            th.dismissed.set()
        except Exception:
            pass
    for th in list(_ALL):
        try:
            if th.is_alive():
                th.join(timeout=1.5)
        except Exception:
            pass


atexit.register(_shutdown)


def dismiss(th):
    """只关闭本次请求创建的提醒，包括备用系统消息框。"""
    if th is None:
        return
    th.dismissed.set()
    if not th.is_alive() or not th.native_id:
        return
    user = ctypes.windll.user32

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def close_dialog(hwnd, _):
        cls = ctypes.create_unicode_buffer(80)
        user.GetClassNameW(hwnd, cls, len(cls))
        if cls.value == "#32770":
            user.PostMessageW(hwnd, 0x0010, 0, 0)
        return True

    user.EnumThreadWindows(th.native_id, close_dialog, 0)


def wait_last(timeout: float | None = None) -> None:
    """等最近一个弹窗被关掉（命令行模式下用来让进程别急着退出）。"""
    th = _LAST.get("t")
    if th:
        th.join(timeout)
