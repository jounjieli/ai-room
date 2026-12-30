"""One local request from the Windows management window. No shell, raw CLI or token input."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import room_control as ctl
sys.path.insert(0, str(ctl.ROOT / "core"))
import ai_room as core

APP = {"codex": "Codex", "claude": "Claude"}
ID = re.compile(r"[0-9]{15,22}")
TOKEN = re.compile(r"[\w-]{20,}\.[\w-]{4,}\.[\w-]{20,}")
MARK = re.compile("[a-f0-9]{16,64}")
SIMPLE = {"progress": ["status"], "diagnose": ["room-status"], "helper": ["manager"],
          "invite": ["invite-url"], "second": ["check", "--flow", "second"]}
DO = {"begin": "begin", "token": "token-window", "start": "start", "keep": "keep",
      "repairShortcut": "shortcut", "repoint": "repoint", "channel": "channel",
      "relayCheck": "relay-check"}
READ = {"progress", "diagnose", "helper", "invite", "helperPlan", "removePlan", "legacy",
        "compare", "wake", "watchRemoval", "startPlan"}


class Problem(ValueError):
    pass


def require(valid, message="選項不正確，請重新檢查。"):
    if not valid:
        raise Problem(message)


def clean(text):
    if not isinstance(text, (str, float, int)):
        return ""
    return TOKEN.sub("〔已遮蔽〕", str(text)).replace("\x00", "")[:4000]


def result(message, state="done"):
    return dict(ok=True, state=state, message=clean(message), rows=[], actions=[])


def add(out, label, value):
    if value is not None and value != "":
        out["rows"].append(dict(label=clean(label), value=clean(value)))


def action(out, text, op, **kw):
    item = dict(label=clean(text), op=op, **kw)
    if item not in out["actions"]:
        out["actions"].append(item)


def rows(out, data, prefix=""):
    for pair in data or []:
        if isinstance(pair, list) and len(pair) == 2:
            add(out, prefix + clean(pair[0]), pair[1])


def call(root, args, legacy=False, python=None):
    script = root / "lib" / ("plugin_life.py" if legacy else "plugin_setup.py")
    env = {k:v for k,v in os.environ.items() if k not in
           ("AI_ROOM_HOOK", "CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_HOST_SESSION_ID")}
    proc = subprocess.run([str(python or sys.executable), "-I", "-B", "-X", "utf8", str(script), *args],
                          cwd=str(script.parent), env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=900 if args[0]=="removal" else 360)
    try:
        data = json.loads(proc.stdout.decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        raise Problem("未讀到完整的外掛結果。請先重新檢查，避免重做已生效的操作。")
    require(isinstance(data, dict) and not (data.get("facts") or {}).get("error"),
            "外掛未傳回可確認的結果，請回原設定面板查看。")
    require(proc.returncode == 0 or data.get("state") in ("blocked", "stuck"),
            "外掛沒有完成操作。請先重新檢查。")
    return data


def command(req):
    op, side = req["op"], req["side"]
    require(side in APP)
    val, mark = req.get("value", ""), req.get("mark", "")
    require(isinstance(val, str) and not TOKEN.search(val) and len(val) <= 256, "不要在管理中心貼金鑰。")
    require(op in READ or req.get("confirmed") is True, "未確認變更。")
    if op in SIMPLE:
        argv = SIMPLE[op].copy()
    elif op in DO:
        argv = ["do", DO[op]]
    elif op in ("check1", "check2", "check4", "check5", "check6", "check8"):
        argv = ["check", "--step", op[-1]]
    elif op == "handover":
        argv = ["do", "begin", "--handover"]
    elif op in ("guild", "useChannel"):
        match = re.fullmatch(r"https://(?:www\.)?discord\.com/channels/([0-9]{15,22})/([0-9]{15,22})/?", val)
        require(match or ID.fullmatch(val), "請填 Discord 的頻道連結或數字編號。")
        if op == "guild":
            argv = ["do", "guild", "--guild-id", match[1] if match else val]
        else:
            argv = ["do", "channel", "--channel-id", match[2] if match else val]
            if match:
                argv += ["--in-guild", match[1]]
    elif op == "fresh":
        require(re.fullmatch(r"[a-f0-9]{16}",mark))
        argv = ["do","channel","--give-up",mark]
    elif op == "owner":
        require(ID.fullmatch(val))
        argv = ["do", "confirm-owner", "--user", val]
    elif op == "switch":
        require(MARK.fullmatch(mark))
        argv = ["do", "switch-bot", "--from", mark]
    elif op in ("relayKeep", "relayDrop"):
        require(ID.fullmatch(val) and MARK.fullmatch(mark))
        argv = ["do", "relay-ask", "--id", val, "--mark", mark, "--keep" if op == "relayKeep" else "--drop"]
    elif op in ("helperPlan", "helperApply"):
        require(val in ("claude", "codex", "off"))
        argv = ["manager", "--to", val]
    elif op == "tidy":
        require(MARK.fullmatch(mark))
        argv = ["manager", "--tidy-commands", "--mark", mark]
    elif op in ("removePlan", "removeApply"):
        argv = ["removal"]
        if req.get("both") is True:
            argv.append("--both")
        for key, choices in (("relay", ("keep", "drop")), ("manager", ("move", "stop"))):
            if req.get(key):
                require(req[key] in choices)
                argv += ["--" + key, req[key]]
    elif op == "watchRemoval":
        require(MARK.fullmatch(mark))
        argv = ["plugin-out-result", "--run", mark, "--home", str(ctl.home(side))]
        if val.isdecimal():
            argv += ["--pid", val]
        if req.get("revoked") is True:
            argv.append("--revoked")
    else:
        raise Problem("管理中心不支援這個操作。")
    if op in ("helperApply", "removeApply"):
        require(MARK.fullmatch(mark), "請重新預覽後再確定。")
        argv += ["--confirm", "--mark", mark]
    if req.get("withManager") is True and op in ("invite","second","owner","start","check5"):
        argv.append("--with-manager")
    if op in ("progress","diagnose") and side == "codex" and req.get("project"):
        project = req["project"]
        require(re.fullmatch(r"[A-Za-z]:[\\/].*", project) and Path(project).is_dir(),
                "請選取本機現有的 Codex 專案資料夾。")
        argv += ["--project-dir", project]
    return argv + ["--side", side]


def offer(out, item, req):
    # Never execute a response's command string. Translate only documented button types.
    if not isinstance(item, dict):
        return
    kind, text, args = item.get("id"), item.get("label",""), item.get("args", [])
    def flag(name):
        return args[args.index(name)+1] if name in args[:-1] else ""
    mark = flag("--mark")
    simple = {"begin":"begin", "handover":"handover", "token-window":"token", "token-recheck":"check4",
              "check-5":"check5", "check-6":"check6", "channel":"channel","channel-look":"channel",
              "roster-look":"channel", "check-second":"second", "start":"startPlan", "keep":"keep",
              "get-python":"private", "repoint":"repoint", "relay-check":"relayCheck"}
    if kind in simple:
        action(out, text, simple[kind])
    elif kind in ("channel-fresh","roster-fresh","notice-fresh"):
        action(out, text, "fresh", mark=flag("--give-up"))
    elif kind == "confirm-owner":
        action(out, text + " · " + flag("--user"), "owner", value=flag("--user"))
    elif kind == "switch-bot":
        action(out, text, "switch", mark=flag("--from"))
    elif kind in ("join-room","check-7","wake-again","refresh-again"):
        action(out, "複製原對話設定與驗收指令", "original")
    elif kind in ("relay-ask-keep","relay-ask-drop"):
        action(out, text, "relayKeep" if kind.endswith("keep") else "relayDrop", value=flag("--id"), mark=mark)
    elif kind == "helper-confirm" and mark:
        action(out, text, "helperApply", mark=mark, value=flag("--to"))
    elif kind == "helper-tidy" and mark:
        action(out, text, "tidy", mark=mark)
    elif kind in ("helper-codex","helper-claude","helper-off"):
        action(out, "預覽 · " + text, "helperPlan", value=flag("--to"))
    elif kind in ("remove-helper-move","remove-helper-stop"):
        action(out, "預覽 · " + text, "removePlan", relay=req.get("relay",""),
               manager=flag("--manager"), both=req.get("both",False))
    elif kind == "remove-confirm" and mark:
        action(out, text, "removeApply", mark=mark, both="--both" in args,
               relay=flag("--relay"),manager=flag("--manager"))
    elif kind == "roster-use":
        action(out, text, "useChannel", value=flag("--channel-id"))


def display(data, req):
    f = data.get("facts") or {}
    require(f.get("side", req["side"]) == req["side"], "外掛回覆的對象不符，請重新整理。")
    out = result(data.get("say"), data.get("state","stuck"))
    if f.get("manager_default") or (req["op"]=="progress" and ctl.life.helper_side()==req["side"]):
        out["managerDefault"]=True
    if req["op"]=="progress":
        out["message"]=out["message"].replace("跟 AI 說「清掉舊裝法」","到「診斷與修復」檢查舊版殘留")
        if (data.get("state") == "todo" and f.get("step") == 1 and f.get("finished") is False
                and not f.get("removal_left") and data.get("say") == "DC 平台還沒設定好：做到第 1 步。"):
            out["message"] = ("已找到外掛。請按「檢查環境」，確認後按「開始設定」。"
                              if f.get("flow") == "first" else
                              "可沿用這台電腦的討論室。請按「檢查環境」，再按「開始設定」。")
        if data.get("state") == "todo" and f.get("step") == 4 and f.get("finished") is False:
            add(out, "第 3 步", "若還沒有這個平台專用的機器人，先開啟 Discord 開發者頁面建立。已在使用的金鑰請勿重設。")
    if req["op"] in ("guild", "check2") and data.get("state") == "done":
        add(out, "下一步", "第 3 步建立這個平台專用的機器人，再到第 4 步用專用視窗輸入金鑰。")
    if req["op"] in ("token", "check4"):
        out["message"] = out["message"].replace("「打開金鑰視窗」", "「開啟金鑰專用視窗」")
    if (req["op"] in ("token", "check4") and data.get("state") == "waiting"
            and f.get("window_open") is True and not f.get("problems") and not f.get("window_python")):
        if f.get("token_saved") is False and ctl.wizard.load_result(req["side"]).get("pairing") is True:
            out["message"] = (f"{APP[req['side']]} 正在背景配對。若 Discord 要求本人驗證，請在瀏覽器完成，"
                              "看到「複製」後留在該頁，告訴助手可以繼續。不要傳送金鑰或截圖。")
        elif f.get("token_saved") is False:
            out["message"] = (f"{APP[req['side']]} 金鑰視窗開著，尚未存入金鑰。"
                              "請在 Discord 完成驗證，只將機器人的權杖貼到專用視窗，看到星號後按「確定」。")
        elif f.get("token_saved") is True:
            out["message"] = (f"已找到 {APP[req['side']]} 的金鑰紀錄。"
                              "請等專用視窗關閉後按「核對金鑰」，不必再按「重設權杖」。")
    if "finished" in f:
        out.update(finished=f["finished"], step=f.get("step"), flow=f.get("flow"))
        add(out,"設定流程","沿用這台的討論室" if f.get("flow")=="second" else "首次設定")
    project=f.get("codex_hooks_project")
    if isinstance(project,dict):
        add(out, "掛勾檢查範圍", project.get("path") if project.get("given") else "預設環境，未指定專案")
        if project.get("why"): add(out, "待確認", project["why"])
    for k in ("codex_hook_rows","rows","helper_rows","python_left","parts"):
        lines=f.get(k) or []
        if k=="rows" and req["op"]=="diagnose":
            lines=sorted(lines,key=lambda row: 2 if "舊裝法" in row[0] else (0 if row[0].startswith(APP[req["side"]]) else 1))
        rows(out,lines,"常駐程式 · " if k=="helper_rows" else "")
    if f.get("keep_row"):
        rows(out,[f["keep_row"]])
    if f.get("python_own"):
        add(out,"現用 Python",f["python_own"].get("path"))
    for key, caption in (("guild","伺服器"),("bot_id","機器人"),("channel","頻道"),("label","名牌"),
                         ("roster","名冊討論串"),("shortcut_name","啟動捷徑")):
        if f.get(key) and clean(f[key]):
            add(out,caption,f[key])
    for key, title in (("remove","將移除"),("keep","將保留"),("by_hand","手動處理")):
        rows(out, f.get(key),title + " · ")
    if data.get("step")==8:
        for field,title in (("collecting","收件中"),("wake_sent","送出測試"),("delivered","已投遞"),("read","已讀取"),("woke","已喚醒"),("turn_after","已接續對話")):
            if isinstance(f.get(field),bool): add(out,title,"是" if f[field] else "否")
    if f.get("relay_ids") and not f.get("relay_choice") and not f.get("confirmed"):
        for choice, word in (("keep","保留轉送名單"),("drop","移出轉送名單")):
            action(out,"預覽 · "+word,"removePlan",both=bool(f.get("both")),relay=choice)
    url = f.get("invite_url","")
    if url and url.startswith("https://discord.com/oauth2/authorize?") and not TOKEN.search(url):
        out["link"]=url
    if data.get("state") not in ("stuck","blocked") or not f.get("confirmed"):
        for btn in [f.get("also"), f.get("tidy_commands"), *(f.get("choices") or []), data.get("action")]:
            offer(out,btn,req)
    watch=f.get("plugin_out_check") or []
    if "--run" in watch[:-1]:
        action(out,"檢查移除結果","watchRemoval", mark=watch[watch.index("--run")+1],
               value=str(watch[watch.index("--pid")+1]) if "--pid" in watch[:-1] else "",
               revoked="--revoked" in watch)
    if req["op"]=="watchRemoval" and out["state"]=="waiting" and "--run" not in watch:
        action(out,"再查本次移除結果","watchRemoval",mark=req["mark"],value=req.get("value",""),
               revoked=req.get("revoked") is True)
    if req["op"]=="removePlan":
        expected=req.get("both") is True
        require(all(a.get("both")==expected for a in out["actions"] if a["op"] in {"removeApply","removePlan"}),
                "移除範圍有變動，請重新預覽。")
    return out


def legacy(root, req):
    side=req["side"]
    args=["legacy","--side",side,"--json"]
    data=call(root,args,legacy=True)
    items=data.get("items",[])
    stamp=hashlib.sha256(json.dumps([side,items],sort_keys=True).encode()).hexdigest()
    if req["op"]=="legacyApply":
        item=req.get("value")
        require(req.get("confirmed") is True and data.get("set_up") and stamp==req.get("mark")
                and item in ctl.life.LEGACY_ITEMS and any(i["id"]==item for i in items),
                "舊版項目已改變，請重新檢查。")
        rep=call(root,args+["--remove",item],legacy=True)
        done=rep.get("removed") and not rep.get("failed")
        after=call(root,args,legacy=True)
        done=done and not any(i["id"]==item for i in after.get("items",[]))
        out=result("已清理並讀回。" if done else "未確認清理完成，請核對下方結果。","done" if done else "stuck")
        for key,title in (("removed","已清理"),("failed","未完成"),("kept","保留")):
            for val in rep.get(key,[]): add(out,title,val)
        add(out,"備份",rep.get("backup"))
        return out
    out=result(data.get("not_yet") or ("只列出舊版項目，尚未變更。請逐項確認。" if items else "未發現舊版項目。"))
    for i,item in enumerate(items,1):
        add(out,str(i)+" · "+item["what"],item["where"])
        if data.get("set_up") and item["id"] in ctl.life.LEGACY_ITEMS:
            action(out,"清理第 "+str(i)+" 項","legacyApply",value=item["id"],mark=stamp,detail=item["what"]+" "+item["where"])
    for line in data.get("unsure") or []: add(out,"待確認",line)
    return out


def wake(side):
    reg=ctl.life.read_json(ctl.life.ROOM/"registry.json",{})
    require(isinstance(reg.get("sessions"),list),"無法讀取名冊。")
    state=ctl.life.STATE
    out=result("依本機最後紀錄顯示。待命記號或程序存在，都不能代替實際收信驗證。")
    for s in reg["sessions"]:
        if s.get("side")!=side: continue
        sid=s.get("session")
        if not re.fullmatch(r"[\w-]{1,100}",sid or ""):continue
        parts=[]
        if core.idle_path(sid).is_file() and side=="codex":parts.append("待命記號已寫入")
        elif core.waiter_alive(sid):parts.append("等待程序執行中")
        else:parts.append("未見待命中")
        wakes=ctl.life.read_json(state/"woke"/(sid+".json"),{}).get("wakes") or []
        if isinstance(wakes,list) and wakes and isinstance(wakes[-1],dict) and wakes[-1].get("t"):
            try: parts.append("上次喚醒 "+time.strftime("%m/%d %H:%M:%S",time.localtime(float(wakes[-1]["t"]))))
            except (ValueError,TypeError,OSError,OverflowError):parts.append("時間待核對")
        box=state/"inbox"/(sid+".jsonl")
        try:
            if box.stat().st_size: parts.append("收件匣有資料")
        except FileNotFoundError: pass
        except OSError: parts.append("收件匣無法讀取")
        add(out,s["label"],"　".join(parts))
    return out


def private_python(root,side):
    """Use the plugin's recorded download attempt and adoption protocol, never replace system Python."""
    import urllib.request
    import zipfile
    import shutil
    pin=json.loads((root/"lib/python_pin.json").read_text("utf-8-sig"))
    url=pin["url"]
    require(urlsplit(url).netloc=="www.python.org" and url.startswith("https://www.python.org/ftp/python/"))
    first=call(root,["python-attempt","--side",side])
    attempt=first.get("facts",{}).get("attempt")
    if not attempt: return first
    tag=attempt["tag"]
    require(re.fullmatch(r"[0-9.]+-[a-f0-9]{12}",tag))
    folder=ctl.life.ROOM/"python"/tag
    require(folder.samefile(attempt["folder"]) and folder.resolve().parent==(ctl.life.ROOM/"python").resolve())
    archive=folder/"python.zip.part"
    try:
        with urllib.request.urlopen(url,timeout=45) as src,archive.open("xb") as file:
            require(src.geturl()==url)
            total=0
            for block in iter(lambda:src.read(65536),b""):
                total+=len(block)
                require(total<=pin["max_bytes"])
                file.write(block)
        require(hashlib.sha256(archive.read_bytes()).hexdigest()==pin["sha256"].lower())
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                dest=folder/info.filename
                require(dest.resolve().parent==folder.resolve() and ":" not in info.filename)
                with z.open(info) as source, dest.open("xb") as target:
                    shutil.copyfileobj(source,target)
    except Exception:
        call(root,["python-attempt","--side",side,"--failed",tag,"--attempt",attempt["id"]])
        raise Problem("下載、校驗或解壓失敗，未切換 Python。")
    return call(root,["private-python","--tag",tag,"--side",side],python=folder/"python.exe")


def start_target(side):
    current=ctl.life.read_json(ctl.life.STATE/f"setup-{side}.json",{})
    label,sid=current.get("label"),current.get("session")
    if not (sid or label):
        return "", ""
    sessions=ctl.life.read_json(ctl.life.ROOM/"registry.json",{}).get("sessions",[])
    found=[r for r in sessions if r.get("session")==sid and r.get("side")==side and r.get("label")==label]
    require(sid and label and len(found)==1,"原設定的對話已變更，請回原對話重新登記。")
    return clean(label),hashlib.sha256(json.dumps([side,sid,label]).encode()).hexdigest()


def installation_issue(side, root, presence, matches):
    name = APP[side]
    if presence == "disabled":
        return f"{name} 外掛已停用。請先在應用程式啟用，再按「重新整理」。"
    if presence == "absent" or (not root and presence == "unknown" and not (ctl.home(side) / "plugins").exists()):
        return f"尚未安裝 {name} 外掛。請在「安裝與設定」第 1 步按「安裝或更新」。"
    if presence != "installed" or root is None:
        return f"未能確認 {name} 的安裝狀態。首次使用請按「安裝或更新」，已裝過請先在應用程式核對外掛。"
    if not matches:
        return f"{name} 外掛內容與安裝包不同。請到「更新與移除」比對外掛與安裝包。"
    return ""


def handle(req):
    op, side=req["op"], req["side"]
    require(side in APP)
    if op=="wake":return wake(side)
    source=ctl.ROOT/"plugins"/side
    root=ctl.installed(side)
    presence=ctl.life.app_presence(side,ctl.home(side))
    matches=presence=="installed" and ctl.same_package(source,root)
    issue=installation_issue(side,root,presence,matches)
    if op=="compare":
        out=result(issue or "外掛內容與安裝包一致。","todo" if issue else "done")
        out["can_activate"]=matches and ctl.setup_finished(side)
        if matches and not out["can_activate"]:
            add(out, "收件設定", "請到「安裝與設定」讀取設定進度，完成後再切換收件版本。")
        for label,folder in (("管理中心安裝包",source),("App 安裝位置",root)):
            b=ctl.bundle(folder)
            add(out,label,f"{b.get('version')} · 建置 {b.get('build')}　{folder}" if b else "未偵測到")
        add(out,"應用程式",{"installed":"已啟用","disabled":"已停用","absent":"未安裝"}.get(presence,"待確認"))
        return out
    if op=="watchRemoval":root=source
    else:
        if issue and op == "progress" and (presence == "absent" or (presence == "unknown" and root is None)):
            return result(issue, "todo")
        require(not issue, issue)
    if op in ("legacy","legacyApply"):return legacy(root,req)
    if op in ("startPlan","start","check8"):
        label,mark=start_target(side)
        if op=="startPlan":
            out=result("啟動收件及驗收前，請先核對原對話。")
            if not mark:
                out["message"]="尚未指定驗收對話。先回要登記的對話開原面板完成第 7 步。"
                action(out,"複製原對話設定指令","original")
            else:
                add(out,"驗收對話",label)
                add(out,"影響","會沿用第 7 步登記的對話，可能透過 Discord 發送喚醒測試。")
                action(out,"啟動並驗收","start",mark=mark,detail=label)
                action(out,"檢查第 8 步","check8",mark=mark,detail=label)
            return out
        require(mark and mark==req.get("mark"),"驗收對話有變動，請重新預覽。")
    if op=="private":
        require(req.get("confirmed") is True)
        data=private_python(root,side)
    else:
        data=call(root,command(req))
    return display(data,req)


def main():
    try:
        req=json.loads(sys.stdin.buffer.readline(16384).decode("utf-8-sig"))
        out=handle(req)
    except Problem as exc:
        out=dict(ok=False,message=str(exc))
    except subprocess.TimeoutExpired:
        out=dict(ok=False,message="檢查逾時。請先讀回目前狀態，勿重複執行變更。")
    except Exception as exc:
        out=dict(ok=False,message="無法確認操作結果，請先重新檢查。("+type(exc).__name__+")")
    print(json.dumps(out, ensure_ascii=True))


if __name__=="__main__":
    main()
