"""Discord AI room: Claude and Codex conversations on several computers work together through
one private Discord channel (#ai-room) and its threads, with their owner (called JJ in every
message) watching and directing from Discord.

One bot per computer and AI kind, a name tag per conversation, a roster per computer, and no
resident Discord plugin: reading and posting run only when called; one shared poller per
computer fetches Discord; each registered conversation keeps one small waiter that wakes it.

Files (~/.ai-room/, local, not synced):
  config.json     guild, main channel, humans, allowed authors, per-side bot id + token file
  registry.json   who takes part: side, session, name tag, threads
  state/          poll cursors, per-session inbox, waiter tokens, poller lock, activity
  files/          downloaded attachments, per thread

Message header (first line of every AI message), written by `send` automatically:
    [寄件名牌]→[收件名牌]：…   [寄件]→[收件A,收件B]：…   [寄件]→[全部]：…
JJ may instead start with @名牌 (one or more). Wake rule for a conversation tagged L:
- never for its own messages (header sender == L);
- addressed (header or @): wake L if named; "全部" wakes the thread's subscribers;
- not addressed: JJ or another bot wakes the thread's subscribers; our own bot does not.
JJ-only commands in any watched channel, exactly: !名冊  !串  !說明  (answered by the poller,
never wake anyone; whichever side sees one first answers, once per computer). JJ-only switches:
!停 (no conversation on any computer is woken by AI-written messages any more) and !繼續.
Each conversation also has a budget of AI-written messages that may wake it (config "limits",
default 40 per 30 minutes, a warning at 300 per day, a pause at 600 per day); over it, that
conversation is paused and JJ is @-mentioned. JJ's own messages always wake.
Message text is never logged or stored; the token is never printed.

Usage (session id from CLAUDE_CODE_SESSION_ID / CODEX_THREAD_ID unless --session):
  ai_room.py join-room [--label 名牌] [--threads main,<thread id>] [--new-thread "12-01 任務名"] [--note "負責什麼"]
  ai_room.py leave-room | who | sync   (who: everyone on every computer; sync: drop deleted/closed threads)
  ai_room.py register --label Claude-品牌 --threads main,<thread id>     join / part --threads …
  ai_room.py leave | list
  ai_room.py read [--thread main|<id>] [--limit 20]
  ai_room.py send "內容" --to Codex[,PC2-任務|全部] [--thread main|<id>] [--file path …] [--reply <msg id>] [--ping]
  ai_room.py threads | new-thread --name "12-01 任務名" [--from <msg id>]
  ai_room.py download --thread <id> --message <msg id>
  ai_room.py react --thread <id> --message <msg id> [--emoji ✅]
  ai_room.py wait        (Stop hook, asyncRewake: waits for this conversation's messages)
"""
import argparse
import hashlib
import json
import os
import re
import sys
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(os.environ.get("AI_ROOM_HOME") or Path.home() / ".ai-room")
REGISTRY = ROOT / "registry.json"
CONFIG = ROOT / "config.json"
STATE = ROOT / "state"
FILES = ROOT / "files"
MAIN = "main"
ALL = "全部"
WAKE = 2
API = "https://discord.com/api/v10"
UA = "DiscordBot (local-ai-room, 1.0)"
CONTROL = ("!停", "!繼續")
COMMANDS = ("!名冊", "!串", "!誰", "!說明") + CONTROL
LIMITS = {"per_30min": 40, "day_warn": 300, "day_pause": 600}  # AI messages that wake one conversation
QUEUED, SEEN = "⏳", "👀"  # on a message: waiting in a conversation's inbox / shown to it by `read`
REMIND_IDLE, REMIND_BUSY = 20, 600  # an unread notice is repeated once: when the turn ends / while still working
UNREAD_ALERT = 600  # mail unread this long by a conversation that is neither waiting nor working: tell the owner
UNRESOLVED_TELL = 300  # the owner's message names a role we still cannot look up after this long: tell him
GATEWAY_HOST, GATEWAY_PATH = "gateway.discord.gg", "/?v=10&encoding=json"

_HEADER = re.compile(r"^\s*[\[［]([^\]］]{1,40})[\]］]\s*(?:→|->|➡)\s*[\[［]([^\]］]{1,200})[\]］]")
_AT = re.compile(r"^\s*((?:[@＠][^\s@＠：:，,。！？!?、；;]{1,40}[\s，,]*)+)")
_AT_TOKEN = re.compile(r"[@＠]([^\s@＠：:，,。！？!?、；;]{1,40})")
_LABEL_BAD = re.compile(r"[\[\]［］,，、/@＠｜（）()\s]")


# ---------------------------------------------------------------- addressing

def parse_header(content):
    """(sender tag or None, [recipient tags] or None) from the start of a message."""
    text = content or ""
    m = _HEADER.match(text)
    if m:
        return m.group(1).strip(), [r.strip() for r in re.split(r"[,，、/]", m.group(2)) if r.strip()]
    m = _AT.match(text)
    if m:
        toks = [t for t in _AT_TOKEN.findall(m.group(1)) if t]
        return None, [ALL if t.lower() in ("everyone", "here") else t for t in toks]
    return None, None


def _named(names, recipients, prefix, known=()):
    """Is any of `names` among `recipients`? With prefix=True (JJ's @ form, where Chinese text
    may follow the tag without a space) "@監督幫我看" also counts for 監督, but "@Claude-品牌"
    never counts for "Claude": the next character must not continue a tag (letters, digits,
    - or _), and a recipient that is exactly someone else's tag is never a prefix match."""
    for r in recipients:
        for n in names:
            if not n:
                continue
            if r == n:
                return True
            if (prefix and r.startswith(n) and r not in known
                    and not re.match(r"[A-Za-z0-9_\-]", r[len(n)])):
                return True
    return False


def wakes(content, author_id, own_bot_id, label, subscribed=True, aliases=(), known=()):
    """Should a message wake the conversation tagged `label` (or one of its `aliases`)?"""
    names = {label, *aliases}
    sender, recipients = parse_header(content)
    if sender is not None and sender in names:
        return False
    if recipients is not None:
        return _named(names, recipients, sender is None, known) or (ALL in recipients and subscribed)
    if not subscribed or str(author_id) == str(own_bot_id):
        return False
    return True


# ---------------------------------------------------------------- files

def read_json(path, default):
    try:  # utf-8-sig: a file saved by Notepad or Windows PowerShell may start with a byte-order mark
        return json.loads(Path(path).read_text("utf-8-sig"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, path)


def config():
    return read_json(CONFIG, {})


def load():
    data = read_json(REGISTRY, {})
    data.setdefault("version", 1)
    data.setdefault("sessions", [])
    return data


def save(data):
    write_json(REGISTRY, data)


def find(side, session, data=None):
    for s in (data or load())["sessions"]:
        if s.get("side") == side and s.get("session") == session:
            return s
    return None


def channels_for(entry, main_id):
    out = []
    for t in entry.get("threads") or []:
        cid = main_id if t == MAIN else str(t)
        if cid not in out:
            out.append(cid)
    return out


def _side(args=None):
    if args is not None and getattr(args, "side", None):
        return args.side
    if os.environ.get("CLAUDE_CODE_SESSION_ID"):
        return "claude"
    if os.environ.get("CODEX_THREAD_ID"):
        return "codex"
    return "claude"


def _session(args=None):
    sid = (getattr(args, "session", None) if args is not None else None) \
        or os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CODEX_THREAD_ID") or ""
    if not sid:
        sys.exit("找不到這個對話的編號：請加 --session，或在 Claude / Codex 對話裡執行。")
    return sid


def _list(text):
    return [t.strip() for t in re.split(r"[,，\s]+", text or "") if t.strip()]


# ---------------------------------------------------------------- Discord REST (lazy imports)

class RateLimited(Exception):
    def __init__(self, wait):
        self.wait = wait


class Unresolved(Exception):
    """Who a message names cannot be looked up just now (the role list would not read)."""


def token_for(side):
    sc = (config().get("sides") or {}).get(side) or {}
    tf = sc.get("token_file")
    if tf:
        try:
            data = Path(tf).read_bytes()
        except OSError:
            return ""
        # Notepad may save it with a byte-order mark, and Windows PowerShell's ">" writes UTF-16
        encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
        for line in data.decode(encoding, errors="replace").splitlines():
            if line.strip().startswith("DISCORD_BOT_TOKEN="):
                return line.split("=", 1)[1].strip()
    return ""


def api(token, method, path, body=None, files=None):
    import urllib.error
    import urllib.request
    headers = {"Authorization": "Bot " + token, "User-Agent": UA}
    data = None
    if files:
        boundary = "----airoom" + uuid.uuid4().hex
        parts = []
        payload = dict(body or {})
        payload["attachments"] = [{"id": i, "filename": Path(f).name} for i, f in enumerate(files)]
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="payload_json"\r\n'
                     f'Content-Type: application/json\r\n\r\n'.encode() + json.dumps(payload).encode() + b"\r\n")
        for i, f in enumerate(files):
            name = Path(f).name.replace('"', "_")
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="files[{i}]"; filename="{name}"\r\n'
                         f'Content-Type: application/octet-stream\r\n\r\n'.encode() + Path(f).read_bytes() + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        data = b"".join(parts)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(API + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as err:
        if err.code == 429:
            try:
                wait = float(json.loads(err.read()).get("retry_after", 5))
            except Exception:
                wait = 5.0
            raise RateLimited(wait)
        detail = err.read()[:300].decode("utf-8", "replace")
        raise RuntimeError(f"Discord {err.code}: {detail}")


def resolve_channel(thread):
    cfg = config()
    if not thread or thread == MAIN:
        return cfg["main"]
    return str(thread)


def check_channel(token, channel):
    """Only #ai-room and its threads."""
    cfg = config()
    if channel == cfg["main"]:
        return
    ch = api(token, "GET", f"/channels/{channel}")
    if str(ch.get("parent_id")) != cfg["main"]:
        sys.exit("只能用 #ai-room 和它底下的討論串。")


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ---------------------------------------------------------------- commands

class _RegistryLock:
    """Shared lock for registry writes (both sides), waits up to ~5 s."""

    def __enter__(self):
        for _ in range(25):
            self.f = try_lock(STATE / "registry.lock")
            if self.f is not None:
                return self
            time.sleep(0.2)
        sys.exit("名冊正在被別的對話更新，請稍後再試一次。")

    def __exit__(self, *exc):
        self.f.close()


def _check_label(label, side, sid, data):
    if not label or label == ALL or _LABEL_BAD.search(label) or len(label) > 40:
        sys.exit("名牌不能是「全部」，不能有空白或 [ ] ( ) （ ） , ， 、 / @ ｜ 這些字，最多 40 字。")
    for s in data["sessions"]:
        if s.get("side") == side and s.get("session") == sid:
            continue
        if label == s.get("label") or label in (s.get("aliases") or []):
            sys.exit(f"名牌「{label}」已經有人用了（{s['side']} {s['session']}），請換一個。")


def _labels_elsewhere(side, strict=False):
    """Tags and aliases other computers have published in the roster thread -> who published them.
    Empty when the thread cannot be read (this check is a courtesy, the local one is the rule),
    unless strict: then the error is raised, for callers that must not mistake that for "none"."""
    cfg = config()
    thread = cfg.get("roster_thread")
    if not thread:
        return {}
    try:
        msgs = api(token_for(side), "GET", f"/channels/{thread}/messages?limit=50")
    except Exception:
        if strict:
            raise
        return {}
    latest = {}
    for m in sorted(msgs or [], key=lambda x: int(x["id"])):
        text = m.get("content") or ""
        latest[text.split("：", 1)[0]] = text
    mine = f"[{cfg.get('machine', '本機')}-"
    out = {}
    for head, text in latest.items():
        if head.startswith(mine):
            continue
        owner = head.lstrip("[").split("]")[0]
        for line in text.splitlines():
            m = re.match(r"-\s*(?:呼叫\s*[@＠]([^（｜\s]+)|\[([^\]]+)\])", line.strip())
            if not m:
                continue
            out[m.group(1) or m.group(2)] = owner
            for group in re.findall(r"（(?:別名|舊名)\s*([^）]*)）", line):
                for alias in re.split(r"[、,，\s]+", group):
                    if alias.strip("@＠"):
                        out[alias.strip("@＠")] = owner
    return out


def _check_elsewhere(label, others, taken=(), auto=False):
    """A tag someone on another computer already uses would wake both: refuse it, or for an
    automatic tag add this computer's name."""
    if label not in others:
        return label
    machine = config().get("machine", "本機")
    if not auto:
        sys.exit(f"名牌「{label}」在別台電腦已經有人用了（{others[label]}），請換一個，例如「{label}-{machine}」。")
    alt, n = f"{label}-{machine}", 2
    while alt in others or alt in taken:
        alt, n = f"{label}-{machine}-{n}", n + 1
    return alt


def _check_threads(side, threads):
    cfg = config()
    token = token_for(side)
    for t in threads:
        if t == MAIN:
            continue
        if not re.fullmatch(r"\d{17,20}", t):
            sys.exit(f"討論串編號格式不對：{t}")
        if token:
            try:
                ch = api(token, "GET", f"/channels/{t}")
            except Exception:
                sys.exit(f"讀不到討論串 {t}，請確認編號。")
            if str(ch.get("parent_id")) != cfg["main"]:
                sys.exit(f"{t} 不是 #ai-room 底下的討論串。")


def cmd_roster(args):
    if args.action == "list":
        return _roster(args)
    with _RegistryLock():
        rc = _roster(args)
    publish_roster(_side(args))
    return rc


def thread_names(token):
    """Thread id -> name for #ai-room's threads (active ones), cached for 10 minutes."""
    cache = STATE / "thread-names.json"
    data = read_json(cache, {})
    if time.time() - data.get("t", 0) < 600 and data.get("names"):
        return data["names"]
    cfg = config()
    try:
        got = api(token, "GET", f"/guilds/{cfg['guild']}/threads/active")
        names = {str(t["id"]): t["name"] for t in (got or {}).get("threads", []) if str(t.get("parent_id")) == cfg["main"]}
    except Exception:
        names = data.get("names") or {}
    names.update({k: v for k, v in (data.get("names") or {}).items() if k not in names})
    write_json(cache, {"t": time.time(), "names": names})
    return names


def _where(threads, names=None):
    """Discord renders <#id> as a clickable channel/thread name, so JJ can jump straight there."""
    main = config().get("main", "")
    return "、".join(f"<#{main}>" if t == MAIN else f"<#{t}>" for t in threads or []) or "（沒有）"


def _alias_note(e):
    """Other names that also reach this conversation, shown next to its tag."""
    return f"（別名 {'、'.join('@' + a for a in e['aliases'])}）" if e.get("aliases") else ""


def _call_line(e, with_side=False):
    """How to address this conversation: what follows 呼叫 is exactly what JJ types."""
    return f"- 呼叫 @{e['label']}" + (f"（{e['side']}）" if with_side else "") + _alias_note(e)


def publish_roster(side):
    """Keep one message per computer and side in the roster thread, edited on every change and
    every 30 minutes as a sign of life, so anyone can see who can be addressed and who is around."""
    cfg = config()
    thread = cfg.get("roster_thread")
    token = token_for(side)
    if not thread or not token:
        return
    machine = cfg.get("machine", "本機")
    names = thread_names(token)
    rows = [_call_line(e) + f"｜參加 {_where(e.get('threads'), names)}" + (f"｜負責：{e['note']}" if e.get("note") else "")
            for e in load()["sessions"] if e.get("side") == side]
    kind = "Claude" if side == "claude" else "Codex"
    text = (f"[{machine}-{side}-名冊]→[JJ]：{machine} 的 {kind} 對話｜最後在線 {time.strftime('%m-%d %H:%M')}\n"
            "要叫誰：到任務串或主頻道，開頭打 @名字。\n"
            + ("\n".join(rows) or "（目前沒有）"))[:1990]
    state = STATE / f"roster-msg-{side}.json"
    mid = read_json(state, {}).get("id")
    body = {"content": text, "allowed_mentions": {"parse": []}}
    try:
        if mid:
            try:
                api(token, "PATCH", f"/channels/{thread}/messages/{mid}", body)
                return
            except Exception:
                pass  # deleted or not ours any more: post a new one
        msg = api(token, "POST", f"/channels/{thread}/messages", body)
        write_json(state, {"id": msg["id"]})
    except Exception:
        pass  # the roster note is best effort; the local registry is the truth


def cmd_roles(args):
    """Make / remove the tag roles now and say what the state is."""
    side = _side(args)
    if config().get("manage_roles") != side:
        print("這台的這一邊沒有負責建立名牌身分組（config.json 的 manage_roles）。")
        return 0
    sync_roles(side, force=True)
    st = read_json(STATE / "roles-sync.json", {})
    if st.get("error"):
        print("沒有完成：" + st["error"])
        return 1
    print("名牌身分組（這台建的）：" + ("、".join("@" + n for n in sorted((st.get("made") or {}).values())) or "（沒有）"))
    if st.get("conflicts"):
        print("這些名牌跟伺服器原有的身分組同名，沒有另外建，從 @ 選單選不到，請用打字的：" + "、".join(st["conflicts"]))
    return 0


def cmd_sync(args):
    side = _side(args)
    token = token_for(side)
    cfg = config()
    data = api(token, "GET", f"/guilds/{cfg['guild']}/threads/active")
    active = {str(t["id"]) for t in (data or {}).get("threads", []) if str(t.get("parent_id")) == cfg["main"]}
    gone = sync_threads(token, side, active, force=True)
    publish_roster(side)
    print("\n".join(f"「{n}」已{h}，已從名冊移除" for _, n, h in gone) or "名冊和 Discord 一致，不用改。")
    return 0


def cmd_who(args):
    """Everyone registered on every computer, from the roster thread."""
    cfg = config()
    thread = cfg.get("roster_thread")
    if not thread:
        sys.exit("設定裡沒有 roster_thread。")
    token = token_for(_side(args))
    msgs = api(token, "GET", f"/channels/{thread}/messages?limit=50")
    latest = {}
    for m in sorted(msgs, key=lambda x: int(x["id"])):
        head = (m.get("content") or "").split("：", 1)[0]
        latest[head] = m.get("content") or ""
    names = thread_names(token)
    names[cfg["main"]] = "主頻道 #ai-room"
    text = "\n\n".join(latest.values()) or "（名冊串是空的）"
    print(re.sub(r"<#(\d+)>", lambda m: f"「{names.get(m.group(1), m.group(1))}」({m.group(1)})", text))
    return 0


def _roster(args):
    data = load()
    if args.action == "list":
        if not data["sessions"]:
            print("（名冊是空的）")
        for s in data["sessions"]:
            print(f"[{s['label']}] {s['side']} {s['session']}  串：{', '.join(s.get('threads') or [])}"
                  + (f"  備註：{s['note']}" if s.get("note") else ""))
        return 0
    side, sid = _side(args), _session(args)
    entry = find(side, sid, data)
    if args.action == "register":
        if not args.label:
            sys.exit("請加 --label <名牌>。")
        _check_label(args.label, side, sid, data)
        if not entry or entry.get("label") != args.label:
            _check_elsewhere(args.label, _labels_elsewhere(side))
        threads = _list(args.threads) or [MAIN]
        _check_threads(side, threads)
        if entry:
            entry.update(label=args.label, threads=threads, note=args.note or entry.get("note", ""))
        else:
            data["sessions"].append({"side": side, "session": sid, "label": args.label, "threads": threads,
                                     "note": args.note, "joined": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        save(data)
        print(f"已登記 [{args.label}]，參加：{', '.join(threads)}。這一輪結束後開始等訊息。")
        return 0
    if not entry:
        sys.exit("這個對話還沒登記，先用 register。")
    if args.action == "join":
        _check_threads(side, _list(args.threads))
        for t in _list(args.threads):
            if t not in entry["threads"]:
                entry["threads"].append(t)
    elif args.action == "part":
        drop = set(_list(args.threads))
        entry["threads"] = [t for t in entry["threads"] if t not in drop]
    elif args.action == "leave":
        data["sessions"] = [s for s in data["sessions"] if s is not entry]
        save(data)
        print(f"[{entry['label']}] 已離開名冊，之後不會被叫醒。")
        return 0
    save(data)
    print(f"[{entry['label']}] 現在參加：{', '.join(entry['threads'])}")
    return 0


def cmd_join_room(args):
    """One step for a conversation: register (or update) itself, follow threads, tell JJ."""
    side, sid = _side(args), _session(args)
    threads = _list(args.threads) or [MAIN]
    created = []
    for name in (args.new_thread or []):
        cfg = config()
        t = api(token_for(side), "POST", f"/channels/{cfg['main']}/threads",
                {"name": name[:100], "auto_archive_duration": 10080, "type": 11})
        created.append((t["id"], t["name"]))
        threads.append(t["id"])
    others = {} if find(side, sid) else _labels_elsewhere(side)
    with _RegistryLock():
        data = load()
        entry = find(side, sid, data)
        if entry:
            label = entry["label"]
            _check_threads(side, threads)
            for t in threads:
                if t not in entry["threads"]:
                    entry["threads"].append(t)
            if args.note:
                entry["note"] = args.note
        else:
            label = args.label or _auto_label(side, data)
            taken = {x for e in data["sessions"] for x in [e.get("label"), *(e.get("aliases") or [])]}
            label = _check_elsewhere(label, others, taken, auto=not args.label)
            _check_label(label, side, sid, data)
            _check_threads(side, threads)
            entry = {"side": side, "session": sid, "label": label, "threads": threads,
                     "note": args.note, "joined": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
            data["sessions"].append(entry)
        save(data)
    publish_roster(side)
    _sync_roles_quietly(side)
    print(f"[{label}] 已加入，參加：{', '.join(entry['threads'])}。這一輪結束後開始等訊息。")
    if not args.quiet:
        cfg = config()
        token = token_for(side)
        where = "、".join("主頻道" if t == MAIN else t for t in entry["threads"])
        text = (f"[{label}]→[JJ]：{cfg.get('machine', '')} 的 {side} 對話加入討論，名牌 {label}，參加 {where}。"
                + (f"負責：{entry.get('note')}" if entry.get("note") else "")
                + "".join(f"\n開了新討論串「{n}」（{i}）。" for i, n in created))
        api(token, "POST", f"/channels/{cfg['main']}/messages", {"content": text[:1990], "allowed_mentions": {"parse": []}})
    return 0


def _sync_roles_quietly(side):
    try:
        sync_roles(side, force=True)
    except Exception:
        pass  # the @ menu entry is a convenience; typing @tag always works


def cmd_leave_room(args):
    side, sid = _side(args), _session(args)
    with _RegistryLock():
        data = load()
        entry = find(side, sid, data)
        if not entry:
            print("這個對話不在名冊上。")
            return 0
        data["sessions"] = [s for s in data["sessions"] if s is not entry]
        save(data)
    publish_roster(side)
    _sync_roles_quietly(side)
    print(f"[{entry['label']}] 已離開，之後不會被叫醒。")
    if not args.quiet:
        cfg = config()
        api(token_for(side), "POST", f"/channels/{cfg['main']}/messages",
            {"content": f"[{entry['label']}]→[JJ]：離開討論。", "allowed_mentions": {"parse": []}})
    return 0


def _auto_label(side, data):
    base = ("Claude" if side == "claude" else "Codex") + "-" + re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_-]", "", Path.cwd().name)[:16]
    taken = {s.get("label") for s in data["sessions"]} | {a for s in data["sessions"] for a in (s.get("aliases") or [])}
    label, n = base, 2
    while label in taken:
        label, n = f"{base}-{n}", n + 1
    return label


def _my_label(side):
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CODEX_THREAD_ID") or ""
    e = find(side, sid) if sid else None
    return e["label"] if e else None


def _embeds(m):
    """Pictures and link cards Discord shows in `embeds` instead of as files (a pasted image link,
    a bot's card). Described only: their addresses are not Discord files and are not fetched."""
    out = []
    for e in m.get("embeds") or []:
        pic = next((x.get("url") for x in (e.get("image"), e.get("thumbnail"), e.get("video")) if x and x.get("url")), None)
        words = " — ".join(x for x in (e.get("title"), e.get("description")) if x)
        if pic or words or e.get("url"):
            out.append({"text": words, "image": pic, "url": e.get("url")})
    return out


def _snapshots(m, channel):
    """The copies a forwarded message carries (Discord puts them in `message_snapshots`, not in
    `content`). The original's id and channel are in the forward's `message_reference`; its files
    are copied into the channel the forward is in (`channel`), and are fetched from there."""
    ref = m.get("message_reference") or {}
    out = []
    for s in m.get("message_snapshots") or []:
        snap = s.get("message") or {}
        out.append({"kind": "轉發", "channel": channel, "source": str(ref.get("channel_id") or channel),
                    "id": ref.get("message_id"), "author": None, "text": snap.get("content") or "",
                    "attachments": snap.get("attachments") or [], "embeds": _embeds(snap)})
    return out


def lookup(token, channel, page=None):
    """How to find a replied-to message Discord left out of a reply (it may skip the lookup):
    first among the messages already read (`page`, by id), else asked for, and only in this same
    channel, where a reply's original always is. None: Discord says it is not there."""
    page = page or {}

    def find(ch, mid):
        if mid in page:
            return page[mid]
        if ch != channel:
            raise LookupError("not this channel")
        try:
            return api(token, "GET", f"/channels/{channel}/messages/{mid}")
        except RuntimeError as err:
            if str(err).startswith("Discord 404"):
                return None
            raise
    return find


def carried(m, channel, find=None):
    """What one message shows besides its own words and files: the copy a forward carries, and the
    message it replies to (with that one's forwarded copy, if it is a forward itself). Each part has
    the channel its files were posted in, so they can be fetched. A replied-to message that is not
    there has `text` None, and `gone` tells deleted (Discord says so) from not readable just now.
    `find` (see `lookup`) fetches an original Discord left out; without it, that one is not read."""
    parts = _snapshots(m, channel)
    ref = m.get("message_reference") or {}
    if m.get("type") == 19 and ref.get("type", 0) == 0:  # a reply
        rid, rch = str(ref.get("message_id") or ""), str(ref.get("channel_id") or channel)
        if "referenced_message" in m:  # Discord looked it up: null means it is deleted
            rm, gone = m["referenced_message"], m["referenced_message"] is None
        else:
            rm, gone = None, False
            if find and rid:
                try:
                    rm = find(rch, rid)
                    gone = rm is None
                except Exception:
                    rm = None
        if not rm:
            parts.append({"kind": "回覆", "channel": rch, "id": rid, "author": None, "text": None,
                          "gone": gone, "attachments": [], "embeds": []})
        else:
            who = rm.get("author") or {}
            rch = str(rm.get("channel_id") or rch)
            parts.append({"kind": "回覆", "channel": rch, "id": str(rm.get("id") or rid),
                          "author": who.get("global_name") or who.get("username") or "?",
                          "text": rm.get("content") or "", "attachments": rm.get("attachments") or [],
                          "embeds": _embeds(rm)})
            for p in _snapshots(rm, rch):
                p["kind"] = "回覆的轉發"
                parts.append(p)
    return parts


FILE_PREFIX = {"轉發": "fwd-", "回覆": "re-", "回覆的轉發": "re-fwd-"}
_DEVICE = re.compile(r"(CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³]|CONIN\$|CONOUT\$)", re.I)


def safe_name(name, fallback):
    """A file name as Windows will really write it: no characters it refuses, no trailing spaces or
    dots (Windows drops them, so `a.png.` would land on `a.png`), not a device name such as CON,
    not so long that the path breaks. `fallback` when nothing is left."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", name or "").rstrip(" .")
    if len(name) > 100:
        ext = Path(name).suffix[:20]
        name = name[:100 - len(ext)].rstrip(" .") + ext
    name = name.rstrip(" .") or fallback  # a cut extension may end in a space again
    if _DEVICE.fullmatch(name.split(".")[0].rstrip(" ")):
        name = "_" + name
    return name


def message_files(m, channel, find=None):
    """Every file one message shows, its own first, then a forward's and a replied-to message's.
    Each gets a name no other file of the same message takes once Windows has written it: two
    pasted pictures are both `image.png`, and one must not overwrite the other. Same message,
    same names, every time."""
    items = [("", channel, a) for a in m.get("attachments") or []]
    for p in carried(m, channel, find):
        items += [(FILE_PREFIX[p["kind"]], p["channel"], a) for a in p["attachments"]]
    used, out = set(), []
    for i, (prefix, ch, a) in enumerate(items, 1):
        base = safe_name(a.get("filename"), str(a.get("id") or i))
        name, k = prefix + base, i
        while name.casefold() in used:  # Windows does not tell IMAGE.png from image.png
            name, k = f"{prefix}{k}-{base}", k + 1
        used.add(name.casefold())
        out.append({"channel": ch, "attachment": a, "name": name})
    return out


def _oneline(text):
    return (text or "").replace("\r", "").replace("\n", " ⏎ ")


def _print_embeds(embeds, indent):
    for e in embeds:
        extra = "".join(f"（{k}：{v}）" for k, v in (("圖", e["image"]), ("連結", e["url"])) if v)
        print(f"{indent}嵌入：{_oneline(e['text'])}{extra}")


def cmd_read(args):
    side = _side(args)
    token = token_for(side)
    channel = resolve_channel(args.thread)
    check_channel(token, channel)
    msgs = api(token, "GET", f"/channels/{channel}/messages?limit={max(1, min(100, args.limit))}")
    if msgs:
        _mark_read(_session_quiet(args), channel, [m["id"] for m in msgs], side)
    cfg = config()
    page = {m["id"]: m for m in msgs}
    find = lookup(token, channel, page)
    for m in reversed(msgs):
        author = m.get("author", {})
        name = author.get("global_name") or author.get("username", "?")
        said = _as_owner(m, cfg) if m.get("type") == 20 else None
        if said:  # a slash command of the owner, carried by a trusted bot: these are his words
            name, author = f"{said['author'].get('username')}（本人，由 {name} 的斜線指令代發）", said["author"]
        atts = m.get("attachments") or []
        att = f" +{len(atts)}附件" if atts else ""
        print(f"[{m['timestamp'][:19].replace('T', ' ')}] {name}（{author.get('id')}）(id: {m['id']}{att}): {_oneline(m.get('content'))}")
        # its own embeds: those with a picture, or all of them when it has no words (a bot's card);
        # a link's preview card adds nothing to the link already in its words
        _print_embeds([e for e in _embeds(m) if e["image"] or not (m.get("content") or "").strip()], "    ")
        parts = carried(m, channel, find)
        for p in parts:
            n = len(p["attachments"])
            att = f" +{n}附件" if n else ""
            if p["kind"] == "回覆" and p["text"] is None:
                why = "原訊息已刪除" if p.get("gone") else "原訊息現在讀不到，稍後再讀這一則"
                print(f"    ↳ 回覆 {p['id']}：{why}")
                continue
            if p["kind"] == "回覆" and p["id"] in page:  # its whole text is already on this page
                print(f"    ↳ 回覆上面 {p['id']}（{p['author']}{att}）")
                continue
            if p["kind"] == "回覆":
                print(f"    ↳ 回覆 {p['author']} 的 {p['id']}{att}：{_oneline(p['text'])}")
            else:
                print(f"    ↳ {p['kind']}自 <#{p['source']}> 的 {p['id']}{att}：{_oneline(p['text'])}")
            _print_embeds(p["embeds"], "      ")
        if any(p["attachments"] for p in parts):
            print(f"    （轉發、回覆的附件也用 download --message {m['id']} 下載）")
    return 0


def _session_quiet(args=None):
    return (getattr(args, "session", None) if args is not None else None) \
        or os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CODEX_THREAD_ID") or ""


def _mark_read(sid, channel, ids, side=None):
    """`ids`: the messages this conversation has just been shown by `read`. They are dropped from
    its queued wake items, and remembered, because the poller may only reach them later. Only
    these exact messages: an earlier one that `read --limit 1` did not show is still unread."""
    ids = {str(i) for i in ids or []}
    if not sid or not ids:
        return
    _forget_notified(sid, channel, ids)
    if side:  # whoever collects mail for this side turns the hourglass into eyes on its next round
        try:
            acks = STATE / f"acks-{side}.jsonl"
            acks.parent.mkdir(parents=True, exist_ok=True)
            if acks.exists() and acks.stat().st_size > 512 * 1024:
                acks.unlink()  # nobody has collected for a long time: these marks no longer matter
            with open(acks, "a", encoding="utf-8") as f:
                f.write(json.dumps({"sid": sid, "ch": channel, "ids": sorted(ids, key=int)}) + "\n")
            poke(side)  # look now: 👀 should not wait for the next interval
        except (OSError, ValueError):
            pass
    marks_file = STATE / "read" / f"{sid}.json"
    marks = read_json(marks_file, {})
    seen = marks.get(channel)
    seen = seen if isinstance(seen, list) else []  # an older format kept one highest id: not usable
    marks[channel] = (seen + sorted(ids - set(seen), key=int))[-500:]
    write_json(marks_file, marks)
    p = inbox_path(sid)
    if not p.exists():
        return
    tmp = p.with_name(f"{p.name}.{os.getpid()}.marking")
    try:
        os.replace(p, tmp)
    except OSError:
        return
    keep = []
    try:
        for line in tmp.read_text("utf-8").splitlines():
            try:
                it = json.loads(line)
            except ValueError:
                continue
            if it.get("channel") == channel:
                if "n" not in it:
                    if str(it.get("id")) in ids:
                        continue
                else:  # a pointer to messages missed during a pause: gone once all of them were shown
                    pointed = [str(x) for x in (it.get("ids") or [it.get("id")])]  # older form: just the last one
                    left = [x for x in pointed if x not in ids]
                    if not left:
                        continue
                    if len(left) != len(pointed):
                        line = json.dumps({**it, "ids": left, "n": len(left), "id": left[-1]}, ensure_ascii=False)
            keep.append(line)
    finally:
        if keep:
            with open(p, "a", encoding="utf-8") as f:
                f.write("\n".join(keep) + "\n")
        try:
            tmp.unlink()
        except OSError:
            pass


def cmd_send(args):
    side = _side(args)
    label = args.as_label or _my_label(side)
    if not args.raw and not label:
        sys.exit("這個對話還沒登記名牌：先 register，或用 --as <名牌>。")
    token = token_for(side)
    channel = resolve_channel(args.thread)
    check_channel(token, channel)
    text = args.text
    head = ""
    if not args.raw:
        to = ",".join(_list(args.to)) or ALL
        head = f"[{label}]→[{to}]："
    files = [str(Path(f).resolve()) for f in (args.file or [])]
    for f in files:
        if not Path(f).is_file():
            sys.exit(f"找不到檔案：{f}")
        if Path(f).stat().st_size > 10 * 1024 * 1024:
            sys.exit(f"檔案超過 10MB（Discord 預設上限），請改放共用磁碟：{f}")
    allowed = {"parse": [], "replied_user": False}
    ping = ""
    if args.ping:  # a real mention, so JJ's phone rings: only for "your decision is needed" or "stuck"
        humans = [str(h) for h in (config().get("humans") or [])]
        ping = " " + " ".join(f"<@{h}>" for h in humans)
        allowed["users"] = humans
    size = 1900 - len(head) - 10 - len(ping)
    pieces = [text[i:i + size] for i in range(0, len(text), size)] or [""]
    total = len(pieces)
    ids = []
    for n, piece in enumerate(pieces):
        chunk = head + (f"（{n + 1}/{total}）" if total > 1 else "") + piece
        body = {"content": chunk + (ping if n == total - 1 else ""), "allowed_mentions": allowed}
        if n == 0 and args.reply:
            body["message_reference"] = {"message_id": args.reply, "channel_id": channel, "fail_if_not_exists": False}
        for attempt in range(4):
            try:
                msg = api(token, "POST", f"/channels/{channel}/messages", body, files if n == 0 else None)
                break
            except RateLimited as rl:
                if attempt == 3:
                    sys.exit(f"Discord 限流，已送出 {len(ids)}/{total} 段：{', '.join(ids)}")
                time.sleep(max(rl.wait, 1.0))
        ids.append(msg["id"])
    print(f"已送出（channel {channel}，id {', '.join(ids)}）")
    for f in files:
        print(f"  附件 {Path(f).name}  SHA-256 {sha256_file(f)}")
    return 0


def cmd_threads(args):
    side = _side(args)
    token = token_for(side)
    cfg = config()
    data = api(token, "GET", f"/guilds/{cfg['guild']}/threads/active")
    rows = [t for t in (data or {}).get("threads", []) if str(t.get("parent_id")) == cfg["main"]]
    if not rows:
        print("（沒有開著的討論串）")
    for t in rows:
        print(f"{t['id']}  {t['name']}")
    return 0


def cmd_new_thread(args):
    side = _side(args)
    token = token_for(side)
    cfg = config()
    body = {"name": args.name[:100], "auto_archive_duration": 10080, "type": 11}
    path = f"/channels/{cfg['main']}/messages/{args.from_msg}/threads" if args.from_msg else f"/channels/{cfg['main']}/threads"
    t = api(token, "POST", path, body)
    print(f"已開討論串 {t['id']}  {t['name']}")
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CODEX_THREAD_ID") or ""
    data = load()
    e = find(side, sid, data) if sid else None
    if e and t["id"] not in e["threads"]:
        e["threads"].append(t["id"])
        save(data)
        print(f"  [{e['label']}] 已加入這個串")
    return 0


def cmd_download(args):
    import urllib.request
    side = _side(args)
    token = token_for(side)
    channel = resolve_channel(args.thread)
    check_channel(token, channel)
    m = api(token, "GET", f"/channels/{channel}/messages/{args.message}")
    out = FILES / channel
    out.mkdir(parents=True, exist_ok=True)
    # its own, and those of what it forwards or replies to
    files = message_files(m, channel, lookup(token, channel))
    for item in files:
        a = item["attachment"]
        dest = out / f"{args.message}-{item['name']}"
        req = urllib.request.Request(a["url"], headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
            n = f.write(r.read())
        # the bytes that came, not the size Discord lists: for a picture that can be a smaller copy's
        print(f"{dest}  SHA-256 {sha256_file(dest)}  ({n} bytes)")
    if not files:
        print("這則訊息沒有附件（轉發和回覆的原訊息也沒有）。")
    return 0


def cmd_react(args):
    import urllib.parse
    side = _side(args)
    token = token_for(side)
    channel = resolve_channel(args.thread)
    check_channel(token, channel)
    api(token, "PUT", f"/channels/{channel}/messages/{args.message}/reactions/{urllib.parse.quote(args.emoji)}/@me")
    print("已加反應")
    return 0


# ---------------------------------------------------------------- waiting (hook)

def read_event():
    import threading
    box = []
    t = threading.Thread(target=lambda: box.append(sys.stdin.buffer.read()), daemon=True)
    t.start()
    t.join(5)
    try:
        ev = json.loads(box[0] or b"{}") if box else {}
    except ValueError:
        ev = {}
    return ev if isinstance(ev, dict) else {}


def host_pid():
    """PID of the claude process above this script (skips shells and launchers)."""
    if os.name != "nt":
        return os.getppid()
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return 0
    table = {}
    e = Entry()
    e.dwSize = ctypes.sizeof(Entry)
    try:
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            table[e.th32ProcessID] = (e.th32ParentProcessID, e.szExeFile.lower())
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    pid, seen = os.getpid(), set()
    while pid in table and pid not in seen:
        seen.add(pid)
        parent = table[pid][0]
        if parent in table and table[parent][1] in ("claude.exe", "claude", "codex.exe", "codex"):
            return parent
        pid = parent
    return 0


class Host:
    def __init__(self):
        self.pid = host_pid()
        self.handle = None
        if os.name == "nt" and self.pid:
            import ctypes
            from ctypes import wintypes
            self.k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self.k32.OpenProcess.restype = wintypes.HANDLE
            self.handle = self.k32.OpenProcess(0x00100000, False, self.pid)

    def alive(self):
        if not self.pid or not self.handle:
            return True
        return self.k32.WaitForSingleObject(self.handle, 0) == 0x102


def try_lock(path):
    import msvcrt
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return f
    except OSError:
        f.close()
        return None


def inbox_path(sid):
    return STATE / "inbox" / f"{sid}.jsonl"


def take_inbox(sid):
    p = inbox_path(sid)
    takings = (list(p.parent.glob(f"{p.name}.*.taking")) + list(p.parent.glob(f"{p.name}.*.marking"))
               if p.parent.exists() else [])  # left by a crash
    if p.exists() and p.stat().st_size > 0:
        taking = p.with_name(f"{p.name}.{os.getpid()}.taking")
        try:
            os.replace(p, taking)
            takings.append(taking)
        except OSError:
            pass  # being appended right now: next loop
    items = []
    for t in takings:
        try:
            lines = t.read_text("utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                items.append(json.loads(line))
            except ValueError:
                pass
        try:
            t.unlink()
        except OSError:
            pass
    return items


def deliver(sid, item):
    p = inbox_path(sid)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(item, ensure_ascii=False) + "\n")


# -- ⏳ / 👀 on the message itself, so its writer can see it arrived and when it was read ----------
# Only the process that collects mail for a side (it holds poller-<side>.lock) writes marks-<side>.json
# and talks to Discord about reactions. `read` only appends to acks-<side>.jsonl.

def _mark_queued(marks, ch, mid, sid, alert=False):
    """`alert`: mail the owner should hear about if it is left unread (see _unread_alerts)."""
    if marks is None:
        return
    e = marks.setdefault(str(mid), {"ch": ch, "waiting": [], "t": time.time()})
    if sid not in e["waiting"]:
        e["waiting"].append(sid)
    if alert and sid not in e.setdefault("alert", []):
        e["alert"].append(sid)


def _mark_seen(marks, ch, mid):
    """Read before it was ever queued (the conversation was looking at the thread): 👀 straight away."""
    if marks is not None:
        marks.setdefault(str(mid), {"ch": ch, "waiting": [], "t": time.time()})


def _fold_acks(side, marks):
    """What `read` has shown since the last round: those conversations no longer wait for it."""
    p = STATE / f"acks-{side}.jsonl"
    takings = list(p.parent.glob(f"{p.name}.*.taking")) if p.parent.exists() else []  # left by a crash
    if p.exists() and p.stat().st_size > 0:
        taking = p.with_name(f"{p.name}.{os.getpid()}.taking")
        try:
            os.replace(p, taking)
            takings.append(taking)
        except OSError:
            pass  # being appended right now: next round
    for t in takings:
        try:
            lines = t.read_text("utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                ack = json.loads(line)
            except ValueError:
                continue
            if not isinstance(ack, dict):
                continue
            for mid in ack.get("ids") or []:
                e = marks.get(str(mid))
                if e and e.get("ch") == ack.get("ch") and ack.get("sid") in e.get("waiting", []):
                    e["waiting"].remove(ack["sid"])
            _alert_read(ack.get("sid"), ack.get("ch"), ack.get("ids") or [])
        try:
            t.unlink()
        except OSError:
            pass


def _flush_marks(token, marks, budget=8, show=True):
    """Put ⏳ on what is waiting, turn it into 👀 once every conversation it waited for has read it.
    A few per round, never in the way of delivering. Where a mark cannot be set (`show` is off on
    this computer, or Discord will not have it), the entry stays only for as long as someone has
    not read the message: that is what the unread alert goes by."""
    import urllib.parse

    def react(method, ch, mid, emoji):
        api(token, method, f"/channels/{ch}/messages/{mid}/reactions/{urllib.parse.quote(emoji)}/@me")

    done = 0
    for mid in sorted(marks, key=int):
        e = marks[mid]
        if time.time() - float(e.get("t", 0)) > 2 * 86400:
            del marks[mid]
            continue
        waiting = bool(e.get("waiting"))
        if not show or e.get("off"):
            if not waiting:
                del marks[mid]
            continue
        if waiting and e.get("queued"):
            continue  # ⏳ is on, nobody has read it yet
        if done >= budget:
            break
        if done:
            time.sleep(0.3)  # reactions have a tight rate of their own
        done += 1
        try:
            if waiting:
                react("PUT", e["ch"], mid, QUEUED)
                e["queued"] = True
                continue
            if e.get("queued"):
                react("DELETE", e["ch"], mid, QUEUED)
                e["queued"] = False
            react("PUT", e["ch"], mid, SEEN)
            del marks[mid]
        except RateLimited:
            break  # the rest next round
        except Exception as exc:
            e["fail"] = int(e.get("fail", 0)) + 1
            if _lost(exc) or (not waiting and (_gone(exc) or e["fail"] >= 3)):
                del marks[mid]  # the message is gone, or nobody waits for it and it cannot be marked
            elif _gone(exc) or e["fail"] >= 3:
                e["off"] = True  # reactions not allowed, or Discord keeps refusing: no more tries


# -- notices a conversation was given but has not acted on --------------------------------------

def _notified_path(sid):
    return STATE / "notified" / f"{sid}.json"


def _note_notified(sid, items):
    """Remember which messages this conversation has been told about, until `read` shows them."""
    plain = [it for it in items if "n" not in it and it.get("id")]
    if not plain:
        return
    p = _notified_path(sid)
    data = read_json(p, {})
    now = time.time()
    for it in plain:
        key = f"{it['channel']}:{it['id']}"
        old = data.get(key) or {}
        data[key] = {"channel": it["channel"], "id": str(it["id"]), "main": bool(it.get("main")),
                     "from": it.get("from", "?"), "tag": it.get("tag", ""), "human": bool(it.get("human")),
                     "t": old.get("t", now), "again": bool(old.get("again") or it.get("again"))}
    for key in [k for k, v in data.items() if now - float(v.get("t", 0)) > 86400]:
        del data[key]
    write_json(p, data)


def _forget_notified(sid, channel, ids):
    p = _notified_path(sid)
    if not p.exists():
        return
    data = read_json(p, {})
    left = {k: v for k, v in data.items() if not (v.get("channel") == channel and str(v.get("id")) in ids)}
    if len(left) == len(data):
        return
    try:
        if left:
            write_json(p, left)
        else:
            p.unlink()
    except OSError:
        pass


def _unread_notices(sid, older_than):
    """Notices given at least `older_than` seconds ago, still not read and not yet repeated. They
    are marked as repeated here: one reminder each, never a loop."""
    p = _notified_path(sid)
    if not p.exists():
        return []
    data = read_json(p, {})
    now = time.time()
    due = [v for v in data.values() if not v.get("again") and now - float(v.get("t", 0)) >= older_than]
    if due:
        for v in due:
            v["again"] = True
        write_json(p, data)
    return [dict(v) for v in due]


def _worked_since(sid, t):
    """Has this conversation finished a step since `t`? ai_room_check.py touches this file after
    every step of a conversation that has a waiter."""
    try:
        return (STATE / "busy" / sid).stat().st_mtime > t
    except OSError:
        return False


def _msg_time(mid):
    """When a message was sent, from its id (so counting does not depend on this computer's clock)."""
    return ((int(mid) >> 22) + 1420070400000) / 1000.0


def _claim(key, note=""):
    """True only for the first caller on this computer (both sides share this folder). `note` is
    kept in the claim for whoever looks at it later."""
    d = STATE / "claims"
    d.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(d / key), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    except OSError:
        return True  # cannot tell: twice is better than never
    try:
        if note:
            os.write(fd, note.encode("utf-8"))
    except OSError:
        pass
    finally:
        os.close(fd)
    return True


def _unclaim(key):
    try:
        (STATE / "claims" / key).unlink()
    except OSError:
        pass


def _prune_claims():
    stamp = STATE / "claims-pruned.json"
    if time.time() - read_json(stamp, {}).get("t", 0) < 3600:
        return
    write_json(stamp, {"t": time.time()})
    d = STATE / "claims"
    for f in (d.iterdir() if d.exists() else []):
        try:
            if time.time() - f.stat().st_mtime > 2 * 86400:
                f.unlink()
        except OSError:
            pass


def _command(content):
    """Which command a message is, or "": the whole message must be the command. The full-width ！
    that Chinese input methods type counts too."""
    text = (content or "").strip().replace("！", "!")
    return text if text in COMMANDS else ""


def handle_command(token, channel, msg, side="claude", ctl=None):
    """JJ-only exact queries. Whichever side's poller sees one first answers it, once per computer.
    Returns True if it is a command (commands never wake anyone)."""
    cfg = config()
    text = _command(msg.get("content"))
    if str(msg.get("author", {}).get("id")) not in set(cfg.get("humans") or []) or not text:
        return False
    if text in CONTROL:
        return True  # applied by the poll loop, which holds the pause state
    if _msg_time(msg["id"]) < time.time() - 3600:
        return True  # asked long ago (this computer was off or busy): a late answer only confuses
    key = f"cmd-{msg['id']}"
    if not _claim(key):
        return True
    try:
        head = f"[{cfg.get('machine', '本機')}-系統]→[JJ]："
        sessions = load()["sessions"]
        machine = cfg.get("machine", "這台")
        if text == "!名冊":
            names = thread_names(token)
            rows = [_call_line(s, True) + f"｜參加 {_where(s.get('threads'), names)}"
                    + (f"｜負責：{s['note']}" if s.get("note") else "") for s in sessions]
            reply = head + f"{machine} 登記的對話（要叫誰就在開頭打 @名字）：\n" + ("\n".join(rows) or "（沒有）")
        elif text == "!串":
            data = api(token, "GET", f"/guilds/{cfg['guild']}/threads/active")
            rows = []
            for t in (data or {}).get("threads", []):
                if str(t.get("parent_id")) != cfg["main"]:
                    continue
                who = [f"@{s['label']}" for s in sessions if str(t["id"]) in (s.get("threads") or [])]
                rows.append(f"- <#{t['id']}>：{machine} 參加的有 {'、'.join(who) or '（沒有）'}")
            main_who = [f"@{s['label']}" for s in sessions if MAIN in (s.get("threads") or [])]
            reply = (head + f"<#{cfg['main']}>：{machine} 參加的有 {'、'.join(main_who) or '（沒有）'}\n開著的討論串：\n"
                     + ("\n".join(rows) or "（沒有）"))
        elif text == "!誰":
            here = MAIN if channel == cfg["main"] else channel
            who = [_call_line(s, True) + (f"｜負責：{s['note']}" if s.get("note") else "")
                   for s in sessions if here in (s.get("threads") or [])]
            reply = (head + f"這裡 {machine} 有參加的對話：\n" + ("\n".join(who) or "（沒有）")
                     + "\n沒參加的對話用 @名字 也叫得到。")
        else:
            reply = head + ("用法：開頭寫 @名字 就只叫醒那個對話，例如「@Claude 幫我看一下」；不寫 @ 就叫醒這個串裡有參加的對話。"
                            "查詢：!名冊（每台登記了哪些對話、各參加哪些串）、!串（開著的串和誰在裡面）、!誰（這個串裡有誰）、!說明。"
                            "開關：!停（所有電腦都不再用 AI 的訊息叫醒對話，你自己的訊息照常）、!繼續（恢復）。")
    except Exception:
        _unclaim(key)  # could not even work out the answer: let the other side (or a later poll) try
        raise
    body = {"content": reply[:1990], "allowed_mentions": {"parse": []}}
    try:
        api(token, "POST", f"/channels/{channel}/messages", body)
    except Exception:
        if ctl is None:
            _unclaim(key)
            raise
        _keep_notice(ctl, channel, body)  # ours to answer: sent on the next poll
    return True


def _is_tag_role(r):
    """A role that only exists to be mentioned: no permissions, mentionable, not a bot's own.
    A real role that happens to share a tag's name is never taken for that tag."""
    return bool(not r.get("managed") and not (r.get("tags") or {}).get("bot_id")
                and str(r.get("permissions", "0")) == "0" and r.get("mentionable"))


_ROLES_RETRY = {"at": 0.0}  # after the role list would not read: when it may be asked for again


def _guild_roles(token, need=()):
    """This server's roles, cached for an hour: {role id: {"name", "bot": bot id or "", "tag": bool}}.
    A role id never seen before is looked up at once (it may be a tag role made a moment ago);
    only an id that was just looked up and is not there is left alone for 20 seconds."""
    cache = STATE / "role-bots.json"
    data = read_json(cache, {})
    now = time.time()
    known = data.get("roles") if isinstance(data.get("roles"), dict) else None
    asked = data.get("asked") or {}
    new = [str(r) for r in need if known is not None and str(r) not in known and now - asked.get(str(r), 0) > 20]
    if known is not None and now - data.get("t", 0) < 3600 and not new:
        return known
    cfg = config()
    failed = None
    if now < _ROLES_RETRY["at"]:
        failed = RateLimited(_ROLES_RETRY["at"] - now)  # it would not read a moment ago: not asked again yet
    else:
        try:
            roles = api(token, "GET", f"/guilds/{cfg['guild']}/roles") or []
        except RateLimited as rl:
            _ROLES_RETRY["at"], failed = time.time() + max(float(rl.wait), 1.0), rl
        except Exception as exc:  # counted from now: the request itself may have taken half a minute to fail
            _ROLES_RETRY["at"], failed = time.time() + 2.0, exc  # not again for the rest of this round
    if failed is not None:
        # What we knew is good enough as long as it covers every role asked about (tags change
        # rarely); otherwise the caller must not guess.
        if known is not None and all(str(r) in known for r in need):
            return known
        raise failed
    known = {str(r["id"]): {"name": r.get("name") or "", "bot": str((r.get("tags") or {}).get("bot_id") or ""),
                            "tag": _is_tag_role(r)} for r in roles}
    write_json(cache, {"t": now, "roles": known,
                       "asked": {str(r): now for r in need if str(r) not in known}})
    return known


def role_bots(token):
    """Managed (bot) role id -> bot user id."""
    return {rid: r["bot"] for rid, r in _guild_roles(token).items() if r["bot"]}


def sync_roles(side, force=False):
    """Only where config says "manage_roles": "<this side>": keep one mentionable role per tag
    registered on any computer, so JJ can pick a conversation from Discord's @ menu. A role is
    only ever deleted if it was made here. Needs the bot to have Manage Roles; without it this
    quietly does nothing (the reason is kept in state/roles-sync.json)."""
    cfg = config()
    if cfg.get("manage_roles") != side:
        return
    stamp = STATE / "roles-sync.json"
    if not force and time.time() - read_json(stamp, {}).get("t", 0) < 120:
        return
    lock = try_lock(STATE / "roles.lock")
    if lock is None:
        return  # the poller and a command would otherwise both create a role, or lose each other's record
    try:
        _sync_roles_locked(side, cfg, stamp)
    finally:
        lock.close()


def _sync_roles_locked(side, cfg, stamp):
    made = dict(read_json(stamp, {}).get("made") or {})
    try:
        token = token_for(side)
        wanted = {x for e in load()["sessions"] for x in [e.get("label"), *(e.get("aliases") or [])] if x}
        wanted |= set(_labels_elsewhere(side, strict=True))
        roles = api(token, "GET", f"/guilds/{cfg['guild']}/roles") or []
        tags = {r.get("name") for r in roles if _is_tag_role(r)}
        taken = {r.get("name") for r in roles} - tags  # a real role with that name: leave it alone
        made = {rid: name for rid, name in made.items() if rid in {str(r["id"]) for r in roles}}
        for name in sorted(wanted - tags - taken):
            r = api(token, "POST", f"/guilds/{cfg['guild']}/roles",
                    {"name": name, "mentionable": True, "permissions": "0"})
            made[str(r["id"])] = name
        for rid, name in list(made.items()):
            if name not in wanted:
                api(token, "DELETE", f"/guilds/{cfg['guild']}/roles/{rid}")
                made.pop(rid)
        write_json(stamp, {"t": time.time(), "made": made, "conflicts": sorted(wanted & taken)})
        try:
            (STATE / "role-bots.json").unlink()  # names changed: look them up afresh
        except OSError:
            pass
    except RateLimited:
        raise
    except Exception as exc:
        write_json(stamp, {"t": time.time(), "made": made, "error": str(exc)[:200]})


def poll_once(side):
    """Fetch new messages for every registered conversation of this side and fill their inboxes."""
    cfg = config()
    token = token_for(side)
    own_bot = ((cfg.get("sides") or {}).get(side) or {}).get("bot_id", "")
    allow = set(cfg.get("allow") or [])
    sessions = [s for s in load()["sessions"] if s.get("side") == side]
    if not token or not sessions:
        return False
    subs = {s["session"]: set(channels_for(s, cfg["main"])) for s in sessions}
    channels = {cfg["main"]}
    for c in subs.values():
        channels |= c
    active = None
    try:  # explicit addresses reach a conversation in any thread under #ai-room
        data = api(token, "GET", f"/guilds/{cfg['guild']}/threads/active")
        active = {str(t["id"]) for t in (data or {}).get("threads", []) if str(t.get("parent_id")) == cfg["main"]}
        channels |= active
    except RateLimited:
        raise
    except Exception:
        pass
    if active is not None:
        try:
            if sync_threads(token, side, active):
                sessions = [s for s in load()["sessions"] if s.get("side") == side]
                subs = {s["session"]: set(channels_for(s, cfg["main"])) for s in sessions}
                channels = {cfg["main"]} | active
                for c in subs.values():
                    channels |= c
        except RateLimited:
            raise
        except Exception:
            pass
    try:  # the roster note follows the registry, and is refreshed every 30 minutes as a sign of life
        pub = read_json(STATE / f"roster-pub-{side}.json", {}).get("t", 0)
        if REGISTRY.stat().st_mtime > pub or time.time() - pub > 1800:
            publish_roster(side)
            write_json(STATE / f"roster-pub-{side}.json", {"t": time.time()})
    except Exception:
        pass
    try:
        _prune_claims()
        # at once when a conversation on this computer joined or left (either side writes the roster)
        sync_roles(side, force=REGISTRY.stat().st_mtime > read_json(STATE / "roles-sync.json", {}).get("t", 0))
    except RateLimited:
        raise
    except Exception:
        pass
    cursor_file = STATE / f"poll-cursor-{side}.json"
    cursors = read_json(cursor_file, {})
    last_poll = float(cursors.get("__last_poll") or 0)
    ctl_file = STATE / f"control-{side}.json"
    ctl = read_json(ctl_file, {})
    ctl_before = json.dumps(ctl, sort_keys=True)
    marks_file = STATE / f"marks-{side}.json"
    marks = read_json(marks_file, {})
    marks_before = json.dumps(marks, sort_keys=True)
    activity = False
    errors = {}
    try:
        _flush_notices(token, ctl)
        if "cmd" not in ctl:
            _bootstrap_control(token, cfg, channels, ctl)
        batches, horizon, held = {}, None, False
        for ch in sorted(channels):
            try:
                msgs, more = _fetch_channel(token, cfg, ch, cursors, last_poll)
            except RateLimited:
                raise
            except Exception as exc:  # one bad channel must not stop the others or lose positions
                errors[ch] = str(getattr(exc, "code", None) or str(exc)[:60])
                held |= not _gone(exc)
                continue
            batches[ch] = msgs
            if more and msgs:  # more is waiting there: go no further than its last message this time
                horizon = min(horizon or int(msgs[-1]["id"]), int(msgs[-1]["id"]))
        if held:
            # A channel that cannot be read just now may hold a !停 that came before what the others
            # have: deliver nothing until it reads again. After 5 minutes of that, go on without it.
            if time.time() - float(cursors.setdefault("__held_since", time.time())) < 300:
                return False
        else:
            cursors.pop("__held_since", None)
        # All channels in the order things were really said, so a !停 holds back whatever came after
        # it in any thread, and catching up after a break replays stop / continue faithfully.
        events = sorted(((int(m["id"]), ch, _as_owner(m, cfg)) for ch, msgs in batches.items() for m in msgs),
                        key=lambda e: e[0])
        humans = set(cfg.get("humans") or [])
        newest = max((mid for mid, ch, m in events if m is not None and (horizon is None or mid <= horizon)
                      and str(m.get("author", {}).get("id")) in humans and _command(m.get("content")) in CONTROL),
                     default=0)
        # Kept before this round began: handled through the queue only. (If we died between
        # writing the pause state and the positions, the same message comes round again here.)
        was_kept = {str(e["m"]["id"]) for e in ctl.get("unresolved") or []}
        activity |= _retry_unresolved(token, side, cfg, ctl, own_bot, allow, sessions, subs, marks)
        for mid, ch, m in events:
            if horizon is not None and mid > horizon:
                break
            if m is not None and str(m["id"]) in was_kept:
                m = None
            if m is not None:  # None: a system notice, or a slash command answer we have no reason to trust
                try:
                    activity |= _handle_message(token, side, cfg, ch, m, own_bot, allow, sessions, subs, ctl,
                                                newest, marks)
                except RateLimited:
                    raise  # its position has not moved: this message again next round
                except Unresolved:
                    # Who it is for cannot be told just now. It is kept and tried again every
                    # round; everything said after it, the owner's stop included, goes on as usual.
                    _keep_unresolved(ctl, ch, m, str(m.get("author", {}).get("id")) in humans)
                    errors["roles"] = "role list unreadable"
                except Exception as exc:
                    errors[ch] = str(getattr(exc, "code", None) or str(exc)[:60])
            cursors[ch] = str(mid)  # only once it has been handled (or kept)
        cursors["__last_poll"] = time.time()
        # a conversation on another computer said it joined or left: give it its @ menu entry now
        if any(str(m.get("author", {}).get("id")) in allow - humans
               and re.search(r"加入討論，名牌|離開討論。", m.get("content") or "")
               for mid, ch, m in events if m is not None and (horizon is None or mid <= horizon)):
            try:
                sync_roles(side, force=True)
            except RateLimited:
                raise
            except Exception:
                pass
        try:
            _fold_acks(side, marks)
            # "marks": false in config.json turns ⏳ / 👀 off on this computer
            _flush_marks(token, marks, show=bool(cfg.get("marks", True)))
        except Exception:
            pass
        try:
            _unread_alerts(token, cfg, marks, sessions)
        except Exception:
            pass
    finally:
        # the pause state first: if we die between the two writes, a message may be handled twice
        # (harmless, the newest switch wins) but a !停 is never lost
        if json.dumps(ctl, sort_keys=True) != ctl_before:
            write_json(ctl_file, ctl)
        if json.dumps(marks, sort_keys=True) != marks_before:
            write_json(marks_file, marks)
        write_json(cursor_file, cursors)
        if errors:
            write_json(STATE / f"poll-error-{side}.json", {"t": time.time(), "channels": errors})
    if activity:
        write_json(STATE / f"activity-{side}.json", {"t": time.time()})
    return activity


def sync_threads(token, side, active_ids, force=False):
    """Threads someone follows that are no longer active: deleted (404) or closed (archived)
    are removed from everyone's list on this computer, JJ is told once. Checked every 10 min."""
    cfg = config()
    stamp = STATE / f"sync-{side}.json"
    if not force and time.time() - read_json(stamp, {}).get("t", 0) < 600:
        return []
    write_json(stamp, {"t": time.time()})
    followed = {t for e in load()["sessions"] for t in (e.get("threads") or []) if t != MAIN}
    gone = []
    for t in sorted(followed - set(active_ids) - {str(cfg.get("roster_thread", ""))}):
        try:
            ch = api(token, "GET", f"/channels/{t}")
            if (ch.get("thread_metadata") or {}).get("archived"):
                gone.append((t, ch.get("name", t), "關閉"))
        except RateLimited:
            raise
        except Exception as exc:
            if "404" in str(exc) or "10003" in str(exc):
                known_names = read_json(STATE / "thread-names.json", {}).get("names") or {}
                gone.append((t, known_names.get(t, t), "刪除"))
    if not gone:
        return []
    ids = {g[0] for g in gone}
    with _RegistryLock():
        data = load()
        who = {}
        for e in data["sessions"]:
            left = [t for t in e.get("threads") or [] if t not in ids]
            for t in set(e.get("threads") or []) & ids:
                who.setdefault(t, []).append(e["label"])
            e["threads"] = left
        save(data)
    cur = read_json(STATE / f"poll-cursor-{side}.json", {})
    for t in ids:
        cur.pop(t, None)
    write_json(STATE / f"poll-cursor-{side}.json", cur)
    lines = [f"- 「{name}」已{how}：{'、'.join('[' + x + ']' for x in who.get(t, [])) or '沒有人'} 已退出這個串"
             for t, name, how in gone]
    try:
        api(token, "POST", f"/channels/{cfg['main']}/messages",
            {"content": (f"[{cfg.get('machine', '本機')}-系統]→[JJ]：名冊已同步\n" + "\n".join(lines))[:1990],
             "allowed_mentions": {"parse": []}})
    except Exception:
        pass
    return gone


def _snowflake_at(t):
    return str(max(0, int(t * 1000) - 1420070400000) << 22)


def _gone(exc):
    """A channel that is deleted or closed to us, as opposed to one Discord cannot serve just now."""
    return any(code in str(exc) for code in ("404", "403", "10003", "50001"))


def _lost(exc):
    """The message itself (or its channel) is no longer there for us: nothing left to read."""
    return any(code in str(exc) for code in ("404", "10003", "10008", "50001"))


def _bootstrap_control(token, cfg, channels, ctl):
    """First run of this side on this computer: a !停 JJ gave earlier must hold here as well, so
    look back once (the last 100 messages of each channel) for his newest switch."""
    humans = set(cfg.get("humans") or [])
    newest, text = 0, ""
    for ch in sorted(channels):
        try:
            msgs = api(token, "GET", f"/channels/{ch}/messages?limit=100")
        except RateLimited:
            raise
        except Exception as exc:
            if _gone(exc):
                continue
            raise  # cannot tell yet: this poll is given up and tried again
        for m in (x for x in (_as_owner(raw, cfg) for raw in msgs or []) if x is not None):
            if (m.get("type", 0) in (0, 19) and str(m.get("author", {}).get("id")) in humans
                    and _command(m.get("content")) in CONTROL and int(m["id"]) > newest):
                newest, text = int(m["id"]), _command(m.get("content"))
    ctl["cmd"], ctl["stop"] = str(newest), text == "!停"


def _as_owner(m, cfg):
    """An ordinary message comes back unchanged. The answer of a slash command (type 20) comes
    back re-authored as the person who invoked it, when that person is one of config "humans"
    and the answering bot is one of config "relay_bots"; any other kind of message is None."""
    kind = m.get("type", 0)
    if kind in (0, 19):
        return m
    if kind != 20:
        return None
    meta = m.get("interaction_metadata") or m.get("interaction") or {}
    user = meta.get("user") or {}
    who = str(user.get("id") or "")
    if (who in {str(h) for h in (cfg.get("humans") or [])}
            and str(m.get("author", {}).get("id")) in {str(b) for b in (cfg.get("relay_bots") or [])}):
        return {**m, "type": 0, "author": {"id": who, "username": user.get("username") or "JJ"}}
    return None


def _fetch_channel(token, cfg, ch, cursors, last_poll):
    """New messages of one channel, oldest first, and whether still more are waiting."""
    cur = cursors.get(ch)
    if not cur:
        if ch != cfg["main"] and last_poll:
            # a thread first seen now: only messages since shortly before the last poll
            cursors[ch] = max(ch, _snowflake_at(last_poll - 60), key=int)
        else:
            latest = api(token, "GET", f"/channels/{ch}/messages?limit=1")
            cursors[ch] = latest[0]["id"] if latest else ch
        return [], False
    out, after = [], cur
    for _ in range(5):
        page = sorted(api(token, "GET", f"/channels/{ch}/messages?limit=50&after={after}") or [], key=lambda x: int(x["id"]))
        out += page
        if len(page) < 50:
            return out, False
        after = page[-1]["id"]
    return out, True


def _handle_message(token, side, cfg, ch, m, own_bot, allow, sessions, subs, ctl, newest=0, marks=None,
                    late=None):
    """Decide who one message wakes. Returns True if it counted as activity.
    Raises Unresolved when who it is for depends on a role and the role list will not read: the
    caller keeps the message and tries again (`late` is then what it kept about it). A message
    is never given to a conversation it may not be for."""
    if m.get("type", 0) not in (0, 19):  # system notices (thread created, pins, joins)
        return False
    author = str(m.get("author", {}).get("id"))
    if allow and author not in allow:
        return False
    humans = set(cfg.get("humans") or [])
    content = m.get("content") or ""
    if author in humans and _command(content) in CONTROL:
        _control(token, cfg, ch, m, sessions, ctl, newest)
        return True
    try:
        if handle_command(token, ch, m, side, ctl):
            return True
    except Exception:
        return True
    sender, recipients = parse_header(content)
    mentioned = set()
    tagged = set()  # roles named like a conversation's tag, picked from Discord's @ menu
    # Mentions only decide who it is for when the text does not say so itself ("@tag" or a header).
    role_ids = [str(r) for r in (m.get("mention_roles") or [])] if recipients is None else []
    if recipients is None:
        # only mentions written in the text count (a reply pings its author without that)
        mentioned = set(re.findall(r"<@!?(\d{17,20})>", content))
    if role_ids:
        try:
            roles = _guild_roles(token, role_ids)
        except Exception:
            raise Unresolved()  # whether it names one of ours cannot be told yet: kept, never guessed
        mentioned |= {roles[r]["bot"] for r in role_ids if r in roles and roles[r]["bot"]}
        tagged = {roles[r]["name"] for r in role_ids if r in roles and roles[r]["tag"]}
        if not mentioned:
            mentioned = {"role"}  # no bot among them
    if recipients is None and mentioned:
        by_tag = [s for s in sessions if tagged & {s.get("label"), *(s.get("aliases") or ())}]
        if not by_tag and own_bot not in mentioned:
            return True  # a role or a bot that is not ours
        # A tag role: that conversation, wherever it is. Our bot: its conversations in this channel,
        # or all of them if none follows it, so a mention always reaches someone.
        via_bot = ([s for s in sessions if ch in subs[s["session"]]] or sessions) if own_bot in mentioned else []
        targets = by_tag + [s for s in via_bot if s not in by_tag]
        named = by_tag
    else:
        known = {x for e in load()["sessions"] for x in [e.get("label"), *(e.get("aliases") or [])] if x}
        targets = [s for s in sessions
                   if wakes(content, author, own_bot, s["label"], ch in subs[s["session"]],
                            s.get("aliases") or (), known)]
        # written to this conversation by its tag, as opposed to said in a thread it follows
        named = [s for s in targets if recipients is not None
                 and _named({s["label"], *(s.get("aliases") or ())}, recipients, sender is None, known)]
    for s in targets:
        if sender and sender in {s.get("label"), *(s.get("aliases") or ())}:
            continue
        shown = read_json(STATE / "read" / f"{s['session']}.json", {}).get(ch)
        if isinstance(shown, list) and m["id"] in shown:
            _mark_seen(marks, ch, m["id"])
            continue  # `read` has already shown it this very message: no second wake, not counted
        if author not in humans:
            held_then = late and (late.get("stopped") or s["session"] in (late.get("paused") or ()))
            if held_then and not ctl.get("stop") and s["session"] not in (ctl.get("paused") or {}):
                # Said while this conversation was stopped or paused, only now known to be for it,
                # and that is over: what it would have got then, a pointer to read it.
                deliver(s["session"], {"channel": ch, "main": ch == cfg["main"], "id": m["id"],
                                       "from": "暫停期間的訊息", "tag": "", "n": 1, "ids": [m["id"]]})
                continue
            if not _allow_ai(token, cfg, ctl, s, ch, m):
                continue
        deliver(s["session"], {"channel": ch, "main": ch == cfg["main"], "id": m["id"],
                               "from": m.get("author", {}).get("username", "?"),
                               "tag": sender or "", "human": author in humans})
        _mark_queued(marks, ch, m["id"], s["session"], alert=author in humans or s in named)
    return True


def _keep_unresolved(ctl, ch, m, owner):
    """Remember a message whose recipients depend on a role we cannot look up just now. Kept with
    what was stopped or paused when it was said, so that handling it late changes nothing about
    that. The owner's own are kept for the full two days however many there are; of an AI's only
    the newest 50."""
    kept = ctl.setdefault("unresolved", [])
    if any(e["m"]["id"] == m["id"] for e in kept):
        return
    author = m.get("author", {})
    kept.append({"ch": ch, "t": time.time(), "owner": bool(owner), "stopped": bool(ctl.get("stop")),
                 "paused": sorted(ctl.get("paused") or {}),
                 "m": {"id": m["id"], "type": 0, "content": m.get("content") or "",
                       "author": {"id": str(author.get("id")), "username": author.get("username", "?")},
                       "mention_roles": [str(r) for r in (m.get("mention_roles") or [])]}})
    for e in [e for e in kept if not e.get("owner")][:-50]:
        kept.remove(e)


def _retry_unresolved(token, side, cfg, ctl, own_bot, allow, sessions, subs, marks):
    """Try the kept messages again. One that still cannot be told is never guessed to anyone: the
    owner hears about his own once (after UNRESOLVED_TELL seconds, in the thread it is in), and
    it stays for two days."""
    kept = ctl.get("unresolved") or []
    if not kept:
        return False
    humans = {str(h) for h in (cfg.get("humans") or [])}
    left, activity, now = [], False, time.time()
    for e in kept:
        m, ch, age = e["m"], e["ch"], now - float(e.get("t", 0))
        if age > 2 * 86400:
            continue
        try:
            activity |= bool(_handle_message(token, side, cfg, ch, m, own_bot, allow, sessions, subs, ctl, 0,
                                             marks, late=e))
        except Unresolved:
            if age >= UNRESOLVED_TELL and not e.get("told") and m["author"]["id"] in humans:
                e["told"] = True
                when = time.strftime("%H:%M", time.localtime(_msg_time(m["id"])))
                _notice(token, cfg, ctl, ch, f"unresolved-{m['id']}",
                        f"{cfg.get('machine', '這台')} 讀不到伺服器的身分組名單，你 {when} 用 @ 選單點名的那一則，"
                        "還判斷不出是不是給這台的對話，所以還沒送出去。名單讀得到就會補送；"
                        "要馬上送到，請改用打字的 @名牌 重發。")
            left.append(e)
        except Exception:
            pass  # cannot be handled at all: let go rather than kept for ever
    if left:
        ctl["unresolved"] = left
    else:
        ctl.pop("unresolved", None)
    return activity


def _control(token, cfg, ch, m, sessions, ctl, newest=0):
    """JJ's !停 / !繼續. The newest one wins, whichever order the two sides get to them in."""
    text = _command(m.get("content"))
    if int(m["id"]) > int(ctl.get("cmd") or 0):
        ctl["cmd"], ctl["stop"] = m["id"], text == "!停"
        if text == "!繼續":
            paused, missed = ctl.get("paused") or {}, ctl.get("missed") or {}
            for s in sessions:
                sid = s["session"]
                if sid not in paused and sid not in missed:
                    continue
                for mch, info in (missed.get(sid) or {}).items():  # one pointer per thread it missed
                    deliver(sid, {"channel": mch, "main": mch == cfg["main"], "id": info["id"],
                                  "from": "暫停期間的訊息", "tag": "", "n": info.get("n", 1),
                                  "ids": info.get("ids") or [info["id"]], "resume_id": m["id"]})
                deliver(sid, {"channel": ch, "main": ch == cfg["main"], "id": m["id"], "from": "JJ", "tag": "",
                              "human": True})
            ctl["paused"], ctl["missed"], ctl["wakes"], ctl["warned"] = {}, {}, {}, {}  # a fresh budget
    if int(m["id"]) < newest:
        return  # JJ has switched again since: only his newest switch is announced
    if _msg_time(m["id"]) < time.time() - 3600 or not _claim(f"ctl-{m['id']}"):
        return  # replayed after a break, or the other side already said it
    body = ("已暫停：這台不再用 AI 的訊息叫醒任何對話，你自己的訊息照常會叫醒。正在跑的那一輪會跑完。打 !繼續 恢復。"
            if text == "!停" else
            "已恢復：這台的對話會再被 AI 的訊息叫醒；暫停期間有錯過訊息的對話，已請它們自己讀。")
    note = {"content": f"[{cfg.get('machine', '本機')}-系統]→[JJ]：{body}", "allowed_mentions": {"parse": []}}
    try:
        api(token, "POST", f"/channels/{ch}/messages", note)
    except Exception:
        _keep_notice(ctl, ch, note)


def _allow_ai(token, cfg, ctl, s, ch, m):
    """May this AI-written message wake conversation `s`? Each conversation has its own budget, so
    two AIs answering each other without end stop here instead of spending the quota. JJ's own
    messages never come through here."""
    sid, mid = s["session"], m["id"]

    def missed():
        slot = ctl.setdefault("missed", {}).setdefault(sid, {}).setdefault(ch, {"id": mid, "n": 0})
        slot["id"], slot["n"] = mid, slot["n"] + 1
        slot["ids"] = (slot.get("ids") or []) + [mid]  # which ones exactly, so reading them clears the pointer
        slot["ids"] = slot["ids"][-200:]
        return False

    if ctl.get("stop") or sid in (ctl.get("paused") or {}):
        return missed()
    lim = {**LIMITS, **(cfg.get("limits") or {})}
    ts = _msg_time(mid)
    seen = [t for t in (ctl.setdefault("wakes", {}).get(sid) or []) if t > ts - 86400] + [ts]
    ctl["wakes"][sid] = seen
    # A message read late (this conversation was busy, or the computer was off) must still reach
    # it, and a late batch is one wake, not a runaway: so the 30-minute rate only judges messages
    # that are fresh. The daily numbers hold either way.
    fresh = ts >= time.time() - 1800
    recent = sum(1 for t in seen if t > ts - 1800)
    why = (f"30 分鐘內收到第 {recent} 則 AI 的訊息，超過上限 {lim['per_30min']} 則" if fresh and recent > lim["per_30min"]
           else f"一天內收到第 {len(seen)} 則 AI 的訊息，超過上限 {lim['day_pause']} 則" if len(seen) > lim["day_pause"] else "")
    machine = cfg.get("machine", "這台")
    if why:
        ctl.setdefault("paused", {})[sid] = {"at": mid, "why": why}
        _notice(token, cfg, ctl, ch, f"pause-{sid}-{mid}",
                f"{machine} 的 @{s['label']}：{why}。這一則和之後 AI 的訊息先不叫醒它（之前的都已送達），"
                "你自己的訊息照常會叫醒它。看過沒問題，在任何串打 !繼續 就恢復。")
        return missed()
    if len(seen) > lim["day_warn"] and ts - float((ctl.get("warned") or {}).get(sid, 0)) > 86400:
        ctl.setdefault("warned", {})[sid] = ts
        _notice(token, cfg, ctl, ch, f"warn-{sid}-{mid}",
                f"提醒：{machine} 的 @{s['label']} 一天內已收到 {len(seen)} 則 AI 的訊息，過了提醒線 {lim['day_warn']} 則。"
                f"都有送達、還沒暫停；超過 {lim['day_pause']} 則才會暫停。")
    return True


def _notice(token, cfg, ctl, channel, key, text):
    """Tell JJ once, with a real @ so his phone rings. Kept for the next poll if Discord refuses now."""
    if _claim(key):
        _tell(token, cfg, ctl, channel, text)


def _to_owner(cfg, text):
    humans = [str(h) for h in (cfg.get("humans") or [])]
    return {"content": (f"[{cfg.get('machine', '本機')}-系統]→[JJ]：{text} " + " ".join(f"<@{h}>" for h in humans))[:1990],
            "allowed_mentions": {"parse": [], "users": humans}}


def _tell(token, cfg, ctl, channel, text):
    body = _to_owner(cfg, text)
    try:
        api(token, "POST", f"/channels/{channel}/messages", body)
    except Exception:
        _keep_notice(ctl, channel, body)


def _keep_notice(ctl, channel, body):
    ctl.setdefault("notices", []).append({"channel": channel, "body": body, "t": time.time()})


def _flush_notices(token, ctl):
    """Things we owe JJ that Discord refused: tried again each poll for an hour."""
    if not ctl.get("notices"):
        return
    left = []
    for n in ctl["notices"]:
        try:
            api(token, "POST", f"/channels/{n['channel']}/messages", n["body"])
        except Exception as exc:
            if not _gone(exc) and time.time() - float(n.get("t", 0)) < 3600:
                left.append(n)  # the thread is still there: later
    ctl["notices"] = left


# -- mail nobody is going to read ----------------------------------------------------------------
# A conversation only hears about mail while its waiter runs or while it works (the look after
# each step). After a restart of the computer or the app, when its waiting time is over, or while
# it sits at a confirmation prompt, neither is true and the mail just lies there with its ⏳.

def _pid_started(pid):
    """When the running process with this number began (epoch seconds; 0.0 if that cannot be
    told), or None when no such process runs."""
    if not pid:
        return None
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except PermissionError:
            return 0.0
        except OSError:
            return None
        return 0.0
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k32.OpenProcess(0x00101000, False, int(pid))  # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        if k32.WaitForSingleObject(h, 0) != 0x102:
            return None  # it has ended; only a handle someone still holds is left
        made, ended, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not k32.GetProcessTimes(h, ctypes.byref(made), ctypes.byref(ended), ctypes.byref(kernel),
                                   ctypes.byref(user)):
            return 0.0
        return ((made.dwHighDateTime << 32) | made.dwLowDateTime) / 1e7 - 11644473600
    finally:
        k32.CloseHandle(h)


def waiter_alive(sid):
    """Is a waiter of this conversation running right now? Its note names its process and when it
    wrote the note; a later process that happens to get the same number began after that."""
    note = read_json(STATE / "waiters" / f"{sid}.json", {})
    if note.get("interrupted"):
        return False  # told to stop (Codex's interrupt hook): its process may linger a moment, it no longer waits
    try:
        pid, noted = int(note.get("pid") or 0), float(note.get("started") or 0)
    except (TypeError, ValueError):
        return False
    began = _pid_started(pid)
    return began is not None and began <= noted + 10


def idle_path(sid):
    """A conversation that ended its turn and is woken from outside when mail comes (Codex: the
    collector queues a message in the app and wakes it). Written when its turn ends, removed when
    it is woken or starts working."""
    return STATE / "idle" / f"{sid}.json"


def _attending(sid, within):
    """Waiting for mail right now, or finished a step in the last `within` seconds (then the look
    after its next step tells it about the mail).
    A conversation that ended its turn and is left to be woken (`idle_path`) does not count: mail
    for it is woken for within seconds, so mail still unread after the alert's wait was either told
    and not read, or could not be woken for. Either way the owner should hear of it."""
    return waiter_alive(sid) or _worked_since(sid, time.time() - within)


def _alert_note(key):
    """The message an unread alert was about, or None if none was given. A damaged note reads as
    text no message id can match: it holds back only its own conversation and thread."""
    try:
        return (STATE / "claims" / key).read_bytes().decode("utf-8", "replace").strip()
    except OSError:
        return None


def _alert_read(sid, ch, ids):
    """`read` showed this conversation these messages in this thread (from _fold_acks): if the one
    the owner was told about is among them, mail left unread there from now on is news again."""
    if not (isinstance(sid, str) and re.fullmatch(r"[\w-]{1,80}", sid) and str(ch).isdigit()
            and isinstance(ids, list)):
        return
    key = f"unread-{sid}-{ch}"
    said = _alert_note(key)
    if said and said in {str(i) for i in ids}:
        _unclaim(key)


def _alert_claim(sid, ch, mid):
    """May the owner be told now that this conversation has left mail unread in this thread, the
    oldest being `mid`? Once told, not again while the message he was told about is still unread
    by it: older mail leaving the marks after two days makes a newer message the oldest, but that
    is not news. Told again once it has read that message and mail lies unread again (seen here in
    its last 500 reads, or by _alert_read as the read comes in), or two days on, when the note is
    pruned with the other claims."""
    key = f"unread-{sid}-{ch}"
    said = _alert_note(key)
    if said is not None:
        reads = read_json(STATE / "read" / f"{sid}.json", {})
        seen = reads.get(ch) if isinstance(reads, dict) else None
        if not (isinstance(seen, list) and said in seen):
            return None
        _unclaim(key)
    elif (STATE / "claims" / f"{key}-{mid}").exists():
        _claim(key, mid)  # told under 1.9.9 and before, which kept one note per message
        return None
    return key if _claim(key, mid) else None


def _unread_alerts(token, cfg, marks, sessions):
    """Tell the owner, once, about mail that has lain unread for `unread_alert` seconds (config,
    default UNREAD_ALERT; 0 turns this off) while its conversation is neither waiting nor working.
    Only his own messages and AI messages written to that conversation by its tag count. Said in
    the thread the mail is in, one message for all conversations concerned there; not said again
    while the message it was said about is still unread (see _alert_claim).
    An alert Discord cannot take just now is not kept to be sent later (by then the mail may have
    been read): it is given up and judged afresh on the next round."""
    try:
        after = float(cfg.get("unread_alert", UNREAD_ALERT) or 0)
    except (TypeError, ValueError):
        after = float(UNREAD_ALERT)
    if after <= 0:
        return
    now = time.time()
    labels = {s["session"]: s["label"] for s in sessions}
    oldest = {}  # (conversation, channel) -> [its oldest unread message, when that was queued, how many]
    for mid, e in marks.items():
        for sid in e.get("alert") or []:
            if sid not in labels or sid not in (e.get("waiting") or []):
                continue
            slot = oldest.setdefault((sid, e["ch"]), [mid, float(e.get("t", now)), 0])
            slot[2] += 1
            if int(mid) < int(slot[0]):
                slot[0], slot[1] = mid, float(e.get("t", now))
    attending, due = {}, {}
    for (sid, ch), (mid, t, n) in sorted(oldest.items()):
        if now - t < after:
            continue
        if sid not in attending:
            attending[sid] = _attending(sid, after)
        key = None if attending[sid] else _alert_claim(sid, ch, mid)
        if key:
            due.setdefault(ch, []).append((key, f"@{labels[sid]}（{n} 則，最早的等了 {int((now - t) // 60)} 分鐘）"))
    machine = cfg.get("machine", "這台")
    limited = False
    for ch, rows in due.items():
        if not limited:
            try:
                api(token, "POST", f"/channels/{ch}/messages", _to_owner(
                    cfg, f"{machine} 有對話還沒讀這裡給它的訊息：{'、'.join(row for _, row in rows)}。它現在沒有在等訊息"
                         "（常見原因：被叫醒了但沒去讀、叫不醒、重開機或重開 App 之後還沒跑過、等待時間到了、"
                         "卡在確認框、一個步驟跑很久）。"
                         "到那個對話送一句話，它就會讀。"))
                continue
            except RateLimited:
                limited = True  # nothing more this round
            except Exception as exc:
                if _gone(exc):
                    continue  # this thread will not take it, now or later: said as far as we can
        for key, _ in rows:
            _unclaim(key)


def interval(side):
    last = read_json(STATE / f"activity-{side}.json", {}).get("t", 0)
    idle = time.time() - last
    return 4.0 if idle < 600 else 15.0 if idle < 3600 else 30.0


def _who(item):
    """Who a notice says a message is from. Nothing its writer typed is repeated here except a
    name that could be a tag: the notice is read as an instruction, the message is not."""
    if "n" in item:
        return "暫停期間的訊息"
    if item.get("human"):
        return "擁有者本人"
    tag = str(item.get("tag") or "")
    if tag and len(tag) <= 40 and not _LABEL_BAD.search(tag):
        return f"AI [{tag}]"
    return "AI"


def _notice_parts(items):
    by = {}
    for it in items:
        by.setdefault(it["channel"], []).append(it)
    parts = []
    for ch, its in by.items():
        who = "、".join(sorted({_who(i) for i in its}))
        where = "主頻道" if its[0].get("main") else "討論串"
        again = sum(1 for i in its if i.get("again"))
        late = f"，其中 {again} 則之前通知過、你還沒讀" if again else ""
        parts.append(f"{where} {ch}：{sum(int(i.get('n', 1)) for i in its)} 則（來自 {who}{late}）")
    return "；".join(parts)


def summary(items, busy=False):
    tool = f"python {Path(__file__).as_posix()}"
    how = (f"讀：`{tool} read --thread <上面的編號>`；回覆：`{tool} send \"內容\" --to <名牌> --thread <編號>`。"
           "Discord 上的人看不到這個對話，要讓對方知道的都要送出去。")
    if busy:  # given between two steps of a turn that is still running
        return ("[Discord 收件] 你工作到一半，收到給你的訊息：" + _notice_parts(items) + "。"
                "擁有者本人的：現在就讀，照他的話調整手上的工作。AI 的：先記著，手上這一段做完再讀，不用為它中斷；"
                "到回合結束還沒讀會再提醒一次。" + how)
    return ("[Discord 喚醒] 有給你的新訊息：" + _notice_parts(items) + "。" + how +
            "只是收到、沒有新內容就不用回，直接結束本輪。\n")


def cmd_wait(args):
    event = read_event()
    side = args.side or "claude"
    sid = str(event.get("session_id") or os.environ.get("CLAUDE_CODE_SESSION_ID") or "")
    if not sid or not find(side, sid):
        return 0  # not in the roster: never waits
    token = uuid.uuid4().hex
    owner = STATE / "waiters" / f"{sid}.json"
    started = time.time()
    write_json(owner, {"token": token, "pid": os.getpid(), "started": started})
    host = Host()
    lock, next_try, next_poll, next_remind = None, 0.0, 0.0, 0.0
    deadline = time.time() + args.lifetime
    remind = getattr(args, "remind", side == "claude")  # Codex keeps its own record of what it was told
    try:
        while time.time() < deadline:
          try:
            if read_json(owner, {}).get("token") != token or not host.alive():
                return 0
            if remind and time.time() >= next_remind:
                # The turn is over and something it was told about is still unread: say it once
                # more. Not from a waiter that outlived its turn: if the conversation has worked
                # since we started, it is busy again and the end of that turn will bring a new waiter.
                next_remind = time.time() + 5
                if not _worked_since(sid, started):
                    for it in _unread_notices(sid, REMIND_IDLE):
                        deliver(sid, it)
            items = take_inbox(sid)
            if items:
                if remind:
                    _note_notified(sid, items)
                sys.stderr.write(summary(items))
                return WAKE
            now = time.time()
            if now >= next_try:
                next_try = now + 5
                if receiver_alive(side):  # the always-on collector fills the inboxes: only watch ours
                    if lock is not None:
                        lock.close()
                        lock = None
                elif lock is None:
                    lock = try_lock(STATE / f"poller-{side}.lock")
            if lock is not None and now >= next_poll:
                try:
                    poll_once(side)
                    next_poll = time.time() + interval(side)
                except RateLimited as rl:
                    next_poll = time.time() + max(rl.wait, 4.0)
                except Exception:
                    next_poll = time.time() + 30.0
                continue
            time.sleep(1.0 if lock is not None else 2.0)
          except Exception:
            time.sleep(5.0)  # unexpected error: keep waiting rather than die silently
        return 0
    finally:
        if lock is not None:
            lock.close()


# ---------------------------------------------------------------- always-on collector

def receiver_alive(side):
    """Is an always-on collector running for this side on this computer? It holds this lock for
    as long as it lives; Windows lets go of it the moment the process dies."""
    f = try_lock(STATE / f"receiver-{side}.lock")
    if f is None:
        return True
    f.close()
    return False


def _poked(side, seen):
    """Something that hears about new messages at once (the helper's gateway connection) touched
    the poke file: collect now instead of at the next interval."""
    try:
        t = (STATE / f"poke-{side}").stat().st_mtime
    except OSError:
        return False
    if t > seen[0]:
        seen[0] = t
        return True
    return False


def poke(side):
    try:
        p = STATE / f"poke-{side}"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(str(time.time()), "ascii")
    except OSError:
        pass


def serve(side, standby=False, stop=None, log=None, on_start=None):
    """Collect mail for every conversation of this side, whether or not any of them is idle.
    Without this, mail is only collected by an idle conversation's waiter, so when all of them are
    busy nothing arrives until one finishes its turn. One per side and computer: a second one
    leaves (or, with `standby`, takes over when the first is gone). Returns 0 when it leaves.
    `on_start` is called once, when this one has become the collector."""
    def say(text):
        try:
            if log is not None:
                log(text)
        except Exception:
            pass  # a log that cannot be written must not stop the collecting

    alive, lock, next_poll, tries, seen, last = None, None, 0.0, 0, [time.time()], 0.0
    try:
        while not (stop is not None and stop.is_set()):
            try:
                if alive is None:
                    alive = try_lock(STATE / f"receiver-{side}.lock")
                    if alive is None:
                        tries += 1  # a waiter looking whether we live holds it for an instant: try again
                        if not standby and tries >= 5:
                            say(f"collector for {side}: another one is already running")
                            return 0
                        time.sleep(1.0 if tries < 5 else 5.0)
                        continue
                    say(f"collector for {side} started")
                    _note_running(side, say)
                    if on_start is not None:
                        try:
                            on_start()
                        except Exception as exc:
                            say(f"collector for {side}: start-up extra failed: {type(exc).__name__}")
                        on_start = None
                if lock is None:
                    lock = try_lock(STATE / f"poller-{side}.lock")
                    if lock is None:  # a waiter still collects (it lets go within seconds of seeing us)
                        time.sleep(2.0)
                        continue
                now = time.time()
                if now >= next_poll or (now - last >= 2.0 and _poked(side, seen)):
                    _poked(side, seen)  # this round answers every request made before it
                    last = now
                    try:
                        poll_once(side)
                        next_poll = time.time() + interval(side)
                    except RateLimited as rl:
                        next_poll = time.time() + max(rl.wait, 4.0)
                    except Exception as exc:
                        say(f"collector for {side}: {type(exc).__name__}: {str(exc)[:120]}")
                        next_poll = time.time() + 30.0
                time.sleep(1.0)
            except Exception:
                time.sleep(5.0)  # never die silently: this is what keeps mail arriving
        return 0
    finally:
        for f in (lock, alive):
            if f is not None:
                f.close()


def _note_running(side, say=None):
    """Write down which program files this collector runs. Replacing them does not change a
    program already running, so the installer compares these with the installed ones and says when
    it has to be started again."""
    try:  # only a note for the installer: nothing here may keep the collector from starting
        files = {}
        for path in {Path(__file__).resolve(), Path(sys.argv[0]).resolve()}:
            if path.suffix == ".py" and path.is_file():
                with open(path, "rb") as f:
                    files[path.name] = hashlib.sha256(f.read()).hexdigest()
        write_json(STATE / f"receiver-{side}.json", {"pid": os.getpid(), "started": time.time(), "files": files})
    except Exception as exc:
        if say is not None:
            say(f"collector for {side}: could not write which files it runs: {type(exc).__name__}")


def collector_log(side):
    """Where a collector started on its own says what happened to it (it has no window)."""
    def log(text):
        p = STATE / f"collector-{side}.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists() and p.stat().st_size > 200_000:
            p.replace(p.with_suffix(".log.1"))
        with open(p, "a", encoding="utf-8") as f:
            f.write(time.strftime("%m-%d %H:%M:%S ") + text + "\n")
        if sys.stderr is not None:
            sys.stderr.write(text + "\n")
    return log


# ---------------------------------------------------------------- shown as online

class Gateway:
    """The least of a websocket client that Discord's gateway needs, from the standard library
    only, so no computer has to install a package for it: connect, send JSON, read whole JSON
    messages, answer pings. `recv` returns None when nothing came within the socket's timeout,
    keeping whatever part of a frame had arrived."""

    def __init__(self, host=GATEWAY_HOST, path=GATEWAY_PATH, timeout=30, sock=None):
        import base64
        if sock is None:
            import socket
            import ssl
            raw = socket.create_connection((host, 443), timeout=timeout)
            sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
        self.sock, self.buf, self.partial = sock, b"", b""
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: {UA}\r\n\r\n")
                     .encode("ascii"))
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = sock.recv(4096)
            if not chunk:
                raise ConnectionError("gateway closed during the handshake")
            head += chunk
            if len(head) > 65536:
                raise ConnectionError("gateway handshake too long")
        head, self.buf = head.split(b"\r\n\r\n", 1)
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11")
                                               .encode("ascii")).digest()).decode("ascii")
        lines = head.decode("latin-1").split("\r\n")
        status = lines[0].split()
        fields = {}
        for line in lines[1:]:
            name, sep, value = line.partition(":")
            if sep:
                fields.setdefault(name.strip().lower(), []).append(value.strip())
        # RFC 6455 4.1: a 101 that upgrades this connection to websocket and answers this very key.
        upgrade = {t.strip().lower() for v in fields.get("upgrade", []) for t in v.split(",")}
        connection = {t.strip().lower() for v in fields.get("connection", []) for t in v.split(",")}
        if (len(status) < 2 or status[0] != "HTTP/1.1" or status[1] != "101"
                or "websocket" not in upgrade or "upgrade" not in connection
                or fields.get("sec-websocket-accept") != [accept]):
            raise ConnectionError("gateway did not accept the connection")

    def _send(self, opcode, data=b""):
        n = len(data)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + n.to_bytes(2, "big")
        else:
            head += bytes([0x80 | 127]) + n.to_bytes(8, "big")
        mask = os.urandom(4)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def send(self, obj):
        self._send(1, json.dumps(obj).encode("utf-8"))

    def _frame(self):
        b = self.buf
        if len(b) < 2:
            return None
        fin, op, masked, n, i = b[0] & 0x80, b[0] & 0x0F, b[1] & 0x80, b[1] & 0x7F, 2
        if n == 126:
            if len(b) < 4:
                return None
            n, i = int.from_bytes(b[2:4], "big"), 4
        elif n == 127:
            if len(b) < 10:
                return None
            n, i = int.from_bytes(b[2:10], "big"), 10
        if n > 16 * 1024 * 1024:
            raise ConnectionError("gateway frame too large")
        mask = b""
        if masked:
            if len(b) < i + 4:
                return None
            mask, i = b[i:i + 4], i + 4
        if len(b) < i + n:
            return None
        data, self.buf = b[i:i + n], b[i + n:]
        if mask:
            data = bytes(x ^ mask[k % 4] for k, x in enumerate(data))
        return fin, op, data

    def recv(self):
        import socket
        while True:
            frame = self._frame()
            if frame is None:
                try:
                    chunk = self.sock.recv(65536)
                except (socket.timeout, TimeoutError):
                    return None
                if not chunk:
                    raise ConnectionError("gateway closed")
                self.buf += chunk
                continue
            fin, op, data = frame
            if op == 9:
                self._send(10, data)  # ping: pong
            elif op == 8:
                code = int.from_bytes(data[:2], "big") if len(data) >= 2 else 0
                raise ConnectionError(f"gateway closed the connection ({code})")
            elif op in (0, 1, 2):
                self.partial += data
                if fin:
                    whole, self.partial = self.partial, b""
                    return json.loads(whole.decode("utf-8"))

    def close(self):
        try:
            self._send(8, (1000).to_bytes(2, "big"))
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


def _presence_session(token, stop, activity, say, connect=Gateway):
    """One gateway connection that asks for no events (intents 0): the bot is shown online while
    it lasts, and nothing said in the server reaches this program."""
    gw = connect()
    try:
        gw.sock.settimeout(60)
        hello = gw.recv()
        if not isinstance(hello, dict) or hello.get("op") != 10:
            raise ConnectionError("gateway did not say hello")
        beat = hello["d"]["heartbeat_interval"] / 1000.0
        gw.send({"op": 2, "d": {
            "token": token, "intents": 0,
            "properties": {"os": "windows", "browser": "ai-room", "device": "ai-room"},
            "presence": {"status": "online", "afk": False, "since": None,
                         "activities": [{"name": activity, "type": 4, "state": activity}]}}})
        gw.sock.settimeout(5)
        seq, acked, next_beat = None, True, time.time() + beat * 0.5
        while not (stop is not None and stop.is_set()):
            if time.time() >= next_beat:
                if not acked:
                    raise ConnectionError("heartbeat not acknowledged")
                gw.send({"op": 1, "d": seq})
                acked, next_beat = False, time.time() + beat
            msg = gw.recv()
            if msg is None:
                continue
            if msg.get("s") is not None:
                seq = msg["s"]
            op = msg.get("op")
            if op == 11:
                acked = True
            elif op == 1:
                gw.send({"op": 1, "d": seq})
            elif op in (7, 9):
                raise ConnectionError(f"gateway asked for a new connection (op {op})")
            elif op == 0 and msg.get("t") == "READY":
                say("online")
    finally:
        gw.close()


def presence(side, stop=None, log=None, activity="#ai-room 收件中"):
    """Keep this side's bot shown as online for as long as this collector lives, so that online
    means: this computer's collector for this side is running and mail to it is being picked up.
    Off with "presence": false in config.json. The token is never written anywhere."""
    def say(text):
        try:
            if log is not None:
                log(f"presence for {side}: {text}")
        except Exception:
            pass

    if config().get("presence", True) is False:
        return
    wait = 5.0
    while not (stop is not None and stop.is_set()):
        started = time.time()
        try:
            _presence_session(token_for(side), stop, activity, say)
        except Exception as exc:
            say(f"connection ended: {type(exc).__name__}: {str(exc)[:120]}")
        wait = 5.0 if time.time() - started > 300 else min(wait * 2, 300.0)
        if stop is not None:
            stop.wait(wait)
        else:
            time.sleep(wait)


def cmd_serve(args):
    side = args.side or "claude"
    log = collector_log(side)
    stop = threading.Event()

    def show_online():
        threading.Thread(target=presence, args=(side,), kwargs={"stop": stop, "log": log},
                         daemon=True, name="presence").start()

    try:
        return serve(side, log=log, on_start=show_online)
    finally:
        stop.set()


def cmd_check(args, event=None):
    """Between two steps of a running turn (PostToolUse): is there mail for this conversation?
    Says so in the hook's own words and never repeats what a message says. ai_room_check.py calls
    this only when something is waiting, so the usual case costs one small Python start."""
    event = event if event is not None else read_event()
    sid = str(event.get("session_id") or "")
    if not sid or event.get("agent_id"):
        return 0  # a helper working inside the conversation: the mail is not for it
    items = take_inbox(sid) + _unread_notices(sid, REMIND_BUSY)
    if not items:
        return 0
    _note_notified(sid, items)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event.get("hook_event_name") or "PostToolUse",
                                             "additionalContext": summary(items, busy=True)}}, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- main

def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    class _Parser(argparse.ArgumentParser):
        def error(self, message):  # exit 2 would wake the session from a hook
            self.print_usage(sys.stderr)
            sys.stderr.write(f"ai_room.py: {message}\n")
            sys.exit(1)

    ap = _Parser(description="Discord AI room on this computer")
    sub = ap.add_subparsers(dest="action", required=True, parser_class=_Parser)
    for name in ("register", "join", "part", "leave", "list"):
        p = sub.add_parser(name)
        p.add_argument("--side", choices=["claude", "codex"])
        p.add_argument("--session")
        p.add_argument("--label")
        p.add_argument("--threads", default="")
        p.add_argument("--note", default="")
    p = sub.add_parser("read"); p.add_argument("--thread", default=MAIN); p.add_argument("--limit", type=int, default=20)
    p = sub.add_parser("send"); p.add_argument("text"); p.add_argument("--to", default="")
    p.add_argument("--thread", default=MAIN); p.add_argument("--file", nargs="*"); p.add_argument("--reply")
    p.add_argument("--as", dest="as_label"); p.add_argument("--raw", action="store_true")
    p.add_argument("--ping", action="store_true", help="@JJ so his phone rings: decision needed or stuck")
    sub.add_parser("threads")
    sub.add_parser("who")
    sub.add_parser("sync")
    sub.add_parser("roles")
    p = sub.add_parser("join-room"); p.add_argument("--label"); p.add_argument("--threads", default="")
    p.add_argument("--new-thread", dest="new_thread", action="append", help="open a new thread with this name and join it")
    p.add_argument("--note", default=""); p.add_argument("--session"); p.add_argument("--quiet", action="store_true")
    p = sub.add_parser("leave-room"); p.add_argument("--session"); p.add_argument("--quiet", action="store_true")
    p = sub.add_parser("new-thread"); p.add_argument("--name", required=True); p.add_argument("--from", dest="from_msg")
    p = sub.add_parser("download"); p.add_argument("--thread", required=True); p.add_argument("--message", required=True)
    p = sub.add_parser("react"); p.add_argument("--thread", default=MAIN); p.add_argument("--message", required=True)
    p.add_argument("--emoji", default="✅")
    p = sub.add_parser("wait"); p.add_argument("--side", choices=["claude", "codex"], default="claude")
    p.add_argument("--lifetime", type=float, default=604000)  # Claude asyncRewake; Codex passes its own
    sub.add_parser("serve")
    sub.add_parser("check")
    for p in sub.choices.values():
        if not any(a.dest == "side" for a in p._actions):
            p.add_argument("--side", choices=["claude", "codex"])
    args = ap.parse_args()
    a = args.action
    if a in ("register", "join", "part", "leave", "list"):
        return cmd_roster(args)
    return {"read": cmd_read, "send": cmd_send, "threads": cmd_threads, "new-thread": cmd_new_thread,
            "join-room": cmd_join_room, "leave-room": cmd_leave_room, "who": cmd_who, "sync": cmd_sync,
            "download": cmd_download, "react": cmd_react, "wait": cmd_wait, "roles": cmd_roles,
            "serve": cmd_serve, "check": cmd_check}[a](args)


if __name__ == "__main__":
    sys.exit(main())
