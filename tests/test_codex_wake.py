"""Codex conversations that end their turn and are woken through the app, and the collector's
online connection. All ids, paths and tokens here are made up."""
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import unittest

REPO = Path(__file__).resolve().parents[1]
HOME = Path(tempfile.mkdtemp(prefix="codex-wake-fixture-"))
os.environ["AI_ROOM_HOME"] = str(HOME)
sys.path.insert(0, str(REPO / "codex"))
sys.path.insert(0, str(REPO / "core"))
import ai_room as room  # noqa: E402
import ai_room_codex as bridge  # noqa: E402

SID = "00000000-0000-4000-8000-0000000000a1"
OTHER = "00000000-0000-4000-8000-0000000000a2"
CHANNEL = "200000000000000003"
MID = "500000000000000001"
MID2 = "500000000000000002"



class Args:
    lifetime = 604800.0
    bound_thread = None


class Fixture(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(HOME, ignore_errors=True)
        HOME.mkdir(parents=True)
        (HOME / "registry.json").write_text(json.dumps({"version": 1, "sessions": [
            {"side": "codex", "session": SID, "label": "Codex", "threads": [CHANNEL]}]}), "utf-8")
        os.environ["CODEX_THREAD_ID"] = SID
        self.queued, self.linked = [], []
        self.saved = {name: getattr(bridge, name) for name in
                      ("app_wake", "app_codex", "queue_notice", "wake_link", "thread_busy", "wait_blocking",
                       "wake_lock", "config", "check_channel", "identity")}
        self.read_event = room.read_event
        self.room_saved = {name: getattr(room, name) for name in ("config", "api", "waiter_alive", "_worked_since")}
        self.paths = {name: getattr(room, name) for name in ("ROOT", "REGISTRY", "CONFIG", "STATE", "FILES")}
        room.ROOT, room.REGISTRY, room.CONFIG = HOME, HOME / "registry.json", HOME / "config.json"
        room.STATE, room.FILES = HOME / "state", HOME / "files"
        bridge.config = lambda: {"main": CHANNEL}
        bridge.check_channel = lambda *args: None
        bridge.identity = lambda: ("fixture.test.credential", {"bot": True, "id": "400000000000000002"})
        bridge.app_wake = lambda: "codex.exe"
        bridge.app_codex = lambda: "codex.exe"
        bridge.thread_busy = lambda sid: False
        bridge.queue_notice = lambda exe, sid, text: self.queued.append((exe, sid, text))
        bridge.wake_link = lambda sid: self.linked.append(sid)
        bridge.wait_blocking = lambda args, event=None: "blocking"
        self.out = io.StringIO()
        self.stdout, sys.stdout = sys.stdout, self.out

    def tearDown(self):
        sys.stdout = self.stdout
        for name, value in self.saved.items():
            setattr(bridge, name, value)
        room.read_event = self.read_event
        for name, value in list(self.paths.items()) + list(self.room_saved.items()):
            setattr(room, name, value)

    def event(self, turn="turn-1", sid=SID):
        room.read_event = lambda: {"session_id": sid, "turn_id": turn, "hook_event_name": "Stop"}

    def mail(self, mid=MID, sid=SID, human=True):
        room.deliver(sid, {"channel": CHANNEL, "id": mid, "human": human})

    def printed(self):
        text = self.out.getvalue().strip()
        return json.loads(text) if text else None

    def idle(self, sid=SID):
        return room.read_json(room.idle_path(sid), None)


class StopHook(Fixture):
    def test_no_mail_marks_idle_and_lets_the_turn_end(self):
        self.event()
        self.assertEqual(bridge.wait(Args()), 0)
        self.assertIsNone(self.printed())
        self.assertEqual(self.idle()["turn_id"], "turn-1")

    def test_mail_waiting_goes_on_at_once_and_is_not_said_twice(self):
        self.mail()
        self.event()
        bridge.wait(Args())
        said = self.printed()
        self.assertEqual(said["decision"], "block")
        self.assertIn("[Discord 喚醒]", said["reason"])
        self.assertIsNone(self.idle())
        self.out.truncate(0), self.out.seek(0)
        bridge.wait(Args())  # the same turn ends again without reading: told once only
        self.assertIsNone(self.printed())
        self.assertIsNotNone(self.idle())

    def test_without_app_wake_it_waits_as_before(self):
        bridge.app_wake = lambda: None
        self.event()
        self.assertEqual(bridge.wait(Args()), "blocking")
        self.assertIsNone(self.idle())

    def test_unregistered_conversation_does_nothing(self):
        self.event(sid=OTHER)
        os.environ["CODEX_THREAD_ID"] = OTHER
        self.assertEqual(bridge.wait(Args()), 0)
        self.assertIsNone(self.idle(OTHER))

    def test_interrupted_turn_is_not_marked_and_interrupt_clears_a_mark(self):
        self.event()
        bridge.wait(Args())
        self.assertIsNotNone(self.idle())
        bridge.interrupt(Args())
        self.assertIsNone(self.idle())
        bridge.wait(Args())  # the Stop hook of the interrupted turn
        self.assertIsNone(self.idle())

    def test_unregistered_conversation_never_looks_for_the_app(self):
        def looked():
            raise AssertionError("an unregistered conversation looked for the app")
        bridge.app_wake = looked
        self.event(sid=OTHER)
        os.environ["CODEX_THREAD_ID"] = OTHER
        self.assertEqual(bridge.wait(Args()), 0)

    def test_stopped_by_hand_between_the_first_look_and_the_lock(self):
        real = bridge.wake_lock

        def interrupt_lands_first(sid, tries=50):
            room.write_json(bridge.cancellation(sid, "turn-1"), {"turn_id": "turn-1"})
            return real(sid, tries)
        bridge.wake_lock = interrupt_lands_first
        self.mail()
        self.event()
        self.assertEqual(bridge.wait(Args()), 0)
        self.assertIsNone(self.printed())  # nothing said, the turn ends
        self.assertIsNone(self.idle())     # and it is not woken later

    def test_interrupt_waits_for_a_stop_hook_writing_its_mark(self):
        self.event()
        done = []
        worker = threading.Thread(target=lambda: done.append(bridge.interrupt(Args())))
        with bridge.wake_lock(SID):
            worker.start()
            time.sleep(0.2)
            self.assertEqual(done, [])  # held off by the lock
            room.write_json(room.idle_path(SID), {"side": "codex", "turn_id": "turn-1", "since": time.time()})
        worker.join(5)
        self.assertEqual(done, [0])
        self.assertIsNone(self.idle())


class Waking(Fixture):
    def end_turn(self, turn="turn-1"):
        self.event(turn)
        bridge.wait(Args())
        self.out.truncate(0), self.out.seek(0)

    def test_mail_for_an_idle_conversation_queues_one_notice_and_wakes_it(self):
        self.end_turn()
        self.mail()
        bridge.wake_idle()
        self.assertEqual(len(self.queued), 1)
        exe, sid, text = self.queued[0]
        self.assertEqual((exe, sid), ("codex.exe", SID))
        self.assertIn("[Discord 喚醒]", text)
        self.assertIn(CHANNEL, text)
        self.assertEqual(self.linked, [SID])
        self.assertIsNone(self.idle())  # woken: not woken again for the same mail
        bridge.wake_idle()
        self.assertEqual(len(self.queued), 1)
        window = room.read_json(bridge.window_path(SID), {})
        self.assertTrue(window["pending"])

    def test_the_woken_turn_takes_over_what_the_wake_said(self):
        self.end_turn()
        self.mail()
        bridge.wake_idle()
        self.end_turn("turn-2")  # the woken turn ends without reading: not said again
        self.assertIsNotNone(self.idle())
        self.assertEqual(room.read_json(bridge.window_path(SID), {})["turn_id"], "turn-2")
        self.mail(MID2)
        bridge.wake_idle()  # but new mail wakes it again
        self.assertEqual(len(self.queued), 2)

    def test_a_busy_conversation_is_left_to_its_own_steps(self):
        self.end_turn()
        self.mail()
        bridge.thread_busy = lambda sid: True
        bridge.wake_idle()
        self.assertEqual(self.queued, [])
        self.assertIsNotNone(self.idle())

    def test_a_failed_wake_is_tried_again_later_and_does_not_count_as_listening(self):
        self.end_turn()
        self.mail()

        def broken(exe, sid, text):
            raise RuntimeError("codex queue 1: no such thread")
        bridge.queue_notice = broken
        bridge.wake_idle()
        note = self.idle()
        self.assertIn("no such thread", note["failed"])
        self.assertEqual(self.linked, [])
        bridge.queue_notice = lambda exe, sid, text: self.queued.append(sid)
        bridge.wake_idle()  # within the minute: not yet
        self.assertEqual(self.queued, [])
        room.write_json(room.idle_path(SID), {**note, "retry_after": 0})
        bridge.wake_idle()
        self.assertEqual(self.queued, [SID])

    def test_a_conversation_that_left_the_room_is_forgotten(self):
        self.end_turn()
        (HOME / "registry.json").write_text(json.dumps({"version": 1, "sessions": []}), "utf-8")
        self.mail()
        bridge.wake_idle()
        self.assertEqual(self.queued, [])
        self.assertIsNone(self.idle())

    def test_waking_turned_off_drops_marks_and_they_no_longer_count(self):
        self.end_turn()
        self.mail()
        bridge.config = lambda: {"main": CHANNEL, "codex_wake": False}
        bridge.wake_idle()
        self.assertEqual(self.queued, [])
        self.assertIsNone(self.idle())

    def test_a_failed_wake_link_keeps_the_notice_and_tries_only_the_link_again(self):
        self.end_turn()
        self.mail()
        logs = []

        def no_link(sid):
            raise OSError("no handler for the link")
        bridge.wake_link = no_link
        bridge.wake_idle(logs.append)
        self.assertEqual(len(self.queued), 1)
        note = self.idle()
        self.assertTrue(note["queued"])
        self.assertIn("wake link", note["failed"])
        self.assertFalse(any(line.startswith("woke") for line in logs))
        self.mail(MID2)
        bridge.wake_idle(logs.append)  # within the wait: nothing
        self.assertEqual((len(self.queued), self.linked), (1, []))
        bridge.wake_link = lambda sid: self.linked.append(sid)
        room.write_json(room.idle_path(SID), {**self.idle(), "retry_after": 0})
        bridge.wake_idle(logs.append)
        self.assertEqual(len(self.queued), 1)  # not queued a second time
        self.assertEqual(self.linked, [SID])
        self.assertIsNone(self.idle())
        self.assertTrue(logs[-1].startswith("woke"))

    def test_a_queued_notice_the_app_already_sent_is_left_to_that_turn(self):
        self.end_turn()
        self.mail()
        bridge.wake_link = lambda sid: (_ for _ in ()).throw(OSError("no handler"))
        bridge.wake_idle()
        room.write_json(room.idle_path(SID), {**self.idle(), "retry_after": 0})
        bridge.thread_busy = lambda sid: True
        bridge.wake_link = lambda sid: self.linked.append(sid)
        bridge.wake_idle()
        self.assertEqual(self.linked, [])

    def test_failures_wait_longer_each_time_up_to_an_hour(self):
        first = bridge.retry_later({"side": "codex"}, "x")
        second = bridge.retry_later(first, "x")
        self.assertEqual((first["fails"], second["fails"]), (1, 2))
        self.assertGreater(second["retry_after"] - time.time(), 100)
        self.assertLessEqual(bridge.retry_later({"fails": 30}, "x")["retry_after"] - time.time(), 3601)

    def test_a_mark_left_for_a_turn_stopped_by_hand_is_dropped(self):
        self.end_turn()
        room.write_json(bridge.cancellation(SID, "turn-1"), {"turn_id": "turn-1"})
        self.mail()
        bridge.wake_idle()
        self.assertEqual(self.queued, [])
        self.assertIsNone(self.idle())

    def test_a_step_of_a_working_turn_clears_the_mark_and_takes_over(self):
        self.end_turn()
        self.mail()
        bridge.wake_idle()
        self.mail(MID2)
        room.read_event = lambda: {"session_id": SID, "turn_id": "turn-2", "hook_event_name": "PostToolUse"}
        room.write_json(room.idle_path(SID), {"side": "codex", "turn_id": "turn-1", "since": 0})
        bridge.check(Args())
        said = self.printed()
        self.assertIn("[Discord 收件匣]", said["hookSpecificOutput"]["additionalContext"])
        self.assertIsNone(self.idle())
        window = room.read_json(bridge.window_path(SID), {})
        self.assertEqual(window["turn_id"], "turn-2")
        self.assertFalse(window["pending"])


class UnreadAlert(Fixture):
    """A conversation left to be woken does not count as waiting for the alert: mail still unread
    after the alert's wait was told and not read, or could not be woken for."""

    def alerts(self, mid, mail_time):
        posted = []
        room.api = lambda token, method, path, body=None, files=None: posted.append((path, body))
        room.waiter_alive = lambda sid: False
        room._worked_since = lambda sid, t: False
        marks = {mid: {"alert": [SID], "waiting": [SID], "ch": CHANNEL, "t": mail_time}}
        room._unread_alerts("fixture.test.credential", {"unread_alert": 600, "humans": ["300000000000000001"]},
                            marks, [{"session": SID, "label": "Codex"}])
        return posted

    def test_an_idle_mark_does_not_hold_back_the_alert(self):
        now = time.time()
        for since in (now - 2000, now):  # mail before the mark (told, unread) and after it (not woken)
            with self.subTest(since=since):
                room.write_json(room.idle_path(SID), {"side": "codex", "turn_id": "turn-2", "since": since})
                posted = self.alerts(MID if since < now else MID2, now - 1000)
                self.assertEqual(len(posted), 1)
                self.assertIn("@Codex", posted[0][1]["content"])

    def test_recent_mail_or_recent_work_is_not_alerted(self):
        room.write_json(room.idle_path(SID), {"side": "codex", "turn_id": "turn-2", "since": time.time()})
        self.assertEqual(self.alerts(MID, time.time() - 60), [])  # not yet past the wait
        posted = []
        room.api = lambda token, method, path, body=None, files=None: posted.append(path)
        room._worked_since = lambda sid, t: True  # restored by tearDown
        room._unread_alerts("fixture.test.credential", {"unread_alert": 600, "humans": ["300000000000000001"]},
                            {MID2: {"alert": [SID], "waiting": [SID], "ch": CHANNEL, "t": time.time() - 1000}},
                            [{"session": SID, "label": "Codex"}])
        self.assertEqual(posted, [])  # working: told between its steps


class Busy(unittest.TestCase):
    def test_last_turn_event_decides(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "rollout.jsonl"
            saved = bridge.session_log
            bridge.session_log = lambda sid: log
            try:
                line = lambda kind: json.dumps({"type": "event_msg", "payload": {"type": kind}},
                                               separators=(",", ":")) + "\n"
                log.write_text(line("task_started") + line("task_complete"), "utf-8")
                self.assertIs(bridge.thread_busy(SID), False)
                log.write_text(line("task_complete") + line("task_started"), "utf-8")
                self.assertIs(bridge.thread_busy(SID), True)
                quoted = json.dumps({"type": "response_item", "payload": {"text": '"type":"task_complete"'}},
                                    separators=(",", ":")) + "\n"
                log.write_text(line("task_started") + quoted, "utf-8")
                self.assertIs(bridge.thread_busy(SID), True)  # words inside a message do not count
                log.write_text("{}\n", "utf-8")
                self.assertIsNone(bridge.thread_busy(SID))
                bridge.session_log = lambda sid: None
                self.assertIsNone(bridge.thread_busy(SID))
            finally:
                bridge.session_log = saved


class AppWake(unittest.TestCase):
    def test_off_by_config_or_without_a_collector(self):
        saved = (bridge.config, room.receiver_alive, bridge.app_codex)
        try:
            bridge.app_codex = lambda: "codex.exe"
            room.receiver_alive = lambda side: True
            bridge.config = lambda: {"main": CHANNEL, "codex_wake": False}
            self.assertIsNone(bridge.app_wake())
            bridge.config = lambda: {"main": CHANNEL}
            self.assertEqual(bridge.app_wake(), "codex.exe")
            room.receiver_alive = lambda side: False
            self.assertIsNone(bridge.app_wake())
        finally:
            bridge.config, room.receiver_alive, bridge.app_codex = saved


# ---------------------------------------------------------------- the online connection

def server_frame(payload, opcode=1, fin=True):
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    head = bytes([(0x80 if fin else 0) | opcode])
    n = len(data)
    if n < 126:
        head += bytes([n])
    elif n < 65536:
        head += bytes([126]) + n.to_bytes(2, "big")
    else:
        head += bytes([127]) + n.to_bytes(8, "big")
    return head + data


def client_frames(raw):
    """Unmask what the client sent: [(opcode, bytes)]."""
    out, i = [], 0
    while i < len(raw):
        op, n, i = raw[i] & 0x0F, raw[i + 1] & 0x7F, i + 2
        assert raw[i - 1] & 0x80, "client frames must be masked"
        if n == 126:
            n, i = int.from_bytes(raw[i:i + 2], "big"), i + 2
        elif n == 127:
            n, i = int.from_bytes(raw[i:i + 8], "big"), i + 8
        mask, i = raw[i:i + 4], i + 4
        out.append((op, bytes(b ^ mask[k % 4] for k, b in enumerate(raw[i:i + n]))))
        i += n
    return out


class FakeSocket:
    def __init__(self, chunks):
        self.chunks, self.sent, self.timeout = list(chunks), b"", None

    def sendall(self, data):
        self.sent += data
        if (self.sent.startswith(b"GET ") and len(self.chunks) and isinstance(self.chunks[0], str)
                and self.chunks[0].startswith("ACCEPT")):
            import base64, hashlib
            variant = self.chunks[0]
            key = self.sent.split(b"Sec-WebSocket-Key: ")[1].split(b"\r\n")[0]
            if variant == "ACCEPT-bad-key":
                key = b"dGhlIHNhbXBsZSBub25jZQ=="
            accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
            lines = [b"HTTP/1.0 101 Switching Protocols" if variant == "ACCEPT-http10"
                     else b"HTTP/1.1 101 Switching Protocols"]
            if variant == "ACCEPT-mixed-case":
                lines += [b"upgrade: WebSocket", b"connection: keep-alive, Upgrade",
                          b"sec-websocket-accept: " + accept]
            else:
                if variant != "ACCEPT-no-upgrade":
                    lines.append(b"Upgrade: websocket")
                if variant != "ACCEPT-no-connection":
                    lines.append(b"Connection: Upgrade")
                lines.append(b"Sec-WebSocket-Accept: " + accept)
            self.chunks[0] = b"\r\n".join(lines) + b"\r\n\r\n"

    def recv(self, n):
        if not self.chunks:
            import socket
            raise socket.timeout()
        chunk = self.chunks.pop(0)
        if chunk == "TIMEOUT":
            import socket
            raise socket.timeout()
        return chunk

    def settimeout(self, t):
        self.timeout = t

    def close(self):
        pass


class GatewayClient(unittest.TestCase):
    def test_handshake_frames_pieces_and_pings(self):
        hello = server_frame({"op": 10, "d": {"heartbeat_interval": 41250}})
        big = {"op": 0, "t": "READY", "s": 1, "d": {"pad": "x" * 70000}}
        whole = server_frame(big)
        parts = [server_frame(b'{"op": 11', opcode=1, fin=False), server_frame(b"}", opcode=0)]
        sock = FakeSocket(["ACCEPT", hello[:1], hello[1:], whole[:5000], "TIMEOUT", whole[5000:],
                           server_frame(b"hi", opcode=9)] + parts)
        gw = room.Gateway(sock=sock)
        sent = sock.sent.split(b"\r\n\r\n", 1)
        self.assertIn(b"Upgrade: websocket", sent[0])
        self.assertIn(room.UA.encode(), sent[0])
        self.assertEqual(gw.recv()["op"], 10)
        self.assertIsNone(gw.recv())  # a timeout in the middle of a frame keeps what came
        self.assertEqual(len(gw.recv()["d"]["pad"]), 70000)
        self.assertEqual(gw.recv(), {"op": 11})  # the ping in between was answered
        frames = client_frames(sock.sent.split(b"\r\n\r\n", 1)[1])
        self.assertEqual(frames, [(10, b"hi")])

    def test_refused_handshake(self):
        sock = FakeSocket([b"HTTP/1.1 403 Forbidden\r\n\r\n"])
        with self.assertRaises(ConnectionError):
            room.Gateway(sock=sock)

    def test_handshake_must_upgrade_and_answer_this_key(self):
        for variant in ("ACCEPT-no-upgrade", "ACCEPT-no-connection", "ACCEPT-bad-key", "ACCEPT-http10"):
            with self.subTest(variant):
                with self.assertRaises(ConnectionError):
                    room.Gateway(sock=FakeSocket([variant]))
        room.Gateway(sock=FakeSocket(["ACCEPT-mixed-case"]))  # names and tokens in any case, token lists

    def test_close_frame_ends_it(self):
        sock = FakeSocket(["ACCEPT", server_frame((4004).to_bytes(2, "big") + b"auth", opcode=8)])
        gw = room.Gateway(sock=sock)
        with self.assertRaises(ConnectionError) as caught:
            gw.recv()
        self.assertIn("4004", str(caught.exception))


class PresenceSession(unittest.TestCase):
    def test_identifies_with_no_events_and_shows_online(self):
        stop = threading.Event()
        sock = FakeSocket(["ACCEPT", server_frame({"op": 10, "d": {"heartbeat_interval": 100}}),
                           server_frame({"op": 0, "t": "READY", "s": 1, "d": {}}),
                           server_frame({"op": 11})])
        said = []

        def say(text):
            said.append(text)
            if text == "online":
                stop.set()
        room._presence_session("fixture.test.credential", stop, "#ai-room 收件中", say,
                               connect=lambda: room.Gateway(sock=sock))
        frames = [json.loads(data) for op, data in client_frames(sock.sent.split(b"\r\n\r\n", 1)[1]) if op == 1]
        identify = frames[0]
        self.assertEqual(identify["op"], 2)
        self.assertEqual(identify["d"]["intents"], 0)
        self.assertEqual(identify["d"]["presence"]["status"], "online")
        self.assertEqual(said, ["online"])
        self.assertNotIn("fixture.test.credential", " ".join(said))

    def test_missed_heartbeat_ack_drops_the_connection(self):
        sock = FakeSocket(["ACCEPT", server_frame({"op": 10, "d": {"heartbeat_interval": 1}})])
        with self.assertRaises(ConnectionError):
            room._presence_session("fixture.test.credential", None, "x", lambda text: None,
                                   connect=lambda: room.Gateway(sock=sock))

    def test_off_by_config(self):
        saved = room.config
        room.config = lambda: {"presence": False}
        try:
            started = time.time()
            room.presence("codex")  # returns at once instead of connecting
            self.assertLess(time.time() - started, 1)
        finally:
            room.config = saved


def tearDownModule():
    shutil.rmtree(HOME, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
