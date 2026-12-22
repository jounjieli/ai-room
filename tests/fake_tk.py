"""A stand-in for tkinter, so the token window's box runs in a test with no real window.

What the box shows is printed: "[say] text" for each text a label gets, "[box] ..." for what the
window does (its title, the entry's * , above other windows or not, closed). A test reads those lines
and scans them for the token. The owner is `owner`, set by the test: called whenever the box waits
for him, it returns what he does next, or raises EOFError when he closes the window.

    text           type it into the entry, press Enter
    "CLICK:text"   type it, press 「確定」
    "PASTE:text"   put it on the clipboard, Ctrl+V into the empty entry, press Enter
    "MENU:text"    put it on the clipboard, right-click the entry, choose 「貼上」, press 「確定」
    "CANCEL"       press 「取消」
"""
import time

owner = None  # set by the test
fail = False  # True: the window cannot be drawn (Tk() raises TclError)
log = []  # what the box did, for the test: ("topmost", True), ("state", "disabled"), ...


class TclError(Exception):
    pass


class Event:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def say(text):
    print(f"[say] {text}", flush=True)


class Widget:
    def __init__(self, parent=None, **kw):
        self.root = parent.root if parent is not None else self
        self.kw, self.binds = dict(kw), {}
        self.root.widgets.append(self)
        if "text" in kw:
            say(kw["text"])

    def pack(self, **kw):
        pass

    def config(self, **kw):
        self.kw.update(kw)
        if "text" in kw:
            say(kw["text"])
        if "state" in kw:
            log.append(("state", type(self).__name__, kw["state"]))

    configure = config

    def bind(self, sequence, fn):
        self.binds[sequence] = fn

    def focus_set(self):
        self.root.focused = self


class Frame(Widget):
    pass


class Label(Widget):
    pass


class Button(Widget):
    pass


class Entry(Widget):
    def __init__(self, parent=None, **kw):
        super().__init__(parent, **kw)
        self.value = ""
        print(f"[box] entry show={kw.get('show')}", flush=True)

    def get(self):
        return self.value

    def delete(self, first, last=None):
        if self.kw.get("state") != "disabled":
            self.value = ""

    def insert(self, index, text):
        if self.kw.get("state") != "disabled":
            self.value += text

    def event_generate(self, sequence):
        if sequence == "<<Paste>>":
            self.insert("end", self.root.clipboard)


class Menu(Widget):
    def __init__(self, parent=None, **kw):
        super().__init__(parent, **kw)
        self.items = {}

    def add_command(self, label, command):
        self.items[label] = command

    def tk_popup(self, x, y):
        self.root.popped = self

    def grab_release(self):
        pass


class Tk(Widget):
    def __init__(self):
        if fail:
            raise TclError("no display name and no $DISPLAY environment variable")
        self.widgets, self.later, self.protocols = [], [], {}
        self.alive, self.clipboard, self.popped, self.focused = True, "", None, None
        log.clear()
        super().__init__(None)

    def title(self, text):
        print(f"[box] title {text}", flush=True)

    def resizable(self, width, height):
        pass

    def attributes(self, name, value):
        log.append((name.lstrip("-"), value))
        print(f"[box] {name} {value}", flush=True)

    def lift(self):
        log.append(("lift",))

    def focus_force(self):
        log.append(("focus",))

    def after(self, ms, fn):
        self.later.append(fn)
        return len(self.later)

    def protocol(self, name, fn):
        self.protocols[name] = fn

    def destroy(self):
        self.alive = False
        print("[box] closed", flush=True)

    def find(self, kind, text=None):
        return next(w for w in self.widgets if isinstance(w, kind) and (text is None or w.kw.get("text") == text))

    def mainloop(self):
        """Run what the box asked to run later; when there is nothing, it waits for the owner."""
        while self.alive:
            if self.later:
                self.later.pop(0)()
                time.sleep(0.002)
                continue
            self.act()

    def act(self):
        entry, ok = self.find(Entry), self.find(Button, "確定")
        log.append(("asked",))
        try:
            text = owner()
        except EOFError:
            self.protocols["WM_DELETE_WINDOW"]()
            return
        if text == "CANCEL":
            self.find(Button, "取消").kw["command"]()
            return
        kind, _, rest = text.partition(":")
        if kind in ("PASTE", "MENU"):
            self.clipboard = rest
            entry.delete(0, "end")
            if kind == "PASTE":
                entry.binds["<Control-KeyPress>"](Event(keycode=86, keysym="v"))
            else:
                entry.binds["<Button-3>"](Event(x_root=10, y_root=10))
                self.popped.items["貼上"]()
        else:
            entry.delete(0, "end")
            entry.insert(0, rest if kind == "CLICK" else text)
        if kind in ("CLICK", "MENU"):
            ok.kw["command"]()
        else:
            entry.binds["<Return>"](Event())
