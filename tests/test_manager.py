"""Offline tests for ai_room_manager.py (fake Discord). argv[1] = folder holding the programs."""
import json, os, re, sys, tempfile, time
from pathlib import Path

home = Path(tempfile.mkdtemp(prefix="airoom-mgr-"))
os.environ["AI_ROOM_HOME"] = str(home)
sys.path.insert(0, sys.argv[1])
import ai_room as a
import ai_room_manager as mgr

MAIN, T1, ROSTER = "200000000000000001", "200000000000000003", "200000000000000002"
JJ, CL, CX, OTHER = "300000000000000001", "400000000000000001", "400000000000000002", "111111111111111111"
cfg = {"guild": "1", "main": MAIN, "humans": [JJ], "allow": [JJ, CL, CX], "machine": "PC1",
       "roster_thread": ROSTER, "sides": {"claude": {"bot_id": CL, "token_file": ""}}}
(home / "config.json").write_text(json.dumps(cfg), "utf-8")

now = time.time()
stamp = lambda t: time.strftime("%m-%d %H:%M", time.localtime(t))
msgs = {
    ROSTER: [
        {"id": "10", "author": {"id": CL}, "content": f"[PC1-claude-名冊]→[JJ]：PC1 的 Claude 對話｜最後在線 {stamp(now - 180)}\n要叫誰：…\n- 呼叫 @Claude｜參加 <#{MAIN}>、<#{T1}>｜負責：監督"},
        {"id": "11", "author": {"id": CX}, "content": f"[PC1-codex-名冊]→[JJ]：PC1 的 Codex 對話｜最後在線 {stamp(now - 60)}\n要叫誰：…\n- 呼叫 @Codex（別名 @舊）｜參加 <#{MAIN}>"},
        {"id": "12", "author": {"id": CX}, "content": f"[PC2-codex-名冊]→[JJ]：PC2 的 Codex 對話｜最後在線 {stamp(now - 3 * 3600)}\n要叫誰：…\n- 呼叫 @PC2-訓練｜參加 <#{T1}>｜負責：訓練"},
    ],
    MAIN: [
        {"id": "20", "author": {"id": CX}, "content": "[Codex]→[JJ]：要你決定 A 或 B <@%s>" % JJ, "mentions": [{"id": JJ}]},
        {"id": "21", "author": {"id": JJ}, "content": "選 A"},
        {"id": "22", "author": {"id": CX}, "content": "[Codex]→[JJ]：一般回報，沒有 @"},
    ],
    T1: [
        {"id": "30", "author": {"id": JJ}, "content": "開始吧"},
        {"id": "31", "author": {"id": CL}, "content": "[Claude]→[JJ]：卡住了，要你決定 <@%s>" % JJ, "mentions": [{"id": JJ}]},
    ],
}
sent = []


def fake_api(token, method, path, body=None, files=None):
    if path.startswith("/guilds/1/threads/active"):
        return {"threads": [{"id": T1, "parent_id": MAIN, "name": "任務"}, {"id": ROSTER, "parent_id": MAIN, "name": "名冊"}]}
    if path == "/guilds/1/roles":
        return [{"id": "777", "name": "Claude", "permissions": "0", "mentionable": True},
                {"id": "778", "name": "PC2-訓練", "permissions": "0", "mentionable": True}]
    m = re.match(r"/channels/(\d+)/messages", path)
    if m and method == "GET":
        return list(reversed(msgs.get(m.group(1), [])))
    sent.append((method, path, body))
    return {}


a.api = fake_api
mgr.room.api = fake_api
ok = True


def check(name, cond):
    global ok
    print(("PASS " if cond else "FAIL ") + name)
    ok &= bool(cond)


text = mgr.say_roster("tok", cfg)
check("roster: all three computers/sides, with how long ago", "PC1 的 Claude" in text and "PC1 的 Codex" in text and "PC2 的 Codex" in text and "3 分鐘前在線" in text)
check("roster: a tag with a role is a clickable mention, one without is plain", "<@&777>" in text and "@Codex｜" in text and "<@&778>" in text)
check("roster: a computer silent for hours is flagged", re.search(r"PC2 的 Codex\*\*（約 3 小時前在線）.*超過一小時", text) is not None
      and "PC1 的 Claude**（3 分鐘前在線）\n" in text)
text = mgr.say_threads("tok", cfg)
check("threads: who is where (computers in name order), roster thread left out",
      f"<#{T1}>：<@&777>、<@&778>" in text and ROSTER not in text and "（主頻道）：<@&777>、@Codex" in text)
check("who: only those in this thread", "<@&778>（PC2）｜訓練" in mgr.say_who("tok", cfg, T1) and "@Codex" not in mgr.say_who("tok", cfg, T1))
text = mgr.say_waiting("tok", cfg)
check("waiting: a ping after JJ's last word counts; one he answered, or a report without @, does not",
      f"/{T1}/31" in text and f"/{MAIN}/20" not in text and f"/{MAIN}/22" not in text)
msgs[T1].append({"id": "32", "author": {"id": JJ}, "content": "好"})
check("waiting: nothing left once he has spoken there", mgr.say_waiting("tok", cfg).startswith("沒有在等你的事"))

# Discord names the command of an interaction by its id too: only one this program took as its own is answered
mgr._OURS["ids"].update({c["name"]: str(7000 + i) for i, c in enumerate(mgr.COMMANDS)})  # as if registered in this run


def cid(name):
    return mgr._OURS["ids"].get(name, "0")


sent.clear()
mgr.handle("tok", cfg, CL, {"type": 2, "id": "900", "token": "itok", "channel_id": T1, "data": {"name": "誰", "id": cid("誰")}, "member": {"user": {"id": JJ}}})
check("a command from JJ: acknowledged at once, privately, then filled in",
      [s[0] for s in sent] == ["POST", "PATCH"] and sent[0][2] == {"type": 5, "data": {"flags": 64}}
      and "/webhooks/%s/itok/messages/@original" % CL in sent[1][1] and sent[1][2]["allowed_mentions"] == {"parse": []})
sent.clear()
mgr.handle("tok", cfg, CL, {"type": 2, "id": "901", "token": "itok2", "data": {"name": "名冊", "id": cid("名冊")}, "member": {"user": {"id": OTHER}}})
check("anyone else is refused, privately", len(sent) == 1 and sent[0][2]["data"]["flags"] == 64 and "只有 JJ" in sent[0][2]["data"]["content"])
sent.clear()
have = [{"id": "500", "name": "其他", "type": 1, "description": "another program's"},
        {"id": "501", "name": "名冊", "type": 2},  # a user-menu command of the same name: not ours
        {"id": "600", "name": "串", "type": 1, "contexts": [0], "description": mgr.COMMANDS[1]["description"]},
        {"id": "502", "name": "舊指令", "type": 1, "description": "this program's, from an older version"},
        {"id": "799", "name": "名冊", "type": 1, "description": "this program's, in older words"},  # id written down
        {"id": "503", "name": "停", "type": 1, "description": next(c["description"] for c in mgr.COMMANDS if c["name"] == "停"),
         "options": [{"type": 3, "name": "流程", "description": "which flow", "required": True}]}]  # another's: one option more
(home / "state").mkdir(exist_ok=True)
(home / "state" / "commands-claude.json").write_text(
    json.dumps({"app": CL, "guild": "1", "ids": {"舊指令": "502", "名冊": "799"}}), "utf-8")
new_ids = iter(range(800, 900))


def command_api(token, method, path, body=None, files=None):
    sent.append((method, path, body))
    if method == "GET":
        return have
    return {"id": str(next(new_ids)), **body} if method == "POST" else {}


mgr.room.api = command_api
mgr.register("tok", CL, cfg)
mgr.room.api = fake_api
base = f"/applications/{CL}/guilds/1/commands"
check("commands go in one by one for this server: only missing or changed ones, never a bulk overwrite",
      [s[0] for s in sent] == ["GET"] + ["POST"] * 6 + ["DELETE"] and sent[0][1] == base + "?with_localizations=true"
      and all(s[1] == base for s in sent[1:7])
      and [s[2]["name"] for s in sent[1:7]] == ["名冊", "誰", "等我", "說明", "叫", "繼續"]
      and all(s[2]["type"] == 1 for s in sent[1:7]) and [o["name"] for o in sent[5][2]["options"]] == ["對象", "內容"])
check("the Bot's other commands stay, a same-named one not made here too; only this program's own old one goes",
      sent[7][1] == base + "/502" and not any(s[0] == "POST" and s[2]["name"] == "停" for s in sent))
made = json.loads((home / "state" / "commands-claude.json").read_text("utf-8"))
check("registered commands are written down by id (a removal takes only these)",
      made["app"] == CL and made["guild"] == "1" and made["ids"]["名冊"] == "800" and made["ids"]["串"] == "600"
      and "停" not in made["ids"] and len(made["ids"]) == 7)
mgr.room.api = lambda token, method, path, body=None, files=None: have if method == "GET" else {}  # Discord takes none
mgr.register("tok", CL, cfg)
mgr.room.api = fake_api
made = json.loads((home / "state" / "commands-claude.json").read_text("utf-8"))
check("a command Discord did not take is not written down, nor one of another kind with its name",
      made["ids"] == {"串": "600"})


def as_discord(c, **extra):
    """A command as Discord lists it (with_localizations=true): its own fields, the ones it assigns,
    and the ones it fills in when unset."""
    options = [dict(o, name_localizations=None, description_localizations=None) for o in c.get("options", [])]
    return {"id": "610", "application_id": CL, "guild_id": "1", "version": "1500000000000000001", "type": 1,
            "default_permission": True, "nsfw": False, "contexts": None, "integration_types": [0],
            "default_member_permissions": None, "name_localizations": None, "description_localizations": None,
            **c, **({"options": options} if options else {}), **extra}


def register_with(existing):
    """Register with only `existing` on Discord and nothing written down: (names sent, ids written)."""
    sent.clear()
    p = home / "state" / "commands-claude.json"
    if p.exists():
        p.unlink()
    fresh = iter(range(900, 999))

    def api(token, method, path, body=None, files=None):
        sent.append((method, path, body))
        if method == "GET":
            return existing
        return {"id": str(next(fresh)), **body} if method == "POST" else {}
    mgr.room.api = api
    try:
        mgr.register("tok", CL, cfg)
    finally:
        mgr.room.api = fake_api
    return [s[2]["name"] for s in sent if s[0] == "POST"], json.loads(p.read_text("utf-8"))["ids"]


defined = {c["name"]: c for c in mgr.COMMANDS}
call = as_discord(defined["叫"])
call["options"][1]["max_length"] = 120  # one limit on one option more: another's
posted, ids = register_with([call])
check("a same-named command differing only in an option's limit is left as it is", "叫" not in posted and "叫" not in ids)
posted, ids = register_with([as_discord(defined["停"], description_localizations={"en-US": "pause everything"})])
check("a same-named command differing only in its localizations is left as it is", "停" not in posted and "停" not in ids)
posted, ids = register_with([as_discord(defined["名冊"])])
check("the same definition as Discord lists it (1.9.x wrote no ids) is this program's", "名冊" not in posted
      and ids.get("名冊") == "610" and len(ids) == 8)
posted, ids = register_with([as_discord(defined["叫"])])  # unset fields inside its options too
check("and so is one with options, as Discord lists it", "叫" not in posted and ids.get("叫") == "610" and len(ids) == 8)

# registering that fails at the start is tried again on its own, waiting longer each time, and
# manager.json says how it stands (whether they are registered, when it last tried)
check("registering is tried again on its own (keep_registering)", hasattr(mgr, "keep_registering"))
if hasattr(mgr, "keep_registering"):
    noted = home / "state" / "manager.json"
    tries, seen = [], []

    class FakeStop:
        """stop.wait without waiting: what it was asked to wait, and manager.json as it was then."""
        def __init__(self, stop_after=None):
            self.waits, self.stop_after = [], stop_after

        def is_set(self):
            return self.stop_after is not None and len(self.waits) >= self.stop_after

        def wait(self, seconds):
            self.waits.append(seconds)
            seen.append(json.loads(noted.read_text("utf-8")))
            return self.is_set()

    def flaky(token, method, path, body=None, files=None):
        if method == "GET":
            tries.append(time.time())
            if len(tries) == 1:
                raise OSError("network down")
            if len(tries) == 2:
                raise a.RateLimited(99.0)  # longer than REGISTER_PATIENCE: register gives up, the retry waits it out
        return [] if method == "GET" else {"id": str(next(new_ids)), **(body or {})}

    mgr.room.api = flaky
    stop = FakeStop()
    try:
        got = mgr.keep_registering("tok", CL, cfg, stop)
    finally:
        mgr.room.api = fake_api
    state = json.loads(noted.read_text("utf-8"))
    check("a failed registering is tried again until it is in: three tries, the third registers",
          got is True and len(tries) == 3 and state.get("commands_ok") is True and state.get("commands") == 8
          and state.get("commands_tries") == 3 and state.get("commands_error") is None)
    check("between tries it waits: first the short wait, then at least what Discord said (a rate limit)",
          stop.waits == [mgr.REGISTER_RETRY, 99.0])
    check("manager.json says, while it waits, that they are not registered and when it last tried",
          [s.get("commands_ok") for s in seen] == [False, False] and [s.get("commands_error") for s in seen] == ["OSError", "RateLimited"]
          and all(isinstance(s.get("commands_tried"), (int, float)) and s.get("commands_next", 0) > s["commands_tried"] for s in seen)
          and isinstance(state.get("commands_tried"), (int, float)) and state["commands_tried"] >= tries[-1] - 1)
    check("the waits grow and stop growing, never below the first; Discord's longer wait is kept whole",
          [mgr.retry_after(n) for n in (1, 2, 3)] == [mgr.REGISTER_RETRY, mgr.REGISTER_RETRY * 2, mgr.REGISTER_RETRY * 4]
          and mgr.retry_after(50) == mgr.REGISTER_RETRY_MAX and mgr.retry_after(1, 0.5) == mgr.REGISTER_RETRY
          and mgr.retry_after(1, 5000) == 5000 and mgr.retry_after(1, "x") == mgr.REGISTER_RETRY)
    tries.clear()
    mgr.room.api = lambda token, method, path, body=None, files=None: (_ for _ in ()).throw(OSError("still down"))
    stop = FakeStop(stop_after=3)
    try:
        got = mgr.keep_registering("tok", CL, cfg, stop)
    finally:
        mgr.room.api = fake_api
    check("it ends when the helper stops, not in a tight loop",
          got is False and stop.waits == [mgr.REGISTER_RETRY, mgr.REGISTER_RETRY * 2, mgr.REGISTER_RETRY * 4]
          and json.loads(noted.read_text("utf-8")).get("commands_ok") is False)

    class FakeDiscord:
        """The Bot's guild commands as Discord keeps them: listed, created or replaced by name, deleted."""
        def __init__(self, existing=()):
            self.cmds, self.calls, self.fresh = {c["id"]: dict(c) for c in existing}, [], iter(range(1000, 1999))

        def __call__(self, token, method, path, body=None, files=None):
            self.calls.append((method, path, body))
            if method == "GET":
                return [dict(c) for c in self.cmds.values()]
            if method == "POST":
                old = next((i for i, c in self.cmds.items() if c["name"] == body["name"]), None)
                cid = old or str(next(self.fresh))
                self.cmds[cid] = as_discord(body, id=cid)
                return dict(self.cmds[cid])
            if method == "DELETE":
                self.cmds.pop(path.rsplit("/", 1)[-1], None)
            return {}

        def posted(self):
            return [c[2]["name"] for c in self.calls if c[0] == "POST"]

    def keep_with(api, stop, existing_record=False):
        p = home / "state" / "commands-claude.json"
        if p.exists() and not existing_record:
            p.unlink()
        seen.clear()
        mgr.room.api = api
        try:
            got = mgr.keep_registering("tok", CL, cfg, stop)
        finally:
            mgr.room.api = fake_api
        return got, json.loads(noted.read_text("utf-8"))

    # 1. a same-named command that is not this program's is left alone: a standing state, said as such
    other_stop = as_discord(defined["停"], id="650", description="another program's pause")
    discord = FakeDiscord([other_stop])
    stop = FakeStop(stop_after=1)
    got, state = keep_with(discord, stop)
    record = json.loads((home / "state" / "commands-claude.json").read_text("utf-8"))
    check("some commands left alone: commands_ok says so (not True), names them and why, and the rest are in place",
          got is True and state.get("commands_ok") == "partial" and set(state.get("commands_left") or {}) == {"停"}
          and state["commands_left"]["停"] == "taken" and sorted(state.get("commands_in") or []) == sorted(set(defined) - {"停"})
          and state.get("commands_saved") is True and len(record["ids"]) == 7 and "停" not in record["ids"])
    check("a command left alone is not retried in a loop nor overwritten",
          stop.waits == [] and "停" not in discord.posted() and discord.cmds["650"]["description"] == "another program's pause")

    # 2. a listing whose shape is not understood: nothing is written, and the try counts as failed
    for odd in ({"message": "odd"}, None, ["not a command"]):
        bad = FakeDiscord()
        api = lambda token, method, path, body=None, files=None, odd=odd, bad=bad: (
            (bad.calls.append((method, path, body)) or odd) if method == "GET" else bad(token, method, path, body))
        stop = FakeStop(stop_after=1)
        got, state = keep_with(api, stop)
        check(f"a listing of the commands that is not understood ({type(odd).__name__}): nothing written, tried again later",
              got is False and not [c for c in bad.calls if c[0] != "GET"] and state.get("commands_ok") is False
              and state.get("commands_error") == "BadListing" and stop.waits == [mgr.REGISTER_RETRY])

    # 3. the local record cannot be written: registered on Discord, record not saved; saved later, nothing posted again
    discord = FakeDiscord()
    real_write, failing = mgr.room.write_json, {"on": True}

    def write_json(path, data, *args, **kwargs):
        if failing["on"] and Path(path).name.startswith("commands-"):
            raise OSError("disk says no")
        return real_write(path, data, *args, **kwargs)

    class StopAfterFirst(FakeStop):
        def wait(self, seconds):
            r = FakeStop.wait(self, seconds)
            failing["on"] = False  # the disk is fine again before the next try
            return r

    mgr.room.write_json = write_json
    stop = StopAfterFirst()
    try:
        got, state = keep_with(discord, stop)
    finally:
        mgr.room.write_json = real_write
    first = seen[0] if seen else {}
    check("the record not saved: manager.json says registered on Discord but not saved, and does not say all is in place",
          first.get("commands_ok") is not True and first.get("commands_saved") is False
          and sorted(first.get("commands_in") or []) == sorted(defined) and first.get("commands_error") == "NotSaved")
    record = json.loads((home / "state" / "commands-claude.json").read_text("utf-8"))
    check("saving it is tried again: Discord read back first, nothing posted twice, then the record and commands_ok True",
          got is True and stop.waits == [mgr.REGISTER_RETRY] and sorted(discord.posted()) == sorted(defined)
          and state.get("commands_ok") is True and state.get("commands_saved") is True
          and len(record["ids"]) == 8 and set(record["ids"].values()) == set(discord.cmds))

# commands that act: an ordinary message in the channel, and only when every computer is told to trust it
def invoke(name, options=None, user=JJ, kind=2, where=None, command=None):
    sent.clear()
    data = {"name": name, "id": cid(name) if command is None else command, "options": [{"name": k, "value": v, **({"focused": True} if kind == 4 else {})} for k, v in (options or {}).items()]}
    where = where or {"guild_id": "1", "channel_id": T1, "channel": {"id": T1, "parent_id": MAIN}}
    mgr.handle("tok", cfg, CL, {"type": kind, "id": "910", "token": "itok3", **where, "data": data, "member": {"user": {"id": user}}})
    return sent

invoke("停")
check("without relay_bots in the config, /停 is refused privately", len(sent) == 1 and sent[0][2]["data"].get("flags") == 64 and "relay_bots" in sent[0][2]["data"]["content"])
cfg["relay_bots"] = [CL]
(home / "config.json").write_text(json.dumps(cfg), "utf-8")
invoke("停")
check("/停 posts exactly the switch, publicly", len(sent) == 1 and sent[0][2] == {"type": 4, "data": {"content": "!停", "allowed_mentions": {"parse": []}}})
invoke("繼續")
check("/繼續 posts exactly the switch", sent[0][2]["data"]["content"] == "!繼續" and "flags" not in sent[0][2]["data"])
invoke("叫", {"對象": "PC2-訓練", "內容": "開始第二輪"})
check("/叫 a conversation (tag role or not): the header form, one recipient, no mention", sent[0][2]["data"] == {"content": "[JJ]→[PC2-訓練]：開始第二輪", "allowed_mentions": {"parse": []}})
invoke("叫", {"對象": "PC2-訓練", "內容": f"<@{CX}> <@&777> @Claude 你們也看"})
check("mentions written in the text stay text: still exactly one recipient", a.parse_header(sent[0][2]["data"]["content"]) == ("JJ", ["PC2-訓練"]) and sent[0][2]["data"]["allowed_mentions"] == {"parse": []})
invoke("叫", {"對象": "Codex", "內容": "看一下"})
check("/叫 one without a role: the header form, exactly one recipient", sent[0][2]["data"]["content"] == "[JJ]→[Codex]：看一下")
invoke("叫", {"對象": "Codex", "內容": "@Claude 你也看一下"})
check("text that starts with another tag cannot add a recipient", a.parse_header(sent[0][2]["data"]["content"]) == ("JJ", ["Codex"]))
invoke("停", where={"guild_id": "1", "channel_id": "555", "channel": {"id": "555", "parent_id": None}})
answers = [x for x in sent if x[0] == "POST" and "/callback" in x[1]]
check("used in another channel of the server: refused privately, nothing posted there",
      len(answers) == 1 and answers[0][2]["data"].get("flags") == 64 and "私人頻道" in answers[0][2]["data"]["content"])
invoke("停", where={"guild_id": "999", "channel_id": MAIN, "channel": {"id": MAIN}})
check("used in another server: refused", sent[0][2]["data"].get("flags") == 64)
invoke("繼續", where={"guild_id": "1", "channel_id": MAIN, "channel": {"id": MAIN}})
check("used in the private channel itself: fine", sent[0][2]["data"]["content"] == "!繼續")
cfg.pop("relay_bots"); (home / "config.json").write_text(json.dumps(cfg), "utf-8")
invoke("停")
check("trust taken away in config.json takes effect at the next command, no restart", sent[0][2]["data"].get("flags") == 64 and "relay_bots" in sent[0][2]["data"]["content"])
cfg["relay_bots"] = [CL]; (home / "config.json").write_text(json.dumps(cfg), "utf-8")
(home / "config.json").write_text("{ not json", "utf-8")
invoke("名冊")
check("config.json unreadable: nobody is answered, not even with what was trusted at start",
      len(sent) == 1 and sent[0][2]["data"].get("flags") == 64 and "讀不到" in sent[0][2]["data"]["content"])
invoke("叫", {"對象": "c"}, kind=4)
check("and no suggestions either", sent[0][2] == {"type": 8, "data": {"choices": []}})
(home / "config.json").write_text(json.dumps(cfg), "utf-8")
invoke("叫", {"對象": "沒這個人", "內容": "x"})
check("/叫 an unknown tag is refused privately", sent[0][2]["data"].get("flags") == 64 and "名冊上沒有" in sent[0][2]["data"]["content"])
invoke("叫", {"對象": "pc2"}, kind=4)
check("typing the target offers matching conversations", sent[0][2]["type"] == 8 and [c["value"] for c in sent[0][2]["data"]["choices"]] == ["PC2-訓練"])
invoke("叫", {"對象": ""}, kind=4)
offered = sent[0][2]["data"]["choices"]
check("in a thread, those taking part in it come first and say so",
      [c["value"] for c in offered] == ["Claude", "PC2-訓練", "Codex"]
      and "在這個串" in offered[0]["name"] and "在這個串" in offered[1]["name"] and "在這個串" not in offered[2]["name"])
invoke("叫", {"對象": ""}, kind=4, where={"guild_id": "1", "channel_id": MAIN, "channel": {"id": MAIN}})
check("in the main channel, those taking part in it come first",
      [c["value"] for c in sent[0][2]["data"]["choices"]] == ["Claude", "Codex", "PC2-訓練"])
saved_rows = mgr._ROSTER["rows"]
mgr._ROSTER["rows"] = [{"machine": "PC9", "who": [{"label": f"其他{i}", "threads": [MAIN], "note": ""} for i in range(30)]
                                                 + [{"label": "這串的", "threads": [T1], "note": ""}]}]
invoke("叫", {"對象": ""}, kind=4)
offered = sent[0][2]["data"]["choices"]
check("Discord's limit of 25 never cuts off those in this thread", len(offered) == 25 and offered[0]["value"] == "這串的")
mgr._ROSTER["rows"] = saved_rows
invoke("叫", {"對象": ""}, user=OTHER, kind=4)
check("someone else gets no suggestions", sent[0][2]["data"]["choices"] == [])
invoke("停", user=OTHER)
check("someone else cannot switch anything", sent[0][2]["data"].get("flags") == 64 and "只有 JJ" in sent[0][2]["data"]["content"])

# whose command it is: the Bot may have a command of one of these names that another program made
# (register left it alone). Going by the name alone, his using that one would act here.
kept_claims = {"ids": dict(mgr._OURS["ids"]), "left": set(mgr._OURS["left"])}
theirs = "5099"  # another program's /停 on the same Bot, left alone at registering
mgr._OURS["ids"].pop("停"); mgr._OURS["left"].add("停")
invoke("停", command=theirs)
check("a /停 this program left alone is not acted on, and not answered (its own program can)", sent == [])
invoke("停", command=theirs, user=OTHER)
check("nor answered for someone else", sent == [])
invoke("繼續")
check("while this program's own /繼續 still works", len(sent) == 1 and sent[0][2]["data"].get("content") == "!繼續")
mgr._OURS["ids"]["叫"] = "7777"
invoke("叫", {"對象": "pc2"}, kind=4, command="5098")
check("typing into another program's /叫 gets no suggestions from here either", sent == [])
invoke("叫", {"對象": "pc2"}, kind=4, command="7777")
check("this program's own still does", sent[0][2]["type"] == 8 and [c["value"] for c in sent[0][2]["data"]["choices"]] == ["PC2-訓練"])
invoke("名冊", command="5097")
check("one of this program's names under an id it did not take: left alone", sent == [])
invoke("別人的指令", command="5096")
check("a command of another name on the same Bot: left alone, not answered as a lookup", sent == [])
mgr._OURS["ids"], mgr._OURS["left"] = dict(kept_claims["ids"]), set(kept_claims["left"])

# the record could not be written (the claims are kept in memory): what was confirmed still works
record_file = home / "state" / "commands-claude.json"
record_text = record_file.read_text("utf-8") if record_file.exists() else None
record_file.unlink(missing_ok=True)
invoke("繼續")
check("with no record on disk, a command taken in this run is still answered", len(sent) == 1 and sent[0][2]["data"].get("content") == "!繼續")

# not known yet (a helper just started: registering has not got to it, and nothing was written down before)
mgr._OURS["ids"], mgr._OURS["left"] = {}, set()
invoke("停")
check("not known yet whose it is: nothing is done; he is told to try again in a moment",
      len(sent) == 1 and sent[0][2]["type"] == 4 and sent[0][2]["data"].get("flags") == 64 and "再試一次" in sent[0][2]["data"]["content"])
invoke("叫", {"對象": "pc2"}, kind=4)
check("and no suggestions on a guess", sent[0][2] == {"type": 8, "data": {"choices": []}})
record_file.write_text(json.dumps({"app": CL, "guild": "1", "ids": {"停": "8801", "繼續": "8802"}}), "utf-8")
invoke("停", command="8801")
check("before registering gets to it, the record an earlier run wrote for this Bot and server tells", sent[0][2]["data"].get("content") == "!停")
invoke("停", command=theirs)
check("and by that record too, another's is left alone", sent == [])
record_file.write_text(json.dumps({"app": "another-bot", "guild": "1", "ids": {"停": "8801"}}), "utf-8")
invoke("停", command="8801")
check("a record of another Bot tells nothing", len(sent) == 1 and sent[0][2]["data"].get("flags") == 64 and "再試一次" in sent[0][2]["data"]["content"])
if record_text is None:
    record_file.unlink(missing_ok=True)
else:
    record_file.write_text(record_text, "utf-8")
mgr._OURS["ids"], mgr._OURS["left"] = dict(kept_claims["ids"]), set(kept_claims["left"])

# a message was sent somewhere in the server: this computer's collectors are told to look now
def poked(side):
    f = home / "state" / f"poke-{side}"
    return f.stat().st_mtime if f.exists() else 0


mgr.dispatch("tok", cfg, CL, "MESSAGE_CREATE", {"guild_id": "999", "channel_id": MAIN, "content": "x"})
check("a message in another server tells nobody", poked("claude") == 0 and poked("codex") == 0)
mgr.dispatch("tok", cfg, CL, "MESSAGE_CREATE", {"guild_id": "1", "channel_id": T1})
check("a message in this server pokes both collectors", poked("claude") > 0 and poked("codex") > 0)
mgr.dispatch("tok", cfg, CL, "TYPING_START", {"guild_id": "1"})
check("the connection asks for message events without their text", mgr.GUILD_MESSAGES == 512)

# at its start the helper writes down what it runs, as a collector does (receiver-<side>.json): the
# core it loaded and the hashes of its own file and of that core, its process and when it started
import hashlib, threading, types


class Escape(BaseException):
    """Ends main() at its first connection (no gateway here)."""


class NoThread:
    def __init__(self, *args, **kwargs):
        pass

    def start(self):
        pass


saved = (mgr.threading, mgr.session, mgr.room.token_for)
mgr.threading = types.SimpleNamespace(Thread=NoThread, Event=threading.Event)  # no collector, no registering thread
mgr.session = lambda token, cfg, app: (_ for _ in ()).throw(Escape())
mgr.room.token_for = lambda side: "tok"
(home / "config.json").write_text(json.dumps(dict(cfg, manage_roles="claude")), "utf-8")
before = time.time()
try:
    mgr.main(["--side", "claude"])
except Escape:
    pass
finally:
    mgr.threading, mgr.session, mgr.room.token_for = saved
    (home / "config.json").write_text(json.dumps(cfg), "utf-8")
note = json.loads((home / "state" / "manager.json").read_text("utf-8"))
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
check("the helper writes down at its start the core it loaded (version, build, file), as a collector does",
      note.get("core") == a.loaded_core() and note["core"].get("build") == a.CORE_BUILD)
check("and the hashes of its own file and of the core file it loaded, its process and its start",
      note.get("files") == {Path(mgr.__file__).name: sha(mgr.__file__), Path(a.__file__).name: sha(a.__file__)}
      and note.get("pid") == os.getpid() and note.get("side") == "claude"
      and isinstance(note.get("started"), (int, float)) and note["started"] >= before - 1)

# --help says how the helper is run and starts nothing. It used to be taken for a plain start: the
# helper started, or (config.json naming no side for it) a plain collector was started and stayed.
import contextlib, io

started, said = [], io.StringIO()
saved = (mgr.hand_back, mgr.take_lock, mgr.session)
mgr.hand_back = lambda: started.append("hand_back")
mgr.take_lock = lambda: started.append("take_lock")
mgr.session = lambda *a_, **k_: started.append("session")
for words, name in ((["--help"], "--help"), (["--side", "claude", "-h"], "-h after --side")):
    del started[:]
    said.seek(0)
    said.truncate()
    try:
        with contextlib.redirect_stdout(said):
            code = mgr.main(words)
    except BaseException as exc:  # noqa: BLE001  (a start that got as far as ending the process)
        code = f"{type(exc).__name__}"
    check(f"{name} prints how the helper is run and starts nothing (no lock, no collector, no connection)",
          code == 0 and "--check" in said.getvalue() and "--side" in said.getvalue() and started == [])
mgr.hand_back, mgr.take_lock, mgr.session = saved
print("ALL OK" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)  # a failed check fails the run, also for a caller that reads only the exit code
