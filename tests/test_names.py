"""Names: who a typed @name or a header reaches, and what the sender and the owner are told when a
name reaches nobody (core/ai_room.py: _named, wakes, _handle_message, roster_view, unjoined_lines,
summary). Run as real rounds (poll_once) and real `send` commands against a fake Discord that has a
roster thread with the other computers' notes, each test in a shared folder of its own.

- A typed token addresses the LONGEST known name it starts with (known: this computer's names and
  the roster's); only that conversation wakes, nobody here when that name is on another computer.
- Names compare after Unicode NFKC and case-folding (claude-甲, Claude－甲).
- The owner's @token that matches no name anywhere is answered once, by one computer.
- `send` to a name of another computer: warned when it has not joined the thread, or is nowhere.
- The wake text gives the Python that runs the hook, in a form that runs as typed.

    python -m unittest tests.test_names -v
"""
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

REPO = Path(__file__).resolve().parent.parent
for name in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_HOST_SESSION_ID", "CODEX_THREAD_ID"):
    os.environ.pop(name, None)  # where the tests run must not decide them

MAIN, T1, T2, T3 = "200000000000000001", "200000000000000003", "200000000000000006", "200000000000000009"
ROSTER = "200000000000000099"
JJ, CL, CX, PEER_BOT = "300000000000000001", "400000000000000001", "400000000000000003", "400000000000000002"
A = "11111111-aaaa-4bbb-8ccc-00000000000a"
B = "11111111-aaaa-4bbb-8ccc-00000000000b"
C = "11111111-aaaa-4bbb-8ccc-00000000000c"
X = "22222222-aaaa-4bbb-8ccc-000000000001"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Note(tuple):
    """A roster note for the fake Discord: (its text, when it was last edited), and how many minutes
    ago that is meant to be. A class's NOTES are made when its file is loaded, and a whole run loads
    every test file before its first test: Fixture.setUp dates them again (again), or a test that
    comes up half an hour into the run meets notes half an hour old, and the one computer that
    answers the owner about his names (a note under 40 minutes old, _answers_here) is not there."""

    def __new__(cls, text, minutes_ago):
        made = super().__new__(cls, (text, (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()))
        made.minutes_ago = minutes_ago
        return made

    def again(self):
        return Note(self[0], self.minutes_ago)


def note(machine, side, rows, minutes_ago=1):
    """A roster note as publish_roster writes it, last edited `minutes_ago`."""
    text = (f"[{machine}-{side}-名冊]→[JJ]：{machine} 的對話｜最後在線 12-17 15:00\n要叫誰：到任務串或主頻道，開頭打 @名字。\n"
            + "\n".join(rows))
    return Note(text, minutes_ago)


def row(label, threads, aliases=()):
    alias = f"（別名 {'、'.join('@' + a for a in aliases)}）" if aliases else ""
    return f"- 呼叫 @{label}{alias}｜參加 {'、'.join(f'<#{MAIN if t == 'main' else t}>' for t in threads)}"


class Fixture(unittest.TestCase):
    SESSIONS = [
        {"side": "claude", "session": A, "label": "Claude-甲", "threads": ["main", T1], "reg": "ra"},
        {"side": "claude", "session": B, "label": "Claude-研究", "threads": ["main", T1], "reg": "rb"},
    ]
    NOTES = [note("Z2", "claude", [row("Claude-研究統籌", ["main", T1]), row("Claude-別台", [T1], ["審查"])]),
             note("T", "claude", [row("Claude-甲", ["main", T1])]),  # this computer's own notes
             note("T", "codex", [])]

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="airoom-names-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        path = list(sys.path)
        with patch.dict(os.environ, {"AI_ROOM_HOME": str(self.home)}):
            self.core = c = load_module("ai_room_names", REPO / "core" / "ai_room.py")
            with patch.dict(sys.modules, {"ai_room": c}):
                self.codex = load_module("ai_room_codex_names", REPO / "codex" / "ai_room_codex.py")
        sys.path[:] = path
        self.cfg = {"guild": "1", "main": MAIN, "roster_thread": ROSTER, "humans": [JJ], "machine": "T",
                    "allow": [JJ, CL, CX, PEER_BOT],
                    "sides": {"claude": {"bot_id": CL, "token_file": ""}, "codex": {"bot_id": CX, "token_file": ""}}}
        (self.home / "config.json").write_text(json.dumps(self.cfg), "utf-8")
        self.registry(self.SESSIONS)
        self.msgs, self.n, self.posts, self.calls = {}, 0, [], []
        self.roster_down = False
        for text, at in (n.again() if isinstance(n, Note) else n for n in self.NOTES):
            self.roster_note(text, at)  # dated now, not when the file was loaded
        c.token_for = lambda side: "tok"
        c.api = self.api
        c.publish_roster = lambda side: None
        c.sync_roles = lambda side, force=False: None

    def registry(self, sessions):
        (self.home / "registry.json").write_text(json.dumps({"version": 1, "sessions": sessions},
                                                            ensure_ascii=False), "utf-8")

    def roster_note(self, text, at):
        self.n += 1
        self.msgs.setdefault(ROSTER, []).append(
            {"id": str(300000000000000000 + self.n), "type": 0, "content": text, "timestamp": at,
             "edited_timestamp": at, "author": {"id": PEER_BOT}})

    # -- a fake Discord ------------------------------------------------------------------------

    def api(self, token, method, path, body=None, files=None):
        self.calls.append((method, path))
        if path.startswith("/guilds/1/threads/active"):
            return {"threads": [{"id": t, "parent_id": MAIN, "name": f"串{t[-1]}"} for t in (T1, T2, T3)]}
        if path.startswith("/guilds/1/roles"):
            return []
        channel = path.split("?")[0].split("/")[2]
        if channel == ROSTER and self.roster_down:
            raise RuntimeError("Discord 503: down")
        if method != "GET":
            if method == "POST" and path.endswith("/messages"):
                self.posts.append((channel, (body or {}).get("content") or ""))
            return {"id": "900000000000000001", "name": "x"}
        if path.count("/") == 2:  # GET /channels/{id}: what check_channel asks
            return ({"id": MAIN, "guild_id": "1", "type": 0} if channel == MAIN
                    else {"id": channel, "guild_id": "1", "parent_id": MAIN, "type": 11})
        asked = parse_qs(urlsplit(path).query)
        listed = sorted(self.msgs.get(channel, []), key=lambda m: int(m["id"]))
        if "after" in asked:
            return [m for m in listed if int(m["id"]) > int(asked["after"][0])][:int(asked["limit"][0])]
        return listed[::-1][:int(asked["limit"][0])]

    def roster_reads(self):
        return sum(1 for method, path in self.calls if method == "GET" and path.startswith(f"/channels/{ROSTER}/"))

    def say(self, channel, text, author=JJ):
        self.n += 1
        mid = str(int(self.core._snowflake_at(time.time())) + 1000 + self.n)
        self.msgs.setdefault(channel, []).append(
            {"id": mid, "type": 0, "content": text,
             "author": {"id": author, "username": "jj" if author == JJ else "peer-bot"}})
        return mid

    def poll(self, side="claude"):
        self.core.poll_once(side)

    def started(self, side="claude"):
        for channel in (MAIN, T1, T2, T3):
            self.say(channel, "earlier")
        self.poll(side)

    def woken(self, sid):
        return [it["id"] for it in self.core.take_inbox(sid)]

    def replies(self, channel):
        return [text for ch, text in self.posts if ch == channel and "名冊上沒有" in text]


class LongestName(Fixture):
    """C1: a typed token addresses the longest known name it starts with."""
    SESSIONS = Fixture.SESSIONS + [
        {"side": "claude", "session": C, "label": "Claude-研究統籌本機", "threads": ["main", T1], "reg": "rc"}]

    def test_two_local_names_one_a_prefix_of_the_other(self):
        self.started()
        mid = self.say(T1, "@Claude-研究統籌本機幫我看")
        self.poll()
        self.assertEqual((self.woken(B), self.woken(C)), ([], [mid]), "only the longer name it starts with")
        short = self.say(T1, "@Claude-研究幫我看")
        self.poll()
        self.assertEqual((self.woken(B), self.woken(C)), ([short], []))

    def test_the_longer_name_on_another_computer_wakes_nobody_here(self):
        self.started()
        for text in ("@Claude-研究統籌 幫我看", "@Claude-研究統籌幫我看"):
            with self.subTest(text=text):
                self.say(T1, text)
                self.poll()
                self.assertEqual((self.woken(A), self.woken(B), self.woken(C)), ([], [], []))
        mid = self.say(T1, "@Claude-研究 幫我看")
        self.poll()
        self.assertEqual(self.woken(B), [mid], "its own name still wakes it")

    def test_names_that_are_not_prefixes_of_each_other_are_as_before(self):
        self.started()
        one = self.say(T2, "@Claude-甲幫我看")
        two = self.say(T1, "@Claude-甲 @Claude-研究 一起看")
        self.poll()
        self.assertEqual((self.woken(A), self.woken(B), self.woken(C)), ([one, two], [two], []))

    def test_exact_names_need_no_roster_read_per_message(self):
        self.started()
        reads = self.roster_reads()
        self.assertEqual(reads, 1, "the first round reads it")
        for text in ("@Claude-研究統籌本機 看", "@Claude-別台 看", "@審查 看", "@Claude-甲 看"):
            self.say(T1, text)
            self.poll()
        self.assertEqual(self.roster_reads(), reads, "exact names: no network for routing")
        with patch.object(self.core.time, "time", lambda real=time.time: real() + 601):
            self.poll()
        self.assertEqual(self.roster_reads(), reads + 1, "stale: read again by the round")

    def test_a_local_name_only_by_its_start_reads_a_view_newer_than_the_message(self):
        self.started()
        reads = self.roster_reads()
        # registered on Z2 after this computer last read the roster
        self.roster_note(*note("Z2", "codex", [row("Claude-研究室", ["main"])]))
        mid = self.say(T1, "@Claude-研究室幫我看")
        self.poll()
        self.assertEqual(self.roster_reads(), reads + 1, "read again before deciding")
        self.assertEqual((self.woken(B), self.woken(C)), ([], []), "it is Z2's, not 研究's")
        short = self.say(T1, "@Claude-研究幫我看")
        self.poll()
        self.assertEqual(self.woken(B), [short])
        self.assertNotIn(mid, self.woken(B))

    def test_an_unreadable_roster_keeps_a_guess_and_never_wakes_on_it(self):
        self.started()
        self.roster_down = True
        guess = self.say(T1, "@Claude-研究幫我看")
        sure = self.say(T1, "@Claude-研究 幫我看")
        far = self.say(T1, "@Claude-研究統籌 幫我看")  # 研究 exactly? no: only by its start
        self.poll()
        self.assertEqual(self.woken(B), [sure], "an exact name needs no roster; the others are kept")
        kept = {e["m"]["id"] for e in self.core.read_json(self.core.STATE / "control-claude.json", {})
                .get("unresolved") or []}
        self.assertEqual(kept, {guess, far})
        self.assertEqual(self.replies(T1), [], "and nothing is said")
        self.roster_down = False
        with patch.object(self.core.time, "time", lambda real=time.time: real() + 31):
            self.poll()
        self.assertEqual((self.woken(B), self.woken(C)), ([guess], []), "read again: 研究's, and Z2's is nobody's here")

    def test_the_helpers_directly(self):
        c = self.core
        known = {"Codex-研究", "Codex-研究統籌"}
        self.assertTrue(c.wakes("@Codex-研究統籌幫我看", JJ, CL, "Codex-研究統籌", known=known))
        self.assertFalse(c.wakes("@Codex-研究統籌幫我看", JJ, CL, "Codex-研究", known=known))
        self.assertFalse(c.wakes("@Claude-品牌 看", JJ, CL, "Claude"), "a tag continues: not a prefix match")
        self.assertTrue(c.wakes("@監督幫我看", JJ, CL, "某某", aliases=("監督",)))
        self.assertTrue(c.wakes("@監督幫我看", PEER_BOT, CL, "某某", aliases=("監督",), typed=False),
                        "an AI's @ form is read as before the owner's rules (tests/test_names_round2.py)")
        self.assertFalse(c.wakes("@監督幫我看", PEER_BOT, CL, "某某", aliases=("監督",), typed=False,
                                 known={"監督幫我看"}), "as before: exactly another name is not a prefix match")


class FoldedNames(Fixture):
    """R2a: letter case and width variants do not matter in what the owner types; an Agent's header
    stays exact; names that differ only so can no longer be registered."""

    def test_case_and_width(self):
        self.started()
        got = [self.say(T1, text) for text in ("@claude-甲 幫我看", "@Claude－甲 幫我看", "＠ＣＬＡＵＤＥ-甲 幫我看")]
        self.say(T1, "[Codex-丙]→[claude－甲]：請看", PEER_BOT)
        self.say(T1, "@claude-甲 請看", PEER_BOT)
        self.poll()
        self.assertEqual(self.woken(A), got, "the owner's only")
        self.assertEqual(self.replies(T1), [])

    def test_the_helper(self):
        c = self.core
        self.assertTrue(c.wakes("@claude－甲幫我看", JJ, CL, "Claude-甲"))
        self.assertFalse(c.wakes("[Codex-丙]→[claude-甲]：hi", PEER_BOT, CL, "Claude-甲"), "a header is exact")
        self.assertTrue(c.wakes("[Codex-丙]→[Claude-甲]：hi", PEER_BOT, CL, "Claude-甲"))

    def test_registration_refuses_a_name_that_differs_only_in_case_or_width(self):
        c = self.core
        data = c.load()
        for label in ("claude-甲", "Ｃｌａｕｄｅ－甲"):
            with self.subTest(label=label), self.assertRaises(SystemExit):
                c._check_label(label, "claude", C, data)
        c._check_label("Claude-乙", "claude", C, data)
        with self.assertRaises(SystemExit):
            c._check_elsewhere("claude-別台", {"Claude-別台": "Z2-claude-名冊"})
        self.assertEqual(c._check_elsewhere("claude-別台", {"Claude-別台": "Z2-claude-名冊"}, auto=True), "claude-別台-T")


class Collided(Fixture):
    """Names registered before they were told apart by case: an exact one wins, else nobody."""
    SESSIONS = Fixture.SESSIONS + [
        {"side": "claude", "session": C, "label": "Claude-ab", "threads": ["main", T1], "reg": "rc"},
        {"side": "claude", "session": X, "label": "claude-AB", "threads": ["main", T1], "reg": "rx"}]

    def test_exact_wins_else_nobody_and_he_is_told(self):
        self.started()
        exact = self.say(T1, "@Claude-ab 看")
        self.say(T1, "@CLAUDE-AB 看")
        self.poll()
        self.assertEqual((self.woken(C), self.woken(X)), ([exact], []))
        said = [t for ch, t in self.posts if ch == T1 and "不只一個名牌" in t]
        self.assertEqual(len(said), 1)
        self.assertIn("@Claude-ab、@claude-AB", said[0])


class NoSuchName(Fixture):
    """R2b: the owner's @token that matches no name anywhere is answered once."""

    def test_an_unknown_name_is_answered_once_with_the_closest(self):
        self.started()
        self.say(T2, "@Cluade-甲 幫我看")
        self.poll()
        self.poll()
        said = self.replies(T2)
        self.assertEqual(len(said), 1, said)
        self.assertIn("名冊上沒有「Cluade-甲」這個名牌。", said[0])
        self.assertIn("@Claude-甲", said[0])
        self.assertEqual(self.woken(A), [])

    def test_no_close_name_no_suggestion(self):
        self.started()
        self.say(T1, "@完全不像 幫我看")
        self.poll()
        self.assertEqual(len(self.replies(T1)), 1)
        self.assertNotIn("最接近", self.replies(T1)[0])

    def test_a_name_of_another_computer_or_an_alias_is_not_unknown(self):
        self.started()
        for text in ("@Claude-研究統籌 看", "@審查 看", "@claude-別台 看"):
            self.say(T1, text)
        self.poll()
        self.assertEqual(self.replies(T1), [])

    def test_both_sides_of_this_computer_answer_once(self):
        self.registry(self.SESSIONS + [{"side": "codex", "session": X, "label": "Codex-丙", "threads": ["main", T1],
                                        "reg": "rx"}])
        self.started("claude")
        self.started("codex")
        self.say(T1, "@Claude-丁 看")
        self.poll("claude")
        self.poll("codex")
        self.assertEqual(len(self.replies(T1)), 1)

    def test_only_one_computer_answers(self):
        self.roster_note(*note("A-先", "codex", [row("Codex-先", [T1])], minutes_ago=5))
        self.started()
        self.say(T1, "@Claude-丁 看")
        self.poll()
        self.assertEqual(self.replies(T1), [], "A-先 is around and answers it")

    def test_a_computer_not_seen_for_long_does_not_hold_the_answer(self):
        self.roster_note(*note("A-先", "codex", [row("Codex-先", [T1])], minutes_ago=120))
        self.started()
        self.say(T1, "@Claude-丁 看")
        self.poll()
        self.assertEqual(len(self.replies(T1)), 1)

    def test_nothing_when_the_roster_cannot_be_read_or_it_is_not_a_typed_name(self):
        self.started()
        self.roster_down = True
        with patch.object(self.core.time, "time", lambda real=time.time: real() + 30):
            self.say(T1, "@Claude-丁 看")
            self.poll()
        self.assertEqual(self.replies(T1), [], "the roster would not refresh")
        self.roster_down = False
        for text in ("@everyone 看", "@here 看", f"<@{CL}> 看", f"<@{JJ}> 看", "@JJ 記一下", "@全部 看",
                     "請 @Claude-丁 看"):
            self.say(T1, text)
        self.say(T1, "@Claude-丁 看", PEER_BOT)
        self.poll()
        self.assertEqual(self.replies(T1), [], "everyone, here, real mentions, the owner, 全部, not at the start, "
                                               "an AI's text")
        with patch.object(self.core.time, "time", lambda real=time.time: real() + 61):
            self.say(T1, "@Claude-丁 看")
            self.poll()
        self.assertEqual(len(self.replies(T1)), 1, "the roster reads again: answered")

    def test_no_roster_thread_nobody_answers(self):
        cfg = dict(self.cfg)
        cfg.pop("roster_thread")
        (self.home / "config.json").write_text(json.dumps(cfg), "utf-8")
        self.started()
        self.say(T1, "@Claude-丁 看")
        self.poll()
        self.assertEqual(self.replies(T1), [])


class SendElsewhere(Fixture):
    """R7a: `send` to a name of another computer."""
    RECEIPT = "已送出（channel {}，id 900000000000000001）"

    def send(self, *argv, sid=A):
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": sid}), \
                patch.object(sys, "argv", ["ai_room.py", "send", *argv]), redirect_stdout(out), redirect_stderr(err):
            try:
                code = self.core.main()
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue().splitlines(), err.getvalue()

    def codex_send(self, *argv, sid=X):
        out, err = io.StringIO(), io.StringIO()
        out.reconfigure = err.reconfigure = lambda **kw: None
        with patch.dict(os.environ, {"CODEX_THREAD_ID": sid}), \
                patch.object(sys, "argv", ["ai_room_codex.py", "send", *argv]), \
                patch.object(self.codex, "config", lambda: self.cfg), \
                patch.object(self.codex, "identity", lambda: ("tok", {"id": CX})), \
                patch.object(self.codex, "check_channel", lambda token, channel: None), \
                patch.object(self.codex, "discord_api", self.api), \
                patch.object(sys, "stdout", out), patch.object(sys, "stderr", err):
            code = self.codex.main()
        return code, out.getvalue(), err.getvalue().splitlines()

    def test_not_joined_there(self):
        code, out, err = self.send("請看", "--to", "Claude-別台", "--thread", T2)
        self.assertEqual((code, out, err), (0, [self.RECEIPT.format(T2),
                                                "Claude-別台 沒有加入這個串：它那台的討論室是 2.1.1 建置 108 以上才會被這一則叫醒，舊版不會；沒回的話請它先加入，或請擁有者點名它。"], ""))
        self.assertEqual(self.send("請看", "--to", "審查", "--thread", T1)[1], [self.RECEIPT.format(T1)], "joined there")
        self.assertEqual(self.send("請看", "--to", "Claude-研究統籌", "--thread", "main")[1], [self.RECEIPT.format(MAIN)])

    def test_nowhere(self):
        code, out, _ = self.send("請看", "--to", "Claude-丁,Claude-研究", "--thread", T1)
        self.assertEqual((code, out), (0, [self.RECEIPT.format(T1), "名冊上沒有 Claude-丁 這個名牌，沒有人會被叫醒。"]))
        self.assertEqual(self.send("請看", "--to", "JJ,全部", "--thread", T1)[1], [self.RECEIPT.format(T1)])

    def test_unreadable_roster_says_nothing(self):
        self.roster_down = True
        code, out, err = self.send("請看", "--to", "Claude-丁,Claude-別台", "--thread", T2)
        self.assertEqual((code, out, err), (0, [self.RECEIPT.format(T2)], ""))

    def test_a_name_in_a_recent_view_is_not_read_again_a_miss_is(self):
        self.send("請看", "--to", "Claude-別台", "--thread", T1)
        self.send("請看", "--to", "Claude-別台", "--thread", T1)
        self.assertEqual(self.roster_reads(), 1)
        code, out, _ = self.send("請看", "--to", "Claude-丁", "--thread", T1)
        self.assertEqual(self.roster_reads(), 2, "「名冊上沒有」 only from a view read during this send")
        self.assertEqual(out[-1], "名冊上沒有 Claude-丁 這個名牌，沒有人會被叫醒。")

    def test_an_older_view_proves_nothing(self):
        # Until F2 (tests/test_send_fresh_view.py) this expected the "not joined" line for Claude-別台
        # from the older view. It may have joined since: nothing is said from a view not read now.
        self.send("請看", "--to", "Claude-別台", "--thread", T1)  # the view is read
        self.roster_down = True
        with patch.object(self.core.time, "time", lambda real=time.time: real() + 31):
            code, out, _ = self.send("請看", "--to", "Claude-丁,Claude-別台", "--thread", T2)
        self.assertEqual(out, [self.RECEIPT.format(T2)])

    def test_codex_side_on_stderr(self):
        self.registry(self.SESSIONS + [{"side": "codex", "session": X, "label": "Codex-丙", "threads": ["main", T1]}])
        code, out, err = self.codex_send("請看", "--to", "Claude-別台,Claude-丁", "--thread", T2)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"channelId": T2, "id": "900000000000000001"})
        self.assertEqual(err, ["Claude-別台 沒有加入這個串：它那台的討論室是 2.1.1 建置 108 以上才會被這一則叫醒，舊版不會；沒回的話請它先加入，或請擁有者點名它。",
                               "名冊上沒有 Claude-丁 這個名牌，沒有人會被叫醒。"])


class WakeCommand(Fixture):
    """Claude 1, core half: the wake text names the Python that runs the hook."""
    ITEM = [{"channel": MAIN, "main": True, "id": "1", "from": "jj", "tag": "", "human": True}]

    def tool(self, exe, script):
        with patch.object(self.core.sys, "executable", exe), patch.object(self.core, "__file__", script):
            return self.core.summary(self.ITEM), self.core.summary(self.ITEM, busy=True)

    def test_no_spaces_forward_slashes_no_quotes(self):
        for said in self.tool(r"C:\Users\x\.ai-room\python\py\python.exe", r"C:\Users\x\.ai-room\ai_room.py"):
            self.assertIn("`C:/Users/x/.ai-room/python/py/python.exe C:/Users/x/.ai-room/ai_room.py read --thread", said)
            self.assertNotIn("`python ", said)
            self.assertNotIn("PowerShell", said)

    def test_pythonw_becomes_python(self):
        folder = self.home / "py"
        folder.mkdir()
        (folder / "python.exe").write_bytes(b"MZ")
        said, _ = self.tool(str(folder / "pythonw.exe"), r"C:\x\ai_room.py")
        self.assertIn(f"`{(folder / 'python.exe').as_posix()} C:/x/ai_room.py read", said)

    def test_a_space_is_quoted_and_powershell_told(self):
        said, busy = self.tool(r"C:\Program Files\Python\python.exe", r"C:\Users\x\.ai-room\ai_room.py")
        for text in (said, busy):
            self.assertIn('`"C:/Program Files/Python/python.exe" "C:/Users/x/.ai-room/ai_room.py" read --thread', text)
            self.assertIn("PowerShell", text)


if __name__ == "__main__":
    unittest.main()
