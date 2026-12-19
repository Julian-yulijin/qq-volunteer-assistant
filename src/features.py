"""Shared feature registry for the editor and listener. Rule files are data only."""
from dataclasses import dataclass
import re
from copy import deepcopy
from datetime import datetime
from urllib.parse import urlsplit
import json

VERSION = 1
MODES = ("manual", "confirm", "auto")
REGISTRY = {}


@dataclass(frozen=True)
class Feature:
    name: str
    stage: str
    fields: tuple
    help: str
    handler: object


def register(key, name, stage, fields, help_text, handler):
    if (key in REGISTRY or not re.fullmatch(r"[a-z][a-z0-9_]*",key)
            or stage not in ("activity","question","result")
            or not callable(handler) or not 0 <= len(fields) <= 3
            or any(x.name == name for x in REGISTRY.values())):
        raise ValueError("扩展定义冲突或格式错误")
    REGISTRY[key] = Feature(name,stage,tuple(fields),help_text,handler)


def compact(text):
    return re.sub(r"\s+", "", text)


def label(text):
    return re.sub(r"^[*＊]+", "", compact(text)).rstrip("？?：:")


def validate(rules):
    if not isinstance(rules,list) or len(rules)>200:
        raise ValueError("最多保存 200 条规则。")
    unique=set()
    for r in rules:
        if (not isinstance(r,dict) or set(r)!={"id","enabled","args"}
                or not isinstance(r["id"],str) or r["id"] not in REGISTRY
                or type(r["enabled"]) is not bool or not isinstance(r["args"],list)):
            raise ValueError("规则格式或功能编号无效，请检查版本。")
        spec=REGISTRY[r["id"]]
        args=r["args"]
        if len(args)!=len(spec.fields) or not all(isinstance(a,str) and 0<len(a)<=500
                and a.strip()==a and a.isprintable() for a in args):
            raise ValueError("请填写每个参数，限单行 1 至 500 个字符。")
        if r["id"] in ("answer","ask","multi","slot") and not label(args[0]):
            raise ValueError("题目不能为空。")
        if r["id"]=="short_event" and not re.fullmatch(r"[1-9][0-9]{0,3}",args[0]):
            raise ValueError("活动时长请填 1 至 9999 分钟。")
        if r["id"]=="multi":
            values=[compact(x) for x in args[1].split("|")]
            if "" in values or len(set(values))!=len(values) or len(values)<2:
                raise ValueError("多选题请用 | 分隔两个或以上不同的选项。")
        if not r["enabled"]:
            continue
        token=("题目",label(args[0])) if r["id"] in ("answer","ask","multi","slot") else (r["id"],*args)
        if token in unique:
            raise ValueError("有重复的启用规则或同一道题有多个答案。请先停用旧规则。")
        unique.add(token)
    return rules


def read_pack(path):
    if path.stat().st_size>512000:
        raise ValueError("规则包过大。")
    data=json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data,dict) or set(data)!={"version","rules"} or data["version"]!=VERSION:
        raise ValueError("请选择由自定义功能页导出的 JSON 规则包。")
    return [dict(r,enabled=False) for r in validate(data["rules"])]


def mode(cfg):
    value=cfg.get("form",{}).get("mode")
    if value is None:
        return "confirm" if cfg.get("notify",{}).get("enabled") else "manual"
    if value not in MODES:
        raise ValueError("报名方式无效，请重新选择。")
    return value


def evaluate(rules, stage, context):
    for r in rules:
        spec=REGISTRY[r["id"]]
        if r["enabled"] and spec.stage==stage:
            yield spec.handler(deepcopy(context),*r["args"])


def activity(rules,context):
    try:
        results=list(evaluate(rules,"activity",context))
        if any(v not in (None,"skip","alert","review") for v in results):
            raise ValueError()
        return next((v for v in ("skip","alert","review") if v in results),None)
    except Exception:
        print("[扩展] 活动规则异常，已改为仅提醒")
        return "alert"


def report(rules,status,fields):
    try:
        list(evaluate(rules,"result",{"status":status,"fields":fields}))
    except Exception:
        print("[扩展] 结果处理失败，未重复报名")


def question(rules,q):
    try:
        answers=[v for v in evaluate(rules,"question",q) if v is not None]
        if not answers:
            return None
        if len(answers)!=1:
            return []
        value=answers[0]
        opts=q["options"]
        if not opts and isinstance(value,str) and value.strip() and q.get("textInput"):
            return [dict(i=q["i"],kind="text",value=value)]
        wanted=value if isinstance(value,list) else [value]
        if len(wanted)>1 and not q.get("multi"):
            return []
        result=[]
        for v in wanted:
            matches=[o for o in opts if compact(o)==compact(v)]
            if not compact(v) or len(matches)!=1 or any(it["value"]==matches[0] for it in result):
                return []
            result.append(dict(i=q["i"],kind="choice",value=matches[0]))
        return result
    except Exception:
        return []


register("answer","题目 · 固定答案","question",["完整题目","答案"],
         "填空直接填入，选择题只选唯一同名项。填写完整题干，不含题号。",
         lambda q,k,v:v if label(q["label"])==label(k) else None)
register("multi","题目 · 多选","question",["完整题目","选项用 | 分隔"],
         "适用于问卷星复选题，例如 摄影|签到。选项不齐则交给本人。",
         lambda q,k,v:v.split("|") if label(q["label"])==label(k) else None)
register("ask","题目 · 留给本人","question",["完整题目"],
         "即使已填个人资料，遇到这一题也留空，阻止直接提交。",
         lambda q,k:[] if label(q["label"])==label(k) else None)
for key,title in [("skip","跳过活动"),("alert","只弹窗提醒"),("review","仅电脑手动提交")]:
    register(key,"消息包含 · "+title,"activity",["关键词"],
             "在已识别的招募全文中查找，包含此词时"+title+"。",
             lambda c,k,action=key:action if k in c["text"] else None)
register("require","消息不含 · 跳过活动","activity",["必含词"],
         "例如填 图书馆，只处理含此词的招募。多条必含词须全部满足。",
         lambda c,k:"skip" if k not in c["text"] else None)
register("location","集合地点包含 · 跳过","activity",["地点片段"],
         "在识别出的集合或活动地点中检查，例如 校外。",
         lambda c,k:"skip" if k in c["fields"].get("place","") else None)


def direct_reason(res,fields,availability):
    """Conservative checks additional to the normal time filter."""
    import filler
    if res.status!="ok" or not res.questions or not res.plan or res.unresolved:
        return "有未完成的题目"
    if not filler.slot_datetime(fields.get("time","")):
        return "活动起止时间不完整"
    if fields.get("meet_time") and (not filler.parse_point(fields["meet_time"]) or filler.parse_point(fields["meet_time"])>filler.slot_datetime(fields["time"])[0]):
        return "无法确定集合时间"
    window=filler.activity_window(fields,int(availability.get("travel_minutes",25)))
    if not window or not datetime.now()<window[0]<window[1] or window[0].date()!=window[1].date():
        return "时间不明确或已到出发时间"
    if not filler.is_available(*window,availability):
        return "活动时间冲突"
    for q in res.questions:
        if not label(q["label"]) or res.verify.get(str(q["i"]))!="ok" or not any(
                p["i"]==q["i"] for p in res.plan):
            return "有未识别、未填或未核实的题目"
    return ""


def identity(url):
    p=urlsplit(url)
    return (p.scheme,p.netloc,p.path)


import custom_features
custom_features.install(register)
