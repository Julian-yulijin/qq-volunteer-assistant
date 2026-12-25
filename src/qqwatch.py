"""监听 QQ 群消息：从 UIA 树里读最后几条消息，抠出报名链接。

前提：QQ 必须以 --force-renderer-accessibility 启动（见 start-qq.ps1），
否则 qq 的界面文本读不到。
"""
from __future__ import annotations

from inbox import Inbox, Health, digest
import re
import time

import uiautomation as auto

DEFAULT_LINK_RE = r"https?://v\.wjx\.cn/vm/[A-Za-z0-9]+\.aspx"


class QQWatcher:
    def __init__(self, group_name: str, link_pattern: str = DEFAULT_LINK_RE,
                 keywords: list[str] | None = None, extras: list[str] | None = None):
        self.group_name = group_name
        self.extras = extras or []
        self.link_re = re.compile(link_pattern, re.I)
        self.keywords = keywords or []
        # 消息里出现这些词才当成招募（防止考试通知里的链接也触发）
        self.require_kw = re.compile(r"招募|报名|志愿", re.I)
        self.seen: set[str] = set()
        self._previews: dict[str, str] = {}
        self.sec_min_interval = 1.0     # 两次副群读取的最小间隔（秒），防止刷屏时来回切
        self.inbox = Inbox(self.link_re, self.require_kw)
        self.health = Health()
        self._next_health = self._last_read = 0
        self._read_at, self._records, self._retry_at = {}, {}, {}
        self._unread = set()
        self._need_back = False         # 副群拿到链接后是否还没切回主群
        self._win = None
        self._area = None
        self._list = None
        self._list_at = 0.0
        self._sig = None
        self._header = None
        self.last_text = ""

    # ---------- 定位 ----------
    def window(self):
        if self._win is not None:
            try:
                _ = self._win.BoundingRectangle
                return self._win
            except Exception:
                self._win = None
        try:
            for w in auto.GetRootControl().GetChildren():
                if w.Name == "QQ":
                    self._win = w
                    return w
        except Exception:
            pass
        # 兜底：QQ 缩到托盘/最小化时，UIA 枚举可能看不到，用 win32 找隐藏窗口
        try:
            import ctypes
            h = ctypes.windll.user32.FindWindowW("Chrome_WidgetWin_1", "QQ")
            if not h:
                h = ctypes.windll.user32.FindWindowW(None, "QQ")
            if h:
                self._win = auto.ControlFromHandle(h)
                return self._win
        except Exception:
            pass
        return None

    @staticmethod
    def _find_by_class(root, part: str, max_nodes: int = 1500):
        stack = [root]
        seen = 0
        while stack and seen < max_nodes:
            c = stack.pop()
            seen += 1
            try:
                if part in (c.ClassName or ""):
                    return c
                stack.extend(c.GetChildren())
            except Exception:
                continue
        return None

    def current_chat(self) -> str:
        if self._header is not None:
            try:
                name = self._header.Name or ""
                if name:
                    return name
            except Exception:
                self._header = None
        win = self.window()
        if not win:
            return ""
        h = self._find_by_class(win, "chat-header__contact-name")
        try:
            self._header = h
            return (h.Name or "") if h else ""
        except Exception:
            return ""

    def activate_group(self) -> bool:
        """在会话列表里点开目标群。"""
        win = self.window()
        if not win:
            return False
        lst = self._find_by_class(win, "recent-contact-list")
        if not lst:
            return False
        try:
            for item in lst.GetChildren():
                name = (item.Name or "")
                if self.group_name in name:
                    try:
                        item.GetInvokePattern().Invoke()
                    except Exception:
                        item.Click(simulateMove=False)
                    return True
        except Exception:
            pass
        return False

    def ensure_chat(self, timeout: float = 4.0) -> bool:
        if self.group_name in self.current_chat():
            return True
        if not self._focus_window():
            pass
        if self.activate_chat(self.group_name):
            return True
        self._focus_window()
        return self.activate_chat(self.group_name, timeout=timeout)

    # ---------- 读消息 ----------
    def _msg_list(self):
        # 控件缓存过期（默认 3 秒）就重新找：QQ 重渲染后旧控件会变成"僵尸"，读到的永远是旧内容
        if self._list is not None and (time.time() - self._list_at) > 3.0:
            self._list = self._area = None
        if self._list is not None:
            try:
                _ = self._list.ClassName
                return self._list
            except Exception:
                self._list = None
        win = self.window()
        if not win:
            return None
        area = self._area
        if area is None:
            area = self._find_by_class(win, "chat-msg-area__vlist")
            self._area = area
        if not area:
            return None
        self._list = self._find_by_class(area, "ml-list list")
        self._list_at = time.time()
        self._sig = None            # 换了控件对象，必须强制深读一次
        return self._list

    @staticmethod
    def _texts(item) -> list[str]:
        out, stack = [], [item]
        while stack:
            c = stack.pop()
            try:
                n = c.Name
                if n:
                    out.append(n)
                stack.extend(c.GetChildren())
            except Exception:
                pass
        return out

    def last_messages(self, n: int = 3) -> list[str]:
        lst = self._msg_list()
        if not lst:
            return []
        items = lst.GetChildren()
        if not items:
            return []
        msgs = []
        for it in items[-n:]:
            msgs.append(" | ".join(self._texts(it)))
        return msgs

    def find_link(self, n: int = 3) -> str | None:
        for text in reversed(self.last_messages(n)):
            m = self.link_re.search(text)
            if m:
                url = m.group(0)
                if url not in self.seen:
                    return url
        return None

    # ---------- 省 CPU 的轮询 ----------
    def _signature(self, items) -> tuple | None:
        if not items:
            return None
        try:
            r = items[-1].BoundingRectangle
            return (len(items), r.top, r.bottom)
        except Exception:
            return None

    def reset_controls(self):
        self._header = self._win = self._list = self._area = self._sig = None
        self._list_at = 0

    def _record(self, item):
        texts, stamps = [], []
        stack = [(item, False)]
        while stack:
            c, is_time = stack.pop()
            is_time = is_time or "message__timestamp" in (c.ClassName or "").split()
            name = c.Name or ""
            if name:
                (stamps if is_time else texts).append(name)
            stack.extend((child, is_time) for child in c.GetChildren())
        text = " | ".join(texts)
        stamp = stamps[-1].strip() if stamps else ""
        key = item.AutomationId or digest(text + "\n" + stamp)
        return key,stamp,text

    def scan_group(self, index, initial=False, force=False):
        group = [self.group_name, *self.extras][index]
        if group not in self.current_chat():
            return False
        lst = self._msg_list()
        if not lst:
            return False
        items = lst.GetChildren()
        if not items:
            self._list = self._area = None
            return False
        now = time.monotonic()
        sig = (index, len(items), items[-1].AutomationId, self._signature(items))
        if not force and sig == self._sig and now - self._last_read < 1:
            return True
        # 上次扫描后可能有多个链接到达，按界面中全部已加载的条目顺序读取。
        records = []
        for pos,item in enumerate(items):
            key = item.AutomationId
            cached = self._records.get((index,key)) if key else None
            if cached and pos < len(items)-3 and not force:
                records.append(cached)
            else:
                records.append(self._record(item))
        if group not in self.current_chat() or not any(r[2].strip() for r in records):
            return False
        self._records = {k:v for k,v in self._records.items() if k[0] != index}
        self._records.update({(index,r[0]):r for r in records if r[2]})
        self.inbox.ingest(index, records, initial=initial)
        self._sig, self._last_read = sig, now
        self._read_at[index] = now
        return True

    def read_after_switch(self, index, initial=False):
        group = [self.group_name, *self.extras][index]
        if group not in self.current_chat() and not self.activate_chat(group):
            return False
        self._list = self._area = self._sig = None
        for _ in range(5):
            time.sleep(0.12)
            if self.scan_group(index, initial=initial, force=True):
                return True
        return False

    def prime(self, take_existing=False):
        self.inbox.take_existing = take_existing
        try:
            for i,name in enumerate([self.group_name, *self.extras]):
                try:
                    preview = self.chat_preview(name)
                    if self.read_after_switch(i, initial=True):
                        self._previews[name] = preview
                        self.inbox.log("基线完成", group=i, count=len(self.inbox.rows[i]))
                    else:
                        self.inbox.log("基线不可读", group=i)
                except Exception as exc:
                    self.inbox.log("基线读取异常", group=i, error=type(exc).__name__)
                    self.reset_controls()
        finally:
            self.inbox.take_existing = False
            if self.extras and self.current_chat():
                self.back_to_group()

    def recover(self):
        self.reset_controls()
        try:
            if self.window() and self.chat_preview(self.group_name):
                self.activate_chat(self.group_name, timeout=2)
        except Exception as exc:
            self.inbox.log("重连异常", error=type(exc).__name__)

    def check_health(self, alert):
        now = time.monotonic()
        if now < self._next_health:
            return
        self._next_health = now + 5
        try:
            current = self.current_chat()
            primary = self.group_name in current
            ok = bool(current and self.window())
            if primary:
                preview = self.chat_preview(self.group_name)
                if preview and 0 not in self._unread:
                    self._previews[self.group_name] = preview
                ok = ok and bool(self.msg_count() and self.last_messages(1)[0].strip(" |"))
                ok = ok and now-self._read_at.get(0, -100) < 12
            else:
                ok = ok and bool(self.chat_preview(self.group_name))
            for i,name in enumerate(self.extras,1):
                if not self.chat_preview(name) or i not in self.inbox.rows or i in self._unread:
                    ok = False
            if 0 not in self.inbox.rows or 0 in self._unread:
                ok = False
        except Exception:
            ok = False
        self.health.update(ok,now,self.recover,alert,self.inbox.log)
        return bool(ok)  # None 表示本轮还没到复查时间

    def next_link(self):
        url,self.last_text = self.inbox.pop()
        return url

    def poll(self, n=3):
        if self.inbox.pending:
            return self.next_link()
        if self.group_name in self.current_chat():
            if self.scan_group(0):
                self._unread.discard(0)
            else:
                self._unread.add(0)
        else:
            self._sig = None
        return self.next_link()

    def scan_preview(self, index):
        name = [self.group_name, *self.extras][index]
        now = time.monotonic()
        if now < self._retry_at.get(index,0):
            return None
        self._retry_at[index] = now + self.sec_min_interval
        preview = self.chat_preview(name)
        if not preview or (preview == self._previews.get(name) and index in self.inbox.rows
                           and index not in self._unread):
            return None
        where = self.current_chat()
        self._unread.add(index)
        try:
            if not self.read_after_switch(index):
                self._retry_at[index] = now + 10
                self.inbox.log("切群读取失败，稍后重试",group=index)
                return None
            self._previews[name] = preview
            self._unread.discard(index)
            return self.next_link()
        finally:
            if index:
                self.back_to_group()
            elif where and name not in where and not self.inbox.pending:
                self.activate_chat(where)

    def poll_primary_preview(self, n=3):
        if self.group_name not in self.current_chat():
            return self.scan_preview(0)

    def check_secondary(self, n=3):
        for i in range(1,len(self.extras)+1):
            url = self.scan_preview(i)
            if url:
                return url

    def snapshot_text(self) -> str:
        return "\n".join(self.last_messages(5))

    # ---------- 会话列表 / 发消息 / 等回复 ----------
    def chats(self) -> list[str]:
        """会话列表里每一项的文字（会话名 + 最后一条消息预览）。"""
        win = self.window()
        if not win:
            return []
        lst = self._find_by_class(win, "recent-contact-list")
        if not lst:
            return []
        out = []
        try:
            for it in lst.GetChildren():
                out.append(" ".join(self._texts(it)))
        except Exception:
            pass
        return out

    def chat_preview(self, name: str) -> str:
        for line in self.chats():
            if name in line:
                return line
        return ""

    def _chat_item(self, name: str):
        win = self.window()
        if not win:
            return None
        lst = self._find_by_class(win, "recent-contact-list")
        if not lst:
            return None
        try:
            for it in lst.GetChildren():
                if name in " ".join(self._texts(it)):
                    return it
        except Exception:
            pass
        return None

    @staticmethod
    def _click_rect(rect, dy: float = 0.0) -> None:
        """按 UIA 的物理像素坐标点一下（比控件的 Click 稳）。"""
        import ctypes
        x = int((rect.left + rect.right) / 2)
        y = int((rect.top + rect.bottom) / 2 + dy)
        ctypes.windll.user32.SetCursorPos(x, y)
        time.sleep(0.05)
        ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)   # LEFTDOWN
        time.sleep(0.03)
        ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)   # LEFTUP

    def activate_chat(self, name: str, timeout: float = 5.0) -> bool:
        if name in self.current_chat():
            return True
        if not self._focus_window():
            return False
        it = self._chat_item(name)
        if it is None:
            return False
        try:
            rect = it.BoundingRectangle
            if rect.right <= rect.left or rect.bottom <= rect.top:
                return False
            self._click_rect(rect)
        except Exception:
            return False
        t0 = time.time()
        while time.time() - t0 < timeout:
            if name in self.current_chat():
                self._area = None
                self._list = None
                self._sig = None
                return True
            time.sleep(0.1)
        return False

    def _editor(self):
        win = self.window()
        if not win:
            return None
        return self._find_by_class(win, "qq-msg-editor")

    def _focus_window(self) -> bool:
        """发消息前必须把 QQ 提到前台，否则鼠标点击会落到别的窗口上。"""
        win = self.window()
        if not win:
            return False
        import ctypes
        u = ctypes.windll.user32
        hwnd = win.NativeWindowHandle
        if u.GetForegroundWindow() == hwnd:
            return True
        if u.IsIconic(hwnd):
            u.ShowWindow(hwnd, 9)                 # 仅最小化时还原；SW_RESTORE 会把最大化窗口取消最大化
        # 先敲一下 Alt 再抢前台，Windows 才允许
        u.keybd_event(0x12, 0, 0, 0)
        u.SetForegroundWindow(hwnd)
        u.keybd_event(0x12, 0, 2, 0)
        for _ in range(12):
            if u.GetForegroundWindow() == hwnd:
                time.sleep(0.15)
                return True
            time.sleep(0.1)
        return False

    def msg_count(self) -> int:
        for _ in range(2):
            lst = self._msg_list()
            if not lst:
                self._list = None
                continue
            try:
                return len(lst.GetChildren())
            except Exception:
                self._list = None            # 控件失效就重新找
        return 0

    def last_item_text(self) -> str:
        msgs = self.last_messages(1)
        return msgs[0] if msgs else ""

    def _safe_click(self, control):
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        hwnd = self.window().NativeWindowHandle
        rect = control.BoundingRectangle
        if rect.right <= rect.left or rect.bottom <= rect.top:
            return False
        if u.GetForegroundWindow() != hwnd:
            return False
        # 置顶弹窗可能盖住控件中心点：中心被挡就换偏左/偏右的点再试
        cy = (rect.top + rect.bottom) // 2
        for fx in (0.5, 0.3, 0.7):
            x = int(rect.left + (rect.right - rect.left) * fx)
            if u.GetAncestor(u.WindowFromPoint(wintypes.POINT(x, cy)), 2) != hwnd:
                continue
            u.SetCursorPos(x, cy)
            time.sleep(0.05)
            u.mouse_event(0x0002, 0, 0, 0, 0)
            time.sleep(0.03)
            u.mouse_event(0x0004, 0, 0, 0, 0)
            return True
        return False

    def _phone_focus(self, name, empty=False):
        import ctypes
        self._header = None
        if self.current_chat().strip() != name:
            return False
        if ctypes.windll.user32.GetForegroundWindow() != self.window().NativeWindowHandle:
            return False
        focused = auto.GetFocusedControl()
        if not focused:
            return False
        classes = (focused.ClassName or "").split()
        if "ExEditor-qq-msg-editor" not in classes or "ProseMirror-focused" not in classes:
            return False
        if empty and "is-empty" not in classes:
            self.send_error = "输入框已有草稿"
            return False
        return True

    def _prepare_phone(self, name):
        self.send_error = "会话名为空"
        if not name:
            return False
        for attempt in range(3):
            try:
                self.reset_controls()
                if not self._focus_window():
                    self.send_error = "QQ未能获得前台"
                    continue
                if self.current_chat().strip() != name:
                    it = self._chat_item(name)
                    if it is None or name not in [s.strip() for s in self._texts(it)]:
                        self.send_error = "未找到精确会话名"
                        continue
                    if not self._safe_click(it):
                        self.send_error = "会话被遮挡或不在前台"
                        continue
                    end = time.monotonic() + 1.6
                    while time.monotonic() < end:
                        time.sleep(.10)
                        self._header = None
                        if self.current_chat().strip() == name:
                            break
                    else:
                        self.send_error = "切换会话超时"
                        continue
                self._area = self._list = None
                ed = self._editor()
                if not ed or not self._safe_click(ed):
                    self.send_error = "输入框未就绪或被遮挡"
                    continue
                time.sleep(.12)
                self.send_error = "输入框没有焦点"
                if self._phone_focus(name, empty=True):
                    self.send_error = ""
                    return True
                if self.send_error == "输入框已有草稿":
                    return False
            except Exception as exc:
                self.send_error = "定位异常:" + type(exc).__name__
            finally:
                if self.send_error:
                    self.inbox.log("手机通知定位失败", attempt=attempt+1, detail=self.send_error)
                    time.sleep(.2)
        return False

    def send_to(self, name: str, text: str, stay: bool = False) -> bool:
        name = name.strip()
        self.enter_sent = False
        try:
            if not self._prepare_phone(name):
                return False
            old_clip = auto.GetClipboardText() or ""
            try:
                self.send_error = "粘贴前焦点改变"
                auto.SetClipboardText(text)
                if not self._phone_focus(name, empty=True) or auto.GetClipboardText() != text:
                    return False
                auto.SendKeys("{Ctrl}v", interval=0.0, waitTime=0)
                self.send_error = "未确认通知已粘贴"
                for _ in range(8):
                    time.sleep(.075)
                    if not self._phone_focus(name):
                        self.send_error = "粘贴后焦点改变"
                        return False
                    focused = auto.GetFocusedControl()
                    if ("is-empty" not in (focused.ClassName or "").split()
                            and text[:16] in " ".join(self._texts(focused))):
                        break
                else:
                    return False
                if not self._phone_focus(name):
                    self.send_error = "发送前焦点改变"
                    return False
                self.enter_sent = True
                self.send_error = "已按发送键，未看到发送记录"
                auto.SendKeys("{Enter}", interval=0.0, waitTime=0)
                time.sleep(.12)
            finally:
                if auto.GetClipboardText() == text:
                    auto.SetClipboardText(old_clip)
            for _ in range(10):
                self._header = None
                if self.current_chat().strip() != name:
                    return False
                if any(text[:16] in msg for msg in self.last_messages(5)):
                    self.send_error = ""
                    return True
                time.sleep(.12)
            return False
        except Exception as exc:
            self.send_error = "发送异常:" + type(exc).__name__
            return False
        finally:
            if not stay:
                self.back_to_group()


    def back_to_group(self, tries: int = 3) -> bool:
        for _ in range(tries):
            if self.group_name in self.current_chat():
                self._area = None
                self._list = None
                self._sig = None
                return True
            self._focus_window()
            self.activate_chat(self.group_name, timeout=3.0)
            time.sleep(0.2)
        return self.group_name in self.current_chat()
