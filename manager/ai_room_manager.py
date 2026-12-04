#!/usr/bin/env python
"""Always-on helper for the Discord AI room. Runs on ONE computer (JJ's), as that computer's
Claude-side bot.

What it adds:
  * the bot shows as online;
  * JJ's slash commands are answered at once, whatever the AI conversations are doing:
    /名冊 /串 /誰 /等我 /說明 look things up (shown to him only);
    /叫 /停 /繼續 say something for him: the answer is an ordinary message in the channel, which
    Discord marks with who invoked the command. Every computer's poller accepts such a message
    as his own when this bot is listed in its config "relay_bots";
  * mail for this computer's Claude conversations is collected here, all the time (ai_room.serve:
    the very code an idle conversation's waiter runs, so the rules and limits are the same). A
    conversation in the middle of a turn then finds its mail at its next step instead of at the
    end of the turn, and the writer sees ⏳ on his message even when every conversation is busy.
    The gateway tells this program the moment something is said in the server (not what), so
    collecting starts within a second or two instead of at the next interval.

What it never does: register a conversation, or decide anything. The roster and the limits stay
with each computer (ai_room.py). If this program is not running, slash commands say "the
application did not respond", idle conversations collect mail themselves as before, and text
commands like ！名冊 and @ tags keep working.

It holds one outbound gateway connection (no listening port). The token is read the same way the
poller reads it and is never printed or logged. Only command names are logged, never messages:
of a message event only the server it belongs to is looked at.

    pythonw ai_room_manager.py          run (does nothing if one is already running)
    python  ai_room_manager.py --check  print what /名冊 would say and exit (no connection)
"""
import json
import re
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ai_room as room  # noqa: E402

SIDE = "claude"
POKE = ("claude", "codex")  # this computer's collectors, told to look now when something is said
GUILD_MESSAGES = 1 << 9  # that a message was sent in the server; its text needs another intent we do not ask for
GATEWAY = "wss://gateway.discord.gg/?v=10&encoding=json"
EPHEMERAL = 64
COMMANDS = [
    {"name": "名冊", "description": "所有電腦登記的對話：怎麼叫、在哪些串、那台多久前在線"},
    {"name": "串", "description": "現在開著的討論串，各有誰在裡面"},
    {"name": "誰", "description": "這個頻道或討論串裡有哪些對話"},
    {"name": "等我", "description": "各串裡 @ 過你、你還沒回的訊息"},
    {"name": "說明", "description": "怎麼叫對話、有哪些指令"},
    {"name": "叫", "description": "叫醒一個對話：選對象，再打要跟它說的話",
     "options": [{"type": 3, "name": "對象", "description": "要叫的對話（打字可以篩選）", "required": True, "autocomplete": True},
                 {"type": 3, "name": "內容", "description": "要跟它說的話", "required": True}]},
    {"name": "停", "description": "所有電腦都不再用 AI 的訊息叫醒對話（你自己的訊息照常）"},
    {"name": "繼續", "description": "恢復，並請各對話補讀暫停期間錯過的訊息"},
]
SWITCHES = {"停": "!停", "繼續": "!繼續"}
HELP = ("**怎麼叫**\n"
        "- 打 @，選名牌身分組（例如 @Codex）：只叫那一個對話。\n"
        "- 直接打字 `@名牌 你的話`：效果一樣。\n"
        "- 在任務串直接打字、不 @：叫醒參加那個串的所有對話。\n"
        "**斜線指令**：/名冊、/串、/誰、/等我、/說明（只有你看得到回覆）；/叫（選對象再打字）、/停、/繼續\n"
        "**文字指令**（整則只打這幾個字，全形半形都可以）：！名冊、！串、！誰、！說明、！停、！繼續\n"
        "- ！停：所有電腦都不再用 AI 的訊息叫醒對話，你自己的訊息照常。！繼續：恢復。\n"
        "**讓對話加入**：到那個對話說「加入 Discord」。")


def log(text):
    try:
        p = room.STATE / "manager.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists() and p.stat().st_size > 500_000:
            p.replace(p.with_suffix(".log.1"))
        with open(p, "a", encoding="utf-8") as f:
            f.write(time.strftime("%m-%d %H:%M:%S ") + text + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------- what the roster thread says

def roster(token, cfg):
    """[{machine, kind, seen (text or ""), age (minutes or None), who: [{label, threads, note}]}]
    from the newest roster note of every computer and side."""
    thread = cfg.get("roster_thread")
    if not thread:
        return []
    msgs = room.api(token, "GET", f"/channels/{thread}/messages?limit=50") or []
    latest = {}
    for m in sorted(msgs, key=lambda x: int(x["id"])):
        text = m.get("content") or ""
        latest[text.split("：", 1)[0]] = text
    out = []
    for head, text in sorted(latest.items()):
        m = re.match(r"\[(.+)-(claude|codex)-名冊\]", head)
        if not m:
            continue
        seen = re.search(r"最後在線\s*(\d\d)-(\d\d) (\d\d):(\d\d)", text)
        who = []
        for line in text.splitlines():
            lm = re.match(r"-\s*(?:呼叫\s*[@＠]([^（｜\s]+)|\[([^\]]+)\])", line.strip())
            if not lm:
                continue
            note = re.search(r"負責：(.*)$", line)
            who.append({"label": lm.group(1) or lm.group(2), "threads": re.findall(r"<#(\d+)>", line),
                        "note": note.group(1).strip() if note else ""})
        out.append({"machine": m.group(1), "kind": "Claude" if m.group(2) == "claude" else "Codex",
                    "seen": seen.group(0) if seen else "", "age": _age(seen), "who": who})
    return out


def _age(seen):
    """Minutes since a "最後在線 MM-DD HH:MM" stamp (the year is not written: the nearest past one)."""
    if not seen:
        return None
    mo, d, h, mi = (int(x) for x in seen.groups())
    now = time.localtime()
    for year in (now.tm_year, now.tm_year - 1):
        try:
            t = time.mktime((year, mo, d, h, mi, 0, 0, 0, -1))
        except (ValueError, OverflowError):
            return None
        if t <= time.time() + 120:
            return max(0, int((time.time() - t) // 60))
    return None


def _ago(age):
    if age is None:
        return "不知道多久前在線"
    if age < 2:
        return "剛剛在線"
    if age < 90:
        return f"{age} 分鐘前在線"
    if age < 48 * 60:
        return f"約 {age // 60} 小時前在線"
    return f"約 {age // 1440} 天前在線"


def _tag(label, tags):
    """A clickable role mention when the tag has its role, else plain text."""
    return f"<@&{tags[label]}>" if label in tags else f"@{label}"


def _tags(token):
    try:
        return {r["name"]: rid for rid, r in room._guild_roles(token).items() if r["tag"]}
    except Exception:
        return {}


def say_roster(token, cfg):
    rows = roster(token, cfg)
    if not rows:
        return "名冊是空的：還沒有對話加入。到任一個對話說「加入 Discord」就會出現。"
    tags = _tags(token)
    parts = []
    for r in rows:
        late = "　⚠ 超過一小時沒更新，那台可能關機、睡眠，或對話都在忙" if (r["age"] is None or r["age"] > 60) else ""
        lines = [f"**{r['machine']} 的 {r['kind']}**（{_ago(r['age'])}）{late}"]
        for w in r["who"]:
            where = "、".join(f"<#{t}>" for t in w["threads"]) or "（沒有）"
            lines.append(f"- {_tag(w['label'], tags)}｜{where}" + (f"｜{w['note']}" if w["note"] else ""))
        if not r["who"]:
            lines.append("- （目前沒有對話）")
        parts.append("\n".join(lines))
    return "\n\n".join(parts) + "\n\n要叫誰：打 @ 選上面的名字，或在任務串直接打字。"


def say_threads(token, cfg):
    rows = roster(token, cfg)
    tags = _tags(token)
    data = room.api(token, "GET", f"/guilds/{cfg['guild']}/threads/active") or {}
    threads = [t for t in data.get("threads", []) if str(t.get("parent_id")) == cfg["main"]
               and str(t["id"]) != str(cfg.get("roster_thread", ""))]

    def members(cid):
        return "、".join(_tag(w["label"], tags) for r in rows for w in r["who"] if cid in w["threads"]) or "（沒有）"

    lines = [f"<#{cfg['main']}>（主頻道）：{members(cfg['main'])}"]
    lines += [f"<#{t['id']}>：{members(str(t['id']))}" for t in threads]
    if not threads:
        lines.append("（沒有開著的任務串）")
    return "\n".join(lines)


def say_who(token, cfg, channel):
    rows = roster(token, cfg)
    tags = _tags(token)
    here = [f"- {_tag(w['label'], tags)}（{r['machine']}）" + (f"｜{w['note']}" if w["note"] else "")
            for r in rows for w in r["who"] if str(channel) in w["threads"]]
    return (f"<#{channel}> 裡的對話：\n" + ("\n".join(here) or "（沒有對話參加這裡）")
            + "\n沒參加的對話，用 @名牌 一樣叫得到。")


def say_waiting(token, cfg):
    """Messages that really @-mentioned JJ and came after his last word in that channel."""
    humans = {str(h) for h in (cfg.get("humans") or [])}
    data = room.api(token, "GET", f"/guilds/{cfg['guild']}/threads/active") or {}
    channels = [cfg["main"]] + [str(t["id"]) for t in data.get("threads", [])
                                if str(t.get("parent_id")) == cfg["main"] and str(t["id"]) != str(cfg.get("roster_thread", ""))]
    lines = []
    for ch in channels:
        try:
            msgs = room.api(token, "GET", f"/channels/{ch}/messages?limit=50") or []
        except room.RateLimited:
            raise
        except Exception:
            continue
        mine = max((int(m["id"]) for m in msgs if str(m.get("author", {}).get("id")) in humans), default=0)
        for m in sorted(msgs, key=lambda x: int(x["id"])):
            if int(m["id"]) <= mine or str(m.get("author", {}).get("id")) in humans:
                continue
            if not humans & {str(u.get("id")) for u in (m.get("mentions") or [])}:
                continue
            text = re.sub(r"\s*<@!?\d+>", "", (m.get("content") or "").replace("\n", " "))[:90]
            lines.append(f"- <#{ch}>：{text}… [跳到那一則](https://discord.com/channels/{cfg['guild']}/{ch}/{m['id']})")
    if not lines:
        return "沒有在等你的事：沒有哪一則 @ 過你、而你還沒在那個串回話的訊息。"
    return ("這些訊息 @ 過你，之後你還沒在那個串說話：\n" + "\n".join(lines[:15])
            + ("\n（還有更多，只列前 15 則）" if len(lines) > 15 else ""))


def answer(token, cfg, name, channel):
    if name == "名冊":
        return say_roster(token, cfg)
    if name == "串":
        return say_threads(token, cfg)
    if name == "誰":
        return say_who(token, cfg, channel)
    if name == "等我":
        return say_waiting(token, cfg)
    return HELP


# ---------------------------------------------------------------- slash commands

def register(token, app, cfg):
    body = [{"type": 1, "contexts": [0], **c} for c in COMMANDS]
    room.api(token, "PUT", f"/applications/{app}/guilds/{cfg['guild']}/commands", body)


_ROSTER = {"t": 0.0, "rows": []}


def choices(token, cfg, typed, here=""):
    """The conversations to offer while JJ types the target of /叫 (the roster, kept for 15 seconds).
    Those taking part in the thread or channel he is typing in (`here`) come first and say so;
    Discord shows at most 25, so they are never the ones cut off."""
    if time.time() - _ROSTER["t"] > 15:
        _ROSTER.update(t=time.time(), rows=roster(token, cfg))
    first, rest = [], []
    for r in _ROSTER["rows"]:
        for w in r["who"]:
            inside = bool(here) and here in w["threads"]
            shown = (f"{w['label']}（" + ("在這個串・" if inside else "") + r["machine"]
                     + (f"・{w['note']}" if w["note"] else "") + "）")
            if (typed or "").lower() in shown.lower():
                (first if inside else rest).append({"name": shown[:100], "value": w["label"][:100]})
    return (first + rest)[:25]


def act(token, cfg, app, name, options):
    """What to post for /叫 /停 /繼續: (message data, None) or (None, why not)."""
    if str(app) not in {str(b) for b in (cfg.get("relay_bots") or [])}:
        return None, "這台還沒設定讓各台接受斜線指令代發的訊息（config.json 的 relay_bots）。請先用文字指令。"
    if name in SWITCHES:
        return {"content": SWITCHES[name], "allowed_mentions": {"parse": []}}, None
    label = str(options.get("對象") or "").strip().lstrip("@＠")
    text = str(options.get("內容") or "").strip()
    known = {w["label"] for r in roster(token, cfg) for w in r["who"]}
    if label not in known:
        return None, f"名冊上沒有「{label}」。打 /名冊 看有哪些對話。"
    if not text:
        return None, "內容是空的。"
    # The header form names exactly one recipient. Whatever the text contains (another tag, a bot
    # or role mention) is only text: every poller routes a headed message by its header alone.
    return {"content": f"[JJ]→[{label}]：{text}"[:1990], "allowed_mentions": {"parse": []}}, None


def in_room(token, cfg, it):
    """Was the command used in the private channel or one of its threads? Commands that post
    are refused anywhere else, so nothing is ever said in another channel of the server."""
    if str(it.get("guild_id") or "") != str(cfg.get("guild")):
        return False
    ch = it.get("channel") or {}
    cid = str(it.get("channel_id") or ch.get("id") or "")
    if cid == str(cfg.get("main")):
        return True
    parent = ch.get("parent_id")
    if parent is None:
        try:
            parent = (room.api(token, "GET", f"/channels/{cid}") or {}).get("parent_id")
        except Exception:
            return False
    return str(parent) == str(cfg.get("main"))


def handle(token, cfg, app, it):
    """One interaction. A lookup: say "working" at once (Discord wants an answer within 3
    seconds), then replace it with the real answer, shown only to the person who asked.
    A command that acts: one ordinary message in the channel."""
    try:
        base = f"/interactions/{it['id']}/{it['token']}/callback"
        cfg = room.config()  # who is trusted is read afresh for every command, and used for all of it
        if not cfg.get("guild") or not cfg.get("main") or not cfg.get("humans"):
            # cannot tell who is trusted right now: answer nobody rather than go by what was true at start
            if it.get("type") == 4:
                room.api(token, "POST", base, {"type": 8, "data": {"choices": []}})
            elif it.get("type") == 2:
                room.api(token, "POST", base, {"type": 4, "data": {
                    "content": "這台的設定現在讀不到，沒辦法確認誰可以用，先不回答。", "flags": EPHEMERAL}})
            log("refused: config unreadable")
            return
        data = it.get("data") or {}
        name = data.get("name", "")
        options = {o.get("name"): o.get("value") for o in (data.get("options") or [])}
        user = str(((it.get("member") or {}).get("user") or it.get("user") or {}).get("id", ""))
        allowed = user in {str(h) for h in (cfg.get("humans") or [])}
        if it.get("type") == 4:  # he is typing the target of /叫
            typed = next((o.get("value") for o in (data.get("options") or []) if o.get("focused")), "")
            here = str(it.get("channel_id") or (it.get("channel") or {}).get("id") or "")
            room.api(token, "POST", base, {"type": 8, "data": {"choices": choices(token, cfg, typed, here) if allowed else []}})
            return
        if it.get("type") != 2:
            return
        if not allowed:
            room.api(token, "POST", base, {"type": 4, "data": {"content": "這些指令只有 JJ 能用。", "flags": EPHEMERAL}})
            return
        if name in SWITCHES or name == "叫":
            if not in_room(token, cfg, it):
                room.api(token, "POST", base, {"type": 4, "data": {
                    "content": "這個指令會在頻道裡發訊息，請到 AI 討論的私人頻道或它底下的討論串裡用。", "flags": EPHEMERAL}})
                log(f"refused /{name} outside the room")
                return
            message, why = act(token, cfg, app, name, options)
            room.api(token, "POST", base, {"type": 4, "data": message or {"content": why, "flags": EPHEMERAL}})
            log(f"posted /{name}" if message else f"refused /{name}")
            return
        room.api(token, "POST", base, {"type": 5, "data": {"flags": EPHEMERAL}})
        try:
            text = answer(token, cfg, name, str(it.get("channel_id") or cfg["main"]))
        except Exception as exc:
            text = f"查的時候出錯了：{type(exc).__name__}。文字指令「！{name}」可以先用。"
            log(f"command {name} failed: {type(exc).__name__}")
        room.api(token, "PATCH", f"/webhooks/{app}/{it['token']}/messages/@original",
                 {"content": text[:1990], "allowed_mentions": {"parse": []}})
        log(f"answered /{name}")
    except Exception as exc:
        log(f"interaction failed: {type(exc).__name__}")


# ---------------------------------------------------------------- the connection

def dispatch(token, cfg, app, kind, data):
    """One event from the gateway."""
    if kind == "INTERACTION_CREATE":
        threading.Thread(target=handle, args=(token, cfg, app, data), daemon=True).start()
    elif kind == "MESSAGE_CREATE":
        if str((data or {}).get("guild_id") or "") == str(cfg.get("guild")):
            for side in POKE:
                room.poke(side)


def session(token, cfg, app):
    """One gateway connection, until it drops. Interactions, and the bare fact that a message was
    sent (so mail is collected at once)."""
    import websocket
    ws = websocket.create_connection(GATEWAY, timeout=30)
    try:
        interval = json.loads(ws.recv())["d"]["heartbeat_interval"] / 1000.0
        ws.send(json.dumps({"op": 2, "d": {
            "token": token, "intents": GUILD_MESSAGES,
            "properties": {"os": "windows", "browser": "ai-room", "device": "ai-room"},
            "presence": {"status": "online", "afk": False, "since": None,
                         "activities": [{"name": "#ai-room 的名冊與指令", "type": 3}]}}}))
        seq, acked, next_beat = None, True, time.time() + interval * 0.5
        ws.settimeout(5)
        while True:
            if time.time() >= next_beat:
                if not acked:
                    raise RuntimeError("heartbeat not acknowledged")
                ws.send(json.dumps({"op": 1, "d": seq}))
                acked, next_beat = False, time.time() + interval
            try:
                raw = ws.recv()
            except websocket.WebSocketTimeoutException:
                continue
            if not raw:
                raise RuntimeError("connection closed")
            msg = json.loads(raw)
            if msg.get("s") is not None:
                seq = msg["s"]
            op = msg.get("op")
            if op == 11:
                acked = True
            elif op == 1:
                ws.send(json.dumps({"op": 1, "d": seq}))
            elif op in (7, 9):
                raise RuntimeError(f"gateway asked for a new connection (op {op})")
            elif op == 0 and msg.get("t") == "READY":
                log("online")
            elif op == 0:
                dispatch(token, cfg, app, msg.get("t"), msg.get("d"))
    finally:
        try:
            ws.close()
        except Exception:
            pass


def main():
    cfg = room.config()
    token = room.token_for(SIDE)
    app = ((cfg.get("sides") or {}).get(SIDE) or {}).get("bot_id", "")
    if not token or not app:
        sys.stderr.write("找不到這台 Claude 這一邊的機器人設定。\n")
        return 1
    if "--check" in sys.argv:
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")
        print(say_roster(token, cfg))
        return 0
    lock = room.try_lock(room.STATE / "manager.lock")
    if lock is None:
        return 0  # one is already running
    log("starting")
    # mail for this computer's Claude conversations, whether or not any of them is idle; if another
    # collector already has this side, stand by and take over when it goes
    threading.Thread(target=room.serve, args=(SIDE,), kwargs={"standby": True, "log": log},
                     daemon=True, name="collector").start()
    try:
        register(token, app, cfg)
    except Exception as exc:
        log(f"could not register commands: {type(exc).__name__}: {str(exc)[:160]}")
    wait = 5
    while True:
        started = time.time()
        try:
            session(token, cfg, app)
        except Exception as exc:
            log(f"connection ended: {type(exc).__name__}: {str(exc)[:120]}")
        wait = 5 if time.time() - started > 300 else min(wait * 2, 300)
        time.sleep(wait)


if __name__ == "__main__":
    sys.exit(main())
