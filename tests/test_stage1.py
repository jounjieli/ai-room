"""Offline tests for stage 1 (fake Discord, temp AI_ROOM_HOME). argv[1] = folder holding ai_room.py."""
import json, os, re, sys, tempfile, time
from pathlib import Path

home = Path(tempfile.mkdtemp(prefix="airoom-s1-"))
os.environ["AI_ROOM_HOME"] = str(home)
sys.path.insert(0, sys.argv[1])
import ai_room as a

MAIN, T1, T3, ROSTER = "200000000000000001", "200000000000000003", "200000000000000004", "200000000000000002"
JJ, CL, CX, DW = "300000000000000001", "400000000000000001", "400000000000000002", "400000000000000003"
S1, S2 = "S1", "S2"


def set_cfg(limits):
    (home / "config.json").write_text(json.dumps({
        "guild": "1", "main": MAIN, "humans": [JJ], "allow": [JJ, CL, CX, DW], "machine": "T",
        "roster_thread": ROSTER, "limits": limits,
        "sides": {"claude": {"bot_id": CL, "token_file": ""}, "codex": {"bot_id": CX, "token_file": ""}}}), "utf-8")


set_cfg({"per_30min": 5, "day_warn": 100, "day_pause": 200})
(home / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
    {"side": "claude", "session": S1, "label": "Claude", "threads": ["main", T1, T3], "note": "主對話"},
    {"side": "codex", "session": S2, "label": "Codex", "threads": ["main", T1]},
]}, ensure_ascii=False), "utf-8")
a.token_for = lambda side: "tok"

msgs, posts, patches = {MAIN: [], T1: [], T3: [], ROSTER: []}, [], []
FAIL = {"post": 0}
ROLES, ROLE_SEQ, ROLE_GETS = [], [900], [0]
ACTIVE = [T1, T3]
now = time.time()


def idat(t, k):
    return str(int(a._snowflake_at(t)) + k)


def msg(i, author, content, typ=0):
    return {"id": str(i), "author": {"id": author, "username": author}, "content": content, "type": typ,
            "timestamp": "2026-01-01T00:00:00.000000+00:00"}


def fake_api(token, method, path, body=None, files=None):
    if path.startswith("/guilds/1/threads/active"):
        return {"threads": [{"id": t, "parent_id": MAIN, "name": "串" + t[-3:]} for t in ACTIVE]}
    if path == "/guilds/1/roles":
        if method == "POST":
            ROLE_SEQ[0] += 1
            ROLES.append({"id": str(ROLE_SEQ[0]), "name": body["name"], "permissions": body.get("permissions", "0"),
                          "mentionable": body.get("mentionable", False)})
            return ROLES[-1]
        ROLE_GETS[0] += 1
        return list(ROLES)
    m = re.match(r"/guilds/1/roles/(\d+)$", path)
    if m and method == "DELETE":
        ROLES[:] = [r for r in ROLES if r["id"] != m.group(1)]
        return None
    m = re.match(r"/channels/(\d+)/messages(?:/(\d+))?(?:\?(.*))?$", path)
    if m:
        ch, mid, q = m.groups()
        if method == "POST":
            if FAIL["post"] > 0:
                FAIL["post"] -= 1
                raise RuntimeError("Discord 500")
            posts.append((ch, body))
            return {"id": "9" * 19}
        if method == "PATCH":
            patches.append((ch, mid, body))
            return {"id": mid}
        params = dict(kv.split("=") for kv in (q or "").split("&") if kv)
        if FAIL.get("get_any", {}).get(ch, 0) > 0:
            FAIL["get_any"][ch] -= 1
            raise RuntimeError("Discord 503: upstream")
        if "after" in params and FAIL.get("get", {}).get(ch, 0) > 0:
            FAIL["get"][ch] -= 1
            raise RuntimeError("Discord 503: upstream")
        lim = int(params.get("limit", 50))
        lst = sorted(msgs.get(ch, []), key=lambda x: int(x["id"]))
        if "after" in params:
            return [x for x in lst if int(x["id"]) > int(params["after"])][:lim]
        return list(reversed(lst))[:lim]
    m = re.match(r"/channels/(\d+)$", path)
    if m:
        return {"id": m.group(1), "parent_id": MAIN, "name": "x", "thread_metadata": {"archived": False}}
    raise RuntimeError("unexpected " + path)


a.api = fake_api
ok = True


def check(name, cond):
    global ok
    print(("PASS " if cond else "FAIL ") + name)
    ok &= bool(cond)


def ctl(side="claude"):
    return json.loads((home / "state" / f"control-{side}.json").read_text("utf-8")) if (home / "state" / f"control-{side}.json").exists() else {}


def said(text):
    return [b["content"] for _, b in posts if text in b["content"]]


def ids(items):
    return [i["id"] for i in items]


# seed positions for both sides
a.poll_once("claude"); a.poll_once("codex")
roster_posts = [b["content"] for ch, b in posts if ch == ROSTER]
check("roster note shows what to type", any("呼叫 @Claude｜參加" in c and "要叫誰" in c and "最後在線" in c and "｜負責：主對話" in c for c in roster_posts))
posts.clear()

# A. two-hour-old burst and an old query: delivered / ignored, never a pause
old = now - 7200
for k in range(10):
    msgs[T1].append(msg(idat(old, k + 1), CX, "[Codex]→[Claude]：old"))
msgs[MAIN].append(msg(idat(old, 50), JJ, "!名冊"))
a.poll_once("claude")
check("old burst is all delivered", len(a.take_inbox(S1)) == 10)
check("old burst does not pause", not ctl().get("paused"))
check("query asked long ago is not answered late", not said("登記的對話"))

# B. a query is answered once per computer, with the new wording
msgs[MAIN].append(msg(idat(now, 1), JJ, "!名冊"))
a.poll_once("claude"); a.poll_once("codex")
ans = said("登記的對話")
check("query answered exactly once by two sides", len(ans) == 1)
check("answer shows what to type", ans and "呼叫 @Claude（claude）" in ans[0] and "呼叫 @Codex（codex）" in ans[0])
msgs[MAIN].append(msg(idat(now, 2), JJ, "！名冊"))
a.poll_once("codex"); a.poll_once("claude")
check("full-width ！ query answered once, and wakes nobody", len(said("登記的對話")) == 2 and not a.take_inbox(S1) and not a.take_inbox(S2))
posts.clear()

# C. !停 holds back AI messages sent after it (any thread), not ones before it, never JJ's own
msgs[T1].append(msg(idat(now, 9), CX, "[Codex]→[Claude]：before stop"))
msgs[MAIN].append(msg(idat(now, 10), JJ, "!停"))
msgs[T1].append(msg(idat(now, 11), CX, "[Codex]→[Claude]：after stop"))
msgs[MAIN].append(msg(idat(now, 12), JJ, "@Claude 你還在嗎"))
a.poll_once("claude"); a.poll_once("codex")
got = ids(a.take_inbox(S1))
check("message before !停 delivered", idat(now, 9) in got)
check("AI message after !停 held back", idat(now, 11) not in got)
check("JJ's own message still wakes while stopped", idat(now, 12) in got)
check("!停 acknowledged once", len(said("已暫停")) == 1)
check("stop state on both sides", ctl().get("stop") is True and ctl("codex").get("stop") is True)
check("!停 itself wakes nobody", idat(now, 10) not in got and not a.take_inbox(S2))
posts.clear()

# D. !繼續 points each conversation at what it missed, then things flow again
#    (typed with the full-width ！ of a Chinese input method: must count all the same)
msgs[T1].append(msg(idat(now, 13), CX, "[Codex]→[Claude]：still stopped"))
msgs[MAIN].append(msg(idat(now, 14), JJ, "！繼續 "))
msgs[T1].append(msg(idat(now, 15), CX, "[Codex]→[Claude]：after continue"))
a.poll_once("claude")
items = a.take_inbox(S1)
pointer = [i for i in items if i["channel"] == T1 and i.get("n")]
check("missed pointer covers both held messages", pointer and pointer[0]["id"] == idat(now, 13) and pointer[0]["n"] == 2)
check("!繼續 wakes the conversation that missed something", idat(now, 14) in ids(items))
check("message after !繼續 delivered", idat(now, 15) in ids(items))
check("stop cleared", ctl().get("stop") is False and not ctl().get("missed"))
check("summary counts the missed ones", "2 則" in a.summary([pointer[0]]))
posts.clear()

# E. a runaway: more than 5 AI messages in 30 minutes pauses that conversation and @s JJ
for k in range(7):
    msgs[T1].append(msg(idat(now, 20 + k), CX, f"[Codex]→[Claude]：loop {k}"))
msgs[MAIN].append(msg(idat(now, 30), JJ, "@Claude 看一下"))
a.poll_once("claude")
got = ids(a.take_inbox(S1))
check("first messages up to the limit delivered", all(idat(now, 20 + k) in got for k in range(4)))
check("messages over the limit held back", all(idat(now, 20 + k) not in got for k in range(4, 7)))
check("JJ still gets through a paused conversation", idat(now, 30) in got)
note = [(ch, b) for ch, b in posts if "超過上限" in b["content"]]
check("one pause notice, in that thread, with a real @JJ",
      len(note) == 1 and note[0][0] == T1 and f"<@{JJ}>" in note[0][1]["content"]
      and note[0][1]["allowed_mentions"].get("users") == [JJ] and "30 分鐘內收到第 6 則 AI 的訊息，超過上限 5 則" in note[0][1]["content"])
check("paused only that conversation", S1 in ctl().get("paused", {}) and not ctl("codex").get("paused"))
posts.clear()

# F. !繼續 gives a fresh budget
msgs[MAIN].append(msg(idat(now, 40), JJ, "!繼續"))
msgs[T1].append(msg(idat(now, 41), CX, "[Codex]→[Claude]：ok"))
a.poll_once("claude")
items = a.take_inbox(S1)
check("after !繼續: pointer for 3 missed, then normal delivery",
      any(i.get("n") == 3 for i in items) and idat(now, 41) in ids(items) and not ctl().get("paused"))
posts.clear()

# G. daily numbers: a warning first (no pause), a pause later
set_cfg({"per_30min": 1000, "day_warn": 3, "day_pause": 6})
for k in range(8):
    msgs[T1].append(msg(idat(now, 50 + k), CX, f"[Codex]→[Claude]：day {k}"))
a.poll_once("claude")
got = ids(a.take_inbox(S1))
check("daily warning said once, without pausing", len(said("提醒：")) == 1 and idat(now, 53) in got)
# one was already counted after the last !繼續, so the 7th of the day is the one with offset 55
check("daily pause at the higher number", len(said("一天內收到第 7 則 AI 的訊息，超過上限 6 則")) == 1 and idat(now, 55) not in got and idat(now, 54) in got)
msgs[MAIN].append(msg(idat(now, 60), JJ, "!繼續"))
a.poll_once("claude"); a.take_inbox(S1); posts.clear()

# H. a notice Discord refuses is sent on the next poll
set_cfg({"per_30min": 1, "day_warn": 100, "day_pause": 200})
msgs[T1].append(msg(idat(now, 70), CX, "[Codex]→[Claude]：a"))
msgs[T1].append(msg(idat(now, 71), CX, "[Codex]→[Claude]：b"))
FAIL["post"] = 1
a.poll_once("claude")
check("refused notice is kept", len(ctl().get("notices", [])) == 1 and not said("超過上限"))
a.poll_once("claude")
check("kept notice goes out next time", len(said("超過上限")) == 1 and not ctl().get("notices"))
msgs[MAIN].append(msg(idat(now, 80), JJ, "!繼續"))
a.poll_once("claude"); a.take_inbox(S1); posts.clear()
set_cfg({"per_30min": 1000, "day_warn": 1000, "day_pause": 2000})

# L. one thread with a long backlog must not let later messages elsewhere jump the queue
for k in range(260):
    msgs[T3].append(msg(idat(now, 1000 + k), CX, f"[Codex]→[JJ]：{k}"))
msgs[MAIN].append(msg(idat(now, 2000), JJ, "@Claude late"))
a.poll_once("claude")
check("later message waits while a backlog is being read", idat(now, 2000) not in ids(a.take_inbox(S1)))
a.poll_once("claude")
check("then it is delivered", idat(now, 2000) in ids(a.take_inbox(S1)))

# M. a channel Discord cannot serve right now may hide a !停: deliver nothing until it reads again
msgs[T1].append(msg(idat(now, 2100), CX, "[Codex]→[Claude]：while main is down"))
FAIL["get"] = {MAIN: 1}
a.poll_once("claude")
check("nothing delivered while a channel cannot be read", not a.take_inbox(S1))
a.poll_once("claude")
check("delivered once it reads again", idat(now, 2100) in ids(a.take_inbox(S1)))
msgs[T1].append(msg(idat(now, 2101), CX, "[Codex]→[Claude]：main still down"))
FAIL["get"] = {MAIN: 1}
cur_file = home / "state" / "poll-cursor-claude.json"
cur = json.loads(cur_file.read_text("utf-8")); cur["__held_since"] = time.time() - 400
cur_file.write_text(json.dumps(cur), "utf-8")
a.poll_once("claude")
check("after five minutes it goes on without the broken channel", idat(now, 2101) in ids(a.take_inbox(S1)))
a.poll_once("claude")
check("the hold is forgotten after a clean round", "__held_since" not in json.loads(cur_file.read_text("utf-8")))

# N. a side that starts fresh still obeys a !停 given before it started
msgs[MAIN].append(msg(idat(now, 2200), JJ, "!停"))
a.poll_once("claude")
(home / "state" / "control-codex.json").unlink()
cx_file = home / "state" / "poll-cursor-codex.json"
cur = json.loads(cx_file.read_text("utf-8")); cur[MAIN] = idat(now, 2200)  # already past the !停
cx_file.write_text(json.dumps(cur), "utf-8")
msgs[T1].append(msg(idat(now, 2201), CL, "[Claude]→[Codex]：after stop"))
a.poll_once("codex"); a.poll_once("codex")
check("a fresh side finds the earlier !停", ctl("codex").get("stop") is True and idat(now, 2201) not in ids(a.take_inbox(S2)))
msgs[MAIN].append(msg(idat(now, 2210), JJ, "!繼續"))
a.poll_once("claude"); a.poll_once("codex")
check("the pointer names the !繼續 it belongs to", any(i.get("resume_id") == idat(now, 2210) for i in a.take_inbox(S2)))
a.take_inbox(S1); posts.clear()

# O. an answer Discord refuses is kept and sent once
msgs[MAIN].append(msg(idat(now, 2300), JJ, "!誰"))
FAIL["post"] = 1
a.poll_once("claude")
check("refused answer is kept", not said("有參加的對話") and len(ctl().get("notices", [])) == 1)
a.poll_once("codex"); a.poll_once("claude")
check("kept answer is sent once, not twice", len(said("有參加的對話")) == 1)
posts.clear()

# P. messages read late: no 30-minute pause, but the daily number still holds
c, sx = {}, {"session": "SX", "label": "X"}
cfgx = {"machine": "T", "humans": [JJ], "limits": {"per_30min": 2, "day_warn": 100, "day_pause": 4}}
res = [a._allow_ai("tok", cfgx, c, sx, T1, msg(idat(now - 7200, k), CX, "x")) for k in range(1, 7)]
check("late messages: rate ignored, daily pause kept", res == [True] * 4 + [False] * 2 and "SX" in c.get("paused", {}))
posts.clear()

# Q. catching up on a !停 that JJ has already undone: applied, but only the newest is announced
msgs[MAIN].append(msg(idat(now, 2400), JJ, "!停"))
msgs[MAIN].append(msg(idat(now, 2401), JJ, "！繼續"))
a.poll_once("claude")
check("only the newest switch is announced", not said("已暫停") and len(said("已恢復")) == 1 and ctl().get("stop") is False)
a.take_inbox(S1); posts.clear()

# R. what a conversation has already read by itself does not wake it again later
msgs[T1].append(msg(idat(now, 2500), CX, "[Codex]→[Claude]：an earlier one that read --limit 1 never showed"))
msgs[T1].append(msg(idat(now, 2501), CX, "[Codex]→[Claude]：the newest, shown by read"))
a._mark_read(S1, T1, [idat(now, 2501)])
before_count = len(ctl().get("wakes", {}).get(S1, []))
a.poll_once("claude")
got = ids(a.take_inbox(S1))
check("only the message read actually showed is skipped; the earlier unread one still arrives", idat(now, 2501) not in got and idat(now, 2500) in got)
check("and it is not counted against the budget", len(ctl().get("wakes", {}).get(S1, [])) == before_count + 1)
posts.clear()
# U. a pointer to messages missed in a pause goes away once read has shown all of them
#    (Codex keeps its inbox between turns: a pointer that stayed would wake it on every new turn)
box = a.inbox_path("SU"); box.parent.mkdir(parents=True, exist_ok=True)
rows = [{"channel": T1, "main": False, "id": "30", "from": "暫停期間的訊息", "tag": "", "n": 2, "ids": ["20", "30"], "resume_id": "40"},
        {"channel": T1, "main": False, "id": "55", "from": "暫停期間的訊息", "tag": "", "n": 1},            # older form
        {"channel": T3, "main": False, "id": "77", "from": "暫停期間的訊息", "tag": "", "n": 1, "ids": ["77"], "resume_id": "80"}]
box.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", "utf-8")
a._mark_read("SU", T1, ["30"])
left = [json.loads(x) for x in box.read_text("utf-8").splitlines()]
check("a pointer shrinks to what is still unread", any(r.get("ids") == ["20"] and r["n"] == 1 and r["resume_id"] == "40" for r in left) and len(left) == 3)
a._mark_read("SU", T1, ["20", "55"])
left = [json.loads(x) for x in box.read_text("utf-8").splitlines()]
check("and is gone when everything it pointed at was shown (older form too); other threads untouched",
      [r["channel"] for r in left] == [T3])
msgs[T1].append(msg(idat(now, 2550), JJ, "!停")); msgs[T1].append(msg(idat(now, 2551), CX, "[Codex]→[Claude]：held"))
msgs[T1].append(msg(idat(now, 2552), JJ, "!繼續"))
a.poll_once("claude")
ptr = [i for i in a.take_inbox(S1) if i.get("n")]
check("a new pointer lists the exact messages it stands for", ptr and ptr[0].get("ids") == [idat(now, 2551)])
posts.clear()
# S. a role named like a tag, picked from Discord's @ menu, addresses that conversation
TAG = {"permissions": "0", "mentionable": True}
ROLES[:] = [{"id": "778", "name": "game", **TAG}, {"id": "779", "name": "Bot Codex", "managed": True, "tags": {"bot_id": CX}},
            {"id": "780", "name": "Codex", "permissions": "8", "mentionable": True}]  # a real role called Codex
(home / "state" / "role-bots.json").unlink(missing_ok=True)
a._guild_roles("tok")                                # the cache is now seconds old...
ROLES.append({"id": "777", "name": "Claude", **TAG})  # ...and a tag role is made right after
T4 = "200000000000000005"
ACTIVE.append(T4); msgs[T4] = []
a.poll_once("claude"); a.poll_once("codex")  # first sight of the new thread
m1 = msg(idat(now, 2600), JJ, "<@&777> 幫我看一下"); m1["mention_roles"] = ["777"]
m2 = msg(idat(now, 2601), JJ, "<@&778> 開團"); m2["mention_roles"] = ["778"]
m3 = msg(idat(now, 2602), JJ, "<@&780> 管理員看一下"); m3["mention_roles"] = ["780"]
m4 = msg(idat(now, 2603), JJ, "<@&999> 不存在的"); m4["mention_roles"] = ["999"]
m5 = msg(idat(now, 2604), JJ, "<@&999> 再一次"); m5["mention_roles"] = ["999"]
msgs[T4] += [m1, m2, m3, m4, m5]
gets_before = ROLE_GETS[0]
a.poll_once("claude"); a.poll_once("codex")
got1, got2 = ids(a.take_inbox(S1)), ids(a.take_inbox(S2))
check("a tag role wakes that conversation, even in a thread it has not joined", idat(now, 2600) in got1)
check("and nobody else", idat(now, 2600) not in got2)
check("an unrelated role wakes nobody", idat(now, 2601) not in got1 + got2)
check("a real role that shares a tag name is not taken for the tag", idat(now, 2602) not in got1 + got2)
check("a role made seconds ago is looked up at once; a missing id only once", ROLE_GETS[0] - gets_before <= 4)
posts.clear()

# J. tags used on other computers
msgs[ROSTER] = [
    msg(idat(now, 3001), DW, "[PC2-codex-名冊]→[JJ]：PC2 的 Codex 對話｜最後在線 12-01 17:00\n要叫誰：…\n- 呼叫 @Codex-任務A（別名 @OD、@舊名）｜參加 x｜負責：y"),
    msg(idat(now, 3002), DW, "[OLD-claude-名冊]→[JJ]：OLD 的 claude 對話（更新於 12-01 16:03）\n- [Claude-舊]（舊名 監督） 參加 x；負責：y"),
    msg(idat(now, 3003), CL, "[T-claude-名冊]→[JJ]：T 的 Claude 對話\n- 呼叫 @Claude｜參加 x"),
]
others = a._labels_elsewhere("claude")
check("reads other computers' tags and aliases, both formats",
      set(others) == {"Codex-任務A", "OD", "舊名", "Claude-舊", "監督"} and others["OD"] == "PC2-codex-名冊")
check("own computer's tags are not 'elsewhere'", "Claude" not in others)
try:
    a._check_elsewhere("Codex-任務A", others)
    check("a chosen tag used elsewhere is refused", False)
except SystemExit:
    check("a chosen tag used elsewhere is refused", True)
check("an automatic tag gets this computer's name", a._check_elsewhere("Codex-任務A", others, auto=True) == "Codex-任務A-T")
check("a free tag passes", a._check_elsewhere("Claude-品牌", others) == "Claude-品牌")


class A:
    pass


args = A(); args.side = "claude"; args.session = "S9"; args.label = "OD"; args.threads = "main"
args.new_thread = None; args.note = ""; args.quiet = True
try:
    a.cmd_join_room(args)
    check("join-room refuses an alias used on another computer", False)
except SystemExit:
    check("join-room refuses an alias used on another computer", True)
args.label = "Claude-新"
a.cmd_join_room(args)
check("join-room accepts a free tag", any(s["label"] == "Claude-新" for s in a.load()["sessions"]))

# K. send --ping
posts.clear()
s = A(); s.side = "claude"; s.as_label = "Claude"; s.raw = False; s.thread = "main"; s.text = "要你決定：A 或 B"
s.to = "JJ"; s.file = None; s.reply = None; s.ping = True
a.cmd_send(s)
check("--ping adds a real @JJ", posts and posts[-1][1]["content"].endswith(f"<@{JJ}>") and posts[-1][1]["allowed_mentions"].get("users") == [JJ])
s.ping = False
a.cmd_send(s)
check("no ping by default", f"<@{JJ}>" not in posts[-1][1]["content"] and "users" not in posts[-1][1]["allowed_mentions"])

# T. the computer that manages roles keeps one per tag, and only ever removes its own
cfgj = json.loads((home / "config.json").read_text("utf-8")); cfgj["manage_roles"] = "claude"
(home / "config.json").write_text(json.dumps(cfgj), "utf-8")
a.sync_roles("codex", force=True)
check("the side that is not the manager never touches roles", sorted(r["name"] for r in ROLES) == sorted(["Claude", "Codex", "Bot Codex", "game"]))
a.sync_roles("claude", force=True)
names = [r["name"] for r in ROLES]
check("a role for every tag on every computer, none twice",
      {"Claude", "Claude-新", "Codex-任務A", "OD", "Claude-舊"} <= set(names) and names.count("Claude") == 1)
check("a tag whose name a real role already has gets no second role, and is reported",
      names.count("Codex") == 1 and json.loads((home / "state" / "roles-sync.json").read_text("utf-8")).get("conflicts") == ["Codex"])
reg = a.load(); reg["sessions"] = [x for x in reg["sessions"] if x["label"] != "Claude-新"]; a.save(reg)
a.sync_roles("claude", force=True)
names = {r["name"] for r in ROLES}
check("a tag that left loses its role; roles made by others stay", "Claude-新" not in names and {"Claude", "game", "Bot Codex"} <= names)
before_roles = sorted(r["name"] for r in ROLES)
FAIL["get_any"] = {ROSTER: 1}
a.sync_roles("claude", force=True)
check("if the roster cannot be read, no role is removed",
      sorted(r["name"] for r in ROLES) == before_roles and "error" in json.loads((home / "state" / "roles-sync.json").read_text("utf-8")))

# V. a new conversation gets its @ menu entry right away, not at the next regular round
time.sleep(1.1)
reg = a.load(); reg["sessions"].append({"side": "codex", "session": "S7", "label": "Codex-剛加入", "threads": ["main"]}); a.save(reg)
a.poll_once("claude")
check("joined on this computer (roster file changed): role made on the next poll", "Codex-剛加入" in {r["name"] for r in ROLES})
msgs[ROSTER].append(msg(idat(now, 3100), DW, "[PC2-codex-名冊]→[JJ]：PC2 的 Codex 對話｜最後在線 12-01 18:00\n要叫誰：…\n- 呼叫 @Codex-任務A｜參加 x\n- 呼叫 @PC2-訓練｜參加 x"))
msgs[MAIN].append(msg(idat(now, 3101), DW, "[PC2-訓練]→[JJ]：PC2 的 codex 對話加入討論，名牌 PC2-訓練，參加 主頻道。"))
a.poll_once("claude")
check("joined on another computer (its notice seen): role made at once", "PC2-訓練" in {r["name"] for r in ROLES})
# W. a slash command answered by the trusted helper bot counts as said by JJ; nothing else of that kind does
def slash(i, bot, content, user=JJ):
    m = msg(i, bot, content, typ=20)
    m["interaction_metadata"] = {"user": {"id": user, "username": "owner"}}
    return m

msgs[MAIN].append(slash(idat(now, 4000), CL, "!停"))
a.poll_once("claude")
check("without relay_bots, a slash answer is not trusted", ctl().get("stop") is False)
cfgj = json.loads((home / "config.json").read_text("utf-8")); cfgj["relay_bots"] = [CL]
(home / "config.json").write_text(json.dumps(cfgj), "utf-8")
msgs[MAIN] += [slash(idat(now, 4001), CL, "!停"),
               slash(idat(now, 4002), CX, "!繼續"),            # answered by a bot that is not the helper
               slash(idat(now, 4003), CL, "!繼續", user="999")]  # invoked by someone who is not JJ
a.poll_once("claude")
check("/停 through the helper stops; the two that should not count do not undo it", ctl().get("stop") is True and ctl().get("cmd") == idat(now, 4001))
call = slash(idat(now, 4004), CL, "<@&777> 透過斜線指令叫你"); call["mention_roles"] = ["777"]
msgs[T4].append(call)
msgs[T1].append(msg(idat(now, 4005), CX, "[Codex]→[Claude]：held while stopped"))
a.poll_once("claude")
got = ids(a.take_inbox(S1))
check("/叫 through the helper reaches the conversation even while stopped, like JJ's own words", idat(now, 4004) in got and idat(now, 4005) not in got)
msgs[T4].append(slash(idat(now, 4007), CL, f"[JJ]→[Claude]：<@{CX}> 這段只是內容"))
a.poll_once("claude"); a.poll_once("codex"); a.poll_once("codex")
check("/叫 in header form: only the named conversation, a bot mentioned in the text is not addressed",
      any(i["channel"] == T4 for i in a.take_inbox(S1)) and not any(i["channel"] == T4 for i in a.take_inbox(S2)))
msgs[MAIN].append(slash(idat(now, 4010), CL, "!繼續"))
a.poll_once("claude")
check("/繼續 through the helper resumes", ctl().get("stop") is False and any(i.get("n") for i in a.take_inbox(S1)))
import contextlib, io
shown = io.StringIO()
r = A(); r.side = "claude"; r.thread = "main"; r.limit = 5; r.session = None
with contextlib.redirect_stdout(shown):
    a.cmd_read(r)
check("read shows a relayed command as the owner's own words, naming the bot that carried it", "本人，由" in shown.getvalue() and "斜線指令代發" in shown.getvalue())
print("ALL OK" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)  # a failed check fails the run, also for a caller that reads only the exit code
