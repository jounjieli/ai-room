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

sent.clear()
mgr.handle("tok", cfg, CL, {"type": 2, "id": "900", "token": "itok", "channel_id": T1, "data": {"name": "誰"}, "member": {"user": {"id": JJ}}})
check("a command from JJ: acknowledged at once, privately, then filled in",
      [s[0] for s in sent] == ["POST", "PATCH"] and sent[0][2] == {"type": 5, "data": {"flags": 64}}
      and "/webhooks/%s/itok/messages/@original" % CL in sent[1][1] and sent[1][2]["allowed_mentions"] == {"parse": []})
sent.clear()
mgr.handle("tok", cfg, CL, {"type": 2, "id": "901", "token": "itok2", "data": {"name": "名冊"}, "member": {"user": {"id": OTHER}}})
check("anyone else is refused, privately", len(sent) == 1 and sent[0][2]["data"]["flags"] == 64 and "只有 JJ" in sent[0][2]["data"]["content"])
sent.clear()
mgr.register("tok", CL, cfg)
check("registers the commands for this server only", sent and sent[0][0] == "PUT" and sent[0][1].endswith(f"/applications/{CL}/guilds/1/commands")
      and [c["name"] for c in sent[0][2]] == ["名冊", "串", "誰", "等我", "說明", "叫", "停", "繼續"]
      and [o["name"] for o in sent[0][2][5]["options"]] == ["對象", "內容"])

# commands that act: an ordinary message in the channel, and only when every computer is told to trust it
def invoke(name, options=None, user=JJ, kind=2, where=None):
    sent.clear()
    data = {"name": name, "options": [{"name": k, "value": v, **({"focused": True} if kind == 4 else {})} for k, v in (options or {}).items()]}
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
print("ALL OK" if ok else "SOME FAILED")
