"""Desktop thread and roster editor. No shell commands, bot tokens or chat transcripts in UI data."""
from contextlib import contextmanager, nullcontext
from pathlib import Path
import hashlib
import json
import re
import sys
import time
import unicodedata
from urllib.request import build_opener, install_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "codex")]
import ai_room as core
import ai_room_codex as codex


class Problem(Exception):
    pass


def require(ok, message="無法安全更新，請重新整理。"):
    if not ok:
        raise Problem(message)


def key(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def registry():
    data = core.registry_now()
    require(isinstance(data.get("sessions"), list), "還沒有可讀的名冊，請先在對話完成登記。")
    require(all(isinstance(e, dict) and isinstance(e.get("label"), str) and e["label"]
                and isinstance(e.get("session"), str) and e["session"]
                and e.get("side") in ("codex", "claude") and isinstance(e.get("threads"), list)
                and all(t == core.MAIN or (isinstance(t, str) and re.fullmatch(r"[0-9]{17,20}", t))
                        for t in e["threads"])
                for e in data["sessions"]), "本機名冊格式有異，未修改。")
    require(len(set((e["side"], e["session"]) for e in data["sessions"])) == len(data["sessions"]),
            "名冊中有重複的對話，未修改。")
    return data


def settings():
    raw = core.config()
    try:
        return codex.config()
    except (ValueError, OSError, KeyError, SystemExit):
        return raw


@contextmanager
def scoped(side):
    """One request per process. Keep the Codex adapter's path and channel restrictions."""
    if side != "codex":
        yield
        return
    original = core.api, core.token_for
    try:
        core.api, core.token_for = codex.scoped_api, codex.token_for
        yield
    finally:
        core.api, core.token_for = original


def stamp(cfg, data):
    return key([cfg.get("machine"), cfg["main"], cfg["guild"], cfg.get("roster_thread"),
                cfg["sides"], cfg.get("allow"), cfg.get("humans"), data])


def connect(cfg, side=None):
    for name in ([side] if side else ["codex", "claude"]):
        if name in cfg.get("sides", {}):
            try:
                token = (codex if name == "codex" else core).token_for(name)
                if token:
                    if name == "codex":
                        codex.check_channel(token, cfg["main"])
                    else:
                        bot = core.api(token, "GET", "/users/@me")
                        require(bot.get("bot") is True and bot.get("id") == str(cfg["sides"][name]["bot_id"]))
                        main = core.api(token, "GET", f"/channels/{cfg['main']}")
                        require(main.get("id") == cfg["main"] and main.get("guild_id") == cfg["guild"]
                                and main.get("type") == 0 and any(
                                    entry.get("id") == cfg["guild"] and entry.get("type") == 0
                                    and int(entry.get("deny", 0)) & 1024
                                    for entry in main.get("permission_overwrites", [])))
                    return name, token
            except (Exception, SystemExit):
                pass
    raise Problem("連線失敗，請在該側設定面板核對 Bot 與私人主頻道。")


def active(cfg, token):
    got = core.api(token, "GET", f"/guilds/{cfg['guild']}/threads/active")
    require(isinstance(got.get("threads"), list))
    return {str(t["id"]): t["name"] for t in got["threads"]
            if str(t.get("parent_id")) == str(cfg["main"]) and str(t["id"]) != str(cfg.get("roster_thread"))
            and t.get("type") in (10, 11) and not (t.get("thread_metadata") or {}).get("archived")}


def notes(cfg, token):
    roster = str(cfg.get("roster_thread") or "")
    require(roster.isdigit(), "未設定共用名冊。")
    channel = core.api(token, "GET", f"/channels/{roster}")
    require(str(channel.get("parent_id")) == str(cfg["main"]) and str(channel.get("guild_id")) == str(cfg["guild"]))
    msgs = []
    cursor = ""
    for _ in range(10):
        page = core.api(token, "GET", f"/channels/{roster}/messages?limit=100" + cursor)
        require(isinstance(page, list))
        msgs.extend(page)
        if len(page) < 100:
            break
        cursor = "&before=" + str(min(int(m["id"]) for m in page))
    else:
        raise Problem("名冊串資料太多，無法確認完整名冊。")
    allowed = core._allowed(cfg) - core._humans(cfg)
    local = {str(v.get("bot_id")) for v in cfg["sides"].values() if v.get("bot_id")}
    # A plain chat line in the roster thread is never a source of membership.
    latest = {}
    for m in sorted(msgs, key=lambda m: int(m["id"])):
        author = m.get("author") or {}
        who = str(author.get("id"))
        match = re.match(r"^\[([^\[\]\r\n]+)-(codex|claude)-名冊\]→\[JJ\]：", m.get("content") or "")
        if not match or author.get("bot") is not True or m.get("webhook_id"):
            continue
        if who not in allowed | local:
            require(core._allowed(cfg), "未限制 Bot，無法確認其他電腦的名冊來源。")
            continue
        machine, side = match.groups()
        if machine == cfg.get("machine", "本機") and who != str(cfg["sides"].get(side, {}).get("bot_id")):
            raise Problem("同一電腦名稱有不同來源，請先核對。")
        latest[(who, machine, side)] = m
    return list(latest.values())


def other_rows(cfg, messages):
    rows, partial, names = [], False, set()
    for message in messages:
        remote, seen, cut = core._roster_read([message], cfg.get("machine", "本機"))
        keys = {core._fold(k) for k in remote}
        partial |= cut or bool(names.intersection(keys))
        names.update(keys)
        rows.extend(remote_entries(cfg, remote, seen))
    return rows, partial


def remote_entries(cfg, remote, seen):
    owners = {f"{m}-{side}-名冊": ts for m, side, ts in seen}
    rows = []
    for label, e in remote.items():
        if e["label"] != label or e["owner"] not in owners:
            continue
        ts = owners[e["owner"]]
        rows.append(dict(source=e["owner"].removesuffix("-名冊"), name=label, local=False,
                         unknown=e.get("threads") is None,
                         entry="", updated=time.strftime("%m/%d %H:%M", time.localtime(ts)) if ts else "未知",
                         threads=[core.MAIN if t == str(cfg["main"]) else t for t in e.get("threads") or []]))
    return rows


def view():
    cfg, data = settings(), registry()
    rows = [dict(source="本機 " + s["side"].capitalize(), name=s["label"], local=True,
                 entry=key(s), updated="本機", threads=s["threads"]) for s in data["sessions"]]
    warnings = []
    names = {}
    try:
        side, token = connect(cfg)
        with scoped(side):
            names = active(cfg, token)
        try:
            with scoped(side):
                others, partial = other_rows(cfg, notes(cfg, token))
            rows.extend(others)
            if partial:
                warnings.append("遠端名冊可能截斷或有同名衝突")
            if not others:
                warnings.append("尚無其他電腦的有效名冊")
        except Problem as exc:
            warnings.append(str(exc))
        except (Exception, SystemExit):
            warnings.append("未能更新遠端名冊")
    except (Exception, SystemExit):
        warnings.append("Discord 連線失敗，僅顯示本機")
    topics = {core.MAIN: "主頻道", **names}
    for row in rows:
        for t in row["threads"]:
            topics.setdefault(t, "未確認 · " + t)
    return dict(revision=stamp(cfg, data), rows=rows,
                topics=[dict(id=t, name=name, active=t in names or t == core.MAIN)
                        for t, name in topics.items()],
                warning="。".join(warnings), checked=time.strftime("%H:%M:%S"))


def checked_text(value, limit):
    require(isinstance(value, str) and 0 < len(value.strip()) <= limit and
            not any(unicodedata.category(c).startswith("C") for c in value),
            f"請輸入 1 至 {limit} 個字，不可有換行或控制字元。")
    return value.strip()


def sync(side, token, cfg, entry):
    """Confirm Discord contains this side's actual row. A local edit can succeed while upload fails."""
    try:
        # Validate the destination even for the Claude client. Never allow the publishing
        # fallback to read a damaged registry as an empty one and clear a valid remote note.
        owner = cfg.get("machine", "本機")
        prefix = f"[{owner}-{side}-名冊]→[JJ]："
        own = str(cfg["sides"][side]["bot_id"])
        allowed = {str(m["id"]) for m in notes(cfg, token) if str(m["author"]["id"]) == own
                   and m["content"].startswith(prefix)}
        snapshot = registry()
        require(cfg == settings() and entry in snapshot["sessions"])
        old_load, old_api = core.load, core.api
        dest = f"/channels/{cfg['roster_thread']}/messages"

        def guarded(client, method, path, body=None, files=None):
            require(client == token)
            if method != "GET":
                # Never PATCH another device's message even when both run under the same bot.
                require((method == "POST" and path == dest) or
                        (method == "PATCH" and path in {dest + "/" + mid for mid in allowed}))
                require(cfg == settings() and snapshot == registry() and body["content"].startswith(prefix))
            return old_api(client, method, path, body, files)

        try:
            core.load, core.api = registry, guarded
            core.publish_roster(side)
        finally:
            core.load, core.api = old_load, old_api
        latest = max((m for m in notes(cfg, token) if str(m["author"]["id"]) == own
                      and m["content"].startswith(prefix)), key=lambda m: int(m["id"]))
        expected = core._call_line(entry) + "｜參加 " + core._where(entry["threads"])
        expected_rows = [core._call_line(s) + "｜參加 " + core._where(s["threads"])
                         for s in registry()["sessions"] if s["side"] == side]
        actual = [line.split("｜負責：", 1)[0] for line in latest["content"].splitlines()
                  if line.startswith("- 呼叫 ")]
        return expected in expected_rows and sorted(actual) == sorted(expected_rows)
    except (Exception, SystemExit):
        return False


def update(req):
    cfg, data = settings(), registry()
    digest = stamp(cfg, data)
    require(req.get("revision") == digest, "名冊或連線設定已變更，請重新整理後再操作。")
    matches = [e for e in data["sessions"] if key(e) == req.get("entry")]
    require(len(matches) == 1, "只能變更本機目前已登記的對話。")
    row = matches[0]
    side = row["side"]
    _, token = connect(cfg, side)
    with scoped(side):
        return change(req, cfg, data, digest, row, side, token)


def change(req, cfg, data, digest, row, side, token):
    action = req.get("action")
    require(action in ("rename", "join", "part", "create", "publish"))
    if action == "create":
        title = checked_text(req.get("text"), 100)
        require(all(core._fold(n) != core._fold(title) for n in active(cfg, token).values()),
                "同名討論串已存在，請先重新整理。")
        require(stamp(settings(), registry()) == digest, "名冊已改變，請重新整理。")
        body = {"name": title, "type": 11, "auto_archive_duration": 10080}
        try:
            created = core.api(token, "POST", f"/channels/{cfg['main']}/threads", body)
            require(created.get("parent_id") == cfg["main"] and created.get("id"))
        except Exception:
            raise Problem("建立結果未確認，請先重新整理或到 Discord 查看，避免重複建立。")
        return "已建立討論串。請選擇要加入的對話，並在主頻道說明目的、負責人與完成條件。"
    if action == "rename":
        name = checked_text(req.get("text"), 40)
        require(not any(x in name for x in "<>：:"), "請勿在名牌使用括號標記或冒號。")
        try:
            codex.label(name)  # both clients must be able to address the resulting label
            core._check_label(name, side, row["session"], data)
            items = notes(cfg, token)
            require(items and not other_rows(cfg, items)[1], "無法核對完整名冊，暫不改名。")
            for msg in items:
                remote = core._roster_read([msg], cfg.get("machine", "本機"))[0]
                core._check_elsewhere(name, remote)
            require(core._fold(name) not in {core._fold(a) for a in row.get("aliases") or []},
                    "名牌與現有別名重複。")
        except (ValueError, SystemExit):
            raise Problem("名牌格式不符或已有人使用，請換一個。")
        row["label"] = name
    if action in ("join", "part"):
        topic = req.get("topic")
        require(isinstance(topic, str) and (topic == core.MAIN or topic in active(cfg, token)),
                "只能選擇本討論室仍開放的討論串。")
        if side == "codex" and topic != core.MAIN:
            codex.check_channel(token, topic)
        if action == "join":
            require(topic not in row["threads"], "已加入。")
            row["threads"].append(topic)
        else:
            require(topic in row["threads"], "尚未加入。")
            row["threads"].remove(topic)
    lock = core.try_lock(core.STATE / "registry-codex.lock") if side == "codex" else nullcontext()
    require(lock is not None, "Codex 正在修改名冊，請稍後重新整理。")
    with lock, core._RegistryLock():
        require(stamp(settings(), registry()) == digest, "有其他人更新，請先重新整理。")
        if action != "publish":
            core.save(data)
            require(registry() == data, "無法讀回寫入結果，請重新整理。")
    ok = sync(side, token, cfg, row)
    # Role ownership stays with the existing helper. A desktop edit changes no guild permissions.
    if ok:
        return "已讀回 Discord 名冊。其他電腦可重新整理查看。"
    return "本機已儲存。遠端同步未確認，請稍後按「同步名冊」。"


def main():
    install_opener(build_opener(codex.NoRedirect))
    try:
        req = json.loads(sys.stdin.buffer.readline(16384).decode("utf-8-sig"))
        message = "" if req.get("action") == "refresh" else update(req)
        try:
            result = dict(ok=True, message=message, **view())
        except (Exception, SystemExit):
            raise Problem((message or "讀取失敗。") + "請重新整理。")
    except Problem as e:
        result = dict(ok=False, message=str(e))
    except (Exception, SystemExit):
        result = dict(ok=False, message="未能確認操作結果，請先重新整理再試。")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
