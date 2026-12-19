"""Rule editor shared by built-in and locally registered features."""
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
import json
import features


class Editor:
    def __init__(self,page,items):
        self.page=page
        self.items=list(items)
        ttk.Label(page,text="添加后点底部「保存设置」，下次开始监听生效。双击一行可编辑。").pack(anchor="w")
        table=ttk.Frame(page)
        table.pack(fill="both",expand=True,pady=6)
        self.view=ttk.Treeview(table,columns=("use","name","params"),show="headings",
                               selectmode="browse",height=6)
        for key,title,width in zip(self.view["columns"],["状态","功能","条件 / 内容"],[58,195,210]):
            self.view.heading(key,text=title)
            self.view.column(key,width=width,minwidth=45,stretch=key=="params")
        scroll=ttk.Scrollbar(table,command=self.view.yview)
        self.view.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        self.view.pack(fill="both",expand=True)
        self.view.bind("<Double-1>",lambda e:self.edit(self.index()) if self.index()!=None else None)
        bar=ttk.Frame(page)
        bar.pack(fill="x")
        for name,cmd in [("添加",lambda:self.edit(None)),("编辑",lambda:self.act("edit")),
                         ("启用/停用",lambda:self.act("toggle")),("删除",lambda:self.act("remove")),
                         ("导入",self.load),("导出",self.export)]:
            ttk.Button(bar,text=name,command=cmd,width=8).pack(side="left",expand=True)
        ttk.Label(page,text="规则包只含本页功能和参数，可能含个人答案。导入后默认停用。",wraplength=500).pack(anchor="w",pady=6)
        self.draw()

    def index(self):
        rows=self.view.selection()
        return int(rows[0]) if rows else None

    def draw(self,i=0):
        self.view.delete(*self.view.get_children())
        for n,r in enumerate(self.items):
            spec=features.REGISTRY[r["id"]]
            params=r["args"][:1] if spec.stage=="question" else r["args"]
            self.view.insert("","end",iid=str(n),values=("启用" if r["enabled"] else "停用",spec.name," / ".join(params)))
        if self.items:
            k=str(min(i,len(self.items)-1))
            self.view.selection_set(k)
            self.view.see(k)

    def update(self,items,i):
        features.validate(items)
        self.items=items
        self.draw(i)

    def act(self,op):
        i=self.index()
        if i is None:
            return messagebox.showinfo("自定义功能","请先添加或选中一条规则。")
        items=list(self.items)
        if op=="edit":
            return self.edit(i)
        if op=="remove":
            if not messagebox.askyesno("删除","删除选中的这条规则？"):
                return
            items.pop(i)
        else:
            items[i]=dict(items[i],enabled=not items[i]["enabled"])
        try:
            self.update(items,i)
        except ValueError as e:
            messagebox.showerror("未修改",str(e))

    def edit(self,i):
        dlg=tk.Toplevel(self.page)
        dlg.title("添加功能" if i is None else "编辑功能")
        dlg.transient(self.page.winfo_toplevel())
        dlg.grab_set()
        box=ttk.Frame(dlg,padding=18)
        box.pack(fill="both",expand=True)
        old=self.items[i] if i is not None else None
        keys=list(features.REGISTRY)
        select=ttk.Combobox(box,width=45,state="readonly",values=[s.name for s in features.REGISTRY.values()])
        select.pack(fill="x")
        select.current(keys.index(old["id"]) if old else 0)
        form=ttk.Frame(box)
        form.pack(fill="x",pady=10)
        inputs=[]
        def change(event=None):
            for w in form.winfo_children():
                w.destroy()
            inputs.clear()
            key=keys[select.current()]
            spec=features.REGISTRY[key]
            ttk.Label(form,text=spec.help,wraplength=390).pack(anchor="w",pady=6)
            for n,title in enumerate(spec.fields):
                ttk.Label(form,text=title).pack(anchor="w")
                field=ttk.Entry(form,width=54)
                field.pack(fill="x",pady=(2,8))
                if old and old["id"]==key:
                    field.insert(0,old["args"][n])
                inputs.append(field)
        change()
        select.bind("<<ComboboxSelected>>",change)
        enabled=tk.BooleanVar(dlg,value=old["enabled"] if old else True)
        ttk.Checkbutton(box,text="启用这条规则",variable=enabled).pack(anchor="w")
        def apply():
            item=dict(id=keys[select.current()],args=[f.get().strip() for f in inputs],enabled=enabled.get())
            data=list(self.items)
            index=len(data) if i is None else i
            data[index:index+1]=[item]
            try:
                self.update(data,index)
            except ValueError as e:
                return messagebox.showerror("未添加",str(e),parent=dlg)
            dlg.destroy()
        ttk.Button(box,text="确定",command=apply).pack(side="right",pady=8)
        ttk.Button(box,text="取消",command=dlg.destroy).pack(side="right",padx=8)

    def load(self):
        name=filedialog.askopenfilename(filetypes=[("规则包","*.json")])
        if not name:return
        try:
            items=features.read_pack(Path(name))
            self.update(self.items+items,len(self.items))
            messagebox.showinfo("已导入",f"新增 {len(items)} 条停用规则。请逐条编辑核对后再启用。")
        except (OSError,ValueError,RecursionError) as e:
            messagebox.showerror("导入失败",str(e))

    def export(self):
        if not messagebox.askyesno("导出全部规则","包含停用的规则、关键词和答案。请勿分享私人内容。继续吗？"):
            return
        name=filedialog.asksaveasfilename(filetypes=[("规则包","*.json")],defaultextension=".json",
                                          initialfile="我的规则.json")
        if not name:return
        path=Path(name)
        if path.suffix.lower()!=".json" or path.name.lower().startswith("config"):
            return messagebox.showerror("请选择其他文件","请另存为独立的 JSON 文件，不要覆盖助手设置。")
        try:
            path.write_text(json.dumps(dict(version=features.VERSION,rules=self.items),ensure_ascii=False,indent=2),encoding="utf8")
        except OSError as e:
            messagebox.showerror("导出失败",str(e))
