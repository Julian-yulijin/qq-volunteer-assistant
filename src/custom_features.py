"""本地开发接口。只在此处注册可信代码，规则包不能导入 Python。"""


def install(register):
    register("slot","题目 · 按空闲时间选场次","question",["完整题目"],
             "只选能识别月、日、起止时间的最早合适场次。请先填写每周空闲时间。",slot)
    register("short_event","时长超过 · 仅提醒","activity",["最长分钟数"],
             "例如填 120。超过两小时或无法判断活动时长时只弹窗，不开网页。",short_event)
    register("success_sound","报名成功 · 提示音","result",[],
             "监听期间，助手识别到成功页时播放 Windows 提示音。",success_sound)


def short_event(context,minutes):
    from filler import slot_datetime
    span=slot_datetime(context["fields"].get("time",""))
    if not span or (span[1]-span[0]).total_seconds()>60*int(minutes):
        return "alert"


def success_sound(context):
    if context["status"]=="submitted":
        import winsound
        winsound.MessageBeep(winsound.MB_OK)


def slot(q,title):
    from datetime import datetime, timedelta
    import filler
    from features import label
    if label(q["label"])!=label(title):
        return None
    av=q["availability"]
    if not av.get("weekly"):
        return []
    choices=[]
    for option in q["options"]:
        span=filler.slot_datetime(option)
        if span:
            start,end=span
            leave=start-timedelta(minutes=int(av.get("travel_minutes",25)))
            if leave.date()==end.date() and leave>datetime.now() and filler.is_available(leave,end,av):
                choices.append((start,option))
    choices.sort()
    if not choices or (len(choices)>1 and choices[0][0]==choices[1][0]):
        return []
    return choices[0][1]
