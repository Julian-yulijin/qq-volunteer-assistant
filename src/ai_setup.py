"""Paste-only AI setup. No network, execution, settings file writes or QQ access."""
import json
import tkinter as tk
from tkinter import ttk, messagebox
import features


def unique(pairs):
    out={}
    for key,value in pairs:
        if key in out:
            raise ValueError("存在重复字段，请让 AI 合并后重试。")
        out[key]=value
    return out


def parse(text,days,fields,ranges,existing):
    text=text.strip().lstrip("\ufeff")
    if len(text)>64000:
        raise ValueError("草稿过长，请分批配置。")
    if text.startswith(("\x60\x60\x60json\n","\x60\x60\x60\n")) and text.endswith("\x60\x60\x60"):
        text=text.split("\n",1)[1][:-3]
    data=json.loads(text,object_pairs_hook=unique)
    if (not isinstance(data,dict) or type(data.get("version")) is not int
            or data["version"]!=1 or len(data)<2 or
            set(data)-{"version","groups","profile","week","travel","mode","rules"}):
        raise ValueError("草稿版本或字段错误。请复制助手提供的提示词重新生成。")
    def clean(value):
        return isinstance(value,str) and 0<len(value)<=200 and value.strip()==value and value.isprintable()
    summary=[]
    if "groups" in data:
        g=data["groups"]
        if (not isinstance(g,list) or not g or not all(clean(v) for v in g)
                or len(set(g))!=len(g) or "我的手机" in g):
            raise ValueError("群名应为互不重复的非空文字，第一项是主群。")
        summary.append(f"替换全部监听群（{len(g)} 个）")
    if "profile" in data:
        p=data["profile"]
        if not isinstance(p,dict) or not p or any(k not in fields or not clean(v) for k,v in p.items()):
            raise ValueError("报名资料字段或内容有误。学号等请用带双引号的文字。")
        summary.append("更新资料项  "+"、".join(p))
    if "week" in data:
        week=data["week"]
        if not isinstance(week,dict) or set(week)-set(days):
            raise ValueError("时间表应使用周一至周日作为键。")
        for day,value in week.items():
            if not clean(value) or not ranges(value):
                raise ValueError(day+" 的空闲时间无效。")
        summary.append("替换整周，其他天没空  "+"、".join(week) if week else "清空课表，所有时段均不限")
    if "travel" in data:
        if type(data["travel"]) is not int or not 0<=data["travel"]<=240:
            raise ValueError("路程请填 0 到 240 的整数。")
        summary.append(f"路程  {data['travel']} 分钟")
    if "mode" in data and data["mode"] not in features.MODES:
        raise ValueError("报名模式应为 manual、confirm 或 auto。")
    if data.get("mode")=="confirm":
        summary.append("确认后提交，会发 QQ 通知，等待回复或 F8")
    else:
        summary.append("仅预填。直接提交须本人在第四页另选")
    if "rules" in data:
        rules=data["rules"]
        if not isinstance(rules,list) or not rules or not all(isinstance(r,dict) and set(r)=={"id","args"} for r in rules):
            raise ValueError("每条规则只允许 id 和 args。")
        data["rules"]=[dict(r,enabled=False) for r in rules]
        features.validate(existing+data["rules"])
        summary.append(f"追加 {len(rules)} 条停用规则，需在第五页核对并启用")
    return data,"\n".join(summary)


def apply(data,groups,profile,week,travel,mode,editor,days):
    def put(field,value):
        field.delete(0,"end")
        field.insert(0,str(value))
    if "groups" in data:
        groups.delete("1.0","end")
        groups.insert("1.0","\n".join(data["groups"]))
    for k,v in data.get("profile",{}).items():
        put(profile[k],v)
    if "week" in data:
        for day,field in zip(days,week):
            put(field,data["week"].get(day,""))
    if "travel" in data:
        put(travel,data["travel"])
    mode.set("confirm" if data.get("mode")=="confirm" else "manual")
    if "rules" in data:
        editor.update(editor.items+data["rules"],len(editor.items))


def show(win,root,days,ranges,groups,profile,week,travel,mode,editor):
    dlg=tk.Toplevel(win)
    dlg.title("AI 辅助配置")
    dlg.transient(win)
    dlg.grab_set()
    frame=ttk.Frame(dlg,padding=18)
    frame.pack(fill="both",expand=True)
    def note(text):
        ttk.Label(frame,text=text,wraplength=530,justify="left").pack(anchor="w",pady=5)
    note("1　复制提示词，粘贴给 DSH 或其他 AI，按需回答。助手不会自动联网发送资料。群名和个人信息可以留到本机填写。")
    def copy():
        try:
            prompt=(root/"AI一键配置提示词.txt").read_text(encoding="utf-8-sig")
            dlg.clipboard_clear()
            dlg.clipboard_append(prompt)
            button.configure(text="已复制，请在 AI 对话中按 Ctrl + V")
        except (OSError,tk.TclError):
            messagebox.showerror("复制失败","请打开文件夹中的 AI一键配置提示词.txt 手动复制。",parent=dlg)
    button=ttk.Button(frame,text="复制提示词",command=copy)
    button.pack(anchor="w")
    note("2　把 AI 返回的 JSON 草稿粘贴到下面。请勿粘贴密码、验证码或聊天记录。")
    box=tk.Text(frame,width=69,height=10,wrap="word",undo=True)
    box.pack(fill="both",expand=True)
    note("3　检查后只填入设置窗口。已有资料按字段更新，群名和整周时间如提供则整体替换。未选确认模式时回到仅预填。")
    def preview():
        try:
            data,info=parse(box.get("1.0","end"),days,profile,ranges,editor.items)
        except (ValueError,RecursionError) as e:
            messagebox.showerror("草稿未导入",str(e),parent=dlg)
            return
        if messagebox.askyesno("核对将要修改的设置",info+"\n\n填入设置窗口？尚不会写入文件。",parent=dlg,default="no"):
            apply(data,groups,profile,week,travel,mode,editor,days)
            dlg.destroy()
            messagebox.showinfo("已填入，尚未保存","请逐页核对群名、资料、时间和报名方式，确认第五页规则后点「保存设置」。如想放弃，请直接关闭设置窗口并重新打开。",parent=win)
    ttk.Button(frame,text="检查草稿并预览",command=preview).pack(side="right")
    ttk.Button(frame,text="取消",command=dlg.destroy).pack(side="right",padx=6)
