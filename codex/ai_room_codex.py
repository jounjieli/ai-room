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

shared_config = room.config
discord_api = room.api


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@lru_cache(maxsize=1)
def connector():
    return json.loads((CONNECTOR / "channel.json").read_text("utf-8-sig"))


def config():
    # The wait process can live for days. Reload shared authorization on each access.
    common = shared_config()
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
        "allow": sorted({bot_id, *(str(item) for item in target["wakeAllowFrom"])}),
    }


@lru_cache(maxsize=1)
def identity():
    bot_id = config()["sides"][SIDE]["bot_id"]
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
    token = token.decode('ascii')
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


def bind_room():
    install_opener(build_opener(NoRedirect))
    room.config = config
    room.token_for = token_for
    room.check_channel = check_channel
    room.api = scoped_api


def session_id(value):
    return value if isinstance(value, str) and SESSION.fullmatch(value) else ""


def label(value):
    if not LABEL.fullmatch(value):
        raise ValueError("名牌只能使用文字、數字、底線、連字號或點號，最多 40 字。")
    return value


def cli_command():
    cli = Path(__file__).resolve().as_posix()
    python = Path(sys.executable).as_posix()
    return f'& "{python}" -B "{cli}"'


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
    room.write_json(cancellation(sid, turn), {"turn_id": turn})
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
    items = {}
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
        normalized = {**item, "channel": channel, "id": message}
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


def wait(args):
    event = registered_event(args)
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


def roster(args):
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
    if not addressees or len(addressees) > 200:
        raise ValueError("請填入收件者名牌，總長最多 200 字。")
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
        data = response.read(size + 1)
    if len(data) != size:
        raise ValueError("附件實際大小與 Discord 回傳的大小不符。")

    root = (room.FILES / SIDE).resolve()
    dest = (root / channel / mid / name).resolve()
    if not dest.is_relative_to(root):
        raise ValueError("附件的儲存路徑超出 Codex 下載目錄。")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as temp:
        temp.write(data)
    temp_path = Path(temp.name)
    try:
        os.link(temp_path, dest)
    finally:
        temp_path.unlink()
    print(json.dumps({"path": str(dest), "size": size, "sha256": hashlib.sha256(data).hexdigest()},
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
        return room.cmd_serve(args)
    if args.action == "wait":
        return wait(args)
    if args.action == "interrupt":
        return interrupt(args)
    if args.action == "list":
        return room.cmd_roster(args)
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
