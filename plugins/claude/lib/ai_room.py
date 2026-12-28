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
- addressed (header or @): an AI can wake L only in a thread L follows. JJ can call L from any room;
  "全部" wakes the thread's subscribers;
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
import difflib
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
import unicodedata
import uuid
from pathlib import Path

ROOT = Path(os.environ.get("AI_ROOM_HOME") or Path.home() / ".ai-room")
REGISTRY = ROOT / "registry.json"
CONFIG = ROOT / "config.json"
STATE = ROOT / "state"
FORMAT_FILE = ROOT / "format.json"  # format of the shared files; no file = 1 (the format of 1.9.x)
ALLOW_FILE = ROOT / "allow.json"  # each side's own Bot, added by the plugins' setup: {"bots": {side: id}}
SIDES_FILE = ROOT / "sides.json"  # each side's Bot as the plugins' setup wrote it: {"sides": {side: {...}}}
DPAPI_ENTROPY = b"discord-ai-room bot token"  # mixed into the encryption of a .dpapi token file
FILES = ROOT / "files"
MAIN = "main"
ALL = "全部"
WAKE = 2
API = "https://discord.com/api/v10"
UA = "DiscordBot (local-ai-room, 1.0)"
# Read by the plugins (plugin/plugin_life.py) before they replace this shared file. Keep each on its
# own line, as NAME = value, near the top: the plugins read them as text, without importing.
CORE_VERSION = "2.1.3"  # the same as VERSION
CORE_BUILD = 123  # given by tools/build_plugins.py (tools/builds.json), never by hand; counts only between equal versions
CORE_API = 1  # what ai_room_codex.py and the manager may use of this file; raise it when that breaks
DATA_FORMAT = 1  # format of the shared files under ~/.ai-room; raise it when older programs would misread them
INBOX_STAMPS = 1  # this core stamps each queued event with the registration it was queued for (THE INBOX GATE)
CONTROL = ("!停", "!繼續")
COMMANDS = ("!名冊", "!串", "!誰", "!說明") + CONTROL
LIMITS = {"per_30min": 40, "day_warn": 300, "day_pause": 600}  # AI messages that wake one conversation
QUEUED, SEEN = "⏳", "👀"  # on a message: waiting in a conversation's inbox / shown to it by `read`
REMIND_IDLE, REMIND_BUSY = 20, 600  # an unread notice is repeated once: when the turn ends / while still working
UNREAD_ALERT = 600  # mail unread this long by a conversation that is neither waiting nor working: tell the owner
UNRESOLVED_TELL = 300  # the owner's message names a role we still cannot look up after this long: tell him
GATEWAY_HOST, GATEWAY_PATH = "gateway.discord.gg", "/?v=10&encoding=json"

# A header's recipients have no limit of length (there was one of 200 characters: a header naming
# many was then no header at all, and none of them was named).
_HEADER = re.compile(r"^\s*[\[［]([^\]］]{1,40})[\]］]\s*(?:→|->|➡)\s*[\[［]([^\]］]+)[\]］]")
# An "@" token is read to its end, whatever its length, and what it names is its first 41
# characters: one more than a tag may have (_check_label), so a longer token is never taken for
# the tag its first 40 characters spell, and the "@" tokens after it are recipients all the same.
_AT = re.compile(r"^\s*((?:[@＠][^\s@＠：:，,。！？!?、；;]+[\s，,、]*)+)")
_AT_TOKEN = re.compile(r"[@＠]([^\s@＠：:，,。！？!?、；;]{1,41})[^\s@＠：:，,。！？!?、；;]*")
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


def _fold(name):
    """How names the owner types are compared, and how registration tells two names apart: after
    Unicode NFKC (full-width letters and － become the usual ones) and case-folding, so
    "@claude－品牌" is Claude-品牌. An Agent's header is never compared this way: it is exact."""
    return unicodedata.normalize("NFKC", str(name or "")).casefold()


def _typed_target(token, names):
    """The names among `names` that a token the owner typed addresses, and how: ({token}, "exact")
    when it is one of them as written; else every name equal to it after _fold ("folded"); else
    the LONGEST names it starts with after _fold ("prefix": Chinese text may follow the tag without
    a space, so "@監督幫我看" is 監督, but the next character must not continue a tag, letters,
    digits, - or _, so "@Claude-品牌" is never "Claude"). (set(), "") when none. More than one name
    of different conversations means the token cannot be told: nobody is woken by it."""
    names = {n for n in names if n}
    if token in names:
        return {token}, "exact"
    ft = _fold(token)
    same = {n for n in names if _fold(n) == ft}
    if same:
        return same, "folded"
    best, hits = 0, set()
    for n in names:
        fn = _fold(n)
        if fn and len(fn) >= best and ft.startswith(fn) and not re.match(r"[A-Za-z0-9_\-]", ft[len(fn)]):
            if len(fn) > best:
                best, hits = len(fn), set()
            hits.add(n)
    return hits, "prefix" if hits else ""


def _named(names, recipients, prefix, known=(), legacy=False):
    """Is any of `names` among `recipients`? An Agent's header (prefix=False) names a conversation
    only by its exact tag or alias. The owner's typed @ form (prefix=True) addresses the LONGEST
    known name (`known`: this computer's names and the roster's) the token is or starts with, after
    _fold (_typed_target): "@Codex-研究統籌幫我看" is Codex-研究統籌, never also Codex-研究, and is
    nobody here when Codex-研究統籌 is another computer's. Names of more than one conversation that
    match alike (registered before names were told apart this way): nobody.
    legacy=True (the @ form of an author who is NOT the owner: an AI's --raw, another bot) reads it
    exactly as before the owner's rules came: a tag as written, or the start of the token when the
    next character does not continue a tag and the token is not exactly another known name."""
    names = {n for n in names if n}
    for r in recipients:
        if not prefix:
            if r in names:
                return True
            continue
        if legacy:
            if any(r == n or (r.startswith(n) and r not in known and not re.match(r"[A-Za-z0-9_\-]", r[len(n)]))
                   for n in names):
                return True
            continue
        hits, _ = _typed_target(r, {*known, *names})
        if hits and hits <= names:
            return True
    return False


def _direct(names, recipients):
    """THE DIRECT NAME: is one of `names` (a conversation's tag and aliases) among the `recipients` a
    message itself writes, exactly as written? The header form ("[A]→[B]") and the "@B" form alike;
    never 全部, never the start of a longer token, never a name that only matches after folding."""
    names = {n for n in names if n}
    return any(r in names for r in recipients or () if isinstance(r, str) and r and r != ALL)


def _direct_names(names, recipients):
    """Which of `names` the message wrote (THE DIRECT NAME), in order and once each: what an event
    is marked with where it is queued, so the gate can ask again whether the conversation still goes
    by one of them (a tag given up since no longer brings it what named that tag)."""
    names = {n for n in names if n}
    return [r for r in dict.fromkeys(recipients or ()) if isinstance(r, str) and r and r != ALL and r in names]


def _pointer_names(it):
    """A pointer to messages missed during a pause (an item with "n") keeps THE DIRECT NAME message
    by message: {message id: the names that message wrote}, for those of its messages that named
    the conversation. {} when none did (a single event keeps a plain list instead)."""
    named = it.get("direct") if isinstance(it, dict) else None
    return {str(k): v for k, v in named.items() if isinstance(v, list)} if isinstance(named, dict) else {}


def _held_ids(slot):
    """Older collectors capped the list but kept the direct names separately.
    Recover those ids only from a paused slot, never from an already filtered pointer."""
    ids = slot.get("ids") or ([slot["id"]] if slot.get("id") else [])
    named = _pointer_names(slot)
    if named and not named.keys() <= set(ids):
        return sorted(set(map(str, ids)).union(k for k in named if k.isascii() and k.isdigit()), key=int)
    return ids


def _pointer_ids(ids, named):
    """(ids, names) of a pointer, the same way wherever one is built or two are joined (what a
    pause holds, !繼續, the notified record, THE FOLLOW): every message id once, in the order given,
    and of `named` ({id: the names that message wrote}, THE DIRECT NAME) those of these ids, never
    of any other. Nothing is cut: a pointer keeps every message it stands for, however many (each
    of those places used to keep the last 200 on its own, and telling a conversation of a pointer
    could lose the one message that named it). `read` fetches what a pointer stands for some at a
    time (_read_backlog), so a long one is read in several goes; what grows is the file."""
    ids = list(dict.fromkeys(str(x) for x in ids if x))
    have = set(ids)
    return ids, {str(k): v for k, v in (named or {}).items() if isinstance(v, list) and str(k) in have}


def _pointer_only(it, ids):
    """The pointer `it` cut down to `ids` (some of its own, in its order, at least one): its count,
    its newest id and its names follow, so nothing in it still speaks of a message it lost."""
    ids = [str(x) for x in ids]
    named = {k: v for k, v in _pointer_names(it).items() if k in ids}
    rest = {k: v for k, v in it.items() if k != "direct"}
    return {**rest, "ids": ids, "n": len(ids), "id": ids[-1], **({"direct": named} if named else {})}


def wakes(content, author_id, own_bot_id, label, subscribed=True, aliases=(), known=(), typed=None):
    """Should a message wake the conversation tagged `label` (or one of its `aliases`)? `typed`: the
    owner typed it himself (his @ form is read by _typed_target); False: another author's @ form,
    read as before (_named legacy); None: any @ form counts as typed."""
    names = {label, *aliases}
    sender, recipients = parse_header(content)
    if sender is not None and sender in names:
        return False
    if recipients is not None:
        return (_named(names, recipients, sender is None, known, legacy=typed is False)
                or (ALL in recipients and subscribed))
    if not subscribed or str(author_id) == str(own_bot_id):
        return False
    return True


# ---------------------------------------------------------------- files

def read_json(path, default):
    try:  # utf-8-sig: a file saved by Notepad or Windows PowerShell may start with a byte-order mark
        return json.loads(Path(path).read_text("utf-8-sig"))
    except (OSError, ValueError):
        return default


def shared_format():
    """The format the shared files are in now. A newer program that changes it writes format.json
    (whole, by replacing it), so a file that cannot be read for a moment counts as unchanged."""
    for _ in range(3):
        try:
            data = json.loads(FORMAT_FILE.read_text("utf-8-sig"))
        except FileNotFoundError:
            return 1
        except ValueError:
            return 999  # not readable as a format: not one this program knows
        except OSError:
            time.sleep(0.05)
            continue
        try:
            return int(data["format"])
        except (KeyError, TypeError, ValueError):
            return 999
    return 1


def check_format():
    """Before writing a shared file: a program that would misread the files stops instead."""
    found = shared_format()
    if found > DATA_FORMAT:
        raise SystemExit(f"共用資料夾 {ROOT} 的資料格式是第 {found} 版，這個程式只看得懂到第 {DATA_FORMAT} 版。"
                         "為了不把資料寫壞，它先停下；請更新這一邊（外掛或安裝），或重新打開這個對話。")


def write_json(path, data):
    check_format()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, path)


def added_bots():
    """The Bots that setting up a side on this computer added (allow.json; config.json is the
    owner's). The second side to be set up adds its own, so both sides take each other's messages."""
    data = read_json(ALLOW_FILE, {})
    bots = data.get("bots") if isinstance(data, dict) else None
    if not isinstance(bots, dict):
        return set()
    return {str(v) for v in bots.values() if re.fullmatch(r"\d{15,22}", str(v))}


def added_relays():
    """The Bots whose answers to the owner's slash commands count as his, as setting up a side
    added them: allow.json's "relay" names sides, each meaning that side's own Bot there now (so a
    switched Bot takes its place, and a side taken away takes it along)."""
    data = read_json(ALLOW_FILE, {})
    bots = data.get("bots") if isinstance(data, dict) else None
    relay = data.get("relay") if isinstance(data, dict) else None
    if not (isinstance(bots, dict) and isinstance(relay, list)):
        return set()
    return {str(bots[s]) for s in relay if isinstance(s, str) and re.fullmatch(r"\d{15,22}", str(bots.get(s)))}


def setup_sides():
    """Each side's Bot settings that setting up a side wrote (sides.json; config.json is the
    owner's). Only entries that are objects."""
    data = read_json(SIDES_FILE, {})
    sides = data.get("sides") if isinstance(data, dict) else None
    if not isinstance(sides, dict):
        return {}
    return {str(k): v for k, v in sides.items() if isinstance(v, dict)}


def replaces(added, own):
    """True when setup's entry for a side was chosen over the owner's (config.json) by the owner,
    in the setup panel: it names his entry as it was then (its Bot, and its token file when
    "replaces_file" is there), and his entry still says that. Once he changes it, his is used again."""
    if not (isinstance(added, dict) and isinstance(own, dict)):
        return False
    bot, file = str(added.get("replaces") or ""), str(added.get("replaces_file") or "")
    if not (bot or file) or bot != str(own.get("bot_id") or ""):
        return False
    return "replaces_file" not in added or file == str(own.get("token_file") or "")


def config():
    cfg = read_json(CONFIG, {})
    if not isinstance(cfg, dict):
        cfg = {}
    added = setup_sides()
    if added:  # a side the owner wrote into config.json is used as he wrote it, whole (unless replaced)
        own = cfg.get("sides") if isinstance(cfg.get("sides"), dict) else {}
        cfg["sides"] = {**added, **{k: v for k, v in own.items() if not replaces(added.get(k), v)}}
    if cfg.get("allow"):  # an empty allow lets everyone in: adding to it would shut others out
        extra = added_bots()
        if extra:
            cfg["allow"] = sorted({str(x) for x in cfg["allow"]} | extra)
    relays = added_relays()
    if relays:  # his own relay_bots stay as he wrote them; setup's follow its sides
        own = [str(x) for x in cfg["relay_bots"]] if isinstance(cfg.get("relay_bots"), list) else []
        cfg["relay_bots"] = own + sorted(relays - set(own))
    return cfg


def load():
    """The registry for what only reads it. A registry that cannot be read for a moment is tried
    again (registry_now); one that still cannot be read, or is not a registry, reads as an empty
    one here. Never the start of a change, and never the ground for taking something away
    (THE REGISTRY, CHANGED)."""
    try:
        data = registry_now()
    except OSError:
        data = {}
    data.setdefault("version", 1)
    if not isinstance(data.get("sessions"), list):
        data["sessions"] = []
    return data


def save(data):
    write_json(REGISTRY, data)


def find(side, session, data=None):
    for s in (data or load())["sessions"]:
        if s.get("side") == side and s.get("session") == session:
            return s
    return None


# THE INBOX GATE (B1F15): an event in a conversation's inbox is given only to the registration it was
# queued for. Each registration gets an id of its own (`reg` in its registry entry: new_registration;
# a new one every time the conversation registers again, even within the same second on the same
# thread), and the collector stamps each event with the `reg` of the entry it queued it for (deliver).
# inbox_gate is the one place that decides, and every reader of an inbox goes through it: take_inbox
# and the reminders here (_unread_notices), pending_items in ai_room_codex.py; so does what !停 holds
# back (`missed` in control-<side>.json): each held message is recorded with the `reg` the
# conversation had when it was held (_allow_ai), and !繼續 hands it over through the gate, as if
# queued then (_control). An AI event can only reach a conversation that still follows its thread,
# or that the message itself named (THE DIRECT NAME: the event is marked "direct", with the names it
# wrote, where it is queued) and that still goes by one of those names. A pointer to several
# messages keeps those names message by message (_pointer_names), and every place that joins two
# pointers, or drops what was read from one, keeps them so: each message is judged by itself.
# An event stamped for
# another registration (before a removal took the conversation off the registry, or before it left
# and came back) is never given; one without a stamp was queued by an older build: it counts as from
# before a registration that has an id. A registration without an id, made by an older build or while
# something still collects for its side with a core that does not stamp (new_registration), gets
# unstamped events that match the same thread rule. Inbox files are
# not moved or deleted for this.

class NotARegistry(OSError):
    """What registry.json holds is not a registry (registry_now). An OSError: whatever holds for a
    registry that cannot be read now holds for it (nothing is changed, nothing is taken away, here
    or in Discord), and it does not pass with a second try. `data`: what is there, only to say what
    is wrong with it (setup names the entries: collected() in plugin_setup.py), never to go on with."""
    data = None


def _is_entry(e):
    """Whether `e` is a registry entry as this program writes one: a conversation with its side, its
    id and its tag; the threads it follows and its other names, where it has them, lists of text."""
    def texts(x):
        return x is None or (isinstance(x, list) and all(isinstance(t, str) for t in x))

    return (isinstance(e, dict) and isinstance(e.get("side"), str) and e["side"] in ("claude", "codex")
            and isinstance(e.get("session"), str) and bool(e["session"])
            and isinstance(e.get("label"), str) and bool(e["label"])
            and texts(e.get("threads")) and texts(e.get("aliases")))


def _is_registry(data):
    """Whether `data` is a registry as this program writes one, so that nothing in that file can
    break a round or be published by halves (as _view_shape, for the roster view): a list of
    conversations, each of them an entry (_is_entry)."""
    sessions = data.get("sessions") if isinstance(data, dict) else None
    return isinstance(sessions, list) and all(_is_entry(e) for e in sessions)


def _wrong_entries(data):
    """The tags of the entries that keep `data` from being a registry (_is_entry), "" for one with
    no tag to name it by, five at most; [] when it holds no list of conversations at all."""
    sessions = data.get("sessions") if isinstance(data, dict) else None
    return [str(e.get("label") or "")[:40] if isinstance(e, dict) else ""
            for e in (sessions if isinstance(sessions, list) else []) if not _is_entry(e)][:5]


def registry_now():
    """The registry as it is now, read for certain: a write replaces it whole, so a read that fails
    for a moment is tried again. {} when there is none; raises OSError when it cannot be read now,
    and NotARegistry when what is there is JSON but not a registry (no list of conversations, an
    entry that is not one). That used to be read as far as it went: no list was nobody registered,
    an entry that was not one was passed over, and the roster note was published without them."""
    last = None
    for _ in range(5):
        try:
            data = json.loads(REGISTRY.read_text("utf-8-sig"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            last = exc
            time.sleep(0.05)
            continue
        if not _is_registry(data):
            wrong = NotARegistry(f"what is in {REGISTRY} is not a registry")
            wrong.data = data
            raise wrong
        return data
    raise OSError(f"the registry cannot be read now: {last}")


def _not_a_registry_said():
    return (f"名冊讀不到：{REGISTRY} 裡的內容不是名冊，這次沒有改動任何東西。"
            "請先不要刪這個檔，把這句話告訴擁有者或負責平台的對話。")


# THE REGISTRY, CHANGED: whatever changes the registry reads it for certain first (registry_now), in
# the registry lock, and writes it back with _save_soon. load() reads a registry that cannot be read
# for a moment (another program has it open; it is being replaced) or that is not JSON as an empty
# one: a command that added its own entry to that and wrote it back took every other conversation off
# the registry. A command stops with nothing changed (_registry_to_change); what runs in the
# collector's round, or after something is already made in Discord, changes nothing and goes on
# (_drop_threads, cmd_new_thread). load() stays for what only reads.

def _registry_to_change():
    """The registry to change and write back (THE REGISTRY, CHANGED), for a command that holds the
    registry lock. Stops the command, with nothing changed, when it cannot be read now or what is
    there is not a registry."""
    try:
        data = registry_now()
    except NotARegistry:
        sys.exit(_not_a_registry_said())  # trying again later does not mend it
    except OSError:
        sys.exit(f"名冊現在讀不到（{REGISTRY}），這次沒有改動任何東西。請稍後再試一次。")
    data.setdefault("version", 1)
    data.setdefault("sessions", [])
    return data


def _side_sessions(side):
    """This side's conversations, by the registry read for certain (registry_now). load() reads a
    registry that cannot be read for a moment (another program has it open; it is being replaced)
    as an empty one, and a round made on that would hold that nobody is registered: it reads
    nothing for them, and says so (THE ROUND'S REPORT, THE TAKE-OVER'S MARK). OSError when the
    registry cannot be read now."""
    return [s for s in registry_now().get("sessions") or [] if s.get("side") == side]


def registration(session, data):
    """This conversation's entry on the registry `data` (whichever side), or None."""
    sessions = data.get("sessions") if isinstance(data, dict) else None
    for s in sessions if isinstance(sessions, list) else []:
        if isinstance(s, dict) and s.get("session") == session:
            return s
    return None


def inbox_gate(session, items, data=None):
    """THE INBOX GATE: of `items` read for this conversation (its inbox, its reminders), those queued
    for the registration it has now (see the rule above), by the registry `data` (read now when not
    given). None given while the registry cannot be read now: nothing is decided, nothing is given.
    A pointer to messages missed during a pause is given whole where the conversation follows the
    thread; where it does not, a copy cut down to the messages that named it by a name it still
    goes by (_pointer_only), or nothing."""
    items = [it for it in items if isinstance(it, dict)]
    if not items:
        return items
    if data is None:
        try:
            data = registry_now()
        except OSError:
            return []
    entry = registration(session, data) or {}
    reg = entry.get("reg") or None
    threads = {str(t) for t in entry.get("threads") or ()}
    names = {entry.get("label"), *(entry.get("aliases") or ())}

    def named(who):  # THE DIRECT NAME: it wrote a name this conversation still goes by
        return isinstance(who, list) and _direct(names, who)
    kept = []
    for it in items:
        if (it.get("reg") or None) != reg:
            continue
        if (it.get("human") is True or str(it.get("channel")) in threads
                or (it.get("main") is True and MAIN in threads)):
            kept.append(it)
        elif "n" in it:  # a pause's pointer where it does not follow: only the messages that named it
            by = _pointer_names(it)
            ids = [str(x) for x in it.get("ids") or [it.get("id")] if named(by.get(str(x)))]
            if ids:
                kept.append(_pointer_only(it, ids))
        elif named(it.get("direct")):
            kept.append(it)
    return kept


def _release_left(session, side):
    """The conversation left the room (its registration is gone). What was queued for that
    registration (stamped with its id) can never be given to it again, not even after it joins
    again (a new registration, THE INBOX GATE): its waits are given up now, as a drop at hand-over
    would. Not an item without a stamp (an older build's: a registration without an id could get
    it), never the owner's own messages. Leaving only a thread releases nothing: joining that
    thread again keeps the registration, and the item would be handed over after all."""
    try:
        data = registry_now()
    except OSError:
        return
    if registration(session, data):
        return  # still registered (another side's entry with this id): nothing to say yet
    items = [it for it in _given_list(session) if it.get("reg")]
    _release_dropped(session, items, [], data, side)


def _release_dropped(session, items, kept, data, side=None):
    """Of `items`, those THE INBOX GATE did not keep (`kept`) can never be given to this
    conversation: its wait on them is given up, so their ⏳ comes off (unless another conversation
    still waits) and no unread alert is sent for them. Told the way `read` tells what it showed:
    acks-<side>.jsonl, folded in by whatever collects for that side, marked as a drop (no 👀).
    The side is the registration's; with none left, every side that keeps marks here."""
    # The owner's own messages (and what a relay passes as his) keep their ⏳ and their unread
    # alert whatever the gate did: he is told his message went unread, as before.
    gone = [it for it in items if isinstance(it, dict) and it.get("human") is not True
            and not any(it is k for k in kept)]
    by_ch = {}
    for it in gone:
        if "n" not in it and str(it.get("id") or "").isdigit() and str(it.get("channel") or "").isdigit():
            by_ch.setdefault(str(it["channel"]), set()).add(str(it["id"]))
    if not by_ch:
        return
    entry = registration(session, data) if isinstance(data, dict) else None
    sides = [side] if side else [entry["side"]] if entry and entry.get("side") else \
        sorted(p.name[len("marks-"):-len(".json")] for p in STATE.glob("marks-*.json"))
    for side in sides:
        try:
            acks = STATE / f"acks-{side}.jsonl"
            acks.parent.mkdir(parents=True, exist_ok=True)
            with open(acks, "a", encoding="utf-8") as f:
                for ch, ids in sorted(by_ch.items()):
                    f.write(json.dumps({"sid": session, "ch": ch, "ids": sorted(ids, key=int), "drop": True}) + "\n")
        except (OSError, ValueError):
            pass


def _stamped_collecting(side):
    """Whatever collects for this side now stamps its events (THE INBOX GATE): the always-on
    collector and the one polling (each when one holds its lock) both run a core that does. A note
    that cannot be read counts as one that does not."""
    for name in ("receiver", "poller"):
        if not (STATE / f"{name}-{side}.lock").exists():
            continue  # never taken here
        f = try_lock(STATE / f"{name}-{side}.lock")
        if f is not None:
            f.close()  # nobody holds it: nothing collects that way now
            continue
        if read_json(STATE / f"{name}-{side}.json", {}).get("stamps") != INBOX_STAMPS:
            return False
    return True


def new_registration(side):
    """The fields a new registry entry starts with for THE INBOX GATE: its own id; none while
    something collects for this side with a core that does not stamp (its events are never held
    back from a registration without one)."""
    return {"reg": uuid.uuid4().hex} if _stamped_collecting(side) else {}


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


def _check_session(sid):
    """A conversation's id where it is put on the registry (register, join-room): text with nothing
    blank around it. One pasted with a blank after it used to be taken: the entry it made was no
    conversation's, and the setup's take-over reads no side into such an entry (plugin_setup's
    entry_whole()), so the ask to move to another Python waited for ever. Not checked where an entry
    is taken off or changed (leave-room, leave, part, join): those find it by its id exactly as
    written, so one put on with a blank can still be taken off, and one without is never taken for it."""
    if not sid.strip() or sid != sid.strip():
        sys.exit("對話編號是空白的，或前後帶了空白（多半是貼上時多帶了空格）：請去掉空白再執行一次。"
                 "名冊上如果已經有一筆是帶著空白登記的，用當時一模一樣的編號執行 leave-room --session 可以把它移掉。")


def _list(text):
    return [t.strip() for t in re.split(r"[,，、\s]+", text or "") if t.strip()]


# ---------------------------------------------------------------- Discord REST (lazy imports)

class RateLimited(Exception):
    def __init__(self, wait):
        self.wait = wait


class Unresolved(Exception):
    """Who a message names cannot be looked up just now (the role list would not read)."""


def _dpapi(data, encrypt):
    """Windows DPAPI: bytes only this Windows user on this computer can turn back. Raises OSError
    when it cannot (another user's file, a damaged one, or not Windows)."""
    if os.name != "nt":
        raise OSError("加密存放金鑰目前只支援 Windows，這個系統還不支援。")
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    def blob(raw):
        buf = ctypes.create_string_buffer(raw, len(raw))
        return Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    call = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    call.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p,
                     ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    call.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    (src, keep_src), (extra, keep_extra), out = blob(bytes(data)), blob(DPAPI_ENTROPY), Blob()
    if not call(ctypes.byref(src), None, ctypes.byref(extra), None, None, 1, ctypes.byref(out)):  # 1: never ask
        raise OSError(ctypes.get_last_error(), "Windows 解不開或加不了密（不是這個 Windows 使用者的檔案，或檔案壞了）")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.memset(out.data, 0, out.size)
        kernel32.LocalFree(ctypes.cast(out.data, ctypes.c_void_p))


def write_token(path, token):
    """Setup's token window: keep a Bot's token encrypted for this Windows user (DPAPI) at `path`,
    whole or not at all (a temp file next to it, then renamed). Checked to read back before it
    replaces anything. Prints nothing; the token never goes into a message."""
    token = str(token or "").strip()
    if not token or re.search(r"\s", token):
        raise ValueError("金鑰是空的或中間有空白，沒有存。")
    sealed = _dpapi(token.encode("utf-8"), True)
    if _dpapi(sealed, False).decode("utf-8") != token:
        raise OSError("加密後讀回來不一樣，沒有存。")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(sealed)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return path


def read_token_file(path):
    """A Bot's token from its file: a .dpapi file (setup's), or a DISCORD_BOT_TOKEN= line (by hand).
    "" when there is none or it cannot be read."""
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    if path.suffix.lower() == ".dpapi":
        try:
            return _dpapi(data, False).decode("utf-8").strip()
        except (OSError, ValueError):
            return ""
    # Notepad may save it with a byte-order mark, and Windows PowerShell's ">" writes UTF-16
    encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    for line in data.decode(encoding, errors="replace").splitlines():
        if line.strip().startswith("DISCORD_BOT_TOKEN="):
            return line.split("=", 1)[1].strip()
    return ""


def token_for(side):
    sc = (config().get("sides") or {}).get(side) or {}
    tf = sc.get("token_file") if isinstance(sc, dict) else None
    return read_token_file(tf) if tf else ""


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


def codex_app_candidates(timeout=30):
    """The app's own codex.exe, best first. 1) The one its running app-server was started from: on
    some computers Windows lets only the app itself run the programs inside its package, and the app
    then runs a copy it put in the user's folder. 2) The one inside the package. 3) The app's copies
    in the user's folder that are the same file as the one in the package.

    Only the app's own: a running one counts when its command line says app-server and the program
    that started it is inside the installed package; one outside the package must be the same file
    as the package's. When the package's cannot be read, nothing outside the package counts."""
    import subprocess
    if os.name != "nt":
        return []
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "$loc=(Get-AppxPackage -Name OpenAI.Codex).InstallLocation;'PKG|'+$loc;"
        "if ($loc) { $in=$loc.TrimEnd('\\')+'\\';"
        " Get-CimInstance Win32_Process -Filter \"Name='codex.exe'\" |"
        " Where-Object { $_.CommandLine -match '(^|\\s)app-server(\\s|$)' } | ForEach-Object {"
        " $p=Get-CimInstance Win32_Process -Filter \"ProcessId=$($_.ParentProcessId)\";"
        " if ($_.ExecutablePath -and $p.ExecutablePath -and"
        " $p.ExecutablePath.StartsWith($in, [StringComparison]::OrdinalIgnoreCase)) { 'RUN|'+$_.ExecutablePath } } }"
    )
    try:
        out = subprocess.run(
            [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=timeout,
        ).stdout or ""
    except (OSError, subprocess.SubprocessError):
        out = ""
    running, location = [], None
    for line in out.splitlines():
        kind, _, value = line.strip().partition("|")
        if kind == "PKG" and value:
            location = Path(value)
        elif kind == "RUN" and value:
            running.append(value)
    if location is None or not location.is_absolute():
        return []
    package = location / "app" / "resources" / "codex.exe"

    def digest_of(path):
        try:
            return sha256_file(path)
        except OSError:
            return None

    digest = digest_of(package)
    copies = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "OpenAI" / "Codex" / "bin"

    def the_apps(exe):
        try:
            path = Path(exe).resolve()
            return path.is_relative_to(location.resolve()) or (digest is not None and digest_of(path) == digest)
        except (ValueError, OSError, RuntimeError):
            return False

    found = [exe for exe in running if the_apps(exe)] + [str(package)]
    if digest and copies.is_dir():
        try:
            recent = sorted(copies.glob("*/codex.exe"), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            recent = []  # a copy vanished during an update
        for copy in recent:
            if digest_of(copy) == digest:
                found.append(str(copy))
    return [exe for exe in dict.fromkeys(found) if Path(exe).is_file()]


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
        # compared as the owner's typing is (_fold): two tags that differ only in case or width
        # could not be told apart when he types one
        if _fold(label) in {_fold(x) for x in [s.get("label"), *(s.get("aliases") or [])] if x}:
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
    return {name: e["owner"] for name, e in _roster_read(msgs, cfg.get("machine", "本機"))[0].items()}


def _roster_time(m):
    """When a roster note was last written: its edit time, else its post time, else its id's."""
    from datetime import datetime
    for key in ("edited_timestamp", "timestamp"):
        try:
            return datetime.fromisoformat(str(m[key]).replace("Z", "+00:00")).timestamp()
        except (KeyError, TypeError, ValueError):
            continue
    return _msg_time(m["id"])


ROSTER_CUT = "（還有 {} 個對話列不下）"  # the last line of a roster note that did not fit
ROSTER_LIMIT = 1990  # what publish_roster writes at most


def _roster_read(msgs, machine):
    """The roster thread's messages read: (names, seen, incomplete). names: every tag and alias the
    OTHER computers published -> {"owner": the note's head, "label": the conversation's tag,
    "threads": the ids it joined, or None when the note does not say}. seen: [machine, side, last
    written] of every computer's note, this one's included. incomplete: some other computer's note
    says it was cut, or (written before notes said so) is long enough to have been cut. A note is
    this computer's only when its computer name is exactly this one's ("PC" is not "PC-2")."""
    latest = {}
    for m in sorted(msgs or [], key=lambda x: int(x["id"])):
        latest[(m.get("content") or "").split("：", 1)[0]] = m
    names, seen, incomplete = {}, [], False
    cut = re.compile(re.escape(ROSTER_CUT).replace(r"\{\}", r"\d+"))
    for head, msg in latest.items():
        who = re.match(r"\[(.+)-(claude|codex)-名冊\]", head)
        if who:
            seen.append([who.group(1), who.group(2), _roster_time(msg)])
            if who.group(1) == machine:
                continue
        text = msg.get("content") or ""
        incomplete |= bool(cut.search(text)) or len(text) >= ROSTER_LIMIT - 90
        owner = head.lstrip("[").split("]")[0]
        for line in (msg.get("content") or "").splitlines():
            m = re.match(r"-\s*(?:呼叫\s*[@＠]([^（｜\s]+)|\[([^\]]+)\])", line.strip())
            if not m:
                continue
            label = m.group(1) or m.group(2)
            joined = [p for p in line.split("｜") if p.strip().startswith("參加")]
            entry = {"owner": owner, "label": label,
                     "threads": re.findall(r"<#(\d+)>", joined[0]) if joined else None}
            names[label] = entry
            for group in re.findall(r"（(?:別名|舊名)\s*([^）]*)）", line):
                for alias in re.split(r"[、,，\s]+", group):
                    if alias.strip("@＠"):
                        names[alias.strip("@＠")] = entry
    return names, seen, incomplete


ROSTER_EVERY = 600  # the roster view is read again when older than this (seconds)


def _number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _view_shape(v):
    """The view file exactly as roster_view writes it, or None: anything else counts as never read
    (ignored, and written anew by the next read), so no content of that file can break routing."""
    if not (isinstance(v, dict) and _number(v.get("t")) and isinstance(v.get("names"), dict)
            and isinstance(v.get("seen"), list) and isinstance(v.get("incomplete", False), bool)):
        return None
    for k, e in v["names"].items():
        if not (isinstance(e, dict) and isinstance(e.get("owner"), str) and isinstance(e.get("label"), str)
                and (e.get("threads") is None
                     or (isinstance(e["threads"], list) and all(isinstance(t, str) for t in e["threads"])))):
            return None
    for s in v["seen"]:
        if not (isinstance(s, list) and len(s) == 3 and isinstance(s[0], str) and isinstance(s[1], str)
                and _number(s[2])):
            return None
    return {"t": float(v["t"]), "names": v["names"], "seen": v["seen"], "incomplete": v.get("incomplete", False)}


def _roster_failure():
    """How the last failed read of the roster thread failed: "stuck" when it will not heal by itself
    (403 or 404 for the thread), "heal" when it may (network, 429, 5xx), "" when none is known."""
    raw = read_json(STATE / "roster-view.json", {})
    kind = raw.get("failed") if isinstance(raw, dict) else None
    return kind if kind in ("stuck", "heal") else ""


def roster_view(token=None, refresh_after=ROSTER_EVERY, usable=2 * ROSTER_EVERY):
    """THE ROSTER VIEW: what the other computers published in the roster thread, kept in
    state/roster-view.json so routing never asks Discord per message. Read again with `token` when
    older than `refresh_after` (a failed read is not tried again for 30 s, and how it failed is kept
    for _roster_failure); "fresh" is True in what comes back only when it was read during this call.
    "incomplete": some computer's note was cut, so a name missing from it may still exist. None when
    it is older than `usable`, has never been read, or anything goes wrong: the caller then behaves
    as before there was a view, and never guesses. Never raises. Without a roster thread in
    config.json there are no other computers: an empty view, "none" True."""
    try:
        cfg = config()
        if not cfg.get("roster_thread"):
            return {"t": time.time(), "names": {}, "seen": [], "incomplete": False, "none": True}
        path = STATE / "roster-view.json"
        raw = read_json(path, {})
        view = _view_shape(raw) or {}
        tried = raw.get("tried") if isinstance(raw, dict) and _number(raw.get("tried")) else 0
        now = time.time()
        if token and now - view.get("t", 0) >= refresh_after and now - tried >= 30:
            try:
                msgs = api(token, "GET", f"/channels/{cfg['roster_thread']}/messages?limit=50")
                names, seen, incomplete = _roster_read(msgs, cfg.get("machine", "本機"))
                view = {"t": time.time(), "names": names, "seen": seen, "incomplete": incomplete}
                write_json(path, view)
                return {**view, "fresh": True}
            except Exception as exc:
                stuck = not isinstance(exc, RateLimited) and bool(re.match(r"Discord (403|404)\b", str(exc)))
                try:
                    write_json(path, {**view, "tried": now, "failed": "stuck" if stuck else "heal"})
                except OSError:
                    pass
        if not view or now - view["t"] >= usable:
            return None
        return view
    except Exception:
        return None


def _check_elsewhere(label, others, taken=(), auto=False):
    """A tag someone on another computer already uses would wake both: refuse it, or for an
    automatic tag add this computer's name. Compared as the owner's typing is (_fold)."""
    folded = {_fold(o): o for o in others}
    if _fold(label) not in folded:
        return label
    machine = config().get("machine", "本機")
    if not auto:
        sys.exit(f"名牌「{label}」在別台電腦已經有人用了（{others[folded[_fold(label)]]}），請換一個，例如「{label}-{machine}」。")
    used = set(folded) | {_fold(t) for t in taken if t}
    alt, n = f"{label}-{machine}", 2
    while _fold(alt) in used:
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
        return _roster_list()
    _mine(args)  # THE FOLLOW, before any of these decides the conversation is not registered
    with _RegistryLock():
        rc = _roster(args)
    if args.action == "register":
        _mine(args)  # a new entry gets its app session id
    if args.action == "leave":
        try:
            _release_left(_session(args), _side(args))  # ⏳ off what it will never be given
        except Exception:
            pass  # only marks: leaving itself is done
    _roster_told(_side(args))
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


def _own_roster_note(token, cfg, side, state):
    """The id of this computer's note of this side in the roster thread; None when it has none there
    (publish_roster posts one). The id it wrote down is used only once Discord shows that message,
    in the roster thread, by this side's Bot, under this computer's and side's header. It used to
    be edited as it stood: with an id another computer wrote down (its folder copied here, a backup
    put back; computers may share a Bot), that computer's note became this one's, and its names
    were gone for everyone. When no id is written down (also: the file could not be read this
    moment) or the one written down is not this computer's note, the thread is looked through
    before a new one is posted: a second note of one computer is never taken away again, and every
    other computer keeps reading the names on it. Raises what Discord answered when that cannot be
    told now."""
    thread = cfg["roster_thread"]
    head = f"[{cfg.get('machine', '本機')}-{side}-名冊]→"
    bot = _roster_bot(token, cfg, side)

    def under(m):
        return isinstance(m, dict) and str(m.get("content") or "").startswith(head)

    def ours(m):
        return under(m) and str((m.get("author") or {}).get("id") or "") == bot

    mid = str(read_json(state, {}).get("id") or "")
    if mid:
        try:
            noted = api(token, "GET", f"/channels/{thread}/messages/{mid}")
        except RateLimited:
            raise
        except Exception as exc:
            if not _unknown_message(exc):  # deleted since: look for another, or post
                raise
            noted = None
        if ours(noted):
            return mid
        if under(noted):
            # The note it wrote down, under its header, by another Bot than the settings give this
            # side: whose it is cannot be told, and a note posted beside it would be posted again
            # at every publishing.
            raise RuntimeError("名冊串裡記下的那一則是別的機器人發的，跟設定裡這一邊的 bot_id 對不上")
    for m in api(token, "GET", f"/channels/{thread}/messages?limit=50") or []:
        if ours(m):
            return str(m["id"])
    return None


_BOT_IS = {}  # side -> the id Discord gave for its token, asked once in a run (_roster_bot)
ROSTER_HELD = {}  # side -> why its roster note was not published the last time (publish_roster)
ROSTER_RETRY = 300  # seconds before the round tries a note again that Discord's side held up


def _roster_bot(token, cfg, side):
    """The id of this side's Bot, for telling its own note in the roster thread: by the settings;
    where they do not give it (older settings), by asking Discord whose token this is. Raises when
    neither tells: a note is never taken for its own by its header alone."""
    bot = str(((cfg.get("sides") or {}).get(side) or {}).get("bot_id") or "") or _BOT_IS.get(side)
    if not bot:
        try:
            me = api(token, "GET", "/users/@me")
        except RateLimited:
            raise
        except Exception:
            me = None  # the Codex program keeps its Bot to the room's channels: it cannot ask
        bot = str(me.get("id") or "") if isinstance(me, dict) else ""
        if not bot:
            raise RuntimeError("設定裡沒有這一邊機器人的編號（bot_id），也問不到，分不出名冊串裡哪一則是自己的")
        _BOT_IS[side] = bot
    return bot


def _note_gone(exc):
    """Whether Discord refused an edit because the note is gone or its thread is closed for want of
    posts (an edit does not open it again; a post does). Anything else, a permission it lacks
    among it, is no ground for a new note."""
    found = re.search(r'"code"\s*:\s*(\d+)', str(exc))  # the whole number: 500830 is not 50083
    return bool(found) and found.group(1) in ("10008", "50083")


def _roster_told(side):
    """publish_roster for a command: says so when the roster thread was not updated."""
    if publish_roster(side) is False:
        why = ROSTER_HELD.get(side) or "名冊現在讀不到"
        print(f"  名冊串這次沒有更新（{why}）。這台的登記照上面說的存好了，收件不受影響；收件程式會再試。")


def _roster_round(side):
    """The roster note in the collector's round: it follows the registry, and is refreshed every 30
    minutes as a sign of life. One that Discord's side held up (ROSTER_HELD) is not tried again
    in every round."""
    stamp = STATE / f"roster-pub-{side}.json"
    was = read_json(stamp, {})
    pub, now = was.get("t", 0), time.time()
    if not (REGISTRY.stat().st_mtime > pub or now - pub > 1800) or now - float(was.get("held") or 0) < ROSTER_RETRY:
        return
    if publish_roster(side) is not False:  # False: nothing was published; the registry could not be read, or:
        write_json(stamp, {"t": time.time()})
    elif ROSTER_HELD.get(side):
        write_json(stamp, {"t": pub, "held": time.time(), "why": ROSTER_HELD[side]})


def publish_roster(side):
    """Keep one message per computer and side in the roster thread, edited on every change and
    every 30 minutes as a sign of life, so anyone can see who can be addressed and who is around.
    False when nothing was published (ROSTER_HELD says why, unless the registry only could not be
    read this moment)."""
    cfg = config()
    thread = cfg.get("roster_thread")
    token = token_for(side)
    if not thread or not token:
        return
    machine = cfg.get("machine", "本機")
    ROSTER_HELD.pop(side, None)
    try:
        # THE REGISTRY, CHANGED: the note is what other computers take this one's tags from (a tag
        # they may give out, a role they may delete). A registry that cannot be read now, or that
        # is not one, is not "nobody here": the note stays as it is, and the round publishes again
        # (False). Nobody here is a registry with nobody on it.
        sessions = registry_now().get("sessions") or []
    except NotARegistry:
        ROSTER_HELD[side] = "名冊檔裡的內容不是名冊"
        return False
    except OSError:
        return False
    mine = [e for e in sessions if e.get("side") == side]  # entries, whole (registry_now)
    names = thread_names(token)
    heads = [_call_line(e) + f"｜參加 {_where(e.get('threads'), names)}" for e in mine]
    notes = [str(e.get("note") or "") for e in mine]

    def rows_with(n):
        """The rows with every note in at most n characters: a longer one is cut and ends with …,
        or is left out when under 6 characters would be left of it (a row without a note is a row
        as a conversation without one has always had: nothing new for whoever reads it)."""
        cut = [x if len(x) <= n else x[:n - 1] + "…" if n >= 6 else "" for x in notes]
        return [h + (f"｜負責：{x}" if x else "") for h, x in zip(heads, cut)]

    longest = min(max(map(len, notes), default=0), ROSTER_LIMIT)
    rows = rows_with(longest)
    kind = "Claude" if side == "claude" else "Codex"
    top = (f"[{machine}-{side}-名冊]→[JJ]：{machine} 的 {kind} 對話｜最後在線 {time.strftime('%m-%d %H:%M')}\n"
           "要叫誰：到任務串或主頻道，開頭打 @名字。\n")
    text = top + ("\n".join(rows) or "（目前沒有）")
    whole = ROSTER_LIMIT - 90  # from this length on _roster_read takes a note for one that may have been cut
    if len(text) >= whole:
        # Every name stays as long as it can: the notes are shortened (all to one length, the
        # longest that fits), then left out, before any row is dropped. A dropped row is a name
        # the other computers do not know, and the owner's "@Codex-研究統籌" then also wakes their
        # Codex-研究. Shortened to under `whole` when that can be, so the note reads as complete;
        # else to ROSTER_LIMIT.
        for limit in (whole - 1, ROSTER_LIMIT):
            n = next((n for n in range(longest, -1, -1) if len(top + "\n".join(rows_with(n))) <= limit), None)
            if n is not None:
                break
        rows = rows_with(n or 0)
        text = top + "\n".join(rows)
    if len(text) > ROSTER_LIMIT:
        # whole rows only, and a last line that says some are missing: whoever reads this note then
        # knows a name not in it may still be ours (_roster_read)
        kept = list(rows)
        while kept and len(top + "\n".join(kept) + "\n" + ROSTER_CUT.format(len(rows) - len(kept))) > ROSTER_LIMIT:
            kept.pop()
        text = (top + "\n".join(kept + [ROSTER_CUT.format(len(rows) - len(kept))]))[:ROSTER_LIMIT]
    state = STATE / f"roster-msg-{side}.json"
    body = {"content": text, "allowed_mentions": {"parse": []}}
    try:
        mid = _own_roster_note(token, cfg, side, state)
        if mid:
            try:
                api(token, "PATCH", f"/channels/{thread}/messages/{mid}", body)
            except RateLimited:
                raise
            except Exception as exc:
                if not _note_gone(exc):
                    # Discord cannot be reached or cannot answer now, or will not have this Bot
                    # edit it (a permission it lacks): it used to post a new note then, at every
                    # publishing.
                    raise
                # Its own note, deleted this moment, or its thread closed for want of posts (an
                # edit is none). A new one, as ever: posting opens the thread again.
                mid = None
        if not mid:
            mid = str(api(token, "POST", f"/channels/{thread}/messages", body)["id"])
    except Exception as exc:
        # Whose note that is, or whether the edit or the post was taken, cannot be told now: nothing
        # more is sent (a post now could be a second note), and it is tried again (_roster_round).
        ROSTER_HELD[side] = ("Discord 要這個機器人晚一點再試" if isinstance(exc, RateLimited)
                             else str(exc)[:160] or type(exc).__name__)
        return False
    try:
        if str(read_json(state, {}).get("id") or "") != mid:
            write_json(state, {"id": mid})
    except Exception:
        pass  # only the id written down: the note is found again by its header the next time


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
    _roster_told(side)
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


def _roster_list():
    try:
        sessions = registry_now().get("sessions")
    except NotARegistry:
        sys.exit(_not_a_registry_said())
    except OSError:
        sys.exit(f"名冊現在讀不到（{REGISTRY}），請稍後再試一次。")  # not "empty": that would be an answer
    sessions = sessions if isinstance(sessions, list) else []
    if not sessions:
        print("（名冊是空的）")
    for s in sessions:
        print(f"[{s['label']}] {s['side']} {s['session']}  串：{', '.join(s.get('threads') or [])}"
              + (f"  備註：{s['note']}" if s.get("note") else ""))
    return 0


def _roster(args):
    data = _registry_to_change()  # THE REGISTRY, CHANGED
    side, sid = _side(args), _session(args)
    entry = find(side, sid, data)
    if args.action == "register":
        _check_session(sid)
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
                                     "note": args.note, "joined": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                     **new_registration(side)})
        _save_soon(data)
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
        _save_soon(data)
        print(f"[{entry['label']}] 已離開名冊，之後不會被叫醒。")
        return 0
    _save_soon(data)
    print(f"[{entry['label']}] 現在參加：{', '.join(entry['threads'])}")
    return 0


def cmd_join_room(args):
    """One step for a conversation: register (or update) itself, follow threads, tell JJ.
    Everything that can refuse the command (the registry being updated, the tag, the threads given)
    is checked before anything is made in Discord: a thread asked for with --new-thread used to be
    created first, so a refused command left an empty thread behind and the retry made a second."""
    side, sid = _side(args), _session(args)
    _check_session(sid)
    threads = _list(args.threads) or [MAIN]
    created = []
    others = {} if _mine(args) else _labels_elsewhere(side)  # THE FOLLOW: its entry may come along first
    with _RegistryLock():
        data = _registry_to_change()  # THE REGISTRY, CHANGED: before anything is made in Discord
        entry = find(side, sid, data)
        if entry:
            label = entry["label"]
        else:
            label = args.label or _auto_label(side, data)
            taken = {x for e in data["sessions"] for x in [e.get("label"), *(e.get("aliases") or [])]}
            label = _check_elsewhere(label, others, taken, auto=not args.label)
            _check_label(label, side, sid, data)
        _check_threads(side, threads)  # those given; one made below is ours, under #ai-room: not read back
        for name in (args.new_thread or []):  # nothing refused: only now is anything created
            cfg = config()
            t = api(token_for(side), "POST", f"/channels/{cfg['main']}/threads",
                    {"name": name[:100], "auto_archive_duration": 10080, "type": 11})
            created.append((t["id"], t["name"]))
            threads.append(t["id"])
        if entry:
            for t in threads:
                if t not in entry["threads"]:
                    entry["threads"].append(t)
            if args.note:
                entry["note"] = args.note
        else:
            entry = {"side": side, "session": sid, "label": label, "threads": threads,
                     "note": args.note, "joined": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **new_registration(side)}
            data["sessions"].append(entry)
        _save_soon(data)  # a thread may be made by now: a replace refused for a moment is tried again
    _mine(args)  # THE FOLLOW: a new entry gets its app session id
    _roster_told(side)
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
    _mine(args)  # THE FOLLOW: leaving from the conversation itself takes off the entry it has
    with _RegistryLock():
        data = _registry_to_change()  # THE REGISTRY, CHANGED
        entry = find(side, sid, data)
        if not entry:
            print("這個對話不在名冊上。")
            return 0
        data["sessions"] = [s for s in data["sessions"] if s is not entry]
        _save_soon(data)
    try:
        _release_left(entry["session"], side)  # ⏳ off what it will never be given
    except Exception:
        pass  # only marks: leaving itself is done
    _roster_told(side)
    _sync_roles_quietly(side)
    print(f"[{entry['label']}] 已離開，之後不會被叫醒。")
    if not args.quiet:
        cfg = config()
        api(token_for(side), "POST", f"/channels/{cfg['main']}/messages",
            {"content": f"[{entry['label']}]→[JJ]：離開討論。", "allowed_mentions": {"parse": []}})
    return 0


def _auto_label(side, data):
    base = ("Claude" if side == "claude" else "Codex") + "-" + re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_-]", "", Path.cwd().name)[:16]
    taken = {_fold(x) for s in data["sessions"] for x in [s.get("label"), *(s.get("aliases") or [])] if x}
    label, n = base, 2
    while _fold(label) in taken:
        label, n = f"{base}-{n}", n + 1
    return label


def _my_label(side):
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CODEX_THREAD_ID") or ""
    e = _follow(side, sid) if sid else None
    return e["label"] if e else None


# THE FOLLOW (E1): the Claude desktop app can give a conversation a new id with no act of its owner
# (seen 2026-12-17: after an automatic compaction the next message went on in a new conversation
# file, under a new CLAUDE_CODE_SESSION_ID). The registration is kept by that id, so from then on the
# conversation was off the registry: `send` refused, its turn end did not wait, and mail went to the
# inbox of an id nobody runs. The app session itself stays, and every hook and command of the
# conversation gets its id as CLAUDE_CODE_HOST_SESSION_ID. _follow is the one place that mends it:
#   - it keeps that app session id on the conversation's entry (`host`), written only when it changes
#     and only by a Claude program the app itself started (_started_by_app; see _follow_locked);
#   - when the conversation is not on the registry and exactly one entry, of the Claude side, has its
#     app session, the entry moves to the new id, once, in the registry lock, with everything the
#     conversation had: its tag, aliases, threads, note, `reg` (so THE INBOX GATE gives it what was
#     queued before), and the files its own hooks keep under its id (_carry). The ids it had stay on
#     the entry (`was`, the last TRAIL of them), for a person to see what happened.
# Nothing moves: without an app session id (Claude in a terminal, Codex); for a session id that was
# given with --session instead of coming from the environment (the caller's app session says nothing
# about another conversation); when the app session differs (the owner forked the conversation in the
# app: another conversation, it registers itself); when several entries have it, or the one that has it
# is the other side's; to an id the entry already had (`was`: a late hook of the old id must not pull
# the tag back); when the Claude program was not started by the app itself (_started_by_app). An
# entry of an older build has no `host`: it gets one the first time a hook or command of its own id
# runs; if its id changed before that, nothing here can tell whose it was, and `send` says how to take
# the tag back by hand.
# What only the collector writes (control-<side>.json, marks-<side>.json, its claims) is never touched
# by the move: a round in progress would write its older copy over it. The collector carries those
# itself, from `was`, at the start of every round (_carry_collected), so whatever a round that began
# before the move still wrote under the old id is carried by the next one. An inbox item such a round
# queues under the old id is carried the same way; a hook still running for the old id leaves it alone
# (take_inbox). The move posts nothing to Discord and needs no network: the tag has not changed.

HOST_ENV = "CLAUDE_CODE_HOST_SESSION_ID"
TRAIL = 20  # how many earlier ids an entry remembers: a late hook of one it forgot would pull the tag back


def _host(side, sid, explicit=False):
    """The app session id this process may speak with for conversation `sid`, or "": only the Claude
    side, only when `sid` is the environment's own conversation id (never one given with --session)."""
    if side != "claude" or explicit or not sid or sid != os.environ.get("CLAUDE_CODE_SESSION_ID"):
        return ""
    host = os.environ.get(HOST_ENV) or ""
    return host if re.fullmatch(r"[A-Za-z0-9_-]{1,120}", host) else ""


def _trail(entry):
    """The ids this entry had before the one it has now, oldest first."""
    return [w["session"] for w in entry.get("was") or []
            if isinstance(w, dict) and isinstance(w.get("session"), str) and w["session"]]


def _followed_from(sid, data):
    """The entry on the registry `data` that went on from `sid` to a newer id (THE FOLLOW), or None:
    also None while `sid` is registered itself (it joined again as a conversation of its own)."""
    found = None
    sessions = data.get("sessions") if isinstance(data, dict) else None
    for s in sessions if isinstance(sessions, list) else []:
        if not isinstance(s, dict):
            continue
        if s.get("session") == sid:
            return None
        if found is None and sid in _trail(s):
            found = s
    return found


def _host_note(host):
    """What the quick look after each step (ai_room_check.py) goes by, per app session: the id its
    entry has now, and the ids that must not ask again (`not`: the ones it had, and those refused).
    Only a hint: the registry decides. Its last refusal is kept in it for a person to read."""
    return STATE / "claude-host" / f"{host}.json"


def _note_host(host, session=None, refused=None, why=""):
    """Bring the app session's note up to date; written only when it changes."""
    path = _host_note(host)
    old = read_json(path, {})
    old = old if isinstance(old, dict) else {}
    new = dict(old)
    if session is not None:
        new["session"] = session
        new["not"] = list(dict.fromkeys([*(x for x in new.get("not") or [] if x != session),
                                         *_trail(find("claude", session) or {})]))[-20:]
    if refused is not None:
        new["not"] = ([x for x in new.get("not") or [] if x != refused] + [refused])[-20:]
        if (old.get("refused") or {}).get("session") != refused or (old.get("refused") or {}).get("why") != why:
            new["refused"] = {"session": refused, "why": why, "when": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if new != old:
        write_json(path, new)


def _started_by_app():
    """THE FOLLOW's last condition: the Claude program that runs this conversation was started by the
    desktop app itself. A `claude` started from a shell inside a conversation is another conversation
    with an id of its own, yet it inherits that conversation's environment, the app session id
    included: without this it would take the tag along. The program is the nearest process above this
    one that is named claude or that CLAUDE_PID names; the app shows as its parent, also named claude.
    True where processes cannot be told apart this way (not Windows)."""
    if os.name != "nt":
        return True
    table = _processes()
    try:
        named = int(os.environ.get("CLAUDE_PID") or 0)
    except ValueError:
        named = 0
    pid, seen = os.getpid(), set()
    while pid in table and pid not in seen:
        seen.add(pid)
        parent = table[pid][0]
        if parent in table and (parent == named or table[parent][1] in ("claude.exe", "claude")):
            above = table[parent][0]
            return above in table and table[above][1] in ("claude.exe", "claude")
        pid = parent
    return False


def _registry_lock_soon(patience):
    """The registry lock for THE FOLLOW, which also runs in hooks: None when it does not come within
    `patience` seconds (the next hook or command tries again), never a stop with a message."""
    for _ in range(max(1, int(patience / 0.2))):
        f = try_lock(STATE / "registry.lock")
        if f is not None:
            return f
        time.sleep(0.2)
    return None


def _follow(side, sid, explicit=False, patience=5.0):
    """THE FOLLOW: this conversation's entry on the registry, as find() gives it, after keeping its app
    session id on it and, when its id has changed, moving its entry to the id it has now (see the
    rule above). `explicit`: the id was given with --session. Called by every hook (cmd_wait,
    cmd_check) and by the commands that look the conversation up, before they decide it is not
    registered. The usual case (registered, nothing changed) reads the registry and one small note."""
    host = _host(side, sid, explicit)
    if not host:
        return find(side, sid)
    try:
        data = registry_now()  # for certain: a read that fails for a moment must not look like "not registered"
        if not isinstance(data.get("sessions"), list):
            data["sessions"] = []
        entry = find(side, sid, data) if data["sessions"] else None
        if entry is not None and entry.get("host") == host:
            if any(_left_behind(old) for old in _trail(entry) if registration(old, data) is None):
                lock = _registry_lock_soon(patience)
                if lock is not None:
                    with lock:  # what a round of the collector, or a hook of the old id, left there since
                        now = registry_now()
                        for old in _trail(registration(sid, now) or {}):
                            if registration(old, now) is None:
                                _carry(old, sid)
            if read_json(_host_note(host), {}).get("session") != sid:
                _note_host(host, session=sid)
            return entry
        if entry is None and not any(isinstance(e, dict) and e.get("host") == host for e in data["sessions"]):
            try:
                _host_note(host).unlink()  # nobody on the registry has this app session: a note left of one that left
            except OSError:
                pass
            return None
        lock = _registry_lock_soon(patience)
        if lock is None:
            return entry
        with lock:
            return _follow_locked(side, sid, host)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return find(side, sid)  # mending is extra: what cannot be done now leaves things as they were


def _save_soon(data):
    """save(), tried again for a moment: Windows does not replace the registry while another program
    has it open to read, and hooks that start together read it together."""
    for left in range(5, -1, -1):
        try:
            return save(data)
        except PermissionError:
            if not left:
                raise
            time.sleep(0.05)


def _follow_locked(side, sid, host):
    data = registry_now()
    if not isinstance(data.get("sessions"), list):
        return None
    entry = find(side, sid, data)
    if entry is not None:
        if entry.get("host") != host:
            if not _started_by_app():
                # A `claude` started from a shell inside a conversation has an id of its own and
                # that conversation's app session id in its environment. Written on its entry, the
                # parent's next hook would find the one entry with its app session and move it to
                # the parent: its tag, its registration, its inbox. Only a program the app itself
                # started writes the app session id; the entry and the app session's note stay as
                # they are, so this entry is never followed.
                return entry
            entry["host"] = host
            _save_soon(data)
        _note_host(host, session=sid)
        return entry
    same = [e for e in data["sessions"] if isinstance(e, dict) and e.get("host") == host]
    if not same:
        return None
    why = ("several entries have this app session" if len(same) > 1
           else "the entry with this app session is not a Claude conversation" if same[0].get("side") != "claude"
           else "the entry had this id before" if sid in _trail(same[0])
           else "" if _started_by_app()
           else "this Claude program was not started by the desktop app")
    if why:
        _note_host(host, refused=sid, why=why)
        return None
    entry = same[0]
    old = entry["session"]
    was = [w for w in entry.get("was") or [] if isinstance(w, dict) and w.get("session") not in (old, sid)]
    entry["was"] = (was + [{"session": old, "until": time.strftime("%Y-%m-%dT%H:%M:%S%z")}])[-TRAIL:]
    entry["session"] = sid
    _save_soon(data)
    for earlier in _trail(entry):
        if registration(earlier, data) is None:
            _carry(earlier, sid)
    try:  # told once, by the next hook of the conversation that says anything (_followed_line)
        write_json(_host_note(host).with_suffix(".tell"), {"to": sid, "from": old, "label": entry.get("label")})
    except OSError:
        pass
    _note_host(host, session=sid)
    return entry


def _mine(args=None):
    """A command's own conversation, followed first (THE FOLLOW): its entry or None."""
    sid = _session_quiet(args)
    return _follow(_side(args), sid, explicit=bool(getattr(args, "session", None))) if sid else None


def _followed_line(side, sid):
    """One line for the conversation, once, after its registration followed it to a new id: so it
    knows why mail from before the change shows up now. "" when there is nothing to say, or another
    hook of the conversation is saying it (the one that takes the note away says it)."""
    host = _host(side, sid)
    if not host:
        return ""
    flag = _host_note(host).with_suffix(".tell")
    if not flag.exists():
        return ""
    lock = try_lock(flag.with_suffix(".lock"))  # one at a time: two deletes at once both succeed on Windows
    if lock is None:
        return ""
    with lock:
        try:
            note = json.loads(flag.read_text("utf-8"))
        except OSError:
            return ""
        except ValueError:
            note = None  # not a note of ours: taken away, so the quick look stops asking
        if isinstance(note, dict) and note.get("to") != sid:
            return ""  # for the id the entry has now: a late hook of an earlier id leaves it there
        try:
            flag.unlink()
        except OSError:
            return ""
        if not isinstance(note, dict):
            return ""
    return (f"[Discord 登記] 這個對話的編號被 App 換過，名牌 [{note.get('label')}] 已自動跟到新的編號，不用重新登記；"
            "換編號前還沒讀的訊息現在會出現。\n")


# What a conversation's own hooks and commands keep under its id, all carried by the move (_carry):
#   inbox/<id>.jsonl      queued events (and a take cut short: .taking / .marking of a process gone)
#   read/<id>.json        what `read` has shown it, per thread
#   notified/<id>.json    what it was told about and has not read (the reminders)
#   woke/<id>.json        its last wakes (setup tells a wake by its test message with it)
#   waiters/<id>.json     its waiter's note: the old id's waiter finds its note gone and ends by itself;
#                         under the new id it keeps the quick look marking the conversation as working
#   busy/<id>             when it last finished a step
# Each one is carried whole or left for the next look (a file held by another program right now), so
# carrying again is harmless: _follow does whenever something lies under an earlier id.

def _left_behind(old):
    return (inbox_path(old).exists() or (STATE / "busy" / old).exists()
            or any((STATE / folder / f"{old}.json").exists() for folder in ("read", "notified", "woke", "waiters")))


def _merge_read(a, b):
    out = dict(b)
    for ch, ids in a.items():
        mine = b.get(ch) if isinstance(b.get(ch), list) else []
        if isinstance(ids, list):
            out[ch] = (ids + [x for x in mine if x not in set(ids)])[-500:]
    return out


def _merge_notified(a, b):
    out = dict(a)
    for key, v in b.items():
        old = a.get(key)
        if isinstance(old, dict) and isinstance(v, dict):
            v = {**old, **v, "t": min(float(old.get("t", 0)), float(v.get("t", 0))),
                 "again": bool(old.get("again") or v.get("again"))}
            if "n" in old and "n" in v:  # a pause's pointer under both ids: every message of both
                ids, named = _pointer_ids(
                    sorted({str(x) for x in (old.get("ids") or [old.get("id")]) + (v.get("ids") or [v.get("id")])
                            if str(x).isdigit()}, key=int), {**_pointer_names(old), **_pointer_names(v)})
                if ids:
                    v.update(ids=ids, n=len(ids), id=ids[-1])
                v["last"] = max(_noted_at(old), _noted_at(v))  # counted from the later of the two
                v.pop("direct", None)
                if named:
                    v["direct"] = named  # THE DIRECT NAME of both, message by message
        out[key] = v
    return out


def _merge_woke(a, b):
    wakes = [w for d in (a, b) for w in (d.get("wakes") if isinstance(d.get("wakes"), list) else [])
             if isinstance(w, dict)]
    return {"wakes": sorted(wakes, key=lambda w: float(w.get("t") or 0))[-20:]}


def _carry_inbox(old, new):
    """Move what is queued under `old` to `new`, by renaming only: each file goes whole or stays. The
    new id has no inbox yet in the usual case and gets the old one as it is. When it has one, the old
    lines become a take cut short of the new id, which take_inbox reads first: order kept, nothing
    written twice. A take cut short of the old id comes along once its process is gone."""
    src, dst = inbox_path(old), inbox_path(new)
    if not src.parent.exists():
        return

    def aside(path, n):
        try:
            os.replace(path, dst.with_name(f"{dst.name}.{os.getpid()}-{time.time_ns()}-{n}.taking"))
        except OSError:
            pass  # held right now: the next look

    for n, left in enumerate(sorted([*src.parent.glob(f"{src.name}.*.taking"), *src.parent.glob(f"{src.name}.*.marking")])):
        owner = re.match(r"\d+", left.name[len(src.name) + 1:])
        if not owner or _pid_started(int(owner.group())) is None:
            aside(left, n)
    if src.exists():
        try:
            os.rename(src, dst)  # never over an inbox that is there
        except FileExistsError:
            aside(src, "inbox")
        except OSError:
            pass  # being appended right now: the next look


def _carry(old, new):
    """Carry what the conversation's hooks and commands keep under `old` to `new` (the list above).
    In the registry lock, so two of these never work on the same files."""
    check_format()
    for folder, merge in (("read", _merge_read), ("notified", _merge_notified), ("woke", _merge_woke)):
        src, dst = STATE / folder / f"{old}.json", STATE / folder / f"{new}.json"
        try:
            if not src.exists():
                continue
            if not dst.exists():
                try:
                    os.rename(src, dst)
                    continue
                except FileExistsError:
                    pass
            a = json.loads(src.read_text("utf-8-sig"))
            b = read_json(dst, {})
            write_json(dst, merge(a if isinstance(a, dict) else {}, b if isinstance(b, dict) else {}))
            src.unlink()
        except ValueError:
            try:
                src.unlink()  # not readable as what it is: nothing to carry
            except OSError:
                pass
        except OSError:
            pass
    for src, dst in ((STATE / "waiters" / f"{old}.json", STATE / "waiters" / f"{new}.json"),
                     (STATE / "busy" / old, STATE / "busy" / new)):
        try:
            if src.exists():
                if dst.exists():
                    src.unlink()  # the new id has its own already
                else:
                    os.rename(src, dst)
        except OSError:
            pass
    _carry_inbox(old, new)


# What only the collector keeps under a conversation's id, carried by the collector itself at the start
# of each round (see THE FOLLOW: it alone writes these files, from a copy it read when its round began):
#   control-<side>.json   paused[id], wakes[id], warned[id], missed[id] (the owner's limits and what a
#                         pause held must not start over because an id changed), and the ids in
#                         `paused` of a kept message
#   marks-<side>.json     waiting / alert of each message (⏳, 👀 and the unread alert)
#   claims/unread-<id>-<thread>   that the owner was told about unread mail there (not said twice)
# and an inbox item a round queued under the old id after the move (_carry_inbox).
_CARRIED = set()  # (old id, new id) whose claims this process has looked for


def _carry_collected(sessions, ctl, marks):
    """THE FOLLOW, the collector's part. `sessions`: this side's entries as the round read them.
    Returns {old id: new id} of what it looked at."""
    here = {s.get("session") for s in sessions}
    moved = {old: s["session"] for s in sessions for old in _trail(s) if old not in here}
    for old, new in moved.items():
        paused = ctl.get("paused")
        if isinstance(paused, dict) and old in paused:
            paused.setdefault(new, paused.pop(old))
        warned = ctl.get("warned")
        if isinstance(warned, dict) and old in warned:
            warned[new] = max(float(warned.pop(old) or 0), float(warned.get(new) or 0))
        wakes = ctl.get("wakes")
        if isinstance(wakes, dict) and old in wakes:
            wakes[new] = sorted([*(wakes.pop(old) or []), *(wakes.get(new) or [])])
        missed = ctl.get("missed")
        if isinstance(missed, dict) and old in missed:
            held = missed.pop(old)
            mine = missed.setdefault(new, {})
            for ch, slot in (held if isinstance(held, dict) else {}).items():
                have = mine.get(ch)
                if not isinstance(slot, dict):
                    continue
                if not isinstance(have, dict):
                    mine[ch] = slot
                elif (have.get("reg") or None) == (slot.get("reg") or None):  # one registration: one batch
                    ids, named = _pointer_ids([*_held_ids(slot), *_held_ids(have)],
                                              {**_pointer_names(slot), **_pointer_names(have)})
                    have.update(ids=ids, id=ids[-1] if ids else have.get("id"),
                                n=int(slot.get("n", 1)) + int(have.get("n", 1)))
                    have.pop("direct", None)
                    if named:  # THE DIRECT NAME: which of them named it, of both
                        have["direct"] = named
        for key in ("unresolved", KEPT):
            for e in ctl.get(key) or []:
                if isinstance(e, dict) and isinstance(e.get("paused"), list) and old in e["paused"]:
                    e["paused"] = sorted({new if x == old else x for x in e["paused"]})
        for e in marks.values():
            for key in ("waiting", "alert"):
                if isinstance(e, dict) and isinstance(e.get(key), list) and old in e[key]:
                    e[key] = list(dict.fromkeys(new if x == old else x for x in e[key]))
        if (old, new) not in _CARRIED:
            _CARRIED.add((old, new))
            claims = STATE / "claims"
            for f in (claims.glob(f"unread-{old}-*") if claims.exists() else ()):
                try:
                    os.rename(f, f.with_name(f.name.replace(old, new, 1)))
                except FileExistsError:
                    _unclaim(f.name)  # said under the new id already
                except OSError:
                    pass
        box = inbox_path(old)
        try:
            if box.exists() or (box.parent.exists() and any(box.parent.glob(f"{box.name}.*"))):
                # by the registry as it is now: `old` may have joined again, as a conversation of its
                # own, since this round read it
                went = _followed_from(old, registry_now())
                if went is not None and went.get("session") == new:
                    _carry_inbox(old, new)
        except OSError:
            pass  # the next round
    return moved


def _same_conversation():
    """{id: every id of that conversation} for the conversations whose id changed (THE FOLLOW), read
    now: a record written under one of its ids speaks for the conversation whichever it has now."""
    sessions = [s for s in load()["sessions"] if isinstance(s, dict)]
    here = {s.get("session") for s in sessions}
    out = {}
    for s in sessions:
        ids = [s.get("session"), *(old for old in _trail(s) if old not in here)]
        if len(ids) > 1:
            out.update({i: ids for i in ids})
    return out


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


BACKLOG_PER_READ = 30  # messages given to a conversation fetched one by one by a single `read`
HEADING_BACKLOG = "之前給你、還沒讀的"
BACKLOG_SECONDS = 60  # a `read` stops fetching them one by one after this long (see _read_backlog)


def _unknown_message(exc):
    """Discord says this very message does not exist (404, Unknown Message, code 10008). A missing
    channel, a missing permission, a 5xx or a timeout is not that: the message may be read later."""
    found = re.search(r'"code"\s*:\s*(\d+)', str(exc))
    return str(exc).startswith("Discord 404") and bool(found) and found.group(1) == "10008"


def _given_list(sid):
    """Every item this conversation was given and may not have read yet: its inbox lines, then its
    notified records (what a hook took out of the inbox and told it about)."""
    items = []
    try:
        lines = inbox_path(sid).read_text("utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            items.append(json.loads(line))
        except ValueError:
            pass
    notified = read_json(_notified_path(sid), {})
    items += list(notified.values()) if isinstance(notified, dict) else []
    return [it for it in items if isinstance(it, dict)]


def _given_items(sid):
    """{(channel, message id): item} of _given_list, single messages only (not a pause's pointer)."""
    return {(str(it.get("channel")), str(it.get("id"))): it for it in _given_list(sid) if "n" not in it}


def _told_ids(sid, channel):
    """The messages of `channel` this conversation was given and has not read yet, oldest first:
    those queued in its inbox, and those a hook already took out of it and told it about (the
    notified record; on Claude the hook takes the inbox before the conversation reads). A pointer
    to messages missed during a pause counts with every id it carries. Only what THE INBOX GATE
    still gives to the registration it has now; nothing when the registry cannot be read."""
    try:
        registry = registry_now()
    except OSError:
        return []
    ids = set()
    for it in inbox_gate(sid, [it for it in _given_list(sid) if it.get("channel") == channel], registry):
        for mid in (it.get("ids") or [it.get("id")]) if "n" in it else [it.get("id")]:
            if str(mid).isdigit():
                ids.add(str(mid))
    return sorted(ids, key=int)


def _read_backlog(token, sid, channel, shown):
    """Fetch by id what this conversation was given in `channel` and `shown` (the newest messages
    listed now) does not include, oldest first: at most BACKLOG_PER_READ read per call. One that
    cannot be read now does not count and the next is tried, up to twice that many tries, so a
    run of failures at the front never holds the rest back for good (nothing is written down: a
    file of its own would be one more thing for removal to know).
    Only a failure about that one message (403, a 404 that is not Unknown Message) goes on to the
    next. Any other (no network, a timeout, a 5xx, a rate limit) ends the fetching at once: the
    rest would fail the same way, each after its own wait. So does BACKLOG_SECONDS gone by.
    Worst case for one `read`: its newest page(s), 30 s each at most (api's timeout), plus this:
    at most BACKLOG_SECONDS + one 30 s request, about 90 s.
    Returns a dict: found (messages), gone (ids Discord says are deleted), failed (ids whose own
    fetch failed), untried (ids not tried), cut (ids left when the fetching was ended: a count of
    what could not be reached), full (BACKLOG_PER_READ were read: running it again goes on)."""
    wanted = [i for i in _told_ids(sid, channel) if i not in shown]
    out = {"found": [], "gone": [], "failed": [], "untried": [], "cut": 0, "full": False}
    n, until = 0, time.time() + BACKLOG_SECONDS
    while n < len(wanted) and n < 2 * BACKLOG_PER_READ:
        if len(out["found"]) + len(out["gone"]) >= BACKLOG_PER_READ:
            out["full"] = True
            break
        if time.time() > until:
            out["cut"] = len(wanted) - n
            return out
        mid = wanted[n]
        try:
            m = api(token, "GET", f"/channels/{channel}/messages/{mid}")
        except Exception as exc:
            if _unknown_message(exc):
                out["gone"].append(mid)
            elif re.match(r"Discord (403|404)\b", str(exc)):
                out["failed"].append(mid)  # about this message only: the next may be readable
            else:
                out["cut"] = len(wanted) - n
                return out
            n += 1
            continue
        n += 1
        if isinstance(m, dict) and str(m.get("id")) == mid:
            out["found"].append(m)
        else:
            out["failed"].append(mid)
    out["untried"] = wanted[n:]
    return out


def cmd_read(args):
    side = _side(args)
    _mine(args)  # THE FOLLOW: what it reads is marked under the id its entry has
    token = token_for(side)
    channel = resolve_channel(args.thread)
    check_channel(token, channel)
    want = max(1, args.limit)
    msgs = api(token, "GET", f"/channels/{channel}/messages?limit={min(100, want)}") or []
    short = None
    full = len(msgs) == min(100, want)
    while full and len(msgs) < want:  # one request returns at most 100: the rest page by page
        ask = min(100, want - len(msgs))
        try:
            more = api(token, "GET", f"/channels/{channel}/messages?limit={ask}&before={msgs[-1]['id']}") or []
        except Exception:  # a later page that fails: what came is still shown, the rest said in one line
            short = len(msgs)
            break
        msgs += more
        full = len(more) == ask
    sid = "" if getattr(args, "peek", False) else _session_quiet(args)
    shown = {str(m["id"]) for m in msgs}
    back = _read_backlog(token, sid, channel, shown) if sid else \
        {"found": [], "gone": [], "failed": [], "untried": [], "cut": 0, "full": False}
    older, gone, failed, untried = back["found"], back["gone"], back["failed"], back["untried"]
    if msgs or older or gone:
        _mark_read(sid, channel, [m["id"] for m in older + msgs] + gone, side)
    cfg = config()
    page = {m["id"]: m for m in older + msgs}
    find = lookup(token, channel, page)
    if older:
        print(f"── {HEADING_BACKLOG}（{len(older)} 則，舊的在前）──")
        for m in older:
            _print_message(m, channel, cfg, page, find)
    if gone:
        print(f"有 {len(gone)} 則給你的訊息已被刪除。")
    if failed:
        print(f"有 {len(failed)} 則給你的訊息現在讀不到，先留著，稍後再讀這個串。")
    if back["cut"]:
        print(f"現在連不上 Discord，之前給你的 {back['cut']} 則還沒列出，等一下再跑一次 read。")
    if untried and back["full"]:
        print(f"還有 {len(untried)} 則{HEADING_BACKLOG}，再跑一次 read 會接著列。")
    elif untried:  # stopped by the failures in front of them: going on is not promised
        print(f"還有 {len(untried)} 則{HEADING_BACKLOG}排在讀不到的後面，這次沒列出，等一下再讀。")
    if older or gone or failed or untried or back["cut"]:
        print("── 最新的訊息 ──")
    for m in reversed(msgs):
        _print_message(m, channel, cfg, page, find)
    if short is not None:
        print(f"（只列出最新的 {short} 則，更早的現在從 Discord 抓不到，等一下再讀。）")
    return 0


def _print_message(m, channel, cfg, page, find):
    """One message as `read` lists it: who, when, its words, embeds, and what it forwards or replies to."""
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
    check_format()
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
                        line = json.dumps(_pointer_only(it, left), ensure_ascii=False)
            keep.append(line)
    finally:
        if keep:
            with open(p, "a", encoding="utf-8") as f:
                f.write("\n".join(keep) + "\n")
        try:
            tmp.unlink()
        except OSError:
            pass


def unjoined_lines(content, channel, token=None):
    """For the sender, after `content` was posted in `channel`: one line for each conversation the
    message names (its tag or an alias, read the way _handle_message reads it) that has not joined
    that channel or thread. What the line says follows THE DIRECT NAME: a conversation of this
    computer named exactly is woken by this message and gets nothing that follows without its name;
    one named only nearly (the "@" form in other letters, or as the start of a longer token) is not
    woken; one of another computer is woken only where that computer's room is new enough to know
    the rule, which cannot be told from here. Nothing for 「全部」 (it means those who joined) or for
    the owner. A name not on this computer is looked up in THE ROSTER VIEW (with `token` or else the
    sender's side's token): on it and not joined, its line; not on it, 「名冊上沒有」. Both only
    from a view read during this call, so the view is
    read again when the cached one would say a line: an older one still says "not joined" of a
    conversation that joined since (as the line itself advises) and does get the message, and
    misses a name registered elsewhere a minute ago. Nothing when it cannot be read. The caller
    prints the lines after its receipt and never fails because of them."""
    sender, recipients = parse_header(content)
    if not recipients:
        return []
    main = str(config().get("main") or "")
    sessions = [s for s in load()["sessions"] if isinstance(s, dict) and s.get("label")]
    known = {x for s in sessions for x in [s.get("label"), *(s.get("aliases") or [])] if x}
    where = "這個頻道" if str(channel) == main else "這個串"
    woken = f" 沒有加入{where}：這一則寫了它的名牌，會叫醒它；之後沒寫它名牌的訊息它收不到，要它一直跟，請它加入。"
    near = f" 沒有加入{where}，訊息裡寫的又不是它完整的名牌，不會被叫醒；要叫它，把名牌寫完整再發一次。"
    tail = f" 沒有加入{where}：它那台的討論室是 2.1.1 建置 108 以上才會被這一則叫醒，舊版不會；沒回的話請它先加入，或請擁有者點名它。"
    lines = []
    for s in sessions:
        names = {s["label"], *(s.get("aliases") or ())}
        if sender in names or not _named(names, recipients, sender is None, known):
            continue
        if str(channel) not in channels_for(s, main):
            lines.append(s["label"] + (woken if _direct(names, recipients) else near))
    rest = [r for r in dict.fromkeys(recipients) if r not in known and r != ALL and r != sender and _fold(r) != "jj"]
    if rest and sender is not None:
        if token is None:
            side = next((s.get("side") for s in sessions if sender in {s["label"], *(s.get("aliases") or ())}), None)
            token = token_for(side) if side else ""
        view = roster_view(token) if token else None

        def out(v, r):  # v's entry for r says it has not joined this channel or thread
            e = v["names"].get(r)
            return bool(e) and e.get("threads") is not None and str(channel) not in e["threads"]
        if view and not view.get("fresh") and any(r not in view["names"] or out(view, r) for r in rest):
            view = roster_view(token, refresh_after=0)  # a miss or a "not joined" in an older view proves nothing
        for r in rest if view and view.get("fresh") else ():
            e = view["names"].get(r)
            if e:
                if out(view, r):
                    lines.append(e["label"] + tail)
            elif view.get("fresh") and not view.get("none") and not view.get("incomplete"):
                lines.append(f"名冊上沒有 {r} 這個名牌，沒有人會被叫醒。")
    return list(dict.fromkeys(lines))


def _send_parts(text, head, ping):
    """Allow the whole body when it fits. Count astral characters twice as Discord does."""
    def units(s):
        return len(s.encode("utf-16-le")) // 2
    room = 2000 - units(head + ping)
    if units(text) <= room:
        return [text]
    # Reserve enough space for the largest possible part number before posting anything.
    room -= units(f"（{len(text)}/{len(text)}）")
    pieces, start, used = [], 0, 0
    if not text or room <= 0:
        sys.exit("收件名單太長，請分次指定收件人。沒有送出訊息。")
    for i, ch in enumerate(text):
        size = 1 + (ord(ch) > 65535)
        if size > room:
            sys.exit("收件名單太長，請分次指定收件人。沒有送出訊息。")
        if used + size > room:
            pieces.append(text[start:i])
            start, used = i, 0
        used += size
    return [*pieces, text[start:]]


def cmd_send(args):
    side = _side(args)
    label = args.as_label or _my_label(side)
    if not args.raw and not label:
        sys.exit("這個對話還沒登記名牌：先用 join-room 登記，或用 --as <名牌>。\n"
                 "如果它原本有名牌（對話編號被換掉就會這樣，`list` 看得到舊編號）：先 "
                 f"leave-room --session <舊編號> --side {side}，再 join-room --label <原名牌>。")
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
    pieces = _send_parts(text, head, ping)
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
    try:  # the message is out: whatever goes wrong from here changes neither that nor the exit code
        for line in unjoined_lines(head + text, channel, token):
            print(line)
    except (Exception, SystemExit):
        pass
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
    _mine(args)  # THE FOLLOW
    if not sid:
        return 0
    # THE REGISTRY, CHANGED. This used to read, change and write the registry with no lock: a change
    # another program made in between was lost. The thread is made by now, so when the registry
    # cannot be changed this says how to join it: a stop reads as "try again", and that is a second
    # thread.
    lock = _registry_lock_soon(5.0)
    if lock is not None:
        with lock:
            try:
                data = registry_now()
                e = find(side, sid, data) if isinstance(data.get("sessions"), list) else None
                if e and t["id"] not in e.setdefault("threads", []):
                    e["threads"].append(t["id"])
                    _save_soon(data)
                    print(f"  [{e['label']}] 已加入這個串")
                return 0
            except OSError:
                pass
    print(f"  名冊現在讀不到或正在被別的對話更新，還沒把這個對話加進新串。串已經開好，不要再開一次；"
          f"已登記的對話請再跑：join --threads {t['id']}")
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
    _mine(args)  # THE FOLLOW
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


def _processes():
    """{process id: (its parent's id, its program's name in small letters)} of what runs now
    (Windows); {} when the list cannot be read."""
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
        return {}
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
    return table


def host_pid():
    """PID of the claude process above this script (skips shells and launchers)."""
    if os.name != "nt":
        return os.getppid()
    table = _processes()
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
    check_format()  # before the inbox is moved: a program that stops must leave it whole
    p = inbox_path(sid)
    takings = (list(p.parent.glob(f"{p.name}.*.taking")) + list(p.parent.glob(f"{p.name}.*.marking"))
               if p.parent.exists() else [])  # left by a crash
    if not takings and not (p.exists() and p.stat().st_size > 0):
        return []
    try:
        data = registry_now()  # THE INBOX GATE decides by it: read before anything is taken
    except OSError:
        return []  # the inbox stays whole: the next loop
    if _followed_from(sid, data) is not None:
        # THE FOLLOW: this id's registration went on to a newer id. What lies here is carried there
        # (a round of the collector that began before the move may still queue under this id); a hook
        # or a waiter still running for this id takes none of it.
        return []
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
    if items:
        try:
            moved = _followed_from(sid, registry_now()) is not None
        except OSError:
            moved = False
        if moved:  # THE FOLLOW: it went on to a newer id while this was being taken: put back, for that one
            _add_lines(p, "".join(json.dumps(it, ensure_ascii=False) + "\n" for it in items))
            return []
    kept = inbox_gate(sid, items, data)  # THE INBOX GATE
    _release_dropped(sid, items, kept, data)
    return kept


def deliver(sid, item, reg=None):
    """Queue `item` in this conversation's inbox, stamped with `reg`, the registration it is queued
    for (THE INBOX GATE; an entry without one: no stamp)."""
    check_format()
    item = dict(item, reg=reg) if reg else item
    _add_lines(inbox_path(sid), json.dumps(item, ensure_ascii=False) + "\n")


def _add_lines(p, text):
    """Add whole lines to an inbox file. Tried again for a moment when Windows refuses the file
    because another program has it open just now, as _save_soon does for the registry: the refusal
    comes before anything is written, so no line is written twice."""
    for left in range(5, -1, -1):
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(text)
            return
        except PermissionError:
            if not left:
                raise
            time.sleep(0.05)


# THE REFUSED WRITE. On Windows a file that another program has open for a moment (a scanner, a
# reader of the inbox) cannot be written: PermissionError. A round used to note the error and go on
# past the message, which then never reached that inbox, and nobody knew. Now:
#   - deliver() itself tries again for a quarter of a second (_add_lines);
#   - when handling a message still ends in an OSError, poll_once does not move that channel's
#     position past it and handles nothing that was said after it in this round, in any channel
#     (were the other channels to go on, a thread's message would wake its conversation after a !停
#     that waits here): the same message is handled again, in its place, and the rest after it in
#     the order it was said;
#   - nothing is written or counted twice for it. Each conversation a try was done with (its line
#     written, or the message held for it by a stop or a pause) is noted with the message (`given`),
#     and a later try leaves those out before it counts or queues anything; the wake counted for
#     the one whose line was refused is taken back (_handle_message). The owner's switch goes back
#     to what it was and its pointers are handed out once each (poll_once, _control);
#   - an inbox that has refused for more than REFUSED_FOR seconds holds nothing up any longer: a
#     message that fails on it is given up as before (the error noted, the position moved), at once,
#     until a line is written to that inbox again. A file broken for good costs its channels two
#     minutes once, not two minutes a message;
#   - a kept message (_retry_unresolved) that meets a refused inbox stays kept the same way, by the
#     same clock, its `given` on its own entry.
# The notes are kept with the positions, in poll-cursor-<side>.json under "__refused": {"since":
# {conversation: when its inbox first refused}, "at": {channel: {"id": the message it waits at,
# "given": [...]}}}, so whichever program collects next goes on from them. An older core keeps the
# key as it finds it and handles the message its own way.
REFUSED_FOR = 120


def _give(book, sid, item, reg=None):
    """deliver() for a message poll_once may have to handle again (THE REFUSED WRITE). `book`: the
    round's notes for that message ({"given", "since", "inbox"}); None: a plain deliver."""
    if book is None:
        return deliver(sid, item, reg)
    line = [sid, str(item.get("channel")), str(item.get("id")), "n" in item]
    if line in book["given"]:
        return  # written by an earlier try of this message
    book["inbox"] = sid  # whose inbox it is, should it refuse
    deliver(sid, item, reg)
    book["inbox"] = None
    book["given"].append(line)
    book["since"].pop(sid, None)  # this inbox takes lines again


def _refused_notes(cursors, sessions, channels, moved):
    """THE REFUSED WRITE: the notes kept with the positions, as a round may use them. Left out: a
    clock of a conversation or channel this side no longer has, and a channel's note once its
    position is at that message or past it (an older core went on its own way). `moved`: {old id:
    new id} of THE FOLLOW, so what is noted under the id a conversation had counts for the one it
    has now."""
    raw = cursors.get("__refused")
    raw = raw if isinstance(raw, dict) else {}
    known = {s["session"] for s in sessions} | set(channels)
    clocks, at = {}, {}
    for who, t in (raw.get("since") if isinstance(raw.get("since"), dict) else {}).items():
        who = moved.get(who, who)
        if who in known and isinstance(t, (int, float)):
            clocks[who] = min(float(t), clocks.get(who, float(t)))
    for ch, note in (raw.get("at") if isinstance(raw.get("at"), dict) else {}).items():
        try:
            if ch in channels and int(note["id"]) > int(cursors.get(ch) or 0):
                at[ch] = {"id": str(note["id"]),
                          "given": [[moved.get(k[0], k[0]), *k[1:]] for k in note.get("given") or []
                                    if isinstance(k, list) and len(k) == 4]}
        except (KeyError, TypeError, ValueError):
            continue
    return {"since": clocks, "at": at}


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


def _had_it(marks, ch, mid, sid):
    """This message was given to this conversation already, by whichever program (checked before a
    kept one is delivered, per conversation: one given to A may still be for B). Every collector
    since 1.9.x, when it delivers, notes the conversation as waiting in marks-<side>.json, and that
    stays until the conversation's `read` has shown it, which first writes read/<sid>.json (looked
    at by the caller): together they hold from the delivery on, also once the conversation took the
    line out of its inbox and has not read Discord yet. The inbox is looked at too, for a program
    that died between delivering and writing its marks."""
    e = (marks or {}).get(str(mid))
    if isinstance(e, dict) and e.get("ch") == ch and sid in (e.get("waiting") or []):
        return True
    try:
        lines = inbox_path(sid).read_text("utf-8").splitlines()
    except OSError:
        return False
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and str(item.get("id")) == str(mid) and item.get("channel") == ch:
            return True
    return False


def _mark_seen(marks, ch, mid):
    """Read before it was ever queued (the conversation was looking at the thread): 👀 straight away."""
    if marks is not None:
        marks.setdefault(str(mid), {"ch": ch, "waiting": [], "t": time.time()})


def _fold_acks(side, marks):
    """What `read` has shown since the last round: those conversations no longer wait for it."""
    check_format()
    p = STATE / f"acks-{side}.jsonl"
    takings = list(p.parent.glob(f"{p.name}.*.taking")) if p.parent.exists() else []  # left by a crash
    if p.exists() and p.stat().st_size > 0:
        taking = p.with_name(f"{p.name}.{os.getpid()}.taking")
        try:
            os.replace(p, taking)
            takings.append(taking)
        except OSError:
            pass  # being appended right now: next round
    same = None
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
            if same is None:
                same = _same_conversation()
            # THE FOLLOW: a conversation whose id changed read it under one id and is waited for under
            # another when the change fell between this round's start and its read
            who = (same.get(ack.get("sid")) if isinstance(ack.get("sid"), str) else None) or [ack.get("sid")]
            for mid in ack.get("ids") or []:
                e = marks.get(str(mid))
                for sid in who:
                    if e and e.get("ch") == ack.get("ch") and sid in e.get("waiting", []):
                        e["waiting"].remove(sid)
                        if ack.get("drop") is True:  # THE INBOX GATE dropped it: given up, not read
                            if sid not in e.setdefault("dropped", []):
                                e["dropped"].append(sid)
                        else:
                            e["read"] = True
            for sid in who:
                _alert_read(sid, ack.get("ch"), ack.get("ids") or [])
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
        # 👀 says it was read: not for a message every conversation waiting on it gave up unread
        # (THE INBOX GATE dropped it); only its ⏳ comes off
        unread = bool(e.get("dropped")) and not e.get("read")
        if not waiting and unread and not e.get("queued"):
            del marks[mid]
            continue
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
            if not unread:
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


def _both(*lists):
    """The names of several "direct" marks, once each (anything that is not a list of names: none)."""
    return [n for n in dict.fromkeys(x for names in lists if isinstance(names, list) for x in names) if isinstance(n, str) and n]


def _noted_at(record, default=0):
    """When a notified record last took in something new: what its 24 hours are counted from. A
    pause's record holds every pause told of in one thread and keeps the time of the first for
    its reminder ("t"); counted from that, a pause told of an hour ago went with one told of a
    day ago. A record without "last" (a single message, or one an older build wrote): its "t"."""
    try:
        return float(record.get("last", record.get("t", default)))
    except (TypeError, ValueError):
        return float(default)


def _note_notified(sid, items):
    """Remember which messages this conversation has been told about, until `read` shows them. A
    pointer to messages missed during a pause is kept too, with every id it carries (one record per
    thread and registration): the hook took it out of the inbox, and `read` must still find them."""
    plain = [it for it in items if "n" not in it and it.get("id")]
    pointers = [it for it in items if "n" in it and it.get("channel") and (it.get("ids") or it.get("id"))]
    if not plain and not pointers:
        return
    p = _notified_path(sid)
    data = read_json(p, {})
    now = time.time()
    for it in pointers:
        key = f"{it['channel']}:pause:{it.get('reg') or ''}"
        old = data.get(key) or {}
        if now - _noted_at(old, now) > 86400:
            old = {}  # expired: pruned below anyway, and must not take the ids just recorded with it
        before = [str(x) for x in old.get("ids") or []]
        ids, named = _pointer_ids(sorted({*before, *(str(x) for x in it.get("ids") or [it.get("id")])}, key=int),
                                  {**_pointer_names(old), **_pointer_names(it)})
        fresh = bool(set(ids) - set(before))  # a new pause, not this record coming round as a reminder
        data[key] = {"channel": it["channel"], "id": ids[-1], "ids": ids, "n": len(ids),
                     "main": bool(it.get("main")), "from": it.get("from", "暫停期間的訊息"), "tag": "",
                     "t": now if fresh and not old else old.get("t", now),
                     "last": now if fresh else _noted_at(old, now),  # its 24 hours: from the last that came in
                     "again": bool(it.get("again") or (old.get("again") and not fresh)),
                     **({"reg": it["reg"]} if it.get("reg") else {}),
                     **({"direct": named} if named else {})}  # THE DIRECT NAME, message by message
    for it in plain:
        key = f"{it['channel']}:{it['id']}"
        old = data.get(key) or {}
        data[key] = {"channel": it["channel"], "id": str(it["id"]), "main": bool(it.get("main")),
                     "from": it.get("from", "?"), "tag": it.get("tag", ""), "human": bool(it.get("human")),
                     "t": old.get("t", now), "again": bool(old.get("again") or it.get("again"))}
        if it.get("reg"):
            data[key]["reg"] = it["reg"]  # the registration it was told to: a reminder goes to that one only
        if _both(it.get("direct")):
            data[key]["direct"] = _both(it.get("direct"))  # THE DIRECT NAME: its reminder passes the gate as the event did
    for key in [k for k, v in data.items() if now - _noted_at(v) > 86400]:
        del data[key]
    write_json(p, data)


def _note_woke(sid, items, started):
    """The waiter that began at `started` ends to wake this conversation with these messages:
    written down (state/woke/<id>.json, the last few of a day), so the setup can tell a wake by its
    test message from a turn the owner started."""
    ids = [f"{it['channel']}:{it['id']}" for it in items if "n" not in it and it.get("id")]
    if not ids:
        return
    p = STATE / "woke" / f"{sid}.json"
    data = read_json(p, {})
    now = time.time()
    wakes = [w for w in (data.get("wakes") if isinstance(data.get("wakes"), list) else [])
             if isinstance(w, dict) and now - float(w.get("t") or 0) < 86400]
    write_json(p, {"wakes": (wakes + [{"t": now, "waiter": started, "ids": ids}])[-20:]})


def _forget_notified(sid, channel, ids):
    check_format()
    p = _notified_path(sid)
    if not p.exists():
        return
    data = read_json(p, {})
    left, changed = {}, False
    for k, v in data.items():
        if v.get("channel") == channel and "n" in v:  # a pause's pointer: gone once all its ids were shown
            pointed = [str(x) for x in v.get("ids") or [v.get("id")]]
            rest = [x for x in pointed if x not in ids]
            changed |= len(rest) != len(pointed)
            if rest:
                left[k] = v if len(rest) == len(pointed) else _pointer_only(v, rest)
        elif v.get("channel") == channel and str(v.get("id")) in ids:
            changed = True
        else:
            left[k] = v
    if not changed:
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
    try:
        registry = registry_now()  # THE INBOX GATE decides by it: read before any is marked
    except OSError:
        return []
    data = read_json(p, {})
    now = time.time()
    due = [v for v in data.values() if not v.get("again") and now - float(v.get("t", 0)) >= older_than]
    if due:
        for v in due:
            v["again"] = True
        write_json(p, data)
    due = [dict(v) for v in due]
    kept = inbox_gate(sid, due, registry)  # THE INBOX GATE
    _release_dropped(sid, due, kept, registry)
    return kept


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


def _humans(cfg):
    """The owner's Discord user ids as config.json names them, always as text: a config written by
    hand may hold them as numbers, and an author's id is compared as text everywhere. The one place
    that reads them for "is this the owner": his switches (!停, !繼續), his queries, what a first run
    looks back for, and whether a message is his own (never held by a pause, a limit or a thread
    the conversation has not joined)."""
    return {str(h) for h in (cfg.get("humans") or [])}


def _allowed(cfg):
    """The ids config.json lets in ("allow"), always as text, for the reason _humans gives: written
    by hand they may be numbers, and an author's id is compared as text. Compared as written, a list
    of numbers refused every message, the owner's own included (config() only turns them into text
    when allow.json adds a Bot). Empty: everyone is let in, as before."""
    return {str(x) for x in (cfg.get("allow") or [])}


def handle_command(token, channel, msg, side="claude", ctl=None):
    """JJ-only exact queries. Whichever side's poller sees one first answers it, once per computer.
    Returns True if it is a command (commands never wake anyone)."""
    cfg = config()
    text = _command(msg.get("content"))
    if str(msg.get("author", {}).get("id")) not in _humans(cfg) or not text:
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
                     + "\nAgent 只會叫醒已加入本串的對話。你仍可用 @名牌 直接呼叫其他對話。")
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
    check_format()  # before anything is made or deleted on Discord, not only before the record
    made = dict(read_json(stamp, {}).get("made") or {})
    try:
        token = token_for(side)
        # THE REGISTRY, CHANGED: read for certain. On one that cannot be read now this stops (the
        # error is written down, the next sync tries again); it used to delete every role of this
        # computer's tags, as if nobody were registered.
        here = registry_now().get("sessions")
        wanted = {x for e in (here if isinstance(here, list) else []) if isinstance(e, dict)
                  for x in [e.get("label"), *(e.get("aliases") or [])] if x}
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
    check_format()  # a round moves and marks shared files: not with a format this program cannot read
    cfg = config()
    token = token_for(side)
    own_bot = ((cfg.get("sides") or {}).get(side) or {}).get("bot_id", "")
    allow = _allowed(cfg)
    try:
        sessions = _side_sessions(side)
    except NotARegistry as exc:
        # THE ROUND'S REPORT: what is there is not a registry, and no later round mends that. Nothing
        # is read and no position moves on, so nothing is lost; which entries are wrong is told here
        wrong = _wrong_entries(exc.data)
        _note_round(side, skipped="registry", wrong=wrong)
        _registry_unread(token, cfg, wrong)
        return False
    except OSError:
        # THE ROUND'S REPORT: the registry cannot be read this moment. That is not "nobody is
        # registered": nothing is read, and no take-over is said (the next round reads it again)
        _note_round(side, skipped="registry")
        _registry_unread(token, cfg)
        return False
    _registry_read()
    sure = True  # THE TAKE-OVER'S MARK: only of a round that knows who is registered
    if not token or not sessions:
        # THE ROUND'S REPORT: why this round reads nothing. With conversations registered and no
        # token this Windows user can read, nothing is collected for them.
        _note_round(side, whole=not sessions, skipped="token" if sessions else "none")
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
                sure = False  # the registry changed: read again for certain, or the round goes on
                sessions = _side_sessions(side)  # by what it had, and is not a whole one
                subs = {s["session"]: set(channels_for(s, cfg["main"])) for s in sessions}
                channels = {cfg["main"]} | active
                for c in subs.values():
                    channels |= c
                sure = True
        except RateLimited:
            raise
        except Exception:
            pass
    try:
        _roster_round(side)
    except Exception:
        pass
    try:  # THE ROSTER VIEW, read here every 10 minutes so routing a message never has to
        roster_view(token)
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
    if _take_over_kept(ctl, _humans(cfg)):
        # on disk before this round reports its relay read: an older program taking over later
        # finds no entry of unconfirmed source it would deliver as the owner's
        write_json(ctl_file, ctl)
    ctl_before = json.dumps(ctl, sort_keys=True)
    marks_file = STATE / f"marks-{side}.json"
    marks = read_json(marks_file, {})
    marks_before = json.dumps(marks, sort_keys=True)
    activity = False
    errors = {}
    refused = None  # THE REFUSED WRITE: its notes, once this round has read them
    try:
        moved = {}
        try:
            moved = _carry_collected(sessions, ctl, marks) or {}  # THE FOLLOW: what this file keeps under an earlier id
        except Exception:
            pass  # the round itself goes on
        refused = _refused_notes(cursors, sessions, channels, moved)
        _flush_notices(token, ctl)
        if "cmd" not in ctl:
            _read_relays(side, cfg)
            _bootstrap_control(token, cfg, channels, ctl)
        batches, horizon, held, gone, unasked = {}, None, False, set(), set()
        for ch in sorted(channels):
            # a thread first seen now is only given the place to start from: Discord is not asked
            # about it this round (_fetch_channel), so this round has not read it
            first = not cursors.get(ch) and ch != cfg["main"] and bool(last_poll)
            try:
                msgs, more = _fetch_channel(token, cfg, ch, cursors, last_poll)
            except RateLimited:
                raise
            except Exception as exc:  # one bad channel must not stop the others or lose positions
                errors[ch] = str(getattr(exc, "code", None) or str(exc)[:60])
                held |= not _gone(exc)
                if _not_there(exc):  # Discord says it does not exist; one it refuses us (403) is not gone: unread
                    gone.add(ch)
                continue
            batches[ch] = msgs
            if first:
                unasked.add(ch)
            if more and msgs:  # more is waiting there: go no further than its last message this time
                horizon = min(horizon or int(msgs[-1]["id"]), int(msgs[-1]["id"]))
        waits = False
        if held:
            # A channel that cannot be read just now may hold a !停 that came before what the others
            # have: deliver nothing until it reads again. After 5 minutes of that, go on without it.
            waits = time.time() - float(cursors.setdefault("__held_since", time.time())) < 300
        else:
            cursors.pop("__held_since", None)
        # THE ROUND'S REPORT, for setup: which channels this round asked Discord about and read (one
        # read with nothing new in it is read; a thread first seen now is not: it was only given its
        # place to start from), which it could not read (one closed to the Bot as well: the round
        # does not wait for it, and nothing of it is collected), which Discord says are gone, and
        # "held" when this round hands out nothing of what it read (it waits, as above, for a
        # channel of any conversation or of none; `__held_since` alone does not say so: it stays
        # while a round that has waited long enough goes on without that channel).
        # THE TAKE-OVER'S MARK: the round is whole when it hands out what it read and that is all
        # this side's conversations follow now (the main channel, their threads but for those gone).
        read_now, need = set(batches) - unasked, {cfg["main"]}.union(*subs.values())
        _note_round(side, whole=sure and not waits and cfg["main"] in read_now and need <= read_now | gone,
                    read=sorted(read_now), failed=sorted(set(errors) - gone), gone=sorted(gone),
                    **({"held": True} if waits else {}))
        if waits:
            return False
        # Judged with the relay Bots as they are now, not as at the round's start: one taken out
        # while this round fetched no longer counts (and setup learns this round read it).
        _read_relays(side, cfg)
        # All channels in the order things were really said, so a !停 holds back whatever came after
        # it in any thread, and catching up after a break replays stop / continue faithfully.
        events = sorted(((int(m["id"]), ch, _as_owner(m, cfg)) for ch, msgs in batches.items() for m in msgs),
                        key=lambda e: e[0])
        humans = _humans(cfg)
        newest = max((mid for mid, ch, m in events if m is not None and (horizon is None or mid <= horizon)
                      and str(m.get("author", {}).get("id")) in humans and _command(m.get("content")) in CONTROL),
                     default=0)
        # Kept before this round began: handled through the queue only. (If we died between
        # writing the pause state and the positions, the same message comes round again here.)
        was_kept = _kept_ids(ctl)
        # A conversation is never handed what was said before it registered (R1). While a side has no
        # conversation its rounds are skipped and the positions stay, so the first one to register
        # afterwards used to get the whole gap: each message with its ⏳, counted in its budget, and
        # unread alerts after. Each message is judged with the conversations registered by then (the
        # entry's `joined` against the message's own time, from its id), as if the others were not
        # there yet. An entry that does not say when it registered (an older build's) is judged as
        # before. `joined` is this computer's clock and the id is Discord's: a minute is allowed for
        # ours running ahead, so a message written right after the registration is never lost to it.
        # The kept messages are handed out by the same rule (_retry_unresolved): one may be kept for
        # two days, and whoever registered meanwhile is no more its addressee than of any other.
        from datetime import datetime
        since = {}
        for s in sessions:
            for form in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S"):  # as written; without a zone: local time
                try:
                    since[s["session"]] = datetime.strptime(s.get("joined"), form).timestamp() - 60.0
                    break
                except (TypeError, ValueError, OverflowError, OSError):
                    continue
        activity |= _retry_unresolved(token, side, cfg, ctl, own_bot, allow, sessions, subs, marks,
                                      clocks=refused["since"], since=since)
        for mid, ch, m in events:
            if horizon is not None and mid > horizon:
                break
            if m is not None and str(m["id"]) in was_kept:
                m = None
            if m is not None:  # None: a system notice, or a slash command answer we have no reason to trust
                note = refused["at"].get(ch) or {}
                book = {"given": note["given"] if note.get("id") == str(mid) else [], "since": refused["since"],
                        "inbox": None}
                switch = {k: ctl[k] for k in ("cmd", "stop") if k in ctl}
                try:
                    there = [s for s in sessions if _msg_time(mid) >= since.get(s["session"], 0)]
                    activity |= _handle_message(token, side, cfg, ch, m, own_bot, allow, there, subs, ctl,
                                                newest, marks, book=book)
                    refused["since"].pop(ch, None)
                except RateLimited:
                    raise  # its position has not moved: this message again next round
                except Unresolved:
                    # Who it is for cannot be told just now. It is kept and tried again every
                    # round; everything said after it, the owner's stop included, goes on as usual.
                    _keep_unresolved(ctl, ch, m, str(m.get("author", {}).get("id")) in humans)
                    errors["roles"] = "role list unreadable"
                except OSError as exc:
                    # THE REFUSED WRITE: a file would not be written. The clock is the inbox's (the
                    # channel's when the error names no inbox), from its first refusal on.
                    now, who = time.time(), book["inbox"] or ch
                    first = refused["since"][who] = min(float(refused["since"].get(who, now)), now)
                    said = str(getattr(exc, "code", None) or str(exc)[:60])
                    if now - first <= REFUSED_FOR:
                        # This message again next round: the owner's switch as it was before it, the
                        # position where it is, what was written for it so far noted. And it is as
                        # far as this round goes, in every channel: were the other channels to go
                        # on, what was said after it there would be handled ahead of it (a thread's
                        # message waking its conversation after a !停 that waits here; a newer !停
                        # applied before the !繼續 it followed). Every position stays before what
                        # was said after it, and the next round has all of it in the order it was
                        # said.
                        for k in ("cmd", "stop"):
                            ctl.pop(k, None)
                        ctl.update(switch)
                        refused["at"][ch] = {"id": str(mid), "given": book["given"]}
                        errors[ch] = f"waits: {said}"[:80]
                        horizon = mid - 1
                        break
                    errors[ch] = said  # refused for too long: given up, as every such message was before
                except Exception as exc:
                    errors[ch] = str(getattr(exc, "code", None) or str(exc)[:60])
            refused["at"].pop(ch, None)
            cursors[ch] = str(mid)  # only once it has been handled (or kept)
        # The owner may already have sent a stop. Finish reading control commands first.
        if sure and horizon is None and not held and not unasked and not (set(errors) - gone):
            _lift_automatic_pauses(cfg, sessions, ctl)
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
        if refused is not None:  # THE REFUSED WRITE: its notes go with the positions
            if refused["since"] or refused["at"]:
                cursors["__refused"] = refused
            else:
                cursors.pop("__refused", None)
        write_json(cursor_file, cursors)
        if errors:
            write_json(STATE / f"poll-error-{side}.json", {"t": time.time(), "channels": errors})
    if activity:
        write_json(STATE / f"activity-{side}.json", {"t": time.time()})
    return activity


def _drop_threads(ids):
    """Take these threads off every entry's list (THE REGISTRY, CHANGED): {thread: the tags that
    followed it}. None, with nothing changed, when the registry lock does not come, or the registry
    cannot be read or written now: this also runs in the collector's round, which a busy or
    unreadable registry must not stop (it used to: the lock's own message, or an empty registry
    written back)."""
    lock = _registry_lock_soon(5.0)
    if lock is None:
        return None
    with lock:
        try:
            data = registry_now()
            if not isinstance(data.get("sessions"), list):
                return None
            who = {}
            for e in data["sessions"]:
                left = [t for t in e.get("threads") or [] if t not in ids]
                for t in set(e.get("threads") or []) & ids:
                    who.setdefault(t, []).append(e["label"])
                e["threads"] = left
            _save_soon(data)
        except OSError:
            return None
    return who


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
    who = _drop_threads(ids)
    if who is None:  # nothing changed, nothing said: the next check finds them again
        if force:
            sys.exit("名冊現在讀不到或正在被別的對話更新，這次沒有改動任何東西。請稍後再跑一次 sync。")
        return []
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


def _not_there(exc):
    """Discord answered that the message, or its channel, does not exist (JSON error codes 10008
    Unknown Message, 10003 Unknown Channel). Anything else is "cannot read it just now": 50001
    Missing Access, 50013 Missing Permissions, another 403, a 5xx, a network error, a rate limit."""
    found = re.search(r'"code"\s*:\s*(\d+)', str(exc))
    return bool(found) and found.group(1) in ("10003", "10008")


def _bootstrap_control(token, cfg, channels, ctl):
    """First run of this side on this computer: a !停 JJ gave earlier must hold here as well, so
    look back once (the last 100 messages of each channel) for his newest switch."""
    humans = _humans(cfg)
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
    if (who in _humans(cfg)
            and str(m.get("author", {}).get("id")) in {str(b) for b in (cfg.get("relay_bots") or [])}):
        return {**m, "type": 0, "author": {"id": who, "username": user.get("username") or "JJ"}, "_raw": m}
    return None


def _read_relays(side, cfg):
    """The relay Bots (config "relay_bots") read afresh into `cfg`, right before messages are judged
    with them, and written down for setup as the one collecting: when they were read (taken before
    the files are read) and which they were. Setup says 「已撤回」 only once each collector reports a
    read made after the take-out was written; rounds of one collector run one after another."""
    t = time.time()
    cfg["relay_bots"] = [str(x) for x in (config().get("relay_bots") or [])]
    _note_relays(side, t, cfg["relay_bots"])
    return cfg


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


ROSTER_HOLD = 120  # how long the owner's message may wait for a roster that may come back (seconds)


def _not_a_name(token):
    """A leading @ token that is never a conversation's name: 「全部」, everyone / here (also typed
    full-width), or one that starts with the owner's own name (「@JJ幫我記」)."""
    f = _fold(token)
    return token == ALL or f in ("everyone", "here", _fold(ALL)) or f.startswith("jj")


def _view_for_typed(token, m, recipients, local, late=None):
    """THE ROSTER VIEW to read the owner's typed @ form `m` with (`local`: this computer's names).
    The cached one, unless a token is this computer's name only by its start or by _fold (a longer
    or exact name may live on another computer) or is no name here or in the view: then a view
    read after the message was said is needed, read now if the cached one is older. When it cannot
    be read, THE LAST VIEW that was read, however old (a round uses none older than 20 minutes):
    the message is decided with its names and the local ones, the longest, so a local name is not
    woken for a longer name that view lists on another computer; with the local names alone (None)
    only when no view was ever read. An old view proves no absence: _say_no_such_name answers
    nothing from it. Before that, when a local name would be woken on a guess and the read may
    still succeed (network, 429, 5xx): Unresolved, the message kept and tried again, for at most
    ROSTER_HOLD seconds from when it was first kept (`late`), never as long as the 5-minute notice.
    A name in the same message that is exact waits with it. A token that is a local name exactly,
    alone, needs no roster."""
    last = None
    try:
        view = roster_view()
        toks = [r for r in recipients if not _not_a_name(r)]
        guess = any(_typed_target(r, local)[1] in ("prefix", "folded") for r in toks)
        names = local | set((view or {}).get("names") or {})
        missing = any(not _typed_target(r, names)[0] for r in toks)
        said = _msg_time(m["id"])
        if not (guess or missing) or (view is not None and view["t"] >= said):
            return view
        view = roster_view(token, refresh_after=0) if token else None
        if view is not None and (view.get("fresh") or view["t"] >= said):
            return view
        last = roster_view(usable=math.inf)  # no token: the file as it is, nothing asked
        held = time.time() - float(late.get("t") or 0) if late else 0.0
        hold = guess and _roster_failure() != "stuck" and held < ROSTER_HOLD
    except Exception:
        return last  # whatever goes wrong here: decided with the names there are, never lost
    if hold:
        raise Unresolved()
    return last


def _answers_here(cfg, side, view):
    """Of all computers, the one that answers the owner about his @ names: among the roster notes
    written in the last 40 minutes, the first by computer name, then side. Every computer reads the
    same roster, so exactly one answers; none when no note is that recent."""
    now = time.time()
    seen = sorted((str(mach), str(sd)) for mach, sd, t in (view or {}).get("seen") or [] if now - float(t) <= 2400)
    return bool(seen) and seen[0] == (str(cfg.get("machine", "本機")), side)


def _say_no_such_name(token, side, cfg, ch, m, recipients, local, view, ctl):
    """The owner's typed @ form names nobody: tell him once, in that thread. A token that matches no
    name here or in THE ROSTER VIEW (read after the message was said): 「名冊上沒有」 with the closest
    one or two names; one that matches names of more than one conversation alike (registered before
    names were told apart by _fold): which ones, and that nobody was woken. Nothing for what
    _not_a_name rejects; nothing when the view is not that recent; never 「名冊上沒有」 from an
    incomplete view (a cut note may hold the name). Answered by one computer (_answers_here) and on
    it by one side (_claim), and only for a message under 10 minutes old: a computer that answers
    first by name but was away catches up later, after another one has answered."""
    if view is None or _msg_time(m["id"]) < time.time() - 600:
        return
    if not (view.get("fresh") or float(view["t"]) >= _msg_time(m["id"])):
        return
    names = local | set(view["names"])
    whose = {n: ("roster", e.get("owner"), e.get("label")) for n, e in view["names"].items()}
    for e in load()["sessions"]:
        for x in [e.get("label"), *(e.get("aliases") or [])]:
            if x:
                whose[x] = ("here", e.get("side"), e.get("session"))
    folded = {}
    for n in sorted(names):
        folded.setdefault(_fold(n), n)
    lines = []
    for r in dict.fromkeys(recipients):
        if _not_a_name(r):
            continue
        hits, _ = _typed_target(r, names)
        if not hits and view.get("incomplete"):
            continue
        if not hits:
            near = [folded[f] for f in difflib.get_close_matches(_fold(r), list(folded), n=2, cutoff=0.6)]
            lines.append(f"名冊上沒有「{r}」這個名牌。" + (f"最接近的是 {'、'.join('@' + n for n in near)}。" if near else ""))
        elif len({whose.get(h, h) for h in hits}) > 1:
            lines.append(f"「{r}」對得上不只一個名牌：{'、'.join('@' + h for h in sorted(hits))}，"
                         "所以這次沒有叫醒任何人；請照名冊打出完整、大小寫一致的名牌。")
    if not lines or not _answers_here(cfg, side, view):
        return
    key = f"noname-{m['id']}"
    if not _claim(key):
        return
    body = {"content": (f"[{cfg.get('machine', '本機')}-系統]→[JJ]：" + "\n".join(lines))[:1990],
            "allowed_mentions": {"parse": []}}
    try:
        api(token, "POST", f"/channels/{ch}/messages", body)
    except Exception:
        if ctl is None:
            _unclaim(key)
            return
        _keep_notice(ctl, ch, body)  # ours to answer: sent on the next poll


def _say_nobody_joined(token, cfg, ch, m, ctl):
    """The owner picked this side's bot in a channel or thread no conversation of this side joined:
    nobody was woken, so tell him once, there. Once per message across restarts and both waiters
    (_claim, as for his query commands), and not for a message older than an hour (a computer that
    was off does not answer a backlog). With the usual system header, so no collector reads the
    answer as an AI's message for whoever joined."""
    if _msg_time(m["id"]) < time.time() - 3600:
        return
    key = f"botnone-{m['id']}"
    if not _claim(key):
        return
    body = {"content": f"[{cfg.get('machine', '本機')}-系統]→[JJ]：這個串沒有對話加入，所以沒有叫醒任何對話。"
                       "要叫誰請打 @名牌，或請那個對話加入這個串。", "allowed_mentions": {"parse": []}}
    try:
        api(token, "POST", f"/channels/{ch}/messages", body)
    except Exception:
        if ctl is None:
            _unclaim(key)
            return
        _keep_notice(ctl, ch, body)  # ours to answer: sent on the next poll


def _only_a_start(recipients, known):
    """THE START OF A NAME, for the owner's typed @ form under an INCOMPLETE roster view (some
    computer's note says conversations do not fit, or was cut): the tokens that are a conversation
    of this computer only by their start (the token is longer than the name), with no exact,
    equal after _fold or longer name among `known` -> {token: [that name, its registry entry]}.
    Such a token may be a longer name in the part of a note this computer cannot see ("@Codex-研究統籌"
    when only Codex-研究 is known), so the caller reads it as a name that is not ours: nobody here
    is woken by it, and the owner is told (_say_only_a_start). With a complete view a name followed
    directly by text is read as before."""
    out, entries = {}, None
    for r in dict.fromkeys(recipients):
        hits, how = (set(), "") if _not_a_name(r) else _typed_target(r, known)
        if how != "prefix":
            continue
        entries = load()["sessions"] if entries is None else entries
        e = next((e for e in entries if isinstance(e, dict) and e.get("label")
                  and hits <= {e["label"], *(e.get("aliases") or ())}), None)
        if e:
            out[r] = [sorted(hits)[0], e]
    return out


def _say_only_a_start(token, cfg, ch, m, starts, known, ctl):
    """Tell the owner, once and where he wrote it, of each token THE START OF A NAME kept from
    waking a conversation of this computer, and how to call that conversation. It is true of this
    computer alone, so each computer answers for itself: once per message here (_claim: both sides
    read the message), and not for a message over 10 minutes old. Nothing about a conversation that
    another name in the same message does wake. An answer Discord will not take is kept for the
    next poll; who is woken never depends on it."""
    if not starts or _msg_time(m["id"]) < time.time() - 600:
        return
    main = str(cfg.get("main") or "")
    lines = [f"「{r}」只對到 @{name} 的開頭，分不出是不是叫它，所以這台沒有叫醒它。"
             f"要叫它請打「@{name} 」（名牌後面加一個空格）再接內容，或從 @ 選單選它的身分組。"
             for r, (name, e) in starts.items()
             if not wakes(m.get("content") or "", None, None, e["label"], str(ch) in channels_for(e, main),
                          e.get("aliases") or (), known, True)]
    key = f"start-{m['id']}"
    if not lines or not _claim(key):
        return
    body = {"content": (f"[{cfg.get('machine', '本機')}-系統]→[JJ]：這台讀到的名冊不完整（有對話列不下），"
                        + "\n".join(lines))[:1990], "allowed_mentions": {"parse": []}}
    try:
        api(token, "POST", f"/channels/{ch}/messages", body)
    except Exception:
        if ctl is None:
            _unclaim(key)
            return
        _keep_notice(ctl, ch, body)  # ours to answer: sent on the next poll


def _handle_message(token, side, cfg, ch, m, own_bot, allow, sessions, subs, ctl, newest=0, marks=None,
                    late=None, book=None):
    """Decide who one message wakes. Returns True if it counted as activity.
    Raises Unresolved when who it is for depends on a role and the role list will not read: the
    caller keeps the message and tries again (`late` is then what it kept about it). A message
    is never given to a conversation it may not be for. Raises OSError when an inbox would not be
    written: poll_once handles the message again, and `book` (its notes, see _give) keeps that from
    giving or counting anything twice (THE REFUSED WRITE)."""
    if m.get("type", 0) not in (0, 19):  # system notices (thread created, pins, joins)
        return False
    author = str(m.get("author", {}).get("id"))
    if allow and author not in allow:
        return False
    humans = _humans(cfg)
    content = m.get("content") or ""
    if author in humans and _command(content) in CONTROL:
        _control(token, cfg, ch, m, sessions, ctl, newest, book)
        return True
    try:
        if handle_command(token, ch, m, side, ctl):
            return True
    except Exception:
        return True
    is_owner = author in humans
    sender, recipients = parse_header(content)

    def direct(s):  # THE DIRECT NAME, of a message that is not the owner's: the names of `s` it wrote
        return [] if is_owner else _direct_names({s.get("label"), *(s.get("aliases") or ())}, recipients)
    if not is_owner:
        # Enforce subscription before resolving any kind of Agent address or recording a missed
        # message. THE DIRECT NAME (the owner's decision of 12-26: a conversation named and not woken
        # is woken; nothing else reaches one that has not joined, or his plain typing in a thread
        # would again wake every conversation that has nothing to do with it): an Agent's message
        # that names a conversation by its tag or an alias exactly as written reaches it in a
        # channel or thread it has not joined as well. 全部, a Bot or a role, a reply, the start of a
        # name and a message that names nobody reach only those that joined, as before.
        sessions = [s for s in sessions if ch in subs[s["session"]] or direct(s)]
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
        # A name-tag role addresses its conversation. A bot mention wakes only this side's
        # conversations that joined this channel or thread (the owner's decision of 12-17: every
        # conversation woken for a thread none of them joined ran a turn for nothing).
        via_bot = [s for s in sessions if ch in subs[s["session"]]] if own_bot in mentioned else []
        if not by_tag and not via_bot:
            if is_owner and not tagged and mentioned == {own_bot}:
                _say_nobody_joined(token, cfg, ch, m, ctl)  # the bot was all he named
            return True
        targets = by_tag + [s for s in via_bot if s not in by_tag]
        named = by_tag
    else:
        local = {x for e in load()["sessions"] for x in [e.get("label"), *(e.get("aliases") or [])] if x}
        typed = is_owner and sender is None and bool(recipients)  # his own @ form: longest name, folded
        view = _view_for_typed(token, m, recipients, local, late) if typed else None
        known = local | set((view or {}).get("names") or {})
        # THE START OF A NAME: such a token counts as a name that is not ours
        starts = _only_a_start(recipients, known) if typed and view and view.get("incomplete") else {}
        known |= set(starts)
        targets = [s for s in sessions
                   if wakes(content, author, own_bot, s["label"], ch in subs[s["session"]],
                            s.get("aliases") or (), known, typed)]
        named = [s for s in targets if recipients is not None
                 and _named({s["label"], *(s.get("aliases") or ())}, recipients, sender is None, known,
                            legacy=not is_owner)]
        if typed:
            try:  # a courtesy: whatever goes wrong in it never costs the message its delivery
                _say_no_such_name(token, side, cfg, ch, m, recipients, local, view, ctl)
            except Exception:
                pass
            try:  # the same: the decision above stands whether or not he can be told
                _say_only_a_start(token, cfg, ch, m, starts, known, ctl)
            except Exception:
                pass
    for s in targets:
        if sender and sender in {s.get("label"), *(s.get("aliases") or ())}:
            continue
        shown = read_json(STATE / "read" / f"{s['session']}.json", {}).get(ch)
        if isinstance(shown, list) and m["id"] in shown:
            _mark_seen(marks, ch, m["id"])
            continue  # `read` has already shown it this very message: no second wake, not counted
        if late is not None and _had_it(marks, ch, m["id"], s["session"]):
            continue  # kept, and given to this conversation since (an older program fetched it again)
        done = [s["session"], ch, str(m["id"]), False]
        if book is not None and done in book["given"]:
            continue  # THE REFUSED WRITE: an earlier try of this message was done with it; not counted again
        if not is_owner:
            held_then = late and (late.get("stopped") or s["session"] in (late.get("paused") or ()))
            if held_then and not ctl.get("stop") and s["session"] not in (ctl.get("paused") or {}):
                # Said while this conversation was stopped or paused, only now known to be for it,
                # and that is over: what it would have got then, a pointer to read it.
                _give(book, s["session"], {"channel": ch, "main": ch == cfg["main"], "id": m["id"],
                                           "from": "暫停期間的訊息", "tag": "", "n": 1, "ids": [m["id"]],
                                           **({"direct": {str(m["id"]): direct(s)}} if direct(s) else {})},
                      s.get("reg"))
                continue
            if not _allow_ai(token, cfg, ctl, s, ch, m, direct(s)):
                if book is not None:
                    book["given"].append(done)  # held for it (a stop, a pause): done with it too
                continue
        try:
            _give(book, s["session"], {"channel": ch, "main": ch == cfg["main"], "id": m["id"],
                                       "from": m.get("author", {}).get("username", "?"),
                                       "tag": sender or "", "human": is_owner,
                                       **({"direct": direct(s)} if direct(s) else {})}, s.get("reg"))
        except OSError:
            # Not woken after all: the wake _allow_ai has just counted for it is taken back, so a
            # message handled again does not use up its budget once a try.
            counted = (ctl.get("wakes") or {}).get(s["session"])
            if not is_owner and isinstance(counted, list) and _msg_time(m["id"]) in counted:
                counted.remove(_msg_time(m["id"]))
            raise
        _mark_queued(marks, ch, m["id"], s["session"], alert=is_owner or s in named)
    return True


def _kept_form(m):
    """What is kept of a message to be judged again later: the original as Discord gave it (a slash
    command's answer with its Bot author and the user who invoked it), never a judgement made of it."""
    raw = m.get("_raw") or m
    author = raw.get("author") or {}
    out = {"id": raw["id"], "type": raw.get("type", 0), "content": raw.get("content") or "",
           "author": {"id": str(author.get("id")), "username": author.get("username", "?")},
           "mention_roles": [str(r) for r in (raw.get("mention_roles") or [])]}
    meta = raw.get("interaction_metadata") or raw.get("interaction")
    if isinstance(meta, dict):
        user = meta.get("user") or {}
        out["interaction_metadata"] = {"user": {"id": str(user.get("id") or ""),
                                                "username": user.get("username") or ""}}
    return out


# The kept queue is in control-<side>.json, which older cores (1.9.10, 2.0.x) read and write back
# whole (a key they do not know stays as it was). Never change what a field there means:
# "unresolved" stays exactly as 1.9.10 keeps and reads it, the author already judged, delivered as it
# stands by whichever program collects; so only what no relay Bot judged goes there (an AI's own, the
# owner's typed). A slash command's answer kept as Discord gave it, and an older entry whose source
# is not known, go under KEPT, which no older core reads: they wait for a collector of this build.
# Data with a new meaning goes under a new key, never into an old one (tests/test_relay_round.py
# runs a 1.9.10 round over it).
KEPT = "kept_raw"


def _kept_ids(ctl):
    return {str(e["m"]["id"]) for key in ("unresolved", KEPT) for e in ctl.get(key) or []}


def _keep_unresolved(ctl, ch, m, owner):
    """Remember a message whose recipients depend on a role we cannot look up just now. Kept with
    what was stopped or paused when it was said, so that handling it late changes nothing about
    that. A relay Bot's answer is kept as the original (KEPT): whose it is gets judged again when it
    is handled. The owner's own are kept for the full two days however many there are; of an AI's
    only the newest 50."""
    if str(m["id"]) in _kept_ids(ctl):
        return
    entry = {"ch": ch, "t": time.time(), "owner": bool(owner), "stopped": bool(ctl.get("stop")),
             "paused": sorted(ctl.get("paused") or {})}
    if m.get("_raw") is not None:
        kept = ctl.setdefault(KEPT, [])
        entry["m"] = _kept_form(m)
    else:  # as 1.9.10 keeps it; "as_given": its author is the one Discord gave, nothing turned
        kept = ctl.setdefault("unresolved", [])
        author = m.get("author", {})
        entry.update(as_given=True, m={"id": m["id"], "type": 0, "content": m.get("content") or "",
                                       "author": {"id": str(author.get("id")),
                                                  "username": author.get("username", "?")},
                                       "mention_roles": [str(r) for r in (m.get("mention_roles") or [])]})
    kept.append(entry)
    for e in [e for e in kept if not e.get("owner")][:-50]:
        kept.remove(e)


def _take_over_kept(ctl, humans):
    """At the start of a round of this build: every "unresolved" entry with a human author this
    build did not keep itself (an older program kept it after turning a relay answer into the owner,
    or it is the owner's own: the entry cannot tell) moves to KEPT, to be read back from Discord
    before it counts; one kept as the original by 2.0.2 build 2 moves as it is; one already in KEPT
    (kept twice over a handover) is dropped from "unresolved", handled once. True when anything moved."""
    old, new = ctl.get("unresolved") or [], ctl.get(KEPT) or []
    have = {str(e["m"]["id"]): e for e in new}
    stay = []
    for e in old:
        mid = str(e["m"]["id"])
        if mid in have:
            have[mid]["told"] = bool(have[mid].get("told") or e.get("told"))
        elif _unsure(e, humans):
            moved = {k: v for k, v in e.items() if k != "raw"}
            moved["reread"] = not e.get("raw")
            new.append(moved)
            have[mid] = moved
        else:
            stay.append(e)
    if len(stay) == len(old):
        return False
    if stay:
        ctl["unresolved"] = stay
    else:
        ctl.pop("unresolved", None)
    ctl[KEPT] = new
    return True


def _unsure(e, humans):
    """An "unresolved" entry an older program would deliver as the owner's, of a source not known:
    kept as the original by 2.0.2 build 2, or a human author this build did not keep itself."""
    return bool(e.get("raw") or (str(e["m"].get("author", {}).get("id")) in humans and not e.get("as_given")))


def _unconfirmed(ctl, humans):
    return [e for e in ctl.get("unresolved") or [] if _unsure(e, humans)]


def settle_kept(side, move=True):
    """Setup, after relay Bots were taken out, for a side nobody collects for just now: what a round of
    this build does first (_take_over_kept), done in poller-<side>.lock itself (the lock every round
    writes control-<side>.json in), so an older program taking the lock later finds no entry of
    unconfirmed source to deliver as the owner's. "busy": someone holds the lock (its round report
    tells); "done": moved and written, or nothing to move. A control file that is not there is never
    made. With move False (only older collectors will read this queue): "unsure" when it holds such
    entries, nothing written. Raises when the file cannot be read or written."""
    check_format()
    path = STATE / f"control-{side}.json"
    if not path.exists():
        return "done"  # no queue (a removal deleted it, or this side never collected): nothing to make
    lock = try_lock(STATE / f"poller-{side}.lock")
    if lock is None:
        return "busy"
    try:
        try:
            ctl = json.loads(path.read_bytes().decode("utf-8-sig"))
        except FileNotFoundError:
            return "done"
        if not isinstance(ctl, dict):
            raise ValueError(f"control-{side}.json is not an object")
        humans = _humans(config())
        if not move:
            return "unsure" if _unconfirmed(ctl, humans) else "done"
        if _take_over_kept(ctl, humans):
            write_json(path, ctl)
        return "done"
    finally:
        lock.close()


def _retry_unresolved(token, side, cfg, ctl, own_bot, allow, sessions, subs, marks, clocks=None, since=None):
    """Try the kept messages again, in the order they were said. One that still cannot be told is
    never guessed to anyone: the owner hears about his own once (after UNRESOLVED_TELL seconds, in
    the thread it is in), and it stays for two days. `clocks`: the round's {conversation: when its
    inbox first refused} (THE REFUSED WRITE). `since`: the round's {conversation: when it registered}
    (poll_once): a kept message is judged with the conversations registered when it was written,
    as every other message is, so one that registered while it was kept gets no line, no mark, no
    count and no alert for it."""
    entries = sorted(((key, e) for key in ("unresolved", KEPT) for e in ctl.get(key) or []),
                     key=lambda ke: int(ke[1]["m"]["id"]))
    if not entries:
        return False
    humans = _humans(cfg)
    left, activity, now = {"unresolved": [], KEPT: []}, False, time.time()
    for key, e in entries:
        ch, age = e["ch"], now - float(e.get("t", 0))
        if age > 2 * 86400:
            continue
        try:
            m = _judge_kept(token, cfg, e) if key == KEPT else e["m"]
        except Exception:  # where it came from cannot be read just now: kept, tried again next round
            left[key].append(e)
            continue
        if m is None:
            continue  # not the owner's (a relay taken back since), or not there any more: let go
        book = {"given": [k for k in e.get("given") or [] if isinstance(k, list) and len(k) == 4],
                "since": clocks if clocks is not None else {}, "inbox": None}
        try:
            there = [s for s in sessions if _msg_time(m["id"]) >= (since or {}).get(s["session"], 0)]
            activity |= bool(_handle_message(token, side, cfg, ch, m, own_bot, allow, there, subs, ctl, 0,
                                             marks, late=e, book=book))
        except Unresolved:
            if age >= UNRESOLVED_TELL and not e.get("told") and m["author"]["id"] in humans:
                e["told"] = True
                when = time.strftime("%H:%M", time.localtime(_msg_time(m["id"])))
                # kept for a role (picked from the @ menu), or for a typed name only the roster tells
                _notice(token, cfg, ctl, ch, f"unresolved-{m['id']}",
                        f"{cfg.get('machine', '這台')} 讀不到伺服器的身分組名單，你 {when} 用 @ 選單點名的那一則，"
                        "還判斷不出是不是給這台的對話，所以還沒送出去。名單讀得到就會補送；"
                        "要馬上送到，請改用打字的 @名牌 重發。" if m.get("mention_roles") else
                        f"{cfg.get('machine', '這台')} 讀不到名冊串，你 {when} 打的 @名字 可能是別台更長的名牌，"
                        "還判斷不出是給誰，所以還沒送出去。名冊讀得到就會補送；"
                        "要馬上送到，請打完整的名牌，後面空一格再寫內容。")
            left[key].append(e)
        except OSError:
            # THE REFUSED WRITE: an inbox would not be written. Kept on with what was written for it
            # so far and tried again next round, while that inbox has not refused for REFUSED_FOR
            # seconds; after that let go, as before.
            who = book["inbox"] or ch
            first = book["since"][who] = min(float(book["since"].get(who, now)), now)
            if now - first <= REFUSED_FOR:
                e["given"] = book["given"]
                left[key].append(e)
        except Exception:
            pass  # cannot be handled at all: let go rather than kept for ever
    for key, kept in left.items():
        if kept:
            ctl[key] = kept
        else:
            ctl.pop(key, None)
    return activity


def _judge_kept(token, cfg, e):
    """A KEPT message as it counts now: its original judged again with this round's relay Bots (a
    relay answer kept before its Bot was taken back is no longer the owner's). One moved there from
    an older program's entry ("reread") is read back from Discord by its channel and id first.
    Raises when that read fails just now (kept for later); None when Discord says it does not exist
    (_not_there) or it no longer counts."""
    if e.get("reread"):
        try:
            got = api(token, "GET", f"/channels/{e['ch']}/messages/{e['m']['id']}")
        except Exception as exc:
            if not isinstance(exc, RateLimited) and _not_there(exc):
                return None
            raise
        e["m"] = _kept_form(got)  # read once: kept as the original from now on
        e.pop("reread", None)
    return _as_owner(e["m"], cfg)


def _control(token, cfg, ch, m, sessions, ctl, newest=0, book=None):
    """JJ's !停 / !繼續. The newest one wins, whichever order the two sides get to them in, and
    only the one in force once this has handled it is announced.
    When an inbox will not be written the OSError goes up, and poll_once, which then handles this
    message again, puts the switch back first (THE REFUSED WRITE): each pointer is handed out once
    (its slot goes as it is written), and so is the owner's line (`book`, see _give)."""
    text = _command(m.get("content"))
    if int(m["id"]) > int(ctl.get("cmd") or 0):
        ctl["cmd"], ctl["stop"] = m["id"], text == "!停"
        if text == "!繼續":
            paused, missed = ctl.get("paused") or {}, ctl.get("missed") or {}
            for s in sessions:
                sid = s["session"]
                def pointer(mch, info):
                    # the messages the pause kept, and which of them named it and by what (_pointer_ids)
                    ids, named = _pointer_ids(_held_ids(info), _pointer_names(info))
                    return {"channel": mch, "main": mch == cfg["main"], "from": "暫停期間的訊息", "tag": "",
                            "id": info["id"], "n": info.get("n", 1), "ids": ids, "resume_id": m["id"],
                            **({"reg": info["reg"]} if info.get("reg") else {}),
                            **({"direct": named} if named else {})}
                held = missed.get(sid) if isinstance(missed.get(sid), dict) else {}
                # THE INBOX GATE hands a pointer back to the same registration: whole while it still
                # follows the thread; of a thread it does not follow (it never joined, or has left
                # since), only the messages that named it itself by a name it still goes by (THE DIRECT
                # NAME). The pointer carries those names on, so the gate decides again, message by
                # message, when the conversation takes it: it may have left, or changed its tag, since.
                pointers = inbox_gate(sid, [pointer(mch, info) for mch, info in held.items()], {"sessions": sessions})
                # an earlier try of this message wrote its pointers and not yet the owner's line
                owed = book is not None and any(k[0] == sid and k[3] for k in book["given"])
                if sid not in paused and not pointers and not owed:
                    continue
                for p in pointers:
                    _give(book, sid, p, s.get("reg"))
                    if isinstance(missed.get(sid), dict):
                        missed[sid].pop(p["channel"], None)  # handed over: not once more by another try
                _give(book, sid, {"channel": ch, "main": ch == cfg["main"], "id": m["id"], "from": "JJ", "tag": "",
                                  "human": True}, s.get("reg"))
            ctl["paused"], ctl["missed"], ctl["wakes"], ctl["warned"] = {}, {}, {}, {}  # a fresh budget
    if int(m["id"]) < newest:
        return  # JJ has switched again since: only his newest switch is announced
    if int(ctl.get("cmd") or 0) != int(m["id"]):
        return  # a newer switch of his is in force (this one came round late): it changed nothing, it says nothing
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


def _notify_only(cfg):
    """A deliberate, computer-local opt-in. No change to other installations."""
    limits = cfg.get("limits")
    return isinstance(limits, dict) and limits.get("mode") == "notify"


def _lift_automatic_pauses(cfg, sessions, ctl):
    """Only the collector writes control state. Never undo an owner's !停 or invent a command.
    An opt-in after an automatic pause should not strand the first message over the limit.
    Retry a refused inbox on the next poll, keeping the undelivered channels in missed."""
    if ctl.get("stop") or not _notify_only(cfg) or not ctl.get("paused"):
        return
    for entry in sessions:
        sid = entry["session"]
        if sid not in ctl["paused"]:
            continue
        held = (ctl.get("missed") or {}).get(sid) or {}
        if not isinstance(held, dict):
            held = {}
        for ch, slot in list(held.items()):
            ids = _held_ids(slot) if isinstance(slot, dict) else []
            if not ids:  # a damaged file: a slot that stands for no message has nothing to hand over
                held.pop(ch, None)
                continue
            item = {"channel": ch, "main": ch == cfg["main"], "from": "暫停期間的訊息",
                    "tag": "", "id": ids[-1], "ids": ids, "n": len(ids),
                    "resume_id": ids[-1], "reg": slot.get("reg"), "direct": _pointer_names(slot)}
            try:
                for copy in inbox_gate(sid, [item], {"sessions": sessions}):
                    deliver(sid, copy, entry.get("reg"))
            except OSError:
                continue
            held.pop(ch, None)
        if not held:
            ctl["paused"].pop(sid, None)
            (ctl.get("missed") or {}).pop(sid, None)


def _allow_ai(token, cfg, ctl, s, ch, m, direct=()):
    """May this AI-written message wake conversation `s`? Each conversation has its own budget, so
    two AIs answering each other without end stop here instead of spending the quota. JJ's own
    messages never come through here. `direct`: the names of this conversation it wrote (THE DIRECT
    NAME); what is held of those is handed back by !繼續 in a thread it does not follow as well."""
    sid, mid = s["session"], m["id"]

    def missed():
        # Held for the registration it has now (THE INBOX GATE: !繼續 hands it to that one only). A
        # slot holding for an earlier registration of this conversation (it left and came back on
        # this thread) starts over: what it held is never handed to this one.
        reg = s.get("reg") or None
        held = ctl.setdefault("missed", {}).setdefault(sid, {})
        slot = held.get(ch)
        if not isinstance(slot, dict) or (slot.get("reg") or None) != reg:
            slot = held[ch] = {"id": mid, "n": 0, **({"reg": reg} if reg else {})}
        slot["id"], slot["n"] = mid, slot["n"] + 1
        # Which ones exactly (so reading them clears the pointer), every one of them, and which of
        # them name it itself and by what: all that is handed back once it no longer follows this
        # thread (_pointer_ids).
        slot["ids"], named = _pointer_ids([*_held_ids(slot), mid],
                                         {**_pointer_names(slot), **({str(mid): list(direct)} if direct else {})})
        slot.pop("direct", None)
        if named:
            slot["direct"] = named
        return False

    if ctl.get("stop") or sid in (ctl.get("paused") or {}):
        return missed()
    custom = cfg.get("limits")
    lim = {**LIMITS, **(custom if isinstance(custom, dict) else {})}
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
    if _notify_only(cfg):
        # Keep the three reminder lines, with an independent cooldown for each.
        # One notice at most for a message, even if several thresholds coincide.
        notes = ctl.setdefault("rate_reminders", {}).setdefault(sid, {})
        alerts = []
        for key, count, period, window in (
                ("per_30min", recent if fresh else 0, 1800, "30 分鐘"),
                ("day_warn", len(seen), 86400, "24 小時"),
                ("day_pause", len(seen), 86400, "24 小時")):
            if count > lim[key] and ts - notes.get(key, 0) >= period:
                notes[key] = ts
                alerts.append(f"{window}內 {count} 則（提醒門檻 {lim[key]} 則）")
        if alerts:
            _notice(token, cfg, ctl, ch, f"rate-{sid}-{mid}",
                    f"{machine} 的 @{s['label']} 收到 AI 訊息，{'、'.join(alerts)}。"
                    "目前只提醒，會繼續收件。如需暫停，請輸入 !停。")
        return True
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


# THE REGISTRY, NOT READ (build 112). A round that cannot read who is registered collects for nobody
# on this computer: nothing is lost (no position moves on), but all the owner sees is that no message
# is answered. He is told once, in the main channel, when it has gone on for REGISTRY_ALERT seconds.
# Kept under claims/, shared by both sides, so one of them tells him and only once a computer:
#   registry-unread   when it began (its text); its file time is the last round that could not read
#   registry-told     he was told; not again until a round has read the registry (_registry_read)
REGISTRY_ALERT = 300
REGISTRY_GAP = 180  # rounds farther apart than this are not one stretch (the computer slept, no one collected)


def _registry_read():
    """This round read the registry: what was noted of the rounds that could not is over."""
    for key in ("registry-unread", "registry-told"):
        if (STATE / "claims" / key).exists():
            _unclaim(key)


def _registry_unread(token, cfg, wrong=None):
    """THE REGISTRY, NOT READ, from a round that could not. `wrong`: the entries that are not one
    (_wrong_entries) where the file could be read; None where it could not. When Discord does not
    take it, the wait begins again: tried once more after as long, not in every round."""
    key, now = "registry-unread", time.time()
    note = STATE / "claims" / key
    try:
        since = float(note.read_bytes())
        going = since <= now and -1 <= now - note.stat().st_mtime <= REGISTRY_GAP
    except (OSError, ValueError):
        going = False
    if not going:
        _unclaim(key)
        _claim(key, str(int(now)))
    try:
        os.utime(note, (now, now))
    except OSError:
        pass
    if not going or now - since < REGISTRY_ALERT or not token or not _claim("registry-told"):
        return
    try:
        api(token, "POST", f"/channels/{cfg['main']}/messages", _to_owner(
            cfg, f"{cfg.get('machine', '這台')} 的名冊檔已經 {int((now - since) // 60)} 分鐘讀不出來"
                 f"（{_wrong_said(wrong)}），這台的對話先停止收信。訊息沒有丟，修好後會補收。"
                 "請先不要刪 `registry.json`，到 App 裡把這則貼給負責討論室的對話，請它修。"))
    except Exception as exc:
        _unclaim("registry-told")
        _unclaim(key)
        if isinstance(exc, RateLimited):
            raise


def _wrong_said(wrong):
    """What is wrong with the registry, for the owner. The tags come from a damaged file: only what
    can be printed of them."""
    if wrong is None:
        return "檔案打不開，或內容不完整"
    names = ["".join(ch for ch in x if ch.isprintable() and ch not in "`<>@").strip() for x in wrong]
    said = [f"「{x}」" for x in names if x] + [f"沒有名牌的 {names.count('')} 筆"] * ("" in names)
    return f"寫壞的登記是{'、'.join(said)}" if said else "檔案的內容不是名冊"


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
    # THE FOLLOW: a conversation that went on to a newer id while this round ran is not judged under
    # the old one, where nothing of it waits or works any more (the next round has it under the new)
    same = _same_conversation()
    labels = {s["session"]: s["label"] for s in sessions
              if (same.get(s["session"]) or [s["session"]])[0] == s["session"]}
    try:
        registry = registry_now()
    except OSError:
        registry = None  # cannot tell what is undeliverable now: judged as before
    given = {}  # conversation -> {(channel, id): what was queued for it or told to it}
    oldest = {}  # (conversation, channel) -> [its oldest unread message, when that was queued, how many]
    for mid, e in marks.items():
        for sid in list(e.get("alert") or []):
            if sid not in labels or sid not in (e.get("waiting") or []):
                continue
            if registry is not None:
                if sid not in given:
                    given[sid] = _given_items(sid)
                it = given[sid].get((str(e.get("ch")), str(mid)))
                if it is not None and it.get("human") is not True and not inbox_gate(sid, [it], registry):
                    # THE INBOX GATE would not give it to this conversation now: no alert for now.
                    # Nothing is changed here (it may join that thread again and be given it); its
                    # ⏳ comes off only when the gate really drops it at hand-over. The owner's own
                    # messages are alerted as before.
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


def _tool_command():
    """How to run this program as typed, (command, quoted): the Python that runs this hook (a PC may
    have no `python` but the one the plugin downloaded; pythonw prints nothing, so its python.exe)
    and this file, with forward slashes, which Git Bash and PowerShell both take. A path with a
    space is quoted: Git Bash runs that as it stands, PowerShell needs `& ` before it."""
    exe = Path(sys.executable or "python")
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").is_file():
        exe = exe.with_name("python.exe")
    paths = [exe.as_posix() if sys.executable else "python", Path(__file__).as_posix()]
    if any(" " in p for p in paths):
        return " ".join(f'"{p}"' for p in paths), True
    return " ".join(paths), False


def summary(items, busy=False):
    tool, quoted = _tool_command()
    how = (f"讀：`{tool} read --thread <上面的編號>`；回覆：`{tool} send \"內容\" --to <名牌> --thread <編號>`。"
           + ("（在 PowerShell 裡要在最前面加 `& `。）" if quoted else "")
           + "Discord 上的人看不到這個對話，要讓對方知道的都要送出去。")
    if busy:  # given between two steps of a turn that is still running
        return ("[Discord 收件] 你工作到一半，收到給你的訊息：" + _notice_parts(items) + "。"
                "擁有者本人的：現在就讀，照他的話調整手上的工作。AI 的：先記著，手上這一段做完再讀，不用為它中斷；"
                "到回合結束還沒讀會再提醒一次。" + how)
    return ("[Discord 喚醒] 有給你的新訊息：" + _notice_parts(items) + "。" + how +
            "只是收到、沒有新內容就不用回，直接結束本輪。\n")


def cmd_wait(args):
    event = read_event()
    if event.get("agent_id"):
        # A helper working inside the conversation: its event never moves a registration (THE FOLLOW)
        # and the mail is not for it, as in cmd_check. No hook sends one here today: a guard.
        return 0
    side = args.side or "claude"
    sid = str(event.get("session_id") or os.environ.get("CLAUDE_CODE_SESSION_ID") or "")
    if not sid or not _follow(side, sid):  # THE FOLLOW: its entry comes along when its id has changed
        return 0  # not in the roster: never waits
    token = uuid.uuid4().hex
    owner = STATE / "waiters" / f"{sid}.json"
    started = time.time()
    # Which program it runs: a waiter started before the shared programs were replaced runs the old
    # ones to its end, and setup asks for a new one when it needs what the new ones write.
    write_json(owner, {"token": token, "pid": os.getpid(), "started": started, "files": _running_files(),
                       "core": loaded_core()})
    host = Host()
    lock, next_try, next_poll, next_remind, next_look = None, 0.0, 0.0, 0.0, time.time() + 10
    deadline = time.time() + args.lifetime
    remind = getattr(args, "remind", side == "claude")  # Codex keeps its own record of what it was told
    try:
        while time.time() < deadline:
          try:
            # THE FOLLOW: once the conversation went on to a newer id its note is carried there, so
            # the waiter of the old id ends here (looked at on the registry too, should the note be held)
            if read_json(owner, {}).get("token") != token or not host.alive():
                return 0
            if time.time() >= next_look:
                next_look = time.time() + 10
                if _followed_from(sid, load()) is not None:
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
                try:
                    _note_woke(sid, items, started)
                except (OSError, ValueError, TypeError):
                    pass  # only a record: the wake itself goes on
                sys.stderr.write(summary(items) + _followed_line(side, sid))
                return WAKE
            now = time.time()
            if now >= next_try:
                next_try = now + 5
                if receiver_alive(side):  # the always-on collector fills the inboxes: only watch ours
                    if lock is not None:
                        _let_go(side, lock)
                        lock = None
                elif lock is None:
                    lock = try_lock(STATE / f"poller-{side}.lock")
                    if lock is not None:
                        _note_poller(side)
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
            _let_go(side, lock)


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


PLUGIN_CHECK_EVERY = 600.0
_STARTED = time.time()  # when this program started


def side_removed(side):
    """Plugins only: this side was taken off this computer (plugin_life.py uninstall writes the note
    last) after this program started. Looked at on every round, so an always-on program ends within
    seconds, not at its next plugin check; one started later is not touched by an old note."""
    note = read_json(STATE / f"removed-{side}.json", {})
    try:
        return isinstance(note, dict) and float(note.get("when") or 0) > _STARTED
    except (TypeError, ValueError):
        return False


def plugin_check(side, say=None):
    """Plugins only. The always-on programs ask plugin_life.py, which the plugins put next to this
    file, whether this side's plugin is still in its app: "run" goes on; "stop" (turned off) and
    "removed" (seen gone twice, ten minutes apart) end the program, and for "removed" a cleaner is
    started first, which waits for it to end. Whatever cannot be told goes on."""
    life = ROOT / "plugin_life.py"
    if not life.is_file():
        return "run"
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("ai_room_plugin_life", life)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        verdict = mod.resident_check(side)
        if verdict == "removed":
            mod.start_cleanup(side, os.getpid())
        return verdict if verdict in ("stop", "removed") else "run"
    except Exception as exc:
        if say is not None:
            say(f"plugin check for {side}: {type(exc).__name__}: {str(exc)[:120]}")
        return "run"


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
    next_check = 0.0
    try:
        while not (stop is not None and stop.is_set()):
            try:
                if side_removed(side):
                    say(f"{side} was taken off this computer: this program ends")
                    os._exit(0)
                if time.time() >= next_check:  # also while standing by: the whole program ends
                    next_check = time.time() + PLUGIN_CHECK_EVERY
                    verdict = plugin_check(side, say)
                    if verdict != "run":
                        say(f"{side} plugin {'turned off' if verdict == 'stop' else 'removed from its app'}: "
                            "this program ends")
                        os._exit(0)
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
                    _note_poller(side, say)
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
        if lock is not None:
            _let_go(side, lock)
        if alive is not None:
            alive.close()


def _running_files():
    """{name: sha256} of the program files this process was started with (this one and the one it
    was started as), read now: soon after the start, so what it runs. Empty when they cannot be read."""
    files = {}
    for path in {Path(__file__).resolve(), Path(sys.argv[0]).resolve()}:
        try:
            if path.suffix == ".py" and path.is_file():
                with open(path, "rb") as f:
                    files[path.name] = hashlib.sha256(f.read()).hexdigest()
        except OSError:
            continue
    return files


def loaded_core():
    """The core this process loaded: its version and build as they were when it started (the file
    may have been replaced since; what runs stays what was read)."""
    return {"version": CORE_VERSION, "build": CORE_BUILD, "file": str(Path(__file__).resolve())}


def _note_poller(side, say=None):
    """Write down, as the one now holding poller-<side>.lock, which core this process runs: setup
    looks at it after a relay is taken back, to tell whether what collects still runs an older build."""
    try:
        was = read_json(STATE / f"poller-{side}.json", {})
        whole = was.get("whole") if isinstance(was, dict) and isinstance(was.get("whole"), dict) else None
        write_json(STATE / f"poller-{side}.json", {"pid": os.getpid(), "when": time.time(), "core": loaded_core(),
                                                  "files": _running_files(), "stamps": INBOX_STAMPS,
                                                  "round": None,  # THE ROUND'S REPORT: none read yet
                                                  # THE TAKE-OVER'S MARK stays, whoever collects next
                                                  **({"whole": whole} if whole else {})})
    except Exception as exc:
        if say is not None:
            say(f"collector for {side}: could not write which core it runs: {type(exc).__name__}")


def _note_relays(side, t, ids):
    """Add this round's relay read to poller-<side>.json, only while that report is this process's
    own (written when it took the lock, not let go since). One taken away (a removal deletes it) is
    not written again: setup then waits for this collector to end."""
    path = STATE / f"poller-{side}.json"
    try:
        note = read_json(path, {})
        if isinstance(note, dict) and note.get("pid") == os.getpid() and not note.get("released"):
            note["relay"] = {"t": t, "ids": sorted(set(ids))}
            write_json(path, note)
    except Exception:
        pass  # only a report for setup: the round goes on


def _note_round(side, whole=False, **read):
    """THE ROUND'S REPORT (build 94). The one holding poller-<side>.lock writes into its own report
    what the round it just made came to: {"t", "read": the channels it asked Discord about and read,
    "failed": those it could not read (refused ones too), "gone": those Discord says do not exist,
    "held": True when it handed out nothing of what it read (build 101: a channel could not be read
    just now, and the round waits for it up to five minutes)}, or {"t", "skipped": "none" (no conversation of this
    side is registered) | "token" (conversations are, and there is no token to read with) | "registry"
    (build 103: who is registered cannot be read this moment; with "wrong" (build 111) what is there
    is not a registry, and later rounds do not mend it: the tags of the entries that are not one,
    _wrong_entries)}. Setup's
    switch of Python waits for one made after a collector began, covering what this side's
    conversations need now, before it ends the other side's: the time of the last poll alone moves
    on after five minutes of nothing read, a round returns the same whether nothing was new or
    nothing could be read, and an error file may stay behind after the channels read again. Only
    while the report is this process's own (as _note_relays).

    THE TAKE-OVER'S MARK (build 102). "round" is the last round only, and the next one writes over
    it. Whether this side's always-on program has collected since it began is another matter, and
    setup's switch of Python has to know it after that program is gone as well (one it started that
    never collected is started again; one that collected and ended later is the owner's to start).
    So a `whole` round (it hands out what it read, and that is the main channel and every thread
    this side's conversations follow now, but for those gone; or no conversation is registered)
    made by the always-on program itself (receiver-<side>.json is this process's) is written beside
    it: "whole": {"t", "began": when that program began}. It stays through later rounds that are
    not whole, and through whoever holds the lock next (_note_poller). Who is registered is read
    for certain (_side_sessions): a registry that cannot be read this moment makes no round
    (skipped "registry") and no mark (build 103)."""
    path = STATE / f"poller-{side}.json"
    try:
        note = read_json(path, {})
        if isinstance(note, dict) and note.get("pid") == os.getpid() and not note.get("released"):
            now = time.time()
            note["round"] = dict(read, t=now)
            if whole:
                mine = read_json(STATE / f"receiver-{side}.json", {})
                if isinstance(mine, dict) and mine.get("pid") == os.getpid() and mine.get("started"):
                    note["whole"] = {"t": now, "began": mine["started"]}
            write_json(path, note)
    except Exception:
        pass  # only a report for setup: the round goes on


def _let_go(side, lock):
    """Let go of poller-<side>.lock, first marking this process's report as no longer the one
    collecting: a report left behind at a handover is never taken for the new holder's."""
    try:
        path = STATE / f"poller-{side}.json"
        note = read_json(path, {})
        if isinstance(note, dict) and note.get("pid") == os.getpid():
            note["released"] = time.time()
            write_json(path, note)
    except Exception:
        pass
    lock.close()


def _note_running(side, say=None):
    """Write down which program files this collector runs, and the Python that runs it. Replacing
    them (or pointing python.txt at another Python) does not change a program already running, so the
    installer compares these with the installed ones and says when it has to be started again."""
    try:  # only a note for the installer: nothing here may keep the collector from starting
        write_json(STATE / f"receiver-{side}.json", {"pid": os.getpid(), "started": time.time(),
                                                     "files": _running_files(), "core": loaded_core(),
                                                     "stamps": INBOX_STAMPS, "python": sys.executable})
    except Exception as exc:
        if say is not None:
            say(f"collector for {side}: could not write which files it runs: {type(exc).__name__}")


def collector_log(side):
    """Where a collector started on its own says what happened to it (it has no window). Once its
    side was taken off this computer (side_removed: the removal's last write) it only adds to a log
    that is still there: it never makes state/ or its log again, after the removal and the last tidy
    (plugin_life.py) took them. Seen once, for good: the last tidy takes the removal's note too."""
    removed = []

    def log(text):
        p = STATE / f"collector-{side}.log"
        line = time.strftime("%m-%d %H:%M:%S ") + text + "\n"
        if removed or side_removed(side):
            removed[:] = [True]
            try:  # no O_CREAT: a log or a folder that is gone stays gone
                fd = os.open(p, os.O_WRONLY | os.O_APPEND | getattr(os, "O_BINARY", 0))
            except OSError:
                fd = None
            if fd is not None:
                with open(fd, "a", encoding="utf-8") as f:
                    f.write(line)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            if p.exists() and p.stat().st_size > 200_000:
                p.replace(p.with_suffix(".log.1"))
            with open(p, "a", encoding="utf-8") as f:
                f.write(line)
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


def _presence_session(token, stop, activity, say, connect=Gateway, yield_to_helper=None):
    """One gateway connection that asks for no events (intents 0): the bot is shown online while
    it lasts, and nothing said in the server reaches this program."""
    gw = connect()
    try:
        gw.sock.settimeout(5 if yield_to_helper else 60)
        hello = gw.recv()
        if not isinstance(hello, dict) or hello.get("op") != 10:
            raise ConnectionError("gateway did not say hello")
        beat = hello["d"]["heartbeat_interval"] / 1000.0
        if yield_to_helper and yield_to_helper():
            return
        gw.send({"op": 2, "d": {
            "token": token, "intents": 0,
            "properties": {"os": "windows", "browser": "ai-room", "device": "ai-room"},
            "presence": {"status": "online", "afk": False, "since": None,
                         "activities": [{"name": activity, "type": 4, "state": activity}]}}})
        gw.sock.settimeout(5)
        seq, acked, next_beat = None, True, time.time() + beat * 0.5
        while not (stop is not None and stop.is_set()):
            if yield_to_helper and yield_to_helper():
                return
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


def _codex_gateway_reserved():
    """Read the current choice on every hand-off. Do not identify on an unreadable config."""
    cfg = read_json(CONFIG, None)
    return not isinstance(cfg, dict) or cfg.get("manage_roles") == "codex" or cfg.get("presence") is False


def _codex_presence(stop, activity, say):
    # The manager takes the same lock before opening its socket. Hold it through close(), including
    # the race between reading the setting and receiving HELLO. No interaction with the poller lock.
    if _codex_gateway_reserved() or not STATE.is_dir() or side_gone("codex"):
        return
    lock = try_lock(STATE / "gateway-codex.lock")
    if lock is not None:
        with lock:
            if not _codex_gateway_reserved():
                _presence_session(token_for("codex"), stop, activity, say, yield_to_helper=_codex_gateway_reserved)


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
            if side == "codex" and os.name == "nt":
                _codex_presence(stop, activity, say)
                # A normal return is a hand-off, not a failed connection. Watch for a move back.
                wait = 5.0
                if stop is not None:
                    stop.wait(wait)
                else:
                    time.sleep(wait)
                continue
            _presence_session(token_for(side), stop, activity, say)
        except Exception as exc:
            say(f"connection ended: {type(exc).__name__}: {str(exc)[:120]}")
        wait = 5.0 if time.time() - started > 300 else min(wait * 2, 300.0)
        if stop is not None:
            stop.wait(wait)
        else:
            time.sleep(wait)


def side_gone(side):
    """Plugins only: a removal of ours took this side off this computer (its note, not setup's
    restart) and the side is not here again: plugin_life.py's side_state, neither its plugin's
    install record nor a 1.9.x install. A collector started for it then (B1: once a move named the
    removed side) ends before it takes a lock or writes a log. Whatever cannot be told: not gone.
    Gone only when every record it is judged by was read whole and says so: the install record
    (strict: held or half written raises), the removal record, the 1.9.x installer's record, the
    registry and the app's settings file; any of them there but not readable now: not gone."""
    note = read_json(STATE / f"removed-{side}.json", {})
    life = ROOT / "plugin_life.py"
    if not (isinstance(note, dict) and note and note.get("restart") is not True and life.is_file()):
        return False
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("ai_room_plugin_life", life)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        rec = mod.record(strict=True)  # cannot be read whole now: raises, not gone
        if mod.mine_of(rec, side):
            return False
        mod.removal_record(side, live=False)  # cannot be read now: raises
        for path in (mod.LEGACY_RECORD, mod.ROOM / "registry.json"):
            mod.read_record(path)  # there but not whole JSON (an object): raises
        settings = mod.APP_HOME[side] / ("settings.json" if side == "claude" else "hooks.json")
        if os.path.lexists(settings):
            settings.read_bytes()  # held now: raises
        return mod.side_state(rec, side) not in ("installed", "legacy")
    except Exception:
        return False


def cmd_serve(args):
    side = args.side or "claude"
    if side_gone(side):
        return 0  # nothing of a removed side runs again: no lock, no log, no state/ made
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
    side = getattr(args, "side", None) or "claude"
    _follow(side, sid, patience=2.0)  # THE FOLLOW; this hook has little time
    items = take_inbox(sid) + _unread_notices(sid, REMIND_BUSY)
    moved = _followed_line(side, sid).strip()
    if not items and not moved:
        return 0
    if items:
        _note_notified(sid, items)
    said = "\n".join(x for x in (summary(items, busy=True) if items else "", moved) if x)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event.get("hook_event_name") or "PostToolUse",
                                             "additionalContext": said}}, ensure_ascii=False))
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
    p.add_argument("--peek", action="store_true", help="only look: nothing counts as read (for a helper, whose "
                   "reading would be taken for the main conversation's)")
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
    if getattr(args, "session", None) == "":
        # --session written with nothing after it (a script's variable that is empty) is not
        # "left out". Read as that, the command went on with the conversation it ran in: register
        # changed its tag and threads, join-room --new-thread made a thread, leave-room took its
        # entry off. Left out, that conversation is meant, as before; an id of blanks is for the
        # command to judge (_check_session), so one put on with a blank can still be taken off.
        sys.exit("--session 後面是空的（多半是腳本裡的變數沒有值）：請寫出對話編號；"
                 "要用目前這個對話，就不要加 --session。")
    a = args.action
    if a in ("register", "join", "part", "leave", "list"):
        return cmd_roster(args)
    return {"read": cmd_read, "send": cmd_send, "threads": cmd_threads, "new-thread": cmd_new_thread,
            "join-room": cmd_join_room, "leave-room": cmd_leave_room, "who": cmd_who, "sync": cmd_sync,
            "download": cmd_download, "react": cmd_react, "wait": cmd_wait, "roles": cmd_roles,
            "serve": cmd_serve, "check": cmd_check}[a](args)


if __name__ == "__main__":
    sys.exit(main())
