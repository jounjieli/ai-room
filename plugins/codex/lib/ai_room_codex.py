"""Windows Codex adapter for the shared Discord AI-room commands and roster."""

import argparse
from collections import Counter
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, install_opener

SHARED = Path(os.environ.get("AI_ROOM_HOME") or Path.home() / ".ai-room")
CONNECTOR = Path.home() / ".codex" / "mcp" / "discord"
sys.path.insert(0, str(SHARED))
import ai_room as room

SIDE = "codex"
MAX_FILE = 20 * 1024 * 1024
MAX_IDLE_SECONDS = 7 * 24 * 60 * 60
SNOWFLAKE = re.compile(r"[0-9]{17,20}")
SESSION = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
LABEL = re.compile(r"[\w.-]{1,40}")
CHANNEL_PATH = re.compile(r"/channels/([0-9]{17,20})")
MESSAGE_PATH = re.compile(r"/channels/([0-9]{17,20})/messages(?:/[0-9]{17,20}|\?[^/]*)?")
REACTION_PATH = re.compile(
    r"/channels/([0-9]{17,20})/messages/[0-9]{17,20}/reactions/(?:%E2%8F%B3|%F0%9F%91%80)/@me"
)
APP_PACKAGE = "OpenAI.Codex"
WAKE_LINK = "codex://threads/wake/{}"
QUEUED_REPLY = re.compile(r"Queued message [0-9a-f-]{36} for thread ")
TASK_EVENT = re.compile(rb'"type":"(task_started|task_complete|turn_aborted)"')
SETTLE_SECONDS = 120
# The same while the app's queue cannot be read: a lock on it passes, so "not known" is not taken for
# "not there" at once; nor for ever, or a queue this program cannot read at all would lose the notice.
# Queued again so once for the same mail ("blind"); after that only new mail, or an answer, goes on.
BLIND_SECONDS = 600
LOST_AFTER, LOST_EVERY = 15, 30  # THE LOST MARK: seconds since the turn ended; between looks at one log
LOOKED = {}  # conversation -> when its last turn was last looked up (time.monotonic)
HELD = {}  # conversation -> why it was not woken in the last round (said in the log once)
ACCEPTED = {}  # conversation -> what a notice codex.exe accepted told, until its idle mark says so
POWERSHELL = (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" /
              "v1.0" / "powershell.exe")

shared_config = room.config
discord_api = room.api


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_channel = {"key": None, "data": None, "fixed": None}
FIXED = ("guildId", "channelId", "expectedBotId")


def connector():
    """channel.json. The collector runs for days, and another computer joining adds its Bot to
    wakeAllowFrom here, so a changed file is read again and a new wakeAllowFrom takes effect at
    once. The server, the channel and this side's Bot are fixed for the life of the program: if
    they change it stops collecting and asks to be started again. Missing, unreadable or with a
    wakeAllowFrom that is not a list of Discord IDs, it stops collecting until the file is right
    again: a Bot taken off the list must not keep waking anyone."""
    path = CONNECTOR / "channel.json"
    raw = path.read_bytes()  # a few hundred bytes: compared whole, file times can be too coarse
    key = (str(path), raw)
    if key != _channel["key"]:
        data = json.loads(raw.decode("utf-8-sig"))
        allow = data.get("wakeAllowFrom") if isinstance(data, dict) else None
        if not isinstance(allow, list):
            raise ValueError("channel.json 的 wakeAllowFrom 要是一串 Discord 編號。")
        for item in allow:
            snowflake(str(item))
        fixed = (str(path), *(data.get(name) for name in FIXED))
        if _channel["fixed"] is None or _channel["fixed"][0] != str(path):
            # Pinned once all three are real IDs: until then config() refuses to run anyway, and
            # filling in a missing one must not ask for a restart.
            if all(isinstance(value, str) and SNOWFLAKE.fullmatch(value) for value in fixed[1:]):
                _channel["fixed"] = fixed
        elif fixed != _channel["fixed"]:
            raise ValueError("channel.json 的伺服器、頻道或 expectedBotId 改了，這個收件程式要重開才會用新的："
                             "先結束它，再用原本的捷徑啟動。改回原值就恢復。")
        _channel.update(key=key, data=data)
    return _channel["data"]


def _forget_channel():
    _channel.update(key=None, data=None, fixed=None)


connector.cache_clear = _forget_channel


def setup_entry(common):
    """This side's Bot as the plugins' setup keeps it: the Codex entry the core reads (sides.json,
    or the owner's own config.json entry when it wins), when it names a token file (setup's
    encrypted codex-bot.dpapi). None: the 1.9 way, channel.json and its encrypted credential under
    ~/.codex/mcp/discord, as before."""
    entry = (common.get("sides") or {}).get(SIDE)
    if isinstance(entry, dict) and isinstance(entry.get("token_file"), str) and entry["token_file"]:
        return entry
    return None


def setup_config(common, entry):
    """config() for a Codex side set up by the plugin's setup: the shared config.json as the core
    reads it (its allow already holds the Bots the setup of each side added, allow.json), this
    side's Bot and token file from its entry. An empty allow stays empty (the core lets everyone
    in then: adding this Bot to it would shut the others out)."""
    snowflake(common.get("guild"))
    snowflake(common.get("main"))
    if common.get("roster_thread"):
        snowflake(common["roster_thread"])
    try:
        bot_id = snowflake(str(entry.get("bot_id") or ""))
    except ValueError as exc:
        raise ValueError("共用設定裡 Codex 機器人的編號不對：回到設定的第 4 步再檢查一次。") from exc
    allow = [str(item) for item in common.get("allow") or []]
    return {
        **common,
        "sides": {**common.get("sides", {}), SIDE: {"bot_id": bot_id, "token_file": entry["token_file"]}},
        "allow": sorted({bot_id, *allow}) if allow else [],
    }


def config():
    # The wait process can live for days. Reload shared authorization on each access.
    common = shared_config()
    entry = setup_entry(common)
    if entry is not None:
        return setup_config(common, entry)
    target = connector()
    if (common.get("guild"), common.get("main")) != (target.get("guildId"), target.get("channelId")):
        raise ValueError("本機 Discord 設定與共用 AI 討論頻道不一致。")
    snowflake(common["guild"])
    snowflake(common["main"])
    if common.get("roster_thread"):
        snowflake(common["roster_thread"])
    try:
        bot_id = snowflake(target.get("expectedBotId"))
    except ValueError as exc:
        raise ValueError("請先在 Discord 連線設定 channel.json 填入有效的 expectedBotId。") from exc
    return {
        **common,
        "sides": {**common.get("sides", {}), SIDE: {"bot_id": bot_id}},
        "allow": sorted({bot_id, *(str(item) for item in target["wakeAllowFrom"]), *room.added_bots()}),
    }


TOKEN_SHAPE = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+){2}")


@lru_cache(maxsize=1)
def identity():
    mine = config()["sides"][SIDE]
    bot_id = mine["bot_id"]
    if mine.get("token_file"):  # set up by the plugin: the token setup's window kept, encrypted (DPAPI)
        token = room.read_token_file(mine["token_file"])
        if not TOKEN_SHAPE.fullmatch(token):
            raise ValueError("讀不到這台 Windows 上 Codex 機器人的加密金鑰（設定第 4 步存的）：回到設定再開一次金鑰視窗。")
        return checked_bot(token, bot_id)
    output = subprocess.run(
        [str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" /
             "WindowsPowerShell" / "v1.0" / "powershell.exe"),
         "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
         "RemoteSigned", "-File", str(CONNECTOR / "connect-discord.ps1"), "-ReadToken"],
        capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=15,
    )
    token = output.stdout.strip()
    if output.returncode or not re.fullmatch(rb"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+){2}", token):
        raise ValueError("無法讀取這台 Windows 上的 Discord Bot 加密憑證。")
    return checked_bot(token.decode('ascii'), bot_id)


def checked_bot(token, bot_id):
    """Discord says this token is this side's Bot: (token, the Bot)."""
    bot = discord_api(token, "GET", "/users/@me")
    if not bot.get("bot") or bot.get("id") != bot_id:
        raise ValueError("Discord Bot 身分與這台主機的設定不符。")
    return token, bot


def token_for(side):
    if side != SIDE:
        raise ValueError("此程式只使用 Codex 的 Bot。")
    return identity()[0]


def snowflake(value):
    if not isinstance(value, str) or not SNOWFLAKE.fullmatch(value):
        raise ValueError("Discord 編號格式不正確。")
    return value


def channel_details(token, channel):
    target = config()
    main = target["main"]
    guild = target["guild"]
    snowflake(channel)
    if channel != main:
        check_channel(token, main)
    details = discord_api(token, "GET", f"/channels/{channel}")
    if details.get("id") != channel or details.get("guild_id") != guild:
        raise ValueError("Discord 頻道與預設伺服器不符。")
    if channel == main:
        private = any(
            entry.get("id") == guild and entry.get("type") == 0 and int(entry.get("deny", 0)) & 1024
            for entry in details.get("permission_overwrites", [])
        )
        if details.get("type") != 0 or not private:
            raise ValueError("找不到設定中的私人 #ai-room。")
    elif details.get("parent_id") != main or details.get("type") not in (10, 11, 12):
        raise ValueError("只能使用 #ai-room 底下的討論串。")
    return details


@lru_cache(maxsize=256)
def check_channel(token, channel):
    channel_details(token, channel)


def scoped_api(token, method, path, body=None, files=None):
    message = MESSAGE_PATH.fullmatch(path)
    channel = CHANNEL_PATH.fullmatch(path)
    reaction = (
        REACTION_PATH.fullmatch(path)
        if method in ("PUT", "DELETE") and body is None and files is None else None
    )
    if message or reaction:
        check_channel(token, (message or reaction).group(1))
    elif method == "GET" and channel:
        return channel_details(token, channel.group(1))
    elif method == "POST" and path == f"/channels/{config()['main']}/threads":
        check_channel(token, config()["main"])
    else:
        guild_path = f"/guilds/{config()['guild']}"
        if method != "GET" or path not in (f"{guild_path}/threads/active", f"{guild_path}/roles"):
            raise ValueError("Discord API 路徑超出這個工具的使用範圍。")
    return discord_api(token, method, path, body, files)


def roles_by_helper(side, force=False):
    """The name-tag roles are the always-on helper's (ai_room_manager.py, when config.json names this
    side for it): it keeps them with the Bot the owner chose for it. This program keeps its own Bot to
    the room's messages, so its own rounds leave them alone."""
    return None


def bind_room():
    install_opener(build_opener(NoRedirect))
    room.config = config
    room.token_for = token_for
    room.check_channel = check_channel
    room.api = scoped_api
    room.sync_roles = roles_by_helper


def session_id(value):
    return value if isinstance(value, str) and SESSION.fullmatch(value) else ""


def label(value):
    if not LABEL.fullmatch(value):
        raise ValueError("名牌只能使用文字、數字、底線、連字號或點號，最多 40 字。")
    return value


def cli_command():
    cli = Path(__file__).resolve().as_posix()
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe" and python.with_name("python.exe").is_file():
        python = python.with_name("python.exe")  # the collector runs windowless; commands must print
    return f'& "{python.as_posix()}" -B "{cli}"'


def room_summary(items):
    new, missed = Counter(), Counter()
    for item in items:
        channel = item["channel"]
        if "n" in item:
            missed[channel] += item["n"]
        else:
            new[channel] += 1
    parts = []
    for channel in sorted(new.keys() | missed.keys()):
        counts = []
        if new[channel]:
            counts.append(f"{new[channel]} 則新訊息")
        if missed[channel]:
            counts.append(f"{missed[channel]} 則待補讀")
        parts.append(f"{channel} 有 " + "、".join(counts))
    if not parts:
        return ""
    command = cli_command()
    return (
        "[Discord 喚醒] " + "、".join(parts) + f"。請用 {command} read --thread <編號> 讀取。\n"
        "Discord 上的人看不到這個對話，要讓對方知道的都要送出去。只是收到就不用回。\n"
        f"回覆範例：{command} send \"內容\" --to \"名牌\" --thread <編號>"
    )


def registered_event(args):
    event = room.read_event()
    if event.get("agent_id"):
        return None  # a helper's step: it carries the id of the conversation that started the helper
    sid = session_id(event.get("session_id"))
    live_sid = os.environ.get("CODEX_THREAD_ID")
    if not sid or (args.bound_thread and sid != args.bound_thread) or (live_sid and sid != live_sid):
        return None
    if room.find(SIDE, sid) is None:
        return None
    return event


def cancellation(sid, turn):
    suffix = hashlib.sha256(turn.encode()).hexdigest()
    return room.STATE / "codex-interruptions" / sid / f"{suffix}.json"


def owner_path(sid):
    return room.STATE / "waiters" / f"{sid}.json"


def interrupt(args):
    event = registered_event(args)
    if not event or not event.get("turn_id"):
        return 0

    sid, turn = event["session_id"], str(event["turn_id"])

    def stop_waking():
        room.write_json(cancellation(sid, turn), {"turn_id": turn})
        forget(room.idle_path(sid))  # stopped by hand: not woken again until a turn of it ends

    # Taken in turn with the Stop hook, so a mark it is writing right now is not left behind.
    # This hook has little time: when the lock does not come at once, the collector drops a mark
    # left for a stopped turn anyway.
    lock = wake_lock(sid, tries=5)
    if lock is None:
        stop_waking()
    else:
        with lock:
            stop_waking()
    owner = owner_path(sid)
    lock = room.try_lock(owner.with_suffix(".lock"))
    if lock is not None:
        with lock:
            active = room.read_json(owner, {})
            if active.get("turn_id") == turn:
                room.write_json(owner, {**active, "token": os.urandom(16).hex(), "interrupted": True})
    return 0


def notice_position(item):
    channel = item["channel"]
    if "n" not in item:
        return channel, int(item["id"])
    resume_id = str(item.get("resume_id", ""))
    if SNOWFLAKE.fullmatch(resume_id):
        return f"resume:{channel}", int(resume_id)
    return f"legacy-resume:{channel}", int(item["id"])


def pending_items(sid, notified):
    try:
        lines = room.inbox_path(sid).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    rows = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        channel, message = str(item.get("channel", "")), str(item.get("id", ""))
        if not SNOWFLAKE.fullmatch(channel) or not SNOWFLAKE.fullmatch(message):
            continue
        if "n" in item and (type(item["n"]) is not int or item["n"] < 1):
            continue
        rows.append({**item, "channel": channel, "id": message})
    items = {}
    for normalized in room.inbox_gate(sid, rows):  # only what was queued for its registration now
        key, position = notice_position(normalized)
        if position > notified.get(key, 0):
            items[key, position] = normalized
    return list(items.values())


def check_context(items):
    owner, agent, missed = Counter(), Counter(), Counter()
    for item in items:
        channel = item["channel"]
        if "n" in item:
            missed[channel] += item["n"]
        elif item.get("human") is True:
            owner[channel] += 1
        else:
            agent[channel] += 1
    lines = ["[Discord 收件匣]"]
    for counts, source, when in (
        (owner, "擁有者訊息", "請現在讀取，核對身分後依任務調整。"),
        (agent, "AI 訊息", "手上這段工作完成後再讀取。"),
        (missed, "待補讀", "手上這段工作完成後再讀取。"),
    ):
        if counts:
            places = "、".join(f"{channel} 有 {count} 則" for channel, count in sorted(counts.items()))
            lines.append(f"{source}在 {places}。{when}")
    lines.append(f"請用 {cli_command()} read --thread <編號> 讀取。")
    return "\n".join(lines)


def check(args):
    event = registered_event(args)
    if not event or event.get("agent_id") or not event.get("turn_id"):
        return 0

    sid, turn = event["session_id"], str(event["turn_id"])
    if not room.inbox_path(sid).is_file():
        return 0

    # A finished step counts as activity even if this turn has already seen the inbox hint.
    busy = room.STATE / "busy" / sid
    try:
        busy.parent.mkdir(parents=True, exist_ok=True)
        busy.touch()
    except OSError:
        pass
    forget(room.idle_path(sid))  # working: mail now is told between steps, not by waking it
    adopt_window(sid, turn)

    marker = room.STATE / "codex-checks" / f"{sid}.json"
    lock = room.try_lock(marker.with_suffix(".lock"))
    if lock is None:
        return 0

    with lock:
        record = room.read_json(marker, {})
        seen = {tuple(pair) for pair in record["seen"]} if record.get("turn_id") == turn else set()
        # A Stop notification can resume the same turn. Its messages were already announced.
        window = room.read_json(room.STATE / "codex-windows" / f"{sid}.json", {})
        notified = window["notified"] if window.get("turn_id") == turn else {}
        items = [item for item in pending_items(sid, notified) if notice_position(item) not in seen]
        if not items:
            return 0
        context = check_context(items)
        seen.update(notice_position(item) for item in items)
        room.write_json(marker, {"turn_id": turn, "seen": sorted(seen)})

    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PostToolUse",
        "additionalContext": context,
    }}, ensure_ascii=True))
    return 0


def forget(path):
    try:
        path.unlink()
    except OSError:
        pass


def window_path(sid):
    return room.STATE / "codex-windows" / f"{sid}.json"


def wake_lock(sid, tries=50):
    """The Stop hook and the collector take turns on one conversation: a turn ending and mail
    arriving at the same moment must not both decide nothing needs doing."""
    path = room.STATE / "codex-wake" / f"{sid}.lock"
    for _ in range(tries):
        lock = room.try_lock(path)
        if lock is not None:
            return lock
        time.sleep(0.1)
    return None


def new_window(turn):
    return {"turn_id": turn, "expires": time.time() + MAX_IDLE_SECONDS, "notified": {}}


def adopt_window(sid, turn):
    """A wake leaves its record of what it said marked pending: the turn it started takes it over,
    so the end of that turn does not say the same mail again."""
    path = window_path(sid)
    if not room.read_json(path, {}).get("pending"):
        return
    lock = wake_lock(sid, tries=20)
    if lock is None:
        return
    with lock:
        window = room.read_json(path, {})
        if window.get("pending"):
            room.write_json(path, {**without(window, "after"), "turn_id": turn, "pending": False})


def ended_window(sid, turn):
    """The record of what was said, as the end of this turn takes it over: what a wake told stays
    said, what an earlier turn was told and left unread is said again. An attempt to queue whose
    result is unknown (unsettled) ends here: this turn says any mail left itself."""
    window = without(room.read_json(window_path(sid), {}), "queuing")
    if window.get("pending") or window.get("turn_id") != turn or not isinstance(window.get("notified"), dict):
        window = ({**without(window, "after"), "turn_id": turn, "pending": False} if window.get("pending")
                  and isinstance(window.get("notified"), dict) else new_window(turn))
    return window


def note_told(window, items):
    for item in items:
        key, position = notice_position(item)
        window["notified"][key] = max(position, window["notified"].get(key, 0))


def known_record(cache):
    known = room.read_json(cache, {})
    return known if isinstance(known, dict) else {}


def app_codex():
    """The Codex desktop app's own codex.exe, or None. Queuing uses the app's own copy: a separately
    installed CLI may be another version and write the shared queue database in a way this app does
    not expect. Which copy that is, the collector finds out (check_app); until then, the one inside
    the app's Microsoft Store package."""
    cache = room.STATE / "codex-app.json"
    known = room.read_json(cache, {}).get("exe")
    if known and Path(known).is_file():
        return known
    try:
        out = subprocess.run(
            [str(POWERSHELL), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
             f"(Get-AppxPackage -Name {APP_PACKAGE}).InstallLocation"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    for line in (out.stdout or "").splitlines():
        exe = Path(line.strip()) / "app" / "resources" / "codex.exe" if line.strip() else None
        if exe is not None and exe.is_file():
            room.write_json(cache, {**known_record(cache), "exe": str(exe)})
            return str(exe)
    return None


def app_wake():
    """Select the handoff, not whether a queue command can run this instant.

    The desktop may be busy, the collector restarting or the Store lookup temporarily
    empty. None of these should keep a desktop turn open. Only the collector decides
    whether it can actually queue a notice. Never run an executable named by hook env.
    """
    try:
        if config().get("codex_wake", True) is False:
            return False  # explicit legacy mode
    except (ValueError, OSError, KeyError, TypeError):
        return True  # wait() reports setup errors; never start a long wait on a bad read
    if (os.environ.get("CODEX_INTERNAL_ORIGINATOR_OVERRIDE") == "Codex Desktop"
            or os.environ.get("CODEX_APP_RUNTIME_CLI_PATH") or os.environ.get("CODEX_APP_TOOLS_PIPE_PATH")):
        return True
    # Some hook launchers do not forward the desktop environment. An earlier
    # discovery is enough for the handoff, even after a later negative probe.
    if known_record(room.STATE / "codex-app.json").get("exe"):
        return True
    return room.receiver_alive(SIDE) and app_codex() is not None


def app_runs(exe):
    """False only when the collector tried this codex.exe, and every other copy of the app's, and
    none could be run here. Until it has looked: True, as before."""
    known = room.read_json(room.STATE / "codex-app.json", {})
    return not (isinstance(known, dict) and known.get("exe") == str(exe) and known.get("runs") is False)


def app_candidates():
    """The same verified app copies as plugin setup and removal. Older shared cores know only the package."""
    if hasattr(room, "codex_app_candidates"):
        return room.codex_app_candidates()
    exe = app_codex()
    return [exe] if exe else []


_verified_app = None  # process-local proof from a successful discovery, never from the cache file


def _app_digest(exe):
    digest = hashlib.sha256()
    try:
        with open(exe, "rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        return digest.digest()
    except (OSError, ValueError):
        return None  # vanished file or unreadable package


def check_app(log=None, force=False):
    """The collector finds out which copy of the app's codex.exe it can run, and writes it down for
    queuing and for the Stop hooks. Looked at when the collector starts, every 10 minutes (the app
    may have been updated, or started, and moved to another copy), and after one did not start."""
    global _verified_app
    cache = room.STATE / "codex-app.json"
    known = room.read_json(cache, {})
    known = known if isinstance(known, dict) else {}
    # Fast recovery after a failed lookup, without probing on each message.
    interval = 60 if known.get("runs") is False else 600
    if not force and time.time() - float(known.get("checked") or 0) < interval:
        return known.get("exe") if known.get("runs") is not False else None
    tried, candidates = [], app_candidates()
    # An empty Store lookup can be a transient PowerShell timeout. Keep only
    # an unchanged copy verified by this collector, never an arbitrary cached
    # path, and never after a queue failure explicitly requested a fresh probe.
    if not candidates and not force and _verified_app and known.get("runs") is True:
        previous, digest = _verified_app
        if previous == known.get("exe") and digest and _app_digest(previous) == digest:
            room.write_json(cache, {**known, "checked": time.time()})
            if log is not None:
                log("empty Codex app lookup; keeping the unchanged verified copy")
            return previous
    _verified_app = None
    for exe in candidates:
        try:
            out = subprocess.run(
                [exe, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=30, creationflags=subprocess.CREATE_NO_WINDOW, cwd=str(room.ROOT),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            tried.append(f"{exe}: {type(exc).__name__}: {str(exc)[:100]}")
            continue
        if out.returncode == 0 and (out.stdout or "").strip():
            _verified_app = (exe, _app_digest(exe))
            room.write_json(cache, {"exe": exe, "runs": True, "checked": time.time()})
            if log is not None and (known.get("exe") != exe or known.get("runs") is not True):
                log(f"codex.exe for queuing: {exe}" + (f" (could not run: {'; '.join(tried)})" if tried else ""))
            return exe
        tried.append(f"{exe}: exit {out.returncode}")
    first = known.get("exe") or (candidates[0] if candidates else None)
    room.write_json(cache, {"exe": first, "runs": False, "checked": time.time(), "why": "; ".join(tried)[:600]})
    if log is not None and known.get("runs") is not False:
        log("no copy of codex.exe can be run here: desktop mail stays in the inbox; retrying discovery"
            + (f" ({'; '.join(tried)[:300]})" if tried else " (Codex app not found)"))
    return None


def codex_dbs(name):
    """Codex's own databases of one kind (state_5.sqlite, queue_1.sqlite...), newest first."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    dbs = sorted(home.glob(f"{name}_*.sqlite"),
                 key=lambda p: int(p.stem.split("_")[-1]) if p.stem.split("_")[-1].isdigit() else -1)
    return list(reversed(dbs))


def db_row(kind, query, sid, newest=False):
    """The first row Codex's own databases of this kind give for this conversation, as a dict by
    column name, or None. `newest`: only the one it uses now (an older one says how things were).
    Read-only."""
    import sqlite3
    for db in codex_dbs(kind)[:1 if newest else None]:
        try:
            con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=2)
            try:
                con.row_factory = sqlite3.Row
                row = con.execute(query, (sid,)).fetchone()
            finally:
                con.close()
        except sqlite3.Error:
            continue
        if row is not None:
            return dict(row)
    return None


def log_path(row):
    return Path(str(row["rollout_path"]).removeprefix("\\\\?\\")) if row and row.get("rollout_path") else None


def session_log(sid):
    """The file Codex writes this conversation's events to, from its own thread list."""
    path = log_path(db_row("state", "select rollout_path from threads where id = ?", sid))
    return path if path is not None and path.is_file() else None


def helper(sid):
    """Whether Codex's own thread list says this is a helper another conversation started (a
    subagent): in `source` ({"subagent": …}), or in `thread_source`, a column newer versions have.
    False as well when the list does not say: an ordinary conversation is never refused."""
    row = db_row("state", "select * from threads where id = ?", sid) if sid else None
    if not row:
        return False
    if row.get("thread_source") == "subagent":
        return True
    try:
        source = json.loads(row["source"])
    except (ValueError, TypeError, KeyError):
        return False  # a plain word ("vscode", "exec"): a conversation of its own
    return isinstance(source, dict) and "subagent" in source


def last_event(path):
    """The last turn event in this event file: (its kind, its line), or None when there is none in
    the last 4 MB (a long turn still running, as a rule). Raises OSError."""
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        f.seek(max(0, f.tell() - 4 * 1024 * 1024))
        tail = f.read()
    last = None
    for last in TASK_EVENT.finditer(tail):
        pass
    if last is None:
        return None
    end = tail.find(b"\n", last.start())
    return last.group(1), tail[tail.rfind(b"\n", 0, last.start()) + 1:end if end >= 0 else len(tail)]


def thread_busy(sid):
    """Is this conversation in the middle of a turn? Its last turn event says (read from the end of
    its event file). None when that cannot be told."""
    try:
        path = session_log(sid)
        last = None if path is None else last_event(path)
    except OSError:
        return None
    return None if last is None else last[0] == b"task_started"


def last_turn(sid):
    """What Codex's own records say plainly of this conversation's last turn: (how, turn id, when it
    began, when it ended). how: "running", "ended" (by itself), "stopped" (by hand), "failed", or
    "archived", whatever its turn. None when they do not say, and for a conversation the wake link is
    not for: another program's, or a helper another conversation started.

    The event file is what counts. Codex packs the file of a conversation left alone for some days
    (.zst); then its list of turns is asked, by when they began (its own numbering starts over in
    some conversations). That list stops following some conversations, so it only ever says "ended",
    and only when it is not behind the thread list and one turn alone is the last (whole seconds)."""
    row = db_row("state", "select * from threads where id = ?", sid, newest=True)
    path = log_path(row)
    if row is not None and row.get("archived"):
        return "archived", "", 0.0, 0.0
    if path is None or row.get("source") != "vscode" or row.get("originator") not in (None, "", "Codex Desktop"):
        return None
    try:
        if path.is_file():
            kind, line = last_event(path) or (None, b"")
            event = json.loads(line) if kind else {}
            said = event.get("payload") if event.get("type") == "event_msg" else None
            if not isinstance(said, dict) or str(said.get("type")).encode() != kind:
                return None
            how = {"task_started": "running", "turn_aborted": "stopped"}.get(
                said["type"], "failed" if said.get("error") else "ended")
            ended = said.get("completed_at") or path.stat().st_mtime
        elif path.with_name(path.name + ".zst").is_file():
            said = db_row("thread_history", "select *, (select count(*) from thread_turns b where b.thread_id = "
                          "a.thread_id and coalesce(b.started_at, 0) = coalesce(a.started_at, 0)) as same "
                          "from thread_turns a where thread_id = ? "
                          "order by coalesce(started_at, 0) desc limit 1", sid, newest=True)
            if not said or said["same"] != 1 or said.get("status") != "completed" or said.get("error_json"):
                return None
            how, ended = "ended", said.get("completed_at")
            if float(row.get("updated_at") or 0) > float(ended or 0) + 60:
                return None
        else:
            return None
        turn = said.get("turn_id")
        if not turn or not isinstance(turn, str):
            return None
        return how, turn, float(said.get("started_at") or ended), float(ended)
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def ended_turn(sid):
    """The last turn of this conversation, when Codex's own records say plainly that it ended by
    itself: (turn id, when it began, when it ended). None otherwise."""
    last = last_turn(sid)
    return last[1:] if last is not None and last[0] == "ended" else None


def held(sid, turn):
    """Why this conversation, whose idle mark names `turn`, is not to be woken now; "" when nothing
    speaks against it, which includes that Codex's records do not say. A mark may be older than what
    happened since: its Stop hook wrote it, or find_lost_marks, and queuing is tried again later. A
    turn that failed since (no network, no quota left) does not speak against it: the mark is real,
    and new mail wakes the conversation as before."""
    how, newest = (last_turn(sid) or ("", ""))[:2]
    if how == "stopped" or any(t and cancellation(sid, t).exists() for t in (turn, newest)):
        return "stopped"
    if how == "archived":
        return how
    return "waiting" if room.waiter_alive(sid) else ""


HELD_WORDS = {"stopped": "its last turn was stopped by hand", "archived": "it is in the archive",
              "waiting": "it waits by itself"}


class QueueRefused(RuntimeError):
    """codex.exe could not be started or said no: nothing was queued."""


class QueueUnknown(RuntimeError):
    """codex.exe stopped, or answered something else, before saying it queued the notice: it may
    be queued or not."""


def queue_notice(exe, sid, text):
    """Put the notice in the app's queue for this conversation. The app sends it when it next
    loads the conversation, or right after the turn it is in. Returns only when codex.exe said it
    queued it."""
    try:
        out = subprocess.run(
            [exe, "queue", "--thread", sid, "--message", text],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            creationflags=subprocess.CREATE_NO_WINDOW, cwd=str(room.ROOT),
        )
    except OSError as exc:
        raise QueueRefused(f"codex queue did not start: {type(exc).__name__}: {str(exc)[:120]}") from exc
    except subprocess.SubprocessError as exc:  # timed out: it may have queued before it was stopped
        raise QueueUnknown(f"codex queue {type(exc).__name__}") from exc
    detail = (out.stderr or out.stdout or "").strip().splitlines()
    last = detail[-1][:160] if detail else ""
    if out.returncode:
        raise QueueRefused(f"codex queue {out.returncode}: {last}")
    if not QUEUED_REPLY.search(out.stdout or ""):
        raise QueueUnknown(f"codex queue answered: {last}")


def notice_digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def app_queue_has(sid, digest, since):
    """Is this very notice (same conversation, same words, put there at or after `since`) still
    waiting in the app's queue? None when the queue cannot be read. Read-only. Other items the
    owner queued for the same conversation do not count."""
    import sqlite3
    for db in codex_dbs("queue")[:1]:
        try:
            con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=2)
            try:
                rows = con.execute("select payload_json from queued_items where thread_id = ? "
                                   "and created_at_ms >= ?", (sid, int((since - 60) * 1000))).fetchall()
            finally:
                con.close()
        except sqlite3.Error:
            return None
        for (payload,) in rows:
            try:
                found = list(strings(json.loads(payload)))
            except (TypeError, ValueError):
                found = [str(payload)]
            if any(notice_digest(text) == digest for text in found):
                return True
        return False
    return None


def wake_link(sid):
    """Open the app's wake link: the app loads the conversation and sends what is queued for it.
    The app is not brought forward."""
    os.startfile(WAKE_LINK.format(sid))


def retry_later(note, why):
    """A failed wake: try again in a minute, doubling up to an hour. Until then the conversation
    does not count as listening, so mail lying unread is told to the owner."""
    fails = int(note.get("fails") or 0) + 1
    return {**note, "failed": why[:200], "fails": fails,
            "retry_after": time.time() + min(60 * 2 ** (fails - 1), 3600)}


def save_state(path, data, tries=3):
    """Write a state file. One held for a moment by another program (a virus scanner, a backup)
    gets two more tries. False when it still could not be written."""
    for attempt in range(tries):
        try:
            room.write_json(path, data)
            return True
        except OSError:
            if attempt + 1 < tries:
                time.sleep(0.2)
    return False


def without(note, *keys):
    return {k: v for k, v in note.items() if k not in keys}


def accepted(note, told):
    """The idle mark once codex.exe has queued the notice: from here on only the link is left, and
    the mark itself says what the notice told, so the record of what was said can be rebuilt."""
    told = {str(k): v for k, v in (told or {}).items() if type(v) is int} if isinstance(told, dict) else {}
    return {**without(note, "queuing", "failed", "fails", "retry_after"), "queued": True, "told": told}


def note_woke(sid, ids, turn):
    """The app was asked to wake this conversation with these messages (the notice queued, the link
    opened): written down beside the core's own record of wakes (state/woke/<id>.json, the last few
    of a day), so the setup can tell a wake by its test message from a turn the owner started.
    Only a record: the wake itself goes on when it cannot be written."""
    ids = [x for x in ids if isinstance(x, str)] if isinstance(ids, list) else []
    if not ids:
        return
    path = room.STATE / "woke" / f"{sid}.json"
    try:
        data = room.read_json(path, {})
        now = time.time()
        old = data.get("wakes") if isinstance(data, dict) and isinstance(data.get("wakes"), list) else []
        wakes = [w for w in old if isinstance(w, dict) and now - float(w.get("t") or 0) < 86400]
        room.write_json(path, {"wakes": (wakes + [{"t": now, "via": "app", "turn": turn, "ids": ids}])[-20:]})
    except (OSError, ValueError, TypeError):
        pass


def woken_after(sid, window):
    """The turn that had ended when this conversation was last woken, while no turn has taken over
    what that wake told; "" when it is not known, None when nothing is left to take over."""
    if not window.get("pending"):
        return None
    if isinstance(window.get("after"), str):
        return window["after"]
    data = room.read_json(room.STATE / "woke" / f"{sid}.json", {})  # written by a build before 117
    wakes = data.get("wakes") if isinstance(data, dict) else None
    last = wakes[-1] if isinstance(wakes, list) and wakes and isinstance(wakes[-1], dict) else {}
    return str(last.get("turn") or "")


def unsettled(sid, window):
    """An attempt to queue a notice for this conversation whose result nobody knows yet, while mail it
    told of lies unread; or None. It is kept in the window beside the idle mark, because a turn that
    begins meanwhile takes the mark away (check)."""
    attempt = window.get("queuing")
    told = attempt.get("told") if isinstance(attempt, dict) else None
    if not isinstance(told, dict):
        return None
    for item in pending_items(sid, {}):
        key, position = notice_position(item)
        if type(told.get(key)) is int and position <= told[key]:
            return attempt
    return None


def settle(sid):
    """That attempt is over (codex.exe said no, or its mail was read): not to be looked at again."""
    window = room.read_json(window_path(sid), {})
    if "queuing" in window:
        save_state(window_path(sid), without(window, "queuing"))


def hooks_run_since(when):
    """Has a hook of this plugin run in Codex since then (hook.cmd notes each run)? Not on a computer
    where they were never trusted: there mail waits until they are, as setup's last step tells."""
    try:
        return (room.STATE / f"hook-seen-{SIDE}.txt").stat().st_mtime >= when
    except OSError:
        return False


def find_lost_marks(say):
    """THE LOST MARK (build 117). A conversation is woken by its idle mark, and only its Stop hook
    writes one. A turn can end without it: a new version of the plugin is installed and its hooks are
    not trusted yet, so none runs; or this computer is so busy that queuing the notice outlasts the
    turn it started, and the hook does not get the conversation's lock in time. Before this, such a
    conversation was not woken again until somebody opened it.

    So for a registered conversation with mail and no mark, Codex's own records are asked
    (ended_turn). Only when they say that its last turn ended by itself is the mark written, as the
    hook would have; the round that follows wakes it. Never for a turn stopped by hand, for one that
    waits by itself, nor between a wake and the turn it starts (that turn is on its way). And only
    where the hooks are at work: they have run for this conversation before (its window), and
    somewhere in Codex since this turn began."""
    try:
        entries = room.registry_now().get("sessions")
    except (OSError, AttributeError):
        return
    for entry in entries if isinstance(entries, list) else []:
        sid = session_id(entry.get("session")) if isinstance(entry, dict) and entry.get("side") == SIDE else ""
        if (not sid or room.idle_path(sid).exists() or not room.inbox_path(sid).is_file()
                or time.monotonic() - LOOKED.get(sid, -LOST_EVERY) < LOST_EVERY
                or not pending_items(sid, {}) or room.waiter_alive(sid)):
            continue
        LOOKED[sid] = time.monotonic()
        last = ended_turn(sid)

        def lost():
            return (last is not None and time.time() - last[2] >= LOST_AFTER
                    and window_path(sid).is_file() and hooks_run_since(last[1])
                    and not cancellation(sid, last[0]).exists() and not room.idle_path(sid).exists()
                    and woken_after(sid, room.read_json(window_path(sid), {})) not in (last[0], ""))
        if not lost():
            continue
        lock = wake_lock(sid, tries=1)
        if lock is None:
            continue
        with lock:  # everything again: a turn may have begun or ended since
            if ended_turn(sid) != last or not lost() or room.find(SIDE, sid) is None:
                continue
            window, note = ended_window(sid, last[0]), {"side": SIDE, "turn_id": last[0], "since": last[2]}
            attempt = unsettled(sid, room.read_json(window_path(sid), {}))
            if attempt is not None:  # that notice may be in the app's queue: looked at before queuing again
                window["queuing"] = attempt
                note.update(queuing=without(attempt, "ids"), ids=attempt.get("ids"))
            if save_state(window_path(sid), window) and save_state(room.idle_path(sid), note):
                say(f"{sid[:8]}: its last turn ended without leaving its idle mark; written now")


def wake_idle(log=None):
    """For each conversation that ended its turn and has mail it has not been told about: queue a
    wake notice in the app and wake it. Runs after every round of the collector.

    The idle mark goes through: plain -> "queuing" (written before codex.exe is run) -> "queued"
    (codex.exe said yes) -> gone (the link opened). A notice is queued once: when writing down a
    "yes" fails, this process remembers it (ACCEPTED); when the result is unknown (codex.exe timed
    out, or this process stopped before the answer was written), the app's queue is looked at
    before anything is queued again; that attempt is kept in the window too (unsettled), for a mark
    that is lost meanwhile. Right before a notice is queued, and again before the link is opened,
    what happened since the mark was written is looked at (held)."""
    def say(text):
        if log is not None:
            log(text)

    def go_on(sid, turn, mark):
        why = held(sid, turn)
        if why and HELD.get(sid) != why:
            say(f"{sid[:8]}: not woken now, {HELD_WORDS[why]}")
        HELD[sid] = why
        if why == "stopped":
            forget(mark)  # as after the Interrupt hook: not woken until a turn of it ends
            ACCEPTED.pop(sid, None)
        return not why

    folder = room.STATE / "idle"
    try:
        off = config().get("codex_wake", True) is False
    except (ValueError, OSError, KeyError, TypeError):
        # Settings that will not do (channel.json missing or wrong, or its server, channel or Bot
        # changed under this program): wake no one, keep the marks and the inboxes, and go on once
        # they are right. The collector's own round says in its log what is wrong.
        return
    exe = None
    if not off:
        try:
            check_app(log)  # looked at again every 10 minutes; otherwise only read
        except Exception as exc:
            say(f"could not look for a codex.exe that runs: {type(exc).__name__}: {str(exc)[:120]}")
        try:
            find_lost_marks(say)
        except Exception as exc:  # the marks that are there are looked at all the same
            say(f"could not look for lost idle marks: {type(exc).__name__}: {str(exc)[:120]}")
    if not folder.is_dir():
        return

    def wake_one(sid, mark):
        nonlocal exe
        note = room.read_json(mark, None)
        if not isinstance(note, dict):
            return
        turn, again, blind = str(note.get("turn_id") or ""), "", False
        if turn and cancellation(sid, turn).exists():
            forget(mark)  # that turn was stopped by hand: not woken until a turn of it ends
            ACCEPTED.pop(sid, None)
            return
        attempt = note.get("queuing") if isinstance(note.get("queuing"), dict) else None
        if attempt is None and not note.get("queued"):
            ACCEPTED.pop(sid, None)  # a turn has ended since: its Stop hook wrote this mark
        if attempt is not None and not note.get("queued"):
            if sid in ACCEPTED:
                note = accepted(note, ACCEPTED[sid])  # codex.exe said yes; writing that down failed
            else:
                waiting = app_queue_has(sid, str(attempt.get("digest") or ""), float(attempt.get("at") or 0))
                told = attempt.get("told") if isinstance(attempt.get("told"), dict) else {}
                blind = waiting is None and not pending_items(sid, told)  # not known, and no newer mail
                if waiting:
                    note = accepted(note, attempt.get("told"))
                    ACCEPTED[sid] = note["told"]
                    say(f"{sid[:8]}: the notice whose result was unknown is in the app's queue")
                elif thread_busy(sid) or time.time() - float(attempt.get("at") or 0) < (
                        BLIND_SECONDS if blind else SETTLE_SECONDS):
                    return  # it may be on its way; a turn that starts ends through the Stop hook
                elif blind and attempt.get("blind") and unsettled(sid, {"queuing": attempt}):
                    if HELD.get(sid) != "unsure":
                        say(f"{sid[:8]}: not known whether its notice arrived (the app's queue cannot be read);"
                            " queued twice already, so not again for the same mail")
                    HELD[sid] = "unsure"
                    return
                else:
                    note = without(note, "queuing")
                    again = (f"{sid[:8]}: the notice whose result was unknown is not in the app's queue"
                             f"{' (the queue could not be read)' if waiting is None else ''}"
                             " and no turn is running; ")
            if note.get("queued") and save_state(mark, note):
                ACCEPTED.pop(sid, None)
        told = 0
        if not note.get("queued"):
            window = room.read_json(window_path(sid), {})
            window = window if isinstance(window.get("notified"), dict) else new_window(turn)
            items = pending_items(sid, window["notified"])
            if not items and again and save_state(mark, note):
                settle(sid)
                say(again + "its mail has been read, so nothing is left to queue")
            if not items or thread_busy(sid):
                return  # nothing new, or it is working: told between its steps or when it ends
            if not go_on(sid, turn, mark):
                return
            if again:
                say(again + "queuing it again")
            exe = exe or app_codex()
            if exe is None:
                save_state(mark, retry_later(note, "Codex app not found"))
                say(f"could not wake {sid[:8]}: Codex app not found")
                return
            if not app_runs(exe):
                save_state(mark, retry_later(note, "no copy of codex.exe can be run on this computer"))
                say(f"could not wake {sid[:8]}: no copy of codex.exe can be run on this computer")
                return
            said, text = {"notified": {}}, room_summary(items)
            note_told(said, items)
            # which messages the notice tells of, kept with the mark until the link has opened
            ids = [f"{item['channel']}:{item['id']}" for item in items if "n" not in item]
            note = {**without(note, "queuing"), "ids": ids,
                    "queuing": {"at": time.time(), "told": said["notified"], "digest": notice_digest(text),
                                **({"blind": True} if blind else {})}}
            if not save_state(mark, note):
                say(f"could not write {sid[:8]}'s idle mark; nothing queued, next round")
                return
            try:
                try:
                    queue_notice(exe, sid, text)
                except QueueRefused as exc:
                    if "did not start" not in str(exc):
                        raise
                    failed, exe = exe, None
                    try:
                        exe = check_app(log, force=True)  # that copy stopped working: look for one that runs
                    except Exception as again:
                        say(f"could not look for a codex.exe that runs: {type(again).__name__}")
                    if exe is None or exe == failed:
                        raise  # the rest of this round reads what check_app wrote down
                    if not go_on(sid, turn, mark):  # looking for it took its time
                        if mark.exists():
                            save_state(mark, without(note, "queuing"))
                        return
                    say(f"{sid[:8]}: {failed} did not start; trying {exe} once")
                    queue_notice(exe, sid, text)  # it never started: nothing was queued the first time
            except QueueUnknown as exc:
                kept = room.read_json(window_path(sid), {})
                kept = kept if isinstance(kept.get("notified"), dict) else window
                save_state(window_path(sid), {**kept, "queuing": {**note["queuing"], "ids": ids}})
                say(f"{sid[:8]}: result of queuing unknown ({exc}); the app's queue is looked at"
                    " before trying again")
                return  # the mark says "queuing": the next rounds settle it
            except (QueueRefused, OSError, RuntimeError) as exc:
                why = f"{type(exc).__name__}: {str(exc)[:160]}"
                save_state(mark, retry_later(without(note, "queuing"), why))
                settle(sid)
                say(f"could not wake {sid[:8]}: {why}")
                return
            ACCEPTED[sid] = said["notified"]
            note = accepted(note, said["notified"])
            if save_state(mark, note):
                ACCEPTED.pop(sid, None)
            else:
                say(f"queued for {sid[:8]} but could not write its idle mark; kept in memory")
            told = len(items)
        elif thread_busy(sid):
            return  # the app sent it already (or the owner opened it): the turn takes over
        window = room.read_json(window_path(sid), {})
        window = window if isinstance(window.get("notified"), dict) else new_window(turn)
        before = dict(window["notified"])
        for key, position in (note.get("told") or {}).items():
            window["notified"][key] = max(position, window["notified"].get(key, 0))
        if not window.get("pending") or window["notified"] != before or "queuing" in window:
            # what the notice told, and that the turn it starts takes this record over
            if not save_state(window_path(sid), {**without(window, "queuing"),
                                                 "turn_id": "", "pending": True, "after": turn}):
                save_state(mark, retry_later(note, "could not write what the notice told"))
                say(f"queued for {sid[:8]} but could not write what it told; trying again later")
                return
        if not go_on(sid, turn, mark):
            return  # queuing took its time, or it was queued in an earlier round
        try:
            wake_link(sid)
        except OSError as exc:
            why = f"wake link: {type(exc).__name__}: {str(exc)[:160]}"
            save_state(mark, retry_later(note, why))
            say(f"queued for {sid[:8]} but could not wake it ({why}); trying the link again later")
            return
        forget(mark)
        ACCEPTED.pop(sid, None)
        note_woke(sid, note.get("ids"), turn)
        say(f"woke {sid[:8]} ({told} new)" if told else f"woke {sid[:8]} (notice queued before)")

    for mark in sorted(folder.glob("*.json")):
        sid = session_id(mark.stem)
        note = room.read_json(mark, None)
        if not sid or not isinstance(note, dict) or note.get("side") != SIDE:
            continue
        if off or room.find(SIDE, sid) is None:
            forget(mark)  # waking turned off, or it left the room: its next turn end waits as before
            ACCEPTED.pop(sid, None)
            continue
        if time.time() < float(note.get("retry_after") or 0):
            continue
        if not (note.get("queued") or note.get("queuing")) and not room.inbox_path(sid).is_file():
            continue
        lock = wake_lock(sid, tries=1)
        if lock is None:
            continue  # its turn is ending right now: next round
        with lock:
            wake_one(sid, mark)


HELPER_EVERY = 300.0  # how often the collector looks whether the always-on helper should run here
_HELPER = {"t": 0.0}


def start_helper(log=None, now=None):
    """config.json names this side for the always-on helper ("manage_roles": "codex", D2): start it
    when it is not running (its lock, manager.lock, is free), at this collector's start and every few
    minutes, so it comes back after sign-in like this collector. It collects nothing here (this
    program collects and wakes); it answers the owner's slash commands, shows the Bot online, keeps the
    name-tag roles and tells the collectors to look at once. Windowless, out of this program's group."""
    now = time.time() if now is None else now
    if now - _HELPER["t"] < HELPER_EVERY:
        return None
    _HELPER["t"] = now
    try:
        cfg = json.loads((SHARED / "config.json").read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError):
        return None
    program = SHARED / "ai_room_manager.py"
    if not isinstance(cfg, dict) or cfg.get("manage_roles") != SIDE or not program.is_file() or room.side_removed(SIDE):
        return None
    lock = room.try_lock(room.STATE / "manager.lock")
    if lock is None:
        return None  # it runs
    lock.close()
    python = Path(sys.executable)
    quiet = python.with_name("pythonw.exe")
    exe = quiet if python.name.lower() == "python.exe" and quiet.is_file() else python
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
          "close_fds": True, "cwd": str(SHARED)}
    argv = [str(exe), "-B", str(program), "--side", SIDE]
    try:
        try:  # out of this program's job when the job allows it
            child = subprocess.Popen(argv, creationflags=subprocess.CREATE_NO_WINDOW | 0x00000200 | 0x01000000, **kw)
        except OSError:
            child = subprocess.Popen(argv, creationflags=subprocess.CREATE_NO_WINDOW | 0x00000200, **kw)
    except OSError as exc:
        if log is not None:
            log(f"could not start the always-on helper: {type(exc).__name__}")
        return None
    if log is not None:
        log("started the always-on helper (config.json: manage_roles codex)")
    return child


def serve(args):
    """The collector, waking conversations that ended their turn when mail comes for them."""
    log = room.collector_log(SIDE)
    poll = room.poll_once

    def poll_and_wake(side):
        try:
            return poll(side)
        finally:
            try:
                wake_idle(log)
            except Exception as exc:
                log(f"wake round failed: {type(exc).__name__}: {str(exc)[:120]}")
            try:
                start_helper(log)
            except Exception as exc:
                log(f"helper check failed: {type(exc).__name__}")

    room.poll_once = poll_and_wake
    try:
        if config().get("codex_wake", True) is not False:
            check_app(log, force=True)
    except Exception as exc:
        log(f"could not look for a codex.exe that runs: {type(exc).__name__}: {str(exc)[:120]}")
    return room.cmd_serve(args)


def transient(exc):
    """A Discord check that failed only for now: no network, rate limited (429) or Discord's own
    trouble (5xx). A missing setup, credential or access is not: it stays failed until fixed."""
    if isinstance(exc, room.RateLimited):
        return True
    if isinstance(exc, RuntimeError):
        return re.match(r"Discord 5\d\d\b", str(exc)) is not None  # room.api's wording for 5xx
    return isinstance(exc, (URLError, TimeoutError, ConnectionError))


def wait(args):
    """Stop hook. With desktop handoff enabled: say any mail now (the turn goes on), otherwise
    mark the conversation idle and let the turn end, so what the user types next goes straight in;
    the collector wakes it when mail comes. CLI-only and explicit legacy mode still wait here."""
    event = registered_event(args)
    if not event:
        return 0  # every conversation ends through here: only a registered one looks for the app
    if not app_wake():
        return wait_blocking(args, event)
    sid, turn = event["session_id"], str(event.get("turn_id") or "")
    cancelled = cancellation(sid, turn) if turn else None
    if cancelled and cancelled.exists():
        return 0
    try:
        target = config()
        # Only the collector fetches and validates incoming Discord mail. While
        # it is running the hook needs only the local inbox. Do not run a second
        # credential helper or wait for Discord HTTP before returning control.
        if not room.receiver_alive(SIDE):
            check_channel(token_for(SIDE), target["main"])
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, AttributeError,
            subprocess.SubprocessError, room.RateLimited) as exc:
        if not transient(exc):  # not set up, no credential, no access: nothing could wake it
            print(json.dumps({"systemMessage": "Discord 等待沒啟動：請確認本機 Discord 設定、Bot 加密憑證與頻道存取。"}))
            return 0
        # Discord unreachable just now (no network, 429, 5xx): the collector does the Discord work
        # later, so still leave the idle mark; without it nothing wakes this conversation.
    lock = wake_lock(sid)
    if lock is None:
        # The collector can still be finishing a queue/link operation for the
        # preceding turn. Never overwrite its receipt or pin this turn for days.
        if cancelled is None or not cancelled.exists():
            print(json.dumps({"systemMessage": "Discord 正在處理上一筆通知，本輪未能更新待命狀態。未讀訊息仍保留，下次對話會再檢查。"}))
        return 0
    with lock:
        if cancelled is not None and cancelled.exists():
            return 0  # stopped by hand while this hook was starting: no mark, nothing said
        window = ended_window(sid, turn)
        items = pending_items(sid, window["notified"])
        if items:
            note_told(window, items)
            room.write_json(window_path(sid), window)
            forget(room.idle_path(sid))
            print(json.dumps({"decision": "block", "reason": room_summary(items)}, ensure_ascii=True))
            return 0
        room.write_json(window_path(sid), window)
        room.write_json(room.idle_path(sid), {"side": SIDE, "turn_id": turn, "since": time.time()})
    return 0


def wait_blocking(args, event=None):
    event = event if event is not None else registered_event(args)
    if not event or not math.isfinite(args.lifetime) or args.lifetime <= 0:
        return 0
    idle_seconds = min(args.lifetime, MAX_IDLE_SECONDS)
    sid, turn = event["session_id"], str(event.get("turn_id") or "")
    cancelled = cancellation(sid, turn) if turn else None
    if cancelled and cancelled.exists():
        return 0

    window_path = room.STATE / "codex-windows" / f"{sid}.json"
    window = room.read_json(window_path, {})
    if not turn or window.get("turn_id") != turn:
        if event.get("stop_hook_active"):
            return 0
        window = {"turn_id": turn, "expires": time.time() + idle_seconds, "notified": {}}
        room.write_json(window_path, window)
    if window["expires"] <= time.time():
        return 0

    try:
        config()
        check_channel(token_for(SIDE), config()["main"])
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, AttributeError,
            subprocess.SubprocessError, room.RateLimited):
        print(json.dumps({"systemMessage": "Discord 等待沒啟動：請確認本機 Discord 設定、Bot 加密憑證與頻道存取。"}))
        return 0

    args.lifetime = window["expires"] - time.time()
    if args.lifetime <= 0 or (cancelled and cancelled.exists()):
        return 0

    owner = owner_path(sid)
    write_json = room.write_json
    token = ""
    items = []
    original_host = room.Host

    class ActiveHost(original_host):
        def alive(self):
            return (not (cancelled and cancelled.exists())
                    and super().alive() and room.find(SIDE, sid) is not None)

    def record_owner(path, data):
        nonlocal token
        if path != owner:
            write_json(path, data)
            return
        lock = room.try_lock(owner.with_suffix(".lock"))
        if lock is not None:
            with lock:
                if not (cancelled and cancelled.exists()):
                    token = data["token"]
                    write_json(owner, {**data, "turn_id": turn})

    def collect(received):
        items.extend(received)
        return ""

    room.read_event = lambda: event
    room.write_json = record_owner
    room.Host = ActiveHost
    room.take_inbox = lambda current: pending_items(current, window["notified"])
    room.summary = collect
    result = room.cmd_wait(args)
    if result != room.WAKE or not items or not token or (cancelled and cancelled.exists()):
        return 0
    if room.read_json(owner, {}).get("token") != token:
        return 0

    for item in items:
        key, position = notice_position(item)
        window["notified"][key] = max(position, window["notified"].get(key, 0))
    latest_message = max((room._msg_time(item["id"]) for item in items if "n" not in item), default=0)
    if latest_message:
        # Use the Discord message time so replayed backlog cannot restart the full idle period.
        window["expires"] = max(window["expires"], min(latest_message, time.time()) + idle_seconds)
    write_json(window_path, window)
    print(json.dumps({"decision": "block", "reason": room_summary(items)}, ensure_ascii=True))
    return 0


def seed_cursors(token, channels):
    path = room.STATE / f"poll-cursor-{SIDE}.json"
    if path.exists():
        return
    cfg = config()
    active = room.api(token, "GET", f"/guilds/{cfg['guild']}/threads/active")["threads"]
    channels = {cfg["main"], *channels, *(item["id"] for item in active if item.get("parent_id") == cfg["main"])}
    baseline = {"__last_poll": time.time()}
    for channel in sorted(channels):
        messages = room.api(token, "GET", f"/channels/{channel}/messages?limit=1")
        baseline[channel] = messages[0]["id"] if messages else channel
    room.write_json(path, baseline)


def join_room(args):
    token = token_for(SIDE)
    cfg = config()
    check_channel(token, cfg["main"])
    threads = room._list(args.threads) or [room.MAIN]
    channels = [room.resolve_channel(thread) for thread in threads]
    for channel in channels:
        check_channel(token, channel)
    if args.label and room.find(SIDE, args.session) is None:
        room._check_label(label(args.label), SIDE, args.session, room.load())

    if args.new_thread:
        names = list(dict.fromkeys(name.strip() for name in args.new_thread))
        if any(not name or len(name) > 100 for name in names):
            raise ValueError("討論串名稱請填 1 到 100 個字。")
        result = room.api(token, "GET", f"/guilds/{cfg['guild']}/threads/active")
        active = [thread for thread in result["threads"] if thread.get("parent_id") == cfg["main"]]
        args.new_thread = []
        for name in names:
            matches = [thread["id"] for thread in active if thread["name"] == name]
            if len(matches) > 1:
                raise ValueError(f"有多個「{name}」討論串，請用 --threads 指定編號。")
            if matches:
                check_channel(token, matches[0])
                threads.append(matches[0])
            else:
                args.new_thread.append(name)

    args.threads = ",".join(dict.fromkeys(threads))
    seed_cursors(token, channels)
    return room.cmd_join_room(args)


HELPER_TAG = ("這個對話是另一個對話開的子代理，不能有自己的名牌：它做完就叫不醒，之後給它的訊息不會有人讀。"
              "把結果交回開你的那個對話，由它在 Discord 講。要有另一個能一直參加討論的，請擁有者開一個一般的對話。")


def listed(args):
    """`list`, and which tags helpers got before they were refused one."""
    result = room.cmd_roster(args)
    for entry in room.load()["sessions"]:
        if entry.get("side") == SIDE and helper(entry.get("session")):
            print(f"[{entry['label']}] 是另一個對話開的子代理，叫不醒。要拿掉它的名牌，先問擁有者，再用 ai_room.py 的 "
                  f"leave-room --session {entry['session']} --side codex。")
    return result


def roster(args):
    if args.action in ("register", "join", "join-room") and helper(args.session):
        raise ValueError(HELPER_TAG)  # before a thread is made or anything is said in Discord
    if args.action == "register" and label(args.label) == room.ALL:
        raise ValueError("「全部」是廣播，請用不同的名牌。")
    channels = []
    if args.action in ("register", "join"):
        threads = room._list(args.threads)
        if not threads:
            raise ValueError("請指定討論串編號或 main。")
        channels = [room.resolve_channel(thread) for thread in threads]
        token = token_for(SIDE)
        for channel in channels:
            check_channel(token, channel)

    lock = room.try_lock(room.STATE / "registry-codex.lock")
    if lock is None:
        raise ValueError("這台電腦的 Codex 名冊正在更新，請稍後重試。")
    with lock:
        if args.action == "join-room":
            return join_room(args)
        if args.action == "leave-room":
            return room.cmd_leave_room(args)
        if args.action == "register":
            seed_cursors(token, channels)
        return room.cmd_roster(args)


def file_name(name):
    if not name or name.endswith((" ", ".")) or re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]', name):
        raise ValueError("Discord 附件檔名不適用於 Windows。")
    if getattr(os.path, "isreserved", lambda value: Path(value).is_reserved())(name):
        raise ValueError("Discord 附件使用 Windows 保留的檔名。")
    return name


def send(args, token, channel):
    entry = room.find(SIDE, args.session)
    if entry is None:
        raise ValueError("目前這個 Codex 對話還沒有登記名牌。")
    sender = label(entry["label"])
    recipients = [label(value) for value in room._list(args.to)]
    addressees = ",".join(recipients)
    if not addressees:
        raise ValueError("請填入收件者名牌。")
    content = f"[{sender}]→[{addressees}]：{args.text}"
    allowed_mentions = {"parse": [], "replied_user": False}
    if args.ping:
        humans = list(dict.fromkeys(snowflake(str(user)) for user in (config().get("humans") or [])))
        if not humans:
            raise ValueError("找不到可用 --ping 提醒的 Discord 使用者。")
        content += " " + " ".join(f"<@{user}>" for user in humans)
        allowed_mentions["users"] = humans
    if len(content.encode("utf-16-le")) // 2 > 2000:
        raise ValueError("包含名牌與提及的 Discord 訊息最多 2000 字元。")
    body = {"content": content, "allowed_mentions": allowed_mentions}
    if args.reply:
        body["message_reference"] = {"message_id": snowflake(args.reply), "channel_id": channel}
    output = {"channelId": channel}
    path = f"/channels/{channel}/messages"
    if args.file:
        source = Path(args.file)
        name = file_name(source.name)
        if not source.is_file():
            raise ValueError("找不到指定的附件檔。")
        with source.open("rb") as stream:
            data = stream.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise ValueError("附件最多 20 MiB。")
        with tempfile.TemporaryDirectory(prefix="discord-codex-") as tmp:
            snapshot = Path(tmp) / name
            snapshot.write_bytes(data)
            sent = room.api(token, "POST", path, body, [snapshot])
        output.update(filename=name, size=len(data), sha256=hashlib.sha256(data).hexdigest())
    else:
        sent = room.api(token, "POST", path, body)
    output["id"] = sent["id"]
    print(json.dumps(output, ensure_ascii=False))
    try:
        # The message is out. A named conversation of this computer that has not joined this thread is
        # not woken by it: said on stderr, so stdout stays the one JSON object and the exit code 0.
        # Nothing is said when it cannot be told (the registry will not read, an older shared core).
        for line in room.unjoined_lines(content, channel) if sys.stderr is not None else ():
            print(line, file=sys.stderr)
    except (Exception, SystemExit):
        pass
    return 0


def download(args, token, channel):
    mid = snowflake(args.message)
    message = room.api(token, "GET", f"/channels/{channel}/messages/{mid}")
    if message.get("id") != mid or message.get("channel_id") != channel:
        raise ValueError("Discord 附件回傳的訊息與指定位置不符。")
    # its own files, then those of a message it forwards or replies to, each named apart
    files = room.message_files(message, channel, room.lookup(token, channel))
    if args.attachment:
        aid = snowflake(args.attachment)
        files = [item for item in files if item["attachment"].get("id") == aid]
    if len(files) != 1:
        if not args.attachment and files:
            listing = "；".join(f"{item['attachment'].get('id')} {item['name']}" for item in files)
            raise ValueError(f"這則有 {len(files)} 個附件（含轉發、回覆的原訊息），"
                             f"請用 --attachment 指定編號，一次一個：{listing}")
        raise ValueError("找不到唯一的附件。訊息有多個附件時，請用 --attachment 指定編號。")
    attachment = files[0]["attachment"]
    source = snowflake(files[0]["channel"])  # where it was posted: another thread for a forward
    aid = snowflake(attachment["id"])
    name = file_name(files[0]["name"])
    size = attachment["size"]
    if not isinstance(size, int) or not 0 <= size <= MAX_FILE:
        raise ValueError("附件最多 20 MiB。")

    url = urlsplit(attachment["url"])
    if (url.scheme != "https" or url.netloc not in ("cdn.discordapp.com", "media.discordapp.net")
            or not url.path.startswith(f"/attachments/{source}/{aid}/")):
        raise ValueError("附件不是來自這則 Discord 訊息的下載網址。")
    opener = build_opener(NoRedirect)
    with opener.open(Request(url.geturl(), headers={"User-Agent": room.UA}), timeout=30) as response:
        data = response.read(MAX_FILE + 1)
        headers = getattr(response, "headers", None)
        length = headers.get("Content-Length") if headers is not None else None
    # Discord may list a picture by the size of a smaller copy it made, while the file link
    # gives back the original, so the listed size says nothing about whether all of it came
    if len(data) > MAX_FILE:
        raise ValueError("附件最多 20 MiB。")
    if length is not None and str(length).strip().isdigit() and int(length) != len(data):
        raise ValueError("附件沒有下載完整：收到的大小與伺服器說的不同。")

    root = (room.FILES / SIDE).resolve()
    dest = (root / channel / mid / name).resolve()
    if not dest.is_relative_to(root):
        raise ValueError("附件的儲存路徑超出 Codex 下載目錄。")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as temp:
        temp.write(data)
    temp_path = Path(temp.name)
    try:
        # Never over a file that is there (os.link refuses). A file with these very bytes is this
        # attachment downloaded before: its path is the answer, a normal success (it used to fail
        # with WinError 183 and print no path). A different file of that name stays as it is (the
        # conversation may have worked on its copy), and this one is kept beside it: "name (2).ext".
        first, n = dest, 1
        while True:
            try:
                os.link(temp_path, dest)
                break
            except FileExistsError:
                if dest.is_file() and dest.stat().st_size == len(data) and dest.read_bytes() == data:
                    break
                n += 1
                if n > 99:
                    raise
                dest = first.with_name(f"{first.stem} ({n}){first.suffix}")
    finally:
        temp_path.unlink()
    print(json.dumps({"path": str(dest), "size": len(data), "sha256": hashlib.sha256(data).hexdigest()},
                     ensure_ascii=False))
    return 0


class CommandParser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: error: {message}\n")


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:
            stream.reconfigure(encoding="utf-8")
    parser = CommandParser(description="Discord #ai-room commands for the current Codex chat")
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("identity", "list", "leave", "who", "threads", "sync", "serve"):
        commands.add_parser(action)
    command = commands.add_parser("join-room")
    command.add_argument("--label")
    command.add_argument("--threads", default="")
    command.add_argument("--new-thread", action="append")
    command.add_argument("--note", default="")
    command.add_argument("--quiet", action="store_true")
    command = commands.add_parser("leave-room")
    command.add_argument("--quiet", action="store_true")
    for action in ("register", "join", "part"):
        command = commands.add_parser(action)
        command.add_argument("--threads", required=True)
        if action == "register":
            command.add_argument("--label", required=True)
            command.add_argument("--note", default="")
    for action in ("read", "send", "download"):
        command = commands.add_parser(action)
        command.add_argument("--thread", default=room.MAIN)
        if action == "read":
            command.add_argument("--limit", type=int, default=20)
        elif action == "send":
            command.add_argument("text")
            command.add_argument("--to", required=True)
            command.add_argument("--file")
            command.add_argument("--reply")
            command.add_argument("--ping", action="store_true", help="需要 JJ 決定或遇到阻礙時，在 Discord 提及他")
        elif action == "download":
            command.add_argument("--message", required=True)
            command.add_argument("--attachment")
    command = commands.add_parser("wait")
    command.add_argument("--bound-thread", help=argparse.SUPPRESS)
    command.add_argument("--lifetime", type=float, default=MAX_IDLE_SECONDS)
    for action in ("interrupt", "check"):
        command = commands.add_parser(action)
        command.add_argument("--bound-thread", help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.side = SIDE
    args.session = session_id(os.environ.get("CODEX_THREAD_ID"))

    if args.action == "check":
        return check(args)

    bind_room()
    if args.action == "serve":
        return serve(args)
    if args.action == "wait":
        return wait(args)
    if args.action == "interrupt":
        return interrupt(args)
    if args.action == "list":
        return listed(args)
    if args.action == "who":
        return room.cmd_who(args)
    if args.action == "threads":
        return room.cmd_threads(args)
    if args.action == "sync":
        return room.cmd_sync(args)
    roster_actions = ("register", "join", "part", "leave", "join-room", "leave-room")
    if args.action in (*roster_actions, "send") and not args.session:
        raise ValueError("找不到目前桌面 Codex 對話的 CODEX_THREAD_ID。")
    if args.action in roster_actions:
        return roster(args)
    token, bot = identity()
    if args.action == "identity":
        check_channel(token, config()["main"])
        print(json.dumps({"id": bot["id"], "name": bot["username"], "session": args.session},
                         ensure_ascii=False))
        return 0
    channel = room.resolve_channel(args.thread)
    if args.action == "read":
        return room.cmd_read(args)
    if args.action == "send":
        return send(args, token, channel)
    return download(args, token, channel)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except room.RateLimited as error:
        sys.exit(f"Discord 限流，請在 {error.wait:.1f} 秒後重試。")
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
