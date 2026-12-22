"""THE LAST TIDY knows what the core has written since build 77 (plugin_life.py, REMOVAL 18).

After both sides were removed, three kinds of files of the product's own stayed under state/ and were
listed to the owner as 「不是程式寫的樣子（可能是你放的）」:
  - roster-view.json, what the other computers published, as the core last read it;
  - claude-host/<app session>.json, .tell and .lock, by which a registration follows a conversation
    whose id the desktop app changed;
  - inbox/<id>.jsonl.<process>-<time>-<n>.taking, mail queued under an id the conversation had
    before, set aside for its new one.
Here the core itself writes them (a registration that follows, the roster read once and once failing),
both sides are removed, and nothing is left. The Claude side's own round already takes claude-host/
whole, as a folder named for it; the last tidy meets what is written there after that round listed
what it takes (a hook of a conversation still open), and the test puts the same notes there again.
What is not as the core writes it stays: an app session's id is any letters and digits, so its two
notes go only with the fields the core writes there.

Offline, in isolated folders, nothing started (tests/test_dcroom.py's room).

    python -m unittest tests.test_tidy_new_files -v
"""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dcroom as d  # noqa: E402

OLD, NEW = "11111111-aaaa-4bbb-8ccc-00000000000a", "11111111-aaaa-4bbb-8ccc-00000000000b"
LEFT_OLD, LEFT = "22222222-aaaa-4bbb-8ccc-00000000000a", "22222222-aaaa-4bbb-8ccc-00000000000b"
HOST, HOST2 = "local_0a0a0a0a-1111-4222-8333-444444444444", "local_0b0b0b0b-1111-4222-8333-444444444444"

# The files, written by the core's own functions: sys.argv[1] is the plugin's lib folder.
AS_THE_CORE_WRITES = r'''
import sys, json, os, time
sys.path.insert(0, sys.argv[1])
import ai_room as core
plan = json.loads(sys.stdin.read())
OLD, NEW, HOST = plan["old"], plan["new"], plan["host"]
core._started_by_app = lambda: True  # a test's process tree is not the desktop app's
os.environ["CLAUDE_CODE_HOST_SESSION_ID"] = HOST

# A Claude conversation registered; its first hook keeps its app session (claude-host/<host>.json).
os.environ["CLAUDE_CODE_SESSION_ID"] = OLD
data = core.load()
data["sessions"].append({"side": "claude", "session": OLD, "label": "Claude-A", "threads": [], "joined": time.time()})
core.save(data)
assert core._follow("claude", OLD)["host"] == HOST
# Mail under both ids, then the app changes the id: the entry follows, and it is still to be told (.tell).
core.deliver(OLD, {"id": "1", "channel": "2", "text": "before"})
core.deliver(NEW, {"id": "3", "channel": "2", "text": "after"})
os.environ["CLAUDE_CODE_SESSION_ID"] = NEW
assert core._follow("claude", NEW)["session"] == NEW
# A late hook of the old id looks whether there is a line to say: it takes the lock, leaves the line.
os.environ["CLAUDE_CODE_SESSION_ID"] = OLD
assert core._followed_line("claude", OLD) == ""

# A conversation that has left since: its mail, set aside when it followed, was never taken.
inbox = core.inbox_path(plan["left_old"])
core.deliver(plan["left_old"], {"id": "4", "channel": "2", "text": "queued"})
core.deliver(plan["left"], {"id": "5", "channel": "2", "text": "queued later"})
inbox.with_name(inbox.name + ".999999999.taking").write_text(json.dumps({"id": "6"}) + "\n", "utf-8")  # a take cut short
core._carry_inbox(plan["left_old"], plan["left"])

# The roster thread read once, then a read that fails: both keep roster-view.json.
core.api = lambda token, method, path, body=None, files=None: []
assert core.roster_view("tok", refresh_after=0)["fresh"]
def down(*a, **k):
    raise RuntimeError("Discord 503: down")
core.api = down
core.roster_view("tok", refresh_after=0)
assert core.read_json(core.STATE / "roster-view.json", {})["failed"] == "heal"

# Writes cut short (write_json's own tmp name), whole as they were written.
note = core._host_note(HOST)
for path in (core.STATE / "roster-view.json", note, note.with_suffix(".tell")):
    path.with_name(path.name + ".4242.tmp").write_bytes(path.read_bytes())
print(json.dumps(sorted(str(p.relative_to(core.STATE)).replace(os.sep, "/") for p in core.STATE.rglob("*") if p.is_file())))
'''

LIFE = "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as pl; "


class TidyKnowsTheNewFiles(unittest.TestCase):
    setUp, tearDown = d.Room.setUp, d.Room.tearDown
    plugin, run_py, setup_cmd, life, install, plan = (d.Room.plugin, d.Room.run_py, d.Room.setup_cmd,
                                                      d.Room.life, d.Room.install, d.Room.plan)

    def state_files(self):
        state = self.room / "state"
        return sorted(p.relative_to(state).as_posix() for p in state.rglob("*") if p.is_file())

    def written(self, root):
        return self.run_py(root, AS_THE_CORE_WRITES, {"old": OLD, "new": NEW, "host": HOST,
                                                      "left_old": LEFT_OLD, "left": LEFT})

    def test_both_sides_removed_with_these_present_nothing_is_left(self):
        roots = self.install(("claude", "codex"))
        before = self.written(roots["claude"])
        new = ["roster-view.json", "roster-view.json.4242.tmp", f"claude-host/{HOST}.json",
               f"claude-host/{HOST}.json.4242.tmp", f"claude-host/{HOST}.tell", f"claude-host/{HOST}.tell.4242.tmp",
               f"claude-host/{HOST}.lock"]
        for name in new:
            self.assertIn(name, before, "the core wrote it")
        asides = [n for n in before if re.fullmatch(rf"inbox/{LEFT}\.jsonl\.\d+-\d+-(?:\d+|inbox)\.taking", n)]
        self.assertEqual(len(asides), 2, before)  # the old inbox, and its take cut short
        self.assertTrue(any(re.fullmatch(rf"inbox/{NEW}\.jsonl\.\d+-\d+-inbox\.taking", n) for n in before), before)

        # The Claude side goes first. Its own round takes the folder named for it whole (rule 4 of a
        # removal: side_state_names), and its conversation's files by their id. What a hook of a
        # conversation still open writes after that round listed what it takes is on no list: the
        # same notes again, as the core wrote them.
        state = self.room / "state"
        notes = {p: p.read_bytes() for p in (state / "claude-host").iterdir()}
        self.assertEqual(sorted(p.relative_to(state).as_posix() for p in notes), sorted(n for n in new if "/" in n))
        first = json.loads(self.life(roots["claude"], "uninstall", "--side", "claude", "--json"))
        self.assertFalse((state / "claude-host").exists(), "the Claude side's round took its folder")
        self.assertEqual([n for n in self.state_files() if NEW in n or OLD in n], [], "and its conversation's files")
        (state / "claude-host").mkdir()
        for path, raw in notes.items():
            path.write_bytes(raw)
        last = json.loads(self.life(roots["codex"], "uninstall", "--side", "codex", "--json"))
        for name in new + asides + [f"inbox/{LEFT}.jsonl"]:
            self.assertIn(str(state / name), last["cleared"], "the last tidy took it")
        self.assertIn(str(state / "claude-host"), last["cleared"], "and its folder, once empty")
        self.assertEqual(self.state_files(), [])
        self.assertFalse(state.exists(), "state/ went too")
        self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["config.json"], "only the owner's settings stay")
        kept = [p for rep in (first, last) for key in ("kept_for_you", "added") for p in rep.get(key) or []]
        self.assertEqual([p for p in kept if "state" in Path(p).parts], [], "nothing of these is listed as the owner's")
        said = json.dumps(self.run_py(roots["claude"], "import sys, json; sys.path.insert(0, sys.argv[1]); "
                                      "import plugin_setup as ps; print(json.dumps(ps.tidy_row('claude', True)))"),
                          ensure_ascii=False)
        self.assertNotIn("可能是你放的", said)
        self.assertIn("沒有留下要你處理的東西", said)

    def removed_but_not_tidied(self):
        """The Claude side alone, removed, THE LAST TIDY not run yet: the plugin's root."""
        roots = self.install(("claude",))
        self.run_py(roots["claude"], LIFE + "pl.clear_leftovers = lambda: []; print(json.dumps(pl.uninstall('claude')))")
        return roots["claude"]

    def tidy(self, root):
        return self.run_py(root, LIFE + "print(json.dumps(pl.clear_leftovers()))")

    def test_what_is_not_as_the_core_writes_it_stays(self):
        root = self.removed_but_not_tidied()
        state = self.room / "state"
        host, inbox = state / "claude-host", state / "inbox"
        host.mkdir(parents=True, exist_ok=True)
        inbox.mkdir(parents=True, exist_ok=True)
        ours = {
            host / "local_ok.json": {"session": NEW, "not": [OLD], "refused": {"session": OLD, "why": "x", "when": "y"}},
            host / "local_ok.tell": {"to": NEW, "from": OLD, "label": "Claude-A"},
            host / "plain-id_1.json": {},
            state / "roster-view.json": {"t": 1.0, "names": {}, "seen": [], "incomplete": False},
            inbox / f"{LEFT}.jsonl.123-456-0.taking": {"id": "1"},
            inbox / f"{LEFT}.jsonl.123-456-inbox.taking": {"id": "2"},
        }
        for path, data in ours.items():
            path.write_text(json.dumps(data) + "\n", "utf-8")
        (host / "local_ok.lock").write_bytes(b"")
        theirs = {
            host / "my-notes.json": json.dumps({"todo": ["call back"]}),  # a field the core never writes
            host / "local_list.json": json.dumps(["a", "b"]),  # not an object
            host / "local_mine.tell": json.dumps({"to": NEW, "note": "mine"}),
            host / "local_text.json": "not JSON at all",
            host / "local_busy.lock": "written to",
            host / "notes.txt": "mine",
            host / "local.with.dots.json": json.dumps({"session": NEW}),  # no app session id has a dot
            state / "roster-view.json.bak": json.dumps({"t": 1.0}),
            state / "roster-view-mine.json": json.dumps({"t": 1.0}),
            inbox / f"{LEFT}.jsonl.123-456-mine.taking": json.dumps({"id": "3"}),
            inbox / f"{LEFT}.jsonl.backup.taking": json.dumps({"id": "4"}),
            inbox / f"{LEFT}.jsonl.123-456.taking": json.dumps({"id": "5"}),
        }
        for path, text in theirs.items():
            path.write_text(text, "utf-8")
        cleared = self.tidy(root)
        for path in [*ours, host / "local_ok.lock"]:
            self.assertIn(str(path), cleared)
            self.assertFalse(path.exists(), path)
        for path, text in theirs.items():
            self.assertEqual(path.read_text("utf-8"), text, f"{path.name}: not as the core writes it, untouched")
        self.assertEqual(self.state_files(), sorted(p.relative_to(state).as_posix() for p in theirs))

    def test_an_app_session_an_entry_still_has_keeps_its_notes(self):
        """As with a conversation's own files: while the registry lists one, what is kept for it stays."""
        root = self.removed_but_not_tidied()
        state = self.room / "state"
        host = state / "claude-host"
        host.mkdir(parents=True, exist_ok=True)
        (self.room / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "gemini", "session": NEW, "label": "G", "host": HOST}]}), "utf-8")
        for name in (HOST, HOST2):
            (host / f"{name}.json").write_text(json.dumps({"session": NEW, "not": []}), "utf-8")
            (host / f"{name}.tell").write_text(json.dumps({"to": NEW, "from": OLD, "label": "G"}), "utf-8")
            (host / f"{name}.lock").write_bytes(b"")
        self.tidy(root)
        self.assertEqual(sorted(p.name for p in host.iterdir()), [f"{HOST}.json", f"{HOST}.lock", f"{HOST}.tell"],
                         "the one the entry has stays whole; the other one's went")
        (self.room / "registry.json").write_text("{ cannot be read", "utf-8")
        (host / f"{HOST2}.json").write_text(json.dumps({"session": NEW}), "utf-8")
        self.tidy(root)
        self.assertTrue((host / f"{HOST2}.json").exists(), "the registry cannot be read: every one stays")


if __name__ == "__main__":
    unittest.main()
