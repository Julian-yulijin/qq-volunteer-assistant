"""按 QQ 发布记录排队。只有明确成功才按链接跨消息去重。"""
from collections import deque
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import time


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def stale(stamp, now=None):
    # 参数只允许来自 QQ message__timestamp。无时间标签的连续消息按到达顺序处理。
    stamp = stamp.strip()
    match = re.fullmatch(r"(?:今天\s*)?([01]?\d|2[0-3]):([0-5]\d)", stamp)
    if match:
        now = now or datetime.now()
        age = (now.hour * 60 + now.minute - int(match[1])*60 - int(match[2])) % 1440
        return 30 < age < 1435
    if re.match(r"^(昨天|前天|星期[一二三四五六日]|周[一二三四五六日])", stamp):
        return True
    dated = re.fullmatch(r"(?:(\d{4})[/-])?(\d{1,2})[/-](\d{1,2})(?:\s+(\d\d?:\d\d))?", stamp)
    if dated:
        now = now or datetime.now()
        if (int(dated[1] or now.year), int(dated[2]), int(dated[3])) != (now.year, now.month, now.day):
            return True
        return stale(dated[4] or "", now)
    return False


class Inbox:
    def __init__(self, pattern, keyword, directory=None):
        self.pattern, self.keyword = pattern, keyword
        self.directory = Path(directory) if directory else None
        self.rows = {}
        self.processed = set()
        self.pending = deque()
        self.success = set()
        self.cancelled = set()
        self.current = {}
        self.take_existing = False
        if self.directory:
            events = self.directory / "watch.events.jsonl"
            if events.exists():
                with events.open(encoding="utf-8", errors="replace") as history:
                    for line in history:
                        if "取消" not in line and "你回了 0" not in line:
                            continue
                        try:
                            record = json.loads(line)
                            if record.get("reason","").startswith(("你回了 0", "回复0已取消", "取消已排队的同一问卷")):
                                self.cancelled.add((record["group"], record["message"], record["link"]))
                        except (ValueError, TypeError, KeyError, AttributeError):
                            continue
            file = self.directory / "confirmed.sha256"
            if file.exists():
                self.success.update(file.read_text(encoding="ascii").splitlines())

    def log(self, reason, **fields):
        data = dict(time=datetime.now().isoformat(timespec="seconds"), reason=reason, **fields)
        line = json.dumps(data, ensure_ascii=False)
        print("[监听] " + line, flush=True)
        if self.directory:
            try:
                with (self.directory / "watch.events.jsonl").open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError as exc:
                print("[日志写入失败]", type(exc).__name__)

    def ingest(self, group, records, initial=False):
        if not records:
            return
        previous = self.rows.get(group, [])
        keys = [item[0] for item in records]
        overlap = [i for i,k in enumerate(keys) if k in previous]
        # 向上翻页或历史记录重新加载时，不把前插的旧消息当作新消息。
        cutoff = max(overlap, default=-1)
        first = group not in self.rows
        self.rows[group] = keys
        for i,(key,stamp,text) in enumerate(records):
            urls = list(dict.fromkeys(m.group(0).rstrip("#") for m in self.pattern.finditer(text)))
            relevant = bool(self.keyword.search(text))
            if not urls and not relevant:
                continue
            for url in urls or [""]:
                token = (group, key, url)
                if token in self.processed:
                    continue
                self.processed.add(token)
                info = dict(group=group, message=digest(key)[:12], link=digest(url)[:12] if url else "")
                if (group,info["message"],info["link"]) in self.cancelled:
                    self.log("已放弃原消息", **info)
                elif first and not self.take_existing and (initial or not stamp or stale(stamp)):
                    self.log("启动历史" if initial else "恢复时无法确认新旧", **info)
                elif not first and i < cutoff and key not in previous:
                    self.log("前插历史", **info)
                elif not url:
                    self.log("无报名链接", **info)
                elif not relevant:
                    self.log("缺少招募关键词", **info)
                elif not (first and self.take_existing) and stale(stamp):
                    self.log("QQ发送时间已过期", **info)
                elif digest(url) in self.success:
                    self.log("已确认提交", **info)
                else:
                    self.pending.append((url, text, info, time.monotonic()))
                    self.log("进入队列", **info)

    def pop(self):
        while self.pending:
            url,text,info,when = self.pending.popleft()
            if digest(url) in self.success:
                self.log("已确认提交", **info)
            elif time.monotonic() - when > 1800:
                self.log("排队超过30分钟", **info)
            else:
                self.current = info
                self.log("开始处理", **info)
                return url,text
        return None,""

    def cancel_pending(self, url):
        kept = deque()
        for entry in self.pending:
            if entry[0] == url:
                self.log("取消已排队的同一问卷", **entry[2])
            else:
                kept.append(entry)
        self.pending = kept

    def finish(self, reason, confirmed_url=None):
        self.log(reason, **self.current)
        if confirmed_url:
            value = digest(confirmed_url)
            self.success.add(value)
            if self.directory:
                try:
                    with (self.directory / "confirmed.sha256").open("a", encoding="ascii") as f:
                        f.write(value + "\n")
                except OSError as exc:
                    self.log("成功记录写入失败", error=type(exc).__name__)


class Health:
    def __init__(self):
        self.failures = 0
        self.alarmed = False
        self.next_retry = 0
        self.next_alert = 0

    def update(self, ok, now, recover, alert, log):
        if ok:
            if self.failures:
                log("监听已恢复")
            self.__init__()
            return
        self.failures += 1
        if self.failures == 1:
            log("群消息暂不可读")
        if self.failures >= 2 and now >= self.next_retry:
            self.next_retry = now + 30
            log("刷新QQ控件并重连")
            recover()
        if self.failures >= 3 and now >= self.next_alert:
            self.alarmed = True
            self.next_alert = now + 300
            log("监听异常，需检查QQ")
            alert()
