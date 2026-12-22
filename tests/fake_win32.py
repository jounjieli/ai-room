"""A stand-in for plugin_setup.Win32 (Windows' own controls through ctypes), so the token window's
Windows box runs in a test with no real window.

What the box shows is printed like tests/fake_tk.py does: "[say] text" for each text a label
gets, "[box] ..." for what the window does (its title, the input box's password character, closed).
`log` keeps the rest for the test: ("enabled", "EDIT", False), ("topmost", True), ("color", rgb), ...
The owner is `owner`, set by the test: called whenever the box waits for him, it returns what he
does next, or raises EOFError when he closes the window with its X.

    text           type it into the input box, press Enter (Windows hands Enter to the default button)
    "CLICK:text"   type it, press 「確定」
    "PASTE:text"   put it on the clipboard, Ctrl+V into the input box (Windows' own paste), press Enter
    "MENU:text"    put it on the clipboard, right-click, 「貼上」 (Windows' own menu), press 「確定」
    "CANCEL"       press 「取消」
    "ESC"          press Esc (Windows hands it to 取消)
    "DPI:144"      the window moves to a screen with another scaling (WM_DPICHANGED)
    "CRASH:text"   type it, press Enter, and reading the input box fails (ZeroDivisionError)
    "HOLD:text"    type it, press Enter; the check's answers then wait in the queue until the owner's
                   next action is done (he acts while the answer is on its way to the window)

While the box's check runs (a thread named "token-check"), the box is left alone up to `busy_wait`
seconds for its answer; after that the owner acts all the same (取消 while Discord is asked).
"""
import threading
import time

owner = None  # set by the test
fail = False  # True: no window can be made (CreateWindowExW fails)
busy_wait = 1.0
log = []

WM_DESTROY, WM_CLOSE, WM_SETFONT, WM_COMMAND, WM_TIMER = 0x0002, 0x0010, 0x0030, 0x0111, 0x0113
WM_CTLCOLORSTATIC, WM_DPICHANGED, DM_GETDEFID = 0x0138, 0x02E0, 0x0400
EM_SETPASSWORDCHAR, BM_CLICK, DC_HASDEFID, ES_PASSWORD = 0x00CC, 0x00F5, 0x534B, 0x0020
IDOK, IDCANCEL = 1, 2


def say(text):
    print(f"[say] {text}", flush=True)


class Ctl:
    def __init__(self, cls, text, style, ex, parent, id_):
        self.cls, self.text, self.style, self.ex, self.parent, self.id = cls, text, style, ex, parent, id_
        self.enabled, self.alive, self.rect, self.font, self.password = True, True, None, None, None


class Win32:
    def __init__(self):
        self.ctls, self.next, self.proc, self.top = {}, 1000, None, None
        self.posted, self.lock = [], threading.Lock()
        self.timers, self.rects, self.fonts = {}, {}, {}
        self.quitting, self.clipboard, self.dpi_now, self.crash_read = False, "", 96, False
        self.hold = False  # HOLD: what was posted waits for the owner's next action
        log.clear()

    # ---- what the box calls

    def dpi_aware(self):
        log.append(("dpi_aware",))

    def register(self, name, handler):
        self.proc = handler

    def create(self, cls, text, style, ex=0, parent=None, id_=0):
        if fail:
            raise OSError(1400, "CreateWindowExW failed (1400)")
        h = self.next
        self.next += 1
        self.ctls[h] = Ctl(cls, text, style, ex, parent, id_)
        if parent is None:
            self.top = h
            print(f"[box] title {text}", flush=True)
        elif cls == "STATIC" and text:
            say(text)
        elif cls == "EDIT":
            print(f"[box] entry password={'yes' if style & ES_PASSWORD else 'no'}", flush=True)
        return h

    def default(self, h, msg, wparam, lparam):
        if msg == WM_CLOSE:
            self.destroy(h)
        return 0

    def send(self, h, msg, wparam=0, lparam=0):
        c = self.ctls.get(h)
        if c is None or not c.alive:
            return 0
        if c.parent is None:
            return self.proc(h, msg, wparam, lparam)
        if msg == EM_SETPASSWORDCHAR:
            c.password = chr(wparam)
            print(f"[box] entry show={c.password}", flush=True)
        elif msg == WM_SETFONT:
            c.font = wparam
        elif msg == BM_CLICK:
            self.click(c, h)
        return 0

    def post(self, h, msg, wparam=0, lparam=0):
        with self.lock:
            if not self.ctls[h].alive:
                return False
            self.posted.append((h, msg, wparam, lparam))
            return True

    def set_text(self, h, text):
        c = self.ctls[h]
        c.text = text
        if c.parent is None:
            print(f"[box] title {text}", flush=True)
        elif c.cls == "STATIC":
            say(text)
        elif c.cls == "EDIT":
            log.append(("text", c.cls, len(text)))
        else:
            log.append(("label", c.cls, text))

    def get_text(self, h):
        c = self.ctls[h]
        if self.crash_read and c.cls == "EDIT":
            raise ZeroDivisionError("reading the box failed")
        return c.text

    def enable(self, h, on):
        self.ctls[h].enabled = bool(on)
        log.append(("enabled", self.name(h), bool(on)))

    def show(self, h):
        log.append(("shown",))

    def topmost(self, h, on):
        log.append(("topmost", bool(on)))

    def foreground(self, h):
        log.append(("foreground",))

    def focus(self, h):
        log.append(("focus", self.name(h)))

    def move(self, h, x, y, width, height):
        self.ctls[h].rect = (x, y, width, height)
        log.append(("move", "box" if h == self.top else self.name(h), [x, y, width, height]))

    def set_timer(self, h, id_, ms):
        self.timers[id_] = ms
        log.append(("timer", id_, ms))

    def kill_timer(self, h, id_):
        self.timers.pop(id_, None)

    def destroy(self, h):
        if not self.ctls[h].alive:
            return
        self.proc(h, WM_DESTROY, 0, 0)
        for c in self.ctls.values():
            c.alive = False
        print("[box] closed", flush=True)

    def quit(self):
        self.quitting = True

    def invalidate(self, h):
        """The control repaints: Windows asks the box for its colours."""
        if self.ctls[h].cls == "STATIC":
            self.proc(self.top, WM_CTLCOLORSTATIC, 7, h)

    def screen(self):
        return 1920, 1080

    def dpi(self, h):
        return self.dpi_now

    def outer(self, width, height, dpi):
        return width + 16, height + 39

    def rect_at(self, lparam):
        return self.rects[lparam]

    def font(self, dpi, bold=False):
        h = self.next
        self.next += 1
        self.fonts[h] = (dpi, bold)
        log.append(("font", h, dpi, bold))
        return h

    def drop(self, handle):
        log.append(("drop", handle))

    def paint_static(self, hdc, rgb):
        log.append(("color", rgb))
        return 99

    def loop(self, h):
        """Hand out what was posted; while the check runs, wait for its answer a while; fire the
        timers (no real time passes); when there is nothing else, the owner acts."""
        for _ in range(100000):
            if self.quitting:
                return
            with self.lock:
                item = self.posted.pop(0) if self.posted and not self.hold else None
            if item is not None:
                if self.ctls[item[0]].alive:
                    self.proc(*item)
                continue
            deadline = time.time() + busy_wait
            while time.time() < deadline and not self.pending() and self.checking():
                time.sleep(0.01)
            if self.pending():
                continue
            if self.timers:
                for id_ in sorted(self.timers):
                    if id_ in self.timers and not self.quitting:
                        self.proc(self.top, WM_TIMER, id_, 0)
                continue
            self.act()
        raise RuntimeError("the fake message loop ran away")

    # ---- the owner

    def pending(self):
        return bool(self.posted) and not self.hold

    @staticmethod
    def checking():
        return any(t.name == "token-check" and t.is_alive() for t in threading.enumerate())

    def name(self, h):
        c = self.ctls[h]
        return {IDOK: "OK", IDCANCEL: "CANCEL"}.get(c.id, c.cls) if c.cls == "BUTTON" else c.cls

    def find(self, cls, id_=None):
        return next(h for h, c in self.ctls.items() if c.cls == cls and (id_ is None or c.id == id_))

    def click(self, c, h):
        if c.enabled and c.alive:
            self.proc(self.top, WM_COMMAND, c.id, h)

    def type(self, text):
        edit = self.ctls[self.find("EDIT")]
        if edit.enabled:
            edit.text = text
        else:
            log.append(("ignored",))

    def enter(self):
        """IsDialogMessage: Enter goes to the default button the window names (DM_GETDEFID)."""
        defid = self.proc(self.top, DM_GETDEFID, 0, 0)
        id_ = defid & 0xFFFF if defid >> 16 == DC_HASDEFID else IDOK
        log.append(("enter", id_))
        self.proc(self.top, WM_COMMAND, id_, 0)

    def act(self):
        log.append(("asked",))
        try:
            text = owner()
        except EOFError:
            self.proc(self.top, WM_CLOSE, 0, 0)
            return
        finally:
            self.hold = False  # what was held reaches the box once this action is done
        if text == "CANCEL":
            h = self.find("BUTTON", IDCANCEL)
            self.click(self.ctls[h], h)
            return
        if text == "ESC":
            self.proc(self.top, WM_COMMAND, IDCANCEL, 0)
            return
        kind, _, rest = text.partition(":")
        if kind == "DPI":
            self.dpi_now = dpi = int(rest)
            self.rects[len(self.rects) + 1] = (100, 50, 480 * dpi // 96 + 16, 292 * dpi // 96 + 39)
            self.proc(self.top, WM_DPICHANGED, dpi | dpi << 16, len(self.rects))
            return
        if kind in ("PASTE", "MENU"):
            self.clipboard = rest
            log.append(("paste", kind))
            self.type(self.clipboard)
        elif kind in ("CLICK", "CRASH", "HOLD"):
            self.crash_read = kind == "CRASH"
            self.type(rest)
        else:
            self.type(text)
        if kind in ("CLICK", "MENU"):
            h = self.find("BUTTON", IDOK)
            self.click(self.ctls[h], h)
        else:
            self.enter()
        if kind == "HOLD":
            while self.checking():  # the check is done; its answer waits
                time.sleep(0.01)
            self.hold = True


class Schtasks:
    """A stand-in for plugin_life.Schtasks (Windows' Task Scheduler), for KEEP's tests: never the real
    one. What it holds is kept in a JSON file (`path`), so each process of a test sees the same
    scheduler: {"tasks": {name: XML as read back}, "fail": [verbs that fail], "calls": [[verb, name]]}.
    A created task reads back as Windows reads it: with the account added (UserId). `on_run`: what a
    run does in this process (a test passes KEEP's pass); a run that fails, or of no task, does nothing.
    "query" in `fail`: the scheduler cannot tell (its listing fails too)."""

    def __init__(self, path, on_run=None):
        import json as _json
        from pathlib import Path as _Path
        self.path, self.on_run, self._json = _Path(path), on_run, _json

    def load(self):
        try:
            data = self._json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            data = {}
        data.setdefault("tasks", {})
        data.setdefault("fail", [])
        data.setdefault("calls", [])
        return data

    def save(self, data):
        self.path.write_text(self._json.dumps(data, ensure_ascii=False), "utf-8")

    def _call(self, verb, name):
        data = self.load()
        data["calls"].append([verb, name])
        self.save(data)
        return data

    def create(self, name, xml):
        data = self._call("create", name)
        if "create" in data["fail"]:
            return False
        data["tasks"][name] = xml.replace("<RunLevel>", "<UserId>S-1-5-21-test</UserId><RunLevel>")
        self.save(data)
        return True

    def query(self, name):
        data = self._call("query", name)
        if "query" in data["fail"]:
            return "unknown", None
        return ("found", data["tasks"][name]) if name in data["tasks"] else ("absent", None)

    def run(self, name):
        data = self._call("run", name)
        if "run" in data["fail"] or name not in data["tasks"]:
            return False
        if self.on_run is not None:
            self.on_run()
        return True

    def delete(self, name):
        data = self._call("delete", name)
        if "delete" in data["fail"]:
            return False
        data["tasks"].pop(name, None)
        self.save(data)
        return True
