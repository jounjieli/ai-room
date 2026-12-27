#!/usr/bin/env python
"""Always-on helper for the Discord AI room. Runs on ONE computer, with the Bot of the side config.json
names ("manage_roles": "claude" or "codex"); one per computer (state/manager.lock).

What it adds:
  * the bot shows as online;
  * JJ's slash commands are answered at once, whatever the AI conversations are doing:
    /名冊 /串 /誰 /等我 /說明 look things up (shown to him only);
    /叫 /停 /繼續 say something for him: the answer is an ordinary message in the channel, which
    Discord marks with who invoked the command. Every computer's poller accepts such a message
    as his own when this bot is listed in its config "relay_bots";
  * the name-tag roles (the core's sync_roles, its record roles-sync.json), by the side it runs on;
  * on the Claude side, mail for this computer's Claude conversations is collected here, all the
    time (ai_room.serve: the very code an idle conversation's waiter runs, so the rules and limits
    are the same). On the Codex side it collects nothing: `ai_room_codex.py serve` collects and wakes
    the Codex conversations (it also starts this program there). Either way the gateway tells this
    program the moment something is said in the server (not what), and it tells both sides'
    collectors to look now, so collecting starts within a second or two instead of at the next interval.

What it never does: register a conversation, or decide anything. The roster and the limits stay
with each computer (ai_room.py). If this program is not running, slash commands say "the
application did not respond", the collectors collect as before, and text commands like ！名冊 and
@ tags keep working. It ends by itself when config.json no longer names its side (turned off, or
moved to the other side): on the Claude side it first starts the plain collector, so stopping the
helper never stops either side's collecting.

It holds one outbound gateway connection (no listening port). The token is read the same way the
poller reads it and is never printed or logged. Only command names are logged, never messages:
of a message event only the server it belongs to is looked at. state/manager.json says what it is
doing (side, process, Bot, last connected, last heartbeat, whether its commands are registered and
when it last tried; a failed registering is tried again on its own): the status reads it.

    pythonw ai_room_manager.py [--side claude|codex]   run (does nothing if one is already running)
    python  ai_room_manager.py --check                 print what /名冊 would say and exit (no connection)
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ai_room as room  # noqa: E402

SIDES = ("claude", "codex")
SIDE = "claude"  # the side it runs on: set by main() from --side and config.json (manage_roles)
POKE = ("claude", "codex")  # this computer's collectors, told to look now when something is said
GUILD_MESSAGES = 1 << 9  # that a message was sent in the server; its text needs another intent we do not ask for
EPHEMERAL = 64
LOOK_EVERY = 5.0  # seconds between two looks at whether this side still runs the helper
PLUGIN_CHECK_EVERY = 600.0  # whether this side's plugin is still in its app (the core's plugin_check)
ROLES_EVERY = 15.0  # the Codex side: how often the name-tag roles are looked at (the core waits 120 s unforced)
NOTE_EVERY = 60.0  # the heartbeat note at most this often (state/manager.json)
LOCK_PATIENCE = 30.0  # a helper of the other side still ending (a move): wait this long for its lock
REGISTER_PATIENCE = 40.0  # seconds registering may wait in all for Discord's rate limits (a move waits 60 for it)
REGISTER_RETRY = 15.0  # registering failed: seconds before the first try again, doubled after each failure ...
REGISTER_RETRY_MAX = 900.0  # ... up to this (a rate limit longer than this is waited out in full)
# NO WINDOW (plugin_life.py): a program this one starts has a console with no window, in a group of its own
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
APART = (NO_WINDOW | 0x00000200) if os.name == "nt" else 0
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
        if not p.exists() and gone():
            return  # its side was removed: it never makes state/ or its log again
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
            + "\nAgent 只會叫醒已加入本串的對話。你仍可用 @名牌 或 /叫 直接呼叫其他對話。")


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

COMMAND_SERVER_FIELDS = {"id", "application_id", "guild_id", "version", "name_localized", "description_localized"}
COMMAND_DEFAULTS = {"type": (1,), "default_permission": (True,), "dm_permission": (True,), "nsfw": (False,),
                    "contexts": (None, [0]), "integration_types": (None, [0])}  # as a guild command has them unset


def command_shape(c):
    """The whole definition of a slash command, as one text: every field Discord keeps for it, at
    any depth (options, their limits, choices, localizations, ...), except the ones Discord assigns
    (ids, version) and the ones left at what they are when unset (None, false, empty, and the
    defaults above). Nothing is picked field by field, so a field not thought of still counts.
    The plugin's removal step has the same function (plugin_life.command_shape): both judge with
    it which commands this program made."""
    def unset(v):
        return v is None or v is False or v == "" or v == [] or v == {}

    def plain(v):
        if isinstance(v, dict):
            v = {k: plain(x) for k, x in v.items() if k not in COMMAND_SERVER_FIELDS}
            return {k: x for k, x in v.items() if not unset(x)}
        return [plain(x) for x in v] if isinstance(v, list) else v
    c = dict(c)
    for key, defaults in COMMAND_DEFAULTS.items():
        if key in c:
            value = c.pop(key)
            if value not in defaults:
                c[key] = repr(value)  # kept even when false (default_permission: false is not unset)
    return json.dumps(plain(c), sort_keys=True, ensure_ascii=False)


def _same_command(have, want):
    """Whether a command Discord already has is this one as defined here."""
    return command_shape(have) == command_shape(want)


def patient(token, method, path, body=None, spent=None):
    """One Discord call of register(): told to wait (429), it waits Retry-After and tries again,
    while the waits of this registering (`spent`, seconds) stay within REGISTER_PATIENCE; past it,
    or once config.json no longer names this side (a move went back), RateLimited is raised as
    before. Every other error is raised at once."""
    spent = {"s": 0.0} if spent is None else spent
    while True:
        try:
            return room.api(token, method, path, body)
        except room.RateLimited as rl:
            try:
                wait = max(0.0, float(getattr(rl, "wait", 0) or 0))
            except (TypeError, ValueError):
                wait = 5.0
            named = named_side()
            if spent["s"] + wait > REGISTER_PATIENCE or (named is not None and named != SIDE):
                raise
            log(f"{method} slash commands: Discord says wait {wait:.1f} s")
            time.sleep(wait)
            spent["s"] += wait


class BadListing(ValueError):
    """Discord's list of the Bot's commands came back in a shape not understood: nothing is written."""


class NotSaved(OSError):
    """The commands are on Discord but their record (commands-<side>.json) could not be written."""


class NotTaken(RuntimeError):
    """Discord did not take one of this program's commands (no id came back)."""


# What register() found or made as this program's own in this run ({name: id}), and the names it left
# alone (the Bot has a command of that name not made here). An interaction is answered only for a
# command under one of these ids (whose): going by the name alone would take over a command left alone.
_OURS = {"ids": {}, "left": set()}


def whose(app, guild, name, cid):
    """Whether the command an interaction names is this program's own. True; False (another's, or
    not one of this program's names: left unanswered, for whoever made it); None (not known yet:
    registering has not got to it in this run and no earlier run wrote it down). Told by the id
    register() took it under in this run, kept in memory, so a record that could not be written
    takes nothing away; before that, by the record an earlier run wrote for this Bot and server."""
    name, cid = str(name or ""), str(cid or "")
    if name not in {c["name"] for c in COMMANDS}:
        return False
    mine = _OURS["ids"].get(name)
    if mine is not None:
        return bool(cid) and mine == cid
    if name in _OURS["left"]:
        return False
    noted = room.read_json(room.STATE / f"commands-{SIDE}.json", {})
    if (isinstance(noted, dict) and noted.get("app") == str(app) and noted.get("guild") == str(guild or "")
            and isinstance(noted.get("ids"), dict) and noted["ids"].get(name) is not None):
        return bool(cid) and str(noted["ids"][name]) == cid
    return None


def register(token, app, cfg):
    """Put this program's slash commands in one by one, never the Bot's whole list (a bulk overwrite
    would take away the Bot's other commands in the server). Only a missing or changed one is sent
    (Discord counts new commands per day). Their ids are written down, so removing the plugin takes
    away exactly these; one this program made before and no longer has is taken away too.
    A command of the same name the Bot already has is this program's only when its id was written
    down here, or it is exactly as defined here (1.9.x wrote none down); any other is left as it is
    and not written down (sending ours would replace it: Discord keeps one per name).
    The record is written again after every command made or recognised here, so a stop part way
    (a rate limit past REGISTER_PATIENCE, a failure, the program ending) leaves every id it made
    written down, with the earlier record's ids Discord still lists, until the end takes the
    obsolete ones away and writes the final record. Each call waits out rate limits (patient).
    A listing that is not a list of commands raises BadListing before anything is written.
    Returns {"ids": {name: id} in place on Discord, "left": {name: why} left alone
    ("taken": the Bot has a command of that name not made here), "saved": whether the final record
    was written}. Run again, it reads Discord first and sends only what is missing or changed, so a
    record not saved is saved without sending the commands again."""
    base = f"/applications/{app}/guilds/{cfg['guild']}/commands"
    spent = {"s": 0.0}
    have = patient(token, "GET", base + "?with_localizations=true", None, spent)  # whole definitions, localizations too
    if not isinstance(have, list) or not all(isinstance(c, dict) and c.get("id") and c.get("name") for c in have):
        raise BadListing(f"the Bot's commands were listed as {type(have).__name__}, not a list of commands")
    noted = room.STATE / f"commands-{SIDE}.json"  # each side's Bot its own record (a move takes the old one's)
    before = room.read_json(noted, {})
    if not (isinstance(before, dict) and before.get("app") == str(app) and before.get("guild") == str(cfg["guild"])
            and isinstance(before.get("ids") or {}, dict)):
        before = {}
    listed = {str(h.get("id")) for h in have}
    still = {str(n): str(i) for n, i in (before.get("ids") or {}).items() if str(i) in listed}
    known = {str(v) for v in (before.get("ids") or {}).values()}
    ids, left = {}, {}
    last = {"ids": {str(n): str(i) for n, i in (before.get("ids") or {}).items()} if before else None}

    def write(final):
        now = dict(ids) if final else {**still, **ids}
        if not final and now == last["ids"]:
            return True  # as written already
        try:
            room.write_json(noted, {"app": str(app), "guild": str(cfg["guild"]), "ids": now})
            last["ids"] = now
            return True
        except Exception as exc:
            log(f"could not write down the commands: {type(exc).__name__}")
            return False

    for c in COMMANDS:
        want = {"type": 1, "contexts": [0], **c}
        same = next((h for h in have if h.get("name") == want["name"] and int(h.get("type") or 1) == 1), None)
        if same is not None and str(same.get("id")) not in known and not _same_command(same, want):
            log(f"/{c['name']}: the Bot already has a command of this name not made here; left as it is")
            left[c["name"]] = "taken"
            _OURS["left"].add(c["name"])  # and no longer answered for (whose)
            _OURS["ids"].pop(c["name"], None)
            continue
        if same is None or not _same_command(same, want):
            made = patient(token, "POST", base, want, spent)  # creates it, or replaces this program's own
            same = made if isinstance(made, dict) and made.get("id") else same
        if same and same.get("id"):
            ids[c["name"]] = str(same["id"])
            _OURS["ids"][c["name"]] = str(same["id"])  # answered for from now on, written down or not
            _OURS["left"].discard(c["name"])
            write(False)  # written down at once: a stop before the end leaves none unwritten
    for name, cid in list(still.items()):
        if name not in ids and str(cid) not in ids.values():
            patient(token, "DELETE", f"{base}/{cid}", None, spent)  # this program's own, from an older version
            still.pop(name)
            write(False)
    return {"ids": ids, "left": left, "saved": write(True)}


def retry_after(fails, told=None):
    """Seconds to wait before registering again after `fails` failed tries in a row: REGISTER_RETRY
    doubled each time, at most REGISTER_RETRY_MAX; never less than what Discord said to wait (`told`,
    a rate limit), even past that most."""
    wait = min(REGISTER_RETRY * 2 ** min(max(0, fails - 1), 20), REGISTER_RETRY_MAX)
    try:
        told = max(0.0, float(told or 0))
    except (TypeError, ValueError):
        told = 0.0
    return max(wait, told)


def keep_registering(token, app, cfg, stop):
    """Register the slash commands (register), and while that fails try again on its own, waiting
    longer each time (retry_after), apart from the gateway connection: a failure at the start no
    longer leaves the owner without his commands until the helper is started again. manager.json
    says how it stands: commands_ok (True: all of them in place and written down; "partial": all
    of this program's in place and written down, some left alone; False not yet; None not tried
    yet), commands_in (the names in place on Discord), commands_left ({name: why} left alone, see
    register), commands_saved (whether commands-<side>.json was written; None not known),
    commands_tried (when the last try began), commands_tries, commands_error (the last failure's
    kind: an exception's name, NotTaken or NotSaved) and commands_next (when the next try is due).
    A command left alone is a standing state: not tried again. One Discord did not take, or a record
    not written, is: the next try reads Discord first and sends only what is missing.
    True once done; False when `stop` is set."""
    fails = 0
    while not stop.is_set():
        tried = time.time()
        try:
            got = register(token, app, cfg)
            ids, left, saved = got["ids"], got["left"], got["saved"]
            facts = dict(commands=len(ids), commands_in=sorted(ids), commands_left=left, commands_saved=saved)
            missing = [c["name"] for c in COMMANDS if c["name"] not in ids and c["name"] not in left]
            if missing:
                raise NotTaken("Discord did not take: " + ", ".join(missing))
            if not saved:
                raise NotSaved("the commands are on Discord but their record could not be written")
        except Exception as exc:
            fails += 1
            wait = retry_after(fails, getattr(exc, "wait", None) if isinstance(exc, room.RateLimited) else None)
            log(f"could not register commands (try {fails}): {type(exc).__name__}: {str(exc)[:160]}; "
                f"trying again in {wait:.0f} s")
            if not isinstance(exc, (NotTaken, NotSaved)):
                facts = dict(commands_in=None, commands_left=None, commands_saved=None)  # not known this try
            note(force=True, commands_ok=False, commands_tried=tried, commands_tries=fails,
                 commands_error=type(exc).__name__, commands_next=time.time() + wait, **facts)
            if stop.wait(wait):
                return False
            continue
        note(force=True, registered=time.time(), commands_ok="partial" if left else True, commands_tried=tried,
             commands_tries=fails + 1, commands_error=None, commands_next=None, **facts)
        if fails:
            log(f"commands registered at try {fails + 1}")
        return True
    return False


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
        data = it.get("data") or {}
        name = data.get("name", "")
        ours = whose(app, it.get("guild_id"), name, data.get("id"))
        if ours is False:
            # a command of the same Bot that is not this program's (one left alone, or another name):
            # not answered at all, so whoever made it still can
            log(f"left /{str(name)[:32]} alone: not a command of this program")
            return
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
        if ours is None:
            # registering has not got to this command yet in this run, and no record of it: nothing is
            # done on a guess; he is told, so the command does not just time out
            if it.get("type") == 4:
                room.api(token, "POST", base, {"type": 8, "data": {"choices": []}})
            elif it.get("type") == 2:
                room.api(token, "POST", base, {"type": 4, "data": {
                    "content": "這個指令是不是這裡登記的還在確認，過幾秒再試一次。", "flags": EPHEMERAL}})
            log(f"held /{name}: not known yet whether it is this program's")
            return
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


_NOTE = {"t": 0.0, "data": {}}
_NOTE_LOCK = threading.Lock()  # note() is called from the connection loop and from keep_registering


def own_files():
    """{name: sha256} of this program's file and of the core file it loaded, read at its start: the
    shape of a collector's note (the core's _running_files), so setup can tell when an update has
    replaced either since (it compares them with the shared folder's). Empty when they cannot be read."""
    files = {}
    for path in (Path(__file__).resolve(), Path(room.__file__).resolve()):
        try:
            files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
    return files


def note(force=False, **fields):
    """What this helper is doing, in state/manager.json (the status and setup's move read it): its
    side, process, Bot, when it last connected (READY) and when its connection last answered a
    heartbeat, and its slash commands: when they were registered, whether they are (commands_ok) and
    when it last tried (keep_registering); from its start, what it runs: the core it loaded (version,
    build, file) and the hashes of its own file and of that core (own_files), as a collector's
    receiver-<side>.json says it. Written at most every NOTE_EVERY seconds
    unless `force`; never once its side was removed (state/ may be gone)."""
    with _NOTE_LOCK:  # one writer at a time: two threads never write the file, or lose a field, at once
        _NOTE["data"].update(fields)
        if not force and time.time() - _NOTE["t"] < NOTE_EVERY:
            return
        if gone():
            return
        try:
            room.write_json(room.STATE / "manager.json", dict(_NOTE["data"], side=SIDE, pid=os.getpid(), when=time.time()))
            _NOTE["t"] = time.time()
        except Exception as exc:
            log(f"could not write manager.json: {type(exc).__name__}")


def gone():
    """This side was taken off this computer after this program started (the removal's last write)."""
    try:
        return bool(room.side_removed(SIDE))
    except Exception:
        return False


def named_side():
    """The side config.json names to run the helper ("manage_roles"), "" when none; None when the
    file cannot be read just now (then nothing changes: an edit in progress is never taken as off)."""
    try:
        cfg = json.loads(room.CONFIG.read_bytes().decode("utf-8-sig")) if room.CONFIG.exists() else {}
    except (OSError, ValueError):
        return None
    if not isinstance(cfg, dict):
        return None
    side = cfg.get("manage_roles")
    return side if side in SIDES else ""


_LOOKED = {"t": 0.0, "plugin": 0.0}


def why_end(now=None):
    """Why this helper should end now, "" while it goes on: its side removed, its plugin turned off or
    taken out of its app, or config.json naming another side (moved) or none (turned off). Looked at
    every LOOK_EVERY seconds."""
    now = time.time() if now is None else now
    if now - _LOOKED["t"] < LOOK_EVERY:
        return ""
    _LOOKED["t"] = now
    if gone():
        return "removed"
    named = named_side()
    if named is not None and named != SIDE:
        return "moved" if named else "off"
    if now - _LOOKED["plugin"] >= PLUGIN_CHECK_EVERY:
        _LOOKED["plugin"] = now
        try:
            if room.plugin_check(SIDE, log) != "run":
                return "plugin"
        except Exception:
            pass
    return ""


class Ended(Exception):
    pass


def hand_back():
    """The Claude side: collecting goes back to the plain collector (ai_room.py serve) before this
    program ends, so turning the helper off or moving it never stops it. Never after a removal. A
    collector already running keeps it: the one started here leaves after a few tries."""
    if SIDE != "claude" or gone():
        return None
    core = HERE / "ai_room.py"
    if not core.is_file():
        return None
    try:
        kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
              "close_fds": True, "cwd": str(HERE)}
        if os.name == "nt":
            return subprocess.Popen([sys.executable, "-B", str(core), "serve", "--side", "claude"],
                                    creationflags=APART, **kw)
        return subprocess.Popen([sys.executable, "-B", str(core), "serve", "--side", "claude"],
                                start_new_session=True, **kw)
    except OSError as exc:
        log(f"could not start the plain collector: {type(exc).__name__}")
        return None


def end(why):
    log(f"ends: {why}")
    if why in ("moved", "off"):
        child = hand_back()
        if child is not None:
            log("the plain collector of the Claude side was started to go on collecting")
    os._exit(0)


def keep_roles(stop):
    """The Codex side: the name-tag roles, as the Claude side's collector keeps them (the core's
    sync_roles, its record roles-sync.json): at once when a conversation here joined or left, and
    every two minutes for the other computers'. The Codex program keeps its own Bot to the room's
    messages; this program uses the Bot the owner chose for the helper."""
    while not stop.is_set():
        try:
            if named_side() == SIDE:
                stamp = room.read_json(room.STATE / "roles-sync.json", {})
                room.sync_roles(SIDE, force=room.REGISTRY.exists()
                                and room.REGISTRY.stat().st_mtime > float(stamp.get("t") or 0))
        except Exception as exc:
            log(f"name-tag roles: {type(exc).__name__}")
        stop.wait(ROLES_EVERY)


def session(token, cfg, app, connect=None):
    """On Windows the Codex collector yields just its presence socket, never its polling loop."""
    if SIDE != "codex" or os.name != "nt":
        return _gateway_session(token, cfg, app, connect)
    while True:
        why = why_end()
        if why:
            raise Ended(why)
        lock = room.try_lock(room.STATE / "gateway-codex.lock")
        if lock is not None:
            with lock:
                if named_side() != "codex":
                    raise ConnectionError("Codex helper selection changed")
                return _gateway_session(token, cfg, app, connect)
        time.sleep(0.25)


def _gateway_session(token, cfg, app, connect=None):
    """One gateway connection, until it drops. Interactions, and the bare fact that a message was
    sent (so mail is collected at once). The core's own websocket client (the standard library only:
    the room's own Python has no other). Raises Ended when this helper should end."""
    gw = (connect or room.Gateway)()
    try:
        gw.sock.settimeout(60)
        hello = gw.recv()
        if not isinstance(hello, dict) or hello.get("op") != 10:
            raise ConnectionError("gateway did not say hello")
        interval = hello["d"]["heartbeat_interval"] / 1000.0
        gw.send({"op": 2, "d": {
            "token": token, "intents": GUILD_MESSAGES,
            "properties": {"os": "windows", "browser": "ai-room", "device": "ai-room"},
            "presence": {"status": "online", "afk": False, "since": None,
                         "activities": [{"name": "#ai-room 的名冊與指令", "type": 3}]}}})
        seq, acked, next_beat = None, True, time.time() + interval * 0.5
        gw.sock.settimeout(LOOK_EVERY)
        while True:
            why = why_end()
            if why:
                raise Ended(why)
            if time.time() >= next_beat:
                if not acked:
                    raise ConnectionError("heartbeat not acknowledged")
                gw.send({"op": 1, "d": seq})
                acked, next_beat = False, time.time() + interval
            msg = gw.recv()
            if msg is None:
                continue
            if msg.get("s") is not None:
                seq = msg["s"]
            op = msg.get("op")
            if op == 11:
                acked = True
                note(beat=time.time())
            elif op == 1:
                gw.send({"op": 1, "d": seq})
            elif op in (7, 9):
                raise ConnectionError(f"gateway asked for a new connection (op {op})")
            elif op == 0 and msg.get("t") == "READY":
                log("online")
                note(force=True, online=time.time(), beat=time.time())
            elif op == 0:
                dispatch(token, cfg, app, msg.get("t"), msg.get("d"))
    finally:
        gw.close()


def take_lock():
    """manager.lock, one helper per computer. A helper of the other side may still be ending (a
    move): wait a little for it. None when another one keeps it."""
    end_at = time.time() + LOCK_PATIENCE
    while True:
        lock = room.try_lock(room.STATE / "manager.lock")
        if lock is not None or time.time() >= end_at:
            return lock
        time.sleep(1.0)


USAGE = ("用法：ai_room_manager.py [--side claude|codex] [--check]\n"
         "不加 --check：啟動常駐小程式（一台電腦只跑一個；平常由設定啟動，不用自己跑）。\n"
         "--check：只印一次名冊檢查，不啟動任何程式。\n")


def main(argv=None):
    global SIDE
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--help" in argv or "-h" in argv:
        # Asked what it is: it says so and starts nothing. Without this, --help was taken for a plain
        # start: it started the helper, or handed collecting back to a collector that then stayed.
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")
        sys.stdout.write(USAGE)
        return 0
    asked =argv[argv.index("--side") + 1] if "--side" in argv and argv.index("--side") + 1 < len(argv) else None
    named = named_side()
    SIDE = asked if asked in SIDES else (named or "claude")
    if "--check" in argv:
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")
        cfg = room.config()
        print(say_roster(room.token_for(SIDE), cfg))
        return 0
    if gone():
        return 0
    if named is not None and named != SIDE:
        # config.json does not name this side (turned off, or the other side runs it): nothing to do
        # here; a shortcut of the Claude side that still starts this hands collecting back
        log(f"not started: config.json names {named or 'no side'} for the helper, not {SIDE}")
        if SIDE == "claude" and hand_back() is not None:
            log("the plain collector of the Claude side was started instead")
        return 0
    cfg = room.config()
    token = room.token_for(SIDE)
    app = ((cfg.get("sides") or {}).get(SIDE) or {}).get("bot_id", "")
    if not token or not app:
        log(f"no Bot of the {SIDE} side set up here")
        sys.stderr.write(f"找不到這台 {SIDE} 這一邊的機器人設定。\n")
        return 1
    lock = take_lock()
    if lock is None:
        return 0  # one is already running
    log(f"starting on the {SIDE} side")
    note(force=True, bot=str(app), started=time.time(), online=None, beat=None, registered=None,
         commands_ok=None, commands_tried=None, commands_tries=0, commands_error=None, commands_next=None,
         commands_in=None, commands_left=None, commands_saved=None,
         core=room.loaded_core(), files=own_files(),  # what it runs, as a collector notes it (setup compares)
         python=sys.executable)  # and the Python that runs it (setup's switch of Python compares)
    stop = threading.Event()
    if SIDE == "claude":
        # mail for this computer's Claude conversations, whether or not any of them is idle; if another
        # collector already has this side, stand by and take over when it goes
        threading.Thread(target=room.serve, args=(SIDE,), kwargs={"standby": True, "log": log},
                         daemon=True, name="collector").start()
    else:
        threading.Thread(target=keep_roles, args=(stop,), daemon=True, name="roles").start()
    # the slash commands on a thread of their own: a failed registering is tried again later, whether
    # or not the gateway connection is up
    threading.Thread(target=keep_registering, args=(token, app, cfg, stop), daemon=True, name="commands").start()
    wait = 5
    while True:
        started = time.time()
        try:
            session(token, cfg, app)
        except Ended as e:
            stop.set()
            end(str(e))
        except Exception as exc:
            log(f"connection ended: {type(exc).__name__}: {str(exc)[:120]}")
        wait = 5 if time.time() - started > 300 else min(wait * 2, 300)
        end_at = time.time() + wait
        while time.time() < end_at:  # still looking whether to end while it waits to connect again
            why = why_end()
            if why:
                stop.set()
                end(why)
            time.sleep(1.0)


if __name__ == "__main__":
    sys.exit(main())
