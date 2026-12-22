"""A roster note that is too long (core/ai_room.py: publish_roster): the notes (｜負責：…) are
shortened, then left out, before any row is dropped, so every name stays in the note. With the fake
Discord of tests/test_names.py, here with a roster thread that keeps what is posted to it, and a
second computer with a shared folder of its own.

The reviewer's case: this computer (T) has Codex-研究; another computer's Codex side (Z2) has 19
conversations, each in the main channel and one thread with a note of 35 characters, the last one
registered being Codex-研究統籌. Its roster note used to end with 「（還有 1 個對話列不下）」 and lose
that name, so the owner's 「@Codex-研究統籌 幫我看」 woke the long name there and the short one here.

- The 19 conversations fit with every name present and the view is complete; the typed long name
  wakes only the long name.
- A row keeps its name, aliases and ｜參加 part as written; no new kind of line; the note reads the
  same with this build's _roster_read and with the reader of the build before this batch.
- Rows are dropped, with the last line that says so, only when the names alone do not fit.

    python -m unittest tests.test_roster_note_fits -v
"""
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_names as tn  # noqa: E402

X, T1, T2, T3, MAIN, ROSTER = tn.X, tn.T1, tn.T2, tn.T3, tn.MAIN, tn.ROSTER
LIMIT = 1990
CUT = re.compile(r"^（還有 (\d+) 個對話列不下）$")


def conversation(n, label, note="", threads=("main", T1), aliases=()):
    entry = {"side": "codex", "session": f"33333333-aaaa-4bbb-8ccc-{n:012d}", "label": label,
             "threads": list(threads), "reg": f"r{n}"}
    if note:
        entry["note"] = note
    if aliases:
        entry["aliases"] = list(aliases)
    return entry


def nineteen():
    """The reviewer's 19: main channel and one thread each, a note of 35 characters."""
    text = "整理資料、查核結果並回報進度給負責的人，每天下午固定更新一次，有問題先在這裡說明"
    rows = [conversation(n, f"Codex-第{n:02d}號", (f"第{n:02d}項：" + text)[:35]) for n in range(1, 19)]
    return rows + [conversation(19, "Codex-研究統籌", ("跨台統籌：" + text)[:35])]


def read_as_before(text):
    """Names and aliases of one roster note, read as the build before this batch read it
    (_labels_elsewhere of 36ce9ee: these two expressions, line by line)."""
    out = set()
    for line in text.splitlines():
        m = re.match(r"-\s*(?:呼叫\s*[@＠]([^（｜\s]+)|\[([^\]]+)\])", line.strip())
        if not m:
            continue
        out.add(m.group(1) or m.group(2))
        for group in re.findall(r"（(?:別名|舊名)\s*([^）]*)）", line):
            for alias in re.split(r"[、,，\s]+", group):
                if alias.strip("@＠"):
                    out.add(alias.strip("@＠"))
    return out


class Base(tn.Fixture):
    SESSIONS = [{"side": "codex", "session": X, "label": "Codex-研究", "threads": ["main", T1], "reg": "rx"}]
    NOTES = [tn.note("T", "codex", [tn.row("Codex-研究", ["main", T1])])]  # this computer's own note

    def api(self, token, method, path, body=None, files=None):
        """The roster thread keeps what is posted to it or edited in it."""
        if method in ("POST", "PATCH") and path.startswith(f"/channels/{ROSTER}/messages"):
            self.calls.append((method, path))
            at = datetime.now(timezone.utc).isoformat()
            if method == "PATCH":
                found = [m for m in self.msgs.get(ROSTER, []) if m["id"] == path.rsplit("/", 1)[1]]
                if not found:
                    raise RuntimeError('Discord 404: {"message": "Unknown Message", "code": 10008}')
                found[0].update(content=body["content"], edited_timestamp=at)
                return found[0]
            self.roster_note(body["content"], at)
            return self.msgs[ROSTER][-1]
        return super().api(token, method, path, body, files)

    def computer(self, machine, sessions):
        """Another computer: the core loaded for a shared folder of its own, on the same Discord."""
        home = Path(tempfile.mkdtemp(prefix="airoom-fits-"))
        self.addCleanup(shutil.rmtree, home, True)
        with patch.dict(os.environ, {"AI_ROOM_HOME": str(home)}):
            core = tn.load_module(f"ai_room_fits_{machine}", tn.REPO / "core" / "ai_room.py")
        (home / "config.json").write_text(json.dumps({**self.cfg, "machine": machine}), "utf-8")
        (home / "registry.json").write_text(json.dumps({"version": 1, "sessions": sessions},
                                                       ensure_ascii=False), "utf-8")
        core.token_for, core.api = (lambda side: "tok"), self.api
        core.sync_roles = lambda side, force=False: None
        return core

    def published(self, machine="Z2", side="codex"):
        return [m["content"] for m in self.msgs[ROSTER] if m["content"].startswith(f"[{machine}-{side}-名冊]")][-1]

    def note_of(self, sessions, machine="Z2"):
        """What `machine` writes in the roster thread for these conversations, and how it reads here."""
        other = self.computer(machine, sessions)
        other.publish_roster("codex")
        text = self.published(machine)
        names, seen, incomplete = self.core._roster_read(self.msgs[ROSTER], "T")
        return text, names, incomplete


class TheReviewersCase(Base):
    def test_19_conversations_fit_and_the_long_name_wakes_only_the_long_name(self):
        sessions = nineteen()
        z2 = self.computer("Z2", sessions)
        z2.publish_roster("codex")
        text = self.published()
        labels = [s["label"] for s in sessions]
        self.assertEqual([ln.split("｜")[0] for ln in text.splitlines()[2:]], [f"- 呼叫 @{x}" for x in labels],
                         "every conversation has its row, and there is no other line")
        self.assertLessEqual(len(text), LIMIT)
        self.started()  # this computer reads the roster
        view = self.core.roster_view()
        self.assertLessEqual(set(labels), set(view["names"]), "every name is in the view")
        self.assertFalse(view["incomplete"], "and the view is complete")
        z2.poll_once("codex")  # the other computer is running too
        mid = self.say(T1, "@Codex-研究統籌 幫我看")
        self.poll()
        z2.poll_once("codex")
        woken = {s["label"]: [it["id"] for it in z2.take_inbox(s["session"])] for s in sessions}
        self.assertEqual({k: v for k, v in woken.items() if v}, {"Codex-研究統籌": [mid]}, "there: the long name")
        self.assertEqual(self.woken(X), [], "here: not the short name")
        self.assertEqual([t for ch, t in self.posts if ch == T1], [], "and nothing is said")

    def poll(self, side="codex"):
        super().poll(side)

    def started(self, side="codex"):
        super().started(side)


class Shortened(Base):
    LONG = "負責整理每天的資料、查核其他對話的結果、把進度回報給負責的人，遇到問題先在任務串裡說明清楚再往下做"

    def rows(self, text):
        return [ln for ln in text.splitlines() if ln.startswith("- 呼叫")]

    def test_a_note_that_fits_is_written_as_before(self):
        sessions = [conversation(1, "Codex-一", self.LONG, aliases=["審查", "舊名"]), conversation(2, "Codex-二"),
                    conversation(3, "Codex-三", "短", threads=("main", T1, T2))]
        text, names, incomplete = self.note_of(sessions)
        self.assertEqual(text.splitlines()[2:], [
            f"- 呼叫 @Codex-一（別名 @審查、@舊名）｜參加 <#{MAIN}>、<#{T1}>｜負責：{self.LONG}",
            f"- 呼叫 @Codex-二｜參加 <#{MAIN}>、<#{T1}>",
            f"- 呼叫 @Codex-三｜參加 <#{MAIN}>、<#{T1}>、<#{T2}>｜負責：短"])
        self.assertFalse(incomplete)

    def test_notes_are_shortened_and_the_rest_of_each_row_stays(self):
        sessions = [conversation(n, f"Codex-第{n:02d}號", f"{n:02d}" + self.LONG, threads=("main", T1, T2),
                                 aliases=[f"別名{n:02d}"]) for n in range(1, 17)]
        sessions[3]["note"] = "短短的"
        text, names, incomplete = self.note_of(sessions)
        rows = self.rows(text)
        self.assertEqual(len(rows), 16, "no row is dropped")
        self.assertEqual(len(text.splitlines()), 18, "and no other line is added")
        for s, r in zip(sessions, rows):
            parts = r.split("｜")
            self.assertEqual(parts[:2], [f"- 呼叫 @{s['label']}（別名 @{s['aliases'][0]}）",
                                         f"參加 <#{MAIN}>、<#{T1}>、<#{T2}>"])
            self.assertEqual(len(parts), 3)
            self.assertTrue(parts[2].startswith("負責："))
        cut = [r.split("｜負責：")[1] for s, r in zip(sessions, rows) if s["note"] != "短短的"]
        self.assertEqual({len(n) for n in cut}, {len(cut[0])}, "the long notes are cut to one length")
        for s, n in zip([s for s in sessions if s["note"] != "短短的"], cut):
            self.assertTrue(n.endswith("…") and s["note"].startswith(n[:-1]) and len(n) < len(s["note"]), n)
        self.assertEqual(rows[3].split("｜負責：")[1], "短短的", "a note shorter than that stays whole")
        wanted = {s["label"] for s in sessions} | {s["aliases"][0] for s in sessions}
        self.assertEqual((set(names), incomplete), (wanted, False), "read whole by this build")
        self.assertEqual(read_as_before(text), wanted, "and by the build before")
        self.assertEqual({tuple(e["threads"]) for e in names.values()}, {(MAIN, T1, T2)})

    def test_notes_are_left_out_when_shortening_is_not_enough(self):
        sessions = [conversation(n, f"Codex-第{n:02d}號", self.LONG) for n in range(1, 29)]
        text, names, incomplete = self.note_of(sessions)
        self.assertEqual(self.rows(text), [f"- 呼叫 @Codex-第{n:02d}號｜參加 <#{MAIN}>、<#{T1}>" for n in range(1, 29)],
                         "rows as a conversation without a note has always had")
        self.assertEqual(len(text.splitlines()), 30, "and no other line")
        self.assertEqual((len(names), incomplete), (28, False))
        self.assertEqual(len(read_as_before(text)), 28)

    def test_rows_are_dropped_only_when_the_names_alone_do_not_fit(self):
        sessions = [conversation(n, f"Codex-第{n:02d}號長長長長長長的名字", self.LONG, threads=("main", T1, T2))
                    for n in range(1, 41)]
        text, names, incomplete = self.note_of(sessions)
        self.assertLessEqual(len(text), LIMIT)
        missing = int(CUT.match(text.splitlines()[-1]).group(1))
        rows = self.rows(text)
        self.assertEqual(missing + len(rows), 40, "whole rows, counted")
        self.assertNotIn("負責", text, "the notes went before any row did")
        self.assertGreater(len(rows), (LIMIT - 100) // len(rows[0]) - 2, "as many names as fit")
        self.assertEqual((len(names), incomplete), (len(rows), True), "read as cut")

    def test_a_note_long_enough_to_be_taken_for_cut_is_shortened_too(self):
        # _roster_read takes a note of 1900 characters or more for one that may have been cut (older
        # builds cut without saying so): whole but that long, every other computer's view would be
        # incomplete for nothing.
        sessions = [conversation(n, f"Codex-第{n:02d}號", self.LONG) for n in range(1, 17)]
        text, names, incomplete = self.note_of(sessions)
        whole = "\n".join(text.splitlines()[:2] + [f"- 呼叫 @{s['label']}｜參加 <#{MAIN}>、<#{T1}>｜負責：{s['note']}"
                                                   for s in sessions])
        self.assertTrue(1900 <= len(whole) <= LIMIT, f"the case: {len(whole)} characters with the notes whole")
        self.assertEqual((len(self.rows(text)), len(names), incomplete), (16, 16, False))
        self.assertLess(len(text), 1900)
        self.assertIn("…", text)


if __name__ == "__main__":
    import unittest
    unittest.main()
