"""面向首次使用者的 Windows 设置与启动入口。"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"src"))
import features
import ai_setup
from feature_editor import Editor
SETTINGS = ROOT / "config.json"
TEMPLATE = ROOT / "config.example.json"
DAYS = ["周一","周二","周三","周四","周五","周六","周日"]
FIELDS = {"姓名":["姓名"], "学号":["学号"], "手机号":["手机号码","手机号","手机","联系电话"],
          "QQ 号":["QQ号","QQ号码"], "学院":["学院","书院"], "班级":["班级"],
          "性别":["性别"], "政治面貌":["政治面貌"]}


def ranges(text):
    result = []
    for piece in text.replace("，",",").split(","):
        if not piece.strip():
            continue
        pair = [x.strip() for x in piece.split("-")]
        if len(pair)!=2 or not all(re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", x) for x in pair) or pair[0]>=pair[1]:
            raise ValueError("时间请写成 09:00-11:30,14:00-17:30，结束时间须晚于开始时间。")
        result.append(pair)
    return result


def build(old, groups, profile, week, travel, phone, appearance):
    names = list(dict.fromkeys(line.strip() for line in groups.splitlines() if line.strip()))
    if not names or "我的手机" in names:
        raise ValueError("请填写真实的 QQ 群名，每行一个。请勿填写“我的手机”。")
    if not travel.isdigit() or not 0<=int(travel)<=240:
        raise ValueError("路程请填 0 至 240 之间的整数分钟。")
    cfg = json.loads(json.dumps(old))
    cfg["qq"].update(group_name=names[0], groups=names)
    cfg["notify"].update(enabled=phone,chat_name="我的手机")
    cfg["availability"].update(travel_minutes=int(travel),appearance=appearance,
        weekly=[{"days":[i],"ranges":ranges(t)} for i,t in enumerate(week,1) if t.strip()])
    known = [names for names in FIELDS.values()]
    rules = [r for r in cfg["form"]["rules"] if r.get("match") not in known]
    for key,value in profile.items():
        if value.strip():
            rules.append({"match":FIELDS[key],"type":"choice" if key in ("学院","性别") else "text","value":value.strip()})
    cfg["form"]["rules"]=rules
    return cfg


def agent_input(raw):
    if len(raw)>256000:
        raise ValueError("草稿太长")
    return ai_setup.parse(raw.decode("utf-8-sig"),DAYS,FIELDS,ranges,[])


def main(draft=None):
    win=tk.Tk()
    win.title("QQ 志愿报名助手  ·  1.4.0")
    win.geometry("780x640")
    win.minsize(680,590)
    style=ttk.Style()
    style.configure("TLabel",font=("Microsoft YaHei UI",10))
    style.configure("TButton",padding=(6,6))
    try:
        cfg=json.loads((SETTINGS if SETTINGS.exists() else TEMPLATE).read_text(encoding="utf-8-sig"))
        features.validate(cfg.get("features",[]))
        current_mode=features.mode(cfg)
    except Exception as exc:
        messagebox.showerror("读取设置失败",f"{exc}\n请备份 config.json 并按说明恢复。")
        win.destroy()
        return 1
    layout=ttk.Frame(win,padding=14)
    layout.pack(fill="both",expand=True)
    header=ttk.Frame(layout)
    header.pack(fill="x")
    ttk.Button(header,text="AI 辅助配置",command=lambda:ai_setup.show(
        win,ROOT,DAYS,ranges,groups,profile,week,travel,mode,editor)).pack(side="right")
    ttk.Label(header,text="QQ 志愿报名助手",font=("Microsoft YaHei UI",16,"bold")).pack(anchor="w")
    ttk.Label(layout,text="填写群名 → 保存设置 → 启动 QQ 并打开主群 → 环境检查 → 开始监听").pack(anchor="w",pady=5)
    tabs=ttk.Notebook(layout)
    tabs.pack(fill="both",expand=True)
    pages=[]
    for title in ["  1  监听群  ","  2  报名资料  ","  3  空闲时间  ","  4  报名方式  ","  5  自定义功能  "]:
        page=ttk.Frame(tabs,padding=10)
        tabs.add(page,text=title)
        pages.append(page)
    def line(page,text):
        ttk.Label(page,text=text,wraplength=485,justify="left").pack(anchor="w",pady=4)
    def entry(page,label,value):
        row=ttk.Frame(page)
        row.pack(fill="x",pady=2)
        ttk.Label(row,text=label,width=12).pack(side="left")
        field=ttk.Entry(row)
        field.pack(side="left",fill="x",expand=True)
        field.insert(0,str(value))
        return field
    first,details,schedule,options,extra=pages
    editor=Editor(extra,cfg.get("features",[]))
    line(first,"要监听的 QQ 群名，每行一个。第一行是主群。请只填写你信任的群。")
    groups=tk.Text(first,height=4,width=35,font=("Microsoft YaHei UI",10))
    groups.pack(fill="x")
    groups.insert("1.0","\n".join(cfg["qq"]["groups"]))
    line(first,"开始前请从托盘退出 QQ，再点下面的「启动 QQ」。登录后打开主群，保持群会话在左侧可见。")
    line(first,"监听会切换 QQ 会话、移动鼠标。填表可能把资料传给问卷网站，即使还没有点提交。")
    line(details,"全部可留空。资料明文保存在此文件夹的 config.json 中，请勿分享。")
    profile={}
    for key,names in FIELDS.items():
        value=next((r["value"] for r in cfg["form"]["rules"] if r["match"]==names),"")
        profile[key]=entry(details,key,value)
    av=cfg["availability"]
    line(schedule,"示例 09:00-11:30,14:00-17:30。全空表示不限时间。只要填写一天，其余空白日均视为没空。")
    week=[]
    for i,day in enumerate(DAYS,1):
        val=",".join("-".join(slot) for item in av["weekly"] if i in item["days"] for slot in item["ranges"])
        week.append(entry(schedule,day,val))
    travel=entry(schedule,"路程（分钟）",av["travel_minutes"])
    mode=tk.StringVar(value=current_mode)
    appearance=tk.BooleanVar(value=av.get("appearance",False))
    line(options,"请选择一种报名方式。默认由本人在网页上提交。")
    for value,text in zip(features.MODES,[
        "仅预填 · 在电脑上核对并手动提交",
        "确认后提交 · QQ「我的手机」回复 1 或按 F8 提交，回复 0 取消",
        "直接提交 · 符合条件时不再询问，无法核实时转电脑手动处理"]):
        ttk.Radiobutton(options,text=text,variable=mode,value=value).pack(anchor="w",pady=4)
    line(options,"只有确认模式发送手机通知。直接提交可能产生真实报名，请只监听可信群，并遵守活动规则。")
    ttk.Separator(options).pack(fill="x",pady=6)
    ttk.Checkbutton(options,text="我符合指定的发色、着装和言行要求，对该题回答“能”",variable=appearance).pack(anchor="w",pady=6)
    line(options,"只有你确认符合要求时才勾。其他题目可在「5 自定义功能」逐条设置。")
    consent_opt=tk.BooleanVar(value=cfg["notify"].get("consent_on_one") is True)
    ttk.Checkbutton(options,text="回复 1 时，同意并勾选本次报名所需的隐私政策及信息收集授权",
                    variable=consent_opt).pack(anchor="w",pady=4)
    line(options,"仅在确认后提交模式生效。若要逐份阅读条款，请保持关闭。")
    def save(silent=False):
        nonlocal cfg
        try:
            candidate=build(cfg,groups.get("1.0","end"),{k:v.get() for k,v in profile.items()},
                            [f.get() for f in week],travel.get().strip(),mode.get()=="confirm",appearance.get())
            candidate["form"]["mode"]=mode.get()
            candidate["notify"]["consent_on_one"]=consent_opt.get()
            candidate["features"]=features.validate(editor.items)
            temp=SETTINGS.with_suffix(".tmp")
            temp.write_text(json.dumps(candidate,ensure_ascii=False,indent=2),encoding="utf8")
            temp.replace(SETTINGS)
            cfg=candidate
            win.title("QQ 志愿报名助手  ·  1.4.0")
        except (ValueError,OSError) as exc:
            messagebox.showerror("未保存",str(exc))
            return False
        if not silent:
            messagebox.showinfo("设置已保存","下次开始监听时生效。已经运行的监听需要先停止。")
        return True
    def launch(command):
        if not save(True):
            return
        if command=="watch" and mode.get()=="auto":
            if not messagebox.askyesno("确认本次直接提交","监听期间，符合条件的活动会真实提交，不再等你确认。请核对群名、空闲时间和所有预设答案。\n遇到无法核实的表单请在电脑处理。确定启动吗？",default="no"):
                return
            command="watch-auto"
        if command=="watch" and not messagebox.askokcancel("确认监听","仅监听自己信任的群。问卷打开后会填写你已保存的资料。请勿重复启动。\n要停止，请在新出现的窗口按 Ctrl+C。"):
            return
        subprocess.Popen([sys.executable,"-B",__file__,"--run",command],cwd=ROOT,
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
    def start_qq():
        exe=Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"Tencent/QQNT/QQ.exe"
        if not exe.exists():
            chosen=filedialog.askopenfilename(title="选择已安装的 QQ.exe",filetypes=[("QQ","QQ.exe")])
            if not chosen:return
            exe=Path(chosen)
        try:
            subprocess.Popen([str(exe),"--force-renderer-accessibility"])
        except OSError as exc:
            messagebox.showerror("QQ 启动失败",str(exc))
    bar=ttk.Frame(layout)
    bar.pack(fill="x",pady=8)
    for label,action in [("启动 QQ",start_qq),("保存设置",save),
          ("环境检查",lambda:launch("check")),("开始监听",lambda:launch("watch")),("使用说明",lambda:os.startfile(ROOT/"使用说明.html"))]:
        ttk.Button(bar,text=label,width=9,command=action).pack(side="left",expand=True)
    if draft is not None:
        data,summary=draft
        try:
            features.validate(editor.items+data.get("rules",[]))
        except ValueError as exc:
            messagebox.showerror("未导入",str(exc),parent=win)
            win.destroy()
            return 2
        if not messagebox.askyesno("Agent 配置预览",summary+"\n\n只填入窗口，核对后再保存。继续吗？",parent=win,default="no"):
            win.destroy()
            return 0
        ai_setup.apply(data,groups,profile,week,travel,mode,editor,DAYS)
        win.title("Agent 草稿 · 尚需核对五页设置并保存")
    if sys.argv[1:]==["--gui-smoke"]:
        win.after(600,win.destroy)
    win.mainloop()
    return 0


if __name__=="__main__":
    if sys.argv[1:2]==["--run"] and sys.argv[2:] in (["check"],["watch"],["watch-auto"]):
        command=sys.argv[2]
        try:
            args=["watch","--direct"] if command=="watch-auto" else [command]
            status=subprocess.call([sys.executable,"-B","src/main.py",*args],cwd=ROOT)
            print("\n运行结束。" if status==0 else "\n有项目未通过，请查看上面的提示和使用说明。")
            input("按回车关闭这个窗口。")
        except KeyboardInterrupt:
            status=0
        sys.exit(status)
    if sys.argv[1:] in (["--agent-check"],["--agent-preview"]):
        try:
            draft=agent_input(sys.stdin.buffer.read(256001))
        except (ValueError,RecursionError) as exc:
            print("草稿未通过校验",type(exc).__name__)
            sys.exit(2)
        if sys.argv[1]=="--agent-check":
            print("OK")
            sys.exit(0)
        sys.exit(main(draft))
    sys.exit(main())
