"""Offline tests for the reviewed fixes (fake Discord, temp AI_ROOM_HOME)."""
import importlib, json, os, sys, tempfile, time
from pathlib import Path

home = Path(tempfile.mkdtemp(prefix="airoom-test-"))
os.environ["AI_ROOM_HOME"] = str(home)
sys.path.insert(0, sys.argv[1])
import ai_room as a
importlib.reload(a)

MAIN, T1, T2, BAD = "200000000000000001", "200000000000000003", "200000000000000006", "200000000000000009"
JJ, CL, CX = "300000000000000001", "400000000000000001", "400000000000000002"
(home / "config.json").write_text(json.dumps({
    "guild": "1", "main": MAIN, "humans": [JJ], "allow": [JJ, CL, CX], "machine": "T",
    "sides": {"claude": {"bot_id": CL, "token_file": ""}}}), "utf-8")
(home / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
    {"side": "claude", "session": "S1", "label": "Claude", "aliases": ["監督"], "threads": ["main", T1, BAD]},
]}, ensure_ascii=False), "utf-8")
a.token_for = lambda side: "tok"

msgs = {}
SHOW_T2 = False
calls = []
def msg(i, author, content, typ=0):
    return {"id": str(i), "author": {"id": author, "username": author}, "content": content, "type": typ}

def fake_api(token, method, path, body=None, files=None):
    calls.append((method, path))
    if path.startswith("/guilds/1/threads/active"):
        return {"threads": [{"id": T1, "parent_id": MAIN}] + ([{"id": T2, "parent_id": MAIN}] if SHOW_T2 else [])}
    if path.startswith("/guilds/1/roles"):
        return []
    if method == "POST":
        return {"id": "999"}
    ch = path.split("/")[2]
    if ch == BAD:
        raise RuntimeError("Discord 404: unknown channel")
    after = int(path.split("after=")[1]) if "after=" in path else None
    lst = msgs.get(ch, [])
    if after is None:
        return sorted(lst, key=lambda m: -int(m["id"]))[:1]
    return [m for m in lst if int(m["id"]) > after][:50]
a.api = fake_api

ok = True
def check(name, cond):
    global ok
    print(("PASS " if cond else "FAIL ") + name)
    ok &= cond

# parse / wakes
check("@監督幫我 wakes alias", a.wakes("@監督幫我看一下", JJ, CL, "Claude", True, ["監督"]))
check("@監督。看 wakes", a.wakes("@監督。看一下", JJ, CL, "Claude", True, ["監督"]))
check("@everyone wakes subscribers", a.wakes("@everyone 大家好", JJ, CL, "Claude", True, []))
check("[Codex]→[ClaudeX] does not prefix-match header", not a.wakes("[Codex]→[ClaudeX]：x", CX, CL, "Claude", True, []))
check("own tag skip", not a.wakes("[Claude]→[Codex]：x", CL, CL, "Claude", True, ["監督"]))

# first poll: seeds cursors (main=latest, threads), bad channel recorded, nothing delivered
base = int(a._snowflake_at(time.time())) + 1000
msgs[MAIN] = [msg(base + 1, JJ, "old")]
msgs[T1] = [msg(base + 2, CX, "[Codex]→[Claude]：old in T1")]
a.poll_once("claude")
cur = json.loads((home / "state" / "poll-cursor-claude.json").read_text())
check("cursor file saved with bad channel present", MAIN in cur and "__last_poll" in cur)
check("bad channel recorded or pruned", (home / "state" / "poll-error-claude.json").exists() or BAD not in json.loads((home / "registry.json").read_text("utf-8"))["sessions"][0]["threads"])
check("no delivery on first sight", not (home / "state" / "inbox" / "S1.jsonl").exists())

# second poll: new messages; T2 first seen with old history -> not replayed
msgs[MAIN].append(msg(base + 10, JJ, "hi all"))
msgs[MAIN].append(msg(base + 11, CL, "12-01 新串", typ=18))              # system: thread created
msgs[MAIN].append(msg(base + 12, JJ, "回覆一下", typ=19))                 # reply without text mention
msgs[MAIN].append(msg(base + 13, JJ, "!名冊"))                            # command
msgs[T1].append(msg(base + 14, CX, "[Codex]→[監督]：to alias"))
msgs[T2] = [msg(200000000000000006 + 5, CX, "[Codex]→[Claude]：very old in T2")]
SHOW_T2 = True
a.poll_once("claude")
items = a.take_inbox("S1")
ids = sorted(i["id"] for i in items)
check("JJ hi delivered", str(base + 10) in ids)
check("system notice skipped", str(base + 11) not in ids)
check("plain reply from JJ delivered (subscriber)", str(base + 12) in ids)
check("command not delivered", str(base + 13) not in ids)
check("alias in T1 delivered", str(base + 14) in ids)
check("old T2 history not replayed on first sight", all(i["channel"] != T2 for i in items))
check("command answered once (POST)", sum(1 for c in calls if c[0] == "POST" and c[1].endswith("/messages") and "200000000000000001" in c[1]) >= 1)

# THE DIRECT NAME (the owner's decision of 12-26): an Agent's message that writes a conversation's
# tag or alias reaches it outside its threads too; a role or the Bot named by an Agent does not. The
# owner can call a conversation outside its threads as before.
msgs[T2].append(msg(base + 20, CX, "[Codex]→[Claude]：new in T2"))
a._guild_roles = lambda *_: {T2: {"name": "Claude", "tag": True, "bot": ""}}
msgs[T2].extend([
    msg(base + 21, CX, "[Codex]→[監督]：alias in T2"),
    msg(base + 22, CX, "[JJ]→[Claude]：only the actual author determines owner status"),
    {**msg(base + 23, CX, f"<@&{T2}> tag role"), "mention_roles": [T2]},
    msg(base + 24, CX, f"<@{CL}> bot with no subscribers"),
])
a.poll_once("claude")
crossed = a.take_inbox("S1")
check("an Agent's message naming it by tag or alias reaches it in a thread it has not joined; a role or the Bot does not",
      [i["id"] for i in crossed] == [str(base + 20), str(base + 21), str(base + 22)])
check("as an Agent's message, whoever its header says wrote it", all(i.get("human") is False for i in crossed))
msgs[T2].append(msg(base + 25, JJ, "@Claude owner call in T2"))
a.poll_once("claude")
check("owner may name a conversation across threads", [i["id"] for i in a.take_inbox("S1")] == [str(base + 25)])

# mention of another bot written in text: not for us; reply-ping ignored
msgs[MAIN].append(msg(base + 30, JJ, f"<@{CX}> 在嗎?"))
msgs[MAIN].append(msg(base + 31, JJ, f"<@{CL}> 你在嗎?"))
a.poll_once("claude")
ids = [i["id"] for i in a.take_inbox("S1")]
check("@Codex not delivered to Claude", str(base + 30) not in ids)
check("@Claude delivered", str(base + 31) in ids)

# leftover .taking recovered
(home / "state" / "inbox").mkdir(parents=True, exist_ok=True)
(home / "state" / "inbox" / "S1.jsonl.123.taking").write_text(json.dumps({"channel": MAIN, "main": True, "id": "7", "from": "x", "tag": ""}) + "\n", "utf-8")
check("leftover taking recovered", [i["id"] for i in a.take_inbox("S1")] == ["7"])

# label checks
class A: pass
args = A(); args.action = "register"; args.side = "claude"; args.session = "S9"; args.label = "監督"; args.threads = "main"; args.note = ""
try:
    a.cmd_roster(args); check("alias label rejected", False)
except SystemExit:
    check("alias label rejected", True)
args.label = "全部"
try:
    a.cmd_roster(args); check("全部 rejected", False)
except SystemExit:
    check("全部 rejected", True)

print("ALL OK" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)  # a failed check fails the run, also for a caller that reads only the exit code
