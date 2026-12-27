"""Tests for the room's own Python (plugin_life.adopt_private, python.txt's forms, hook.cmd).

The official embeddable package is stood in for by this computer's own Python: its python.exe and
DLLs copied into python/<tag>/ with a ._pth file naming its Lib and DLLs folders, which is how the
embeddable package is laid out (a ._pth file: isolated, no script folder on sys.path). Nothing is
downloaded. AI_ROOM_HOME, APPDATA and USERPROFILE point into a temporary folder whose name has
Chinese letters; nothing on this computer is read or touched.

    python -m unittest tests.test_private_python -v
"""
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import build_plugins  # noqa: E402

BASE = Path(sys.base_prefix)
DLLS = [p for p in BASE.glob("*.dll") if p.name.lower().startswith(("python", "vcruntime"))]
VERSION = "%d.%d.%d" % sys.version_info[:3]
ZIP = b"PK\x05\x06" + b"\0" * 18  # an empty zip: stands for the download the panel checked
TAG = f"{VERSION}-abc12345"
NEEDS = json.loads((REPO / "plugin" / "python_pin.json").read_text("utf-8"))["needs"]


def lose_module(folder, name):
    """A copy that lost one module's file (as _socket.pyd taken out of the embeddable package): a
    folder first on its ._pth path holds name.py, which fails to import. The marker stays as it was."""
    gone = folder / "gone"
    gone.mkdir(exist_ok=True)
    (gone / f"{name}.py").write_text(f"raise ImportError('{name} was taken out')\n", "utf-8")
    pth = folder / "python._pth"
    lines = pth.read_text("utf-8").splitlines()
    if lines[0] != str(gone):
        pth.write_text("\n".join([str(gone), *lines]) + "\n", "utf-8")


def hold_open(path):
    """Another program has python.txt open through a native handle: it can be read, not replaced
    until closed (no FILE_SHARE_DELETE). Returns something with close()."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    handle = k32.CreateFileW(str(path), 0x80000000, 0x1, None, 3, 0x80, None)  # read; others may read
    if handle in (None, wintypes.HANDLE(-1).value):
        raise OSError(ctypes.get_last_error(), "could not open", str(path))

    class Held:
        def close(self):
            k32.CloseHandle(wintypes.HANDLE(handle))
    return Held()


def embedded(folder):
    """A Python laid out like the embeddable package, in folder: python.exe, pythonw.exe, the DLLs
    and python._pth (only the base install's Lib and DLLs; no site, no script folder)."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("python.exe", "pythonw.exe"):
        shutil.copyfile(BASE / name, folder / name)
    # The DLLs the modules load sit beside python.exe in the embeddable package (an Anaconda
    # install keeps some in Library\bin).
    more = [*(BASE / "DLLs").glob("*.dll")]
    for pattern in ("libssl*.dll", "libcrypto*.dll", "ffi*.dll", "libffi*.dll", "sqlite3*.dll", "zlib*.dll",
                    "liblzma*.dll", "libbz2*.dll", "LIBBZ2*.dll"):
        more += (BASE / "Library" / "bin").glob(pattern)
    for dll in DLLS + more:
        shutil.copyfile(dll, folder / dll.name)
    (folder / "python._pth").write_text(f"{BASE / 'Lib'}\n{BASE / 'DLLs'}\n", "utf-8")
    return folder / "python.exe"


@unittest.skipUnless(os.name == "nt" and (BASE / "python.exe").is_file() and DLLS, "a Windows Python install")
class PrivatePython(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="airoom-py-"))
        self.room = self.tmp / "王小明" / ".ai-room"
        self.room.mkdir(parents=True)
        self.env = dict(os.environ, AI_ROOM_HOME=str(self.room), PYTHONIOENCODING="utf-8",
                        APPDATA=str(self.tmp / "appdata"), USERPROFILE=str(self.tmp / "王小明"),
                        HOME=str(self.tmp / "王小明"), CLAUDE_CONFIG_DIR=str(self.tmp / "claude-home"),
                        CODEX_HOME=str(self.tmp / "codex-home"))
        for name in ("CODEX_THREAD_ID", "AI_ROOM_HOOK", "PYTHONPATH", "PYTHONHOME"):
            self.env.pop(name, None)
        # Never this computer's desktop app (its own command line) or temp folder (THE STAND-IN).
        self.env.update(LOCALAPPDATA=str(self.tmp / "localappdata"), TEMP=str(self.tmp / "temp"),
                        TMP=str(self.tmp / "temp"))
        (self.tmp / "temp").mkdir(exist_ok=True)
        build_plugins.build(self.tmp / "p", sides=("claude", "codex"))
        self.lib = self.tmp / "p" / "claude" / "lib"
        self.pin(hashlib.sha256(ZIP).hexdigest())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def pin(self, sha):
        for side in ("claude", "codex"):
            (self.tmp / "p" / side / "lib" / "python_pin.json").write_text(json.dumps({
                "version": VERSION, "url": "https://www.python.org/ftp/python/x/python-x-embed-amd64.zip",
                "sha256": sha, "size": "12.0 MB", "max_bytes": 41943040, "needs": NEEDS}), "utf-8")

    def copy(self, tag=TAG, zip_=ZIP):
        exe = embedded(self.room / "python" / tag)
        if zip_ is not None:
            (exe.parent / "python.zip.part").write_bytes(zip_)
        return exe

    def mark(self, folder, version=VERSION, sha="0" * 64):
        folder.mkdir(parents=True, exist_ok=True)
        if not (folder / "python.exe").is_file():
            (folder / "python.exe").write_bytes(b"MZ")
        (folder / ".ai-room-python.json").write_text(json.dumps(
            {"ours": "discord-ai-room", "tag": folder.name, "version": version, "sha256": sha}), "utf-8")

    def adopt(self, exe, tag=TAG, side="claude"):
        return self.setup(exe, side, "private-python", "--tag", tag)

    def setup(self, exe, side, *args):
        """plugin_setup.py of `side`'s plugin, run by exe; its one JSON answer."""
        lib = self.tmp / "p" / side / "lib"
        r = subprocess.run([str(exe), "-I", "-B", str(lib / "plugin_setup.py"), *args, "--side", side],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=str(self.tmp), timeout=180)
        self.assertEqual(r.stderr, "", r.stderr)
        return json.loads(r.stdout.splitlines()[-1])

    def copies(self):
        return json.loads((self.room / "state" / "python-copies.json").read_text("utf-8"))["copies"]

    def life(self, text):
        prog = "import sys; sys.path.insert(0, sys.argv[1]); import plugin_life as pl\n" + text
        r = subprocess.run([sys.executable, "-I", "-B", "-c", prog, str(self.lib)], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    # -------------------------------------------------------------- finishing a download

    def test_the_new_copy_is_checked_marked_and_pointed_at_and_nothing_else_is_taken(self):
        old_note = str(Path(sys.executable))
        (self.room / "python.txt").write_text(old_note, "ascii")
        self.mark(self.room / "python" / "3.13.1-oldcopy1", "3.13.1")  # ours, finished, not used: goes
        self.mark(self.room / "python" / "3.13.1-shortct1", "3.13.1")  # the startup shortcut starts it
        stale = self.room / "python" / "3.13.1-stale001"  # a download that never finished, long ago
        fresh = self.room / "python" / "3.13.1-fresh001"  # perhaps the other side's, under way
        for folder in (stale, fresh):
            folder.mkdir(parents=True)
        os.utime(stale, (time.time() - 7200, time.time() - 7200))
        (self.room / "python" / "notours").mkdir()
        startup = self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        startup.mkdir(parents=True)
        (startup / "AI Room Claude (plugin).lnk").write_bytes(b"L\0" + "3.13.1-shortct1\\pythonw.exe".encode("utf-16-le"))
        exe = self.copy()

        out = self.adopt(exe)
        self.assertEqual((out["facts"]["private"]["ok"], out["facts"]["private"]["why"]), (True, "adopted"))
        self.assertTrue(out["facts"]["python"]["private"])
        mark = json.loads((exe.parent / ".ai-room-python.json").read_text("utf-8"))
        self.assertEqual((mark["ours"], mark["tag"], mark["version"], mark["sha256"]),
                         ("discord-ai-room", TAG, VERSION, hashlib.sha256(ZIP).hexdigest()))
        self.assertFalse((exe.parent / "python.zip.part").exists(), "the zip goes once checked")
        note = (self.room / "python.txt").read_bytes()
        self.assertTrue(note.isascii())
        self.assertNotEqual(note.decode(), old_note, "python.txt now names the room's own Python")
        left = sorted(p.name for p in (self.room / "python").iterdir())
        self.assertEqual(left, sorted(["3.13.1-oldcopy1", "3.13.1-stale001", "3.13.1-fresh001", "3.13.1-shortct1",
                                       TAG, "notours"]), "nothing under python/ is deleted by inference")
        copies = self.copies()
        self.assertEqual(sorted(copies), [TAG], "only the copy checked here is written down as ours")
        self.assertEqual((copies[TAG]["state"], copies[TAG]["by"], copies[TAG]["sha256"], copies[TAG]["made_here"]),
                         ("ours", "claude", hashlib.sha256(ZIP).hexdigest(), False))

    def test_a_zip_that_is_not_the_pinned_one_is_refused(self):
        (self.room / "python.txt").write_text(str(Path(sys.executable)), "ascii")
        exe = self.copy(zip_=b"not the download")
        out = self.adopt(exe)
        self.assertEqual((out["state"], out["facts"]["private"]["why"]), ("stuck", "hash"))
        self.assertFalse((exe.parent / ".ai-room-python.json").exists())
        self.assertEqual((self.room / "python.txt").read_text("ascii"), str(Path(sys.executable)))

    def test_a_copy_not_running_this_is_not_adopted(self):
        self.copy()
        r = subprocess.run([sys.executable, "-I", "-B", str(self.lib / "plugin_setup.py"), "private-python", "--tag", TAG],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=120)
        out = json.loads(r.stdout.splitlines()[-1])
        self.assertEqual(out["facts"]["private"]["why"], "not_this_copy")
        self.assertFalse((self.room / "python" / TAG / ".ai-room-python.json").exists())

    def test_two_at_once_the_copy_python_txt_names_stays(self):
        other = f"{VERSION}-other999"
        self.copy(tag=other, zip_=None)
        self.mark(self.room / "python" / other, sha=hashlib.sha256(ZIP).hexdigest())
        (self.room / "python.txt").write_text(f"python\\{other}\\python.exe", "ascii")
        out = self.adopt(self.copy())
        self.assertEqual((out["facts"]["private"]["why"], out["facts"]["private"]["used"]), ("other_copy", other))
        self.assertEqual((self.room / "python.txt").read_text("ascii"), f"python\\{other}\\python.exe")
        self.assertFalse((self.room / "python" / TAG / ".ai-room-python.json").exists(), "a second is not finished")
        self.assertTrue((self.room / "python" / TAG / "python.exe").is_file(), "and not taken away either")
        self.assertEqual(self.copies()[TAG]["state"], "unused")

    def test_no_python_txt_yet_is_left_to_step_1(self):
        out = self.adopt(self.copy())
        self.assertTrue(out["facts"]["private"]["ok"])
        self.assertFalse((self.room / "python.txt").exists())
        self.assertEqual(out["step"], 1)

    # -------------------------------------------------------------- THE CHOICE RECORD (B3F5)

    def choice(self, tag=TAG):
        return json.loads((self.room / "state" / f"python-finish-{tag}.json").read_text("utf-8"))

    def test_a_finish_writes_this_downloads_choice_record_with_its_claim_even_with_no_python_txt(self):
        exe = self.copy()
        claim = "0123456789abcdef" * 2  # the panel's claim in the try's folder: its id
        (exe.parent / ".ai-room-fetch").write_text(claim, "utf-8")
        out = self.adopt(exe)
        self.assertEqual(out["facts"]["private"]["why"], "adopted", out["say"])
        got = self.choice()
        self.assertEqual({k: got[k] for k in ("ours", "tag", "claim", "used", "why", "by")},
                         {"ours": "discord-ai-room", "tag": TAG, "claim": claim, "used": TAG, "why": "adopted", "by": "claude"})
        self.assertFalse((self.room / "python.txt").exists(), "a first setup: no python.txt, the record all the same")
        self.assertFalse([p.name for p in (self.room / "state").iterdir() if p.name.endswith(".tmp")], "written whole")

    def test_other_copy_writes_the_copy_chosen_and_no_claim_that_is_not_an_id(self):
        other = f"{VERSION}-other999"
        self.copy(tag=other, zip_=None)
        self.mark(self.room / "python" / other, sha=hashlib.sha256(ZIP).hexdigest())
        exe = self.copy()
        (exe.parent / ".ai-room-fetch").write_text("not an id", "utf-8")
        out = self.adopt(exe)
        self.assertEqual(out["facts"]["private"]["used"], other)
        got = self.choice()
        self.assertEqual((got["tag"], got["used"], got["why"], got["claim"]), (TAG, other, "other_copy", None))

    # B3F6: THE GATE. The record is written and read back before python.txt and the ZIP; not
    # confirmed, the answer is unconfirmed and neither moves; a retry once it can be written finishes.
    def assert_stopped_at_the_gate(self, out, reason, old, exe):
        private = out["facts"]["private"]
        self.assertEqual((out["state"], private["ok"], private["why"], private["reason"], private["tag"], private["used"]),
                         ("stuck", False, "unconfirmed", reason, TAG, None), out["say"])
        self.assertIn("沒有切換", out["say"])
        self.assert_old_pointer_kept(old)
        self.assertTrue((exe.parent / "python.zip.part").is_file(), "the ZIP stays")
        self.assertIsNone(self.pending(), "no switch begun, nothing left for one")
        self.assertFalse([p.name for p in (self.room / "state").iterdir() if p.name.endswith(".tmp")])
        self.assertTrue((exe.parent / ".ai-room-python.json").is_file(), "the copy's finish marker stays for the retry")

    def assert_a_retry_finishes(self, exe):
        out = self.adopt(exe)
        self.assertEqual((out["facts"]["private"]["why"], out["facts"]["private"]["used"]), ("adopted", TAG), out["say"])
        self.assertEqual((self.choice()["tag"], self.choice()["used"]), (TAG, TAG))
        self.assert_switched_to(exe)
        self.assertFalse((exe.parent / "python.zip.part").exists(), "the ZIP after the switch")

    def test_a_choice_record_that_cannot_be_written_stops_before_python_txt_and_the_zip(self):
        old = self.old_pointer()
        (self.room / "state" / f"python-finish-{TAG}.json").mkdir(parents=True)  # in its way: the replace fails
        exe = self.copy()
        self.assert_stopped_at_the_gate(self.adopt(exe), "write", old, exe)
        (self.room / "state" / f"python-finish-{TAG}.json").rmdir()
        self.assert_a_retry_finishes(exe)

    @unittest.skipUnless(os.name == "nt", "a Win32 handle")
    def test_a_choice_record_held_open_by_another_program_stops_before_python_txt_and_the_zip(self):
        old = self.old_pointer()
        exe = self.copy()
        record = self.room / "state" / f"python-finish-{TAG}.json"
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text("{}", "utf-8")  # an earlier one, open in another program: the atomic replace is refused
        held = hold_open(record)
        try:
            out = self.adopt(exe)
        finally:
            held.close()
        self.assert_stopped_at_the_gate(out, "write", old, exe)
        self.assertEqual(record.read_text("utf-8"), "{}", "the record as it was")
        self.assert_a_retry_finishes(exe)

    def test_a_choice_record_read_back_not_as_written_stops_before_python_txt_and_the_zip(self):
        old = self.old_pointer()
        exe = self.copy()
        tamper = ("real = pl.write_json\n"
                  "def write_json(path, data):\n"
                  "    real(path, data)\n"
                  "    if path.name.startswith('python-finish-'):  # changed on disk right after\n"
                  "        path.write_text(json.dumps(dict(data, used='3.14.10-zzzzzz9')), 'utf-8')\n"
                  "pl.write_json = write_json\n")
        out = self.ps(exe, tamper + f"print(json.dumps(ps.do_private_python('claude', {TAG!r})))")
        self.assert_stopped_at_the_gate(out, "readback", old, exe)
        self.assert_a_retry_finishes(exe)

    def test_a_normal_finish_confirms_the_record_then_switches_python_txt_then_takes_the_zip(self):
        self.old_pointer()
        exe = self.copy()
        watch = ("import os\n"
                 "events = []\n"
                 "real_replace, real_unlink = os.replace, os.unlink\n"
                 "def replace(src, dst, *a, **k):\n"
                 "    real_replace(src, dst, *a, **k)\n"
                 "    events.append('replace ' + os.path.basename(dst))\n"
                 "def unlink(path, *a, **k):\n"
                 "    real_unlink(path, *a, **k)\n"
                 "    events.append('unlink ' + os.path.basename(path))\n"
                 "os.replace, os.unlink = replace, unlink\n")
        got = self.ps(exe, watch + f"out = ps.do_private_python('claude', {TAG!r})\n"
                                   "print(json.dumps({'out': out, 'events': events}))")
        self.assertEqual(got["out"]["facts"]["private"]["why"], "adopted", got["out"]["say"])
        events = got["events"]
        order = [events.index(e) for e in (f"replace python-finish-{TAG}.json", "replace python.txt", "unlink python.zip.part")]
        self.assertEqual(order, sorted(order), events)
        self.assert_switched_to(exe)

    # -------------------------------------------------------------- nothing deleted by inference

    def life_of(self, side, text):
        lib = self.tmp / "p" / side / "lib"
        prog = "import sys; sys.path.insert(0, sys.argv[1]); import plugin_life as pl\n" + text
        r = subprocess.run([sys.executable, "-I", "-B", "-c", prog, str(lib)], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_look_alike_folders_without_a_marker_and_gone_folders_stay(self):
        (self.room / "python.txt").write_text(str(Path(sys.executable)), "ascii")
        alike = self.room / "python" / "3.13.1-stale001"  # our name, no marker, long ago
        gone = self.room / "python" / ".gone-3.13.1-abcdef1"
        for folder in (alike, gone):
            folder.mkdir(parents=True)
            (folder / "notes.txt").write_text("someone's", "utf-8")
        os.utime(alike, (time.time() - 7200, time.time() - 7200))
        out = self.adopt(self.copy())
        self.assertTrue(out["facts"]["private"]["ok"])
        for folder in (alike, gone):
            self.assertEqual((folder / "notes.txt").read_text("utf-8"), "someone's", folder.name)

    def test_a_copy_still_running_keeps_its_path_when_the_other_side_switches(self):
        a = self.copy(tag=f"{VERSION}-running1", zip_=None)
        # As in the embeddable package: the copy's own folder first on its path, _sqlite3 beside python.exe.
        shutil.copyfile(BASE / "DLLs" / "_sqlite3.pyd", a.parent / "_sqlite3.pyd")
        (a.parent / "python._pth").write_text(f".\n{BASE / 'Lib'}\n{BASE / 'DLLs'}\n", "utf-8")
        self.mark(a.parent, "3.13.1")  # ours, of an older pin: the new download replaces it in python.txt
        (self.room / "python.txt").write_text(f"python\\{a.parent.name}\\python.exe", "ascii")
        ready, go = self.tmp / "ready", self.tmp / "go"
        prog = ("import sys, time, os\nopen(sys.argv[1], 'w').close()\n"
                "while not os.path.exists(sys.argv[2]): time.sleep(0.05)\nimport _sqlite3\nprint(_sqlite3.__file__)")
        running = subprocess.Popen([str(a), "-I", "-c", prog, str(ready), str(go)], stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, encoding="utf-8", cwd=str(self.tmp))
        try:
            deadline = time.time() + 30
            while not ready.exists() and time.time() < deadline:
                time.sleep(0.05)
            out = self.adopt(self.copy(), side="codex")
            self.assertEqual((out["facts"]["private"]["why"], out["facts"]["private"]["used"]), ("adopted", TAG))
            go.write_text("", "utf-8")
            stdout, stderr = running.communicate(timeout=60)
        finally:
            if running.poll() is None:
                running.kill()
                running.communicate()
        self.assertEqual(running.returncode, 0, stderr)
        self.assertTrue(stdout.strip().lower().startswith(str(a.parent).lower()), stdout)
        self.assertTrue(a.is_file())

    def test_the_python_a_numbered_shortcut_starts_stays_after_the_other_side_switches(self):
        a = self.copy(tag=f"{VERSION}-shortct2", zip_=None)
        self.mark(a.parent, "3.13.1")
        (self.room / "python.txt").write_text(f"python\\{a.parent.name}\\python.exe", "ascii")
        startup = self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        startup.mkdir(parents=True)
        (startup / "AI Room Codex (plugin).lnk").write_bytes(b"the owner's own")  # ours takes "... 2.lnk"
        argv = [str(a.with_name("pythonw.exe")), "-B", str(self.room / "ai_room.py"), "serve", "--side", "codex"]
        wrote = self.life_of("codex", f"import plugin_setup as ps\nps.write_shortcut('codex', {argv!r})\n"
                                      "print(pl.our_shortcut('codex')['path'])")
        self.assertEqual(Path(wrote).name, "AI Room Codex (plugin) 2.lnk")
        out = self.adopt(self.copy(), side="claude")
        self.assertEqual(out["facts"]["private"]["why"], "adopted")
        self.assertNotIn("shortct2", (self.room / "python.txt").read_text("ascii"), "python.txt switched")
        self.assertTrue(a.with_name("pythonw.exe").is_file(), "the shortcut's pythonw.exe stays")

    def first_install(self, first, second):
        """No python.txt yet; both sides' downloads finish before either presses 開始設定."""
        one, two = f"{VERSION}-first001", f"{VERSION}-second01"
        a, b = self.copy(tag=one), self.copy(tag=two)
        got = [self.adopt(a, one, first)["facts"]["private"], self.adopt(b, two, second)["facts"]["private"]]
        self.assertEqual([g["ok"] for g in got], [True, True])
        self.assertEqual([g["used"] for g in got], [one, one], "both panels get the copy chosen in the lock")
        self.assertFalse((self.room / "python.txt").exists())
        self.assertTrue(b.is_file(), "the later one is left unused, not taken away")
        self.assertFalse((b.parent / ".ai-room-python.json").exists(), "and not finished")
        for side, g in ((first, got[0]), (second, got[1])):
            exe = self.room / "python" / g["used"] / "python.exe"  # as the panel builds it
            out = self.setup(exe, side, "do", "begin")
            self.assertEqual((out["step"], out["state"]), (1, "done"), out["say"])
            self.assertTrue(os.path.samefile(self.life("print(pl.noted_python())"), a), "the hooks use it")
        self.assertTrue(a.is_file() and b.is_file())

    def test_first_install_claude_first_both_get_the_same_copy_and_begin_with_it(self):
        self.first_install("claude", "codex")

    def test_first_install_codex_first_both_get_the_same_copy_and_begin_with_it(self):
        self.first_install("codex", "claude")

    def test_a_failed_attempt_is_written_down_and_nothing_is_deleted(self):
        t1, a1, t2, a2 = json.loads(self.life(
            "import json\nt1, a1 = pl.begin_private_attempt('claude')\nt2, a2 = pl.begin_private_attempt('codex')\n"
            "print(json.dumps([t1, a1, t2, a2]))"))
        f1, f2 = self.room / "python" / t1, self.room / "python" / t2
        self.assertTrue(f1.is_dir() and f2.is_dir())
        self.assertEqual({k: v["state"] for k, v in self.copies().items()}, {t1: "attempt", t2: "attempt"})
        made = json.loads((f1 / ".ai-room-made.json").read_text("utf-8"))
        self.assertEqual((made["tag"], made["attempt"]), (t1, a1), "the folder names the attempt that made it")
        st = os.stat(f1, follow_symlinks=False)
        self.assertEqual(self.copies()[t1]["folder_id"], [st.st_dev, st.st_ino])
        self.assertNotIn(0, self.copies()[t1]["folder_id"])
        (f1 / "python.zip.part").write_bytes(b"half")

        def failed(tag, attempt):
            return self.life(f"print(pl.fail_private_attempt({tag!r}, {attempt!r}))")

        self.assertEqual(failed(t1, a2), "False", "another attempt's id does not write it down")
        self.assertEqual(failed(t1, a1), "True")
        self.assertEqual(failed(t1, a1), "False", "once")
        self.assertEqual((f1 / "python.zip.part").read_bytes(), b"half", "a failed try's folder stays")
        self.assertEqual(self.copies()[t1]["state"], "failed")
        embedded(f2)  # t2 was unpacked and finished: adopted
        (f2 / "python.zip.part").write_bytes(ZIP)
        self.assertTrue(self.adopt(f2 / "python.exe", t2, "codex")["facts"]["private"]["ok"])
        self.assertEqual(failed(t2, a2), "False", "an adopted copy is no failed attempt")
        copies = self.copies()
        self.assertEqual((copies[t2]["state"], copies[t2]["made_here"], copies[t2]["by"]), ("ours", True, "codex"))
        self.assertEqual(self.life(f"print(pl.made_by_attempt({t2!r}, pl.copies()[{t2!r}]))"), "True")
        self.assertTrue((f2 / "python.exe").is_file() and f1.is_dir())
        self.assertNotIn("drop_private_attempt", (self.lib / "plugin_life.py").read_text("utf-8"))

    def test_a_folder_put_back_at_an_attempts_path_is_not_that_attempts(self):
        tag, attempt = json.loads(self.life("import json\nprint(json.dumps(pl.begin_private_attempt('claude')))"))
        folder = self.room / "python" / tag
        same = f"print(pl.made_by_attempt({tag!r}, pl.copies()[{tag!r}]))"
        self.assertEqual(self.life(same), "True")
        kept = self.tmp / "kept-for-a-look"
        folder.rename(kept)  # the failed download moved away to keep, another folder put at its path
        folder.mkdir()
        (folder / "theirs.txt").write_text("new data", "utf-8")
        self.assertEqual(self.life(same), "False", "no MADE_MARK in it")
        shutil.copyfile(kept / ".ai-room-made.json", folder / ".ai-room-made.json")
        self.assertEqual(self.life(same), "False", "the marker copied in: its file id still differs")
        shutil.rmtree(folder)
        kept.rename(folder)
        self.assertEqual(self.life(same), "True", "the very folder back: it is that attempt's")
        made = (folder / ".ai-room-made.json").read_bytes()
        (folder / ".ai-room-made.json").write_text(json.dumps({"ours": "discord-ai-room", "tag": tag, "attempt": "f" * 32}))
        self.assertEqual(self.life(same), "False", "the very folder, but its MADE_MARK names another attempt")
        (folder / ".ai-room-made.json").write_bytes(made)
        self.assertEqual(self.life(f"pl.folder_id = lambda p: None\n{same}"), "False", "an id that cannot be read: kept")
        self.assertEqual(self.life(f"pl.os.path.realpath = lambda p: 'C:\\\\elsewhere'\n{same}"), "False",
                         "nor one whose place on disk is not python/<tag>")
        self.life(f"pl.fail_private_attempt({tag!r}, {attempt!r})")
        self.assertTrue((folder / ".ai-room-made.json").is_file())
        self.assertEqual(self.copies()[tag]["state"], "failed")

    def test_the_attempt_command_begins_and_writes_a_failed_one_down(self):
        begun = self.setup(sys.executable, "codex", "python-attempt")["facts"]["attempt"]
        self.assertTrue(Path(begun["folder"]).is_dir())
        no = self.setup(sys.executable, "codex", "python-attempt", "--failed", begun["tag"], "--attempt", "0" * 32)
        self.assertEqual((no["state"], no["facts"]["attempt"]["failed"]), ("stuck", False))
        yes = self.setup(sys.executable, "codex", "python-attempt", "--failed", begun["tag"], "--attempt", begun["id"])
        self.assertEqual((yes["state"], yes["facts"]["attempt"]["failed"]), ("done", True))
        self.assertTrue(Path(begun["folder"]).is_dir(), "written down, not deleted")

    # -------------------------------------------------------------- THE LAST SIDE'S PYTHON (B4)

    def test_the_last_side_removed_by_its_own_copy_takes_that_copy_from_a_stand_in(self):
        """The usual computer: no Python but ours. The removal runs from the copy itself, so Windows
        holds its python.exe; the later tries run from a stand-in in the temp folder and take it, then
        THE LAST TIDY."""
        tag, _ = json.loads(self.life("import json\nprint(json.dumps(pl.begin_private_attempt('claude')))"))
        folder = self.room / "python" / tag
        exe = embedded(folder)
        (folder / "python.zip.part").write_bytes(ZIP)
        self.assertTrue(self.adopt(exe, tag, "claude")["facts"]["private"]["ok"])
        out = self.setup(exe, "claude", "do", "begin")
        self.assertEqual((out["step"], out["state"]), (1, "done"), out["say"])
        temp = self.tmp / "temp"
        env = dict(self.env, TEMP=str(temp), TMP=str(temp))
        r = subprocess.run([str(exe), "-I", "-B", str(self.lib / "plugin_life.py"), "uninstall", "--side", "claude", "--json"],
                           capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.tmp), timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rep = json.loads(r.stdout)
        self.assertEqual(rep["python_copies"], [str(folder)])
        self.assertIn(str(exe), rep["in_use"], "the running Python's own file waits")
        self.assertTrue(rep["later"])
        self.assertEqual(len(list(temp.glob("ai-room-cleaner-*"))), 1, "one stand-in")
        deadline = time.monotonic() + 120
        while (self.room / "state").exists() and time.monotonic() < deadline:
            time.sleep(0.5)
        self.assertFalse((self.room / "python").exists(), sorted(map(str, self.room.rglob("*")))[:20])
        self.assertFalse((self.room / "state").exists(), "THE LAST TIDY ran once the copy was taken")
        self.assertEqual(sorted(p.name for p in self.room.iterdir()), ["trash"])
        later = json.loads(next((self.room / "trash").rglob("later-claude-*.json")).read_text("utf-8"))
        self.assertIn(str(exe), later["removed"])

    FAKE_CODEX = "\n".join([  # the Codex App's command line, run by the base Python (not ours)
        "import json, os, shutil, sys",
        "from pathlib import Path",
        "args = sys.argv[1:]",
        "with open(os.environ['FAKE_APP_LOG'], 'a', encoding='utf-8') as f:",
        "    f.write(json.dumps(args) + '\\n')",
        "if args == ['plugin', '--help']:",
        "    sys.exit(0)",
        "if args[:2] == ['plugin', 'remove']:",
        "    name, market = args[2].split('@')",
        "    shutil.rmtree(Path(os.environ['CODEX_HOME']) / 'plugins' / 'cache' / market / name)",
        "    sys.exit(0)",
        "sys.exit(3)"])

    def test_the_codex_app_step_runs_from_a_stand_in_once_our_python_is_taken(self):
        """The real PC (12-10, build 65): the panel's background App step ran by sys.executable, our own
        Python, which the removal takes. THE FINISH runs from THE STAND-IN (its own copy of the runtime):
        the plugin out of the Codex App by the App's command line, the list read back, its receipt, THE
        LAST TIDY; then the stand-ins remove themselves."""
        tag, _ = json.loads(self.life("import json\nprint(json.dumps(pl.begin_private_attempt('codex')))"))
        folder = self.room / "python" / tag
        exe = embedded(folder)
        (folder / "python.zip.part").write_bytes(ZIP)
        self.assertTrue(self.adopt(exe, tag, "codex")["facts"]["private"]["ok"])
        out = self.setup(exe, "codex", "do", "begin")
        self.assertEqual((out["step"], out["state"]), (1, "done"), out["say"])
        cache = self.tmp / "codex-home" / "plugins" / "cache" / "ai-room" / "discord-ai-room"
        (cache / "2.0.0" / ".codex-plugin").mkdir(parents=True)
        (cache / "2.0.0" / ".codex-plugin" / "plugin.json").write_text("{}", "utf-8")
        bin_ = self.tmp / "fakebin"
        bin_.mkdir()
        (bin_ / "fake_codex.py").write_text(self.FAKE_CODEX, "utf-8")
        (bin_ / "codex.cmd").write_bytes(f'@"{BASE / "python.exe"}" -I "%~dp0fake_codex.py" %*\r\n'.encode())
        system = os.environ.get("SystemRoot", r"C:\Windows")
        log = self.tmp / "codex.log"
        self.env.update(PATH=os.pathsep.join([str(bin_), str(Path(system) / "System32"), system]), FAKE_APP_LOG=str(log))
        look = self.setup(exe, "codex", "removal")
        self.assertEqual((look["action"] or {}).get("id"), "remove-confirm", look)
        out = self.setup(exe, "codex", *look["action"]["args"])
        self.assertEqual((out["state"], out["facts"]["plugin_later"]), ("done", True), out)
        self.assertEqual([label for label, _ in out["facts"]["parts"]], ["這台的檔案", "Codex App 裡的外掛", "最後整理"])
        deadline = time.monotonic() + 150
        while ((self.room / "state").exists() or cache.exists()) and time.monotonic() < deadline:
            time.sleep(0.5)
        self.assertFalse(cache.exists(), "the Codex App's command line took it out")
        self.assertIn(["plugin", "remove", "discord-ai-room@ai-room"], [json.loads(x) for x in log.read_text("utf-8").splitlines()])
        self.assertFalse(folder.exists(), "our own Python went")
        self.assertFalse((self.room / "state").exists(), sorted(map(str, self.room.rglob("*")))[:20])
        said, = [json.loads(p.read_text("utf-8")) for p in (self.room / "trash").rglob("finish-codex-*.json")]
        self.assertEqual(said["app"]["removed"], ["discord-ai-room@ai-room"], said)
        ran = Path(said["python"])
        self.assertTrue(ran.parent.name.startswith("ai-room-cleaner-") and ran.parent.parent == self.tmp / "temp",
                        f"from a stand-in with its own runtime, not our Python: {ran}")
        self.assertNotEqual(ran.parent, folder)
        while list((self.tmp / "temp").glob("ai-room-cleaner-*")) and time.monotonic() < deadline + 60:
            time.sleep(0.5)
        self.assertEqual(list((self.tmp / "temp").glob("ai-room-cleaner-*")), [], "each stand-in removed itself")

    def test_a_copy_the_panel_downloaded_is_bound_to_its_claim_at_the_finish(self):
        exe = self.copy()
        claim = "ab" * 16
        (exe.parent / ".ai-room-fetch").write_text(claim, "utf-8")
        self.assertTrue(self.adopt(exe)["facts"]["private"]["ok"])
        rec = self.copies()[TAG]
        st = os.stat(exe.parent, follow_symlinks=False)
        self.assertEqual((rec["made_here"], rec["claim"], rec["claim_folder"]), (False, claim, [st.st_dev, st.st_ino]))
        self.assertEqual(self.life(f"print(pl.copy_owner({TAG!r}, pl.copies()[{TAG!r}]))"), "ours")
        (exe.parent / ".ai-room-fetch").write_text("cd" * 16, "utf-8")
        self.assertEqual(self.life(f"print(pl.copy_owner({TAG!r}, pl.copies()[{TAG!r}]))"), "no", "another claim")
        (exe.parent / ".ai-room-fetch").unlink()
        self.assertEqual(self.life(f"print(pl.copy_owner({TAG!r}, pl.copies()[{TAG!r}]))"), "no", "no claim")

    # -------------------------------------------------------------- verified: one check for every path

    def test_same_version_with_an_old_marker_of_another_sha_stays_pending(self):
        (self.room / "python.txt").write_text(str(Path(sys.executable)), "ascii")
        exe = self.copy(zip_=None)  # only the unpacked files left, as with any older copy
        self.mark(exe.parent, VERSION, "1" * 64)
        before = (exe.parent / ".ai-room-python.json").read_bytes()
        out = self.adopt(exe)
        self.assertEqual((out["state"], out["facts"]["private"]["ok"], out["facts"]["private"]["why"]),
                         ("stuck", False, "stale_mark"))
        rec = self.copies()[TAG]
        self.assertEqual(rec["state"], "pending")
        self.assertNotIn("sha256", rec, "not written down as checked")
        self.assertEqual((exe.parent / ".ai-room-python.json").read_bytes(), before)
        self.assertEqual((self.room / "python.txt").read_text("ascii"), str(Path(sys.executable)))
        self.assertEqual(self.life(f"print(pl.chosen_copy(pl.python_pin()))"), "None")
        out = self.setup(exe, "claude", "do", "begin")
        self.assertEqual(out["state"], "stuck", "nor written down by 開始設定")
        self.assertEqual((self.room / "python.txt").read_text("ascii"), str(Path(sys.executable)))
        (exe.parent / "python.zip.part").write_bytes(ZIP)  # the official file to check it again
        self.assertEqual(self.adopt(exe)["facts"]["private"]["why"], "adopted")
        self.assertEqual(self.copies()[TAG]["state"], "ours")

    def test_begin_and_ensure_create_refuse_a_fresh_unpack_with_no_finish_marker(self):
        exe = self.copy()  # unpacked, zip beside it, never finished
        out = self.setup(exe, "claude", "do", "begin")
        self.assertEqual((out["step"], out["state"]), (1, "stuck"), out["say"])
        self.assertIn("還沒下載、檢查完", out["say"])
        r = subprocess.run([str(exe), "-I", "-B", str(self.lib / "plugin_life.py"), "ensure", "--side", "claude", "--create"],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=str(self.tmp), timeout=180)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("還沒下載、檢查完", r.stdout)
        self.assertFalse((self.room / "python.txt").exists())
        self.assertFalse((self.room / "ai_room.py").exists(), "refused before anything was put in place")
        said = self.life(f"try:\n    pl.write_python_note({str(exe)!r}, 'claude')\nexcept SystemExit as e:\n    print(e)")
        self.assertIn("還沒下載、檢查完", said, "python.txt's one writer has the same gate")
        self.assertFalse((self.room / "python.txt").exists())

    def test_an_old_side_running_the_earlier_copy_during_an_update_still_starts(self):
        a = self.copy(tag=f"{VERSION}-earlier1", zip_=None)
        # Finished under the earlier pin (its own SHA; its version is what it really is: the present
        # check holds it to what its marker recorded); python.txt names it.
        self.mark(a.parent, VERSION, "1" * 64)
        note = f"python\\{a.parent.name}\\python.exe"
        (self.room / "python.txt").write_text(note, "ascii")
        r = subprocess.run([str(a), "-I", "-B", str(self.lib / "plugin_life.py"), "ensure", "--side", "claude", "--create"],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=str(self.tmp), timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.room / "python.txt").read_text("ascii"), note)
        out = self.setup(a, "codex", "do", "begin")
        self.assertEqual((out["step"], out["state"]), (1, "done"), out["say"])
        self.assertEqual((self.room / "python.txt").read_text("ascii"), note)

    # -------------------------------------------------------------- usable is checked as it is now (Codex's B1F2 P1 and kin)

    def finished(self, tag):
        """A copy of the pin, finished: its marker says ours and the pin's SHA (as adopt_private writes it)."""
        exe = self.copy(tag=tag, zip_=None)
        self.mark(exe.parent, VERSION, hashlib.sha256(ZIP).hexdigest())
        return exe

    def ps(self, exe, text, side="claude"):
        """Code run by exe with this side's plugin_setup imported as ps (pl: plugin_life); its last line as JSON."""
        lib = self.tmp / "p" / side / "lib"
        prog = "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps; pl = ps.pl\n" + text
        r = subprocess.run([str(exe), "-I", "-B", "-c", prog, str(lib)], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, cwd=str(self.tmp), timeout=180)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.splitlines()[-1])

    def test_a_broken_old_copy_keeping_its_marker_is_skipped_and_a_healthy_new_download_adopted(self):
        system = str(Path(sys.executable))
        (self.room / "python.txt").write_text(system, "ascii")
        old = self.finished(f"{VERSION}-oldcopy1")
        lose_module(old.parent, "_socket")  # its marker stays as it was
        said = self.life(f"try:\n    pl.write_python_note({str(old)!r}, 'claude')\nexcept SystemExit as e:\n    print(e)")
        self.assertIn("現在不能用", said)
        self.assertEqual((self.room / "python.txt").read_text("ascii"), system, "a healthy system Python stays")
        out = self.adopt(self.copy())
        self.assertEqual((out["facts"]["private"]["why"], out["facts"]["private"]["used"]), ("adopted", TAG))
        self.assertEqual(self.life("print(pl.noted_copy())"), TAG, "python.txt never names the broken copy")
        broken = self.copies()[old.parent.name]
        self.assertEqual(broken["broken_why"], "modules")
        self.assertTrue((old.parent / ".ai-room-python.json").is_file() and old.is_file(), "skipped, not deleted")

    def test_a_copy_missing_sqlite3_is_refused_by_begin_and_by_ensure_create(self):
        exe = self.finished(f"{VERSION}-nosqlit1")
        lose_module(exe.parent, "_sqlite3")
        out = self.setup(exe, "claude", "do", "begin")
        self.assertEqual((out["step"], out["state"]), (1, "stuck"), out["say"])
        self.assertIn("現在不能用", out["say"])
        r = subprocess.run([str(exe), "-I", "-B", str(self.lib / "plugin_life.py"), "ensure", "--side", "claude", "--create"],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=str(self.tmp), timeout=180)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("現在不能用", r.stdout)
        self.assertFalse((self.room / "python.txt").exists())
        self.assertFalse((self.room / "ai_room.py").exists(), "refused before anything was put in place")

    def test_step_1_and_status_go_back_when_the_assigned_copy_breaks(self):
        exe = self.finished(TAG)
        self.assertEqual(self.setup(exe, "claude", "do", "begin")["state"], "done")
        self.assertNotEqual(self.setup(sys.executable, "claude", "status")["facts"]["step"], 1)
        lose_module(exe.parent, "_socket")
        out = self.setup(sys.executable, "claude", "check", "--step", "1")
        self.assertEqual((out["step"], out["state"], out["action"]["id"]), (1, "todo", "begin"), out["say"])
        status = self.setup(sys.executable, "claude", "status")["facts"]
        self.assertEqual((status["finished"], status["step"]), (False, 1))
        out = self.setup(sys.executable, "claude", "do", "begin")  # a checked one is put in
        self.assertEqual((out["step"], out["state"]), (1, "done"), out["say"])
        self.assertIsNone(json.loads(self.life("import json; print(json.dumps(pl.noted_copy()))")))

    def test_a_broken_pythonw_gives_way_to_its_checked_python_exe_and_no_shortcut_to_it(self):
        exe = self.finished(TAG)
        self.assertEqual(self.setup(exe, "claude", "do", "begin")["state"], "done")
        w = exe.with_name("pythonw.exe")
        w.write_bytes(b"MZ" + b"\0" * 64)  # an unfinished file: Windows cannot load it
        got = self.ps(exe, "starts = []\nclass Child: pid = 1\n"
                           "def spawn(argv, **kw):\n    starts.append(argv[0])\n    return Child()\n"
                           "ps.spawn = spawn\nps.window_open = lambda side, res: False\n"
                           "out = ps.do_token_window('claude')\n"
                           "print(json.dumps([starts, out['say'], ps.collector_argv('claude', False)[0]]))")
        starts, say, collector = got
        self.assertEqual([Path(p).name.lower() for p in starts], ["python.exe"])
        self.assertIn("pythonw.exe 不能用", say)
        self.assertEqual(Path(collector).name.lower(), "python.exe")
        lose_module(exe.parent, "_socket")  # now neither passes: no shortcut at all
        said = self.ps(sys.executable, "argv = ps.collector_argv('claude', False)\ntry:\n"
                                       "    ps.write_shortcut('claude', argv)\n    print(json.dumps([argv[0], 'written']))\n"
                                       "except OSError as e:\n    print(json.dumps([argv[0], str(e)]))")
        self.assertIsNone(said[0])
        self.assertIn("passed its check", said[1], "refused before anything is tried")
        self.assertEqual(list(self.tmp.rglob("*.lnk")), [])

    def test_an_earlier_pins_copy_is_held_to_the_version_its_marker_recorded(self):
        a = self.copy(tag=f"{VERSION}-earlier2", zip_=None)
        self.mark(a.parent, "3.13.1", "1" * 64)  # it says 3.13.1; it really is VERSION
        self.assertEqual(self.life(f"print(pl.usable({str(a)!r}))"), "version")
        self.mark(a.parent, VERSION, "1" * 64)
        self.assertEqual(self.life(f"print(pl.usable({str(a)!r}) or 'usable')"), "usable")

    def test_a_python_that_hangs_is_stopped_at_the_timeout_and_is_not_usable(self):
        exe = self.finished(TAG)
        gone = exe.parent / "gone"
        gone.mkdir()
        (gone / "_socket.py").write_text("import time\ntime.sleep(120)\n", "utf-8")
        pth = exe.parent / "python._pth"
        pth.write_text(f"{gone}\n" + pth.read_text("utf-8"), "utf-8")
        began = time.time()
        said = self.life(f"print(pl.python_now({str(exe)!r}, {VERSION!r}, {NEEDS!r}, timeout=3) or 'usable')")
        self.assertEqual(said, "timeout")
        self.assertLess(time.time() - began, 60)

    # -------------------------------------------------------------- checked and acted on in one locked step (Codex's B1F3 P1-P3)

    def losing_in_lock(self, folder):
        """Code that makes the install lock, once taken, take _sqlite3 away from the copy in folder
        (as Codex's isolated first install did): only a check made under the lock can see it."""
        return ("import pathlib\n"
                f"folder = pathlib.Path({str(folder)!r})\n"
                "enter = pl.FileLock.__enter__\n"
                "def taking(self):\n"
                "    got = enter(self)\n"
                "    if self.path.name == 'install.lock' and not (folder / 'gone').exists():\n"
                "        (folder / 'gone').mkdir()\n"
                "        (folder / 'gone' / '_sqlite3.py').write_text(\"raise ImportError('taken out')\\n\", 'utf-8')\n"
                "        pth = folder / 'python._pth'\n"
                "        pth.write_text(str(folder / 'gone') + '\\n' + pth.read_text('utf-8'), 'utf-8')\n"
                "    return got\n"
                "pl.FileLock.__enter__ = taking\n")

    def heal(self, folder):
        pth = folder / "python._pth"
        pth.write_text("\n".join(x for x in pth.read_text("utf-8").splitlines() if not x.endswith("gone")) + "\n", "utf-8")
        shutil.rmtree(folder / "gone")

    def test_adopt_checks_the_copy_again_under_the_lock_before_its_marker_and_the_zip(self):
        exe = self.copy()
        out = self.ps(exe, self.losing_in_lock(exe.parent) + f"print(json.dumps(ps.do_private_python('claude', {TAG!r})))")
        self.assertEqual((out["facts"]["private"]["ok"], out["facts"]["private"]["why"]), (False, "modules"), out["say"])
        self.assertFalse((exe.parent / ".ai-room-python.json").exists(), "no finished marker")
        self.assertTrue((exe.parent / "python.zip.part").is_file(), "the ZIP kept")
        self.assertFalse((self.room / "python.txt").exists())
        self.heal(exe.parent)
        self.assertEqual(self.adopt(exe)["facts"]["private"]["why"], "adopted", "a rerun with a healthy copy recovers")

    def test_begin_checks_the_python_again_under_the_lock_before_anything_is_placed(self):
        exe = self.finished(TAG)
        out = self.ps(exe, self.losing_in_lock(exe.parent) + "print(json.dumps(ps.do_begin('claude')))")
        self.assertEqual((out["step"], out["state"]), (1, "stuck"), out["say"])
        self.assertIn("現在不能用", out["say"])
        for name in ("ai_room.py", "python.txt", "plugins.json"):
            self.assertFalse((self.room / name).exists(), f"{name}: nothing placed")
        self.heal(exe.parent)
        self.assertEqual(self.setup(exe, "claude", "do", "begin")["state"], "done")

    def test_ensure_create_checks_the_python_again_under_the_lock_before_anything_is_placed(self):
        exe = self.finished(TAG)
        prog = self.losing_in_lock(exe.parent) + "code = pl.main(['ensure', '--side', 'claude', '--create'])\nprint(json.dumps(code))"
        lib = self.tmp / "p" / "claude" / "lib"
        head = "import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as pl\n"
        r = subprocess.run([str(exe), "-I", "-B", "-c", head + prog, str(lib)], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, cwd=str(self.tmp), timeout=180)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "1", r.stdout + r.stderr)
        self.assertIn("現在不能用", r.stdout)
        for name in ("ai_room.py", "python.txt", "plugins.json"):
            self.assertFalse((self.room / name).exists(), f"{name}: nothing placed")
        self.heal(exe.parent)
        r = subprocess.run([str(exe), "-I", "-B", str(lib / "plugin_life.py"), "ensure", "--side", "claude", "--create"],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=str(self.tmp), timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.room / "python.txt").is_file())

    def test_a_short_8_3_name_and_the_long_one_are_one_runtime_and_the_shortcut_reads_back_ours(self):
        import ctypes
        exe = self.finished(TAG)
        buf = ctypes.create_unicode_buffer(1024)
        ctypes.windll.kernel32.GetShortPathNameW(str(exe), buf, 1024)
        short = buf.value
        if short == str(exe):
            self.skipTest("no 8.3 names on this disk")
        startup = self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        startup.mkdir(parents=True)
        lnk = startup / "AI Room Claude (plugin).lnk"
        lnk.write_bytes(b"L\0" + b"stands for the file Windows wrote")
        args = ["-B", str(self.room / "ai_room.py"), "serve", "--side", "claude"]
        (self.room / "state").mkdir(exist_ok=True)
        (self.room / "state" / "startup-claude.json").write_text(json.dumps({
            "path": str(lnk), "target": str(exe), "args": subprocess.list2cmdline(args),  # Windows reads it back long
            "lnk": hashlib.sha256(lnk.read_bytes()).hexdigest()}), "utf-8")
        got = self.ps(sys.executable, f"print(json.dumps([ps.shortcut_ok('claude', [{short!r}, *{args!r}]), "
                                      f"pl.same_runtime({short!r}, {str(exe)!r}), pl.same_place({short!r}, {str(exe)!r}), "
                                      f"pl.private_tag_of({short!r})]))")
        self.assertEqual(got, [True, True, True, TAG])

    def test_a_hard_linked_python_exe_in_another_folder_is_another_runtime(self):
        a = self.finished(TAG)
        b = self.room / "python" / f"{VERSION}-linked01"
        b.mkdir()
        os.link(a, b / "python.exe")
        two = str(b / "python.exe")
        got = self.ps(sys.executable, f"import os\nprint(json.dumps([os.path.samefile({str(a)!r}, {two!r}), "
                                      f"pl.same_place({str(a)!r}, {two!r}), pl.same_runtime({str(a)!r}, {two!r})]))")
        self.assertEqual(got, [True, False, False])

    def test_a_finished_copy_whose_python_exe_is_gone_is_written_down_and_kept(self):
        old = self.finished(f"{VERSION}-oldcopy2")
        old.unlink()
        self.adopt(self.copy())
        self.assertEqual(self.copies()[old.parent.name]["broken_why"], "gone")
        self.assertTrue((old.parent / ".ai-room-python.json").is_file(), "nothing deleted")

    # -------------------------------------------------------------- python.txt and hook.cmd

    def inside_note(self, exe):
        """write_python_note as on an account whose path has no short form."""
        return self.life(f"pl.ascii_path = lambda e: str(e)\nprint(pl.write_python_note({str(exe)!r}, 'claude'))")

    def test_with_no_short_path_python_txt_names_the_copy_inside_the_shared_folder(self):
        exe = self.copy()
        self.adopt(exe)  # no python.txt: marked only
        self.assertEqual(self.inside_note(exe), f"python\\{TAG}\\python.exe")
        self.assertEqual((self.room / "python.txt").read_bytes(), f"python\\{TAG}\\python.exe".encode())
        self.assertEqual(self.life("print(pl.noted_python())"), str(exe))

    def test_hook_cmd_runs_the_copy_from_a_shared_folder_with_chinese_letters(self):
        exe = self.copy()
        self.adopt(exe)
        self.inside_note(exe)
        proof = self.tmp / "ran.txt"
        (self.room / "ai_room_check.py").write_text(
            f"import sys\nopen({str(proof)!r}, 'w', encoding='utf-8').write(sys.executable)\n", "utf-8")
        r = subprocess.run(["cmd.exe", "/d", "/c", "call", str(self.lib / "hook.cmd"), "claude", "check"],
                           capture_output=True, env=self.env, cwd=str(self.tmp), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(proof.read_text("utf-8"), str(exe))

    def test_an_older_other_side_keeps_a_working_python_txt(self):
        exe = self.copy()
        self.adopt(exe)
        old = self.tmp / "codex-plugin"
        (old / "lib").mkdir(parents=True)
        (old / "lib" / "bundle.json").write_text(json.dumps({"side": "codex", "version": "2.0.1"}), "utf-8")
        (self.room / "plugins.json").write_text(json.dumps({"sides": {"codex": {"root": str(old)}}}), "utf-8")
        (self.room / "python.txt").write_text(str(Path(sys.executable)), "ascii")
        self.assertEqual(self.inside_note(exe), str(Path(sys.executable)))
        self.assertEqual((self.room / "python.txt").read_text("ascii"), str(Path(sys.executable)))
        (old / "lib" / "bundle.json").write_text(json.dumps({"side": "codex", "python_note": 2}), "utf-8")
        self.assertEqual(self.inside_note(exe), f"python\\{TAG}\\python.exe")

    # -------------------------------------------------------------- Windows decides "same place"; python.txt last (Codex's B1F4 P1-P2)

    def test_strasse_and_strasse_with_eszett_are_two_places_and_the_shortcut_is_made_again(self):
        one, two = (self.tmp / "Python Runtime Straße" / "python.exe", self.tmp / "Python Runtime Strasse" / "python.exe")
        for exe in (one, two):  # two folders on NTFS: Windows does not take ß for ss
            exe.parent.mkdir()
            exe.write_bytes(b"MZ")
        startup = self.tmp / "appdata" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        startup.mkdir(parents=True)
        lnk = startup / "AI Room Claude (plugin).lnk"
        lnk.write_bytes(b"L\0" + b"stands for the file Windows wrote")
        args = ["-B", str(self.room / "ai_room.py"), "serve", "--side", "claude"]
        (self.room / "state").mkdir(exist_ok=True)
        (self.room / "state" / "startup-claude.json").write_text(json.dumps({
            "path": str(lnk), "target": str(one), "args": subprocess.list2cmdline(args),
            "lnk": hashlib.sha256(lnk.read_bytes()).hexdigest()}), "utf-8")
        got = self.ps(sys.executable, f"print(json.dumps([ps.shortcut_ok('claude', [{str(one)!r}, *{args!r}]), "
                                      f"ps.shortcut_ok('claude', [{str(two)!r}, *{args!r}]), "
                                      f"pl.same_runtime({str(one)!r}, {str(two)!r}), pl.same_place({str(one.parent)!r}, {str(two.parent)!r}), "
                                      f"pl.same_place({str(self.tmp).upper()!r}, {str(self.tmp)!r}), "
                                      "pl.same_text('Python.EXE', 'python.exe'), pl.same_text('İ', 'i'), "
                                      "pl.same_text('C:\\\\a\\\\Straße', 'C:\\\\A\\\\STRASSE')]))")
        self.assertEqual(got, [True, False, False, False, True, True, False, False])

    def old_pointer(self):
        """python.txt naming the owner's own Python, working: the old environment hooks use now."""
        old = str(Path(sys.executable))
        (self.room / "python.txt").write_bytes(old.encode("ascii"))
        return old

    def assert_old_pointer_kept(self, old):
        self.assertEqual((self.room / "python.txt").read_bytes(), old.encode("ascii"))
        self.assertEqual([p.name for p in self.room.iterdir() if p.name.startswith("python.txt.")], [], "no temp pointer")
        self.assertEqual(self.life(f"print(repr(pl.usable({old!r})))"), "''", "the old Python still works")

    def pending(self):
        path = self.room / "state" / "python-switch.json"
        return json.loads(path.read_text("utf-8")) if path.is_file() else None

    def assert_switched_to(self, exe):
        self.assertEqual(self.life(f"print(pl.same_runtime(pl.noted_python(), {str(exe)!r}))"), "True")
        self.assertIsNone(self.pending(), "nothing left pending")

    def test_python_txt_held_open_private_python_waits_and_a_rerun_switches_then_takes_the_zip(self):
        old = self.old_pointer()
        exe = self.copy()
        held = hold_open(self.room / "python.txt")
        try:
            out = self.adopt(exe)
        finally:
            held.close()
        self.assertEqual((out["state"], out["facts"]["private"]["why"]), ("stuck", "note_busy"), out["say"])
        self.assertIn("被占用", out["say"])
        self.assert_old_pointer_kept(old)
        self.assertTrue((exe.parent / "python.zip.part").is_file(), "the ZIP stays until the switch")
        mark = json.loads((exe.parent / ".ai-room-python.json").read_text("utf-8"))
        self.assertEqual(self.pending()["left"], ["switch", "zip"])
        self.assertEqual(self.adopt(exe)["facts"]["private"]["why"], "adopted")
        self.assert_switched_to(exe)
        self.assertFalse((exe.parent / "python.zip.part").exists(), "the ZIP after the switch")
        self.assertEqual(json.loads((exe.parent / ".ai-room-python.json").read_text("utf-8")), mark, "finished once")
        self.assertEqual((out["facts"]["private"]["tag"], out["facts"]["private"]["used"]), (TAG, TAG))

    def test_python_txt_held_open_with_an_older_finished_copy_chosen_note_busy_names_that_copy(self):
        old = self.old_pointer()
        older = f"{VERSION}-older999"
        older_exe = self.finished(older)  # finished and usable: the one chosen under the lock
        exe = self.copy()
        held = hold_open(self.room / "python.txt")
        try:
            out = self.adopt(exe)
        finally:
            held.close()
        private = out["facts"]["private"]
        self.assertEqual((out["state"], private["why"], private["tag"]), ("stuck", "note_busy", TAG), out["say"])
        self.assertEqual(private["used"], older, "the copy chosen, not this try's unfinished one")
        self.assertEqual((self.choice()["tag"], self.choice()["used"]), (TAG, older), "written before the answer, the switch waiting")
        self.assertFalse((exe.parent / ".ai-room-python.json").exists(), "this try was not finished")
        self.assertEqual(private["pending"]["left"], ["switch"], "the pending switch, the panel's hint")
        self.assertEqual(self.life(f"print(pl.same_runtime(pl.noted_python({private['pending']['to']!r}), {str(older_exe)!r}))"),
                         "True", "the switch waits for the copy used names")
        self.assertIn("開始設定", out["say"])
        self.assert_old_pointer_kept(old)
        out = self.setup(older_exe, "claude", "do", "begin")  # let go: 「開始設定」 with the chosen copy switches
        self.assertEqual(out["state"], "done", out["say"])
        self.assert_switched_to(older_exe)

    def test_python_txt_held_open_begin_waits_with_all_in_place_and_a_rerun_only_switches(self):
        old = self.old_pointer()
        exe = self.finished(TAG)
        held = hold_open(self.room / "python.txt")
        try:
            out = self.setup(exe, "claude", "do", "begin")
        finally:
            held.close()
        self.assertEqual((out["step"], out["state"]), (1, "stuck"), out["say"])
        self.assertTrue(out["say"].startswith("python.txt 被占用"), out["say"])  # it waits; nothing failed
        self.assertEqual(out["facts"]["pending"]["left"], ["switch"])
        self.assert_old_pointer_kept(old)
        self.assertEqual(self.pending()["left"], ["switch"])
        placed = (self.room / "ai_room.py").stat().st_mtime_ns
        self.assertEqual(self.setup(exe, "claude", "do", "begin")["state"], "done")
        self.assert_switched_to(exe)
        self.assertEqual((self.room / "ai_room.py").stat().st_mtime_ns, placed, "what was in place stays")

    def test_python_txt_held_open_ensure_create_waits_and_a_rerun_only_switches(self):
        old = self.old_pointer()
        exe = self.finished(TAG)
        run = [str(exe), "-I", "-B", str(self.lib / "plugin_life.py"), "ensure", "--side", "claude", "--create"]
        held = hold_open(self.room / "python.txt")
        try:
            r = subprocess.run(run, capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=str(self.tmp), timeout=180)
        finally:
            held.close()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("等：python.txt 被占用", r.stdout)
        self.assert_old_pointer_kept(old)
        self.assertEqual(self.pending()["left"], ["switch"])
        placed = (self.room / "ai_room.py").stat().st_mtime_ns
        r = subprocess.run(run, capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=str(self.tmp), timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assert_switched_to(exe)
        self.assertEqual((self.room / "ai_room.py").stat().st_mtime_ns, placed)

    def test_sqlite_lost_right_after_the_programs_are_placed_nothing_switches(self):
        old = self.old_pointer()
        exe = self.finished(TAG)
        lose = ("import pathlib\n"
                f"folder = pathlib.Path({str(exe.parent)!r})\n"
                "placing = pl.replace_files\n"
                "def placed(*a, **k):\n"
                "    got = placing(*a, **k)\n"
                "    if not (folder / 'gone').exists():\n"
                "        (folder / 'gone').mkdir()\n"
                "        (folder / 'gone' / '_sqlite3.py').write_text(\"raise ImportError('taken out')\\n\", 'utf-8')\n"
                "        pth = folder / 'python._pth'\n"
                "        pth.write_text(str(folder / 'gone') + '\\n' + pth.read_text('utf-8'), 'utf-8')\n"
                "    return got\n"
                "pl.replace_files = placed\n")
        out = self.ps(exe, lose + "print(json.dumps(ps.do_begin('claude')))")
        self.assertEqual((out["step"], out["state"]), (1, "stuck"), out["say"])
        self.assertIn("現在不能用", out["say"])
        self.assertTrue((self.room / "ai_room.py").is_file(), "the programs were placed before the check")
        self.assert_old_pointer_kept(old)
        self.assertEqual(self.pending()["left"], ["switch"])
        self.heal(exe.parent)
        self.assertEqual(self.setup(exe, "claude", "do", "begin")["state"], "done")
        self.assert_switched_to(exe)

    # Readers at each write point: two hooks (Claude's and Codex's) read python.txt the way hook.cmd
    # does (its own lines) and launch a probe instead of the programs, which says which Python ran,
    # what of the needs it cannot import, and whether that copy is finished.
    HARNESS = r'''
import os, pathlib, shutil, subprocess, json, sys
sys.path.insert(0, sys.argv[1])
import plugin_setup as ps
pl = ps.pl
STOP, WATCH, ENTRY, TAG = int(sys.argv[2]), sys.argv[3] == "watch", sys.argv[4], sys.argv[5]
def readers():
    runs = [subprocess.Popen(["cmd.exe", "/d", "/c", "call", os.environ["AI_ROOM_READER"], side], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, creationflags=0x08000000)
            for side in ("claude", "codex")]
    return [r.communicate(timeout=120)[0].decode("utf-8", "replace").strip() or "null" for r in runs]
class Stop(BaseException):
    pass
points, seen = [], []
def point(what):
    points.append(what)
    if WATCH:
        seen.append([what, *readers()])
    if len(points) - 1 == STOP:
        raise Stop(what)
def wrap(owner, name):
    real = getattr(owner, name)
    def at(*a, **k):
        point(name)
        return real(*a, **k)
    setattr(owner, name, at)
for owner, name in ((os, "replace"), (os, "unlink"), (os, "remove"), (pathlib.Path, "write_bytes"),
                    (pathlib.Path, "write_text"), (shutil, "copyfile"), (shutil, "copy2")):
    wrap(owner, name)
stopped = None
try:
    if ENTRY == "adopt":
        ps.do_private_python("claude", TAG)
    else:
        pl.main(["ensure", "--side", "claude", "--create"])
except Stop as exc:
    stopped = str(exc)
print(json.dumps({"points": points, "seen": seen, "stopped": stopped, "after": readers()}))
'''

    def reader_env(self):
        lines = (self.lib / "hook.cmd").read_bytes().decode("ascii").split("\r\n")
        head = lines[:lines.index('if not exist "%py%" goto python_missing') + 1]
        head[-1] = 'if not exist "%py%" exit /b 0'  # the reader says nothing of a missing Python (hook.cmd notes it)
        reader = self.tmp / "reader.cmd"
        reader.write_bytes("\r\n".join([*head, '"%py%" -I -S -B "%AI_ROOM_PROBE%" %1', "exit /b 0", ""]).encode("ascii"))
        probe = self.tmp / "probe.py"
        probe.write_text("import json, os, sys\n"
                         f"needs = {NEEDS!r}\n"
                         "def gone(n):\n"
                         "    try:\n"
                         "        __import__(n)\n"
                         "    except BaseException:\n"
                         "        return True\n"
                         "    return False\n"
                         "print(json.dumps({'side': sys.argv[1], 'exe': sys.executable, 'missing': [n for n in needs if gone(n)],\n"
                         "                  'marked': os.path.isfile(os.path.join(os.path.dirname(sys.executable), '.ai-room-python.json'))}))\n",
                         "utf-8")
        return dict(self.env, AI_ROOM_READER=str(reader), AI_ROOM_PROBE=str(probe))

    def world(self, entry):
        """A fresh shared folder: python.txt names the owner's working Python; the new copy is a
        download to finish (adopt) or a finished copy setup runs with (ensure --create)."""
        shutil.rmtree(self.room, ignore_errors=True)
        self.room.mkdir(parents=True)
        old = self.old_pointer()
        return old, (self.copy() if entry == "adopt" else self.finished(TAG))

    def harness(self, exe, entry, stop, mode, env):
        r = subprocess.run([str(exe), "-I", "-B", "-c", self.HARNESS, str(self.lib), str(stop), mode, entry, TAG],
                           capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.tmp), timeout=600)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        return json.loads(r.stdout.splitlines()[-1])

    def assert_whole(self, said, old, new, where):
        """A reader saw the old working Python or the new finished one, with every need."""
        got = json.loads(said)
        self.assertIsNotNone(got, f"{where}: no Python read")
        self.assertEqual(got["missing"], [], f"{where}: {got}")
        is_old, is_new = os.path.samefile(got["exe"], old), os.path.samefile(got["exe"], new)
        self.assertTrue(is_old or (is_new and got["marked"]), f"{where}: a half environment {got}")
        return "old" if is_old else "new"

    def readers_now(self, env):
        runs = [subprocess.run(["cmd.exe", "/d", "/c", "call", env["AI_ROOM_READER"], side], capture_output=True,
                               env=env, timeout=120) for side in ("claude", "codex")]
        return [r.stdout.decode("utf-8", "replace").strip() or "null" for r in runs]

    def stops_at_each_write_point(self, entry, rerun, every=True):
        env = self.reader_env()
        old, new = self.world(entry)
        full = self.harness(new, entry, -1, "watch", env)
        self.assertGreater(len(full["points"]), 3, full["points"])
        print(f" [{entry}: {len(full['points'])} write points]", file=sys.stderr, end=" ")
        kinds = [self.assert_whole(s, old, new, f"{what} #{n}") for n, (what, *two) in enumerate(full["seen"]) for s in two]
        self.assertEqual({self.assert_whole(s, old, new, "after") for s in full["after"]}, {"new"})
        self.assertIn("old", kinds)
        for n in range(len(full["points"])):
            old, new = self.world(entry)
            got = self.harness(new, entry, n, "stop", env)
            self.assertIsNotNone(got["stopped"], n)
            seen = {self.assert_whole(said, old, new, f"stopped at {got['stopped']} #{n}") for said in got["after"]}
            if entry == "adopt" and seen == {"old"}:  # not switched yet: the download's ZIP is still there
                self.assertTrue((new.parent / "python.zip.part").is_file(), f"ZIP gone before the switch, #{n}")
            if every or n == len(full["points"]) - 1:  # a rerun finishes it
                rerun(new)
                self.assertEqual({self.assert_whole(s, old, new, f"rerun after #{n}") for s in self.readers_now(env)}, {"new"})

    def test_a_stop_at_each_write_point_of_finishing_a_download_leaves_readers_a_whole_python(self):
        self.stops_at_each_write_point("adopt", lambda exe: self.assertEqual(self.adopt(exe)["facts"]["private"]["why"], "adopted"))

    def test_a_stop_at_each_write_point_of_ensure_create_leaves_readers_a_whole_python(self):
        def again(exe):
            r = subprocess.run([str(exe), "-I", "-B", str(self.lib / "plugin_life.py"), "ensure", "--side", "claude", "--create"],
                               capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=str(self.tmp), timeout=180)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.stops_at_each_write_point("ensure", again, every=False)

    # -------------------------------------------------------------- held, then let go: the retry checks again (Codex's B1F5 P1)
    # python.txt is held open by a real Win32 handle when the switch first tries; while Windows makes
    # it wait, the new copy loses a module (or, for "encodings", its standard library: it cannot
    # start at all), and then the handle is let go. The retry after it must check the copy again.
    HELD = r'''
import ctypes, json, os, pathlib, sys, time
from ctypes import wintypes
sys.path.insert(0, sys.argv[1])
import plugin_setup as ps
pl = ps.pl
ENTRY, TAG, LOSE, FOLDER = sys.argv[2], sys.argv[3], sys.argv[4], pathlib.Path(sys.argv[5])
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateFileW.restype = wintypes.HANDLE
k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
held = [k32.CreateFileW(str(pl.PYTHON_NOTE), 0x80000000, 0x1, None, 3, 0x80, None)]  # read; others may read
assert held[0] not in (None, wintypes.HANDLE(-1).value)
events = []
real_replace, real_sleep = os.replace, time.sleep
def replace(src, dst, *a, **k):
    note = pathlib.Path(dst).name == "python.txt"
    try:
        got = real_replace(src, dst, *a, **k)
    except PermissionError:
        events.append("refused") if note else None
        raise
    events.append("replaced") if note else None
    return got
def sleep(seconds):
    if held:
        if LOSE != "none":
            gone = FOLDER / "gone"
            gone.mkdir(exist_ok=True)
            (gone / f"{LOSE}.py").write_text(f"raise ImportError('{LOSE} was taken out')\n", "utf-8")
            pth = FOLDER / "python._pth"
            pth.write_text(str(gone) + "\n" + pth.read_text("utf-8"), "utf-8")
        k32.CloseHandle(wintypes.HANDLE(held.pop()))
        events.append("released")
    real_sleep(seconds)
os.replace, time.sleep = replace, sleep
if ENTRY == "adopt":
    out = ps.do_private_python("claude", TAG)
elif ENTRY == "begin":
    out = ps.do_begin("claude")
else:
    out = {"code": pl.main(["ensure", "--side", "claude", "--create"])}
print(json.dumps({"out": out, "events": events}, ensure_ascii=False))
'''

    def hook_readers(self):
        """Readers with this hook.cmd's own lines and with those of the hook.cmd before the
        python\\<tag>\\ form (build 20: the same lines without the one that reads that form)."""
        new = self.reader_env()
        lines = (self.lib / "hook.cmd").read_bytes().decode("ascii").split("\r\n")
        head = lines[:lines.index('if not exist "%py%" goto python_missing') + 1]
        head[-1] = 'if not exist "%py%" exit /b 0'  # the reader says nothing of a missing Python (hook.cmd notes it)
        old_head = [x for x in head if not x.startswith('if /i "%py:~0,7%"')]
        self.assertEqual(len(old_head), len(head) - 1)
        reader = self.tmp / "reader-old.cmd"
        reader.write_bytes("\r\n".join([*old_head, '"%py%" -I -S -B "%AI_ROOM_PROBE%" %1', "exit /b 0", ""]).encode("ascii"))
        return {"new": new, "old": dict(new, AI_ROOM_READER=str(reader))}

    def held_then_let_go(self, entry, lose):
        old, new = self.world(entry)
        r = subprocess.run([str(new), "-I", "-B", "-c", self.HELD, str(self.lib), entry, TAG, lose, str(new.parent)],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=str(self.tmp), timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        got = json.loads(r.stdout.splitlines()[-1])
        self.assertEqual(got["events"][:2], ["refused", "released"], "held on the first try, let go before the retry")
        return old, new, got, r.stdout

    def retry_after_release(self, entry):
        readers = self.hook_readers()
        for lose in ("_sqlite3", "encodings"):
            with self.subTest(lose=lose):
                old, new, got, said = self.held_then_let_go(entry, lose)
                out = got["out"]
                self.assertNotIn("replaced", got["events"], "the retry did not switch to the broken copy")
                if entry == "ensure":
                    self.assertEqual(out["code"], 1, said)
                    self.assertIn("停：", said)
                    self.assertIn("現在不能用", said)
                else:
                    self.assertEqual(out["state"], "stuck", out["say"])
                    self.assertIn("現在不能用", out["say"])
                self.assert_old_pointer_kept(old)
                pend = self.pending()
                self.assertIsNotNone(pend, "the pending record stays")
                self.assertIn("switch", pend["left"])
                self.assertEqual(pend["why"], "modules" if lose == "_sqlite3" else "failed")
                if entry == "adopt":
                    self.assertEqual(pend["left"], ["switch", "zip"])
                    self.assertTrue((new.parent / "python.zip.part").is_file(), "the download's ZIP stays")
                for kind, env in readers.items():
                    for said_ in self.readers_now(env):
                        self.assertEqual(self.assert_whole(said_, old, new, f"{kind} hook after {lose}"), "old")
        with self.subTest(lose="none"):  # a plain hold, let go with the copy healthy: the same retry switches
            old, new, got, said = self.held_then_let_go(entry, "none")
            self.assertEqual(got["events"], ["refused", "released", "replaced"])
            out = got["out"]
            if entry == "ensure":
                self.assertEqual(out["code"], 0, said)
            elif entry == "adopt":
                self.assertEqual(out["facts"]["private"]["why"], "adopted", out["say"])
            else:
                self.assertEqual(out["state"], "done", out["say"])
            self.assert_switched_to(new)
            inside = (self.room / "python.txt").read_bytes().startswith(b"python\\")
            for kind, env in readers.items():
                if kind == "old" and inside:
                    continue  # the hook of before that form is not on record: that form is not written for it
                for said_ in self.readers_now(env):
                    self.assertEqual(self.assert_whole(said_, old, new, f"{kind} hook, healthy"), "new")

    def test_held_python_txt_let_go_after_the_copy_broke_private_python_keeps_the_old_pointer(self):
        self.retry_after_release("adopt")

    def test_held_python_txt_let_go_after_the_copy_broke_begin_keeps_the_old_pointer(self):
        self.retry_after_release("begin")

    def test_held_python_txt_let_go_after_the_copy_broke_ensure_create_keeps_the_old_pointer(self):
        self.retry_after_release("ensure")

    # -------------------------------------------------------------- the programs under a ._pth file

    def test_each_entry_script_finds_its_own_files_under_the_pth_file(self):
        exe = self.copy(zip_=None)
        for script in ("plugin_setup.py", "plugin_life.py", "ai_room.py", "ai_room_manager.py"):
            r = subprocess.run([str(exe), "-I", "-B", str(self.lib / script), "--help"], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", env=self.env, cwd=str(self.tmp), timeout=60)
            self.assertNotIn("ModuleNotFoundError", r.stderr, script)
            self.assertNotIn("ImportError", r.stderr, script)
            # every one of them answers --help and ends: the helper once took it for a plain start
            # and left a collector running after the test (one per run, until the next sign-out)
            self.assertEqual(r.returncode, 0, script + r.stderr)
            if script == "ai_room_manager.py":
                self.assertIn("--check", r.stdout, "the helper says how it is run and starts nothing")
        r = subprocess.run([str(exe), "-I", "-c", "import ssl, ctypes, _socket, json, sqlite3, sys; print(sys.path)"],
                           capture_output=True, text=True, env=self.env, cwd=str(self.lib), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(str(self.lib), r.stdout, "no script or current folder on the path: like the embeddable package")

    def test_ai_room_imports_none_of_the_other_programs_anywhere(self):
        ours = {"plugin_life", "plugin_setup", "ai_room_codex", "ai_room_manager", "ai_room_check"}
        tree = ast.parse((REPO / "core" / "ai_room.py").read_text("utf-8"))
        names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        names |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertEqual(names & ours, set())


STORE_PREFIX = r"C:\Program Files\WindowsApps\PythonSoftwareFoundation.Python.3.12_3.12.2032.0_x64__qbz5n2kfra8p0"


class StorePython(unittest.TestCase):
    """The Microsoft Store's Python is refused, by its path alone: never run (usable), and step 1
    stops on it before anything is put in place."""
    setUp, tearDown, pin, life = PrivatePython.setUp, PrivatePython.tearDown, PrivatePython.pin, PrivatePython.life

    def test_store_paths_are_known_by_name_and_never_run(self):
        alias = str(self.tmp / "王小明" / "AppData" / "Local" / "Microsoft" / "WindowsApps" / "python.exe")
        Path(alias).parent.mkdir(parents=True)
        Path(alias).write_bytes(b"")
        said = self.life(
            "def ran(*a, **k):\n    raise SystemExit('ran')\n"
            "pl.python_now = ran\n"
            f"print(pl.usable({alias!r}), pl.is_store({STORE_PREFIX + chr(92) + 'python.exe'!r}),"
            " pl.is_store(r'C:\\Users\\x\\appdata\\local\\microsoft\\windowsapps\\python.exe'),"
            " pl.is_store(r'C:\\Python312\\python.exe'), pl.is_store(r'D:\\WindowsAppsBackup\\python.exe'))")
        self.assertEqual(said, "store True True False False")

    def setup_in(self, call):
        prog = ("import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_setup as ps\n"
                f"sys.prefix = {STORE_PREFIX!r}\nprint(json.dumps(ps.{call}))\n")
        r = subprocess.run([sys.executable, "-I", "-B", "-c", prog, str(self.lib)], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.splitlines()[-1])

    def test_step1_and_begin_stop_on_a_store_python(self):
        for call in ("check_step1('claude')", "do_begin('claude')"):
            out = self.setup_in(call)
            self.assertEqual((out["step"], out["state"]), (1, "stuck"), call)
            self.assertIn("Microsoft Store 版的 Python 不能用（開機自動啟動會失效）", out["say"])
            self.assertEqual(out["action"], {"id": "get-python", "label": "下載 Python", "args": []})
            self.assertTrue(out["facts"]["python"]["store"])
        self.assertFalse((self.room / "python.txt").exists())  # nothing was put in place
        self.assertFalse((self.room / "plugins.json").exists())

    def test_an_ordinary_python_is_not_the_store(self):
        out = json.loads(self.life("import plugin_setup as ps, json; print(json.dumps(ps.python_facts()))").splitlines()[-1])
        self.assertFalse(out["store"])


@unittest.skipUnless(os.name == "nt" and (BASE / "python.exe").is_file() and DLLS, "a Windows Python install")
class PointerFirst(unittest.TestCase):
    """THE POINTER CHECK (plugin_life.note_problem) comes before any write: a Python whose path has
    other letters and no short 8.3 form cannot be named in python.txt, so step 1 does not offer
    「開始設定」 with it, and `do begin` and `ensure --create` write nothing for it (no program, no
    install record, no python.txt). Ours, in the same profile, is written inside the shared folder."""
    setUp, tearDown, pin, life = PrivatePython.setUp, PrivatePython.tearDown, PrivatePython.pin, PrivatePython.life
    copy, adopt, setup = PrivatePython.copy, PrivatePython.adopt, PrivatePython.setup

    NO_SHORT = "pl.ascii_path = lambda e: str(e)\n"  # this profile has no ASCII short path

    def run_in(self, side, text):
        prog = ("import sys, json; sys.path.insert(0, sys.argv[1]); import plugin_life as pl, plugin_setup as ps\n"
                + text)
        r = subprocess.run([sys.executable, "-I", "-B", "-c", prog, str(self.tmp / "p" / side / "lib")],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=180)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.splitlines()[-1])

    def as_fallback(self, side, call):
        """call, with this process taken for the owner's Python at a Chinese path with no short form."""
        return self.run_in(side, self.NO_SHORT + f"sys.executable = {str(self.owners)!r}\nprint(json.dumps({call}))\n")

    def room_now(self):
        return {p.relative_to(self.room).as_posix(): p.read_bytes() for p in self.room.rglob("*")
                if p.is_file() and "state" not in p.relative_to(self.room).parts}

    def test_an_unwritable_fallback_writes_nothing_and_the_other_side_keeps_working(self):
        self.owners = embedded(self.tmp / "王小明" / "我的Python")  # runs; no ASCII form here
        said = self.run_in("codex", "print(json.dumps(pl.ensure('codex', create=True, note=True)))")
        self.assertTrue(said[0], said)  # the other side installed, with a working python.txt
        before = self.room_now()
        self.assertIn("python.txt", before)
        self.assertIn("plugins.json", before)
        step = self.as_fallback("claude", "ps.check_step1('claude')")
        self.assertEqual((step["state"], step["action"]["id"]), ("stuck", "get-python"))  # no 「開始設定」
        self.assertIn("英文以外的字，而且這台沒有它的短名稱", step["say"])
        self.assertIn("英文以外", step["facts"]["python"]["note"])
        begin = self.as_fallback("claude", "ps.do_begin('claude')")
        self.assertEqual((begin["state"], begin["action"]["id"]), ("stuck", "get-python"))  # refused before the lock
        self.assertTrue(begin["say"].startswith("Python 的位置有英文以外的字"), begin["say"])
        ok, text = self.as_fallback("claude", "pl.ensure('claude', create=True, note=True)")
        self.assertFalse(ok)
        self.assertIn("沒有它的短名稱", text)
        self.assertEqual(self.room_now(), before)  # no program, no install record, the same pointer
        self.assertEqual(self.run_in("codex", "print(json.dumps([pl.noted_usable(), "
                                              "bool(pl.mine_of(pl.record(), 'codex')), bool(pl.mine_of(pl.record(), 'claude'))]))"),
                         ["", True, False])

    def test_the_rooms_own_python_with_no_short_path_is_named_inside_and_begin_goes_through(self):
        exe = self.copy()
        self.adopt(exe)
        self.owners = exe
        self.assertEqual(self.as_fallback("claude", "ps.python_facts()['note']"), "")
        begin = self.as_fallback("claude", "ps.do_begin('claude')")
        self.assertNotEqual(begin["state"], "stuck", begin["say"])
        self.assertEqual((self.room / "python.txt").read_bytes(), f"python\\{TAG}\\python.exe".encode())
        self.assertIn("claude", json.loads((self.room / "plugins.json").read_text("utf-8"))["sides"])


class Pin(unittest.TestCase):
    def test_one_pin_copied_into_both_plugins(self):
        pin = json.loads((REPO / "plugin" / "python_pin.json").read_text("utf-8"))
        self.assertRegex(pin["version"], r"^3\.14\.\d+$")
        self.assertEqual(pin["url"], f"https://www.python.org/ftp/python/{pin['version']}/python-{pin['version']}-embed-amd64.zip")
        self.assertRegex(pin["sha256"], r"^[0-9a-f]{64}$")
        for side in ("claude", "codex"):
            self.assertEqual((REPO / "plugins" / side / "lib" / "python_pin.json").read_bytes(),
                             (REPO / "plugin" / "python_pin.json").read_bytes())
            bundle = json.loads((REPO / "plugins" / side / "lib" / "bundle.json").read_text("utf-8"))
            self.assertEqual(bundle["python_note"], 2)
        self.assertNotIn(b"\r\n", (REPO / "plugin" / "python_pin.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
