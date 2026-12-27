"""Pause -> notification -> paged read, and malformed recipients in the same address list."""
from unittest import main
from tests.test_delivery_rules import Fixture, A, B, MAIN, T1, T3


class BulkHandoff(Fixture):
    def test_retains_earliest_direct_and_last_broadcast(self):
        self.started()
        ordered = []
        for size in (201, 400):
            self.say(MAIN, "!停")
            self.poll()
            for i in range(size):
                to = "Claude-甲" if i % 57 == 0 else "全部"
                ordered.append(self.ai(T1, f"[Bot]→[{to}]：訊息 {i}"))
                if (i+1) % 49 == 0:
                    self.poll()
            self.poll()
            self.say(MAIN, "!繼續")
            self.poll()
            self.assertEqual(ordered, self.core._told_ids(A, T1))
            self.core._note_notified(A, self.inbox(A))
            self.assertEqual(ordered, self.core._told_ids(A, T1))
        # Use the real per-ID backlog reader, including remaining IDs after every acknowledgement.
        by_id = {m['id']: m for m in self.msgs[T1]}
        self.core.api = lambda token, method, path: by_id[path.rsplit('/', 1)[-1]]
        received = []
        while len(received) < len(ordered):
            page = self.core._read_backlog("fake", A, T1, set())
            ids = [m["id"] for m in page["found"]]
            self.assertTrue(ids)
            self.assertLessEqual(len(ids), self.core.BACKLOG_PER_READ)
            received.extend(ids)
            self.core._mark_read(A, T1, ids)
            self.assertEqual(ordered[len(received):], self.core._told_ids(A, T1))
        self.assertEqual(ordered, received)
        self.assertEqual(601, len(set(received)))

    def test_many_recipients_and_malformed_start(self):
        self.started()
        bad = "X"*42
        long_list = ",".join([f"{'C'*36}{i:02d}" for i in range(7)])
        both = [self.ai(T3, "@Claude-甲、＠Claude-乙 測試"),
                self.ai(T3, f"@{bad} @Claude-甲 @Claude-乙 測試"),
                self.ai(T3, f"@Claude-乙，@{bad}，＠Claude-甲 測試"),
                self.ai(T3, f"[Bot]→[Claude-甲,{long_list},Claude-乙]：測試"),
                self.ai(T3, "[Bot]→[Claude-甲,Claude-甲,Claude-乙]：重複名牌")]
        only_b = self.ai(T3, f"@{bad} @Claude-乙 內文 @Claude-甲")
        self.ai(T3, "[Bot]→[全部]：Claude-甲 Claude-乙")
        self.poll()
        self.assertEqual(self.ids(A), [(T3, mid) for mid in both])
        self.assertEqual(self.ids(B), [(T3, mid) for mid in [*both, only_b]])

    def test_whole_body_with_46_recipients(self):
        c = self.core
        tags = ["X" * 38 + str(n).zfill(2) for n in range(46)]
        head = "[Bot]→[" + ",".join(tags) + "]："
        self.assertEqual(c.parse_header(head)[1], tags)
        self.assertEqual(c._send_parts("JOB", head, ""), ["JOB"])
        text = "🍀" * 321 + "JOB"
        parts = c._send_parts(text, head, " <@1234>")
        self.assertEqual("".join(parts), text)
        for i, part in enumerate(parts):
            body = f"{head}（{i+1}/{len(parts)}）{part} <@1234>"
            self.assertLessEqual(len(body.encode("utf-16-le")), 4000)
        with self.assertRaises(SystemExit):
            c._send_parts("JOB", "X"*2000, "")


if __name__=="__main__":
    main()
