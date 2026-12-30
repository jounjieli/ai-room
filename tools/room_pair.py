"""First-time Discord pairing. No secret in the API, arguments or stdout.

Launch with the same Windows user and room as the manager. The only credential
input is Paste on the native masked control inside this process. Never poll the
clipboard. See room_pair.mjs for the two MCP adapters and owner checks.
"""
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import room_control as ctl

wizard = ctl.wizard
life = ctl.life
TTL = 600
WM_PASTE = 0x0302
EM_SETLIMITTEXT = 0x00C5
DEADLINE = 4916
ID = re.compile(r"[1-9][0-9]{16,19}")
TAG = re.compile(r"[a-f0-9]{16}")


def available(side, guild, application, since):
    """Re-evaluate under the install lock just before committing the first key."""
    if side not in ("codex", "claude") or not all(ID.fullmatch(i) for i in (guild, application)):
        return False
    if not wizard.still_installed(side, since):
        return False
    if wizard.room_guild(side, wizard.progress_now(side)) != guild:
        return False
    other = "claude" if side == "codex" else "codex"
    if life.side_bot(side) or life.side_bots_known(side) or application in life.side_bots_known(other):
        return False
    for path in life.setup_token_paths(side):
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        return False
    return True


class PairCheck(wizard.TokenCheck):
    """Validate the local ID before any network use and both Discord IDs before saving."""

    def __init__(self, side, guild, application, tag):
        super().__init__(side, time.time(), threading.Lock())
        self.guild, self.application, self.tag = guild, application, tag
        self.expires = time.monotonic() + TTL
        self.used = False
        self.pasted_at = 0

    def reject(self, problems, text):
        with self.guard:
            wizard.note_window(self.side, self.since, problems=problems, open=False)
        return 1, text

    def valid(self):
        return (time.monotonic() < self.expires
                and available(self.side, self.guild, self.application, self.since))

    def give(self, typed, say=lambda _: None):
        # A failed try consumes this window. A later click cannot reuse input.
        with self.turn:
            if self.used:
                return 1, "本次配對已使用。"
            self.used = True
        value = typed.strip()
        # Clear the item actually pasted, even if it belongs to a different Bot
        # or the pairing was cancelled while the dialog submitted it.
        if self.pasted_at and value:
            clear_current(self.pasted_at)
        if len(value) > 220 or wizard.token_shape(value):
            return self.reject(["format"], "貼上的格式有誤，沒有傳送或儲存。")
        if wizard.id_in_token(value) != self.application:
            return self.reject(["closed"], "貼上的內容不符合這個 Bot，沒有傳送或儲存。")
        if not self.valid() or self.cancelled(self.attempt):
            return 1, "配對已失效，沒有寫入。"
        say(wizard.CHECKING)
        problems, facts = wizard.ask_discord(value)
        if problems or any(facts.get(k) != self.application for k in ("app_id", "bot_id")):
            return self.reject(problems or ["closed"], "Discord 未確認指定的機器人或設定，請回開發者頁面核對。")
        # keep_token calls the predicate under install_lock and uses the standard
        # Windows encrypted store with readback. Never re-use a previous secret.
        issue = wizard.keep_token(self.side, value, self.since, facts,
                                  lambda: self.valid() and self.may_keep(self.attempt))
        if issue == wizard.UNRECORDED:
            return wizard.KEPT_UNRECORDED, "金鑰已儲存，紀錄尚未更新。請按「核對金鑰」，請勿重設。"
        if issue == wizard.READBACK:
            return wizard.READ_BACK_OTHER, "寫入後讀回不符。請先核對原紀錄，請勿重設。"
        if issue:
            return self.reject([issue], "未能確認寫入結果。請先按「核對金鑰」，請勿重設。")
        return 0, "已加密儲存。請按「核對金鑰」確認。"


class PairBox(wizard.Win32Box):
    def front(self):
        # A hidden launcher may consume the first ShowWindow. Show the dedicated
        # dialog without taking keyboard focus away from the Discord MFA form.
        self.win.user.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
        self.win.user.ShowWindow(self.hwnd, 4)

    def build(self, cls, app):
        super().build(cls, app)
        self.used = False
        self.win.set_text(self.hwnd, f"ai-room · {app} · {self.check.tag}")
        self.win.set_text(self.parts["title"], f"{app} 首次配對 · 限指定機器人")
        self.win.set_text(self.parts["where"],
                          f"伺服器 {self.check.guild}\n應用程式 {self.check.application}")
        self.win.set_text(self.parts["note"], "僅貼入這次在 Discord 複製的 Bot 權杖。"
                          "視窗只接受一次，10 分鐘自動關閉。")
        self.win.set_text(self.parts["ok"], "貼上並核對")
        self.win.send(self.edit, EM_SETLIMITTEXT, 256)
        self.win.enable(self.edit, False)
        self.show("等待在指定的 Bot 頁按「複製」。不會自動監看剪貼簿。")
        self.win.set_timer(self.hwnd, DEADLINE, TTL * 1000)

    def timer(self, which):
        if which == DEADLINE:
            self.cancel()
        else:
            super().timer(which)

    def submit(self):
        if self.used or self.end is not None or self.busy:
            return
        self.used = True
        if not self.check.valid():
            self.cancel()
            return
        # Only the native edit belonging to this dialog receives the paste.
        self.win.enable(self.edit, True)
        sequence = native_check(["--sequence"])
        self.win.send(self.edit, WM_PASTE)
        if not sequence or sequence != native_check(["--sequence"]):
            self.win.set_text(self.edit, "")
            self.cancel()
            return
        self.check.pasted_at = sequence
        super().submit()


def main(side, guild, application, tag):
    if (side not in ("codex", "claude") or not TAG.fullmatch(tag)
            or not ID.fullmatch(guild) or not ID.fullmatch(application)):
        return 2
    root = ctl.installed(side)
    if (not root or life.app_presence(side, ctl.home(side)) != "installed"
            or not ctl.same_package(ctl.ROOT / "plugins" / side, root)):
        return 3
    check = PairCheck(side, guild, application, tag)
    with life.FileLock(wizard.window_lock_name(side), 0, "window busy"):
        if not check.valid():
            return 4
        win = wizard.load_win32()
        if win is None:
            return 5
        if not wizard.note_window(side, check.since, open=True, pid=os.getpid(), pairing=True,
                                  until=int(check.since + TTL), problems=[]):
            return 6
        try:
            return PairBox(win, check).run()
        finally:
            # Do not overwrite the metadata from a successful save.
            if wizard.load_result(side).get("open"):
                wizard.close_window(side, check.since, "closed")


def probe(side, guild, application):
    """Read only the local step 4 verdict. Never return a file, path, or key hash."""
    if (side not in ("codex", "claude") or not ID.fullmatch(guild) or not ID.fullmatch(application)
            or wizard.room_guild(side, wizard.progress_now(side)) != guild):
        return {"ok": False}
    data = wizard.check_step4(side, recheck=False)
    facts = data.get("facts") or {}
    ok = (data.get("state") == "done" and facts.get("ok") is True
          and facts.get("app_id") == application == facts.get("bot_id"))
    return dict(side=side, ok=ok, saved=facts.get("token_saved"), open=facts.get("window_open"),
                app=application if ok else None, bot=application if ok else None)


def clear_current(sequence, user=None):
    """Best effort. Never delete an item copied after the one just pasted."""
    if user is None:
        import ctypes
        user = ctypes.WinDLL("user32")
        user.GetClipboardSequenceNumber.restype = ctypes.c_uint32
    if not sequence or not user.OpenClipboard(None):
        return False
    try:
        return sequence == user.GetClipboardSequenceNumber() and bool(user.EmptyClipboard())
    finally:
        user.CloseClipboard()


def native_check(args):
    """Only check public Windows metadata. A sequence of zero is not evidence."""
    import ctypes
    from ctypes import wintypes as wt
    u = ctypes.WinDLL("user32")
    if args == ["--sequence"]:
        u.GetClipboardSequenceNumber.restype = wt.DWORD
        return u.GetClipboardSequenceNumber()
    if len(args) == 3 and args[0] == "--bound":
        window, pid = map(int, args[1:])
        actual = wt.DWORD()
        u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        return bool(window > 0 and pid > 0 and
                    u.GetWindowThreadProcessId(window, ctypes.byref(actual)) and actual.value == pid)
    return False


def run(args):
    if args and args[0] in ("--sequence", "--bound"):
        print(json.dumps(native_check(args)))
        return 0
    if len(args) == 4 and args[0] == "--probe":
        print(json.dumps(probe(*args[1:])))
        return 0
    return main(*args) if len(args) == 4 else 2


if __name__ == "__main__":
    try:
        code = run(sys.argv[1:])
    except TimeoutError:
        code = 8
    except Exception:
        code = 7
    sys.exit(code)
