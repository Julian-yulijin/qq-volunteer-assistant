"""最小 Chrome DevTools Protocol 客户端：启动/连接 Edge，导航、执行 JS。

只依赖 websocket-client。用于把报名页的"填写+提交"压到毫秒级。
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.request

import websocket

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_edge() -> str:
    for p in EDGE_CANDIDATES:
        if os.path.exists(p):
            return p
    raise RuntimeError("找不到 msedge.exe")


def _http_json(url: str, timeout: float = 2.0):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


class CDPError(RuntimeError):
    pass


class Browser:
    """一个 Edge 实例 + 一个受控页面。"""

    def __init__(self, port: int = 9333, profile_dir: str = ".edge-profile"):
        self.port = port
        self.profile_dir = os.path.abspath(profile_dir)
        self.base = f"http://127.0.0.1:{port}"
        self.ws = None
        self.target_id = None
        self._msg_id = 0
        self._events = []
        self._proc = None

    # ---------- 进程 ----------
    def launch(self, edge_path: str | None = None, headless: bool = False) -> None:
        exe = edge_path or find_edge()
        os.makedirs(self.profile_dir, exist_ok=True)
        args = [
            exe,
            f"--remote-debugging-port={self.port}",
            f"--user-data-dir={self.profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-popup-blocking",
            "--disable-session-crashed-bubble",
            "--disable-background-networking",
            "--window-size=1280,900",
            "about:blank",
        ]
        if headless:
            args.insert(1, "--headless=new")
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        self._popen = subprocess.Popen(args, creationflags=creationflags, close_fds=True)
        self._proc = True
        self.wait_ready()

    def wait_ready(self, timeout: float = 25.0) -> dict:
        t0 = time.time()
        last = None
        while time.time() - t0 < timeout:
            try:
                info = _http_json(self.base + "/json/version", timeout=1.0)
                if info.get("webSocketDebuggerUrl"):
                    return info
            except Exception as e:  # 端口还没起来
                last = e
            time.sleep(0.1)
        raise CDPError(f"Edge 调试端口 {self.port} 未就绪: {last}")

    @staticmethod
    def is_running(port: int = 9333) -> bool:
        try:
            _http_json(f"http://127.0.0.1:{port}/json/version", timeout=0.6)
            return True
        except Exception:
            return False

    # ---------- 目标 ----------
    def targets(self) -> list[dict]:
        return _http_json(self.base + "/json/list")

    def connect_page(self, url_hint: str | None = None) -> dict:
        pages = [t for t in self.targets() if t.get("type") == "page"]
        if not pages:
            _http_json(self.base + "/json/new?about:blank", timeout=3.0)
            pages = [t for t in self.targets() if t.get("type") == "page"]
        if not pages:
            raise CDPError("没有可用的页面目标")
        page = pages[0]
        if url_hint:
            for p in pages:
                if url_hint in (p.get("url") or ""):
                    page = p
                    break
        self.target_id = page["id"]
        self._ws_connect(page["webSocketDebuggerUrl"])
        return page

    def _ws_connect(self, ws_url: str) -> None:
        self.ws = websocket.create_connection(ws_url, timeout=10.0, suppress_origin=True)
        self._msg_id = 0

    def close(self) -> None:
        try:
            if self.ws:
                self.ws.close()
        except Exception:
            pass
        self.ws = None

    def shutdown(self) -> None:
        """关掉本实例控制的 Edge（只在本进程启动过时才动）。"""
        self.close()
        if not self._proc:
            return
        try:
            self.send("Browser.close", {}, timeout=3.0)
        except Exception:
            pass
        time.sleep(0.6)
        try:
            if self._popen and self._popen.poll() is None:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(self._popen.pid)],
                                   capture_output=True)
                else:
                    self._popen.kill()
        except Exception:
            pass
        self._proc = None

    # ---------- RPC ----------
    def send(self, method: str, params: dict | None = None, timeout: float = 15.0):
        if not self.ws:
            raise CDPError("未连接页面")
        self._msg_id += 1
        mid = self._msg_id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.ws.settimeout(max(0.05, deadline - time.time()))
            try:
                raw = self.ws.recv()
            except websocket.WebSocketTimeoutException:
                break
            if not raw:
                continue
            msg = json.loads(raw)
            if msg.get("id") == mid:
                if "error" in msg:
                    raise CDPError(f"{method}: {msg['error']}")
                return msg.get("result", {})
            if "method" in msg:
                self._events.append(msg)
                if len(self._events) > 200:
                    self._events = self._events[-100:]
        raise CDPError(f"{method} 超时")

    def eval(self, expression: str, timeout: float = 15.0, await_promise: bool = False):
        r = self.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
                "userGesture": True,
            },
            timeout=timeout,
        )
        if "exceptionDetails" in r:
            raise CDPError(f"JS 异常: {r['exceptionDetails'].get('text')} "
                           f"{r['exceptionDetails'].get('exception', {}).get('description', '')}")
        return r.get("result", {}).get("value")

    # ---------- 页面操作 ----------
    def navigate(self, url: str, timeout: float = 12.0) -> None:
        self.send("Page.enable", {}, timeout=3.0)
        self.send("Page.navigate", {"url": url}, timeout=timeout)

    def wait_for(self, js_condition: str, timeout: float = 8.0, interval: float = 0.03) -> bool:
        """轮询一个返回真值的 JS 表达式。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if self.eval(js_condition, timeout=2.0):
                    return True
            except CDPError:
                pass
            time.sleep(interval)
        return False

    def wait_ready_state(self, timeout: float = 12.0) -> bool:
        return self.wait_for("document.readyState === 'complete'", timeout=timeout, interval=0.03)

    # ---------- 存活检查与自愈 ----------
    def ping(self) -> bool:
        try:
            return self.eval("1+1", timeout=3.0) == 2
        except Exception:
            return False

    def revive(self, headless: bool = False) -> bool:
        """连接断了就重连；浏览器没了就重新拉起。"""
        try:
            self.close()
        except Exception:
            pass
        try:
            if not Browser.is_running(self.port):
                self.launch(headless=headless)
            else:
                self.wait_ready(timeout=8)
            self.connect_page()
            return True
        except Exception:
            return False

    # ---------- 真实输入（给 React/Vue 这类表格用） ----------
    def click_xy(self, x: float, y: float) -> None:
        p = {"x": x, "y": y}
        self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", **p}, timeout=5)
        self.send("Input.dispatchMouseEvent", {"type": "mousePressed", "button": "left",
                                               "clickCount": 1, **p}, timeout=5)
        self.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "button": "left",
                                               "clickCount": 1, **p}, timeout=5)

    def insert_text(self, text: str) -> None:
        self.send("Input.insertText", {"text": text}, timeout=5)

    def press(self, key: str, vk: int) -> None:
        self.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "code": key,
                                             "windowsVirtualKeyCode": vk}, timeout=5)
        self.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": key,
                                             "windowsVirtualKeyCode": vk}, timeout=5)

    def window_id(self):
        try:
            r = self.send("Browser.getWindowForTarget", {"targetId": self.target_id}, timeout=5)
            return r.get("windowId")
        except Exception:
            return None

    def docs_login_ok(self) -> bool:
        """腾讯文档登录态是否有效：看 docs.qq.com 的 uid / DOC_SID 及其过期时间。"""
        try:
            r = self.send("Storage.getCookies", {}, timeout=10)
        except Exception:
            return True                    # 查不到就不误报
        now = time.time()
        got = {c["name"]: c for c in r.get("cookies", [])
               if "docs.qq.com" in (c.get("domain") or "")}
        for name in ("uid", "DOC_SID"):
            c = got.get(name)
            if not c:
                return False
            exp = c.get("expires", -1)
            if isinstance(exp, (int, float)) and exp > 0 and exp < now:
                return False
        return True

    def minimize_window(self) -> bool:
        wid = self.window_id()
        if wid is None:
            return False
        try:
            self.send("Browser.setWindowBounds",
                      {"windowId": wid, "bounds": {"windowState": "minimized"}}, timeout=5)
            return True
        except Exception:
            return False

    def ensure_visible(self) -> bool:
        """确保有窗口且不是最小化。

        最小化时 Chromium 不派发真实鼠标/键盘事件；浏览器失去窗口时更是直接超时。
        """
        wid = self.window_id()
        if wid is None:
            return False
        try:
            self.send("Browser.setWindowBounds",
                      {"windowId": wid, "bounds": {"windowState": "normal"}}, timeout=5)
            return True
        except Exception:
            return False

    def restore_window(self) -> bool:
        return self.ensure_visible()
