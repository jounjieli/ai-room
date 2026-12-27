"""After `send`: what the sender is told about a conversation registered on ANOTHER computer
(core/ai_room.py: unjoined_lines) comes only from a roster view read during this send, with the
fake Discord and roster of tests/test_names.py.

The other computer's Claude-別台 is in the cached view as not in thread T2. It joins T2 and its
roster note says so. A conversation here then sends `--to Claude-別台 --thread T2`:

- joined meanwhile: no line (it does get the message);
- the roster will not read again: no line (the older view may be untrue by now);
- still not joined: the line, from a view read now.

A conversation of this computer is read from the registry, as before, with no roster read.

    python -m unittest tests.test_send_fresh_view -v
"""
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_names as tn  # noqa: E402

A, X, T1, T2, MAIN = tn.A, tn.X, tn.T1, tn.T2, tn.MAIN
note, row = tn.note, tn.row

RECEIPT = "已送出（channel {}，id 900000000000000001）"
UNJOINED = "{} 沒有加入這個串：它那台的討論室是 2.1.1 建置 108 以上才會被這一則叫醒，舊版不會；沒回的話請它先加入，或請擁有者點名它。"
HERE = "{} 沒有加入這個串：這一則寫了它的名牌，會叫醒它；之後沒寫它名牌的訊息它收不到，要它一直跟，請它加入。"


def later(seconds):
    return patch.object(time, "time", lambda real=time.time: real() + seconds)


class Base(tn.Fixture):
    send = tn.SendElsewhere.send
    codex_send = tn.SendElsewhere.codex_send

    def cached(self):
        """The view as an earlier send left it: Claude-別台 has joined T1 only."""
        code, out, _ = self.send("請看", "--to", "Claude-別台", "--thread", T2)
        self.assertEqual((code, out), (0, [RECEIPT.format(T2), UNJOINED.format("Claude-別台")]))
        self.assertEqual(self.roster_reads(), 1)

    def joins(self, *threads):
        """The other computer's note, written again with what Claude-別台 has joined now."""
        self.roster_note(*note("Z2", "claude", [row("Claude-研究統籌", ["main", T1]),
                                                row("Claude-別台", [T1, *threads], ["審查"])], minutes_ago=0))


class AnotherComputersConversation(Base):
    def test_joined_meanwhile_no_line(self):
        self.cached()
        self.joins(T2)  # as the line advised
        for to in ("Claude-別台", "審查"):
            with self.subTest(to=to):
                code, out, err = self.send("請看", "--to", to, "--thread", T2)
                self.assertEqual((code, out, err), (0, [RECEIPT.format(T2)], ""))

    def test_joined_meanwhile_no_line_on_the_codex_side(self):
        self.registry(self.SESSIONS + [{"side": "codex", "session": X, "label": "Codex-丙", "threads": ["main", T1]}])
        self.cached()
        self.joins(T2)
        code, out, err = self.codex_send("請看", "--to", "Claude-別台", "--thread", T2)
        self.assertEqual((code, json.loads(out), err), (0, {"channelId": T2, "id": "900000000000000001"}, []))

    def test_the_roster_will_not_read_again_no_line(self):
        self.cached()
        self.joins(T2)
        self.roster_down = True
        code, out, err = self.send("請看", "--to", "Claude-別台", "--thread", T2)
        self.assertEqual((code, out, err), (0, [RECEIPT.format(T2)], ""), "nothing from the older view")
        self.assertEqual(self.roster_reads(), 2, "it was asked")
        self.roster_down = False
        code, out, _ = self.send("請看", "--to", "Claude-別台", "--thread", T2)
        self.assertEqual((out, self.roster_reads()), ([RECEIPT.format(T2)], 2),
                         "a read that failed under 30 seconds ago is not tried again: still nothing")

    def test_the_roster_will_not_read_again_and_it_has_not_joined_no_line_either(self):
        self.cached()
        self.roster_down = True
        with later(31):
            code, out, err = self.send("請看", "--to", "Claude-別台", "--thread", T2)
        self.assertEqual((code, out, err), (0, [RECEIPT.format(T2)], ""), "that it has not joined cannot be known now")

    def test_still_not_joined_the_line_from_a_view_read_now(self):
        self.cached()
        code, out, err = self.send("請看", "--to", "Claude-別台", "--thread", T2)
        self.assertEqual((code, out, err), (0, [RECEIPT.format(T2), UNJOINED.format("Claude-別台")], ""))
        self.assertEqual(self.roster_reads(), 2, "read during this send")

    def test_left_meanwhile_is_not_looked_for(self):
        # The view says it joined: nothing would be said, so nothing is asked (as before).
        self.cached()
        code, out, _ = self.send("請看", "--to", "Claude-別台", "--thread", T1)
        self.assertEqual((out, self.roster_reads()), ([RECEIPT.format(T1)], 1))


class ThisComputersConversation(Base):
    def test_read_from_the_registry_as_before(self):
        self.cached()
        self.roster_down = True
        code, out, err = self.send("請看", "--to", "Claude-研究", "--thread", T2)
        self.assertEqual((code, out, err), (0, [RECEIPT.format(T2), HERE.format("Claude-研究")], ""),
                         "of this computer and named exactly: it is woken by this one, as the line says")
        self.assertEqual(self.send("請看", "--to", "Claude-研究", "--thread", T1)[1], [RECEIPT.format(T1)])
        self.assertEqual(self.roster_reads(), 1, "no roster read for a name of this computer")


if __name__ == "__main__":
    import unittest
    unittest.main()
