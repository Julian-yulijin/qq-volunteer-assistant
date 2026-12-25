"""把群里那条「招募」消息解析成结构化字段，用于判断时间和弹窗展示。"""
from __future__ import annotations

import re

KEY_MAP = {
    "招募": "title",
    "活动": "title",
    "活动内容": "content",
    "志愿服务内容": "content",
    "活动时间": "time",
    "服务时间": "time",
    "活动日期": "time",
    "集合时间": "meet_time",
    "集合地点": "place",
    "活动地点": "place",
    "招募人数": "count",
    "人数": "count",
    "路线": "route",
    "招募链接": "link",
    "报名链接": "link",
}

FIELD_RE = re.compile(r"【([^】]{1,10})】\s*[：:]?\s*([^|【]*)")
# 有些招募不带【】："活动时间：12.6（周日）9:00-13:00"
PLAIN_KEYS = ("招募链接|报名链接|活动时间|集合时间|集合地点|活动地点|"
              "招募人数|活动内容|志愿时长|活动日期")
PLAIN_RE = re.compile(
    r"(%s)\s*[：:]\s*([^|【\n]*?)(?=(?:%s)\s*[：:]|\n|$)" % (PLAIN_KEYS, PLAIN_KEYS))
LINK_RE = re.compile(r"https?://[^\s|，。；]+")

# 有的消息标题不是【】包裹的，值会一路吞到下一项，这里截断
CUT_MARKERS = ("招募链接", "报名链接", "路线：", "活动时间：", "集合时间：", "集合地点：",
               "活动地点：", "招募人数：", "人数：", "活动内容：", "活动：")


def cut_value(v: str) -> str:
    for mk in CUT_MARKERS:
        i = v.find(mk)
        if i > 0:
            v = v[:i]
    return v.strip(" ：:，,；;|")


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip(" ：:，,；;|")


def parse_message(text: str) -> dict:
    """输入一条消息的文本（多个元素用 | 连接也可以），返回字段字典。"""
    out: dict[str, str] = {}
    for m in FIELD_RE.finditer(text or ""):
        key, val = clean(m.group(1)), clean(m.group(2))
        if not key or not val:
            continue
        val = cut_value(val)
        if not val:
            continue
        if key in KEY_MAP:
            name = KEY_MAP[key]
            if not out.get(name):
                out[name] = val
        elif not out.get("title") and len(key) <= 8:
            out.setdefault("extra_" + key, val)
    m = LINK_RE.search(text or "")
    if m:
        out["link"] = m.group(0).rstrip("#")
    for m in PLAIN_RE.finditer(text or ""):
        key, val = clean(m.group(1)), cut_value(clean(m.group(2)))
        name = KEY_MAP.get(key)
        if name and val and not out.get(name):
            out[name] = val
    if not out.get("title"):
        out["title"] = (out.get("content") or "未命名活动")[:24]
    return out


def summary_lines(fields: dict) -> list[str]:
    """给弹窗用的展示行：时间放最前面。"""
    lines = []
    if fields.get("title"):
        lines.append(f"活动：{fields['title']}")
    if fields.get("time"):
        lines.append(f"时间：{fields['time']}   <<< 先看这里")
    if fields.get("meet_time"):
        lines.append(f"集合：{fields['meet_time']}")
    if fields.get("place"):
        lines.append(f"地点：{fields['place']}")
    if fields.get("count"):
        cnt = str(fields["count"]).strip()
        lines.append("名额：" + cnt + ("" if cnt.endswith("人") else " 人"))
    if fields.get("route"):
        lines.append(f"路线：{fields['route']}")
    if fields.get("content"):
        lines.append(f"内容：{fields['content']}")
    for k, v in fields.items():
        if k.startswith("extra_"):
            lines.append(f"{k[6:]}：{v}")
    return lines or ["（消息里没解析到结构化字段，请看浏览器里的表单）"]
