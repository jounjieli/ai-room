#!/usr/bin/env python
"""Life of a Discord AI room plugin on this computer. One copy sits in each plugin's lib folder.

    plugin_life.py run --side claude ai_room.py wait --side claude   from a hook: check, then run
    plugin_life.py ensure --side codex [--create] [--with-manager]   put the programs in place
    plugin_life.py status --side claude [--json]                       what is installed, what is wrong
    plugin_life.py uninstall --side codex [--dry-run] [--json]         take away this side's things
    plugin_life.py keep                                                 KEEP's pass (run by its task)

The plugin's own folder is never written: Codex asks for trust again when a plugin's files change.
The programs are copied to the shared folder (~/.ai-room, or AI_ROOM_HOME) and run from there, as
before the plugins, so the commands they tell the conversations keep working across updates and a
plugin folder is never held open by a running program.

Rules from the plan (plugin_plan.html) this file keeps:
  2  the shared core (ai_room.py, ai_room_check.py) is one copy for both sides. A newer one replaces
     an older one only when the other side's programs, if any, can use it. Never an older one.
  4  each side puts in and takes away only its own programs and state.
  5  one side at a time installs or removes (state/install.lock).
Nothing is installed before setup: without config.json a hook does nothing (setup passes --create).

An updated plugin and the old one run side by side for a while: conversations opened before the
update keep the old plugin until they are opened again. So nothing here ever goes backwards: an
older plugin only runs what is there, and never rewrites the record of a newer one.

The plugins' record is plugins.json, not installed.json: the 1.9.x installer rewrites that one whole.

Exit codes: 0 done (or nothing to do), 1 stopped (it says why), 2 bad use. `run` exits with the code
of the program it ran, and 0 when it may not run one, so a hook never fails loudly before setup.
"""
import sys

sys.dont_write_bytecode = True  # nothing may appear in the plugin's folder, not even __pycache__

import argparse  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import runpy  # noqa: E402
import secrets  # noqa: E402
import shutil  # noqa: E402
import stat  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent  # the plugin's lib folder
PLUGIN = HERE.parent
ROOM = Path(os.environ.get("AI_ROOM_HOME") or Path.home() / ".ai-room")
STATE = ROOM / "state"
RECORD = ROOM / "plugins.json"
LEGACY_RECORD = ROOM / "installed.json"  # written by tools/install.py of 1.9.x
PYTHON_NOTE = ROOM / "python.txt"
ALLOW_NOTE = ROOM / "allow.json"  # each side's own Bot, added at setup; the core adds these to config.json's allow
SIDES_NOTE = ROOM / "sides.json"  # each side's Bot, written by setup; the core reads it under config.json's sides
RELAY_ASK = STATE / "relay-ask.json"  # relay_bots ids to ask the owner about (relay_ask); outlives both sides
TRASH = ROOM / "trash"  # what is moved away instead of deleted (tokens), by date
ROOM_SETUP = STATE / "room-setup.json"  # the first setup's channel, roster thread and notice, for both sides
FORMAT_NOTE = ROOM / "format.json"  # format of the shared files (the core reads it before each write); none = 1
# Where each app keeps its own settings: only looked at to see whether a side installed the old
# way (before the plugins) is still on this computer.
APP_HOME = {
    "claude": Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.environ.get("CLAUDE_HOME") or Path.home() / ".claude"),
    "codex": Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"),
}
CODEX_CONNECTOR = Path.home() / ".codex" / "mcp" / "discord"  # the Codex program's Discord settings and token
STARTUP = (Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
           / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup")
SHORTCUT = {"claude": "AI Room Claude (plugin).lnk", "codex": "AI Room Codex (plugin).lnk"}  # made by setup
PLUGIN_NAME = "discord-ai-room"
GONE_AFTER = 600.0  # a plugin seen gone twice at least this far apart is removed
SIDES = ("claude", "codex")
# The shared core, put in the shared folder once for both sides. plugin_life.py goes there too: the
# always-on programs ask it whether their plugin is still in its app, after the plugin folder is gone.
CORE = ("ai_room.py", "ai_room_check.py", "plugin_life.py")
OWN = {"claude": ("ai_room_manager.py",), "codex": ("ai_room_codex.py", "ai_room_manager.py")}
# Only on the computer that runs the always-on helper, and only for the side that runs it (config.json
# "manage_roles", helper_side): its file and its records are that side's, as its other own files are.
OPTIONAL = {"ai_room_manager.py"}
HELPER = "ai_room_manager.py"
HELPER_NAMES = ("manager.lock", "manager.log", "manager.log.1", "manager.json")  # its lock, log and heartbeat
# What the installer of 1.9.x put in the shared folder for a side, without a record of it.
LEGACY_OWN = {"claude": ("ai_room_manager.py",), "codex": ("ai_room_codex.py", "codex_hook.cmd")}
LEGACY_NEEDS = [0, 1]  # programs of 1.9.x work with the core they came with and with core API 1
CONSTANT = re.compile(r'^(CORE_VERSION|CORE_BUILD|CORE_API|DATA_FORMAT)\s*=\s*("?)([0-9.]+)\2', re.M)
SESSION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
REMOVAL = 27  # what `uninstall` here does: 2 = also the startup shortcut, the removal note, Discord and
# the conversations (none written = 1, the first build); 3 = also checks the look confirmed
# (`--expect`); 4 = every record that decides what is whose read by its shape (THE SHAPES), "cannot
# read now" stops it; 5 = the nested field table and its checker (misfit), and THE ONE SOURCE: a path
# a removal record lists is decided by it only, its App folder and App wait kept in it, a versioned
# App list without its plugins unknown; 6 = THE ONE RECORD: a removal's record is written before
# anything is let go (its round: id, App folder, install and gen, App wait, conversations) and closed
# only by its own round; a folder that holds a path the record decides goes inside-out; 7 = THE STOP
# GATE: a round that stopped (its first record not written, a record unreadable, called off, any
# stop) ends every entry, the background cleaner too, before any side effect; 8 = THE ONE DELETE:
# one function deletes a file, only as the round's first list has it and never while kept; folders
# only by an empty rmdir; an older record's folder fingerprint read as that list; 9 = THE BATCH
# FIRST: the conversations a removal takes off the registry are in its record before; 10 = a round
# written only for its App part (no local part yet) is not "removed before" (removed_before): the
# act decides the side's files as its look did; 11 = THE LAST TIDY: once the last side's removal is
# completely done, the empty shared locks, the removal notes and the emptied registry go; 12 = THE LAST
# SIDE'S PYTHON: the last side's round lists the copies of our own Python its creation records still
# name and nothing that stays starts (their files through THE ONE DELETE, python/ once empty), their
# later tries from THE STAND-IN, their notes in THE LAST TIDY; and a lock of this side's always-on
# programs one of them holds waits (in use) and goes once it has ended, never kept unread; 13 = THE
# LAST TIDY also takes the always-on programs' logs (LOGS) once none of them runs, and a collector
# whose side was removed makes neither state/ nor its log again (the core's collector_log); 14 = THE APP
# CONFIRM: a round's App part ends only by reading the App's own list back (app_snapshot: read for
# certain, without the plugin; "cannot read" never), in the install lock, for that round only and while
# its side is not set up again (app_wait_done); THE FINISH (the panel's background step, from THE
# STAND-IN) takes the plugin out with the App's command line (the desktop app's own when none is on
# PATH), or waits for the owner to, confirms both sides' App parts for a bounded time and tidies; the
# next run of ours (a hook, status, the panel's out-check, setup) confirms too (confirm_apps); THE LAST
# TIDY takes every state file of ours it recognises (TIDY_KINDS), each through THE ONE DELETE; and a
# stand-in removes itself once its program has ended (leave_stand_in, sweep_stand_ins); 15 = NO
# WINDOW: what a removal starts in the background has a console with no window (APART, never
# DETACHED_PROCESS), and every console program it runs passes NO_WINDOW; 16 = THE HELPER ON EITHER SIDE
# (D2): the always-on helper's file, lock, log, heartbeat and slash commands are the side's that runs it
# (config.json "manage_roles": helper_side; Claude's when none does, as before), its commands taken by
# the ids that side's Bot wrote down (commands-<side>.json), the name-tag roles only by the Bot of the
# side that keeps them; a file another side's record lists is never taken here; the Claude side takes
# the older helper's commands by name only while no other side runs the helper. With it (build 67's
# review): hook.cmd's python-missing note behind the same gate as hook-seen (only while its side is
# set up), and the removal's last part lists what stayed in state/ instead of saying the whole
# folder may be deleted; 17 = THE LAST TIDY takes the helper's move lock too (helper-move.lock), and
# the helper's file alone is no sign of a 1.9.x Claude side (legacy_signs); 18 = THE LAST TIDY takes
# what the core has written since build 77 too: the roster view (roster-view.json), the app sessions'
# notes (claude-host/, each only with the fields the core writes) and an inbox a followed
# registration set aside (inbox/<id>.jsonl.<process>-<time>-<n>.taking); and removing
# one side never lists the helper's file, log or lock while the other side still needs them (its install record
# lists the file, or it is a 1.9.x install): they stay, reported as the other side's (for_other); 19 = a
# 1.9.x install keeps them only when its own programs include the helper (LEGACY_OWN: Claude's; a 1.9.x
# Codex side never had it, so the Claude plugin's helper goes with the Claude plugin); 20 = KEEP: the
# task that starts the always-on programs again (keep_removal): while the other side stays enrolled only
# this side leaves its ledger; the last side deletes it only while it is ours, says it deleted only once a
# look finds it gone, and keeps one the owner switched off or changed, or one it cannot tell about; THE
# LAST TIDY takes KEEP's state files and locks too; 21 = THE NOTICE BEFORE: the background cleaner (a
# plugin that left its App) says so to the owner in the room's main channel before it takes anything,
# once its round can no longer be called off and never earlier; a notice that cannot be sent never
# holds the removal back (the report's `notice` says why); a removal by hand says nothing. And the
# task is asked through Windows' own schtasks.exe, by its place (windows_tool); 22 = the report's
# `notice` also says how many owners were @-ed (a line posted that rang nobody's phone is told
# apart); 23 = THE ROSTER NOTE, ITS OWN ONLY: the roster note written down for the side is deleted
# only once Discord shows that message, in the roster thread, by this side's Bot (side_bot), under
# this computer's and side's header (roster_note_ours); another's, or one that cannot be checked,
# stays and is reported for the owner; 24 = clearing the old way's sign-in shortcut (legacy) first
# makes the plugin's own (own_shortcut): without one the old one stays and is reported; 25 = and one
# of our own counts only while what it starts is there (own_starts), the very one setup's program just
# passed, with no removal, update, start or move of the helper under way (do shortcut); 26 = and the
# old one is judged again, the very file listed, right before it is moved; 27 = before each try at
# moving it, as the old hooks' start file is (retry's rule). RAISE IT
# whenever the removal gains or changes a safety check: tools/build_plugins.py keeps a fingerprint
# of all the code a removal reaches (from its entry points, REMOVAL_CODE there) next to this number
# (tools/builds.json) and will not build while that code changed and this did not.
# `--both` hands the other side's removal to its own program only when that one's REMOVAL is at least
# this one's; an older side is removed here, by this program's own step (other_side_removal).
LOCK_WAIT = 30.0  # setup and removal
HOOK_LOCK_WAIT = 2.0  # a hook must not hang on the other side's install: it runs what is there
# NO WINDOW (Windows): no program of ours ever shows a window it did not mean to. CREATE_NO_WINDOW
# gives a console program a console of its own with no window, and every console program it starts
# shares that console: no window anywhere down the line. Never DETACHED_PROCESS for one: Windows
# ignores CREATE_NO_WINDOW beside it, the program has no console at all, and each console program it
# starts then (the deleter's ping, the apps' command lines) gets a new console of its own, which
# shows (Windows Terminal draws it). A program started from pythonw.exe has no console to share, so
# every program we run and wait for passes NO_WINDOW too; one we start in the background, APART.
NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
APART = (NO_WINDOW | 0x00000200) if os.name == "nt" else 0  # and a new group: the caller's Ctrl+C never reaches it


# ---------------------------------------------------------------- small helpers

def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_json(path, default):
    try:
        data = json.loads(Path(path).read_text("utf-8-sig"))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


# THE RULE for the records that decide what is whose (B1F10): three answers, never two. A record is
# found; absent (the file is not there, read for certain); or cannot be read now (any other OSError:
# held, refused; or content that does not parse, or is not a record): RecordUnreadable. Only "absent"
# may mean "no record", and so lead to the 1.9.x branch. "Cannot read now" stops a removal before it
# touches Discord, files or settings (「紀錄暫時讀不到，什麼都沒動，稍後再試」); the background tries take
# it as "try again", never as gone. These records are read only through read_record: the install
# record (plugins.json, record(strict=True)), the removal records (removal_record, pending_is) and the
# shortcut note (shortcut_entries(strict=True)), wherever a removal, `later`, `cleanup` or the panel's
# removal look and confirm read them. read_json(path, default) stays for reads that decide nothing.

class RecordUnreadable(OSError):
    """A record that decides what is whose cannot be read just now. .path names it."""

    def __init__(self, path, why):
        super().__init__(f"{path}（{why}）")
        self.path = str(path)


def read_record(path, shape=None):
    """A record that decides ownership or deletion: its dict; None when the file is absent (for
    certain); RecordUnreadable when it cannot be read now (see THE RULE above). `shape(data)` (one of
    THE SHAPES below) names what does not fit its written definition; that cannot be read now too."""
    try:
        text = Path(path).read_text("utf-8-sig")
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as exc:
        raise RecordUnreadable(path, f"{type(exc).__name__} {getattr(exc, 'winerror', None) or exc.errno}") from None
    try:
        data = json.loads(text)
    except ValueError:
        raise RecordUnreadable(path, "not whole JSON") from None
    if not isinstance(data, dict):
        raise RecordUnreadable(path, "not a record")
    why = shape(data) if shape else ""
    if why:
        raise RecordUnreadable(path, f"not a record: {why}")
    return data


# THE SHAPES (B1F11, B1F12): each record that decides what is whose is written down once, here, as a
# nested field table, and one checker (misfit) walks it. A field may be missing (older builds wrote
# fewer: that reads as before); a field that is there fits its spec at every depth; fields this
# build does not know are left alone (a newer build may add some). Anything else makes the whole
# record "cannot be read now", never "absent". A spec is:
#   "text", "int" (never a JSON true/false), "bool" or "null";
#   [spec, spec, ...]: any one of them;
#   {field: spec}: a dict whose known fields fit their specs;
#   ("list", spec): a list of spec; ("map", spec): a dict of text to spec;
#   ("range",): two ints [lo, hi] with lo <= hi; ("one of", value, ...): one of those values.
#   install record, state/../plugins.json (record(strict=True)): INSTALL_SPEC; 2.0.0/2.0.1 wrote no
#     build, gen, install_id, app_home, installed or manager.
#   removal record, state/plugin-pending-<side>.json (removal_record, pending_is): removal_spec(side);
#     side and id always written; the first ones (265c8a0) had no kept; before B1F13 none had app_home
#     or app_wait; before B1F14 none had sessions or stage (read as no stage: no local steps under way).
#   shortcut note, state/startup-<side>.json (shortcut_entries(strict=True)): SHORTCUT_SPEC. An entry
#     that is well-typed but not setup's (_expectation) still reads as no shortcut.
#   the App's install list, <claude home>/plugins/installed_plugins.json (app_snapshot): APP_LIST_SPEC,
#     by its version: version 2 entries are lists of dicts, version 1 entries dicts, no version
#     either; the oldest layout put the ids at the top: {id: entry}. A list with a version names its
#     plugins (`plugins`, {} when none): one without it is not of its shape, never "no plugins".

TEXT_OR_NULL, INT_OR_NULL, BOOL_OR_NULL = ["text", "null"], ["int", "null"], ["bool", "null"]
RANGE_SPEC = ("range",)
FILES_SPEC = ("map", "text")
EXPECT_SPEC = ["text", ("list", "text"), "null", ("map", "text")]  # a waiting file's SHA(s); a folder's (normal)
LISTED_SPEC = ["text", ("list", "text"), "null"]  # THE FIRST LIST: a file's SHA(s), None when it could not be read
SIDE_SPEC = {"version": TEXT_OR_NULL, "build": ["int", "text", "null"], "root": TEXT_OR_NULL,
             "needs_core_api": [RANGE_SPEC, "null"], "files": FILES_SPEC, "when": TEXT_OR_NULL,
             "installed": [{"version": TEXT_OR_NULL, "build": ["int", "text", "null"], "needs": [RANGE_SPEC, "null"]}, "null"],
             "app_home": TEXT_OR_NULL, "gen": INT_OR_NULL, "install_id": TEXT_OR_NULL,
             "manager": BOOL_OR_NULL, "blocked": BOOL_OR_NULL}
CORE_SPEC = {"version": TEXT_OR_NULL, "build": ["int", "text", "null"], "api": INT_OR_NULL, "format": INT_OR_NULL,
             "by": TEXT_OR_NULL, "when": TEXT_OR_NULL, "files": FILES_SPEC}
INSTALL_SPEC = {"sides": ("map", SIDE_SPEC), "core": [CORE_SPEC, "null"], "core_held": TEXT_OR_NULL}
REMOVAL_SPEC = {"id": "text", "install": TEXT_OR_NULL, "gen": INT_OR_NULL, "when": TEXT_OR_NULL,
                "in_use": ("list", "text"), "in_use_sha": ("map", EXPECT_SPEC),
                "kept": ("map", ("one of", "changed", "unreadable")),
                "app_home": TEXT_OR_NULL, "app_wait": ("list", "text"), "sessions": ("list", "text"),
                "stage": ["null", ("one of", "local", "app")],
                "files": ("map", LISTED_SPEC), "folders": ("list", "text")}
LINK_SPEC = {"path": "text", "target": "text", "args": "text", "lnk": "text", "when": TEXT_OR_NULL}
SHORTCUT_SPEC = {**LINK_SPEC, "intent": [{**LINK_SPEC, "id": "text", "was": TEXT_OR_NULL}, "null"], "past": ("list", "text")}
# The entry fields decide nothing here (only the ids do): null is let through, so an App that writes
# null in one never blocks a removal; any other type still reads as "cannot be read now".
APP_ENTRY_SPEC = {"scope": TEXT_OR_NULL, "installPath": TEXT_OR_NULL, "version": TEXT_OR_NULL,
                  "installedAt": TEXT_OR_NULL, "lastUpdated": TEXT_OR_NULL, "gitCommitSha": TEXT_OR_NULL,
                  "projectPath": TEXT_OR_NULL, "isLocal": BOOL_OR_NULL}
APP_LIST_SPEC = {None: ("map", [APP_ENTRY_SPEC, ("list", APP_ENTRY_SPEC)]), 1: ("map", APP_ENTRY_SPEC), 2: ("map", ("list", APP_ENTRY_SPEC))}
LEAVES = {"text": lambda v: isinstance(v, str), "int": lambda v: isinstance(v, int) and not isinstance(v, bool),
          "bool": lambda v: isinstance(v, bool), "null": lambda v: v is None}


def misfit(value, spec, where="."):
    """Where `value` does not fit `spec` (THE SHAPES), as text; "" when it fits."""
    if isinstance(spec, str):
        return "" if LEAVES[spec](value) else where
    if isinstance(spec, list):
        return "" if any(not misfit(value, s, where) for s in spec) else where
    if isinstance(spec, dict):
        if not isinstance(value, dict):
            return where
        return next((w for key, s in spec.items() if key in value
                     for w in [misfit(value[key], s, f"{where.rstrip('.')}.{key}")] if w), "")
    kind = spec[0]
    if kind == "range":
        ok = isinstance(value, list) and len(value) == 2 and all(LEAVES["int"](v) for v in value) \
            and value[0] <= value[1]
        return "" if ok else where
    if kind == "one of":
        return "" if any(type(value) is type(v) and value == v for v in spec[1:]) else where
    items = value if kind == "list" and isinstance(value, list) else \
        value if kind == "map" and isinstance(value, dict) and all(isinstance(k, str) for k in value) else None
    if items is None:
        return where
    pairs = enumerate(items) if kind == "list" else items.items()
    return next((w for k, v in pairs for w in [misfit(v, spec[1], f"{where.rstrip('.')}.{k}")] if w), "")


def install_shape(data):
    return misfit(data, INSTALL_SPEC)


def removal_spec(side):
    return {**REMOVAL_SPEC, "side": ("one of", side)}


def removal_shape(side):
    def check(data):
        return "side" if "side" not in data else "id" if "id" not in data else misfit(data, removal_spec(side))
    return check


def shortcut_shape(data):
    return misfit(data, SHORTCUT_SPEC)


def app_list_shape(data):
    version = data.get("version")
    if "version" in data and misfit(version, ("one of", 1, 2)):
        return ".version"
    if "version" in data and "plugins" not in data:
        return ".plugins"  # a field missing is not "nothing there"
    plugins = data["plugins"] if "plugins" in data else {k: v for k, v in data.items() if k != "version"}
    return misfit(plugins, APP_LIST_SPEC[version], ".plugins")


def _mark(seen):
    return hashlib.sha256(json.dumps(seen, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


def _codex_found(cache):
    """{plugin.json path: mtime} of this plugin in Codex's cache folder, listed completely with
    os.scandir; None when any part cannot be listed or looked at (never taken as "absent")."""
    found = {}
    try:
        with os.scandir(cache) as markets:
            names = [e.name for e in markets]
        for market in names:
            try:
                with os.scandir(os.path.join(cache, market, PLUGIN_NAME)) as vers:
                    versions = [e.name for e in vers]
            except (FileNotFoundError, NotADirectoryError):
                continue  # this marketplace has no folder of this plugin, for certain
            for ver in versions:
                path = os.path.join(cache, market, PLUGIN_NAME, ver, ".codex-plugin", "plugin.json")
                try:
                    found[path] = os.stat(path).st_mtime_ns
                except (FileNotFoundError, NotADirectoryError):
                    continue
    except OSError:
        return None
    return found


def app_snapshot(side, home):
    """THE one reader of a side's App plugin list: {"state", "ids", "mark"}. state "listed" (read
    for certain: the ids may be none), "absent" (no list, for certain) or "unknown" (cannot be read
    now, or not of its shape). ids: this plugin's "name@marketplace" ids. mark: a few letters that
    change when the plugin is installed again; None when unknown, and None never matches a mark.
    Claude: <home>/plugins/installed_plugins.json. Codex: <home>/plugins/cache, listed completely."""
    home = Path(home)
    if side == "claude":
        try:
            data = read_record(home / "plugins" / "installed_plugins.json", app_list_shape)
        except RecordUnreadable:
            return {"state": "unknown", "ids": [], "mark": None}
        plugins = (data or {}).get("plugins") if isinstance((data or {}).get("plugins"), dict) else (data or {})
        seen = {k: v for k, v in plugins.items() if k != "version" and str(k).split("@")[0] == PLUGIN_NAME}
        return {"state": "absent" if data is None else "listed", "ids": sorted(seen), "mark": _mark(seen)}
    cache = home / "plugins" / "cache"
    state = path_state(cache)
    if state == "unsure":
        return {"state": "unknown", "ids": [], "mark": None}
    found = _codex_found(cache) if state == "there" else {}
    if found is None:
        return {"state": "unknown", "ids": [], "mark": None}
    ids = sorted({f"{PLUGIN_NAME}@{Path(p).parents[3].name}" for p in found})
    return {"state": "listed" if state == "there" else "absent", "ids": ids, "mark": _mark(found)}


def app_list(home):
    """Claude's install list (THE SHAPES): (state, this plugin's ids), from app_snapshot. Only
    "listed" with no ids, or "absent", may mean the plugin is out."""
    snap = app_snapshot("claude", home)
    return snap["state"], snap["ids"]


def path_state(path):
    """Whether something is at `path`, three ways: "there"; "absent" (not found, for certain); "unsure"
    (lstat fails otherwise: refused, I/O). os.path.lexists and Path.exists take "unsure" as absent:
    they never decide a delete, the closing of a removal record's entry, or the 1.9.x branch."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return "absent"
    except OSError:
        return "unsure"
    return "there"


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    try:
        retry(lambda: os.replace(tmp, path))
    except OSError:
        try:
            tmp.unlink()  # this same run just made it
        except OSError:
            pass
        raise


class CheckFailed(Exception):
    """retry's check said no on a try: the act was not done. .why is the check's word."""

    def __init__(self, why):
        super().__init__(why)
        self.why = why


def retry(action, tries=5, check=None):
    """Windows refuses to replace or remove a file another program has open just then (an
    antivirus scan, another hook reading it): try again a few times before giving up.
    THE RULE: retry repeats the act only; when the act's safety depends on a check, pass check and
    act together (check: "" when the act may go on, else a word). Each try runs the check right
    before the act, never one check for all tries: a file let go after 0.3 s may find what was
    checked changed meanwhile. A check that fails stops the tries: CheckFailed, the act not done."""
    for n in range(tries):
        try:
            why = check() if check else ""
            if why:
                raise CheckFailed(why)
            return action()
        except PermissionError:
            if n == tries - 1:
                raise
            time.sleep(0.3)


def version_tuple(text):
    return tuple(int(n) for n in re.findall(r"\d+", str(text or ""))[:4]) or (0,)


def build_of(info):
    """The build number tools/build_plugins.py gave a plugin or a core (in its bundle.json, its
    record, or its CORE_BUILD); 0 when it has none (built before the numbers)."""
    try:
        return max(0, int((info or {}).get("build") or 0))
    except (TypeError, ValueError):
        return 0


def release(info):
    """(version, build) of a plugin, a core or a record of one, to compare: the build counts only
    between equal versions. The 2.0.1 programs compare versions only, so a new build alone never
    makes them swap anything; the file hashes still tell whether the content is the same."""
    return version_tuple((info or {}).get("version")), build_of(info)


def release_name(info):
    """A version as the owner reads it: 2.0.2 (建置 3)."""
    b = build_of(info)
    return f"{(info or {}).get('version') or '?'}" + (f"（建置 {b}）" if b else "")


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def other(side):
    return "codex" if side == "claude" else "claude"


def _lock_file(f):
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


class FileLock:
    """A lock file under state/, the way the core locks (one byte, not blocking). Waits `wait` s."""

    def __init__(self, name, wait, busy):
        self.path, self.wait, self.busy, self.f = STATE / name, wait, busy, None

    def __enter__(self):
        STATE.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.wait
        while True:
            f = open(self.path, "a+")
            try:
                _lock_file(f)
                self.f = f
                return self
            except OSError:
                f.close()
                if time.monotonic() >= deadline:
                    raise TimeoutError(self.busy)
                time.sleep(0.2)

    def __exit__(self, *exc):
        if self.f is not None:
            self.f.close()


def install_lock(wait=LOCK_WAIT):
    return FileLock("install.lock", wait, f"另一邊正在安裝或移除，等了 {wait:g} 秒還沒好，請稍後再試。")


# ---------------------------------------------------------------- what is where

def bundle_or_none():
    """The bundle when this copy runs from a plugin; None for the copy in the shared folder."""
    data = read_json(HERE / "bundle.json", {})
    return data if data.get("side") in SIDES and isinstance(data.get("core"), dict) else None


def bundle():
    """lib/bundle.json, written by tools/build_plugins.py."""
    data = read_json(HERE / "bundle.json", {})
    if data.get("side") not in SIDES or not isinstance(data.get("core"), dict):
        raise SystemExit("外掛的 lib/bundle.json 壞了或不見了，重新安裝這個外掛。")
    return data


def core_info(folder):
    """{version, api, format, files{name: sha}} of the core in a folder, or None when it is not there.
    Read as text: a core older than the plugins has none of the three constants (API 0)."""
    path = folder / "ai_room.py"
    if not path.is_file():
        return None
    try:
        head = path.read_text("utf-8", errors="replace")[:20000]
    except OSError:
        return None
    found = {name: value for name, _, value in CONSTANT.findall(head)}
    files = {name: sha(folder / name) for name in CORE if (folder / name).is_file()}
    return {"version": found.get("CORE_VERSION", "0"), "build": int(found.get("CORE_BUILD", 0)),
            "api": int(found.get("CORE_API", 0)), "format": int(found.get("DATA_FORMAT", 0)), "files": files}


def record(strict=False):
    """The install record (plugins.json). `strict`, for what decides what is whose (a removal and its
    later tries): one that cannot be read now raises RecordUnreadable instead of reading as none."""
    if strict:
        data = read_record(RECORD, install_shape) or {}
    else:
        data = read_json(RECORD, {})
    if not isinstance(data.get("sides"), dict):
        data["sides"] = {}
    return data


def mine_of(rec, side):
    s = rec["sides"].get(side)
    return s if isinstance(s, dict) else {}


def side_info(rec, side, strict=False):
    """What is known about one side on this computer: None when it is not here. A side the 1.9.x
    installer (or a person, by hand) put here has no plugin record; it counts as able to use
    LEGACY_NEEDS. `needs` is what the newest plugin of the side can use: the other side looks at it
    before swapping the core. A side's state is read from its records in this order (side_state): its
    install record; else its removal record (removed, cleanup pending: not here, never the old way);
    else the 1.9.x installer's signs. A removal record that cannot be read now: `strict` (a removal)
    raises RecordUnreadable; else the side is taken as not here, never as the old way."""
    s = mine_of(rec, side)
    if s:
        return {"via": "plugin", "needs": list(s.get("needs_core_api") or LEGACY_NEEDS),
                "version": s.get("version"), "root": s.get("root"), "blocked": bool(s.get("blocked"))}
    try:
        gone = removal_record(side)
    except RecordUnreadable:
        if strict:
            raise
        return None  # removed, or cannot tell now: never the old way's on that
    if gone:
        return None  # it left: what its removal left behind is its removal record's, not the old way's
    why = legacy_signs(side)
    if why:
        legacy = read_json(LEGACY_RECORD, {}).get("sides")
        legacy = legacy.get(side) if isinstance(legacy, dict) else None
        return {"via": "legacy", "needs": list(LEGACY_NEEDS), "signs": why,
                "version": legacy.get("version") if isinstance(legacy, dict) else None, "root": None}
    return None


def side_state(rec, side):
    """"installed" (its install record), "removed" (no install record; its removal record says it was
    removed before: removed_before), "legacy" (neither, and the 1.9.x installer's signs), or None."""
    if mine_of(rec, side):
        return "installed"
    try:
        if removed_before(removal_record(side, live=False)):
            return "removed"
    except RecordUnreadable:
        return "removed"  # cannot tell now: never the old way's on that
    return "legacy" if legacy_signs(side) else None


def _mentions(path, needle):
    try:
        return needle in Path(path).read_text("utf-8-sig", errors="replace")
    except OSError:
        return False


def legacy_signs(side):
    """Signs that a side installed before the plugins (by tools/install.py or by hand) is still on
    this computer: its programs in the shared folder, its record, its skill, its hooks in the app's
    own settings, its conversations on the shared registry. Any one is enough to keep the core."""
    signs = []
    legacy = read_json(LEGACY_RECORD, {}).get("sides")
    if isinstance(legacy, dict) and isinstance(legacy.get(side), dict):
        signs.append("installed.json")
    signs += [name for name in LEGACY_OWN[side] if (ROOM / name).is_file()
              and not (name == HELPER and helper_by_plugin())]
    home = APP_HOME[side]
    if (home / "skills" / "discord-ai-room" / "SKILL.md").is_file():
        signs.append(f"{side} skill")
    settings = home / ("settings.json" if side == "claude" else "hooks.json")
    if _mentions(settings, "ai_room"):
        signs.append(str(settings))
    sessions = read_json(ROOM / "registry.json", {}).get("sessions")
    if isinstance(sessions, list) and any(isinstance(s, dict) and s.get("side") == side for s in sessions):
        signs.append("registry.json")
    return signs


def helper_by_plugin():
    """The helper's file in the shared folder was put there by a plugin side (B5): a side's install
    record lists it, or a side's removal record lists it among its files. Either side's plugin may run
    the helper (D2), so its file alone is no sign of a 1.9.x Claude side; that side's own records,
    skill, hooks and conversations still are. A removal record that cannot be read now: cannot tell,
    so the file stays a sign (the shared programs are kept, as before)."""
    if helper_owner(record()):
        return True
    path = str(ROOM / HELPER)
    try:
        return any(path in (removal_record(s, live=False).get("files") or {}) for s in SIDES)
    except RecordUnreadable:
        return False


def shared_format():
    if not FORMAT_NOTE.exists():
        return 1
    try:
        return int(read_json(FORMAT_NOTE, {})["format"])
    except (KeyError, TypeError, ValueError):
        return 999  # there but unreadable: not a format any core here knows


def can_use(needs, api):
    return int(needs[0]) <= int(api) <= int(needs[1])


def problem_path(side):
    return STATE / f"plugin-{side}.json"


def say_problem(side, text):
    write_json(problem_path(side), {"when": now(), "text": text})


def clear_problem(side):
    try:
        problem_path(side).unlink()
    except OSError:
        pass


def helper_side():
    """The side that runs the always-on helper on this computer, as config.json says ("manage_roles":
    "claude" or "codex"), or None (off, or the file cannot be read)."""
    cfg = read_json(ROOM / "config.json", {})
    side = cfg.get("manage_roles") if isinstance(cfg, dict) else None
    return side if side in SIDES else None


def helper_owner(rec):
    """The side whose install record lists the helper's file now, or None."""
    return next((s for s in SIDES if HELPER in (mine_of(rec, s).get("files") or {})), None)


def listed_by_other(rec, side, name):
    """Another side's install record lists this file as its own (the helper, moved there)."""
    return any(name in (mine_of(rec, s).get("files") or {}) for s in SIDES if s != side)


def wanted_own(side, b, rec, with_manager):
    """This side's own program files that belong in the shared folder."""
    out = []
    for name in OWN[side]:
        if name not in b.get("files", {}):
            continue
        if name in OPTIONAL:
            mine = mine_of(rec, side)
            if with_manager is not None:  # setup's choice: the helper turned on, moved here, or away
                keep = with_manager
            elif listed_by_other(rec, side, name) and helper_side() != side:
                keep = False  # moved to the other side: its copy is the one in use, never put back here
            else:  # as recorded; before any record only the old way's Claude side had it
                keep = bool(mine.get("manager")) if mine else (side == "claude" and (ROOM / name).is_file())
            if not keep:
                continue
        out.append(name)
    return out


def write_python_note(python=None, side=None, zips=()):
    """Where the hooks find Python: python.txt, one line, ASCII only. The hook launcher is a .cmd,
    and cmd reads a file in the console's code page, so a path with other letters (a Chinese user
    name) is written as its short 8.3 form. A copy of our own Python (python/<tag>/) whose path has
    no ASCII form is written inside the shared folder, python\\<tag>\\python.exe: hook.cmd puts the
    shared folder (from the environment, any letters) in front. Hooks of before that form cannot
    read it, so while the other side's plugin is one of those, a working python.txt stays.
    Steps 2 to 4 of THE ORDER (below): checked as it is now, switched, then the ZIPs in zips."""
    exe = note_exe(python)
    standing = copy_standing(exe)
    if standing == "unfinished":
        raise SystemExit(UNFINISHED)
    why = usable(exe)  # as it is now: a marker or an earlier check never stands in
    if why:
        pend_note(str(exe), side, zips, why)
        raise SystemExit(broken_text(exe, why) + "沒有寫成掛勾要用的 Python；掛勾照常用原本的。")
    if standing == "kept":  # python.txt names this very copy already: the line stays as it is
        finish_switch(side, zips)  # nothing to switch: what is left after it, when anything
        return PYTHON_NOTE.read_text("ascii", errors="replace").strip()
    problem = note_problem(exe)
    if problem:
        raise SystemExit(problem)
    text = ascii_path(exe)
    if not text.isascii():
        inside = note_inside(exe)
        kept = noted_python()
        if not reads_inside_note(side) and kept is not None and not usable(kept):
            return PYTHON_NOTE.read_text("ascii", errors="replace").strip()
        text = inside
    switch_note(text, side, zips)
    return text


def note_problem(python=None):
    """THE POINTER CHECK, the one place it lives: "" when python.txt can name this Python in a form
    both sides' hooks read (hook.cmd reads python.txt in the console's code page: ASCII only), else
    why, in plain words. Passes: the copy python.txt already names, a path that is ASCII as it is or
    by its short 8.3 form, a finished copy of ours (python\\<tag>\\python.exe inside the shared
    folder). Everyone who is about to write anything for a Python asks this first: step 1 before it
    offers 「開始設定」, `do begin`, and ensure's note before any program or the install record is
    put in place; write_python_note asks it again right before python.txt."""
    exe = note_exe(python)
    if copy_standing(exe) == "kept":
        return ""
    text = ascii_path(exe)
    if text.isascii() or note_inside(exe) is not None:
        return ""
    return (f"Python 的位置有英文以外的字，而且這台沒有它的短名稱：{text}。"
            "請把 Python 裝在只有英文的路徑（例如 C:\\Python312），或讓設定面板下載討論室自己的 Python。")


# THE ORDER of an install or a switch of the hooks' Python. Both sides' hooks read python.txt at
# any moment, so it changes last, in one step, to an environment that is whole:
#   1. everything new is made ready while python.txt still names the old, working Python, and
#      nothing that one uses is taken away: the copy finished (its marker written), the shared
#      programs and the install record in place (they run on the old Python too);
#   2. the new Python is checked as it is now, right before (write_python_note: usable);
#   3. python.txt is replaced in one atomic step (switch_note); each try of that replace (python.txt
#      held open: tried again after 0.3 s) checks first what the new line launches, as it is now;
#   4. only after that the download's ZIP is removed.
# A stop before 3 leaves the old pointer on the old, working Python; a stop after 3 the new one,
# finished. Blocked at 3 (another program has python.txt open), or the check at 2 or at a try of
# 3 failing: the temp pointer is removed, NOTE_PENDING writes down what is left (the switch, and
# the ZIPs to remove after it), and the answer says it waits or what failed; a rerun does only
# that (1 finds its work done).
NOTE_PENDING = STATE / "python-switch.json"
NOTE_BUSY = ("python.txt 被占用（有程式開著它），釋放後再按一次。其他都準備好了；"
             "掛勾在切換前照常用原本的 Python。")


class NoteBusy(OSError):
    """python.txt could not be replaced: another program holds it open. Nothing was switched.
    used: the copy adopt_private chose under the install lock, the one the switch waits for (None
    when raised elsewhere: nothing stands in for it)."""
    used = None


def switch_note(text, side=None, zips=()):
    """Step 3 of THE ORDER: python.txt becomes text in one replace; then step 4, the ZIPs (of
    finished copies) named in zips or left by an earlier blocked switch. Blocked: NoteBusy, with no
    temp pointer left and NOTE_PENDING written down. Each try checks first what text will launch
    (noted_python, as hook.cmd reads it), as it is now (usable, with the conditions of its kind:
    the current pin's copy, an older finished copy, the owner's own Python): a try made after
    python.txt was let go checks again. Failed: SystemExit saying why, the old pointer, the
    pending record and the ZIPs stay, no temp pointer is left."""
    ROOM.mkdir(parents=True, exist_ok=True)
    zips = sorted({*zips, *(switch_pending().get("zips") or [])})
    target = noted_python(text)
    tmp = PYTHON_NOTE.with_name(f"python.txt.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(text.encode("ascii"))
        # one step: a hook reads the old line or the new one; the check goes with it, each try
        retry(lambda: os.replace(tmp, PYTHON_NOTE), check=lambda: "missing" if target is None else usable(target))
    except CheckFailed as exc:
        drop_file(tmp)
        pend_note(text, side, zips, exc.why)
        raise SystemExit(broken_text(target or text, exc.why) + "沒有寫成掛勾要用的 Python；掛勾照常用原本的。")
    except OSError as exc:
        drop_file(tmp)
        pend_note(text, side, zips, "busy")
        raise NoteBusy(NOTE_BUSY) from exc
    finish_switch(side, zips)


def finish_switch(side=None, zips=()):
    """Step 4 of THE ORDER, after the switch only (the copy is in use now): the ZIPs of finished
    copies, those given and those an earlier blocked switch left; then nothing is pending."""
    for tag in sorted({*zips, *(switch_pending().get("zips") or [])}):
        zip_ = PRIVATE / tag / "python.zip.part"
        if verified(tag, python_pin()) and zip_.is_file():
            try:  # the check again on each try: a ZIP is only taken from a finished copy
                retry(zip_.unlink, check=lambda: "" if verified(tag, python_pin()) else "unfinished")
            except CheckFailed:
                continue
            except OSError:
                pend_note(None, side, [tag], "zip")  # still there: the next switch removes it
                return
    drop_file(NOTE_PENDING)
    drop_file(PYTHON_MISSING)  # python.txt names a Python checked just now: the hooks' note is old


def pend_note(text, side, zips, why):
    """Write down what THE ORDER has left: the switch to text (None: done) and the ZIPs after it."""
    try:
        write_json(NOTE_PENDING, {"to": text, "zips": sorted(set(zips)), "why": why, "by": side, "at": now(),
                                  "left": (["switch"] if text else []) + (["zip"] if zips else [])})
    except OSError:
        pass  # the answer says it waits; the rerun finds the same work


def switch_pending():
    """What NOTE_PENDING says is left of a switch ({} when nothing)."""
    data = read_json(NOTE_PENDING, {})
    return data if isinstance(data, dict) and data.get("left") else {}


def drop_file(path):
    try:
        if path.exists():
            retry(path.unlink)
    except OSError:
        pass


UNFINISHED = ("這份討論室自己的 Python 還沒下載、檢查完，不寫成掛勾要用的 Python。"
              "請在設定面板按「下載 Python」或「再試一次」。")


def note_exe(python=None):
    """The python.exe python.txt would name for this Python (pythonw.exe's python.exe beside it)."""
    exe = Path(python or sys.executable)
    if same_text(exe.name, "pythonw.exe") and exe.with_name("python.exe").is_file():
        exe = exe.with_name("python.exe")
    return exe


def copy_standing(exe):
    """What exe is to python.txt, the one gate both ways of writing it pass (setup's 「開始設定」 and
    `ensure --create`, and adopt_private): "other" (not under python/: the owner's own Python),
    "verified" (python/<tag>/python.exe and verified() passes), "kept" (the copy python.txt already
    names, finished under an earlier pin: during an update the side that runs it keeps it) or
    "unfinished" (anything else under python/: a fresh unpack, a marker of another download)."""
    tag = private_tag_of(exe)
    if tag is None:
        return "other"
    if tag and same_text(Path(exe).name, "python.exe") and verified(tag, python_pin()):
        return "verified"
    if tag and noted_copy() == tag and private_mark(PRIVATE / tag) is not None:
        return "kept"
    return "unfinished"


def private_tag_of(exe):
    """The <tag> when exe lies anywhere below python/ (by name or on disk), "" when it is not
    python/<tag>/python.exe itself; None when it is not under python/."""
    exe = Path(exe)
    for below, folder in zip((exe, *exe.parents), exe.parents):
        if same_place(folder, PRIVATE):
            name = below.name if PRIVATE_TAG.match(below.name) else long_name(below)  # python.txt's 8.3 form
            return name if below == exe.parent and PRIVATE_TAG.match(name) else ""
    return None


def long_name(path):
    """The folder's own name on disk (a short 8.3 name read as the long one); "" when unreadable."""
    try:
        return Path(os.path.realpath(path)).name if os.path.isdir(path) else ""
    except (OSError, ValueError):
        return ""


def ascii_path(exe):
    """The path as it is, or its short 8.3 form when it has other letters and the disk keeps one."""
    text = str(exe)
    if not text.isascii() and os.name == "nt":
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetShortPathNameW(text, buf, 1024):
            text = buf.value
    return text


# ---------------------------------------------------------------- our own Python (python_pin.json)

# THE RULE for python/: deleting anything there needs a record made when it was created (an attempt
# written down in python-copies.json, under the install lock, before its folder was made, with the
# folder's file id and a MADE_MARK naming the attempt), compared again by made_by_attempt just
# before; inference never deletes: not a name that looks like ours, not a path, not an age, not a
# failed rename, not a shortcut's name. While installing nothing there is deleted, failed tries
# included (written down as failed); the last side's removal is the one place that deletes. And
# "finished and checked" is verified() alone: marker, version and the pin's SHA-256 all agree; it
# says ours and which download, never usable: that is usable(), the copy run as it is now. Who runs from a copy (a hook, a collector, the token window, a startup shortcut of any name)
# cannot be listed reliably, so while either side is installed no finished copy is taken away; older
# copies stay (about 40 MB each, one more only when the pin changes). The whole of python/ is the
# last side's removal's business, and it too takes only copies written down as ours.
PIN = HERE / "python_pin.json"  # the one Python release the plugins download, from tools/build_plugins.py
PRIVATE = ROOM / "python"  # one folder per download: python/<version>-<letters>/
PRIVATE_MARK = ".ai-room-python.json"  # written last: the copy is finished, checked and ours
MADE_MARK = ".ai-room-made.json"  # written by begin_private_attempt into the folder it made: names the attempt
PRIVATE_TAG = re.compile(r"^\d+\.\d+\.\d+-[0-9a-z]{6,20}$")
INSIDE_NOTE = re.compile(r"^python\\(\d+\.\d+\.\d+-[0-9a-z]{6,20})\\python\.exe$")
COPIES = STATE / "python-copies.json"  # {"copies": {tag: what is known of it}}: the records of python/
MODULE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
PYTHON_MIN = (3, 9)  # the oldest Python the programs run on (the owner's own; ours is the pin's)
PROBE_WAIT = 20.0  # seconds a Python has to answer the present check; one that hangs is not usable
NOTE_FORMS = 2  # python.txt forms this hook.cmd reads: 1 a full path, 2 also python\<tag>\python.exe


def python_pin():
    """{version, url, sha256, size, max_bytes, needs} of the Python release to download; None when
    unreadable. needs is THE one list of modules the programs import: every present check of a
    Python (python_now) imports these, here and in the panel (it reads the same file)."""
    data = read_json(PIN, {})
    ok = all(isinstance(data.get(k), str) and data[k] for k in ("version", "url", "sha256", "size"))
    ok = ok and good_needs(data.get("needs"))
    return data if ok and PRIVATE_TAG.match(f"{data['version']}-aaaaaa") else None


def good_needs(needs):
    return isinstance(needs, list) and bool(needs) and all(isinstance(n, str) and MODULE.match(n) for n in needs)


# What a Python is asked, run as itself: its own path, its version, and which of the modules named
# after the code it cannot import. Fixed text; the names come as arguments.
PROBE = ("import sys, json\n"
         "def gone(name):\n"
         "    try:\n"
         "        __import__(name)\n"
         "    except BaseException:\n"
         "        return True\n"
         "    return False\n"
         "print(json.dumps({'path': sys.executable, 'version': '%d.%d.%d' % sys.version_info[:3],\n"
         "                  'missing': [n for n in sys.argv[1:] if gone(n)]}))\n")


def python_now(exe, version, needs, timeout=PROBE_WAIT):
    """THE present check of one Python: exe itself is run now (-I: nothing of the environment or of
    the folder it starts in), imports every module in needs, and says it is exe (its own path) of
    `version` (a "x.y.z" to equal, or a (major, minor) to reach). No record of an earlier check
    stands in for this: a copy can lose files after its marker was written. "" when usable, else a
    word: gone, timeout (it hung: killed, not usable), failed (it would not run or answer), modules,
    version, path. Asked where setup decides on a Python (step 1, 「開始設定」, `ensure --create`,
    choosing and finishing a copy, writing python.txt, the token window, the startup shortcut);
    never on a hook's way."""
    import subprocess
    exe = Path(exe)
    if not exe.is_file():
        return "gone"
    if not good_needs(list(needs or [])):
        return "modules"
    try:
        r = subprocess.run([str(exe), "-I", "-c", PROBE, *needs], capture_output=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return "timeout"
    except (OSError, ValueError):
        return "failed"
    try:
        got = json.loads(r.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return "failed"
    if r.returncode != 0 or not isinstance(got, dict):
        return "failed"
    if got.get("missing") != []:
        return "modules"
    said = str(got.get("version") or "")
    if isinstance(version, str) and said != version:
        return "version"
    if isinstance(version, tuple) and version_tuple(said)[:2] < version:
        return "version"
    path = str(got.get("path") or "")
    return "" if same_runtime(path, exe) else "path"  # a hard link elsewhere is another runtime


def usable(exe, timeout=PROBE_WAIT):
    """Whether exe (a python.exe, or the pythonw.exe actually launched) runs the programs now: "" when
    it does, else python_now's word (or no_pin, unfinished). What it is checked against: a copy of
    the current pin, the pin's version and needs; an older finished copy (an earlier pin, still in
    effect), what its own marker recorded (its version; its needs, else the pin's); the owner's own
    Python, PYTHON_MIN and the pin's needs. The marker only says ours and which SHA; never usable."""
    exe = Path(exe)
    pin = python_pin()
    if pin is None:
        return "no_pin"
    tag = private_tag_of(note_exe(exe))
    if tag is None:
        if is_store(exe):  # never run: the Store's aliases and its Python (starting at sign-in breaks)
            return "store"
        return python_now(exe, PYTHON_MIN, pin["needs"], timeout)
    mark = private_mark(PRIVATE / tag) if tag else None
    if mark is None:
        return "unfinished"
    if verified(tag, pin):
        return python_now(exe, pin["version"], pin["needs"], timeout)
    needs = mark.get("needs") if good_needs(mark.get("needs")) else pin["needs"]
    return python_now(exe, str(mark.get("version") or "?"), needs, timeout)


# THE RULE for acting in python/ and on what uses it: a check outside the install lock only refuses
# early. Each act that cannot be taken back (the finished marker written, the ZIP deleted, the copy
# both sides use chosen, python.txt written, the shared programs and the install record put in
# place) is preceded under the same lock, right before, by python_at_act: the Python as it is now.
# Failed, none of them is done, and the answer says what failed; a rerun with a healthy Python
# recovers. adopt_private (private-python) and ensure(note=True) (`do begin`, `ensure --create`)
# both take it.

def python_at_act(exe, fresh=False):
    """THE in-lock check of the Python an act is about to rely on: "" when it passes, else a word.
    fresh: a new download being finished (no marker yet, where usable says "unfinished"): run now
    against the pin's version and needs. Else: refused when copy_standing says unfinished, then
    usable as it is now. Call it holding the install lock, right before the act."""
    pin = python_pin()
    if pin is None:
        return "no_pin"
    if fresh:
        return python_now(exe, pin["version"], pin["needs"])
    if copy_standing(note_exe(exe)) == "unfinished":
        return "unfinished"
    return usable(exe)


def noted_usable():
    """The Python python.txt names, checked as it is now (usable); "missing" when there is none."""
    noted = noted_python()
    return "missing" if noted is None else usable(noted)


BROKEN_WHY = {"gone": "檔案不見了", "timeout": "叫它之後一直沒回應", "failed": "叫不起來（可能少了檔案或被擋住）",
              "modules": "少了討論室要用的部分（ssl、sqlite3 之類）", "version": "版本和記下的不一樣",
              "path": "回答的不是它自己", "no_pin": "外掛裡記下載版本的檔案壞了",
              "unfinished": "還沒下載、檢查完", "missing": "沒有記下來",
              "store": "是 Microsoft Store 版的（開機自動啟動會失效）"}


def is_store(path):
    """Whether path lies in the Microsoft Store's folders: a WindowsApps folder on the way (its
    aliases, its packages) or a PythonSoftwareFoundation.Python package. By name only, never run."""
    for part in re.split(r"[\\/]+", str(path)):
        if same_text(part, "WindowsApps") or same_text(part[:31], "PythonSoftwareFoundation.Python"):
            return True
    return False


def broken_text(exe, why):
    return f"這個 Python（{exe}）現在不能用：{BROKEN_WHY.get(why, why)}。"


def private_mark(folder):
    """The marker of one copy under python/, when it says the copy is ours and finished; else None."""
    folder = Path(folder)
    mark = read_json(folder / PRIVATE_MARK, {})
    if mark.get("ours") != PLUGIN_NAME or mark.get("tag") != folder.name or not (folder / "python.exe").is_file():
        return None
    return mark


def note_inside(exe):
    """python\\<tag>\\python.exe when exe is the python.exe of a finished copy of ours; else None."""
    exe = Path(exe)
    if not same_text(exe.name, "python.exe") or not same_place(exe.parent.parent, PRIVATE):
        return None
    if not PRIVATE_TAG.match(exe.parent.name) or copy_standing(exe) not in ("verified", "kept"):
        return None
    return f"python\\{exe.parent.name}\\python.exe"


def noted_python(text=None):
    """The python.exe python.txt names (the form inside the shared folder read as hook.cmd reads it);
    None when there is none."""
    if text is None:
        try:
            text = PYTHON_NOTE.read_text("ascii", errors="replace").strip()
        except OSError:
            return None
    text = text.strip()
    if not text:
        return None
    return ROOM / "python" / text.split("\\")[1] / "python.exe" if INSIDE_NOTE.match(text) else Path(text)


def reads_inside_note(side):
    """Whether the other side's plugin, when one is on record, reads python.txt's python\\<tag>\\
    form (its bundle.json says so; plugins built before it do not)."""
    rec = record()
    for s in SIDES:
        mine = mine_of(rec, s)
        if s == side or not mine:
            continue
        theirs = read_json(Path(str(mine.get("root") or "")) / "lib" / "bundle.json", {})
        try:
            if int(theirs.get("python_note") or 1) < 2:
                return False
        except (TypeError, ValueError):
            return False
    return True


# THE RULES for paths: Windows has several names for one file or folder (an 8.3 short name and the
# long one, upper and lower case, / and \, a trailing separator), and its own rule for which letters
# are "the same" (Straße and Strasse are two folders to NTFS; İ and i are two letters), so our own
# text rule (casefold, lower, a length taken from a changed form) never decides. (1) "The same
# place", for a place that is there, is Windows' own identity: the volume and the file id
# (os.stat's st_dev and st_ino, links followed). A folder is its own identity; a file is its
# folder's identity and its name, so one python.exe hard-linked into two folders is two places.
# (2) "The same runtime" is the same: the folder's identity and the file name, so the modules
# beside each one count. (3) Only a place that is not there (planning, display) is compared as
# text, by same_text: Windows' CompareStringOrdinal with its case rule. (4) An identity that
# cannot be read is unknown (place_is says None): same_place says no, so nothing is taken over,
# overwritten or deleted on a guess; what asks place_is shows 「待確認」. Every path comparison in
# plugin_life.py and plugin_setup.py goes through these; register.tsx compares path segments
# with its own samePlace.

UNKNOWN = "unknown"


def same_text(a, b):
    """Two path texts (or names) equal as Windows compares them, ignoring case by its own rule
    (CompareStringOrdinal; elsewhere exact). For places that are not there, and for names."""
    a, b = str(a), str(b)
    if a == b:
        return True
    if os.name != "nt":
        return False
    import ctypes
    try:
        return ctypes.windll.kernel32.CompareStringOrdinal(a, -1, b, -1, True) == 2  # CSTR_EQUAL
    except (AttributeError, OSError, ValueError):
        return False


def place_key(path):
    """What Windows says path is: ("dir", volume, file id), ("file", its folder's key, its name),
    None when nothing is there, UNKNOWN when it cannot be read (or the volume has no file ids)."""
    try:
        st = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError):
        return UNKNOWN
    if stat.S_ISDIR(st.st_mode):
        return ("dir", st.st_dev, st.st_ino) if st.st_ino else UNKNOWN
    try:
        real = Path(os.path.realpath(path))  # links followed, an 8.3 name read as its long one
    except (OSError, ValueError):
        return UNKNOWN
    folder = place_key(real.parent)
    return ("file", folder, real.name) if isinstance(folder, tuple) else UNKNOWN


def real_text(path):
    try:
        return os.path.normpath(os.path.realpath(str(path)))
    except (OSError, ValueError):
        return os.path.normpath(os.path.abspath(str(path)))


def place_is(a, b):
    """Whether a and b name one place (THE RULES for paths): True, False, or None when an identity
    cannot be read (「待確認」: never decided by their text)."""
    if not a or not b:
        return False
    ka, kb = place_key(a), place_key(b)
    if ka is None and kb is None:
        return same_text(real_text(a), real_text(b))  # neither is there: planning, display
    if ka is None or kb is None:
        return False  # one is there, the other is not
    if ka == UNKNOWN or kb == UNKNOWN:
        return True if real_text(a) == real_text(b) else None  # the very same text, else unknown
    if ka[0] != kb[0]:
        return False
    if ka[0] == "dir":
        return ka[1:] == kb[1:]
    return ka[1] == kb[1] and same_text(ka[2], kb[2])


def same_place(a, b):
    """THE one test that two paths name the same place (THE RULES for paths); unknown is no."""
    return place_is(a, b) is True


def same_runtime(a, b):
    """THE one test that two python.exe paths are one runtime: one folder (its identity), one file
    name; a hard link in another folder is another runtime."""
    return same_place(a, b)


def running_from(folder):
    return same_place(Path(sys.executable).parent, folder)


def noted_copy():
    """The tag of the copy of ours python.txt names; None when it names another Python or none."""
    noted = noted_python()
    if noted is None or not same_place(noted.parent.parent, PRIVATE):
        return None
    name = noted.parent.name
    return name if PRIVATE_TAG.match(name) else (long_name(noted.parent) or name)  # an 8.3 form read as its long name


def copies():
    """The records of python/ (COPIES), {tag: record}. A record's state: "attempt" (a download under
    way, its folder made by begin_private_attempt), "failed" (that download did not finish), "ours"
    (verified and marked: the programs may run it), "unused" (verified, but the other copy was
    chosen) or "pending" (not verified: kept, never run, nothing in it written down as checked).
    made_here, attempt and folder_id: the folder was made by the attempt the record was written for,
    that attempt's MADE_MARK names it, and its file id then (made_by_attempt compares them); gens:
    each side's install generation then. The last side's removal reads these; nothing else deletes."""
    got = read_json(COPIES, {}).get("copies")
    if not isinstance(got, dict):
        return {}
    return {t: c for t, c in got.items() if PRIVATE_TAG.match(str(t)) and isinstance(c, dict)}


def write_copies(known):
    write_json(COPIES, {"copies": known})


# python-copies.json as the last side's removal reads it (THE SHAPES, THE RULE at read_record): the
# fields that decide whose a copy is. claim and claim_folder: a copy the setup panel downloaded with no
# Python at hand (no attempt record): its claim (FETCH_CLAIM, written by the panel right after it made
# the folder alone) and the folder's file id, bound together by the copy's finish (bind_claim).
COPY_SPEC = {"state": ("one of", "attempt", "failed", "ours", "unused", "pending"), "made_here": BOOL_OR_NULL,
             "attempt": TEXT_OR_NULL, "folder_id": [("list", "int"), "null"],
             "claim": TEXT_OR_NULL, "claim_folder": [("list", "int"), "null"]}
COPIES_SPEC = {"copies": ("map", COPY_SPEC)}


def copies_shape(data):
    return misfit(data, COPIES_SPEC)


def copies_strict():
    """The records of python/ for what decides deletion: {tag: record}; {} when python-copies.json is
    absent (for certain); RecordUnreadable when it cannot be read now or is not of its shape."""
    data = read_record(COPIES, copies_shape) or {}
    return {t: c for t, c in (data.get("copies") or {}).items() if PRIVATE_TAG.match(t)}


def bind_claim(known, tag):
    """At a copy's finish, under the install lock, running from that copy: when no attempt record made
    its folder (the panel downloaded it with no Python), bind the panel's claim in it (its creation
    record) to the folder's file id now, once; the last side's removal compares both (copy_owner).
    Written at once (the choice after it may leave this record unwritten); nothing when there is no
    claim of the panel's, the id cannot be read, or one is bound already."""
    mine = known.get(tag) or {}
    if mine.get("made_here") is True or mine.get("claim"):
        return
    folder = PRIVATE / tag
    try:
        claim = (folder / FETCH_CLAIM).read_text("utf-8").strip()
    except (OSError, ValueError):
        return
    ident = folder_id(folder)
    if not CLAIM_ID.match(claim) or ident is None:
        return
    base = {"made": now(), "made_here": False, "gens": generations()}
    known[tag] = {**base, **mine, "claim": claim, "claim_folder": ident}
    write_copies(known)


def generations():
    rec = record()
    return {s: mine_of(rec, s).get("gen") for s in SIDES}


def begin_private_attempt(side, wait=LOCK_WAIT):
    """A download about to start, by an entry with a Python at hand: under the install lock it is
    written down first, then its folder is made, a new one (os.mkdir fails on anything there by that
    name), and the folder's identity is recorded: MADE_MARK inside names the attempt, the record
    keeps the folder's file id. Returns (tag, attempt). Nothing under python/ is deleted while
    installing: a failed try is written down as failed (fail_private_attempt) and stays for the last
    side's removal. The panel without any Python cannot write this down: its tries stay unrecorded."""
    pin = python_pin()
    if pin is None:
        raise RuntimeError("外掛裡記下載版本的檔案（python_pin.json）壞了或不見了")
    with install_lock(wait):
        PRIVATE.mkdir(parents=True, exist_ok=True)
        for _ in range(20):
            tag, attempt = f"{pin['version']}-{secrets.token_hex(6)}", secrets.token_hex(16)
            known = copies()
            if tag in known:
                continue
            known[tag] = {"state": "attempt", "by": side, "made": now(), "made_here": False,
                          "attempt": attempt, "gens": generations()}
            write_copies(known)
            folder = PRIVATE / tag
            try:
                os.mkdir(folder)
            except OSError as exc:
                del known[tag]  # no folder of its own: the record goes, nothing else is touched
                write_copies(known)
                if isinstance(exc, FileExistsError):
                    continue
                raise
            known[tag].update(made_here=True, folder_id=folder_id(folder))
            write_copies(known)
            write_json(folder / MADE_MARK, {"ours": PLUGIN_NAME, "tag": tag, "attempt": attempt})
            return tag, attempt
    raise RuntimeError("python 資料夾裡找不到沒用過的名字")


def folder_id(path):
    """[st_dev, st_ino] of the folder itself, from a fresh os.stat that follows no link (a DirEntry's
    are 0 on Windows); None when it cannot be read, is not a plain folder (a link, a junction) or
    Windows gives no id."""
    try:
        st = os.stat(path, follow_symlinks=False)
    except (OSError, ValueError):
        return None
    if not stat.S_ISDIR(st.st_mode) or getattr(st, "st_reparse_tag", 0) or \
            getattr(st, "st_file_attributes", 0) & 0x400:  # FILE_ATTRIBUTE_REPARSE_POINT
        return None
    return [st.st_dev, st.st_ino] if st.st_dev and st.st_ino else None


def made_by_attempt(tag, rec):
    """Whether python/<tag> is still the very folder the attempt in rec made: on disk it is
    python/<tag> (no link on the way), its file id is the one recorded at creation, and MADE_MARK in
    it names that attempt. False whenever any of it cannot be read: the folder is then kept. The
    last side's removal asks this, under the install lock, before it takes a copy; nothing else
    deletes on it."""
    if not PRIVATE_TAG.match(str(tag)) or not isinstance(rec, dict) or rec.get("made_here") is not True:
        return False
    want, attempt = rec.get("folder_id"), rec.get("attempt")
    if not (isinstance(want, list) and len(want) == 2 and all(want)) or not attempt:
        return False
    folder = PRIVATE / tag
    try:  # where the folder lands is python/<tag> itself: a link on the way lands elsewhere
        real = Path(os.path.realpath(folder))
        if real.name != tag or place_is(real.parent, PRIVATE) is not True:  # unknown: kept
            return False
    except (OSError, ValueError):
        return False
    if folder_id(folder) != want:
        return False
    mark = read_json(folder / MADE_MARK, {})
    return (mark.get("ours"), mark.get("tag"), mark.get("attempt")) == (PLUGIN_NAME, tag, attempt)


def copy_owner(tag, rec):
    """Whose python/<tag> is, for the last side's removal, three ways: "ours" (it is still the very
    folder its creation record names: an attempt's (made_by_attempt's three checks) or the panel's
    claim bound at its finish (bind_claim): the folder at python/<tag> itself, no link on the way, the
    file id recorded, and the record's id in its mark); "no" (no such record, or the folder or its mark
    is not what the record says); "unsure" (any of it cannot be read now). Only "ours" is listed."""
    rec = rec if isinstance(rec, dict) else {}
    if rec.get("made_here") is True:
        want, name, field, value = rec.get("folder_id"), MADE_MARK, "attempt", rec.get("attempt")
    elif rec.get("claim"):
        want, name, field, value = rec.get("claim_folder"), FETCH_CLAIM, "claim", rec.get("claim")
    else:
        return "no"  # no record made when it was created: never taken (inference never deletes)
    if not (isinstance(want, list) and len(want) == 2 and all(want)) or not value:
        return "no"
    folder = PRIVATE / tag
    try:  # where the folder lands is python/<tag> itself: a link on the way lands elsewhere
        real = Path(os.path.realpath(folder))
    except (OSError, ValueError):
        return "unsure"
    if real.name != tag:
        return "no"
    at = place_is(real.parent, PRIVATE)
    if at is not True:
        return "unsure" if at is None else "no"
    try:
        st = os.stat(folder, follow_symlinks=False)
    except FileNotFoundError:
        return "no"
    except (OSError, ValueError):
        return "unsure"
    got = folder_id(folder)  # None: a link or junction (not ours), or a volume that gives no id (unsure)
    if got != want:
        return "unsure" if got is None and stat.S_ISDIR(st.st_mode) and not st.st_ino else "no"
    try:
        text = (folder / name).read_text("utf-8")
    except (FileNotFoundError, NotADirectoryError):
        return "no"
    except (OSError, ValueError):
        return "unsure"
    if field == "claim":
        return "ours" if text.strip() == value else "no"
    try:
        mark = json.loads(text)
    except ValueError:
        return "no"
    ok = isinstance(mark, dict) and (mark.get("ours"), mark.get("tag"), mark.get("attempt")) == (PLUGIN_NAME, tag, value)
    return "ours" if ok else "no"


def fail_private_attempt(tag, attempt, wait=LOCK_WAIT):
    """A download that did not finish is written down as failed, by the attempt that began it (its
    id), while it is still a try. Nothing is deleted: the folder stays for the last side's removal,
    which takes it only when made_by_attempt still says it is that attempt's. True when written."""
    if not PRIVATE_TAG.match(str(tag)) or not attempt:
        return False
    with install_lock(wait):
        known = copies()
        mine = known.get(tag) or {}
        if mine.get("state") != "attempt" or mine.get("attempt") != attempt:
            return False
        mine.update(state="failed", failed=now())
        write_copies(known)
        return True


def verified(tag, pin):
    """THE one check that python/<tag> is a finished, checked download of the pin: its marker is ours
    and names this folder, and says the pin's version and SHA-256; python.exe is there. Every path
    that adopts, chooses, keeps or writes down a copy asks this; none decides it on its own (by a
    folder's name, a version number, or a marker some other download left)."""
    if not pin or not PRIVATE_TAG.match(str(tag)) or not str(tag).startswith(pin["version"] + "-"):
        return False
    mark = private_mark(PRIVATE / tag) or {}
    return mark.get("version") == pin["version"] and str(mark.get("sha256")).lower() == pin["sha256"].lower()


def chosen_copy(pin, side=None):
    """The one copy of the pinned Python both sides use: verified (its marker: ours, this SHA) and
    usable now (python_now): python.txt's when it is one, else the first (by its marker's time, then
    its name). A verified copy that fails the present check is skipped and written down as broken
    (not deleted; it may be repaired); a healthy one loses that note. Run under the install lock."""
    noted = noted_copy()
    tags = [p.name for p in PRIVATE.iterdir() if PRIVATE_TAG.match(p.name)] if PRIVATE.is_dir() else []
    for tag in tags:  # finished once, its python.exe gone since: written down as broken; nothing deleted
        mark = read_json(PRIVATE / tag / PRIVATE_MARK, {})
        if mark.get("ours") == PLUGIN_NAME and mark.get("tag") == tag and not (PRIVATE / tag / "python.exe").is_file():
            note_health(tag, side, "gone")
    done = sorted((t for t in tags if verified(t, pin)),
                  key=lambda t: (t != noted, str((private_mark(PRIVATE / t) or {}).get("made") or ""), t))
    for tag in done:
        if note_health(tag, side, usable(PRIVATE / tag / "python.exe")):
            return tag
    return None


def note_health(tag, side, why):
    """Write down what the present check said of a verified copy: broken (and why), or no longer
    broken. True when it is usable."""
    known = copies()
    mine = known.get(tag) or {"by": side, "made": now(), "made_here": False, "gens": generations()}
    if not why and "broken" not in mine:
        return True
    if why and mine.get("broken_why") == why:
        return False  # written down already
    if why:
        mine.update(broken=now(), broken_why=why)
    else:
        mine.pop("broken", None)
        mine.pop("broken_why", None)
    known[tag] = mine
    write_copies(known)
    return not why


def note_copy(known, tag, side, pin, state):
    """Write down that tag is a checked download of the pin: ours, or ours and left unused."""
    mine = known.get(tag) or {"by": side, "made": now(), "made_here": False, "gens": generations()}
    mine.pop("why", None)  # the attempt's id stays: made_by_attempt compares it with MADE_MARK
    mine.update(state=state, version=pin["version"], sha256=pin["sha256"].lower(), checked=now(), checked_by=side)
    known[tag] = mine
    write_copies(known)


def note_pending(known, tag, side, why):
    """Write down that tag could not be verified: kept, not used, nothing in it claimed as checked."""
    mine = known.get(tag) or {"by": side, "made": now(), "made_here": False, "gens": generations()}
    for key in ("version", "sha256"):
        mine.pop(key, None)
    mine.update(state="pending", why=why, checked=now(), checked_by=side)
    known[tag] = mine
    write_copies(known)


def adopt_private(tag, side, wait=LOCK_WAIT):
    """Finish a download of the pinned Python: the panel (or Codex's guide) unpacked it into
    python/<tag>/ and runs this with that copy's own python.exe. The copy is the pinned version and
    imports what the programs need, the zip beside it has the pinned SHA-256. Then, under the
    install lock, one copy is chosen for both sides: a finished copy of the pin, when there is one,
    is used and this one is written down as unused (not finished, not taken away); else this one is
    marked ours; the choice is written down for this download (THE CHOICE RECORD, note_choice) and
    read back: THE GATE, nothing after it is done unless it is on disk as written (ChoiceUnconfirmed:
    python.txt and the ZIP as they were). python.txt is pointed at the chosen copy only when it
    already names a Python (step 1 writes the first one with the Python the panel then runs, the
    chosen one); the ZIP goes after it. Nothing else under python/ is touched. Returns (ok, why, the
    chosen tag or None): why is a word, not a sentence."""
    pin = python_pin()
    folder = PRIVATE / tag
    if pin is None:
        return False, "no_pin", None
    if not PRIVATE_TAG.match(tag) or not running_from(folder):
        return False, "not_this_copy", None
    if "%d.%d.%d" % sys.version_info[:3] != pin["version"]:
        return False, "version", None
    now_why = python_now(folder / "python.exe", pin["version"], pin["needs"])  # early: it only refuses
    if now_why:
        return False, "version" if now_why == "version" else "modules", None
    with install_lock(wait):
        # THE RULE for acting in python/: the copy as it is now, under this lock, before the marker,
        # the ZIP's deletion, the choice and python.txt. Failed: none of them; the ZIP stays.
        now_why = python_at_act(folder / "python.exe", fresh=True)
        if now_why:
            return False, "version" if now_why == "version" else "modules", None
        zip_ = folder / "python.zip.part"
        known = copies()
        bind_claim(known, tag)  # the panel's creation record bound to this folder, for the last removal
        marked = verified(tag, pin)  # a marker with another SHA or version is not this pin's
        if not marked and (not zip_.is_file() or sha(zip_) != pin["sha256"].lower()):
            why = "hash" if private_mark(folder) is None else "stale_mark"
            note_pending(known, tag, side, why)  # nothing official to check it against again: it waits
            return False, why, None
        chosen = chosen_copy(pin, side)
        known = copies()  # as chosen_copy left it (a copy found broken is written down there)
        if chosen is not None and chosen != tag:
            if (known.get(tag) or {}).get("state") != "ours":
                note_copy(known, tag, side, pin, "unused")
            why = "other_copy"
        else:
            if not marked:  # the zip was checked just now: a stale marker is replaced
                write_json(folder / PRIVATE_MARK, {"ours": PLUGIN_NAME, "tag": tag, "version": pin["version"],
                                                    "sha256": pin["sha256"].lower(), "needs": pin["needs"],
                                                    "made": now(), "by": side})
            note_copy(known, tag, side, pin, "ours")
            chosen, why = tag, "adopted"
        # THE GATE: the chosen copy is finished; the choice is written down for this download and
        # read back the same, still under the lock, before python.txt, the ZIP and any answer
        # (success or NoteBusy). Not confirmed: nothing after it is done; a copy's finish marker
        # written above stays (it is finished: a retry finds it so).
        unconfirmed = note_choice(tag, chosen, why, side)
        if unconfirmed:
            raise ChoiceUnconfirmed(unconfirmed)
        # THE ORDER: the copy is finished and written down; python.txt (when it names a Python)
        # switches last, and only then is the ZIP removed. Blocked: NoteBusy, the ZIP stays.
        zips = [tag] if chosen == tag else []
        if noted_python() is not None and noted_copy() != chosen:
            try:
                write_python_note(PRIVATE / chosen / "python.exe", side, zips)
            except NoteBusy as exc:
                exc.used = chosen  # the choice made here, under the lock: the answer names it
                raise
        else:
            finish_switch(side, zips)  # nothing to switch: the ZIP now
        return True, why, chosen


# THE CHOICE RECORD (B3F5): which copy one download's finish chose, written by adopt_private under
# the install lock and bound to that download: its tag, and the claim the setup panel wrote in its
# folder first (the try's own id, FETCH_CLAIM; none when another entry made the folder). The panel's
# finish reads this record, and only this, to know the copy chosen: the answer's `used`, python.txt
# and python-switch.json may name another by the time it looks (a first setup has no python.txt at
# all). One file per download, written whole (write_json: a temp file, then one replace) and read
# back before anything after it (B3F6): a record not confirmed so stops the finish there.
FINISH_NOTE = "python-finish-{tag}.json"  # under state/
FETCH_CLAIM = ".ai-room-fetch"  # the panel's claim in a try's folder: its id, 32 hex letters
CLAIM_ID = re.compile(r"^[0-9a-f]{32}$")


class ChoiceUnconfirmed(Exception):
    """THE CHOICE RECORD of a download's finish is not on disk as written: adopt_private stopped at
    THE GATE, before python.txt and the ZIP (both as they were). reason: a word, "write" (the disk
    refused it) or "readback" (read back, it was unreadable or not what was written)."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def note_choice(tag, chosen, why, side):
    """Write THE CHOICE RECORD of tag's finish (chosen: the copy both sides use now), whole, then
    read it back: "" when it is on disk as written, else why not ("write" or "readback"). Called
    under the install lock, as THE GATE of adopt_private: nothing after it is done unless this
    says ""."""
    try:
        claim = (PRIVATE / tag / FETCH_CLAIM).read_text("utf-8").strip()
    except (OSError, ValueError):
        claim = ""
    record = {"ours": PLUGIN_NAME, "tag": tag, "claim": claim if CLAIM_ID.match(claim) else None,
              "used": chosen, "why": why, "by": side, "at": now()}
    path = STATE / FINISH_NOTE.format(tag=tag)
    try:
        write_json(path, record)
    except OSError:
        return "write"
    return "" if read_json(path, {}) == record else "readback"


# ---------------------------------------------------------------- putting programs in place

def replace_files(pairs, label):
    """Copy (source, destination) pairs: every file or none. Old ones go to backup/<time>-<label>/."""
    backup = ROOM / "backup" / (time.strftime("%Y%m%d-%H%M%S") + "-" + label)
    staged, done = [], []
    try:
        for src, dest in pairs:
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + f".{os.getpid()}.new")
            shutil.copyfile(src, tmp)
            staged.append(tmp)
        for src, dest in pairs:
            if dest.exists():
                backup.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, backup / dest.name)
        for (src, dest), tmp in zip(pairs, staged):
            had = dest.exists()
            retry(lambda: os.replace(tmp, dest))
            done.append((dest, had))
    except OSError as exc:
        for dest, had in done:
            try:
                if had:
                    shutil.copy2(backup / dest.name, dest)
                else:
                    dest.unlink()
            except OSError:
                pass
        for tmp in staged:
            try:
                tmp.unlink()
            except OSError:
                pass
        raise RuntimeError(f"{type(exc).__name__}: {exc}")
    return backup if backup.exists() else None


def newer_on_record(side, b, rec):
    """A newer plugin of this side is here: this one only runs what is there. It counts only while
    its folder still holds that version, so going back to an older plugin (removing the newer one)
    is not refused forever."""
    mine = mine_of(rec, side)
    if not mine or release(mine) <= release(b):
        return False
    theirs = read_json(Path(str(mine.get("root") or "")) / "lib" / "bundle.json", {})
    return release(theirs) == release(mine)


def hold_still_applies(rec, side, want):
    """A swap held back for the other side stays held only while that side is here and still
    cannot use the new core (it may have been updated or removed since)."""
    theirs = side_info(rec, other(side))
    return bool(theirs) and not can_use(theirs["needs"], want["api"])


def held_mark(want):
    """What the record says is held back: the version alone for a core without a build number (as
    the 2.0.1 programs write it), else version+build."""
    return want["version"] + (f"+{build_of(want)}" if build_of(want) else "")


def may_run_as_is(side, b, rec, core, program=None):
    """Whether what is in the shared folder now may run for this plugin's hook without anything being
    put in place (an older plugin's hook, or the install lock busy): the core is there and fits this
    plugin's hooks, and when the program is one of this side's own, the copy there is the one on
    record and what is on record as installed fits that core too. Unknown counts as no."""
    if not core or not can_use(b["needs_core_api"], core["api"]):
        return False
    if program is None or program not in OWN[side]:
        return True
    mine = mine_of(rec, side)
    needs = (mine.get("installed") or {}).get("needs")
    digest = (mine.get("files") or {}).get(program)
    if not needs or not digest or not (ROOM / program).is_file():
        return False
    return can_use(needs, core["api"]) and sha(ROOM / program) == digest


def fast_ok(side, b, rec, program=None):
    """True when nothing needs doing, judged without the lock: the core is there whole and this
    side can use it, it is not older than ours (unless swapping it is still held back), and this
    side's own programs are this version's. An older plugin than the one on record never gets past
    here; a plugin that was blocked always looks again."""
    core = core_info(ROOM)
    if core is None or not can_use(b["needs_core_api"], core["api"]):
        return False
    if any(not (ROOM / name).is_file() for name in CORE):
        return False
    if newer_on_record(side, b, rec):
        return may_run_as_is(side, b, rec, core, program)
    mine = mine_of(rec, side)
    if not (same_place(mine.get("root"), PLUGIN) and release(mine) == release(b)) or mine.get("blocked"):
        return False
    want = b["core"]
    if release(want) > release(core):
        if rec.get("core_held") != held_mark(want) or not hold_still_applies(rec, side, want):
            return False  # ours is newer and the swap is not (or no longer) held back
    for name in mine.get("files") or {}:
        if not (ROOM / name).is_file() or sha(ROOM / name) != b["files"].get(name):
            return False
    return True


def ensure(side, create=False, with_manager=None, wait=LOCK_WAIT, program=None, note=False):
    """(may run, what to say). Puts the core and this side's programs in place when needed.
    Only a side that setup has put on record is looked after: before setup, and after this side
    was removed while its plugin is still in the app, a hook does nothing (setup passes create).
    note (setup's `do begin` and `ensure --create`): this Python is written down for the hooks
    (python.txt), and, under the same lock before anything is put in place, checked as it is now
    (python_at_act): failed, nothing is put in place, recorded or written down."""
    if not create and not mine_of(record(), side):
        return False, f"這台的 {side} 那一邊還沒設定（或已移除）。"
    b = bundle()
    if b["side"] != side:
        raise SystemExit(f"這是 {b['side']} 的外掛，不是 {side} 的。")
    if with_manager is None and not create and fast_ok(side, b, record(), program):
        return True, ""
    try:
        with install_lock(wait):
            if note:  # THE RULE for acting in python/: checked here, right before anything is placed
                why = python_at_act(note_exe())
                if why:
                    return False, (UNFINISHED if why == "unfinished" else
                                   broken_text(note_exe(), why) + "沒有放程式，也沒有寫成掛勾要用的 Python。")
                problem = note_problem()  # check everything, then write: python.txt's form before any file
                if problem:
                    return False, problem + "沒有放程式，也沒有動安裝紀錄和掛勾要用的 Python。"
            ok, text = _ensure_locked(side, b, with_manager, create, program)
            if ok and note:
                text = (text + " " if text else "") + f"掛勾會用這個 Python：{write_python_note(side=side)}"
            return ok, text
    except TimeoutError as exc:
        if not note and may_run_as_is(side, b, record(), core_info(ROOM), program):
            return True, str(exc)  # what is there fits; the next hook puts this version in
        return False, str(exc)


def install_id(previous):
    """Which install of a side this is: kept while the side stays, a new one once it was removed and
    set up again ("gen" starts over then). A removal looked at before checks it before it acts."""
    return previous.get("install_id") or os.urandom(8).hex()


def install_mark(rec, side):
    """[app settings folder, install id] of a side as the record has it now."""
    return [str(app_home_of(rec, side)), mine_of(rec, side).get("install_id")]


def _ensure_locked(side, b, with_manager, create=False, program=None):
    try:  # again, under the lock (the other side may have just changed it), by its shape: a record that
        rec = record(strict=True)  # cannot be confirmed is never rewritten (the other side's entry would go)
    except RecordUnreadable as exc:
        return False, f"{UNREADABLE}：{exc}。安裝紀錄沒有改寫，也沒有放程式。"
    if not create and not mine_of(rec, side):
        return False, f"這台的 {side} 那一邊已移除。"
    ROOM.mkdir(parents=True, exist_ok=True)
    told = []
    want = b["core"]
    core = core_info(ROOM)

    if newer_on_record(side, b, rec):  # an old conversation's hook: change nothing
        if may_run_as_is(side, b, rec, core, program):
            return True, ""
        return False, "這個對話還在用舊版外掛，重新打開這個對話就會用新版。"

    known = rec.get("core") if isinstance(rec.get("core"), dict) else {}
    if core is None and known.get("version"):
        # ai_room.py is gone, but the record says which core was here: judge by that version, never
        # as an empty computer (that would put an older core back, or overwrite the other files).
        core = {"version": str(known["version"]), "build": build_of(known), "api": int(known.get("api") or 0),
                "format": int(known.get("format") or 0), "gone": True,
                "files": {name: sha(ROOM / name) for name in CORE if (ROOM / name).is_file()}}

    held = False
    if core is None or release(want) > release(core):
        if hold_still_applies(rec, side, want):
            theirs = side_info(rec, other(side))
            held = True
            using = (f"還在用 {release_name(core)}" if core and not core.get("gone")
                     else "共用程式少了 ai_room.py，也不能補")
            told.append(f"這台的 {other(side)} 那一邊（{theirs['version'] or '舊裝法'}）搭不上這一版的共用程式"
                        f"（{release_name(want)}），所以先不換，{using}。請先更新 {other(side)} 那一邊。")
        elif int(want.get("format") or 1) < shared_format():
            told.append(f"共用資料夾的資料是第 {shared_format()} 版格式，這個外掛帶的共用程式（{want['version']}）"
                        f"只看得懂到第 {want.get('format') or 1} 版，所以不放進去；請更新這個外掛。")
        else:
            backup = replace_files([(HERE / name, ROOM / name) for name in CORE], "core")
            told.append(f"共用程式換成 {release_name(want)}" + (f"（舊的備份在 {backup}）" if backup else "") + "。")
            if int(want.get("format") or 1) > shared_format():
                # Programs already running with the older core read this before each write, and stop.
                write_json(FORMAT_NOTE, {"format": int(want["format"]), "by": f"{side} {b['version']}", "when": now()})
            core = core_info(ROOM)
            rec["core"] = {"version": want["version"], "build": build_of(want), "api": want["api"], "format": want["format"],
                           "by": side, "when": now(), "files": dict(core["files"])}
    else:
        missing = [name for name in CORE if not (ROOM / name).is_file()]
        if missing and release(want) == release(core):
            replace_files([(HERE / name, ROOM / name) for name in missing], "core")  # put back what is gone
            told.append(f"共用程式少了 {'、'.join(missing)}，補回來了。")
            core = core_info(ROOM)
            known.setdefault("files", {}).update({n: want["files"][n] for n in missing})
            rec["core"] = known
        elif missing:
            told.append(f"共用程式 {release_name(core)} 少了 {'、'.join(missing)}，這個外掛帶的是另一版"
                        f"（{release_name(want)}），不能補；請用帶 {release_name(core)} 的外掛重新設定一次。")
        elif core["files"] != want["files"] and release(want) == release(core):
            told.append(f"共用程式 {release_name(core)} 跟這個外掛帶的同一版不一樣（可能被手改過），沒有動它。")
    if held:
        rec["core_held"] = held_mark(want)
    else:
        rec.pop("core_held", None)
    previous = mine_of(rec, side)
    installed = previous.get("installed") or ({"version": previous.get("version"), "build": build_of(previous),
                                               "needs": previous.get("needs_core_api")} if previous else None)

    def wait_here(text):
        # This plugin is the newest of its side here, so what it can use is what the other side must
        # look at before it swaps the core: record it even while nothing can run, or two sides that
        # both need the newer core would wait for each other. The programs in the shared folder stay
        # as they are (recorded under "installed") until this plugin can put its own in.
        say_problem(side, text)
        rec["sides"][side] = dict(previous, version=b["version"], build=build_of(b), root=str(PLUGIN),
                                  needs_core_api=b["needs_core_api"], files=previous.get("files") or {},
                                  installed=installed, blocked=True, when=now(),
                                  gen=int(previous.get("gen") or 0) + 1, install_id=install_id(previous))
        write_json(RECORD, rec)
        return False, text

    if not (ROOM / "ai_room.py").is_file():  # gone and not put back: nothing of the room can run
        return wait_here(" ".join(told) or "共用程式 ai_room.py 不見了。")
    if not can_use(b["needs_core_api"], core["api"]):
        lo, hi = b["needs_core_api"]
        text = (f"這台的共用程式是 {core['version']}（介面 {core['api']}），這個 {side} 外掛（{b['version']}）"
                f"只搭得上介面 {lo}～{hi}。" + ("請更新這個外掛。" if core["api"] > hi else f"請更新 {other(side)} 那一邊的外掛。"))
        wait_here(" ".join(told + [text]))
        return False, text

    own = wanted_own(side, b, rec, with_manager)
    stale = [name for name in own if not (ROOM / name).is_file() or sha(ROOM / name) != b["files"][name]]
    if stale:
        backup = replace_files([(HERE / name, ROOM / name) for name in stale], side)
        told.append(f"{side} 的程式更新了：{'、'.join(stale)}" + (f"（舊的備份在 {backup}）" if backup else "") + "。")
    for name, digest in (previous.get("files") or {}).items():
        if listed_by_other(rec, side, name):
            continue  # the helper moved to the other side: its file is that side's now, never taken here
        if name not in own and (ROOM / name).is_file() and sha(ROOM / name) == digest:
            try:  # e.g. the manager, turned off for this computer; only while it is still ours, each try
                retry((ROOM / name).unlink, check=lambda: "" if sha(ROOM / name) == digest else "changed")
            except CheckFailed:
                pass
    rec["sides"][side] = {
        "version": b["version"], "build": build_of(b), "root": str(PLUGIN), "needs_core_api": b["needs_core_api"],
        "files": {name: b["files"][name] for name in own}, "when": now(),
        "installed": {"version": b["version"], "build": build_of(b), "needs": b["needs_core_api"]},
        "app_home": str(APP_HOME[side]),  # where the always-on programs look for the plugin later
        "gen": int(previous.get("gen") or 0) + 1,  # each install: a cleaner decided before one stops
        "install_id": install_id(previous),
    }
    rec["sides"][side]["manager"] = HELPER in own  # either side may run the helper (D2)
    write_json(RECORD, rec)
    for s in SIDES:  # what this install record now lists with its own SHA is no removal's any more
        settle_removal(s, rec)
    if held or any("不能補" in x for x in told):
        say_problem(side, " ".join(told))
    else:
        clear_problem(side)
    return True, " ".join(told)

# ---------------------------------------------------------------- the always-on programs (rule 7)

def _plugin_keys(data):
    """Plugin ids ("name@marketplace") in Claude's installed_plugins.json, whatever its layout."""
    if isinstance(data, dict) and isinstance(data.get("plugins"), dict):
        return list(data["plugins"])
    return list(data) if isinstance(data, dict) else []


def _codex_enabled(home, marketplaces):
    """True/False from Codex's config.toml for this plugin, None when that cannot be told."""
    try:
        import tomllib
        conf = tomllib.loads((home / "config.toml").read_text("utf-8-sig"))
    except FileNotFoundError:
        return True  # no settings: installed plugins are on
    except Exception:
        return None
    table = conf.get("plugins") if isinstance(conf.get("plugins"), dict) else {}
    states = [table.get(f"{PLUGIN_NAME}@{m}", {}).get("enabled") for m in marketplaces
              if isinstance(table.get(f"{PLUGIN_NAME}@{m}", {}), dict)]
    if states and all(s is False for s in states):
        return False
    return True


def app_presence(side, home):
    """Whether this side's app still has this plugin, under any version and marketplace (an update
    swaps the version folder): installed, disabled (turned off, kept), absent, or unknown (the
    app's own record cannot be read, or is not where it was at setup). Unknown changes nothing."""
    home = Path(home)
    if not home.is_dir():
        return "unknown"
    if side == "claude":
        if not (home / "plugins").is_dir():
            return "unknown"
        state, found = app_list(home)  # THE SHAPES: a list not of its shape is unknown, never absent
        if state == "unknown":
            return "unknown"
        if not found:
            return "absent"
        enabled = read_json(home / "settings.json", {}).get("enabledPlugins")
        if isinstance(enabled, dict) and all(enabled.get(k) is False for k in found):
            return "disabled"
        return "installed"
    snap = app_snapshot(side, home)  # the one reader: a cache that cannot be listed whole is unknown
    if snap["state"] == "unknown":
        return "unknown"
    if not snap["ids"]:
        return "absent" if (home / "plugins").is_dir() else "unknown"
    return "disabled" if _codex_enabled(home, {i.split("@", 1)[1] for i in snap["ids"]}) is False else "installed"


def resident_check(side, now=None):
    """Asked by the always-on programs (through the core, every ten minutes): run, stop (the plugin
    is turned off: end, remove nothing) or removed (end; a cleaner takes this side away). Removed
    only after the plugin was seen installed once, then seen gone twice at least GONE_AFTER apart:
    an update, a moment the app rewrites its files, or another settings folder must never look
    like a removal. Sides not set up by a plugin are never judged."""
    now = time.time() if now is None else now
    mine = mine_of(record(), side)
    if not mine:
        return "run"
    note = STATE / f"plugin-presence-{side}.json"
    st = read_json(note, {})
    seen = app_presence(side, Path(mine.get("app_home") or APP_HOME[side]))
    st.update(checked=now, last=seen)
    verdict = "run"
    if seen == "installed":
        st.update(seen_installed=True, gone_since=None)
    elif seen == "disabled":
        st["gone_since"] = None
        verdict = "stop"
    elif seen == "unknown":
        st["gone_since"] = None  # not sure in between: gone twice in a row starts over
    elif seen == "absent" and st.get("seen_installed"):
        if not st.get("gone_since"):
            st["gone_since"] = now
        elif now - float(st["gone_since"]) >= GONE_AFTER:
            verdict = "removed"
    write_json(note, st)
    return verdict


def start_cleanup(side, pid):
    """Start the cleaner once, apart from the program that found the plugin gone: it waits for that
    program to end (it holds files open), then takes the side away. The claim file says one is on
    its way; the cleaner takes it away when it ends, whatever it did, and so does a start that fails.
    A claim whose cleaner is no longer running (it was stopped) does not block the next one."""
    claim = STATE / f"plugin-cleanup-{side}.json"
    for _ in range(2):
        try:
            fd = os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            old = read_json(claim, {})
            if not (old.get("cleaner") and not _pid_alive(old["cleaner"])):
                return False
            release_claim(side, old)
    else:
        return False
    mine = mine_of(record(), side)
    mark = {"by": pid, "when": now(), "gen": mine.get("gen"), "app_home": str(mine.get("app_home") or APP_HOME[side])}
    with os.fdopen(fd, "w", encoding="utf-8") as f:  # what was judged: the cleaner acts only on that
        json.dump(mark, f)
    import subprocess
    try:
        p = subprocess.Popen([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "cleanup", "--side", side,
                              "--after", str(pid)], creationflags=APART, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        release_claim(side, mark)
        return False
    if read_json(claim, {}) == mark:  # not already ended and gone
        write_json(claim, dict(mark, cleaner=p.pid))
    return True


def release_claim(side, mine):
    """Take the cleaner's claim away, only when it is still the one given (`mine`, with or without
    the cleaner's process id): never a newer one."""
    claim = STATE / f"plugin-cleanup-{side}.json"
    now_there = read_json(claim, {})
    if now_there and {k: v for k, v in now_there.items() if k != "cleaner"} == \
            {k: v for k, v in mine.items() if k != "cleaner"}:
        try:
            claim.unlink()
        except OSError:
            pass


def _pid_alive(pid):
    if os.name == "nt":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # query limited information
        if not handle:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return code.value == 259  # still active
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def setup_sides():
    """sides.json's entries: {side: {...}} (as the core reads them)."""
    data = read_json(SIDES_NOTE, {})
    sides = data.get("sides") if isinstance(data, dict) else None
    return {str(k): v for k, v in sides.items() if isinstance(v, dict)} if isinstance(sides, dict) else {}


def owner_side_entry(side):
    """This side's entry in config.json (the owner's), or {}."""
    cfg = read_json(ROOM / "config.json", {})
    own = cfg.get("sides") if isinstance(cfg, dict) else None
    return own[side] if isinstance(own, dict) and isinstance(own.get(side), dict) else {}


def replaces(added, own):
    """Setup's entry was chosen over the owner's in the setup panel: it names his entry as it was
    then (its Bot, and its token file when "replaces_file" is there), still what his entry says
    (the core's rule, ai_room.replaces)."""
    if not (isinstance(added, dict) and isinstance(own, dict)):
        return False
    bot, file = str(added.get("replaces") or ""), str(added.get("replaces_file") or "")
    if not (bot or file) or bot != str(own.get("bot_id") or ""):
        return False
    return "replaces_file" not in added or same_place(file, own.get("token_file"))


def side_entry(side):
    """This side's Bot settings as the core uses them: the owner's config.json entry, whole, when
    there is one (unless the owner chose setup's over it); otherwise the one setup wrote into sides.json."""
    own, mine = owner_side_entry(side), setup_sides().get(side) or {}
    return own if own and not replaces(mine, own) else mine


def note_side(side, entry):
    """Setup: write this side's Bot settings ({"bot_id": ..., "token_file": ...}) into sides.json.
    Only this side's entry changes; config.json (the owner's) is not touched."""
    with install_lock():
        sides = setup_sides()
        sides[side] = dict(entry)
        write_json(SIDES_NOTE, {"sides": sides, "when": now()})


def setup_token_paths(side):
    """The token files setup made for this side: the encrypted one, and whatever sides.json names.
    They go with the side (to trash) when it is taken away."""
    paths = [ROOM / f"{side}-bot.dpapi"]
    named = (setup_sides().get(side) or {}).get("token_file")
    if named and isinstance(named, str):
        paths.append(Path(named))
    return list(dict.fromkeys(paths))


def token_paths(side):
    """This side's Discord token files: the one the owner named in config.json, the ones setup
    made, and the Codex program's. Moved to trash, never deleted."""
    paths = []
    if side == "claude":
        path = side_entry("claude").get("token_file")
        if path and isinstance(path, str):
            paths.append(Path(path))
    else:
        paths.append(CODEX_CONNECTOR / "bot.credential.xml")
    return list(dict.fromkeys(paths + setup_token_paths(side)))


def to_trash(side, path, bin_=None):
    """Move one file to trash/<date>/<side>-<name> (a new name when one is already there).
    Returns where it went."""
    bin_ = bin_ or TRASH / time.strftime("%Y%m%d")
    bin_.mkdir(parents=True, exist_ok=True)
    dest = bin_ / f"{side}-{path.name}"
    if dest.exists():
        dest = bin_ / f"{side}-{time.strftime('%H%M%S')}-{os.getpid()}-{path.name}"
    retry(lambda: shutil.move(str(path), str(dest)))
    return dest


def cleanup(side, after=None, wait=120.0, retry_for=600.0):
    """The plugin was removed from its app (seen twice): take this side away as `uninstall` does,
    move its token to trash/<date>/, take away its startup shortcut, and keep trying the files a
    program still held for a while. Then, its claim let go, THE LAST TIDY when this side was the last
    (never after a stop: THE STOP GATE). A report goes to trash/<date>/."""
    deadline = time.monotonic() + wait
    while after and _pid_alive(after) and time.monotonic() < deadline:
        time.sleep(1.0)
    claim = read_json(STATE / f"plugin-cleanup-{side}.json", {})
    try:
        report = _cleanup(side, claim, retry_for)
    finally:
        if claim:
            release_claim(side, claim)  # whatever came of it: a later removal can start its own
    if not round_stopped(report):
        report["cleared"] = clear_leftovers()
    bin_ = TRASH / time.strftime("%Y%m%d")
    bin_.mkdir(parents=True, exist_ok=True)
    (bin_ / f"removed-{side}-{time.strftime('%H%M%S')}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    return report


# THE NOTICE BEFORE (the owner, 12-26:「甲：拆前先通知」). The cleaner takes a side away because its
# plugin looked removed from its App, and nobody was told: when that look was wrong (the App moved
# where it keeps plugins, the owner cleared that folder) he found out days later that the side no
# longer received anything. So right before the cleaner takes anything it says so once in the room's
# main channel, by this side's own Bot while its token is still here, with a real @ of the owner:
# which side of which computer, why, what goes, and how to bring it back. The removal itself is as it
# was: a notice that cannot be sent (no main channel, no token, Discord refuses) never holds it back,
# and the cleaner's report says whether it was sent (`notice`). It is said where the round can no
# longer be called off (uninstall's `tell`: in the install lock, after the cleaner's own look agreed,
# every record was read and the round's first record was written, right before its Discord part), so
# a removal that stops before anything is taken says nothing, and one that goes on says it once.
SETUP_AGAIN = {"claude": "在 Claude 打 `/dcroom-setup`",
               "codex": "在 Codex 對話旁邊開「DC 平台設定」（或在對話打 `$dcroom-setup`）"}
DISCORD_ID = re.compile(r"\d{15,22}")


def shown(path):
    """A path as Discord shows it whole: forward slashes, in backticks."""
    return "`" + str(path).replace("\\", "/").replace("`", "'") + "`"


def removal_said(side, home):
    """THE NOTICE BEFORE's line: which side, why, what goes, how to bring it back."""
    app = APP_NAME[side]
    return (f"這台的 {app} 外掛看起來被移除了：{app} 放外掛的資料夾（{shown(home)}）裡，"
            f"相隔 {int(GONE_AFTER // 60)} 分鐘以上連兩次都找不到它。現在開始把這台 {app} 這一邊的討論室拆掉："
            f"收訊息的程式、開機自動啟動、名冊串裡這一邊的那一則都會拿掉，機器人金鑰搬到 {shown(TRASH)}（救得回來）。"
            f"你沒有移除外掛的話：先看 {app} 裡外掛還在不在（不在就裝回來），再{SETUP_AGAIN[side]}重跑一次設定，"
            "這一邊就會回來。")


def tell_owner(side, text, ping=True):
    """One line to the owner in the room's main channel, by this side's Bot (`ping`: with a real @).
    {"sent": True, "pinged": how many owners config.json names were @-ed (0: the line is in the
    channel and nobody's phone rang)}, or {"sent": False, "why": ...}: it never raises; whoever asks
    goes on either way."""
    try:
        cfg = read_json(ROOM / "config.json", {})
        cfg = cfg if isinstance(cfg, dict) else {}
        channel = str(cfg.get("main") or "")  # not named `main`: the removal's fingerprint follows names
        if not DISCORD_ID.fullmatch(channel):
            return {"sent": False, "why": "config.json 沒有寫主頻道"}
        token = side_token(side)
        if not token:
            return {"sent": False, "why": "讀不到這一邊的金鑰"}
        humans = cfg.get("humans") if ping and isinstance(cfg.get("humans"), list) else []
        humans = [str(h) for h in humans if DISCORD_ID.fullmatch(str(h))]
        said = f"[{cfg.get('machine') or '本機'}-系統]→[JJ]：{text}" + "".join(f" <@{h}>" for h in humans)
        answer, why = _discord_once(side, token, "POST", f"/channels/{channel}/messages",
                                    {"content": said[:1990], "allowed_mentions": {"parse": [], "users": humans}})
        if why or answer is GONE:
            return {"sent": False, "why": why or "主頻道不在了（Discord 404）"}
        return {"sent": True, "pinged": len(humans)}
    except Exception as exc:  # whatever it was: the removal goes on
        return {"sent": False, "why": f"{type(exc).__name__}: {str(exc)[:120]}"}


def _cleanup(side, claim, retry_for):
    home = Path(claim.get("app_home") or mine_of(record(), side).get("app_home") or APP_HOME[side])
    gen = claim.get("gen")
    bin_ = TRASH / time.strftime("%Y%m%d")

    def judged(rec):  # in the install lock, just before: still gone, and nobody installed since
        return app_presence(side, home) == "absent" and mine_of(rec, side).get("gen") == gen

    def still_gone():  # afterwards: still gone, and this side not set up again
        return app_presence(side, home) == "absent" and not mine_of(record(strict=True), side)

    def still_gone_now():  # a record that cannot be read now: not known to be gone, nothing taken
        try:
            return still_gone()
        except RecordUnreadable:
            return False

    asks = relay_bots_of(side)  # read while its records still show its Bot; config.json is not touched
    stop_at, n = time.monotonic() + retry_for, 0
    while True:
        try:  # its note goes with this side's state: read for certain, or nothing is taken
            ours = our_shortcut(side, strict=True) or held_shortcut(side, strict=True)
            report = uninstall(side, still=judged, later_tries=False,  # Discord first, while the token is there
                               tell=lambda: tell_owner(side, removal_said(side, home)))  # THE NOTICE BEFORE
        except RecordUnreadable as exc:
            report = unreadable_report(side, False, exc)
        if not report.get("record_unreadable") or time.monotonic() >= stop_at:
            break
        time.sleep(LATER_WAITS[min(n, len(LATER_WAITS) - 1)])  # cannot read now: try again
        n += 1
    if round_stopped(report):  # THE STOP GATE: no token moved, no shortcut, no relay note, no later tries
        report["cause"] = stop_cause(report)
    else:
        moved = list(report.get("token_moved") or [])
        with install_lock():
            report["relay_ask"] = ask_about_relays(asks)
            if still_gone_now():
                for path in token_paths(side):
                    if path.is_file():
                        moved.append([str(path), str(to_trash(side, path, bin_))])
                if ours and ours["path"] not in report["in_use"]:  # only setup's own, as setup made it
                    _take_shortcut_again(side, ours, report)
        report.update(cause="plugin removed from its app", token_moved=moved,
                      tokens_kept=[str(p) for p in token_paths(side) if p.is_file()],
                      shortcut_removed=ours["path"] if ours and path_state(ours["path"]) == "absent" else None)
        if report["in_use"] and copy_waits_here(side):  # its own Python's files: never let go while it runs
            report["later"] = start_later(side)  # THE STAND-IN tries them once this cleaner has ended
            report.setdefault("in_use_left", []).extend(report["in_use"])
            report["in_use"] = []
        else:
            try_later(side, report, still_gone, retry_for)
    return report


def _take_shortcut_again(side, ours, report):
    """The cleaner's own try at setup's startup shortcut, after the removal's (in the install lock):
    through THE ONE DELETE, only as its note's fingerprint says (read before the removal) and never
    while the removal record keeps it; held now -> in use, tried later with that same fingerprint."""
    path = str(ours["path"])
    try:
        kept = removal_record(side, live=False).get("kept") or {}
    except RecordUnreadable:
        return  # cannot tell now whether it is kept: not taken
    try:
        done = delete_one(Path(path), {"files": {path: ours["lnk"]}, "kept": kept})
    except OSError:
        report["in_use"].append(path)
        report.setdefault("in_use_sha", {})[path] = ours["lnk"]
        try:
            report["later_note"] = note_removal(side, report)
        except OSError:  # cannot be read or written now: the record stays as the removal wrote it
            report["later_note"] = ""
        return
    if not any(path in (report.get(k) or []) for k in ("removed", "changed", "unreadable")):
        note_outcome(report, path, done, {"kept": kept})


def shared_paths():
    """The files both sides use: they go only once both sides have left (no install record)."""
    return {str(ROOM / name) for name in CORE} | {str(PYTHON_NOTE), str(FORMAT_NOTE), str(ALLOW_NOTE),
                                                  str(SIDES_NOTE)}


def retry_in_use(report, still_gone):
    """One more try at what a program still held: in the install lock, only while the side is still
    gone, each file only as its round's first list has it (THE ONE DELETE: delete_one, with the removal
    record read here, its kept paths first), never read afresh; a folder only by an empty rmdir, after
    the files, and the round's folders left empty with it. False when it is time to stop trying: what
    still waits moves to in_use_left, and keeps its entry in the removal record (close_removal). A
    record that cannot be read now: nothing is tried, and it is tried again (True)."""
    shared = shared_paths()
    with install_lock():
        side = report.get("side")
        try:
            gone = still_gone()
            rec = record(strict=True)
            nobody = not rec["sides"] and (side not in SIDES or side_info(rec, other(side), strict=True) is None)
            first = removal_record(side, live=False) if side in SIDES else {}
        except RecordUnreadable:
            return True  # cannot tell now: try again, never taken as gone
        if not gone:
            report.setdefault("in_use_left", []).extend(report.pop("in_use"))
            report["in_use"] = []
            return False
        left, folders, refs = [], [], {}
        for p in report["in_use"]:
            part = private_part(p)  # THE LAST SIDE'S PYTHON: a copy set up or started anew is not taken
            again = copy_wanted_again(p, first)
            if part is not None and part.name not in refs:
                refs[part.name] = copy_referenced(part.name, None, first)
            said = {again, refs.get(part.name) if part is not None else "no"}
            if (p in shared or part) and not nobody or "yes" in said:
                report.setdefault("in_use_left", []).append(p)  # the other side came meanwhile: it uses it
                continue
            if "unsure" in said:
                left.append(p)  # cannot tell now: tried again next time
                continue
            if isinstance((report.get("in_use_sha") or {}).get(p), dict) or p in (first.get("folders") or []):
                folders.append(p)  # a folder: only once empty, after the files
                continue
            try:
                done = delete_one(Path(p), first)  # only as the first list has it, checked on each try
            except OSError:
                left.append(p)
                continue
            note_outcome(report, p, done, first)
        gone_now, held = empty_folders([*folders, *(first.get("folders") or [])], first)
        for f in gone_now:
            note_outcome(report, f, "removed", first)
        report["in_use"] = left + [f for f in folders if f in held]
    return True


# ---------------------------------------------------------------- the second side joins

def allow_note():
    """allow.json as (bots {side: id}, relay [side]): each side's own Bot, and the sides whose Bot
    answers the owner's slash commands for him (the manager runs with it)."""
    data = read_json(ALLOW_NOTE, {})
    bots = data.get("bots") if isinstance(data, dict) and isinstance(data.get("bots"), dict) else {}
    relay = data.get("relay") if isinstance(data, dict) and isinstance(data.get("relay"), list) else []
    return bots, [s for s in relay if isinstance(s, str)]


def write_allow(bots, relay):
    """allow.json whole. False (nothing written) when nothing is left for it: the caller takes it away."""
    relay = sorted({s for s in relay if s in bots})
    if not bots:
        return False
    write_json(ALLOW_NOTE, {"bots": bots, "relay": relay, "when": now()} if relay else {"bots": bots, "when": now()})
    return True


# The owner's config.json relay_bots: the programs never change it on their own (only the setup
# panel, on his press). When a side leaves without the panel (its plugin taken out of its app), the
# ids there that were that side's Bot are noted for him: the next status or check asks whether to
# take them out. Only a prompt: nothing reads it to decide what counts.

def config_relays():
    """config.json's relay_bots ids (an unreadable file: none)."""
    cfg = read_json(ROOM / "config.json", {})
    listed = cfg.get("relay_bots") if isinstance(cfg, dict) else None
    return [str(x) for x in listed] if isinstance(listed, list) else []


def side_bots_known(side):
    """{id: how it is known} for every Bot a record still shows to be this side's: sides.json,
    allow.json, the token check setup made, and the owner's own entry in config.json."""
    app = APP_NAME[side]
    own = read_json(ROOM / "config.json", {})
    own = own.get("sides") if isinstance(own, dict) else None
    own = own.get(side) if isinstance(own, dict) and isinstance(own.get(side), dict) else {}
    found = {}
    for bot, how in ((own.get("bot_id"), f"config.json 的 sides 寫著它是 {app} 的機器人"),
                     (read_json(STATE / f"setup-token-{side}.json", {}).get("bot_id"), f"設定時核對金鑰，是 {app} 的機器人"),
                     (allow_note()[0].get(side), f"allow.json 記著它是 {app} 的機器人"),
                     ((setup_sides().get(side) or {}).get("bot_id"), f"sides.json 記著它是 {app} 的機器人")):
        if re.fullmatch(r"\d{15,22}", str(bot or "")):
            found[str(bot)] = how
    return found


def relay_bots_of(side):
    """config.json relay_bots ids this side's records show were its Bot: {id: {side, from}}."""
    known = side_bots_known(side)
    return {i: {"side": side, "from": known[i]} for i in config_relays() if i in known}


def relay_ask():
    """The note: {id: {side, from, when}}, only entries that look like ids."""
    data = read_json(RELAY_ASK, {})
    ids = data.get("ids") if isinstance(data, dict) and isinstance(data.get("ids"), dict) else {}
    return {str(k): v for k, v in ids.items() if re.fullmatch(r"\d{15,22}", str(k)) and isinstance(v, dict)}


def write_relay_ask(ids):
    """The note whole; taken away once nothing is left in it."""
    if ids:
        STATE.mkdir(parents=True, exist_ok=True)
        tmp = RELAY_ASK.with_name(f"{RELAY_ASK.name}.{os.getpid()}.tmp")
        tmp.write_bytes(json.dumps({"ids": ids, "when": now()}, ensure_ascii=False, indent=1).encode("utf-8"))
        retry(lambda: os.replace(tmp, RELAY_ASK))
    elif RELAY_ASK.exists():
        retry(RELAY_ASK.unlink)


def ask_about_relays(found):
    """The background cleanup's note of `found` (relay_bots_of, read before the side went); config.json
    itself is not touched. In the install lock. Returns the ids noted."""
    if found:
        write_relay_ask({**relay_ask(), **{i: dict(e, when=now()) for i, e in found.items()}})
    return sorted(found)


def allow_bot(side, bot, guild=None, relay=None):
    """Setup: let the other side's programs take this side's Bot. Only this side's own entry in
    allow.json is written; config.json (the owner's) is not touched. `relay` True: this side's Bot
    answers the owner's slash commands for him (False: no longer; None: as it was). The relay means
    the side's Bot, so it follows a switch. A side set up for another Discord server than the one
    already here stops: the owner decides which one."""
    if not re.fullmatch(r"\d{15,22}", str(bot or "")):
        return False, f"機器人編號不對：{bot}"
    here = read_json(ROOM / "config.json", {}).get("guild")
    if guild and here and str(guild) != str(here):
        return False, (f"這台的共用設定用的是 Discord 伺服器 {here}，這一邊設定的是 {guild}。"
                       "兩邊要在同一個伺服器；先停下，請決定用哪一個。")
    with install_lock():
        bots, sides = allow_note()
        want = sides if relay is None else [s for s in sides if s != side] + ([side] if relay else [])
        if bots.get(side) == str(bot) and set(want) == set(sides):
            return True, ""
        bots[side] = str(bot)
        write_allow(bots, want)
    return True, f"{side} 的機器人 {bot} 加進了允許名單（另一邊收得到它的訊息）。"


def place_helper(side, on, timeout=120):
    """THE HELPER ON EITHER SIDE: the helper's file put on `side`'s install record (on), or taken off
    it, by that side's own ensure (it knows its own files and version). From the other side's plugin:
    that plugin's plugin_life.py, windowless. (ok, what it said). A plugin of that side that does not
    carry the helper (older than D2) cannot take it: said so, nothing done."""
    import subprocess
    b = bundle_or_none()
    if b and b["side"] == side:
        return ensure(side, with_manager=on)
    theirs = mine_of(record(), side)
    if not theirs:
        return (not on), f"{APP_NAME[side]} 這一邊還沒裝在這台。"
    life = Path(theirs["root"]) / "lib" / "plugin_life.py" if theirs.get("root") else None
    if life is None or not life.is_file():
        return False, f"找不到 {APP_NAME[side]} 外掛的安裝程式（{life}）。"
    if on and HELPER not in (read_json(life.parent / "bundle.json", {}).get("files") or {}):
        return False, f"{APP_NAME[side]} 的外掛還是舊版，沒有帶常駐小程式；先把它更新到這一版。"
    args = [sys.executable, "-I", "-B", str(life), "ensure", "--side", side,
            "--with-manager" if on else "--without-manager"]
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, type(exc).__name__
    return r.returncode == 0, (r.stdout + r.stderr).strip()[:300]


# ---------------------------------------------------------------- running a program for a hook

def run(side, program, args):
    allowed = set(CORE) | set(OWN[side])
    if program not in allowed:
        sys.stderr.write(f"不能用 run 執行 {program}（只能：{'、'.join(sorted(allowed))}）。\n")
        return 2
    next_of_ours(tidy=False)  # a removal's App part left waiting (THE APP CONFIRM); never breaks the hook
    try:
        ok, _ = ensure(side, wait=HOOK_LOCK_WAIT, program=program)
    except (OSError, RuntimeError, SystemExit) as exc:  # never break the conversation's hook
        ok = False
        try:
            say_problem(side, f"準備程式時出錯：{exc}")
        except OSError:
            pass
    target = ROOM / program
    if not ok or not target.is_file():
        return 0
    sys.argv = [str(target)] + list(args)
    sys.path.insert(0, str(ROOM))
    try:
        runpy.run_path(str(target), run_name="__main__")
    except SystemExit as exc:
        code = exc.code
        if code is None or isinstance(code, int):
            return code or 0
        sys.stderr.write(str(code) + "\n")
        return 1
    return 0


# ---------------------------------------------------------------- status

def status(side):
    b = bundle()
    rec = record()
    core = core_info(ROOM)
    mine = mine_of(rec, side)
    return {
        "side": side, "plugin_version": b["version"], "plugin_build": build_of(b), "plugin_root": str(PLUGIN),
        "room": str(ROOM),
        "set_up": (ROOM / "config.json").is_file(),
        "python": PYTHON_NOTE.read_text("ascii", errors="replace").strip() if PYTHON_NOTE.is_file() else None,
        "core": None if core is None else {k: core[k] for k in ("version", "build", "api", "format")},
        "core_held": rec.get("core_held"),
        "sides": {s: side_info(rec, s) for s in SIDES},
        "problem": read_json(problem_path(side), {}).get("text"),
        "this_plugin_on_record": same_place(mine.get("root"), PLUGIN),
        "newer_on_record": newer_on_record(side, b, rec),
    }


# ---------------------------------------------------------------- what the programs made on Discord

def _room_module(name):
    """A program in the shared folder, imported (for the Discord calls and this side's token)."""
    if str(ROOM) not in sys.path:
        sys.path.insert(0, str(ROOM))
    import importlib
    return importlib.import_module(name)


def side_token(side):
    try:
        if side == "codex":
            return _room_module("ai_room_codex").token_for("codex")
        return _room_module("ai_room").token_for("claude")
    except Exception:
        return ""


HELPER_PATH = re.compile(r"/applications/\d+/guilds/\d+/commands(?:/\d+)?(?:\?with_localizations=true)?"
                         r"|/guilds/\d+/roles/\d+")


def discord_call(side, token, method, path, body=None):
    """The Codex Bot goes through the Codex program's own limits (only the room's channels), as it
    does everywhere else; the Claude Bot through the core. What the always-on helper made with the
    Codex Bot when it ran on that side (D2: its slash commands, the name-tag roles) goes as the helper
    itself made it, through the core: only those paths."""
    if side == "codex" and not HELPER_PATH.fullmatch(path):
        return _room_module("ai_room_codex").scoped_api(token, method, path, body)
    return _room_module("ai_room").api(token, method, path, body)


def manager_commands():
    """{name: definition} of the manager's slash commands, as it sends them (kind 1), read from its
    program (not run)."""
    import ast
    try:
        tree = ast.parse((ROOM / "ai_room_manager.py").read_text("utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "COMMANDS" for t in node.targets):
                return {str(c["name"]): {"type": 1, **c} for c in ast.literal_eval(node.value)
                        if isinstance(c, dict) and c.get("name")}
    except (OSError, SyntaxError, ValueError, TypeError, KeyError):
        pass
    return {}


COMMAND_SERVER_FIELDS = {"id", "application_id", "guild_id", "version", "name_localized", "description_localized"}
COMMAND_DEFAULTS = {"type": (1,), "default_permission": (True,), "dm_permission": (True,), "nsfw": (False,),
                    "contexts": (None, [0]), "integration_types": (None, [0])}  # as a guild command has them unset


def command_shape(c):
    """The whole definition of a slash command, as one text: every field Discord keeps for it, at
    any depth, except the ones Discord assigns and the ones left at what they are when unset. A
    copy of the manager's command_shape, which decides at registration which commands are its own:
    a removal must judge as it did (a test checks the two agree)."""
    def unset(v):
        return v is None or v is False or v == "" or v == [] or v == {}

    def plain(v):
        if isinstance(v, dict):
            v = {k: plain(x) for k, x in v.items() if k not in COMMAND_SERVER_FIELDS}
            return {k: x for k, x in v.items() if not unset(x)}
        return [plain(x) for x in v] if isinstance(v, list) else v
    c = dict(c)
    for key, defaults in COMMAND_DEFAULTS.items():
        if key in c:
            value = c.pop(key)
            if value not in defaults:
                c[key] = repr(value)  # kept even when false (default_permission: false is not unset)
    return json.dumps(plain(c), sort_keys=True, ensure_ascii=False)


def discord_plan(side, last, mine):
    """(method, path, body, what) for what this side of this computer made on Discord: its roster
    message; the helper's slash commands this side's Bot holds (helper_commands_plan), never the Bot's
    whole list; and, only from the side config.json says keeps them (manage_roles, the helper's side)
    and only when it is the last to go (rule 6: they stay while the other side may still be called
    by them), the name-tag roles this computer made. Roles left behind and calls that fail are
    reported for the owner to remove by hand."""
    cfg = read_json(ROOM / "config.json", {})
    guild, plan, kept = cfg.get("guild"), [], []
    roster = read_json(STATE / f"roster-msg-{side}.json", {}).get("id")
    if roster and cfg.get("roster_thread"):  # OWN_NOTE: deleted once it is seen to be this side's own
        plan.append(("OWN_NOTE", f"/channels/{cfg['roster_thread']}/messages/{roster}", None, "名冊串裡這台這一邊的那則"))
    made = read_json(STATE / "roles-sync.json", {}).get("made")
    made = made if isinstance(made, dict) else {}
    if made and not last:
        kept.append(f"這台建的身分組 {len(made)} 個（另一邊還會被它們叫醒，等最後一邊移除時才清）")
    for role, name in made.items() if last else ():
        if cfg.get("manage_roles") == side and guild:  # the side whose Bot keeps them (the helper's)
            plan.append(("DELETE", f"/guilds/{guild}/roles/{role}", None, f"這台建的身分組「{name}」"))
        else:  # roles are kept by the helper's side only; this Bot never touched them
            kept.append(f"這台建的身分組「{name}」（常駐小程式那一邊的機器人管的，這一邊的機器人不動身分組；"
                        "要刪請到伺服器設定 → 身分組手動刪）")
    app = side_entry(side).get("bot_id")
    if app and guild:
        plan += helper_commands_plan(side, app, guild, mine)
    return plan, kept


def helper_commands_plan(side, app, guild, mine):
    """The helper's slash commands this side's Bot holds in the server (D2: either side's Bot, while
    the helper ran there): one by one by the ids it wrote down (commands-<side>.json, for this Bot and
    this server only), never the Bot's whole list; an older Claude manager that wrote none down: its
    own commands by name. Also what a move of the helper takes from the side it leaves."""
    plan = []
    base = f"/applications/{app}/guilds/{guild}/commands"
    noted = read_json(STATE / f"commands-{side}.json", {})
    ids = noted.get("ids") if str(noted.get("app")) == str(app) and str(noted.get("guild")) == str(guild) else None
    if isinstance(ids, dict):  # written down by the manager: exactly these (none, when it made none)
        plan += [("DELETE", f"{base}/{cid}", None, f"斜線指令 /{name}") for name, cid in ids.items()]
    elif side == "claude":
        older = (ROOM / "ai_room_manager.py").is_file() and helper_side() in (None, "claude")
        if mine.get("manager") or older:  # 1.9.x wrote none down (not the Codex side's helper file)
            names = manager_commands()
            if names:
                plan.append(("BY_NAME", base, names, "常駐小程式的斜線指令（照名稱找："
                             + "、".join("/" + n for n in names) + "）"))
    return plan


def take_helper_commands(side, noted_only=False):
    """THE HELPER ON EITHER SIDE: the helper's slash commands `side`'s Bot holds (helper_commands_plan:
    by the ids it wrote down, for that Bot and this server), deleted one by one when the helper moves
    away from that side, is turned off, or a move back is undone. What could not be deleted stays
    written down for the next try (setup's 「清掉舊的斜線指令」). `noted_only`: by the ids written
    down and nothing else, never an older manager's by name (a failed move's go-back, a side other
    than the one the helper leaves, the tidy). {"done": [...], "failed": [...], "kept": [...]}"""
    cfg = read_json(ROOM / "config.json", {})
    guild, app = (cfg.get("guild") if isinstance(cfg, dict) else None), side_entry(side).get("bot_id")
    out = {"done": [], "failed": [], "kept": []}
    if not (guild and app):
        return out
    plan = helper_commands_plan(side, app, guild, mine_of(record(), side))
    if noted_only:
        plan = [step for step in plan if step[0] != "BY_NAME"]
    token = side_token(side) if plan else ""
    gone = set()
    for method, path, body, what in plan:
        if not token:
            out["failed"].append(f"{what}：讀不到這一邊的金鑰")
            continue
        if method == "BY_NAME":  # an older manager wrote no ids down: its own commands, nothing else
            listed, why = _discord_once(side, token, "GET", path + "?with_localizations=true", None)
            if why:
                out["failed"].append(f"{what}：{why}")
                continue
            for c in listed if isinstance(listed, list) else []:
                if isinstance(c, dict) and c.get("id") and c.get("name") in body:
                    if command_shape(c) != command_shape(body[c["name"]]):
                        out["kept"].append(f"同名的指令 {c['name']}（不是常駐小程式建的，沒刪）")
                        continue
                    _, why = _discord_once(side, token, "DELETE", f"{path}/{c['id']}", None)
                    (out["failed"] if why else out["done"]).append(f"/{c['name']}" + (f"：{why}" if why else ""))
            continue
        _, why = _discord_once(side, token, method, path, body)
        if why:
            out["failed"].append(f"{what}：{why}")
        else:
            out["done"].append(what.replace("斜線指令 ", ""))
            gone.add(path.rsplit("/", 1)[1])
    noted_path = STATE / f"commands-{side}.json"
    noted = read_json(noted_path, {})
    if isinstance(noted.get("ids"), dict) and gone:
        left = {n: i for n, i in noted["ids"].items() if str(i) not in gone}
        if left:
            write_json(noted_path, dict(noted, ids=left))
        else:
            retry(noted_path.unlink)
    return out


GONE = object()  # Discord says it is not there (404): nothing left to take away


def _discord_once(side, token, method, path, body):
    """(answer, None), (GONE, None) or (None, why). Waits once for a rate limit."""
    for attempt in range(2):
        try:
            return discord_call(side, token, method, path, body), None
        except Exception as exc:
            wait = getattr(exc, "wait", None)
            if wait is not None and attempt == 0:
                time.sleep(min(float(wait), 10.0))
                continue
            if "Discord 404" in str(exc):
                return GONE, None
            return None, str(exc)[:160]
    return None, "rate limited"


def side_bot(side):
    """The id of this side's Bot, as its own program has it: by the shared settings (side_entry);
    the Codex program's give it from its connector where those do not (ai_room_codex.config).
    "" when it cannot be told."""
    bot = side_entry(side).get("bot_id")
    if not bot and side == "codex":
        try:
            sides = _room_module("ai_room_codex").config().get("sides")
            bot = (sides.get("codex") or {}).get("bot_id") if isinstance(sides, dict) else None
        except (Exception, SystemExit):
            bot = None
    return str(bot or "")


def roster_note_head(side):
    """What this computer's roster note of `side` begins with, as the core writes it (publish_roster)."""
    cfg = read_json(ROOM / "config.json", {})
    return f"[{cfg.get('machine', '本機') if isinstance(cfg, dict) else '本機'}-{side}-名冊]→"


def roster_note_ours(side, token, path):
    """THE ROSTER NOTE, ITS OWN ONLY: whether the note written down for `side` is the one this side
    of this computer posted. The id may be another computer's (the shared folder copied here, a
    backup restored), and it used to be deleted as it stood. ("ours", None) once Discord shows that
    message (by its own id), in the roster thread, by this side's Bot, under this computer's and side's header;
    ("gone", None): Discord has no such message; ("kept", why): another's, or what Discord showed
    does not tell; (None, why): Discord could not be asked now. Anything but "ours" is not deleted."""
    bot = side_bot(side)
    if not bot:
        return "kept", "設定裡沒有這一邊機器人的編號，分不出那一則是不是這台貼的"
    note, why = _discord_once(side, token, "GET", path, None)
    if why:
        return None, why
    if note is GONE:
        return "gone", None
    if not isinstance(note, dict):
        return "kept", "Discord 回的不是一則訊息，核對不了那一則是不是這台貼的"
    thread, noted = path.split("/")[2], path.rsplit("/", 1)[1]
    if str(note.get("id") or "") != noted or str(note.get("channel_id") or "") != thread:
        # what was shown says itself which message it is and where: nothing is taken from the path
        return "kept", "Discord 回的不是名冊串裡記下的那一則，核對不了"
    author = note.get("author")
    if str((author if isinstance(author, dict) else {}).get("id") or "") != bot:
        return "kept", "那一則不是這一邊的機器人貼的"
    if not str(note.get("content") or "").startswith(roster_note_head(side)):
        return "kept", "那一則的開頭不是這台這一邊的名冊"
    return "ours", None


def discord_cleanup(side, last, mine, dry_run):
    plan, kept = discord_plan(side, last, mine)
    out = {"done": [], "failed": [], "kept": kept}
    if dry_run or not plan:
        out["planned"] = [what for *_, what in plan]
        return out
    token = side_token(side)
    gone_roles = []
    for method, path, body, what in plan:
        if not token:
            out["failed"].append(f"{what}：讀不到這一邊的金鑰")
            continue
        if method == "BY_NAME":  # an older manager wrote no ids down: its own commands, nothing else
            listed, why = _discord_once(side, token, "GET", path + "?with_localizations=true", None)  # whole
            if why:
                out["failed"].append(f"{what}：{why}")
                continue
            for c in listed if isinstance(listed, list) else []:
                if not (isinstance(c, dict) and c.get("id") and c.get("name") in body):
                    continue
                if command_shape(c) != command_shape(body[c["name"]]):
                    out["kept"].append(f"同名的指令 {c['name']}（種類、說明或參數跟常駐小程式的不同，不是它建的，沒刪）")
                    continue
                answer, why = _discord_once(side, token, "DELETE", f"{path}/{c['id']}", None)
                name = f"斜線指令 /{c['name']}"
                if why:
                    out["failed"].append(f"{name}：{why}")
                else:
                    out["done"].append(name + ("（已經不在）" if answer is GONE else ""))
            continue
        if method == "OWN_NOTE":
            whose, why = roster_note_ours(side, token, path)
            if whose == "gone":
                out["done"].append(what + "（已經不在）")
            elif whose is None:
                out["failed"].append(f"{what}：現在核對不了是不是這台貼的（{why}），沒刪")
            elif whose != "ours":
                out["kept"].append(f"{what}：{why}，沒刪（要刪請到名冊串手動刪）")
            if whose != "ours":
                continue
            method = "DELETE"
        answer, why = _discord_once(side, token, method, path, body)
        if why:
            out["failed"].append(f"{what}：{why}")
            continue
        out["done"].append(what + ("（已經不在）" if answer is GONE else ""))
        if "/roles/" in path:
            gone_roles.append(path.rsplit("/", 1)[1])
    if gone_roles:
        sync = read_json(STATE / "roles-sync.json", {})
        if isinstance(sync.get("made"), dict):
            for role in gone_roles:
                sync["made"].pop(role, None)
            write_json(STATE / "roles-sync.json", sync)
    return out


# ---------------------------------------------------------------- taking a side away

def side_state_names(side):
    """Names directly under state/ that belong to one side only (rule 4)."""
    if not STATE.is_dir():
        return []
    mine = re.compile(rf"(^|-){side}(\.|$)|^{side}-")
    names = {p.name for p in STATE.iterdir() if mine.search(p.name)}
    names |= {n for n in {"claude": (), "codex": ("idle",)}[side] if (STATE / n).exists()}
    # The helper's lock, log and heartbeat: of the side that runs it (Claude's when none does, as before)
    names |= {n for n in HELPER_NAMES if (STATE / n).exists()} if side == (helper_side() or "claude") else set()
    names -= {f"plugin-{side}.json"}  # the roster files go too: uninstall takes the message away first
    names -= {in_use_note(side).name}  # the removal record: written over, or closed, by the removal itself
    names -= {f"removed-{side}.json"}  # written last by every removal, for the always-on programs: it stays
    return sorted(names)


# THE ONE DELETE (B1F15): one function deletes a file for a removal, delete_one, and only when all
# three hold:
#   (a) the round's first list has it (`files` in its removal record: path -> the SHA-256 the file had
#       then, or the ones it may have; list_round): a program file with its install record's SHA, the
#       shared core with the SHAs known for it, setup's startup shortcut with its note's, a state, note
#       or conversation file with its SHA as read in the install lock just before the round's first
#       delete. The list is written into the round's record and confirmed there before that delete,
#       and no later step or retry of the round reads it afresh. An older build's record that waits
#       for a folder by its fingerprint reads as that list, each file in it with its SHA (normal);
#   (b) its whole content now is one of those SHAs (checked right before each try, retry's check);
#   (c) it is not kept: no path in the record's `kept` is it or a folder above it (covered). `kept` is
#       carried from round to round and wins in every one, even when a new reading matches.
# A file there now that the list does not have (added since, or whose owner is not clear) stays, and
# the report lists it (`added`). Folders never go by a fingerprint: after the files, the folders the
# list names go only by an empty rmdir, deepest first (empty_folders); one that holds anything stays.
# uninstall, later, cleanup and retry_in_use all decide through delete_one; the cleaner's own try at
# setup's shortcut too, with the note's fingerprint, and THE LAST TIDY's leftovers, each with the one
# SHA it is expected to have (clear_leftovers). A file a program holds (it cannot even be read
# now) is in use, never changed (THE RULE at file_state): delete_one raises PermissionError for it,
# and it waits with the same entry of the list. Every other delete in this file is one of a short
# named list (tests/test_plugins.py checks it): a note only this program writes (the install record,
# the removal record, a claim, relay-ask, a problem note, a tmp file this same run made), the ZIP of a
# finished Python copy, a program file a new setup no longer wants (as its record's SHA says).

def covered(path, kept):
    """THE ONE DELETE's (c): the path in `kept` that is `path` or a folder above it; None when none."""
    path = Path(path)
    return next((k for k in kept or {} if path == Path(k) or Path(k) in path.parents), None)


def delete_one(path, first, dry_run=False):
    """THE ONE DELETE: remove the file at `path` only as the round's first list `first` ({"files",
    "kept"}: normal, list_round) has it. "removed" (also when it is gone already), "changed" or
    "unreadable" (kept, the owner's from now on), "kept" (a kept path is it or above it), "added" (there
    and not on the list: it stays) or "gone" (neither listed nor there; a dry run: listed, not there).
    A dry run tells what it would do and deletes nothing. Raises PermissionError while a program holds
    it: it waits, as listed."""
    key = str(path)
    if covered(key, first.get("kept")):
        return "kept"
    files = first.get("files") or {}
    if key not in files:
        return "gone" if path_state(path) == "absent" else "added"
    expect = files[key]
    if not digests(expect):  # nothing to check it by: kept, never taken unchecked
        return "removed" if path_state(path) == "absent" else "unreadable"

    def check():  # right before each try
        now = file_state(path, expect)
        if now == "held":  # cannot be read now: retry tries again, then it waits like a held file
            raise PermissionError(f"held so it cannot be read: {path}")
        return "" if now == "same" else now
    if dry_run:
        try:
            return "gone" if path_state(path) == "absent" else check() or "removed"
        except PermissionError:
            return "removed"  # held now: removed once it is let go, as listed
    try:
        retry(Path(path).unlink, check=check)
    except CheckFailed as no:
        return "removed" if no.why == "gone" else no.why
    except FileNotFoundError:
        pass
    return "removed"


def empty_folders(folders, first, dry_run=False):
    """THE ONE DELETE's folder step, after the files: each of `folders`, deepest first, goes only by an
    empty rmdir, never by a fingerprint; one that is kept, or inside a kept path, is not touched; one
    that holds anything stays, unlisted. (removed, held): held are empty ones a program holds open, or
    that cannot be looked at now (they wait, and go the same way). A dry run removes nothing."""
    removed, held = [], []
    if dry_run:
        return removed, held
    for folder in sorted({str(f) for f in folders}, key=lambda f: len(Path(f).parts), reverse=True):
        path = Path(folder)
        found = path_state(path)
        if found == "absent" or covered(folder, first.get("kept")):
            continue
        if found == "unsure":
            held.append(folder)
            continue
        if path.is_symlink() or not path.is_dir():
            continue  # not a folder now: nothing here goes by this step
        try:
            retry(path.rmdir)  # only an empty one goes
        except FileNotFoundError:
            continue
        except PermissionError:
            held.append(folder)  # held open (or refused): tried again later, the same way
            continue
        except OSError:
            continue  # not empty: what is in it stays
        removed.append(folder)
    return removed, held


NOTES = (ALLOW_NOTE, SIDES_NOTE, PYTHON_NOTE, ROOM_SETUP, FORMAT_NOTE)  # the shared notes a removal may take


def side_files(side, ids=(), by_name=True):
    """What this side has under state/ now: by name (rule 4: a file directly under state/ named for it,
    and everything inside a folder so named; not when `by_name` is False) and by its conversations
    `ids` (the files below state/ whose names hold one of them: inbox/<id>.jsonl, read/<id>.json, ...).
    (files, folders, unlisted): a folder that cannot be listed now is unlisted, nothing in it found."""
    files, folders, unlisted = set(), set(), set()

    def walk(path):
        if path.is_symlink() or not path.is_dir():
            files.add(str(path))
            return
        folders.add(str(path))
        try:
            for p in path.rglob("*"):
                (folders if p.is_dir() and not p.is_symlink() else files).add(str(p))
        except OSError:
            unlisted.add(str(path))
    for name in side_state_names(side) if by_name else ():
        walk(STATE / name)
    ids = {str(i) for i in ids}
    if ids and STATE.is_dir():
        try:
            found = [p for p in STATE.rglob("*") if p.parent != STATE
                     and (SESSION_ID.search(p.name) or [None])[0] in ids]
        except OSError:
            found = []
            unlisted.add(str(STATE))
        for path in found:
            walk(path)
    return sorted(files), sorted(folders - unlisted), sorted(unlisted)


def side_sessions(side):
    """The ids of this side's conversations on the shared registry now."""
    sessions = read_json(ROOM / "registry.json", {}).get("sessions")
    sessions = sessions if isinstance(sessions, list) else []
    return sorted({str(s.get("session")) for s in sessions if isinstance(s, dict) and s.get("side") == side})


class BatchUnwritten(Exception):
    """THE BATCH FIRST: the removal record could not take the batch; the registry was not touched."""


def drop_conversations(side, dry_run, first, listing):
    """THE BATCH FIRST (B1F15): take this side's conversations off the shared registry only once the
    round's removal record has them. In the core's registry lock, before the registry is written, the
    batch (the ids the round's record has, `first`, and this side's ids on the registry now) is written
    into the record and read back; `first` takes it too. `listing`: this run made the round's first
    list: the files each new one has below state/ (by its id, as they are now) go on it with the batch
    (THE ONE DELETE: they go as listed). A retry never claims what its list lacks: a conversation that
    joins the batch then is taken off the registry, its files stay (added). A removal that ends after
    the registry finds the whole batch again by the record. When the record cannot be written (or the
    registry read), the registry is untouched: BatchUnwritten. Returns (how many, the batch as the record has it); a dry
    run writes nothing."""
    reg_path = ROOM / "registry.json"
    on_registry = side_sessions(side)
    if dry_run or not on_registry:  # a dry run writes nothing; none there: nothing to take off (one joining later stays)
        ids = sorted({*map(str, first["sessions"]), *on_registry})
        return len(ids), ids
    with FileLock("registry.lock", 10, "名冊正在被別的對話更新，請稍後再移除一次。"):
        try:  # read for certain: what is written back is the registry as it is, less this side
            data = json.loads(retry(lambda: reg_path.read_text("utf-8-sig")))
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError) as exc:  # nothing written: the round stops as when the record cannot be
            raise BatchUnwritten(f"名冊現在讀不到：{exc}") from exc
        sessions = data.get("sessions") if isinstance(data, dict) and isinstance(data.get("sessions"), list) else []
        mine = [s for s in sessions if isinstance(s, dict) and s.get("side") == side]
        batch = sorted({*map(str, first["sessions"]), *(str(s.get("session")) for s in mine)})
        new = [i for i in batch if i not in first["sessions"]]
        if new:
            files, folders = side_files(side, new, by_name=False)[:2] if listing else ([], [])
            for path in files:
                if path not in first["files"] and not covered(path, first["kept"]) and path_state(path) != "absent":
                    first["files"][path] = file_sha(path)
            first.update(folders=sorted({*first["folders"], *folders}), sessions=batch)
            try:
                write_record(side, record_of(side, first))
            except OSError as exc:
                raise BatchUnwritten(exc) from exc
        if mine:
            data["sessions"] = [s for s in sessions if not (isinstance(s, dict) and s.get("side") == side)]
            write_json(reg_path, data)
    return len(batch), batch


def shortcut_note(side):
    """Setup writes down the startup shortcut it made for a side: its path, target and arguments."""
    return STATE / f"startup-{side}.json"


# Setup writes its startup shortcut the way it makes anything real: the intent first, then the act,
# then "done". The note (startup-<side>.json) keeps the shortcut setup wrote last ({path, target,
# args, lnk}: lnk is the SHA-256 of the whole .lnk file as written) and, while one is being written,
# `intent`: {id, path, target, args, lnk (the new file's SHA-256), was (the old file's, or None)}.
# A shortcut is setup's only while its whole file has one of these two fingerprints: an edit of any
# field (target, arguments, the start-in folder, ...) makes it the owner's, never removed or rewritten.

def _expectation(entry):
    """{path, target, args, lnk} when `entry` is a well-formed expectation of a shortcut in the
    startup folder, else None."""
    if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) for k in ("path", "target", "args", "lnk")):
        return None
    path = Path(entry["path"])
    if path.suffix.lower() != ".lnk" or not same_place(path.parent, STARTUP) \
            or not re.fullmatch(r"[0-9a-f]{64}", entry["lnk"]):
        return None
    return {k: entry[k] for k in ("path", "target", "args", "lnk")}


def shortcut_entries(side, strict=False):
    """The expectations the note holds: the intent under way first, then the one written last.
    `strict` (a removal): a note that cannot be read now raises RecordUnreadable."""
    note = (read_record(shortcut_note(side), shortcut_shape) or {}) if strict else read_json(shortcut_note(side), {})
    return [e for e in (_expectation(note.get("intent")), _expectation(note)) if e]


def shortcut_entry(side):
    """The shortcut setup wrote last as its note says ({path, target, args, lnk}), or None."""
    return _expectation(read_json(shortcut_note(side), {}))


# THE RULE for every check before a removal (B1F8): three answers, never two. A file is the same
# as expected (removed), changed (a real comparison of content read now says so: kept, 「改過，留著」),
# or cannot be read or removed just now (a program holds it: in_use, 「使用中，之後再清」, its expectation
# and record kept, tried again later with that same expectation). "Not the same" is not "changed".
# The checks before removing, and how each tells the three apart (file_state):
#   _uninstall_locked: a program file against its record's SHA; a core file against the known SHAs;
#     the startup shortcut (our_shortcut, or held_shortcut when it cannot be read now).
#   delete_one / empty_folders: each try's check; a folder held open is in use, not changed.
#   retry_in_use: delete_one with the round's first list, as its removal record has it.
#   _cleanup: the shortcut, through delete_one. plugin_setup.replace_unchanged: a held shortcut is
#     waited for, never taken as the owner's edit.

def file_sha(path):
    """The SHA-256 of a whole file, or None when there is none or it cannot be read now.
    None means unreadable now, never changed: compare with file_state, not with !=."""
    try:
        return sha(path) if Path(path).is_file() else None
    except OSError:
        return None


def digests(expect):
    """The whole-file SHA-256s an expectation allows: one, or a list of them (JSON keeps both)."""
    many = [expect] if isinstance(expect, str) else expect if isinstance(expect, list) else []
    return [d for d in many if isinstance(d, str) and re.fullmatch(r"[0-9a-f]{64}", d)]


def file_state(path, expect):
    """How the file at `path` compares with `expect` (see digests): "same"; "changed" (read now and
    not one of them, or no longer a plain file); "held" (there, but a program holds it so it cannot
    be read now); "unreadable" (it cannot be read for another reason); "gone"."""
    path = Path(path)
    found = path_state(path)
    if found == "absent":
        return "gone"
    if found == "unsure":
        return "held"  # cannot tell now: waits like a held file, with its expectation
    if path.is_symlink() or not path.is_file():
        return "changed"
    try:
        return "same" if sha(path) in digests(expect) else "changed"
    except PermissionError:
        return "held"
    except OSError:
        return "unreadable"


def still_ours(entry):
    """The shortcut is there, byte for byte as setup wrote it (its fingerprint on record)."""
    return bool(entry) and entry.get("lnk") is not None and file_sha(entry["path"]) == entry["lnk"]


def note_shortcut(side, data):
    write_json(shortcut_note(side), data)


def shortcut_intent(side, intent):
    """Write down the shortcut about to be written (before it is). An earlier intent never finished
    stays by its id in `past`, for the record only. Raises OSError: then nothing is written."""
    note = read_json(shortcut_note(side), {})
    old = note.get("intent")
    past = [p for p in note.get("past") or [] if isinstance(p, str)][-19:]
    if isinstance(old, dict) and isinstance(old.get("id"), str):
        past.append(old["id"])
    note.update(intent=intent, past=past)
    note_shortcut(side, note)


def settle_shortcut(side):
    """Rule 1 for the startup shortcut (see plugin_setup's four rules): the intent under way whose new
    file is in place (its whole-file fingerprint) is completed ("done") before the shortcut is looked
    at or a new intent written, so no new intent pushes it aside. One whose file is not in place never
    replaced anything (or the owner changed it since) and stays by its id only. True when one was
    completed; raises OSError when its "done" cannot be written."""
    intent = read_json(shortcut_note(side), {}).get("intent")
    entry = _expectation(intent)
    if not (entry and isinstance(intent.get("id"), str) and still_ours(entry)):
        return False
    shortcut_done(side, intent)
    return True


def shortcut_done(side, intent):
    """The shortcut of `intent` is in place: it becomes the one written last."""
    note = read_json(shortcut_note(side), {})
    past = [p for p in note.get("past") or [] if isinstance(p, str)][-19:] + [intent["id"]]
    note_shortcut(side, {**{k: intent[k] for k in ("path", "target", "args", "lnk")}, "when": now(), "past": past})


def shortcut_mark(side):
    """What setup writes in its startup shortcut's description: nobody types it by hand."""
    return f"[ai-room-setup:startup:{side}]"


def startup_args(side):
    """The arguments setup's startup shortcut may hold for a side (after Python): the manager's,
    or this side's collector's."""
    import subprocess
    serve = ["-B", str(ROOM / "ai_room_codex.py"), "serve"] if side == "codex" else         ["-B", str(ROOM / "ai_room.py"), "serve", "--side", side]
    return {subprocess.list2cmdline(a) for a in (["-B", str(ROOM / "ai_room_manager.py")], serve)}


def marked_ours(side, path):
    """{path, target, args} when the shortcut at `path` says by itself it was made by setup for this
    side: our marker in its description, Python as its target, one of our programs as its arguments.
    Only ever used to leave such a shortcut out of the old way's list (never taken as the old way's);
    it never makes a shortcut setup's own to rewrite or remove (our_shortcut's fingerprints do)."""
    link = read_link(path)
    if not link or not link["target"] or shortcut_mark(side) not in link["name"]:
        return None
    if not PYTHON_EXE.match(Path(link["target"].replace("\\", "/")).name) or link["args"] not in startup_args(side):
        return None
    return {"path": str(path), "target": link["target"], "args": link["args"]}


def our_shortcut(side, strict=False):
    """The startup shortcut setup wrote for a side and nobody changed since, or None: the one whose
    whole file has the fingerprint its note expects (the intent under way, whose file may be in place
    though "done" could not be written; else the one written last). Nothing else is recognised:
    not by its name, its description or its target. One the owner made, or changed, is his.
    `strict`: see shortcut_entries."""
    for entry in shortcut_entries(side, strict):
        if still_ours(entry):
            return entry
    return None


def held_shortcut(side, strict=False):
    """When no shortcut is ours now only because a program holds one so it cannot be read: {path,
    lnk: [the fingerprints its note expects at that path]}, to remove later only as one of them;
    else None. Held is not changed (THE RULE at file_sha). `strict`: see shortcut_entries."""
    entries = shortcut_entries(side, strict)
    for entry in entries:
        if file_state(entry["path"], entry["lnk"]) == "held":
            return {"path": entry["path"],
                    "lnk": [e["lnk"] for e in entries if same_place(e["path"], entry["path"])]}
    return None


def shortcuts_kept(side, ours):
    """Shortcuts by the names the programs use for a side that are not theirs to take."""
    names = {STARTUP / SHORTCUT[side]} | {Path(e["path"]) for e in shortcut_entries(side)}
    return sorted(str(p) for p in names if p.exists() and not (ours and same_place(p, ours["path"])))


def side_mark(rep):
    """What a look at one side's removal (its dry run) showed, in a few letters: the side's app
    settings folder and install id, the paths it takes (its startup shortcut and token among them),
    the shortcuts it leaves, and what it takes off Discord. None without a look."""
    if not rep:
        return None
    shown = {"side": rep.get("side"), "install": rep.get("install"),
             "paths": sorted(set(rep.get("removed") or []) | {src for src, _ in rep.get("token_moved") or []}),
             "kept": sorted(rep.get("shortcut_kept") or []),
             "discord": sorted(map(str, (rep.get("discord") or {}).get("planned") or []))}
    return hashlib.sha256(json.dumps(shown, sort_keys=True).encode("utf-8")).hexdigest()[:16]


# What a removal's report says: one key, one meaning (B1F9). Its readers: _print_side and
# print_removal (the CLI), plugin_setup's side_rows, removal_rows and do_removal (the panel), side_mark.
#   removed       paths removed (a dry run: would be)
#   in_use        paths a program holds now: 「使用中，之後再清」, tried again later as they were; they
#                 clean themselves, nothing for the owner to do
#   in_use_sha    {path: the expectation each in_use path is tried again with}
#   changed       paths kept: read and not what was expected, 「改過，留著」; the owner's from then on
#   unreadable    paths kept: nothing to check them by, or they cannot be read
#   added         paths that stay: there, and not on the round's first list (THE ONE DELETE: added
#                 since, or whose owner is not clear; a folder that could not be listed)
#   later_note    the id of this side's removal record when something waits in use ("" when it could
#                 not be written: nothing is tried later); None when nothing waits
#   later         the later tries were started apart (True) or could not be (False): manual removals
#   again         this side had no install record but a removal record: a removal again, by the
#                 expectations that record kept (never the files' content now)
#   install, gen  the install the removal belongs to
#   record_unreadable  the path of a record that decides what is whose and could not be read now:
#                 nothing was done (`stopped` says 「紀錄暫時讀不到，什麼都沒動，稍後再試」)
#   record_kept   the removal record could not be written: the install record stays (what was done
#                 is listed; `stopped` says so), so the next removal still knows whose the files are
#   record_unwritten  the removal record its round's first write could not be written (or confirmed)
#                 to: nothing was done (`stopped` says 「移除紀錄寫不進去，什麼都沒動，稍後再試」)
#   python_copies (the last side) the copies of our own Python on the round's first list: their files
#                 are among removed, in_use, changed or unreadable as each went
#   python_kept   (the last side) [path, why] of each recorded copy not listed (PYTHON_KEPT); it stays
#   cleared       THE LAST TIDY's deletes (uninstall, later, cleanup, remove; the panel's background
#                 plugin-out says them too): the empty shared locks, the removal notes, the emptied
#                 registry.json, then state/ and the shared folder once empty; [] while anything waits
#   rounds        (remove() only) each side's round as its first write had it (round_of)
#   done_side    (remove() only) the side whose removal was done before the rest stopped
#   pending      (remove() only) True: the other side's plugin stayed in its app, this side not touched
#   both          (remove() only) the other side's part; its `how`: 這台沒設定 / 舊裝法 / 移除過，之後再清
#                 (then `record`: its removal record) / the program that ran its own removal step

def _report(side, dry_run):
    return {"side": side, "dry_run": dry_run, "removed": [], "in_use": [], "changed": [],
            "conversations": 0, "kept_for_you": [], "core_removed": False, "other_side": None,
            "allow_removed": None, "sides_removed": None, "token_moved": []}


UNREADABLE = "紀錄暫時讀不到，什麼都沒動，稍後再試"
RECORD_KEPT = ("移除紀錄寫不進去：上面是已經做的；安裝紀錄留著，下次移除還認得哪些檔是這邊的，改過的照樣留著。"
               "請稍後再移除一次。")
RECORD_UNWRITTEN = "移除紀錄寫不進去，什麼都沒動，稍後再試"


def unreadable_report(side, dry_run, exc):
    """A removal that stopped before anything because a record it decides by cannot be read now."""
    return dict(_report(side, dry_run), record_unreadable=exc.path, stopped=f"{UNREADABLE}：{exc}")


# THE STOP GATE (B1F15): one gate for every entry of a removal. Right after its round's first record
# (uninstall's open_round; `later` and `cleanup` read the record or run uninstall first), a report
# that says the round stopped (round_stopped: its first record could not be written or a record it
# decides by could not be read, it was called off in the lock, or any `stopped`) ends that entry
# before any side effect: no move to trash/, no startup shortcut, no relay note, no config.json,
# allow.json, sides.json or registry change, no delete, no later tries. The report says so, and it is
# true. The named exceptions of THE ONE DELETE (the notes, the cleaner's shortcut) and THE LAST TIDY
# come after the gate too; only the cleaner's own claim is let go whatever came of it (it is not the
# round's).

def round_stopped(report):
    """The round stopped before it was done: the entry that got this report does nothing more."""
    return bool(report.get("record_unwritten") or report.get("record_unreadable") or report.get("abandoned")
                or report.get("stopped"))


def stop_cause(report):
    """Why a stopped round did nothing more, for the cleaner's report."""
    if report.get("record_unreadable"):
        return "a record that decides what is whose could not be read: nothing taken"
    if report.get("abandoned"):
        return "plugin back in its app, or this side installed again: nothing taken"
    if report.get("record_unwritten"):
        return "the removal record could not be written first: nothing taken"
    return "the removal stopped before it was done: no token moved, no shortcut taken, no relay note written"


def in_use_note(side):
    """This side's removal record (see note_removal)."""
    return STATE / f"plugin-pending-{side}.json"


# A side's removal record (state/plugin-pending-<side>.json): THE ONE RECORD of a removal (B1F14).
#   id          the round: one removal of one install of a side, from its first write to its close.
#               Every later step of it updates this record and keeps the id: its local steps, its App
#               part, its later tries, a retry in another process, a removal again. A new round (a new
#               id: older later tries stop) only when the side's install is no longer the round's
#   install, gen  the install the round removes (its install record's install_id and gen)
#   app_home    the App settings folder this side used (its install record's): a retry looks there,
#               never at the folder this process would take by default
#   app_wait    this plugin's ids in that App the round takes out and has not confirmed out yet:
#               written at the round's first write, from the App list read for certain then; cleared
#               once its list, read for certain, no longer has them, by its own round only
#   sessions    this side's conversations, written down before the registry changes: the round finds
#               their files by these even once they are off the registry
#   stage       "local": the local steps are under way (the install record may still list the side);
#               "app": the local steps are done (the install record let go of it); none: stopped
#   in_use      the paths a program still held, waiting; in_use_sha: each one's original expectation
#               (a folder: {}, it goes once empty; an older build's: its fingerprint, read by normal)
#   kept        {path: "changed" | "unreadable"}: kept, the owner's from then on; never taken again,
#               nor anything inside it (THE ONE DELETE's (c))
#   files       THE FIRST LIST (B1F15): {path: SHA-256, a list of them, or None} of what the round may
#               delete, written before its first delete and never read afresh; folders: the folders
#               it may take, each only once empty (THE ONE DELETE)
# The round's first write comes before anything of the removal is let go: Discord, a file, the
# registry, config.json's relay (the panel), the install record (open_round, open_rounds). A close
# closes only its own round (app_wait_done): id, App folder, install and gen all the same
# (same_round), read and written in the install lock. A new setup of the side ends its round
# (settle_removal): no App wait, no stage.
# It lives while any path it lists may still be on disk (path_state: there, or cannot tell now), its
# App part waits, or its local steps are under way; it is closed (removed) when none. While it lives
# with a removal's local part (removed_before) and the side has no install record, the side is
# "removed, cleanup pending" (side_state): never the old way's, and a removal again goes by it.
#
# THE ONE SOURCE (B1F13): from the first look to the last retry, each fact of a removal comes from the
# record the first look made. A path the removal record lists (waiting or kept), and anything inside
# it, is decided by that record only, with its original expectation (THE ONE DELETE: the round's first
# list, `kept` first); no other step of a removal fingerprints it afresh, and no path is listed both as
# kept and as removed. No folder is ever taken whole: its files go one by one, and it goes only once
# empty. Only a path an install record lists with its own SHA (a new setup took it over) is no longer
# the record's.

def is_live(note):
    """A removal record lists a path that is, or may be, still on disk ("cannot tell now" counts), its
    App part still waits to be confirmed, or its local steps are under way."""
    return bool(note.get("app_wait")) or note.get("stage") == "local" or \
        any(path_state(p) != "absent" for p in [*(note.get("in_use") or []), *(note.get("kept") or {})])


def removed_before(note):
    """A removal record (normal) that says its side was removed before, cleanup pending: it lives
    (is_live) and carries a removal's local part (a stage, its first list, or a path it waits for or
    keeps). A round written only for its App part, before any local step (open_rounds: the panel's
    begin_removal, a removal with the plugin, on a side with neither record), carries none: until its
    local steps begin, the side is as the look before that write saw it, so the look and the act
    decide its files alike (its App part goes on all the same)."""
    return is_live(note) and bool(note.get("stage") or note.get("listed") or note.get("in_use") or note.get("kept"))


def normal(note):
    """A removal record as every step reads it: {id, install, gen, in_use, in_use_sha, kept, app_home,
    app_wait, sessions, stage, files, folders, listed}. THE ONE DELETE: `files` is the round's first
    list, with each path it waits for as recorded: an older build's folder fingerprint in in_use_sha
    reads as one entry per file in it, the folder among `folders` (it goes only by an empty rmdir) and
    waiting with {} ("once empty"). `listed`: the round wrote its first list (a record without one gets
    it at its next local step, list_round). What a kept path is, or holds, never waits: kept wins."""
    kept = dict(note.get("kept") or {})
    expect = note.get("in_use_sha") or {}
    files = dict(note.get("files") or {})
    folders = list(note.get("folders") or [])
    waiting, sha_of = [], {}
    for p in note.get("in_use") or []:
        e = expect.get(p)
        if isinstance(e, dict):  # a folder; by an older build, with the fingerprint of each file in it
            for name, digest in e.items():
                child = Path(p) / name
                files.setdefault(str(child), digest)
                waiting.append(str(child))
                sha_of[str(child)] = files[str(child)]
                folders += [str(f) for f in child.parents if Path(p) in f.parents]
            folders.append(p)
            sha_of[p] = {}
        else:
            files.setdefault(p, e)
            sha_of[p] = e
        waiting.append(p)
    waiting = [p for p in dict.fromkeys(waiting) if not covered(p, kept)]
    return {"id": note.get("id"), "install": note.get("install"), "gen": note.get("gen"),
            "in_use": waiting, "in_use_sha": {p: sha_of[p] for p in waiting}, "kept": kept,
            "app_home": note.get("app_home"), "app_wait": list(note.get("app_wait") or []),
            "sessions": list(note.get("sessions") or []), "stage": note.get("stage"),
            "files": files, "folders": sorted(set(folders)), "listed": "files" in note}


def record_of(side, note):
    """The removal record to write for the normal `note`: the fields every build reads and, once the
    round has its first list (`listed`), the list (`files`, `folders`) of what is still there."""
    out = {"id": note["id"], "side": side, "install": note.get("install"), "gen": note.get("gen"), "when": now(),
           "in_use": list(note["in_use"]), "in_use_sha": {p: note["in_use_sha"].get(p) for p in note["in_use"]},
           "kept": dict(note["kept"]), "app_home": note.get("app_home"), "app_wait": list(note.get("app_wait") or []),
           "sessions": list(note.get("sessions") or []), "stage": note.get("stage")}
    if note.get("listed"):
        out.update(files={p: e for p, e in note["files"].items() if path_state(p) != "absent"},
                   folders=[f for f in note["folders"] if path_state(f) != "absent"])
    return out


def removal_record(side, live=True):
    """This side's removal record, normal (see normal); {} when it is absent (for certain), it is not
    this side's, or (`live`) it no longer lives (is_live). Raises RecordUnreadable when it cannot be
    read now (THE RULE at read_record)."""
    note = read_record(in_use_note(side), removal_shape(side))  # THE SHAPES: wrong side or field raises
    if note is None:
        return {}
    found = normal(note)
    return found if not live or is_live(found) else {}


def list_round(side, rec, note, before, ours, ids, last, pythons=None):
    """THE FIRST LIST (THE ONE DELETE's (a)) of the round `note` (normal), read in the install lock just
    before its first delete. A round that has its list keeps it as it is (`listed`): never read afresh.
    Else what the record already carries (what it waits for, as recorded) and, while the side still has
    its install record (or neither record: the 1.9.x way), what this install manages: its program files
    with its install record's SHAs (a 1.9.x side's: as read now), the shared core with the SHAs known
    for it, setup's startup shortcut with its note's, and, each with its SHA read now (None when it
    cannot be read: kept, never taken unchecked), the files it has under state/ by name and by its
    conversations `ids` (side_files) and the shared notes. A round of an older build without a list,
    its side's install record let go, keeps only what its record carried: nothing else is claimed.
    Nothing at or inside a path the record keeps or waits for is read afresh. `last`: no other side is
    set up: the folders right under state/ go too, each only once empty, and with `pythons` (the
    records of python/, read for certain) the copies THE LAST SIDE'S PYTHON lists. Returns the note
    with its list, `unlisted`: folders that could not be listed now (nothing in them is on the list),
    and `python_kept`: the recorded copies not listed, with why."""
    if note.get("listed"):
        return dict(note, unlisted=[], python_kept=[], for_other=[])
    mine = mine_of(rec, side)
    files, folders, unlisted, python_kept = dict(note["files"]), list(note["folders"]), [], []
    # The helper's file, log and lock while the other side still needs them (T3): its install record
    # lists the file, or it is a 1.9.x install whose own programs include the helper (LEGACY_OWN: only
    # Claude's did). Never on this side's list then. A 1.9.x Codex side never had the helper (F6): kept
    # for it, the file alone would read as a 1.9.x Claude side once this removal's record has closed
    # (legacy_signs), and config.json's "manage_roles" would name a side that is here again.
    other_needs = not last and (HELPER in (mine_of(rec, other(side)).get("files") or {})
                                or (HELPER in LEGACY_OWN[other(side)]
                                    and side_state(rec, other(side)) == "legacy"))
    spare = {str(ROOM / HELPER), *(str(STATE / n) for n in HELPER_NAMES)} if other_needs else set()
    for_other = set()  # of those, what this side would have claimed: said to stay for the other side
    if mine or not before:
        records = [*note["kept"], *note["in_use"]]  # decided by the record only

        def add(path, expect):
            if str(path) in spare:
                if path_state(path) != "absent":
                    for_other.add(str(path))
                return  # the other side's still: it stays (for_other)
            if str(path) not in files and not covered(path, records) and path_state(path) != "absent":
                files[str(path)] = expect
        for name, digest in (mine.get("files") or {}).items():
            if listed_by_other(rec, side, name):
                continue  # the helper's file, the other side's too now (moved there): it stays with that side
            add(ROOM / name, digest if isinstance(digest, str) else None)
        if not mine:  # the 1.9.x installer's files for this side: no SHA kept, so as they are now
            for name in LEGACY_OWN[side]:
                add(ROOM / name, file_sha(ROOM / name))
        known = {}
        for source in ((rec.get("core") or {}).get("files") or {},
                       ((bundle_or_none() or {}).get("core") or {}).get("files") or {}):
            for name, digest in source.items():
                if isinstance(digest, str):
                    known.setdefault(name, set()).add(digest)
        for name in CORE:
            if known.get(name):  # one nobody recorded is not ours: never listed
                add(ROOM / name, sorted(known[name]))
        if ours:
            add(ours["path"], ours["lnk"])
        state, dirs, unlisted = side_files(side, ids)
        running = {str(STATE / name) for name in running_locks(side)}
        for path in [*state, *map(str, NOTES)]:
            digest = file_sha(path)
            if digest is None and str(path) in running and file_state(path, EMPTY_SHA) == "held":
                # A lock of this side's always-on programs, held by one of them now (it cannot be read
                # while held): empty, as the core makes it. It waits (in use) and goes, still empty, once
                # that program has ended (it ends on this removal's note); never kept unread.
                digest = EMPTY_SHA
            add(path, digest)
        folders += [d for d in dirs if not covered(d, records)]
        if last and STATE.is_dir():
            folders += [str(p) for p in STATE.iterdir()
                        if p.is_dir() and not p.is_symlink() and not covered(p, records)]
        if last and pythons is not None:  # THE LAST SIDE'S PYTHON
            p_files, p_folders, python_kept, p_unlisted = python_listing(pythons, ours)
            for path, digest in p_files.items():
                add(path, digest)
            folders += [d for d in p_folders if not covered(d, records)]
            unlisted += p_unlisted
    return dict(note, files=files, folders=sorted(set(folders)), listed=True, unlisted=unlisted,
                python_kept=python_kept, for_other=sorted(for_other))


# THE LAST SIDE'S PYTHON (B4): the copies of our own Python under python/ go with the last side's
# removal only, each file through THE ONE DELETE like any other: the round's first list has the files
# of a copy (their SHA then) only when its creation record still names its folder (copy_owner "ours")
# and nothing that stays after the round starts it (copy_referenced "no"). Everything else under
# python/ stays and is listed (python_kept, kept_for_you): a copy without such a record, one that
# cannot be read now, one a shortcut of the owner's starts, any other file or folder there. python/
# goes only once empty. While either side is set up nothing under python/ is listed, so removing one
# side leaves it whole; a copy file a round waits for is tried again only while nobody is set up and
# python.txt does not name that copy anew (copy_wanted_again). A file a program holds (the removal
# itself may run from that copy) waits in use; the later tries then run from a stand-in (stand_in),
# and the step that takes its last file runs THE LAST TIDY.
PYTHON_KEPT = {"not_ours": "不是設定時下載、記下來的那一份（或記下後被換過），不刪",
               "unsure": "現在讀不到它的紀錄或資料夾，不刪", "referenced": "有開機捷徑在用它，不刪"}


def private_part(path):
    """python/<tag> when `path` is that folder or lies below it (paths as this program writes them)."""
    path = Path(path)
    return next((p for p in (path, *path.parents) if p.parent == PRIVATE and PRIVATE_TAG.match(p.name)), None)


def copy_referenced(tag, ours, first=None):
    """Whether something that stays after this round starts python/<tag>: a shortcut in the startup
    folder other than setup's own (`ours`, which the round takes; at a later try, one the round's
    first list has and that is as it was then) that names the copy (its target, by its long name or
    8.3 one, or the tag anywhere in the file). "yes", "no", or "unsure" (one there cannot be read
    now). Only ever keeps a copy."""
    found = path_state(STARTUP)
    if found != "there":
        return "no" if found == "absent" else "unsure"
    try:
        with os.scandir(STARTUP) as entries:
            links = [Path(e.path) for e in entries if same_text(Path(e.name).suffix, ".lnk")]
    except OSError:
        return "unsure"
    said = "no"
    for link in links:
        if ours and same_place(link, ours["path"]):
            continue
        listed = ((first or {}).get("files") or {}).get(str(link))
        if listed and file_state(link, listed) == "same":
            continue  # the round's own, as it was: taken with the round
        try:
            raw = link.read_bytes()
        except OSError:
            said = "unsure"
            continue
        target = (read_link(link) or {}).get("target") or ""
        if tag.encode("ascii") in raw or tag.encode("utf-16-le") in raw or (target and private_tag_of(target) == tag):
            return "yes"
    return said


def walk_copy(folder):
    """(files {path: SHA-256 now, None when it cannot be read}, folders) of one copy, listed whole with
    os.scandir; a link or junction is an entry of its own, never followed (THE ONE DELETE keeps one that
    is not a plain file). None when any part cannot be listed now: the copy is then not listed at all."""
    files, folders, todo = {}, [str(folder)], [Path(folder)]
    while todo:
        here = todo.pop()
        try:
            with os.scandir(here) as it:
                entries = list(it)
        except OSError:
            return None
        for e in entries:
            try:
                plain_dir = e.is_dir(follow_symlinks=False) and not e.is_symlink() and \
                    not getattr(e.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x400
            except OSError:
                return None
            if plain_dir:
                folders.append(e.path)
                todo.append(Path(e.path))
            else:
                files[e.path] = file_sha(e.path)
    return files, folders


def python_listing(known, ours):
    """THE LAST SIDE'S PYTHON on a round's first list: (files, folders, kept, unlisted). known: the
    records of python/ (copies_strict, read for certain before the round's first act). kept: [path,
    why] of each recorded copy not listed (why: a key of PYTHON_KEPT); unlisted: a copy that could not
    be listed now. python/ itself is among the folders: it goes only once empty."""
    files, folders, kept, unlisted = {}, [], [], []
    if path_state(PRIVATE) != "there":
        return files, folders, kept, unlisted
    for tag in sorted(known):
        folder = PRIVATE / tag
        if path_state(folder) == "absent":
            continue
        why = {"ours": "", "no": "not_ours", "unsure": "unsure"}[copy_owner(tag, known[tag])]
        why = why or {"no": "", "yes": "referenced", "unsure": "unsure"}[copy_referenced(tag, ours)]
        if why:
            kept.append([str(folder), why])
            continue
        walked = walk_copy(folder)
        if walked is None:
            unlisted.append(str(folder))
            continue
        files.update(walked[0])
        folders += walked[1]
    return files, [*folders, str(PRIVATE)], kept, unlisted


def copy_wanted_again(path, first):
    """For a file of a copy a round waits for, in the install lock: python.txt names that copy anew
    (not the python.txt this round took or waits to take, as its first list has it): "yes" (a new
    setup uses it: never taken), "no", or "unsure" (cannot be read now: not tried this time)."""
    part = private_part(path)
    if part is None or path_state(PYTHON_NOTE) == "absent":
        return "no"
    listed = (first.get("files") or {}).get(str(PYTHON_NOTE))
    now_ = file_state(PYTHON_NOTE, listed) if digests(listed) else "changed"
    if now_ == "same":
        return "no"  # the very python.txt this round takes: no new reference
    if now_ in ("held", "unreadable"):
        return "unsure"
    try:
        text = PYTHON_NOTE.read_text("ascii", errors="replace").strip()
    except FileNotFoundError:
        return "no"
    except OSError:
        return "unsure"
    noted = noted_python(text)
    return "yes" if noted is not None and private_tag_of(noted) == part.name else "no"


def note_outcome(report, path, done, first):
    """What delete_one did with `path`, into a removal's report (one key, one meaning): removed,
    changed, unreadable, added; a kept one as its kept path and why it was kept; gone: nothing."""
    if done == "gone":
        return
    path = str(path)
    if done == "kept":
        path = covered(path, first.get("kept"))
        done = first["kept"][path]
    listed = report.setdefault(done, [])
    if path not in listed:
        listed.append(path)


def taken_paths(rec, side):
    """The paths an install record lists with their own SHA for a side: its programs, and the shared
    core (whichever side put it there). A new setup that lists a path has taken it over."""
    mine = mine_of(rec, side)
    core = rec.get("core") if isinstance(rec.get("core"), dict) else {}
    return {str(ROOM / name) for source in (mine.get("files") or {}, core.get("files") or {})
            if isinstance(source, dict) for name, digest in source.items() if isinstance(digest, str)}


ROUND = ("id", "app_home", "install", "gen")  # what tells one removal's round from another (THE ONE RECORD)


def round_of(note):
    """The round a removal record belongs to: {id, app_home, install, gen}."""
    return {k: (note or {}).get(k) for k in ROUND}


def same_round(note, round_):
    """The removal record `note` is still the round `round_`: its id, its App folder and its install
    (install and gen) all the same. A record without an id is no round."""
    return bool((note or {}).get("id")) and round_of(note) == round_of(round_)


def install_identity(rec, side):
    """[install_id, gen] of a side as its install record has them now; None when it lists no such side."""
    mine = mine_of(rec, side)
    return [mine.get("install_id"), mine.get("gen")] if mine else None


def drop_install_record():
    """plugins.json once it lists no side and no core: a note only this program writes."""
    if path_state(RECORD) != "absent":
        retry(RECORD.unlink)


def write_record(side, note):
    """Write this side's removal record whole, then read it back: it must be on disk as written.
    Raises OSError (RecordUnreadable too) when it is not."""
    path = in_use_note(side)
    write_json(path, note)
    if read_record(path, removal_shape(side)) != note:
        raise OSError(f"the removal record did not stay as written: {path}")


def close_record(side):
    """The removal record closes: nothing it lists is waiting. Raises OSError when it cannot be
    removed while an old one there still lists what may be on disk (it is not closed then)."""
    path = in_use_note(side)
    try:
        retry(path.unlink)
    except FileNotFoundError:
        pass
    except OSError:
        if is_live(removal_record(side, live=False)):
            raise


def open_round(side, rec, old, app_wait=None, app_home=None, sessions=(), local=False, write=True):
    """THE ONE RECORD's first write for a removal of `side`, before anything of it is let go, in the
    install lock (`rec`, the install record, and `old`, the removal record, read for certain there).
    The round goes on (its id kept) when `old` is this install's (the same install and gen; or the
    side has no install record now: a removal again, or its App part); else a new round begins,
    carrying what `old` still decides (its waiting and kept paths, as close_removal keeps them).
    `app_wait`: this plugin's ids in the App the round takes out, from its list read for certain
    (None: as `old` had them when the round goes on, else none). `sessions`: this side's conversations
    on the registry now. `local`: the local steps begin. A round that goes on keeps its first list (THE
    ONE DELETE); a new one carries only what `old` waits for and keeps. Returns the record as written
    (or closed: nothing in it waits; `write` False, a dry run: neither). Raises OSError when it cannot
    be written and confirmed: nothing may be done."""
    mine = mine_of(rec, side)
    ident = install_identity(rec, side) or [old.get("install"), old.get("gen")]
    goes_on = bool(old.get("id")) and (not mine or (ident[0] is not None and [old.get("install"), old.get("gen")] == ident))
    taken = taken_paths(rec, side)

    def still(p):
        return p not in taken and path_state(p) != "absent"
    waiting = [p for p in old.get("in_use") or [] if still(p)]
    note = {"id": old["id"] if goes_on else os.urandom(8).hex(), "side": side, "install": ident[0], "gen": ident[1],
            "when": now(), "in_use": waiting, "in_use_sha": {p: (old.get("in_use_sha") or {}).get(p) for p in waiting},
            "kept": {p: why for p, why in (old.get("kept") or {}).items() if still(p)},
            "app_home": str(app_home or app_home_of(rec, side, old)),
            "app_wait": sorted(app_wait) if app_wait is not None else list(old.get("app_wait") or []) if goes_on else [],
            "sessions": sorted({str(s) for s in [*sessions, *(old.get("sessions") or [])]}),
            "stage": "local" if mine or local else old.get("stage") if goes_on else None}
    if goes_on and old.get("listed"):  # its first list, as it was (but what another install took over)
        note.update(files={p: e for p, e in old["files"].items() if path_state(p) != "absent" and (mine or p not in taken)},
                    folders=[f for f in old["folders"] if path_state(f) != "absent"])
    if not write:
        return note
    if is_live(note):
        write_record(side, note)
    else:
        close_record(side)
    return note


def open_rounds(seen, wants):
    """THE ONE RECORD of each side a removal acts on, before its first act, in one install lock:
    `wants` {side: (App folder, ids or None)} (open_round). None (nothing written) when a side's
    install is no longer the one `seen` (the install record read before) had. Raises OSError
    (RecordUnreadable, TimeoutError too) when a record cannot be read, written or confirmed now."""
    with install_lock():
        rec = record(strict=True)
        if any(install_identity(rec, s) != install_identity(seen, s) for s in wants):
            return None
        return {s: open_round(s, rec, removal_record(s, live=False), app_wait=ids, app_home=home)
                for s, (home, ids) in wants.items()}


# THE RULE for closing a removal record's entries (B1F10): close_removal alone rewrites a removal
# record after its round's first write (open_round), or closes it. Its callers: note_removal (after
# the cleaner's own try at the shortcut; at the end of the background tries of `later` and of
# `cleanup`, in try_later), _uninstall_locked (the round's last local write), settle_removal (a new
# setup's install record, in _ensure_locked) and app_wait_done (the round's App part confirmed). An
# entry closes only when its path is absent (path_state, read for certain) or when an install record
# lists that path with its own SHA (`taken`: a new setup took it over). Stopping the background tries
# because the side came back keeps every entry (in_use_left): the original expectation, the install id
# and gen. "Cannot tell now" keeps the entry and its expectation. The round's id, App folder and
# install stay as its first write had them; its App wait, stage and conversations are carried over as
# they were unless the report gives them, so the record does not close while the App part waits or the
# local steps are under way, even with no file left to clean. The record is confirmed on disk before
# the caller lets go of the install record (prepare the new, switch last); when it cannot be,
# close_removal raises OSError.

def close_removal(side, old, report, taken=()):
    """Write this side's removal record from the one read before (`old`, read for certain) and what
    came of a removal or its tries (`report`): a path's latest outcome wins; what still waits keeps
    the expectation its first try carried, and kept wins (THE ONE DELETE's (c)): a kept path never
    waits again. The round goes on: its id stays (a new one only for a record without one), and its
    first list with it. `report` may give app_wait, stage and sessions (else as `old` had them).
    Returns the record's id when something waits in use, else None. Raises OSError when it cannot be
    written and confirmed (nothing is closed then)."""
    expect = {**(old.get("files") or {}), **(old.get("in_use_sha") or {})}
    entries = {p: ("kept", why) for p, why in (old.get("kept") or {}).items()}
    entries.update({p: ("in_use", expect.get(p)) for p in old.get("in_use") or []  # a folder waits only
                    if p not in entries and not isinstance(expect.get(p), dict)})  # while a step finds it held
    for p in report.get("removed") or []:
        if p in entries and entries[p][0] == "in_use":
            entries.pop(p)  # delete_one found it gone, or removed it
    for why in ("changed", "unreadable"):
        entries.update({p: ("kept", why) for p in report.get(why) or []})
    carried = report.get("in_use_sha") or {}
    for p in [*(report.get("in_use") or []), *(report.get("in_use_left") or [])]:
        if p not in entries or entries[p][0] == "in_use":
            entries[p] = ("in_use", carried.get(p, expect.get(p)))
    entries = {p: e for p, e in entries.items() if p not in taken and path_state(p) != "absent"}
    waiting = [p for p, (how, _) in entries.items() if how == "in_use"]
    kept = {p: why for p, (how, why) in entries.items() if how == "kept"}
    app_wait = list(report["app_wait"]) if "app_wait" in report else list(old.get("app_wait") or [])
    stage = report["stage"] if "stage" in report else old.get("stage")
    sessions = list(report["sessions"]) if "sessions" in report else list(old.get("sessions") or [])
    if not entries and not app_wait and stage != "local":
        close_record(side)
        return None  # read as closed all the same: nothing it lists is on disk
    install = (report.get("install") or [None, None])[1]
    note = {"id": old.get("id") or os.urandom(8).hex(),
            "install": old.get("install") if old.get("id") else install,
            "gen": old.get("gen") if old.get("id") else report.get("gen"),
            "in_use": waiting, "in_use_sha": {p: entries[p][1] for p in waiting}, "kept": kept,
            "app_home": old.get("app_home") or report.get("app_home"), "app_wait": app_wait,
            "sessions": sessions, "stage": stage, "listed": bool(old.get("listed")),
            "files": {p: e for p, e in (old.get("files") or {}).items() if p not in taken},
            "folders": list(old.get("folders") or [])}
    write_record(side, record_of(side, note))
    return note["id"] if waiting else None


def note_removal(side, report, old=None, taken=()):
    """The removal record after a removal or its tries, through close_removal; `old` is the record as
    read before (read now when not given: RecordUnreadable when it cannot be)."""
    return close_removal(side, removal_record(side, live=False) if old is None else old, report, taken)


def settle_removal(side, rec):
    """A new setup's install record `rec`: what it lists with its own SHA is no removal's any more
    (those entries close, close_removal). When the side's install there is not the one its removal
    round removes (set up again, or its install record written again since the round began), that
    round ends: no App wait (the plugin in its App is the new install's now), no local steps under
    way. A round of the install the side still has stays as it is. A record that cannot be read or
    written now stays as it is: nothing is closed."""
    try:
        old = removal_record(side, live=False)
        if not old:
            return
        taken = taken_paths(rec, side)
        ident = install_identity(rec, side)
        ends = ident is not None and (ident[0] is None or [old.get("install"), old.get("gen")] != ident) \
            and (bool(old.get("app_wait")) or old.get("stage") == "local")
        if ends or any(p in taken for p in [*old.get("in_use", []), *old.get("kept", {})]):
            close_removal(side, old, {"app_wait": [], "stage": None} if ends else {}, taken)
    except OSError:
        pass


NOT_CLOSED = {"other": "移除紀錄已經是另一輪移除的（之後又設定或移除過）：這一輪不關它，留給那一輪。",
              "unsure": "移除紀錄暫時讀不到或寫不進去：App 這部分還記著等確認，之後再確認。",
              "unknown": "App 的外掛清單現在讀不到：不算拿掉，App 這部分還記著等確認，之後再確認。",
              "listed": "App 的外掛清單裡還有這個外掛：App 這部分還記著等確認，拿掉後再確認。",
              "set_up": "這一邊又設定好了：App 裡的外掛是新裝的，這一輪不關它。"}


# THE APP CONFIRM (REMOVAL 14): a removal round's App part (app_wait) ends only here, by reading the
# App's own list back (app_snapshot) in the install lock: the round's own record (same_round: id, App
# folder, install, gen), no other install of its side now, its App folder's list read for certain ("listed"
# or "absent") and holding no id of this plugin. "Cannot read now" never ends it, nor does a list
# that has the plugin again (installed again in the same round). Whoever runs next confirms
# (confirm_apps): the App step that took it out, THE FINISH (the panel's background step, from THE
# STAND-IN, for a bounded time after a removal, both sides' parts), a hook of the other side, the
# panel's status and out-check, setup and status here. Once none waits, THE LAST TIDY follows.

def app_wait_done(side, round_, wait=LOCK_WAIT):
    """The App wait of the removal round `round_` ends (its record closes when nothing else waits)
    when the App's list, read now for certain, no longer has this plugin. Only its own round
    (same_round), read and written in the install lock, while its side has no other install. None
    when it ended (or nothing of it is left to end); else why not, a key of NOT_CLOSED: "other"
    (another round's record), "set_up", "unknown" (the list cannot be read now), "listed" (the
    plugin is there), "unsure" (a record cannot be read or written now, or the lock is busy)."""
    try:
        with install_lock(wait):
            now_there = removal_record(side, live=False)
            if not now_there or not now_there.get("app_wait"):
                return None
            if not same_round(now_there, round_):
                return "other"
            ident = install_identity(record(strict=True), side)
            if ident is not None and ident != [now_there.get("install"), now_there.get("gen")]:
                return "set_up"  # another install of the side now (settle_removal ends the round)
            snap = app_snapshot(side, now_there["app_home"]) if now_there.get("app_home") else None
            if snap is None or snap["state"] == "unknown":
                return "unknown"
            if snap["ids"]:
                return "listed"
            close_removal(side, now_there, {"app_wait": []})
            return None
    except OSError:  # TimeoutError (the lock) and RecordUnreadable are ones too
        return "unsure"


def app_waits():
    """{side: its removal record} of each side whose removal round waits for its App part; a record
    that cannot be read now counts ({} for it)."""
    found = {}
    for side in SIDES:
        if path_state(in_use_note(side)) == "absent":
            continue
        try:
            note = removal_record(side, live=False)
        except RecordUnreadable:
            found[side] = {}
            continue
        if note.get("app_wait"):
            found[side] = note
    return found


def confirm_apps(wait=HOOK_LOCK_WAIT):
    """THE APP CONFIRM, by whatever of ours runs: each side whose round waits for its App part, read
    back (app_wait_done). {side: None (ended) or why not}. A list that still has the plugin, or cannot
    be read, is seen before the install lock is asked for (a hook does not wait on it then)."""
    said = {}
    for side, note in app_waits().items():
        if not note:
            said[side] = "unsure"
            continue
        snap = app_snapshot(side, note["app_home"]) if note.get("app_home") else None
        if snap is None or snap["state"] == "unknown":
            said[side] = "unknown"
        elif snap["ids"]:
            said[side] = "listed"
        else:
            said[side] = app_wait_done(side, round_of(note), wait)
    return said


def pending_is(side, note_id):
    """The removal record is still the one written with this id (no newer round since). Raises
    RecordUnreadable when it cannot be read now."""
    return bool(note_id) and (read_record(in_use_note(side), removal_shape(side)) or {}).get("id") == note_id


BREAKAWAY = 0x01000000  # out of the caller's job, when the job allows it (the panel's command ends)


def start_apart(argv, cwd=None):
    """Start a program of ours apart from this one (which may end at once): a console with no window
    that what it starts shares (APART, NO WINDOW), none of our handles, out of the caller's job when
    it may. Its working folder is never a folder a removal takes (a process holds its working
    folder). The process, or None when it cannot be started."""
    import subprocess
    import tempfile
    kw = {"close_fds": True, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
          "stderr": subprocess.DEVNULL, "cwd": str(cwd or tempfile.gettempdir())}
    if os.name != "nt":
        try:
            return subprocess.Popen(argv, start_new_session=True, **kw)
        except OSError:
            return None
    for breakaway in (BREAKAWAY, 0):
        try:
            return subprocess.Popen(argv, creationflags=APART | breakaway, **kw)
        except OSError:
            continue
    return None


def start_later(side):
    """Start the removal's later tries apart from this command (it ends now): the files a program
    still held are removed once it lets them go, as they were. When this program runs from a copy of
    our own Python and files of a copy wait (Windows never lets a running program's own files go),
    they run from a stand-in instead (stand_in), and longer. False when they cannot be started."""
    exe, script, more = sys.executable, Path(__file__).resolve(), []
    if copy_waits_here(side):
        made = stand_in()
        if made is None:
            return False
        exe, script = made
        more = ["--for", str(STAND_IN_FOR)]
    return start_apart([str(exe), "-I", "-B", str(script), "later", "--side", side, *more]) is not None


# THE STAND-IN (B4, REMOVAL 14): a background step of a removal never runs from what the removal takes
# (a running program's own files are never let go on Windows, and a Python whose library ZIP went
# cannot go on). It runs from a stand-in: a new folder in the system's temp folder with this
# plugin_life.py, a marker (STAND_IN_MARK: made by us, when, by which process) and, when this program
# runs from a copy of our own Python, that copy's runtime (the files right in its folder, copied from
# the template a round makes before it takes that copy, prepare_stand_in, else from the copy). It
# decides nothing of its own: the later tries go by the removal record as always, THE FINISH by the
# App lists and the records. The program it runs holds a file in it (RUNNING) while it runs; when it
# ends it starts a deleter (leave_stand_in) that takes the folder once RUNNING and the program's .exe
# can go (never by force: a file in use waits for the next try), then the rest, then the empty folder.
# Whatever stays (the computer was turned off, a file was held too long) is taken at the next chance
# by sweep_stand_ins (THE FINISH, `later`, setup, status, the panel's status): only a folder named so
# and marked so (or an older build's, with its plugin_life.py and nothing else but files), no process
# of ours making it now, nothing running from it. Nothing stays for good: no startup entry, no task.
STAND_IN = "ai-room-cleaner-"
STAND_IN_MARK = "stand-in.json"
RUNNING = "running"  # held open by the program that runs from the stand-in
STAND_IN_GRACE = 120.0  # seconds a just-made stand-in is never swept: its program may not hold RUNNING yet
STAND_IN_FOR = 1500.0  # seconds its later tries last: longer than a token window stays open (15 min)
STAND_IN_MADE = [None]  # the template this run made before its round took the copy's files (prepare_stand_in)
HELD = []  # RUNNING, held by this process while it runs from a stand-in (hold_stand_in)
DELETER_TRIES = 150  # the deleter's tries, about 2 seconds apart


def prepare_stand_in():
    """The template a round that takes the copy this program runs from makes before its first delete:
    once the round has taken the copy's runtime (its python._pth, its library ZIP) none could be made
    from it. Nothing runs from the template; this process takes it away when it ends."""
    if STAND_IN_MADE[0] is None and private_tag_of(sys.executable):
        made = _make_stand_in(Path(sys.executable).parent, template=True)
        if made is not None:
            import atexit
            atexit.register(drop_stand_in, made)
        STAND_IN_MADE[0] = made
    return STAND_IN_MADE[0]


def copy_waits_here(side):
    """This program runs from a copy under python/ and the removal record of `side` waits for files of
    a copy (a record that cannot be read now counts: the stand-in harms nothing)."""
    if not private_tag_of(sys.executable):
        return False
    try:
        waiting = removal_record(side, live=False).get("in_use") or []
    except RecordUnreadable:
        return True
    return any(private_part(p) for p in waiting)


def _make_stand_in(runtime, template=False):
    """A new stand-in folder: its marker, the files right in `runtime` (none when None; never another
    stand-in's marker or RUNNING, nor a download's part file) and, but for a template, this
    plugin_life.py. The folder, or None when it cannot be made (what was made of it goes again)."""
    import tempfile
    made = None
    try:
        made = Path(tempfile.mkdtemp(prefix=STAND_IN))
        (made / STAND_IN_MARK).write_text(json.dumps({"made": now(), "time": time.time(), "by": os.getpid(),
                                                      "template": template}), "utf-8")
        if runtime is not None:
            with os.scandir(runtime) as entries:
                for e in entries:
                    if e.is_file(follow_symlinks=False) and not e.name.startswith(".") \
                            and e.name not in (STAND_IN_MARK, RUNNING) and not e.name.endswith(".part"):
                        shutil.copyfile(e.path, made / e.name)
        if not template:
            shutil.copyfile(Path(__file__).resolve(), made / "plugin_life.py")
    except OSError:
        if made is not None:
            drop_stand_in(made)
        return None
    return made


def stand_in():
    """A new stand-in for one background program: (the Python to start it with, the script), or None
    when it cannot be made. Our own copy's runtime goes with it when this program runs from one (from
    the template when the round made one); else the Python running now starts it."""
    runtime = STAND_IN_MADE[0] or (Path(sys.executable).parent if private_tag_of(sys.executable) else None)
    made = _make_stand_in(runtime)
    if made is None:
        return None
    exe = made / Path(sys.executable).name if runtime is not None else Path(sys.executable)
    return exe, made / "plugin_life.py"


def hold_stand_in():
    """When this program runs from a stand-in: hold its RUNNING file open while it runs (the deleter
    and the sweep leave a stand-in alone while it is held). The folder, or None."""
    folder = Path(__file__).resolve().parent
    if not folder.name.startswith(STAND_IN) or not (folder / STAND_IN_MARK).is_file():
        return None
    try:
        HELD.append(open(folder / RUNNING, "w"))
    except OSError:
        pass
    return folder


def leave_stand_in(folder):
    """The program that ran from the stand-in `folder` ends now: start the deleter that takes the
    folder once nothing runs from it. cmd.exe, from the temp folder, names the stand-in by its own
    name (letters, digits, - and _ only: nothing in the line for cmd to read otherwise): RUNNING and
    the .exe first (each goes only once let go), then the rest, then the empty folder; it stops when
    the folder is gone or after its tries (the next sweep then)."""
    if folder is None or os.name != "nt" or not re.fullmatch(r"[A-Za-z0-9_\-]+", folder.name):
        return False
    n = folder.name
    body = (f'for /l %i in (1,1,{DELETER_TRIES}) do @((if not exist "{n}\\" exit) & '
            f'(del /q "{n}\\{RUNNING}" 2>nul) & '
            f'(if not exist "{n}\\{RUNNING}" (del /q "{n}\\*.exe" 2>nul & '
            f'if not exist "{n}\\*.exe" (del /q "{n}\\*" 2>nul & rd "{n}" 2>nul))) & '
            f'(ping -n 3 127.0.0.1 >nul))')
    shell = os.environ.get("ComSpec") or str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe")
    return start_apart(f'"{shell}" /d /s /c "{body}"', cwd=folder.parent) is not None


def stand_in_left(folder):
    """A folder of the temp folder is a stand-in of ours that nothing makes or runs from now: named and
    marked so (or an older build's: its plugin_life.py and only files), made more than STAND_IN_GRACE
    ago, by a process that has ended (or this one)."""
    try:
        if folder.is_symlink() or not folder.is_dir() or not folder.name.startswith(STAND_IN):
            return False
        names = []
        with os.scandir(folder) as entries:
            for e in entries:
                if not e.is_file(follow_symlinks=False):
                    return False  # a folder in it: not one of ours
                names.append(e.name)
        if STAND_IN_MARK in names:
            mark = json.loads((folder / STAND_IN_MARK).read_text("utf-8"))
            made, by = float(mark.get("time")), mark.get("by")
            if type(by) is int and by != os.getpid() and _pid_alive(by):
                return False  # its maker is still on it
        elif "plugin_life.py" in names:  # an older build's stand-in (no marker)
            if 'STAND_IN = "ai-room-cleaner-"' not in (folder / "plugin_life.py").read_text("utf-8", errors="replace"):
                return False
            made = folder.stat().st_mtime
        else:
            return False
    except (OSError, ValueError, TypeError, AttributeError):
        return False
    return time.time() - made >= STAND_IN_GRACE


def drop_stand_in(folder):
    """A stand-in of ours, file by file, once nothing runs from it: RUNNING and the .exe first (held:
    it stays whole, for the next try), then the rest, then its empty folder. Never by force. True
    when the folder is gone."""
    folder = Path(folder)
    try:
        names = [e.name for e in os.scandir(folder) if e.is_file(follow_symlinks=False)]
    except FileNotFoundError:
        return True
    except OSError:
        return False
    first = [n for n in names if n == RUNNING] + [n for n in names if n.lower().endswith(".exe")]  # in this order
    for name in first + [n for n in names if n not in first]:
        try:
            (folder / name).unlink()
        except FileNotFoundError:
            continue
        except OSError:
            return False  # held (or refused): the next try
    try:
        folder.rmdir()
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def sweep_stand_ins():
    """THE STAND-IN's next chance: each stand-in of ours left in the temp folder (stand_in_left), taken
    as drop_stand_in takes it; never the one this program runs from. The folders that went."""
    import tempfile
    here = Path(__file__).resolve().parent
    gone = []
    try:
        found = sorted(Path(tempfile.gettempdir()).glob(STAND_IN + "*"))
    except OSError:
        return gone
    for folder in found:
        if folder != here and folder != STAND_IN_MADE[0] and stand_in_left(folder) and drop_stand_in(folder):
            gone.append(str(folder))
    return gone


# THE FINISH (REMOVAL 14): after a removal the panel (or the last side's uninstall) starts it from a
# new stand-in, apart: once the removal's command has ended it takes this side's plugin out of its
# App with the App's own command line (`--take`, finish_take: only while the side is not set up again
# and the App's list is as the look showed), or, when no command line can (manual_step), leaves that
# to the owner. Then, for FINISH_FOR at most, it confirms each side's App part (THE APP CONFIRM: this
# side's and one the other side left) and runs THE LAST TIDY, until no App part waits; then it goes,
# and its stand-in with it. It was chosen over a startup entry (which would outlive a removal that
# means nothing of ours stays): what it cannot see in its time, the next run of ours confirms, and
# the removal's own words say what is left if none ever runs again (the panel's last tidy row).
FINISH_FOR = 1800.0  # seconds it keeps confirming: the owner may take the plugin out by hand meanwhile
FINISH_WAITS = (2.0, 3.0, 5.0, 10.0)  # seconds between its looks; then every 10 s
FINISH_LOCK_WAIT = 10.0
PLUGIN_OUT_WAIT = 5.0  # seconds after the removal's command ended before the plugin is taken out
PLUGIN_OUT_PATIENCE = 120.0  # the longest wait for that command to end


def plugin_out_note(side):
    """Written only when taking this side's plugin out of its app in the background failed. Its name
    is this side's, so the next removal takes it away too."""
    return STATE / f"plugin-out-{side}.json"


def plugin_out_end(side):
    """The receipt of the last background plugin-out, written by it every time: {run, state (done,
    failed, skipped; manual when the owner takes it out by hand), what it saw}. The removal screen
    still open (or the Codex conversation) asks for its own run's."""
    return STATE / f"plugin-out-end-{side}.json"


def note_plugin_out_end(side, run_id, state, **seen):
    if not run_id:
        return
    path = plugin_out_end(side)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps({"run": run_id, "state": state, **seen, "when": now()}, ensure_ascii=False)
                      + "\n").encode("utf-8"))


def finish_argv(side, after, run_id=None, take=None, for_=FINISH_FOR):
    """THE FINISH's command line, from a new stand-in; None when no stand-in can be made. `take`
    {home, mark, round}: it takes this side's plugin out of its App first."""
    made = stand_in()
    if made is None:
        return None
    exe, script = made
    if take and side == "codex" and (HERE / "ai_room.py").is_file():
        # The app can remove its own cache while this background process is running. Carry
        # discovery with the stand-in, which otherwise contains only plugin_life and the runtime.
        try:
            shutil.copyfile(HERE / "ai_room.py", script.with_name("ai_room.py"))
        except OSError:
            drop_stand_in(script.parent)
            return None
    argv = [str(exe), "-I", "-B", str(script), "finish", "--side", side, "--after", str(int(after)),
            "--for", str(for_)]
    argv += ["--run", run_id] if run_id else []
    if take:
        argv += ["--take", "--home", str(take["home"]), "--app-mark", str(take["mark"])]
        argv += ["--round", json.dumps(round_of(take["round"]), ensure_ascii=False)] if take.get("round") else []
    return argv


def start_finish(side):
    """THE FINISH, confirming only, apart from this command (the last side's uninstall when an App part
    still waits). True when it was started."""
    argv = finish_argv(side, os.getpid())
    return argv is not None and start_apart(argv) is not None


def _left_ids(side, home):
    snap = app_snapshot(side, home)
    return None if snap["state"] == "unknown" else snap["ids"]


def finish_take(side, home, mark, run_id, round_):
    """THE FINISH's App step: this side's plugin out of its App with the App's command line, only
    while the side is not set up again and the App's list is as the look showed (`mark`). The receipt
    (plugin_out_end) says how it went; a failure is noted for the next removal too (plugin_out_note),
    unless the side was set up again. Its App part ends only by THE APP CONFIRM."""
    home = Path(home)

    def still():
        return not mine_of(record(), side) and mark_same(app_mark(side, home), mark)

    def skipped():
        note_plugin_out_end(side, run_id, "skipped", left=_left_ids(side, home))
        return {"side": side, "skipped": True}
    try:
        if not still():
            return skipped()
        out = take_plugin_out(side, home, still=still)
        if out.get("skipped"):
            return skipped()
        if out["manual"] or out["failed"]:
            if mine_of(record(), side):  # set up again meanwhile: the note would be about the new one
                return skipped()
            failed = out["failed"] or ["App 的紀錄裡還在"]
            note_plugin_out_end(side, run_id, "failed", failed=failed, ids=out["ids"], left=_left_ids(side, home))
            path = plugin_out_note(side)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((json.dumps({"failed": failed, "ids": out["ids"], "when": now(), "time": time.time()},
                                         ensure_ascii=False) + "\n").encode("utf-8"))
            return out
        out["confirm"] = app_wait_done(side, round_) if round_ else None
        note_plugin_out_end(side, run_id, "done", removed=out["removed"], left=_left_ids(side, home),
                            confirm=out["confirm"])
        return out
    except Exception as exc:  # whatever stopped it, the removal screen learns it did not finish
        try:
            note_plugin_out_end(side, run_id, "failed", failed=[f"背景程式出錯（{type(exc).__name__}）"])
        except OSError:
            pass
        return {"side": side, "error": type(exc).__name__}


def watch_apps(for_):
    """THE APP CONFIRM for both sides, then THE LAST TIDY, again and again for `for_` seconds at most,
    until no side's App part waits. ({side: the last why not, None once ended}, what the tidy took)."""
    stop_at = time.monotonic() + for_
    said, cleared, n = {}, [], 0
    while True:
        said.update(confirm_apps(FINISH_LOCK_WAIT))
        cleared += clear_leftovers(FINISH_LOCK_WAIT)
        if not app_waits() or time.monotonic() >= stop_at:
            return said, cleared
        time.sleep(FINISH_WAITS[min(n, len(FINISH_WAITS) - 1)])
        n += 1


def finish(side, after=None, for_=FINISH_FOR, run_id=None, home=None, mark=None, round_=None, take=False):
    """THE FINISH (see above). Its report (what it took, the Python it ran by) goes to trash/<date>/
    when it took anything: the App's plugin or THE LAST TIDY's files (the receipt goes with those)."""
    deadline = time.time() + PLUGIN_OUT_PATIENCE
    while after and _pid_alive(after) and time.time() < deadline:
        time.sleep(0.5)
    sweep_stand_ins()
    out = {"side": side, "run": run_id, "python": sys.executable}
    if take:
        time.sleep(PLUGIN_OUT_WAIT)
        out["app"] = finish_take(side, home, mark, run_id, round_)
    out["confirmed"], out["cleared"] = watch_apps(for_)
    if (out["cleared"] or (out.get("app") or {}).get("removed")) and ROOM.is_dir():  # said in trash/, as later's
        try:
            bin_ = TRASH / time.strftime("%Y%m%d")
            bin_.mkdir(parents=True, exist_ok=True)
            (bin_ / f"finish-{side}-{time.strftime('%H%M%S')}.json").write_bytes(
                (json.dumps(dict(out, when=now()), ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
        except OSError:
            pass
    return out


LATER_WAITS = (2.0, 5.0, 10.0, 30.0)  # seconds between later tries; then every 30 s


def try_later(side, report, still_gone, retry_for):
    """Try again what a program held, until it is all done, `retry_for` seconds pass, or it is time
    to stop: this side set up again, or a newer removal wrote its own record (still_gone and the
    record's id, checked in the install lock on each try). Then, if the record is still this one, it
    is written again with what came of it (note_removal): what is still held keeps waiting (a removal
    again tries it with its original expectation), what was changed is kept, what was removed leaves
    it; it is closed when nothing it lists is on disk."""
    note_id = report.get("later_note")

    def gone():
        return still_gone() and pending_is(side, note_id)
    stop_at = time.monotonic() + retry_for
    n = 0
    while report["in_use"] and time.monotonic() < stop_at:
        time.sleep(LATER_WAITS[min(n, len(LATER_WAITS) - 1)])
        n += 1
        if not retry_in_use(report, gone):
            break
    with install_lock():
        try:
            if pending_is(side, note_id):
                note_removal(side, report, taken=taken_paths(record(strict=True), side))
            report["record_left"] = path_state(in_use_note(side)) != "absent"
        except OSError:  # cannot be read or written now: the record stays as it was, every entry kept
            report["record_left"] = True
    if report["in_use"]:
        report.setdefault("in_use_left", []).extend(report["in_use"])
        report["in_use"] = []
    return report


def later(side, retry_for=600.0):
    """The later tries a manual removal started (start_later), from its removal record: only while
    this side is not set up again. A record that cannot be read now is read again a while, never taken
    as none. When they ended the last wait, THE LAST TIDY. A report goes to trash/<date>/."""
    stop_at, n = time.monotonic() + retry_for, 0
    while True:
        try:
            note = removal_record(side, live=False)
            break
        except RecordUnreadable as exc:
            if time.monotonic() >= stop_at:
                return {"side": side, "removed": [], "in_use": [], "record_unreadable": exc.path}
            time.sleep(LATER_WAITS[min(n, len(LATER_WAITS) - 1)])
            n += 1
    report = {"side": side, "removed": [], "in_use": list(note.get("in_use") or []),
              "in_use_sha": dict(note.get("in_use_sha") or {}), "gen": note.get("gen"),
              "install": [None, note.get("install")], "later_note": note.get("id")}
    for path, why in (note.get("kept") or {}).items():  # kept: the owner's, and all inside it (THE ONE DELETE)
        if path_state(path) != "absent":
            report.setdefault(why, []).append(path)
    if report["in_use"]:
        try_later(side, report, lambda: not mine_of(record(strict=True), side), retry_for)
        report["cleared"] = clear_leftovers()
        bin_ = TRASH / time.strftime("%Y%m%d")
        bin_.mkdir(parents=True, exist_ok=True)
        (bin_ / f"later-{side}-{time.strftime('%H%M%S')}.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    return report


# THE LAST TIDY (B1F16, REMOVAL 14): once the removal of the last side is completely done, every
# state file of ours it recognises is deleted directly, not moved to trash (the owner, 12-09: low-risk
# files go directly, and these 「要，一起刪」), then each folder of ours under state/, state/ and the
# shared folder, each only once empty. config.json, trash/ (the Bot's token, recoverable on purpose),
# notes and the owner's own files, relay-ask.json (a question for the owner a new setup asks), the
# removal records (closed by their rounds, never here) and whatever a removal kept, or nobody
# recognises, stay.
# Every kind of file it deletes, all under state/ but registry.json (clear_leftovers decides them):
#   removal notes    removed-<side>.json, plugin-out-end-<side>.json, plugin-out-<side>.json (OWN_NOTES)
#   Python notes     python-switch.json, python-finish-<copy>.json, python-copies.json, python-missing.txt
#                    (_drop_python_notes, once no copy they speak of is there)
#   the registry     registry.json in the shared folder, emptied (_drop_registry)
#   logs             collector-claude.log, collector-codex.log, manager.log and each one's .log.1 (LOGS):
#                    what a collector or the manager wrote about itself, ending with its last line
#                    (its side removed): taken once none of them runs, as each line of ours begins
#   empty locks      registry.lock, room-setup.lock, roles.lock, install.lock (SHARED_LOCKS); and
#                    (TIDY_TOP, TIDY_SUB) receiver-/poller-<side>.lock, manager.lock,
#                    helper-move.lock (setup's, around every on, off or move of the helper),
#                    registry-codex.lock, token-window-/start-/step8-<side>.lock,
#                    codex-checks/<conversation>.lock, codex-wake/<conversation>.lock
#   program notes    (TIDY_TOP, JSON) receiver-/poller-/roster-msg-/roster-pub-/poll-cursor-/control-/
#                    marks-/poll-error-/activity-/sync-/plugin-cleanup-/plugin-presence-/plugin-/
#                    startup-/setup-token-/setup-<side>.json, thread-names.json, roles-sync.json (only
#                    once it lists no role this computer made: one left is the owner's to remove by
#                    hand, and its record stays), role-bots.json, claims-pruned.json, codex-app.json,
#                    commands-<side>.json, manager.json (the helper's heartbeat, D2), room-setup.json,
#                    relay-taken.json, roster-view.json (what the other computers published, as the
#                    core last read it); acks-<side>.jsonl (JSON lines)
#   one-line marks   poke-<side> (the collector's nudge), hook-seen-<side>.txt (hook.cmd's)
#   conversations'   (TIDY_SUB) inbox/<id>.jsonl, read/ notified/ woke/ waiters/ idle/ codex-checks/
#                    codex-windows/<id>.json, busy/<id> (empty), claims/<key> (a short note or none),
#                    codex-interruptions/<id>/<sha256>.json: of every conversation the registry no
#                    longer lists (one registered since is in use: its files stay, and all of them
#                    while the registry cannot be read; those of a batch went with their round already)
#   app sessions'    (TIDY_SUB) claude-host/<app session>.json (which conversation id the app session
#                    has now, the core's THE FOLLOW), .tell (its one line still to say) and .lock (empty):
#                    named by an id the desktop app gives, any letters and digits, so the two notes go
#                    only as a JSON object with no field but the ones the core writes (TIDY_FIELDS);
#                    of every app session no entry on the registry still has
#   crash leftovers  <a JSON name above>.<process>.tmp (a write cut short), inbox/<id>.jsonl.<process>
#                    .taking / .marking (a take cut short), inbox/<id>.jsonl.<process>-<time>-<n>.taking
#                    (queued under an id the conversation had before, set aside for its new one)
# Each is recognised by where it is, its name and its content as read now (TIDY_KIND: an empty lock
# nobody holds, JSON, JSON with known fields only, JSON lines, empty, one short line, a short note),
# and goes through THE ONE DELETE with the SHA-256 of that reading, checked again right before the
# delete (written to since: it stays). A file of ours a program holds stays. A collector whose side
# was removed makes neither state/ nor its log again (collector_log).
# "Completely done" (still_waiting, read in the install lock): no side set up (no install record, no
# 1.9.x side), no removal of either side waiting (nothing in use, no App part to confirm, no local
# steps under way, no cleaner on its way) and no collector, poller or manager holding its lock. While
# anything waits nothing here is touched: the step that ends the wait does it then (uninstall's end,
# `later`, `cleanup` once its claim is let go, remove()'s end, THE FINISH, and whatever of ours runs
# next: THE APP CONFIRM). A stopped round never gets here (THE STOP GATE).
# A lock file goes only when it is empty and nobody holds it (taken, let go, then deleted; held or
# written to: it stays; only on Windows, where a file another program has open cannot be deleted, so
# nobody loses a lock it holds); a removal note only with the fields this program writes (OWN_NOTES);
# registry.json, in its own lock, only as registry_ours says, with no conversation on it. The report
# lists what went (`cleared`).

SHARED_LOCKS = ("registry.lock", "room-setup.lock", "roles.lock")  # and install.lock, once let go of
RUNNING_LOCKS = {"claude": ("receiver-claude.lock", "poller-claude.lock"),
                 "codex": ("receiver-codex.lock", "poller-codex.lock", "gateway-codex.lock")}  # held while a program collects


def running_locks(side):
    """The locks this side's always-on programs hold while they run: its collector's, and the
    helper's (manager.lock) on the side that runs it (Claude's when none does, as before)."""
    return RUNNING_LOCKS[side] + (("manager.lock",) if side == (helper_side() or "claude") else ())
OWN_NOTES = (  # under state/: the name, the fields it always has, the fields it may have
    ("removed-{side}.json", {"when", "at"}, {"restart"}),  # uninstall's last write (and setup's restart)
    ("plugin-out-end-{side}.json", {"run", "state", "when"}, {"removed", "left", "failed", "ids", "confirm"}),
    ("plugin-out-{side}.json", {"failed", "ids", "when", "time"}, set()))  # the panel's plugin-out: its end, its failure
REGISTRY_FIELDS = {"version", "sessions"}  # all the core writes in registry.json
EMPTY_SHA = hashlib.sha256(b"").hexdigest()
# The always-on programs' logs under state/ (the core's collector_log, the manager's log), each also
# as rotated (.log.1). Every line they write begins with its time, "12-09 17:45:00 ".
LOGS = ("collector-claude.log", "collector-codex.log", "manager.log")
LOG_LINE = re.compile(rb"\d\d-\d\d \d\d:\d\d:\d\d ")
LOG_MAX = 4_000_000  # they turn over at 200 kB (collector) and 500 kB (manager): far bigger is not ours


def read_registry():
    """registry.json as it is now: its data; {} when there is none; None when it cannot be read now."""
    try:
        return json.loads(retry((ROOM / "registry.json").read_bytes).decode("utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None


def registry_ours(data, sides=SIDES):
    """registry.json's `data` holds nothing but the core's own fields, and conversations of `sides`
    only: once they are off it, it is the core's emptied list, which THE LAST TIDY takes."""
    if not isinstance(data, dict) or not set(data) <= REGISTRY_FIELDS:
        return False
    version, sessions = data.get("version", 1), data.get("sessions", [])
    return type(version) is int and version == 1 and isinstance(sessions, list) \
        and all(isinstance(s, dict) and s.get("side") in sides for s in sessions)


def lock_in_use(name):
    """A program holds the lock file state/<name> now (or it cannot be told): taking it at once fails."""
    if path_state(STATE / name) == "absent":
        return False
    try:
        with FileLock(name, 0, "held"):
            return False
    except OSError:  # TimeoutError too: held
        return True


def cleaner_gone(side):
    """No cleaner of this side is on its way: no claim, or its cleaner is this process or has ended."""
    path = STATE / f"plugin-cleanup-{side}.json"
    if path_state(path) == "absent":
        return True
    cleaner = read_json(path, {}).get("cleaner")
    return type(cleaner) is int and (cleaner == os.getpid() or not _pid_alive(cleaner))


def still_waiting():
    """Why the removal of the last side is not completely done yet, "" when it is (THE LAST TIDY).
    Read in the install lock; a record that cannot be read now is a reason too."""
    try:
        rec = record(strict=True)
        if rec["sides"] or rec.get("core"):
            return "a side is set up"
        for side in SIDES:
            if side_info(rec, side, strict=True) is not None:
                return f"{side} is set up the old way"
            note = removal_record(side, live=False)
            if note.get("app_wait") or note.get("stage") == "local" \
                    or any(path_state(p) != "absent" for p in note.get("in_use") or []):
                return f"the removal of {side} waits"
            if not cleaner_gone(side):
                return f"a cleaner of {side} is on its way"
            held = [name for name in running_locks(side) if lock_in_use(name)]
            if held:
                return f"{held[0]} is held"
    except RecordUnreadable as exc:
        return f"a record cannot be read now: {exc}"
    return ""


def _drop(path, digest, first, done):
    """One leftover through THE ONE DELETE, as `digest` says it is: held now, changed or kept, it stays."""
    try:
        if delete_one(Path(path), dict(first, files={str(path): digest})) == "removed":
            done.append(str(path))
    except OSError:
        pass  # a program holds it now


def _drop_note(path, need, may, first, done, fits=None):
    """A removal note of this program's own (OWN_NOTES, PYTHON_NOTES), only with its fields as read
    now (and, with `fits`, only when fits(data) says so)."""
    if path_state(path) != "there":
        return
    try:
        raw = retry(path.read_bytes)
        data = json.loads(raw.decode("utf-8-sig"))
    except (OSError, ValueError):
        return  # cannot be read now: it stays
    if isinstance(data, dict) and need <= set(data) <= need | may and (fits is None or fits(data)):
        _drop(path, hashlib.sha256(raw).hexdigest(), first, done)


# THE LAST SIDE'S PYTHON's own notes under state/, THE LAST TIDY's too, each once no copy it speaks of
# is on disk (path_state "absent", for certain): the pending switch (no side is set up to switch),
# each download's finish record (FINISH_NOTE: its copy gone), the records of python/ (COPIES: every
# copy it lists gone) and the hooks' note that python.txt named a Python that was not there
# (PYTHON_MISSING: one line, as hook.cmd writes it).
PYTHON_MISSING = STATE / "python-missing.txt"  # written by hook.cmd; read by the setup panel and status
SWITCH_FIELDS = {"to", "zips", "why", "by", "at", "left"}  # pend_note's
FINISH_FIELDS = {"ours", "tag", "claim", "used", "why", "by", "at"}  # note_choice's


def gone_copy(tag):
    return bool(PRIVATE_TAG.match(str(tag))) and path_state(PRIVATE / str(tag)) == "absent"


def _drop_python_notes(first, done):
    _drop_note(NOTE_PENDING, SWITCH_FIELDS, set(), first, done)
    try:
        finishes = sorted(p for p in STATE.iterdir() if p.name.startswith("python-finish-") and p.suffix == ".json")
    except OSError:
        finishes = []  # cannot be listed now: they stay
    for path in finishes:
        tag = path.name[len("python-finish-"):-len(".json")]
        _drop_note(path, FINISH_FIELDS, set(), first, done, lambda d, t=tag: d.get("tag") == t and gone_copy(t))
    _drop_note(COPIES, {"copies"}, set(), first, done,
               lambda d: isinstance(d["copies"], dict) and all(gone_copy(t) for t in d["copies"]))
    if path_state(PYTHON_MISSING) == "there":
        try:
            raw = retry(PYTHON_MISSING.read_bytes)
        except OSError:
            return  # cannot be read now: it stays
        if len(raw) <= 4096 and raw.count(b"\n") <= 1 and b"\0" not in raw:
            _drop(PYTHON_MISSING, hashlib.sha256(raw).hexdigest(), first, done)


def _drop_registry(first, done):
    """registry.json, in the core's registry lock: only the core's, with no conversation on it."""
    path = ROOM / "registry.json"
    if path_state(path) != "there":
        return
    try:
        with FileLock("registry.lock", 3.0, "busy"):
            raw = retry(path.read_bytes)
            if registry_ours(json.loads(raw.decode("utf-8-sig")), sides=()):
                _drop(path, hashlib.sha256(raw).hexdigest(), first, done)
    except (OSError, ValueError):  # busy (TimeoutError), or cannot be read now: it stays
        pass


def _drop_logs(first, done):
    """The always-on programs' logs (LOGS), each as read now: text that begins as their lines do.
    Called once none of them runs (still_waiting), so nothing writes to one any more."""
    for name in LOGS:
        for path in (STATE / name, STATE / f"{name}.1"):
            if path_state(path) != "there":
                continue
            try:
                raw = retry(path.read_bytes)
            except OSError:
                continue  # cannot be read now: it stays
            if len(raw) <= LOG_MAX and b"\0" not in raw and LOG_LINE.match(raw):
                _drop(path, hashlib.sha256(raw).hexdigest(), first, done)


def _drop_lock(name, first, done):
    """An empty shared lock file nobody holds: taken and let go (a file open here cannot be deleted),
    then deleted. Held, or written to: it stays. Not elsewhere than Windows: there a waiter could
    keep the lock of a file deleted under it while another takes a new one of the same name."""
    if os.name == "nt" and path_state(STATE / name) == "there" and not lock_in_use(name):
        _drop(STATE / name, EMPTY_SHA, first, done)



# THE LAST TIDY's kinds by place and name (REMOVAL 14), each with the content it must have as read now
# (tidy_fits). The names come from what writes them: the core (ai_room.py, ai_room_check.py), the
# Codex program, the manager, plugin_setup.py, this file and hook.cmd.
_SIDE = "(?:claude|codex)"
_SID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_TMP = r"(?:\.\d+\.tmp)?"  # write_json's own tmp file, left by a write cut short
TIDY_TOP = (  # directly under state/: (name, kind)
    (rf"(?:receiver|poller|token-window|start|step8)-{_SIDE}\.lock|(?:manager|registry-codex|helper-move|gateway-codex|keep|keep-ask)\.lock", "lock"),
    (rf"(?:(?:receiver|poller|roster-msg|roster-pub|poll-cursor|control|marks|poll-error|activity|sync|"
     rf"plugin-cleanup|plugin-presence|plugin|startup|setup-token|setup)-{_SIDE}|thread-names|"
     rf"role-bots|claims-pruned|codex-app|commands-{_SIDE}|manager|room-setup|relay-taken|roster-view|"
     rf"keep-task|keep|keep-ask|keep-direct)\.json{_TMP}|"
     rf"roles-sync\.json\.\d+\.tmp", "json"),
    (r"roles-sync\.json", "roles"),  # the roles this computer made: only once none is left on record
    (rf"acks-{_SIDE}\.jsonl", "jsonl"),
    (rf"poke-{_SIDE}|hook-seen-{_SIDE}\.txt", "line"),
)
_BY_ID_JSON = ((rf"{_SID}\.json{_TMP}", "json"),)
_HOST = r"[A-Za-z0-9_-]{1,120}"  # an app session's id, as the core takes one (ai_room.py: _host)
TIDY_SUB = {  # each folder of ours under state/: ((name, kind), ...) of the files in it
    # .taking / .marking: a take cut short; <process>-<time>-<n>.taking: set aside by _carry_inbox
    "inbox": ((rf"{_SID}\.jsonl(?:\.\d+\.(?:taking|marking)|\.\d+-\d+-(?:\d+|inbox)\.taking)?", "jsonl"),),
    "claude-host": ((rf"{_HOST}\.json{_TMP}", "host"), (rf"{_HOST}\.tell{_TMP}", "tell"), (rf"{_HOST}\.lock", "lock")),
    "read": _BY_ID_JSON, "notified": _BY_ID_JSON, "woke": _BY_ID_JSON, "waiters": _BY_ID_JSON,
    "idle": _BY_ID_JSON, "codex-windows": _BY_ID_JSON,
    "codex-checks": _BY_ID_JSON + ((rf"{_SID}\.lock", "lock"),),
    "codex-wake": ((rf"{_SID}\.lock", "lock"),),
    "busy": ((_SID, "empty"),),
    "claims": ((r"[^\\/]+", "note"),),
}
TIDY_DEEP = {"codex-interruptions": (_SID, ((rf"[0-9a-f]{{64}}\.json{_TMP}", "json"),))}  # <folder>/<id>/<file>
TIDY_MAX = 4_000_000  # bigger than any of them grows: not ours
# A name the product does not choose itself (an app session's id) says too little: these go only as a
# JSON object with no field but the ones the core writes there (_note_host, _follow_locked).
TIDY_FIELDS = {"host": {"session", "not", "refused"}, "tell": {"to", "from", "label"}}


def tidy_fits(kind, raw):
    """`raw`, as read now, is the content a file of this kind has when one of ours wrote it."""
    if kind in ("lock", "empty"):
        return raw == b""
    if len(raw) > TIDY_MAX or b"\0" in raw:
        return False
    if kind == "line":  # one short line of plain ASCII (an event name, a time), then its line end
        return len(raw) <= 256 and all(32 <= c < 127 for c in raw.rstrip(b"\r\n"))
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False
    if kind == "note":  # a claim: empty, or a short note
        return len(raw) <= 4096
    try:
        if kind == "roles":  # a role still listed is the owner's to remove by hand (the removal said so)
            data = json.loads(text)
            return isinstance(data, dict) and not data.get("made")
        if kind == "json":
            return isinstance(json.loads(text), (dict, list))
        if kind in TIDY_FIELDS:
            data = json.loads(text)
            return isinstance(data, dict) and set(data) <= TIDY_FIELDS[kind]
        return all(isinstance(json.loads(line), (dict, list)) for line in text.splitlines() if line.strip())
    except ValueError:
        return False


def _tidy_files():
    """([(path, kind)] of the files under state/ THE LAST TIDY recognises by place and name, [the
    folders of ours they are in]). A folder that cannot be listed now: nothing in it is found."""
    found, folders = [], []

    def files_in(folder, rules):
        try:
            with os.scandir(folder) as entries:
                for e in entries:
                    if e.is_file(follow_symlinks=False):
                        kind = next((k for name, k in rules if re.fullmatch(name, e.name)), None)
                        if kind:
                            found.append((Path(e.path), kind))
        except OSError:
            pass

    def ours(folder):
        return not folder.is_symlink() and folder.is_dir()
    files_in(STATE, TIDY_TOP)
    for name, rules in TIDY_SUB.items():
        if ours(STATE / name):
            folders.append(STATE / name)
            files_in(STATE / name, rules)
    for name, (inner, rules) in TIDY_DEEP.items():
        if not ours(STATE / name):
            continue
        folders.append(STATE / name)
        try:
            subs = [STATE / name / e.name for e in os.scandir(STATE / name) if re.fullmatch(inner, e.name)]
        except OSError:
            continue
        for sub in subs:
            if ours(sub):
                folders.append(sub)
                files_in(sub, rules)
    return found, folders


def _registered():
    """The conversation ids registry.json still lists (any side: one registered after a removal let
    go is in use), and the app sessions its entries have (`host`: their notes under claude-host/);
    None when it cannot be read now (then every conversation's file stays)."""
    path = ROOM / "registry.json"
    if path_state(path) == "absent":
        return set()
    try:
        data = json.loads(retry(path.read_bytes).decode("utf-8-sig"))
    except (OSError, ValueError):
        return None
    sessions = data.get("sessions") if isinstance(data, dict) else None
    if not isinstance(sessions, list):
        return None
    return ({str(s.get("session")).lower() for s in sessions if isinstance(s, dict) and s.get("session")}
            | {str(s["host"]) for s in sessions if isinstance(s, dict) and s.get("host")})


def _drop_kinds(first, done):
    """Each state file THE LAST TIDY recognises (_tidy_files), as its kind says (tidy_fits), through
    THE ONE DELETE with the SHA of this reading. The folders of ours they are in (empty_folders next).
    A file of a conversation the registry still lists stays (all of them while it cannot be read)."""
    found, folders = _tidy_files()
    live = _registered()
    for path, kind in found:
        if path.parent != STATE:  # a conversation's own file (its id in its name or folder)
            ids = set(re.findall(_SID, str(path.relative_to(STATE)).lower()))
            if path.parent.name == "claude-host":  # an app session's: while an entry still has it
                ids.add(path.name.split(".")[0])
            if live is None or ids & live:
                continue
        if kind == "lock":
            if os.name == "nt" and not lock_in_use(str(path.relative_to(STATE))):
                try:
                    if retry(path.read_bytes) == b"":
                        _drop(path, EMPTY_SHA, first, done)
                except OSError:
                    pass  # held or cannot be read now: it stays
            continue
        try:
            raw = retry(path.read_bytes)
        except OSError:
            continue  # cannot be read now: it stays
        if tidy_fits(kind, raw):
            _drop(path, hashlib.sha256(raw).hexdigest(), first, done)
    return folders


def clear_leftovers(wait=LOCK_WAIT):
    """THE LAST TIDY: when the removal of the last side is completely done (still_waiting), delete the
    plugin's own state files, each only as it is expected to be, then its folders once empty. Returns
    the paths that went: none while anything waits (the step that ends the wait does it then), the
    install lock stays busy for `wait` seconds, or a record cannot be read now."""
    done, first = [], {"files": {}, "kept": {}}
    if path_state(STATE) == "absent":
        return done  # all gone already: the lock would make state/ again
    try:
        with install_lock(wait):
            if still_waiting():
                return done
            for side in SIDES:  # whatever a removal kept, and all inside it, stays here too
                first["kept"].update(removal_record(side, live=False).get("kept") or {})
            for side in SIDES:
                for name, need, may in OWN_NOTES:
                    _drop_note(STATE / name.format(side=side), need, may, first, done)
            _drop_python_notes(first, done)
            _drop_logs(first, done)
            _drop_registry(first, done)
            for name in SHARED_LOCKS:
                _drop_lock(name, first, done)
            folders = _drop_kinds(first, done)
    except OSError:  # the install lock busy (TimeoutError), a record that cannot be read now
        return done
    _drop_lock("install.lock", first, done)  # let go of just above
    gone, _ = empty_folders([*folders, STATE, ROOM], first)  # each only once empty
    return done + gone


def uninstall(side, dry_run=False, still=None, expect=None, alone=False, later_tries=True, watch=True, tell=None):
    """Take away this side's programs, state and record; when no side is left, the shared core
    too. What people put in the shared folder (settings, notes, attachments, backups) is listed,
    never removed. `still(record)`, asked in the install lock before anything is touched, can call
    it off (the cleaner: the plugin came back). `expect`, the side_mark of a look before, is checked
    there too: when a look now differs nothing is done (`look_changed`). `alone`: a look as if the other
    side had gone first (both are removed, the other one first). `later_tries`: what a program still
    holds is tried again by a program of its own (the cleaner tries itself). A record it decides by
    that cannot be read now: nothing is done (record_unreadable). The last side, its removal not
    stopped: THE LAST TIDY at the end (the cleaner's once its claim is let go); when an App part of
    either side still waits then, THE FINISH, confirming only (`watch`: the caller does not start one
    of its own). `tell` (the cleaner's, THE NOTICE BEFORE): asked once, when the round can no longer be
    called off and before anything of this side is taken; what it answers is the report's `notice`.
    Returns a report."""
    with install_lock():
        try:
            if still is not None and not still(record(strict=True)):
                return dict(_report(side, dry_run), abandoned=True)
            if expect is not None and side_mark(_uninstall_locked(side, True, alone)) != expect:
                return dict(_report(side, dry_run), abandoned=True, look_changed=True)
            report = _uninstall_locked(side, dry_run, alone, tell)  # reads all its records before any act
        except RecordUnreadable as exc:
            return unreadable_report(side, dry_run, exc)
    if later_tries and report.get("later_note") and not round_stopped(report):  # THE STOP GATE
        report["later"] = start_later(side)
    # A token file the owner named in config.json is his: listed, never moved here (the cleaner
    # moves it to trash once the plugin is gone from its app).
    moving = {src for src, _ in report["token_moved"]}
    report["tokens_kept"] = [str(p) for p in token_paths(side) if p.is_file() and str(p) not in moving]
    if not dry_run and later_tries and report.get("other_side") is None and not round_stopped(report):
        report["cleared"] = clear_leftovers()
        for key in ("kept_for_you", "added"):  # what the round left, THE LAST TIDY may take (its kinds)
            if key in report:
                report[key] = [p for p in report[key] if p not in report["cleared"]]
        if watch and app_waits():  # an App part confirmed by nothing of ours otherwise: THE FINISH
            report["watch"] = start_finish(side)
    return report


def _uninstall_locked(side, dry_run, alone, tell=None):
    """uninstall's work, in the install lock (a dry run changes nothing)."""
    report = _report(side, dry_run)
    decided = set()

    def take(path):
        """THE ONE DELETE for this removal: `path` only as the round's first list has it, once."""
        key = str(path)
        if key in decided:
            return
        decided.add(key)
        try:
            done = delete_one(path, first, dry_run)
        except OSError:  # a program still has it open: removed once it stops, only as listed
            report["in_use"].append(key)
            report.setdefault("in_use_sha", {})[key] = first["files"].get(key)
            return
        note_outcome(report, key, done, first)

    # Every record that decides what is whose is read first, each for certain (THE RULE at
    # read_record): one that cannot be read now raises RecordUnreadable here, before anything is done.
    rec = record(strict=True)
    theirs = None if alone else side_info(rec, other(side), strict=True)
    mine = mine_of(rec, side)
    old = removal_record(side, live=False)  # what an earlier removal left: kept through close_removal
    ours = our_shortcut(side, True) or held_shortcut(side, True)  # before the state files go: its note is one
    pythons = copies_strict() if theirs is None else None  # THE LAST SIDE'S PYTHON: its records, for certain
    # This side's state, from all its records in order (side_state): its install record; else its
    # removal record (removed before, cleanup pending: a removal again goes by it); else the old way,
    # only when no removal record says it was removed before (removed_before: a round written only for
    # its App part, just before this, does not).
    before = old if not mine and removed_before(old) else {}
    report["install"] = install_mark(rec, side)
    report["gen"] = mine.get("gen")  # the install the removal belongs to (its removal record keeps it)
    report["app_home"] = mine.get("app_home") if mine else old.get("app_home")  # where its App keeps it
    if before:
        report["again"] = True
        report["install"][1], report["gen"] = before.get("install"), before.get("gen")
    listed = [*before.get("in_use", []), *before.get("kept", {})]
    report["shortcut_kept"] = [p for p in shortcuts_kept(side, ours) if not any(same_place(p, q) for q in listed)]
    try:  # THE ONE RECORD: the round's first write, confirmed, before anything is let go
        note = normal(open_round(side, rec, old, sessions=side_sessions(side), local=True, write=not dry_run))
    except OSError as exc:  # THE STOP GATE: nothing done; Discord, the files, the registry, the records as they were
        return dict(report, record_unwritten=str(in_use_note(side)), stopped=f"{RECORD_UNWRITTEN}（{exc}）")
    # Discord first: it needs this side's token, and for Codex its program, both still here.
    if tell is not None and not dry_run:  # THE NOTICE BEFORE: the round goes on from here, and says so first
        report["notice"] = tell()
    report["discord"] = discord_cleanup(side, theirs is None, mine, dry_run)
    # THE FIRST LIST: after Discord (a program of this side still running rewrites its state meanwhile),
    # before the first delete; written into the round's record and confirmed, or nothing is deleted.
    first = list_round(side, rec, note, before, ours, [*note["sessions"], *side_sessions(side)], theirs is None,
                       pythons)
    report["python_kept"] = first["python_kept"]
    if not dry_run and not note["listed"]:
        try:
            write_record(side, record_of(side, first))
        except OSError as exc:  # Discord is done; nothing deleted, the install record stays
            return dict(report, later_note="", record_kept=str(in_use_note(side)), stopped=f"{RECORD_KEPT}（{exc}）")
    running_from = private_tag_of(sys.executable)
    if not dry_run and running_from and any(getattr(private_part(p), "name", None) == running_from for p in first["files"]):
        prepare_stand_in()  # THE STAND-IN, while this Python's runtime is whole: the round takes it below
    for path in first["unlisted"]:
        note_outcome(report, path, "added", first)  # cannot be listed now: nothing in it is taken
    for path in first.get("for_other") or []:  # the helper's, while the other side still needs it
        report.setdefault("for_other", []).append(path)
        decided.add(path)
    for path, why in first["kept"].items():  # kept in an earlier round: the owner's, and all inside it
        if path_state(path) != "absent":
            note_outcome(report, path, why, first)
            decided.add(path)
    for name in (mine.get("files") or {}) if mine else () if before else LEGACY_OWN[side]:
        if path_state(ROOM / name) != "absent":
            take(ROOM / name)  # the same, or held now: removed, or in use with its listed SHA
    for path in first["in_use"]:  # what the round waits for, as recorded (a folder: once empty, below)
        if path in first["folders"] or path_state(path) == "absent":
            continue
        if (path in shared_paths() or private_part(path)) and theirs is not None:
            continue  # the other side uses it now: theirs
        if copy_wanted_again(path, first) != "no":
            continue  # python.txt names that copy anew (or cannot be read now): not taken, it waits
        take(Path(path))
    try:  # THE BATCH FIRST: the record has the batch before the registry lets go of it
        n, ids = drop_conversations(side, dry_run, first, listing=not note["listed"])
    except BatchUnwritten as exc:  # the registry untouched: what was done is listed, the install record stays
        return dict(report, later_note="", record_kept=str(in_use_note(side)), stopped=f"{RECORD_KEPT}（{exc}）")
    report["conversations"] = n
    found, _, _ = side_files(side, ids)  # what is there now: listed or not
    under_state = [p for p in first["files"] if Path(STATE) in Path(p).parents and Path(p) not in NOTES]
    for path in sorted({*found, *under_state}, key=lambda p: (-len(Path(p).parts), p)):
        if path_state(path) != "absent":
            take(Path(path))
    links = [p for p in first["files"] if Path(p).suffix.lower() == ".lnk" and same_place(Path(p).parent, STARTUP)]
    for path in ([ours["path"]] if ours else []) + links:  # setup made it, and it is as setup made it
        if path_state(path) != "absent":
            take(Path(path))
    bots, relay = allow_note()
    if side in bots or side in relay:
        report["allow_removed"] = bots.get(side) or True
        if side in relay:
            report["relay_removed"] = bots.get(side) or True  # its answers to slash commands no longer his
        if not dry_run:
            bots.pop(side, None)
            if not write_allow(bots, [s for s in relay if s != side]) and ALLOW_NOTE.exists():
                take(ALLOW_NOTE)
    # The token setup stored goes to trash (not deleted): the window can take it again.
    for path in setup_token_paths(side):
        if path.is_file():
            if dry_run:
                report["token_moved"].append([str(path), None])
                continue
            try:
                report["token_moved"].append([str(path), str(to_trash(side, path))])
            except OSError:  # held: stays where it is (never deleted by a later retry)
                report.setdefault("token_not_moved", []).append(str(path))
    sides = setup_sides()
    if side in sides:
        report["sides_removed"] = sides[side].get("bot_id") or True
        if not dry_run:
            sides.pop(side)
            if sides:
                write_json(SIDES_NOTE, {"sides": sides, "when": now()})
            else:
                take(SIDES_NOTE)
    rec["sides"].pop(side, None)
    rec.pop("core_held", None)  # whatever was held back for this side, the next look decides again
    if not dry_run:
        clear_problem(side)
        legacy = read_json(LEGACY_RECORD, {})
        if isinstance(legacy.get("sides"), dict) and side in legacy["sides"]:
            legacy["sides"].pop(side)
            write_json(LEGACY_RECORD, legacy)
    # KEEP: after the round's first list, before our own Python's copies go (the task's interpreter)
    report["keep"] = keep_removal(side, theirs, dry_run)
    report["other_side"] = theirs
    if theirs is None:
        # Only a core file this plugin or the record knows is removed (its first list has it with the
        # SHAs known for it); one edited by hand, or one nobody recorded (put there before the
        # plugins), is listed for the person instead.
        for name in CORE:
            path = ROOM / name
            if path_state(path) == "absent" or str(path) in decided:
                continue  # gone, or decided already
            if str(path) in first["files"] or covered(path, first["kept"]):
                take(path)  # only as one of the SHAs known for it (held: in use, removed later the same way)
            else:
                decided.add(str(path))
                note_outcome(report, path, "changed", first)  # nobody recorded it: not ours
        report["core_removed"] = not dry_run and path_state(ROOM / "ai_room.py") == "absent"
        for path in (PYTHON_NOTE, ROOM_SETUP) + ((FORMAT_NOTE,) if report["core_removed"] else ()):
            if path_state(path) != "absent":  # ROOM_SETUP: a first setup neither side finished
                take(path)
        # THE LAST SIDE'S PYTHON, after python.txt: each file of a listed copy, deepest first (held, the
        # removal's own Python among them: in use, tried again later from a stand-in)
        for path in sorted((p for p in first["files"] if private_part(p)), key=lambda p: (-len(Path(p).parts), p)):
            if path_state(path) != "absent":
                take(Path(path))
        rec.pop("core", None)
        rec.pop("core_held", None)
    gone, held = empty_folders(first["folders"], first, dry_run)  # the folders, each only once empty
    for folder in gone:
        note_outcome(report, folder, "removed", first)
    for folder in held:
        report["in_use"].append(folder)
        report.setdefault("in_use_sha", {})[folder] = {}  # held open: it goes the same way later
    if theirs is None:
        skip = {"plugins.json", "installed.json", "state", "__pycache__", PRIVATE.name}
        if registry_ours(read_registry()):  # the core's list of conversations: emptied, THE LAST TIDY takes it
            skip.add("registry.json")
        listed = {str(private_part(p)) for p in first["files"] if private_part(p)}  # the copies that go
        report["python_copies"] = sorted(listed)
        report["kept_for_you"] = sorted(str(p) for p in ROOM.iterdir()
                                        if p.name not in skip and str(p) not in report["removed"]) \
            if ROOM.is_dir() else []
        if PRIVATE.is_dir():  # under python/: all but the copies on the list (in use or kept: listed so)
            try:
                report["kept_for_you"] += sorted(str(p) for p in PRIVATE.iterdir()
                                                 if str(p) not in listed and str(p) not in report["removed"])
            except OSError:  # cannot be listed now: the folder, as it is
                report["kept_for_you"].append(str(PRIVATE))
    if not dry_run:
        # Prepare the new, switch last: the removal record (what a program still holds, tried again
        # later only as it was listed; what was kept) is written and confirmed on disk first; only then
        # does the install record that said whose the files were let go of this side. When it cannot
        # be written, the install record stays: the next removal still knows whose the files are.
        try:  # the round's last local write: its local steps done, its conversations handled
            report["later_note"] = close_removal(side, first, dict(report, stage="app", sessions=[]),
                                                 taken_paths(rec, side))
        except OSError:
            report.update(later_note="", record_kept=str(in_use_note(side)), stopped=RECORD_KEPT)
        else:
            if rec["sides"] or rec.get("core"):
                write_json(RECORD, rec)
            else:
                drop_install_record()
        # Last: an always-on program of this side still running looks at this on every round
        # and ends (core side_removed), even when plugin_life.py has gone with the last side.
        write_json(STATE / f"removed-{side}.json", {"when": time.time(), "at": now()})
    return report


# ---------------------------------------------------------------- KEEP: the always-on programs come back

# KEEP (build 82, REMOVAL 20). An always-on program started from inside an App (setup's own start) ends
# with that App: an App update ends everything under it, and before this only a Windows sign-in started
# them again. One task in Windows' Task Scheduler per Windows account, shared by both sides, runs this
# file's `keep` every five minutes (a repeating time trigger: a sign-in trigger is refused without
# administrator rights). The pass starts a set-up side's always-on program that is not running, and
# nothing else: it never ends a program, never touches pause, the roster, registrations or the queue,
# never wakes a conversation. Back normally within a few minutes; longer after repeated failures.
# The task is setup's only while what Windows reads back of it has the fingerprint the ledger
# (keep-task.json) keeps: one the owner switched off or changed is his, kept and reported, never
# written over. The ledger is written the project's way: the intent first, then the act, then what was
# read back. schtasks prints text in the system's language: only its exit codes and the XML it reads
# back are used, and the listing of task names (ours, never translated) to tell "not there" from
# "cannot tell" (an exit code alone is no proof a task is absent).
KEEP_LEDGER = STATE / "keep-task.json"  # {name, action, xml_sha, created, updated, sides, intent, refused, seen}
KEEP_BEAT = STATE / "keep.json"  # the pass's heartbeat: what it saw and started, per program
KEEP_ASK = STATE / "keep-ask.json"  # {asks: {id: ask}, receipts: {id: receipt}}: setup's asks to start now
KEEP_DIRECT = STATE / "keep-direct.json"  # {key: {at, pid}}: started by setup itself (under its App)
KEEP_LOCK, ASK_LOCK = "keep.lock", "keep-ask.lock"
KEEP_MARK = "[ai-room-setup:keep]"  # in the task's description: nobody types it by hand
KEEP_EVERY = "PT5M"
KEEP_GRACE = 120.0  # seconds after a start before the same program is started again, or counted failed
KEEP_TRIES = 3  # failed starts in a row before the pass backs off
KEEP_BACKOFF = (3600.0, 6 * 3600.0)  # the first back-off, doubling up to the second
KEEP_TELL_EVERY = 86400.0  # one notice to the owner per program at most this often (config keep_alert)
KEEP_CODEX_WAIT = 2  # passes in a row manager.lock is free before the Codex side's helper is started
ASK_WAIT = 8.0  # seconds setup waits for its ask's receipt (the task run once more half way)
ASK_LIFE = ASK_WAIT + 4.0  # an ask older than this is not done by a pass: setup gave up on it
KEEP_PROGRAM = {"claude": "Claude 的收件程式", "codex": "Codex 的收件程式", "helper": "常駐小程式"}
ASK_SKIPS = {"start": "start-{side}.lock", "helper-move": "helper-move.lock"}  # the lock its own operation holds
SCHTASKS = None  # tests put a stand-in here; None: the real one, and only for the real home on Windows


def _decode(raw):
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("mbcs" if os.name == "nt" else "latin-1", errors="replace")


def windows_tool(name):
    """A program that comes with Windows, by its place (System32): a program of that name next to this
    Python, in the folder this one was started in or earlier on PATH is never the one run. By its
    name alone only when it is not where Windows keeps it."""
    path = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32" / name
    return str(path) if path.is_file() else name


class Schtasks:
    """Windows' own schtasks.exe. Each call: its answer by exit code only (and the XML read back)."""

    def _run(self, *args):
        import subprocess
        try:
            r = subprocess.run([windows_tool("schtasks.exe"), *args], capture_output=True, timeout=60,
                               stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            return None, b""
        return r.returncode, r.stdout

    def create(self, name, xml):
        import tempfile
        fd, path = tempfile.mkstemp(prefix="ai-room-keep-", suffix=".xml")
        os.close(fd)
        try:
            Path(path).write_text(xml, "utf-16")
            return self._run("/create", "/tn", name, "/xml", path, "/f")[0] == 0
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    def query(self, name):
        """("found", its XML), ("absent", None) or ("unknown", None): absent only when the listing of
        every task could be read and does not hold the name."""
        code, out = self._run("/query", "/tn", name, "/xml")
        if code == 0:
            return "found", _decode(out)
        code, out = self._run("/query", "/fo", "csv", "/nh")
        if code != 0:
            return "unknown", None
        return ("unknown" if f"\\{name}\"".lower() in _decode(out).lower() else "absent"), None

    def run(self, name):
        return self._run("/run", "/tn", name)[0] == 0

    def delete(self, name):
        return self._run("/delete", "/tn", name, "/f")[0] == 0


def _real_home():
    """ROOM is this Windows account's own ~/.ai-room, its profile folder as Windows keeps it (not the
    USERPROFILE a test sets): only then does anything reach the real Task Scheduler."""
    try:
        import ctypes
        from ctypes import wintypes
        k32, adv, env = ctypes.windll.kernel32, ctypes.windll.advapi32, ctypes.windll.userenv
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        env.GetUserProfileDirectoryW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        token = wintypes.HANDLE()
        if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
            return False
        try:
            size, buf = wintypes.DWORD(1024), ctypes.create_unicode_buffer(1024)
            if not env.GetUserProfileDirectoryW(token, buf, ctypes.byref(size)):
                return False
        finally:
            k32.CloseHandle(token)
        return place_is(ROOM, Path(buf.value) / ".ai-room")
    except Exception:  # noqa: BLE001 - cannot tell: never the real scheduler
        return False


def scheduler():
    """The Task Scheduler to use, or None: none elsewhere than Windows, none for another home."""
    if SCHTASKS is not None:
        return SCHTASKS
    if os.name != "nt" or not _real_home():
        return None
    return Schtasks()


def keep_name():
    """One task per Windows account (two accounts may share the computer): by this account's ROOM."""
    return "AI Room keep " + hashlib.sha256(str(ROOM).lower().encode("utf-8")).hexdigest()[:12]


def keep_action(exe):
    return {"exe": str(exe), "args": ["-I", "-B", str(ROOM / "plugin_life.py"), "keep"]}


def keep_xml(action):
    import subprocess
    from xml.sax.saxutils import escape
    say = (f"{KEEP_MARK} Discord AI 討論室：定時看一下這台的收件程式和常駐小程式，沒在跑就叫它起來。"
           "兩邊的外掛都移除時，會一起拿掉。")
    return ('<?xml version="1.0" encoding="UTF-16"?>\n'
            '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
            f"  <RegistrationInfo><Description>{escape(say)}</Description></RegistrationInfo>\n"
            "  <Triggers><TimeTrigger><Repetition><Interval>" + KEEP_EVERY + "</Interval>"
            "<StopAtDurationEnd>false</StopAtDurationEnd></Repetition>"
            f"<StartBoundary>{time.strftime('%Y-%m-%dT%H:%M:%S')}</StartBoundary><Enabled>true</Enabled>"
            "</TimeTrigger></Triggers>\n"
            '  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType>'
            "<RunLevel>LeastPrivilege</RunLevel></Principal></Principals>\n"
            "  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>"
            "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>"
            "<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>"
            "<ExecutionTimeLimit>PT5M</ExecutionTimeLimit><Enabled>true</Enabled></Settings>\n"
            '  <Actions Context="Author"><Exec>'
            f"<Command>{escape(action['exe'])}</Command>"
            f"<Arguments>{escape(subprocess.list2cmdline(action['args']))}</Arguments>"
            f"<WorkingDirectory>{escape(str(ROOM))}</WorkingDirectory></Exec></Actions>\n"
            "</Task>\n")


def task_facts(xml):
    """What the XML Windows reads back says: its fingerprint (a canonical form: no layout, no
    namespaces, of the description only our mark), whether anything in it is switched off, its program and arguments and our mark.
    None when it does not read as XML."""
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", xml or ""))
    except (ET.ParseError, ValueError):
        return None

    def local(tag):
        return str(tag).rsplit("}", 1)[-1]

    def canon(e):
        # of the description only whether our mark is in it: its words come back through the console's
        # code page, which need not be able to say them (another language of Windows), and are not ours to guard
        text = (KEEP_MARK if KEEP_MARK in (e.text or "") else "") if local(e.tag) == "Description" else (e.text or "").strip()
        return ("<" + local(e.tag) + "".join(f" {local(k)}={v}" for k, v in sorted(e.attrib.items())) + ">"
                + text + "".join(canon(c) for c in e) + "</>")

    def first(name):
        return next(((e.text or "").strip() for e in root.iter() if local(e.tag) == name), "")
    return {"sha": hashlib.sha256(canon(root).encode("utf-8")).hexdigest(),
            "off": any(local(e.tag) == "Enabled" and (e.text or "").strip().lower() == "false" for e in root.iter()),
            "command": first("Command"), "arguments": first("Arguments"), "marked": KEEP_MARK in first("Description")}


def keep_ledger():
    led = read_json(KEEP_LEDGER, {})
    led = led if isinstance(led, dict) else {}
    if not isinstance(led.get("sides"), dict):
        led["sides"] = {}
    return led


def _same_action(facts, action):
    import subprocess
    return bool(facts and isinstance(action, dict) and facts["command"] == action.get("exe")
                and facts["arguments"] == subprocess.list2cmdline(action.get("args") or []))


def keep_task(sched, led):
    """(state, facts) of the task now: "absent", "unknown" (the scheduler cannot tell), "ours" (the
    fingerprint the ledger keeps), "adopt" (a create of ours cut short before its read-back was written:
    our mark and the very action its intent names), "disabled" (the owner switched it off) or "changed"."""
    seen, xml = sched.query(keep_name())
    if seen != "found":
        return ("absent" if seen == "absent" else "unknown"), None
    facts = task_facts(xml)
    if facts is None:
        return "changed", None
    if facts["off"]:
        return "disabled", facts
    if led.get("xml_sha") and facts["sha"] == led["xml_sha"]:
        return "ours", facts
    intent = led.get("intent")
    if isinstance(intent, dict) and facts["marked"] and _same_action(facts, intent.get("action")):
        return "adopt", facts
    return "changed", facts


def ensure_keep_task(side, exe):
    """Enrol `side` and put the task in place: created, or created again, only when it is absent or
    still ours (another interpreter, python.txt changed); one the owner switched off or changed, or one
    the scheduler cannot tell about, is never written over. Never raises: a refusal is written down and
    setup goes on. {"state": ...}: none (no scheduler here: nothing written), ours, refused, disabled,
    changed, unknown, busy or error. A side is not enrolled by busy (an install under way), nor by an
    unknown of the first look (the scheduler cannot tell: nothing but that is written)."""
    try:
        sched = scheduler()
        if sched is None or not exe:
            return {"state": "none"}
        with install_lock(10.0):
            return _ensure_keep(sched, side, str(exe))
    except TimeoutError:
        return {"state": "busy"}
    except Exception as exc:  # noqa: BLE001 - setup goes on
        return {"state": "error", "why": type(exc).__name__}


def repoint_keep_task(exe):
    """THE SWITCH of Python, the task's part: the task is pointed at `exe` only while it is there,
    switched on and still ours. Nobody is enrolled by it, and nothing is made anew: a task that is
    absent (never made, or the owner deleted it), switched off, changed, or that the scheduler cannot
    tell about stays exactly as it is. {"state": none | ours | absent | disabled | changed | unknown |
    refused | busy | error, "moved": True when it was created again for `exe`}. Never raises."""
    try:
        sched = scheduler()
        if sched is None or not exe:
            return {"state": "none"}
        with install_lock(10.0):
            return _ensure_keep(sched, None, str(exe), enrol=False)
    except TimeoutError:
        return {"state": "busy"}
    except Exception as exc:  # noqa: BLE001 - the switch goes on, and says so
        return {"state": "error", "why": type(exc).__name__}


def _ensure_keep(sched, side, exe, enrol=True):
    led, name, action = keep_ledger(), keep_name(), keep_action(exe)
    state, facts = keep_task(sched, led)
    if state == "unknown":  # a look that could not see enrols nobody: the sides stay as they were
        led["seen"] = state
        write_json(KEEP_LEDGER, led)
        return {"state": state}
    if enrol:
        entry = led["sides"].get(side) if isinstance(led["sides"].get(side), dict) else {}
        led["sides"][side] = {"since": entry.get("since") or time.time(),
                              "build": build_of(bundle_or_none() or {}) or entry.get("build")}
    if state == "adopt":
        led.update(action=led["intent"]["action"], xml_sha=facts["sha"], intent=None, updated=now())
        state = "ours"
    if state in ("changed", "disabled") or (state == "ours" and led.get("action") == action):
        led["seen"] = state
        write_json(KEEP_LEDGER, led)
        return {"state": state}
    if not enrol and state != "ours":  # absent: a switch of Python makes no task the owner does not have
        led["seen"] = state
        write_json(KEEP_LEDGER, led)
        return {"state": state}
    intent = {"id": secrets.token_hex(8), "action": action, "at": now()}
    led.update(name=name, intent=intent)
    write_json(KEEP_LEDGER, led)  # not written: nothing is created
    if not sched.create(name, keep_xml(action)):
        led.update(intent=None, refused={"at": now(), "why": "create"}, seen="refused")
        write_json(KEEP_LEDGER, led)
        return {"state": "refused", "why": "create"}
    seen, xml = sched.query(name)
    facts = task_facts(xml) if seen == "found" else None
    if not _same_action(facts, action) or facts["off"]:
        led["seen"] = "unknown"  # the intent stays: a later look adopts it when it reads back as ours
        write_json(KEEP_LEDGER, led)
        return {"state": "unknown", "why": "readback"}
    led.update(action=action, xml_sha=facts["sha"], created=now() if state == "absent" else led.get("created") or now(),
               updated=now(), intent=None, refused=None, seen="ours")
    write_json(KEEP_LEDGER, led)
    return {"state": "ours", "moved": True}


def keep_removal(side, theirs, dry_run):
    """KEEP in a removal (in the install lock, after the round's first list, before our own Python's
    copies go): the other side stays enrolled -> only this side leaves the ledger; this is the last ->
    the task is deleted only when it is ours, and said deleted only once a look finds it gone; one the
    owner switched off or changed, or one that cannot be told about, stays (its Python may go: said so).
    {"state": none | kept_for_other | deleted | delete_unsure | kept_disabled | kept_changed | unknown |
    absent | error, "name"}. Never raises: the removal goes on."""
    try:
        return _keep_removal(side, theirs, dry_run)
    except Exception as exc:  # noqa: BLE001
        return {"state": "error", "why": type(exc).__name__, "name": keep_name()}


def _keep_removal(side, theirs, dry_run):
    led = keep_ledger()
    if not led["sides"] and not led.get("xml_sha") and not led.get("intent"):
        return {"state": "none"}
    others = [s for s in led["sides"] if s != side]
    out = {"name": keep_name()}  # looked at, deleted and read back by the name of this account's ROOM only
    if others and theirs is not None:
        if not dry_run:
            led["sides"].pop(side, None)
            write_json(KEEP_LEDGER, led)
        return dict(out, state="kept_for_other")
    sched = scheduler()
    state = keep_task(sched, led)[0] if sched is not None else "unknown"
    if state == "adopt":
        state = "ours"
    if led.get("name") and led["name"] != out["name"]:  # the ledger names another task: neither is touched
        state = "name_mismatch"
    if dry_run:
        return dict(out, state={"ours": "deleted", "disabled": "kept_disabled", "changed": "kept_changed"}.get(state, state))
    led["sides"] = {}
    if state == "ours":
        led["intent"] = {"id": secrets.token_hex(8), "delete": True, "at": now()}
        write_json(KEEP_LEDGER, led)  # the intent first
        sched.delete(out["name"])
        gone = sched.query(out["name"])[0] == "absent"
        led.update(intent=None, xml_sha=None if gone else led.get("xml_sha"), seen="absent" if gone else "unknown")
        write_json(KEEP_LEDGER, led)
        return dict(out, state="deleted" if gone else "delete_unsure")
    led.update(intent=None, seen=state)
    write_json(KEEP_LEDGER, led)
    return dict(out, state={"disabled": "kept_disabled", "changed": "kept_changed"}.get(state, state))


# The pass. Asks (keep-ask.json): setup's own start of one program (do start, the helper's move) asks
# the pass to do it, so the program runs under the task, not under the App. An ask is done only for
# the side and the operation that wrote it, before its deadline: it may pass the lock its own operation
# holds (ASK_SKIPS) and an App list that cannot be read now (the owner just pressed it), never a removal
# under way, a plugin switched off, an install or update (install.lock) or another lock. The pass takes
# an ask (taking: its process) under keep-ask.lock and answers it with a receipt; setup withdraws an
# ask it no longer waits for under the same lock, so a taken ask is never also started by setup.

def program_argv(side, manager, python):
    """What runs a side's always-on program: on the Claude side the helper when it runs there (it also
    collects), or the plain collector of this side. The Codex side's collector starts the helper there
    itself. The sign-in shortcut is written with this (plugin_setup.collector_argv), the pass starts it."""
    if manager and side == "claude":
        return [python, "-B", str(ROOM / HELPER)]
    if side == "codex":
        return [python, "-B", str(ROOM / "ai_room_codex.py"), "serve"]
    return [python, "-B", str(ROOM / "ai_room.py"), "serve", "--side", side]


def keep_start(argv):
    """Start one always-on program for the pass: apart, windowless, out of the task's job when it may
    (APART|BREAKAWAY, else APART), working in the shared folder as setup's starts do."""
    return start_apart(argv, cwd=ROOM)


def _take_lock(name):
    """state/<name> taken at once, or None. Never makes state/."""
    try:
        f = open(STATE / name, "a+")
    except OSError:
        return None
    try:
        _lock_file(f)
        return f
    except OSError:
        f.close()
        return None


def _asks_file():
    data = read_json(KEEP_ASK, {})
    data = data if isinstance(data, dict) else {}
    for k in ("asks", "receipts"):
        if not isinstance(data.get(k), dict):
            data[k] = {}
    return data


def take_asks():
    """The asks still in time, each marked taken by this process; those past their deadline dropped."""
    if path_state(KEEP_ASK) == "absent":
        return []
    try:
        with FileLock(ASK_LOCK, 2.0, "busy"):
            data, out = _asks_file(), []
            for i, a in list(data["asks"].items()):
                if not isinstance(a, dict) or float(a.get("deadline") or 0) <= time.time():
                    data["asks"].pop(i)
                elif not a.get("taking"):
                    a["taking"] = os.getpid()
                    out.append(dict(a, id=i))
            write_json(KEEP_ASK, data)
            return out
    except (OSError, TypeError, ValueError):
        return []


def answer_asks(receipts):
    """Each taken ask answered (done or refused, why) and taken off the list; the last 20 receipts kept."""
    if not receipts:
        return
    try:
        with FileLock(ASK_LOCK, 2.0, "busy"):
            data = _asks_file()
            for i, r in receipts.items():
                data["asks"].pop(i, None)
                data["receipts"][i] = dict(r, at=time.time())
            data["receipts"] = dict(sorted(data["receipts"].items(), key=lambda kv: kv[1].get("at") or 0)[-20:])
            write_json(KEEP_ASK, data)
    except (OSError, TypeError, ValueError):
        pass


def keep_ask(sched, side, what, op):
    """Setup's ask: the pass starts this side's program ("program") or helper ("helper") now. The task
    is run; unanswered half way, run once more (after the same look); at the end the ask is withdrawn.
    The receipt, or None
    (no answer: setup starts it itself), {"state": "not_ours"} (the task, looked at right before it would
    be run, is not the one the ledger knows, or is switched off: it is not run) or {"state": "taken"} (a
    pass took it and has not answered yet: setup must not start it too)."""
    if op not in ASK_SKIPS:
        raise ValueError(op)
    i, name = secrets.token_hex(8), keep_name()

    def ours():
        led = keep_ledger()
        return (led.get("name") or name) == name and keep_task(sched, led)[0] == "ours"
    if not ours():
        return {"state": "not_ours"}  # looked at right before the run: changed, switched off or gone since
    with FileLock(ASK_LOCK, 3.0, "busy"):
        data = _asks_file()
        data["asks"][i] = {"side": side, "what": what, "op": op, "by": os.getpid(), "deadline": time.time() + ASK_LIFE}
        write_json(KEEP_ASK, data)

    def receipt():
        r = _asks_file()["receipts"].get(i)
        return r if isinstance(r, dict) else None
    end, half = time.time() + ASK_WAIT, time.time() + ASK_WAIT / 2
    runs = 1 if sched.run(name) else 0
    while runs and time.time() < end:
        if receipt():
            return receipt()
        if runs == 1 and time.time() >= half:
            runs = 2
            if ours():  # looked at again, as before the first: changed or switched off since, it is not run
                sched.run(name)  # a pass already running ignores a run (IgnoreNew): once more
        time.sleep(0.25)
    with FileLock(ASK_LOCK, 3.0, "busy"):  # withdrawn, unless a pass took it
        data = _asks_file()
        ask = data["asks"].get(i)
        if receipt() or not (isinstance(ask, dict) and ask.get("taking")):
            data["asks"].pop(i, None)
            write_json(KEEP_ASK, data)
            return receipt()
    end = time.time() + 5.0
    while time.time() < end and not receipt():
        time.sleep(0.25)
    return receipt() or {"state": "taken"}


def note_direct(key, pid):
    """A program setup started itself (the task could not): it runs under the App that started it."""
    try:
        data = read_json(KEEP_DIRECT, {})
        data = data if isinstance(data, dict) else {}
        data[key] = {"at": time.time(), "when": now(), "pid": pid}
        write_json(KEEP_DIRECT, data)
    except OSError:
        pass


def app_switch_readable(side, home):
    """Whether the file where this side's owner turns the plugin off (Claude's settings.json, Codex's
    config.toml) can be read whole now; one that is not there turns nothing off. Caught half written
    it says nothing either way: "not turned off" must not be read out of it."""
    home = Path(home)
    try:
        if side == "claude":
            return isinstance(json.loads((home / "settings.json").read_text("utf-8-sig")), dict)
        try:
            import tomllib
        except ImportError:
            return True  # a Python that cannot read it at all: as app_presence takes it
        tomllib.loads((home / "config.toml").read_text("utf-8-sig"))
        return True
    except FileNotFoundError:
        return True
    except Exception:  # noqa: BLE001 - whatever stops the read, it was not read
        return False


def keep_skip(side, rec, entry, ask, automatic):
    """Why the pass does not start this side's programs now ("" when it may): not installed, a
    removal under way or a cleaner on its way, removed since it was enrolled, its plugin off or gone
    from its App (or, on an automatic pass, its list or its settings not readable whole now: looked
    at again next pass), a lock of an
    install, a move or a start held. Read only (resident_check writes: not called here)."""
    mine = mine_of(rec, side)
    if not mine:
        return "沒裝在這台"
    try:
        if removal_record(side):
            return "正在移除"
    except RecordUnreadable:
        return "紀錄暫時讀不到"
    if not cleaner_gone(side):
        return "正在移除"
    gone = read_json(STATE / f"removed-{side}.json", {})
    try:
        if isinstance(gone, dict) and gone.get("restart") is not True \
                and float(gone.get("when") or 0) > float(entry.get("since") or 0):
            return "加入之後移除過"
    except (TypeError, ValueError):
        pass
    home = Path(mine.get("app_home") or APP_HOME[side])
    seen = app_presence(side, home)
    if seen in ("disabled", "absent"):
        return "外掛關掉了" if seen == "disabled" else "App 裡沒有外掛"
    if seen == "unknown" and not ask:
        return "App 的外掛清單暫時讀不到，下次再看"
    if not ask and not app_switch_readable(side, home):
        return "App 的設定檔暫時讀不完整，下次再看"
    skips = ASK_SKIPS.get(ask.get("op"), "").format(side=side) if ask else ""
    for name in ("install.lock", "helper-move.lock", f"start-{side}.lock"):
        if name != skips and lock_in_use(name):
            return f"正在安裝、搬移或啟動（{name}）"
    return ""


def _keep_one(key, argv, lock, programs, ask, direct, t):
    """One program: running (its lock held), or started now unless it was started a moment ago (by
    the pass or by setup), or it backs off after KEEP_TRIES failed starts. An ask starts it at once
    and ends a back-off. {"state", "backoff": True when it backs off from this pass}."""
    st = programs.setdefault(key, {})
    if lock_in_use(lock):
        st.update(fails=0, backoff_until=None, pending=False, why=None)
        return {"state": "running"}
    out = {}
    last = max(float(st.get("last_start") or 0), float((direct.get(key) or {}).get("at") or 0))
    if st.get("pending") and t - last >= KEEP_GRACE:  # started, and its lock not held since
        st["pending"] = False
        st["fails"] = int(st.get("fails") or 0) + 1
        if st["fails"] >= KEEP_TRIES:
            wait = min(KEEP_BACKOFF[0] * 2 ** (st["fails"] - KEEP_TRIES), KEEP_BACKOFF[1])
            st.update(backoff_until=t + wait, why=f"啟動 {st['fails']} 次都沒起來")
            out["backoff"] = True
    if ask:
        st.update(fails=0, backoff_until=None, why=None)
        out.pop("backoff", None)
    elif t - last < KEEP_GRACE:
        return dict(out, state="grace")
    elif float(st.get("backoff_until") or 0) > t:
        return dict(out, state="backoff")
    child = keep_start(argv)
    st.update(last_start=t, pending=True, when=now())
    direct.pop(key, None)
    return dict(out, state="started" if child is not None else "start_failed", pid=getattr(child, "pid", None))


def keep_tell(side, key, st):
    """THE ONE DISCORD CALL of the pass, only when the owner turned it on (config.json "keep_alert":
    true): a program backs off, once a day at most per program (`told`, in keep.json). Addressed to
    the owner only, as the core's own notices are ([機器-系統]→[JJ]): no conversation is woken by it,
    no collector takes it as mail. A failure is written down and changes nothing."""
    cfg = read_json(ROOM / "config.json", {})
    if not (isinstance(cfg, dict) and cfg.get("keep_alert") is True and cfg.get("main")):
        return None
    if time.time() - float(st.get("told") or 0) < KEEP_TELL_EVERY:
        return None
    st["told"] = time.time()
    hours = max(1, int(round((float(st.get("backoff_until") or 0) - time.time()) / 3600)))
    program = KEEP_PROGRAM[key]
    text = (f"{cfg.get('machine', '這台')} 的{' ' if program[0].isascii() else ''}{program}自動重新啟動 "
            f"{st.get('fails')} 次都沒起來，先停 {hours} 小時再試。請叫這台電腦上的 AI 看一下。")
    try:
        core = _room_module("ai_room")
        discord_call(side, side_token(side), "POST", f"/channels/{cfg['main']}/messages", core._to_owner(core.config(), text))
        st["tell"] = "sent"
    except Exception as exc:  # noqa: BLE001 - written down, nothing else
        st["tell"] = f"failed: {type(exc).__name__}"
    return st["tell"]


def keep_pass():
    """`plugin_life.py keep`, run by the task: see KEEP. Exits at once, writing nothing, when state/,
    the install record or the ledger's sides are missing (after the last tidy nothing is made again);
    one pass at a time (keep.lock, not waited for)."""
    if not (STATE.is_dir() and RECORD.is_file() and keep_ledger()["sides"]):
        return 0
    lock = _take_lock(KEEP_LOCK)
    if lock is None:
        return 0
    began = time.time()
    beat = read_json(KEEP_BEAT, {})
    beat = beat if isinstance(beat, dict) else {}
    programs = beat["programs"] if isinstance(beat.get("programs"), dict) else {}
    seen, started, answered = {}, [], {}
    try:
        asks = take_asks()
        _keep_round(programs, seen, started, asks, answered, automatic=True)
        answer_asks(answered)
        more = take_asks()  # an ask written while this pass ran (its /run was ignored: IgnoreNew)
        if more:
            answered = {}
            _keep_round(programs, seen, started, more, answered, automatic=False)
            answer_asks(answered)
        beat.update(error=None)
    except Exception as exc:  # noqa: BLE001 - written down; the next pass tries again
        beat["error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
    finally:
        try:
            if STATE.is_dir() and keep_ledger()["sides"]:  # not after the last tidy
                beat.update(at=now(), when=began, took=round(time.time() - began, 2), seen=seen,
                            started=started, programs=programs, asks=list(answered.values())[-5:] or beat.get("asks"))
                write_json(KEEP_BEAT, beat)
        except OSError:
            pass
        lock.close()
    return 0


def keep_argv(side, hs, helper_here):
    """What the pass starts for a side: the argv of our own sign-in shortcut while it is still ours
    (our_shortcut), else what that shortcut would be written with for the configuration now
    (program_argv, with the Python this pass runs on: the task's). A shortcut that is missing or the
    owner's does not stop the restart: switching the task or the plugin off does."""
    import subprocess
    ours = our_shortcut(side)
    if ours:
        known = {subprocess.list2cmdline(a[1:]): a[1:] for a in (program_argv(side, True, ""), program_argv(side, False, ""))}
        if ours["args"] in known:
            return [ours["target"], *known[ours["args"]]]
    return program_argv(side, hs == "claude" and helper_here, sys.executable)


def _answer(answered, asks, got, side):
    for a in asks:
        answered[a["id"]] = {"state": "done" if got["state"] in ("running", "started") else "refused",
                             "why": got.get("why") or got["state"], "pid": got.get("pid"), "side": side,
                             "what": a.get("what")}


def _keep_round(programs, seen, started, asks, answered, automatic):
    """One look at every enrolled side (`automatic`), or at the asked ones only (the asks read again
    at a pass's end): each side's program, then the helper where config.json names it."""
    led, rec, t = keep_ledger(), record(), time.time()
    direct = read_json(KEEP_DIRECT, {})
    direct = dict(direct) if isinstance(direct, dict) else {}
    before = dict(direct)
    hs = helper_side()
    helper_here = hs is not None and (ROOM / HELPER).is_file()
    by, locks, python = {}, {}, {}
    for a in asks:
        by.setdefault(a.get("side"), []).append(a)

    def run(key, side, argv, lock, mine):
        got = _keep_one(key, argv, lock, programs, mine[0] if mine else None, direct, t)
        seen[key] = dict(got, why=programs[key].get("why"))
        if got["state"] in ("started", "start_failed"):
            started.append({"key": key, "argv": argv, "pid": got.get("pid"), "at": now()})
        if got.get("backoff"):
            keep_tell(side, key, programs[key])
        _answer(answered, mine, got, side)
        return got

    # Each program on its own (an ask covers exactly the program and the operation it names: a side's
    # program, or the helper); whatever was not asked for is judged by the automatic rules.
    for side in SIDES:
        if side not in led["sides"] or not (automatic or by.get(side)):
            continue
        argv = keep_argv(side, hs, helper_here)
        python[side] = argv[0]
        manager = side == "claude" and Path(argv[2]).name == HELPER  # the helper is this side's program
        if manager:
            locks["helper"] = None  # covered by the Claude side's own program
        mine = [a for a in by.get(side) or [] if a.get("what") == "program" or (manager and a.get("what") == "helper")]
        if not (automatic or mine):
            continue
        entry = led["sides"][side] if isinstance(led["sides"][side], dict) else {}
        why = keep_skip(side, rec, entry, mine[0] if mine else None, automatic)
        if why:
            seen[side] = {"state": "skipped", "why": why}
            _answer(answered, mine, {"state": "refused", "why": why}, side)
            continue
        locks[side] = "manager.lock" if manager else f"receiver-{side}.lock"
        run(side, side, argv, locks[side], mine)
    # The helper on the side config.json names, when that side's program is not the helper itself. On
    # the Codex side its collector starts it too (every 300 s): the collector goes first, while it runs
    # or was just started, until manager.lock has been free two passes in a row; then the pass starts it
    # whatever the collector does (never skipped for good).
    mine = [a for a in by.get(hs) or [] if a.get("what") == "helper"] if hs else []
    if helper_here and hs in led["sides"] and "helper" not in locks and (automatic or mine):
        entry = led["sides"][hs] if isinstance(led["sides"][hs], dict) else {}
        why = keep_skip(hs, rec, entry, mine[0] if mine else None, automatic)
        if why:
            seen["helper"] = {"state": "skipped", "why": why}
            _answer(answered, mine, {"state": "refused", "why": why}, hs)
        else:
            locks["helper"] = "manager.lock"
            st = programs.setdefault("helper", {})
            free = not lock_in_use("manager.lock")
            st["free"] = int(st.get("free") or 0) + 1 if free else 0
            argv = [python.get(hs) or keep_argv(hs, hs, helper_here)[0], "-B", str(ROOM / HELPER)] \
                + (["--side", "codex"] if hs == "codex" else [])
            first = hs == "codex" and free and st["free"] < KEEP_CODEX_WAIT \
                and (seen.get("codex") or {}).get("state") in ("started", "running", "grace")
            if mine or not first:
                run("helper", hs, argv, "manager.lock", mine)
            else:
                seen["helper"] = {"state": "collector_first", "why": None}
    for a in asks:  # asked for what this pass does not run (the helper is off, or on the other side)
        answered.setdefault(a["id"], {"state": "refused", "why": "nothing to start", "side": a.get("side"),
                                      "what": a.get("what")})
    for key in list(direct):  # setup's own start: gone, or started again by the task since
        lock = locks.get(key) or ("manager.lock" if key == "helper" else f"receiver-{key}.lock")
        if (seen.get(key) or {}).get("state") == "started" or (
                t - float((direct.get(key) or {}).get("at") or 0) >= KEEP_GRACE and not lock_in_use(lock)):
            direct.pop(key, None)
    if direct != before:
        try:
            if direct:
                write_json(KEEP_DIRECT, direct)
            else:
                drop_file(KEEP_DIRECT)
        except OSError:
            pass


# ---------------------------------------------------------------- both sides, and the plugins in the apps

CLI = {"claude": "claude", "codex": "codex"}
CLI_HOME = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}
CLI_REMOVE = {"claude": "uninstall", "codex": "remove"}  # claude plugin uninstall / codex plugin remove


def in_hook():
    """hook.cmd says so: removing a plugin, or the other side, is never done from a hook (the hook
    itself may be running from the plugin folder the app is about to delete)."""
    return os.environ.get("AI_ROOM_HOOK") == "1"


def app_home_of(rec, side, gone=None):
    """Where a side's app keeps its settings: as written down at setup; for a side removed before (no
    install record), as its removal record `gone` kept it (THE ONE SOURCE: a retry never looks at a
    default folder instead); else as this process sees it (a Codex conversation does not know
    Claude's CLAUDE_CONFIG_DIR, and the other way round)."""
    mine = mine_of(rec, side)
    if mine:
        return Path(mine.get("app_home") or APP_HOME[side])
    return Path((gone or {}).get("app_home") or APP_HOME[side])


def plugin_ids(side, home):
    """This plugin's ids ("name@marketplace") in a side's app, from the app's own record."""
    return app_snapshot(side, home)["ids"]  # none when unknown: deciders read app_snapshot's state


def codex_desktop(timeout=10):
    """Share discovery with app wake. Load only the core beside this program, never a project module."""
    if os.name != "nt":
        return []
    try:
        find = runpy.run_path(str(HERE / "ai_room.py")).get("codex_app_candidates")
        return find(timeout=timeout)[:DESKTOP_CLI_TRIES] if find else []
    except (OSError, ValueError, ImportError, RuntimeError, SyntaxError):
        return []  # older core or the last removal has already taken it


def codex_env(home):
    """Use the same profile for discovery, hooks/list, and the removal whose result we read back."""
    return dict(os.environ, CODEX_HOME=str(Path(home).resolve()))


def _app_run(exe, side, home, args, timeout):
    """Run the app's own command line on the settings folder the app uses: (exit code, its output);
    (None, why) when it could not run or took too long."""
    import subprocess
    env = dict(os.environ)
    # A removal can finish in a temporary folder after setup exits. Resolve the marketplace
    # in the same stable profile directory at preview, list and remove, even in that child.
    cwd = None
    if side == "codex":
        env = codex_env(home)
        cwd = env["CODEX_HOME"]
    elif same_place(home, Path.home() / f".{side}"):
        env.pop(CLI_HOME[side], None)  # the app's own default; setting it would move other files too
    else:
        env[CLI_HOME[side]] = str(home)
    try:
        r = subprocess.run([str(exe), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           cwd=cwd, env=env, timeout=timeout, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, type(exc).__name__
    # CLI diagnostics on stderr must not make a successful JSON read ambiguous.
    if r.returncode == 0 and side == "codex" and "--json" in args:
        return 0, r.stdout or ""
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _app_cli(exe, side, home, args, timeout):
    """Run the app's own command line on the settings folder the app uses. (True, "") or (False, why)."""
    what = f"{CLI[side]} {' '.join(args)}"
    code, said = _app_run(exe, side, home, args, timeout)
    if code is None:
        return False, f"{what}：{said}"
    if code != 0:
        return False, f"{what} 結束碼 {code}：{said.strip()[:160]}"
    return True, ""


# THE APP'S COMMAND LINE (REMOVAL 14): the one on PATH first. A computer with only the Claude desktop
# app has no `claude` on PATH; the app keeps its own Claude Code under
# %LOCALAPPDATA%\Claude-Data\claude_<id>\claude-code\<version>\<hash>\claude.exe (one per account and
# version). One of those is used only when it answers its plugin commands (`plugin --help` names
# uninstall) and reads the same settings as the App folder of the removal: `plugin marketplace list`
# names every marketplace this plugin is listed from there. The newest version first; a few at most.
# The read-back after it (app_snapshot) is still what says the plugin is out; none fits: the owner
# does it by hand (manual_step), and the next run of ours confirms it (THE APP CONFIRM).
DESKTOP_CLI_TRIES = 4
DESKTOP_CLI_WAIT = 30  # seconds each question to a desktop app's command line may take


def _version_key(name):
    return tuple(int(p) if p.isdigit() else -1 for p in re.split(r"[.\-+]", name))


def desktop_clis():
    """The Claude desktop app's own command lines on this computer, newest version first."""
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return []
    found = []
    try:
        for account in (Path(base) / "Claude-Data").glob("claude_*"):
            for version in (account / "claude-code").glob("*"):
                for exe in version.glob("*/claude.exe"):
                    try:
                        found.append((_version_key(version.name), exe.stat().st_mtime, str(exe)))
                    except OSError:
                        continue
    except OSError:
        return []
    return [Path(exe) for _, _, exe in sorted(found, reverse=True)][:DESKTOP_CLI_TRIES]


def desktop_cli_fits(exe, home, ids):
    """A desktop app's command line answers its plugin commands and reads the settings of `home`
    (the marketplaces of `ids` are known to it). (True, "") or (False, why)."""
    code, said = _app_run(exe, "claude", home, ["plugin", "--help"], DESKTOP_CLI_WAIT)
    if code != 0 or "uninstall" not in said:
        return False, f"{exe}：不認得 plugin uninstall"
    markets = sorted({i.split("@", 1)[1] for i in ids if "@" in i})
    if markets:
        code, said = _app_run(exe, "claude", home, ["plugin", "marketplace", "list"], DESKTOP_CLI_WAIT)
        if code != 0 or not all(m in said for m in markets):
            return False, f"{exe}：看的不是這個帳號的設定（找不到 {'、'.join(markets)}）"
    return True, ""


def codex_cli_fits(exe, home, ids):
    """Never infer the marketplace from a substring, a hit in 'available', or a different App home."""
    code, help_text = _app_run(exe, "codex", home, ["plugin", "--help"], DESKTOP_CLI_WAIT)
    if code != 0 or not re.search(r"(?m)^\s*remove\s", help_text):
        return False
    if not ids:
        return False
    for pid in ids:
        name, _, market = pid.partition("@")
        if name != PLUGIN_NAME or not market or market.startswith("-") or "@" in market:
            return False
        code, output = _app_run(exe, "codex", home, ["plugin", "list", "--marketplace", market, "--json"],
                                DESKTOP_CLI_WAIT)
        if code != 0:
            return False
        try:
            result = json.loads(output)
        except ValueError:
            return False
        rows = result.get("installed") if isinstance(result, dict) else None
        if not isinstance(rows, list) or not any(
                isinstance(r, dict) and r.get("pluginId") == pid and r.get("marketplaceName") == market
                and r.get("name") == name and r.get("installed") is True for r in rows):
            return False
    return True


def app_cli(side, home, ids=()):
    """The App's own command line for the settings folder `home`: (exe, "") or (None, why)."""
    exe = shutil.which(CLI[side])
    why = f"找不到 {CLI[side]} 的命令列"
    if exe:
        if side == "codex" and ids and Path(exe).suffix.lower() == ".exe":
            if codex_cli_fits(exe, home, ids):
                return exe, ""
            why = "命令列無法確認此帳號與市集的外掛"
        else:
            ok, why = _app_cli(exe, side, home, ["plugin", "--help"], 60)
            if ok:
                return exe, ""
    if side == "codex":
        # The desktop app may be installed without a CLI on the user's PATH. Only probe it
        # for a real cached plugin, not a partial cache or an unrecognised settings layout.
        cache = Path(home) / "plugins" / "cache"
        manifests = _codex_found(cache) or {}
        valid = set()
        for path in manifests:
            entry = read_json(Path(path), {})
            if isinstance(entry, dict) and entry.get("name") == PLUGIN_NAME:
                valid.add(f"{PLUGIN_NAME}@{Path(path).parents[3].name}")
        if ids and set(ids) <= valid:
            for candidate in codex_desktop():
                if exe and same_place(candidate, exe):
                    continue
                if codex_cli_fits(candidate, home, ids):
                    return candidate, ""
            why += "，桌面 App 也無法確認此帳號與市集的外掛，未執行移除"
        return None, why
    for exe in desktop_clis():
        ok, no = desktop_cli_fits(exe, home, ids)
        if ok:
            return str(exe), ""
        why += f"；桌面 App 內建的 {no}"
    return None, why


def manual_step(side, ids):
    """What the owner does by hand to take this plugin out of a side's App, in so many words."""
    if side == "claude":
        return "在 Claude App 的 Code 分頁送出 " + "、".join(f"/plugin uninstall {i}" for i in ids)
    return f"到 Codex App 的外掛清單移除 {'、'.join(ids)}"


def app_mark(side, home):
    """What the app's own record says of this plugin, in a few letters: it changes when the plugin
    is installed again in the app. None when the list cannot be read now: None never matches."""
    return app_snapshot(side, home)["mark"]


def mark_same(now, then):
    """Whether an app mark read now is the one a look showed; None (cannot be read) never is."""
    return now is not None and then is not None and now == then


def take_plugin_out(side, home, dry_run=False, still=None):
    """Take this plugin out of a side's app with the app's own command line, never by editing the
    app's files. When there is no usable command line, or the app still lists the plugin after it,
    `manual` says the person removes it in the app. `still()`, asked right before the app's command
    line removes anything, can call it off (`skipped`). Each decision comes from one app_snapshot:
    when the list cannot be read, before or after the command line, nothing is listed as removed
    and `unconfirmed` holds the ids it could not confirm (remove() stops there)."""
    snap = app_snapshot(side, home)
    out = {"side": side, "ids": snap["ids"], "removed": [], "failed": [], "manual": False}
    if snap["state"] == "unknown":  # not known to be out: never taken as out
        out.update(failed=[f"{APP_NAME[side]} 的外掛清單暫時讀不到"], manual=True, unconfirmed=[])
        return out
    if not out["ids"]:
        return out
    exe, why = app_cli(side, home, out["ids"])
    if not exe:
        out.update(failed=[why], manual=True)
        return out
    if dry_run:
        return out
    if still is not None and not still():
        out["skipped"] = True
        return out
    for pid in out["ids"]:
        ok, why = _app_cli(exe, side, home, ["plugin", CLI_REMOVE[side], pid], 180)
        if ok:
            out["removed"].append(pid)
        else:
            out["failed"].append(why)
    after = app_snapshot(side, home)  # the read-back: one snapshot too
    if after["state"] == "unknown":
        out.update(removed=[], manual=True, unconfirmed=list(out["ids"]),
                   failed=out["failed"] + [f"{APP_NAME[side]} 的外掛清單讀不到，不確定外掛拿掉沒有"])
        return out
    left = after["ids"]
    if left:
        out["manual"] = True
        out["removed"] = [p for p in out["removed"] if p not in left]
        out["failed"] += [f"{p}：命令列跑完，App 的紀錄裡還在" for p in left if not any(p in f for f in out["failed"])]
    return out


def removal_level(path):
    """How much a plugin_life.py's `uninstall` does (its REMOVAL), 0 when it cannot be read."""
    try:
        m = re.search(r"^REMOVAL\s*=\s*(\d+)", Path(path).read_text("utf-8", errors="replace"), re.M)
    except OSError:
        return 0
    return int(m.group(1)) if m else 1


def did_nothing(rep):
    """A removal step's report says it stopped before anything: a record it decides by could not be
    read (record_unreadable), its removal record could not be written first (record_unwritten), or it
    was called off in the lock (abandoned); never once its removal record was kept (record_kept)."""
    return isinstance(rep, dict) and not rep.get("record_kept") \
        and bool(rep.get("record_unreadable") or rep.get("record_unwritten") or rep.get("abandoned"))


def other_side_removal(side, theirs, dry_run, timeout=600, expect=None):
    """The other side's own removal step: its plugin's plugin_life.py (it knows its own files and
    versions), else the copy in the shared folder, whichever does all a removal does now (REMOVAL);
    when neither does, this program's own, which takes away what the record lists for that side.
    `expect`: that side's side_mark of the look the person confirmed; the step checks it in the
    install lock before it touches anything. Returns (report, which program, error). A step that
    stopped before anything, its report saying so (did_nothing), gives that report and no error:
    remove() then takes away the rounds it began (drop_rounds)."""
    import subprocess
    places = [Path(theirs["root"]) / "lib" / "plugin_life.py"] if theirs.get("root") else []
    life = next((p for p in places + [ROOM / "plugin_life.py"]
                 if p.is_file() and removal_level(p) >= REMOVAL), None)
    if life is None:
        return uninstall(side, dry_run=dry_run, expect=expect), "這一支（另一邊的移除步驟比較舊）", None
    args = [sys.executable, "-I", "-B", str(life), "uninstall", "--side", side, "--json"]
    args += ["--expect", expect] if expect is not None else []
    try:
        r = subprocess.run(args + (["--dry-run"] if dry_run else []), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(life), f"{type(exc).__name__}"
    if r.returncode != 0:
        try:
            said = json.loads(r.stdout)
        except ValueError:
            said = None
        if did_nothing(said):  # it stopped before anything: its own report says so
            return said, str(life), None
        return None, str(life), (r.stdout + r.stderr).strip()[:300]
    try:
        return json.loads(r.stdout), str(life), None
    except ValueError:
        return None, str(life), "看不懂它的回報：" + r.stdout.strip()[:200]


CHANGED = "設定在預覽之後變了，請重新看一次。"
APP_UNKNOWN = "App 的外掛清單暫時讀不到，什麼都沒動；等一下再按『再看一次』。"


def look_marks(side, rep, rec=None):
    """What a look at a removal (remove's dry run, `rep`) showed of each side it covers: {side:
    {"mark": side_mark of its own look, None when it has no files to remove, "plugin": the mark of
    its App's list}}. The App marks are those of the very lists the look checked (rep["apps"], THE
    ONE SOURCE), never read again here; None when the look has none (a confirm is never offered on
    it, and None never matches). remove(expect=) checks them as it goes. `rec` is not used any more."""
    apps = rep.get("apps") if isinstance(rep.get("apps"), dict) else {}
    marks = {side: {"mark": side_mark(rep), "plugin": apps.get(side)}}
    first = rep.get("both")
    if first:
        o = first["side"]
        marks[o] = {"mark": side_mark(first.get("report")), "plugin": apps.get(o)}
    return marks


def marks_known(marks):
    """Every App mark of a look (look_marks) was read for certain: only then may it be confirmed."""
    return bool(marks) and all(isinstance(m, dict) and m.get("plugin") is not None for m in marks.values())


def take_out_waiting(side, home, dry_run, still=None, round_=None):
    """A side's plugin out of its App (take_plugin_out). `round_`: the removal round (THE ONE RECORD)
    whose record holds this App part (its App folder and ids, written before the round's first act):
    its App wait ends only once the App's list, read for certain, no longer has the plugin, and only
    in that round's own record (app_wait_done; `not_closed` says why it did not). Right before the
    App's command line: the side was not set up again, and `still()`."""
    def ready():
        try:
            if mine_of(record(strict=True), side):
                return False  # set up again meanwhile: the plugin in its App is the new install's
        except RecordUnreadable:
            return False
        return still is None or still()
    out = take_plugin_out(side, home, dry_run, still=ready)
    if not dry_run and round_ and not (out.get("skipped") or "unconfirmed" in out or out["failed"] or out["manual"]):
        why = app_wait_done(side, round_)
        if why:
            out["not_closed"] = NOT_CLOSED[why]
    return out


def _removal_plan(side, both, remove_plugin, app_after):
    """What a removal acts on, each of its records read for certain before its first act (raises
    RecordUnreadable otherwise): the install record, each side's removal record, the other side's
    state, each App's folder (from the install record, or the removal record of a side removed
    before: never this process's default) and each App's list, read once (THE ONE SOURCE). `wants`:
    the sides whose round is written before the first act (open_rounds), with the App ids when the
    removal takes the plugin out of that App (the other side's with `both`; this side's with
    `remove_plugin`, or `app_after`: the panel takes it out afterwards, on its own)."""
    o = other(side)
    involved = (side, o) if both else (side,)
    rec = record(strict=True)
    gone = {}
    for s in involved:
        side_info(rec, s, strict=True)
        gone[s] = removal_record(s, live=False)
        shortcut_entries(s, strict=True)
    theirs = side_info(rec, o, strict=True) if both else None
    gone_before = removal_record(o) if both and theirs is None else {}
    homes = {s: app_home_of(rec, s, gone[s]) for s in involved}  # before the record goes
    snaps = {s: app_snapshot(s, homes[s]) for s in involved}
    wants = {}
    if both and ((theirs and theirs["via"] != "legacy") or gone_before):
        wants[o] = (homes[o], snaps[o]["ids"])
    if mine_of(rec, side) or gone[side] or remove_plugin or app_after:
        wants[side] = (homes[side], snaps[side]["ids"] if remove_plugin or app_after else None)
    return {"rec": rec, "involved": involved, "theirs": theirs, "gone_before": gone_before, "homes": homes,
            "snaps": snaps, "wants": wants, "found": gone}


def drop_rounds(rounds, found):
    """A removal that stopped before its first act, nothing done on either side: each round it began
    where there was no removal record (`found`: the records as read before) is taken away again, while
    it is still that round as written (its local steps not begun by anyone). A round it went on with
    stays as it is: the next removal goes on from it. Nothing is taken when it cannot be read now."""
    try:
        with install_lock():
            for s, round_ in rounds.items():
                now_there = {} if found.get(s) else removal_record(s, live=False)
                if same_round(now_there, round_) and all(now_there.get(k) == round_.get(k)
                                                         for k in ("stage", "sessions", "app_wait", "in_use", "kept")):
                    close_record(s)
    except OSError:
        pass


def begin_removal(side, both=False, remove_plugin=False, app_after=False):
    """The first act of a confirmed removal in the panel, before config.json's relay changes: each
    round's record (open_rounds) as remove() writes it, which then goes on with the same rounds.
    Returns (rounds, "") or (None, why): nothing written."""
    try:
        plan = _removal_plan(side, both, remove_plugin, app_after)
    except RecordUnreadable as exc:
        return None, f"{UNREADABLE}：{exc}"
    if any(plan["snaps"][s]["state"] == "unknown" for s in plan["involved"]):
        return None, APP_UNKNOWN
    try:
        rounds = open_rounds(plan["rec"], plan["wants"])
    except OSError as exc:
        return None, f"{RECORD_UNWRITTEN}（{exc}）"
    return (rounds, "") if rounds is not None else (None, CHANGED)


def remove(side, both=False, remove_plugin=False, dry_run=False, other_timeout=600, expect=None, ask_apps=True,
           app_after=False):
    """`uninstall` with the choices the person makes: with `both`, the other side first (its own
    removal step, then its plugin out of its app), then this side; with `remove_plugin`, this side's
    plugin out of its app, always last. Anything that fails stops what comes after it. `other_timeout`:
    the longest the other side's own step may take (the setup panel waits 10 minutes in all).
    `expect` (look_marks) is what a look before showed of each side: each side's own step checks
    its part in the install lock, each app's plugin list is checked right before its command line
    runs, and nothing more is done once one differs. `ask_apps` False: a dry run that does not ask
    the apps' command lines (only the marks are wanted). Each App list is read once, before the first
    act; the look's report carries their marks (`apps`, for look_marks). THE ONE RECORD: before the
    first act, each side's round is written (open_rounds: its App folder, install, and the App ids it
    takes out; `app_after`: this side's App part is the panel's, afterwards); every later step goes on
    with it, and the report gives the rounds (`rounds`) to the step that takes the plugin out later."""
    if (both or remove_plugin) and in_hook():
        raise RuntimeError("兩邊都刪、拿掉外掛不在掛勾裡做：請在對話或設定面板裡跑。")
    o = other(side)
    try:  # every side it acts on, each of its records read for certain, before the first act
        plan = _removal_plan(side, both, remove_plugin, app_after)
    except RecordUnreadable as exc:
        return dict(unreadable_report(side, dry_run, exc), both=None)
    rec, involved, theirs, gone_before = plan["rec"], plan["involved"], plan["theirs"], plan["gone_before"]
    homes, snaps = plan["homes"], plan["snaps"]
    blind = [s for s in involved if snaps[s]["state"] == "unknown"]
    if blind:  # an App list it involves cannot be read: nothing on either side, no confirm
        return {"side": side, "dry_run": dry_run, "both": None, "removed_sides": [], "app_unknown": blind,
                "stopped": APP_UNKNOWN}
    stopped = {"side": side, "dry_run": dry_run, "both": None, "stopped": CHANGED, "changed": True}
    first_goes = bool(theirs) and theirs["via"] != "legacy"  # the other side's files go before this side's
    if expect is not None:
        if set(expect) != set(involved) \
                or not all(mark_same(snaps[s]["mark"], e.get("plugin")) for s, e in expect.items()) \
                or (both and (expect[o].get("mark") is None) == first_goes) \
                or side_mark(uninstall(side, dry_run=True, alone=first_goes)) != expect[side].get("mark"):
            return stopped  # checked before anything is done; each step checks again as it goes
    rounds = {}
    if not dry_run and plan["wants"]:  # THE ONE RECORD: written and confirmed before the first act
        try:
            rounds = open_rounds(rec, plan["wants"])
        except OSError as exc:  # RecordUnreadable and TimeoutError (the lock) too: nothing done
            return {"side": side, "dry_run": dry_run, "both": None, "removed_sides": [],
                    "record_unwritten": str(in_use_note(side)), "stopped": f"{RECORD_UNWRITTEN}（{exc}）"}
        if rounds is None:  # set up again since it read the records: nothing done
            return stopped
    first = None
    if both:
        want = expect[o] if expect is not None else {}
        first = {"side": o, "how": None, "report": None, "app": None}
        if gone_before:  # removed before, cleanup pending: its later tries (or a removal again) clean it
            first["how"] = "移除過，之後再清"
            first["record"] = {"in_use": [p for p in gone_before["in_use"] if path_state(p) != "absent"],
                               "kept": sorted(p for p in gone_before["kept"] if path_state(p) != "absent"),
                               "app_wait": gone_before["app_wait"], "app_home": str(homes[o])}
        elif theirs is None:
            first["how"] = "這台沒設定"
        elif theirs["via"] == "legacy":
            first["how"] = "舊裝法"  # the old way's hooks, skill and shortcuts: the handoff list, asked first
        else:
            first["report"], first["how"], err = other_side_removal(o, theirs, dry_run, other_timeout, want.get("mark"))
            if err:
                first["error"] = err
                return {"side": side, "dry_run": dry_run, "both": first,
                        "stopped": f"另一邊（{o}）自己的移除沒做完，後面都沒動：{err}"}
            if first["report"].get("look_changed"):  # its own step saw it differ: nothing done there
                drop_rounds(rounds, plan["found"])
                return dict(stopped, both=first)
            if first["report"].get("stopped") or first["report"].get("record_unreadable") \
                    or first["report"].get("abandoned"):  # it stopped (here, or the older side by this code)
                why = first["report"].get("stopped") or "它的移除停下了"
                untouched = not first["report"].get("record_kept")  # unreadable or abandoned: nothing done
                if untouched:
                    drop_rounds(rounds, plan["found"])
                return {"side": side, "dry_run": dry_run, "both": first, "removed_sides": [] if untouched else None,
                        "record_unreadable": first["report"].get("record_unreadable"),
                        "stopped": (f"另一邊（{APP_NAME[o]}）的移除停下了，" + ("兩邊都沒移除" if untouched else
                                    f"{APP_NAME[side]}（這一邊）沒動") + f"，App 裡的外掛也沒動：{why}")}
        still = (lambda: mark_same(app_mark(o, homes[o]), want["plugin"])) if expect is not None else None
        first["app"] = take_out_waiting(o, homes[o], dry_run, still, rounds.get(o)) if ask_apps or not dry_run else None
        if (first["app"] or {}).get("skipped"):
            return dict(stopped, both=first)
        if not dry_run and "unconfirmed" in first["app"]:  # its local parts went; the App list cannot say
            return {"side": side, "dry_run": dry_run, "both": first, "pending": True, "app_unconfirmed": o,
                    "stopped": f"{APP_NAME[o]} 的外掛清單讀不到，不確定外掛拿掉沒有；"
                               f"{APP_NAME[side]}（這一邊）沒動。"}
        if not dry_run and (first["app"]["failed"] or first["app"]["manual"]):
            # Its plugin is still in its app: this side's shared data stays, so a second try works.
            return {"side": side, "dry_run": dry_run, "both": first, "pending": True,
                    "stopped": f"{APP_NAME[o]} 的外掛沒從 App 拿掉，{APP_NAME[side]}（這一邊）還沒動。"}
    report = uninstall(side, dry_run=dry_run, alone=dry_run and first_goes,
                       expect=expect[side]["mark"] if expect is not None else None,
                       watch=not (remove_plugin or app_after))  # those: its App part comes after
    if report.get("abandoned"):  # set up again, or changed, while the other side went: this side untouched
        return dict(stopped, both=first)
    if (report.get("record_unreadable") or report.get("record_unwritten")) and first and not dry_run:
        # the other side is done; the rest stops
        report["done_side"] = o
        report["stopped"] = f"另一邊（{APP_NAME[o]}）已經移除了；這一邊（{APP_NAME[side]}）{report['stopped']}"
    report["both"] = first
    if report.get("stopped"):
        return report  # this side's plugin stays in its app: nothing more once a step stopped
    report["plugin_out"] = take_out_waiting(side, homes[side], dry_run, round_=rounds.get(side)) \
        if remove_plugin and ask_apps else None
    report["apps"] = {s: snaps[s]["mark"] for s in involved}  # the lists this look checked (look_marks)
    report["rounds"] = {s: round_of(r) for s, r in rounds.items()}  # for the App part done afterwards
    if not dry_run and report["plugin_out"]:  # its App part was the last wait: THE LAST TIDY then
        report["cleared"] = [*(report.get("cleared") or []), *clear_leftovers()]
        if report.get("other_side") is None and app_waits():  # left to the owner: THE FINISH confirms it
            report["watch"] = start_finish(side)
    return report


# ---------------------------------------------------------------- the old way (1.9.x), handed over (rule 8)

# The guide of 1.9.x named them so, but people name shortcuts as they like: what one starts counts too.
LEGACY_SHORTCUT = {"claude": ("AI Room Claude Collector.lnk", "AI Room Manager.lnk"),
                   "codex": ("AI Room Codex Collector.lnk",)}
LEGACY_ITEMS = ("hooks", "skill", "shortcut", "hook_script", "record")


def shell_link(path):
    """(target, arguments) of a Windows shortcut, or None (read_link)."""
    link = read_link(path)
    return (link["target"], link["args"]) if link else None


def read_link(path):
    """{target, args, name (its description)} of a Windows shortcut, read by the file's documented
    layout (MS-SHLLINK), or None when it is not one or cannot be read. target is None when the
    shortcut keeps it only as a shell item list (nothing here reads those)."""
    import struct
    try:
        b = Path(path).read_bytes()[:1 << 20]
    except OSError:
        return None
    ansi = "mbcs" if os.name == "nt" else "latin-1"

    def wide_z(at):  # a UTF-16 string ending in a 0 character
        end = at
        while b[end:end + 2] not in (b"\0\0", b""):
            end += 2
        return b[at:end].decode("utf-16-le", "replace")

    def ansi_z(at):
        return b[at:b.index(b"\0", at)].decode(ansi, "replace")

    try:
        if len(b) < 76 or struct.unpack_from("<I", b, 0)[0] != 0x4C:
            return None
        flags = struct.unpack_from("<I", b, 0x14)[0]
        pos = 76
        if flags & 0x1:  # HasLinkTargetIDList
            pos += 2 + struct.unpack_from("<H", b, pos)[0]
        target = None
        if flags & 0x2:  # HasLinkInfo
            size, head, info, _, base, _, suffix = struct.unpack_from("<7I", b, pos)
            if info & 0x1 and not flags & 0x100:  # a local path, and not ForceNoLinkInfo
                base_w, suffix_w = struct.unpack_from("<2I", b, pos + 28) if head >= 0x24 else (0, 0)
                target = (wide_z(pos + base_w) if base_w else ansi_z(pos + base)) + \
                         (wide_z(pos + suffix_w) if suffix_w else ansi_z(pos + suffix))
            pos += size
        strings = {}
        for bit, name in ((0x4, "name"), (0x8, "relative"), (0x10, "workdir"), (0x20, "args"), (0x40, "icon")):
            if flags & bit:
                n = struct.unpack_from("<H", b, pos)[0]
                width = 2 if flags & 0x80 else 1  # IsUnicode
                raw = b[pos + 2:pos + 2 + n * width]
                strings[name] = raw.decode("utf-16-le" if width == 2 else ansi, "replace")
                pos += 2 + n * width
        while target is None and pos + 8 <= len(b):  # extra data: an environment-variable target
            size, sig = struct.unpack_from("<2I", b, pos)
            if size < 8:
                break
            if sig == 0xA0000001 and size >= 0x314:
                target = os.path.expandvars(wide_z(pos + 268) or ansi_z(pos + 8)) or None
            pos += size
        if target is None and strings.get("relative"):
            target = str(Path(path).parent / strings["relative"])
    except (struct.error, ValueError, IndexError):
        return None
    return {"target": target, "args": strings.get("args", ""), "name": strings.get("name", "")}


PYTHON_EXE = re.compile(r"^(pythonw?(\d+(\.\d+)*)?|pyw?)(\.exe)?$", re.I)


def _in_room(folder):
    """Whether a folder written in a command or a shortcut is the shared folder."""
    if not folder:
        return False
    text = folder.replace("${HOME}", str(Path.home())).replace("$HOME", str(Path.home()))
    text = os.path.expandvars(os.path.expanduser(text)).rstrip("\\/")
    try:
        return same_place(os.path.abspath(text), ROOM)
    except (OSError, ValueError):
        return False


def _script(args, workdir=""):
    """(folder, file name, the words after it) of the script a Python command line runs, or None."""
    import shlex
    try:
        words = [w.strip('"') for w in shlex.split(args or "", posix=False)]
    except ValueError:
        return None
    i = 0
    while i < len(words) and words[i].startswith("-"):
        if words[i] in ("-m", "-c"):
            return None
        i += 2 if words[i] in ("-X", "-W") else 1
    if i >= len(words):
        return None
    folder, _, name = words[i].replace("\\", "/").rpartition("/")
    if not folder and workdir:
        folder = workdir
    return folder, name, words[i + 1:]


def _old_launcher(side, name, rest):
    """Whether a script and its arguments are the old way's always-on program for a side."""
    if side == "codex":
        return name == "ai_room_codex.py"
    return name == "ai_room_manager.py" or (name == "ai_room.py" and "serve" in rest and "claude" in rest)


def legacy_shortcuts(side):
    """([shortcuts], [unsure]): startup shortcuts that start the old way's always-on program for a
    side, judged by the target and arguments the shortcut really holds: Python running that program
    from the shared folder. One with the guide's name, or mentioning the program, that cannot be
    judged so is only listed as unsure and never taken. The plugin's own shortcut is never either."""
    if not STARTUP.is_dir():
        return [], []
    found, unsure = [], []
    programs = ("ai_room_codex.py",) if side == "codex" else ("ai_room_manager.py", "ai_room.py")
    made = [e["path"] for s in SIDES for e in shortcut_entries(s)]  # setup's own, under another name
    for p in sorted(STARTUP.glob("*.lnk")):
        if p.name in SHORTCUT.values() or any(same_place(p, m) for m in made)                 or any(marked_ours(s, p) for s in SIDES):  # setup's own, its note lost
            continue
        link = shell_link(p)
        script = _script(link[1]) if link and link[0] else None
        if script and PYTHON_EXE.match(Path(link[0].replace("\\", "/")).name) \
                and _old_launcher(side, script[1], script[2]):
            (found if _in_room(script[0]) else unsure).append(p)
            continue
        try:
            raw = p.read_bytes()[:65536]
        except OSError:
            raw = b""
        mentions = any(n.encode("utf-16-le") in raw or n.encode() in raw for n in programs)
        if p.name in LEGACY_SHORTCUT[side] or (mentions and not (link and link[0])):
            unsure.append(p)  # the guide's name, or the program named in a shortcut that cannot be read
    return found, unsure


LEGACY_PROGRAMS = ("ai_room.py", "ai_room_check.py", "codex_hook.cmd")  # what the old hooks ran
MENTIONS_PROGRAM = re.compile(r"(?<![\w.])(ai_room\.py|ai_room_check\.py|codex_hook\.cmd)(?![\w.])")
CMD_EXE = re.compile(r"^cmd(\.exe)?$", re.I)


def _segments(command):
    """The commands one command line runs, each as its words without quotes: split at && || ; | &
    and redirections, as a shell does before it runs them. None when it cannot be split."""
    import shlex
    lex = shlex.shlex(command, posix=False, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        words = list(lex)
    except ValueError:
        return None
    segments, now_ = [], []
    for w in words:
        if w and all(ch in "();<>|&" for ch in w):
            if now_:
                segments.append(now_)
            now_ = []
        else:
            now_.append(w[1:-1] if len(w) > 1 and w[0] == w[-1] and w[0] in "\"'" else w)
    if now_:
        segments.append(now_)
    return segments


def _program(word):
    """(folder, file) when a word is one of the room's old programs, else None."""
    folder, _, name = word.replace("\\", "/").rpartition("/")
    return (folder, name) if name in LEGACY_PROGRAMS else None


def _runs(words):
    """What one command runs: (folder, file) of a room program, "test" for a shell file test, None
    for anything else. Python runs the script it is given (or, as the 1.9.x template did, the file
    after `-c` code that runs sys.argv[1]); cmd runs what comes after /c (and `call`)."""
    if not words:
        return None
    exe = words[0].replace("\\", "/").rpartition("/")[2]
    if exe in ("[", "[[", "test"):
        return "test"
    if PYTHON_EXE.match(exe):
        i = 1
        while i < len(words) and words[i].startswith("-"):
            if words[i] == "-c":
                code = words[i + 1] if i + 1 < len(words) else ""
                runs_arg = "runpy" in code and "sys.argv[1]" in code and i + 2 < len(words)
                return _program(words[i + 2]) if runs_arg else None
            if words[i] == "-m":
                return None
            i += 2 if words[i] in ("-X", "-W") else 1
        return _program(words[i]) if i < len(words) else None
    if CMD_EXE.match(exe):
        rest = words[1:]
        while rest and rest[0].startswith("/"):
            switch, rest = rest[0].lower(), rest[1:]
            if switch in ("/c", "/k"):
                break
        if rest and rest[0].lower() == "call":
            rest = rest[1:]
        return _program(rest[0]) if rest else None
    return _program(words[0])  # the program itself, run directly


def _command_kind(segments):
    """'ours' when every command in it runs a room program from the shared folder (a file test may
    stand before), 'unsure' when it runs one along with something else or from another folder,
    None when it runs none."""
    runs = [_runs(s) for s in segments]
    programs = [r for r in runs if isinstance(r, tuple)]
    if not programs:
        return None
    if all(isinstance(r, tuple) or r == "test" for r in runs) and all(_in_room(f) for f, _ in programs):
        return "ours"
    return "unsure"


def _ours(hook):
    """'ours' when a hook only runs the room's programs from the shared folder, as the old way's
    hooks did; 'unsure' when it mentions one in what it runs and is not that (the program in
    another folder, given to another tool, run along with something else, or a command line this
    cannot read); None when it does not mention them. Only the command, its Windows command and its
    arguments count, never its message."""
    if not isinstance(hook, dict):
        return None
    kinds, mentioned = [], False
    command, args = hook.get("command"), hook.get("args")
    if isinstance(args, list) and isinstance(command, str):  # an exe and its arguments, no shell
        words = [command.strip().strip('"')] + [str(a) for a in args]
        kinds.append(_command_kind([words]))
        mentioned |= any(MENTIONS_PROGRAM.search(w) for w in words)
        fields = ("commandWindows",)
    else:
        fields = ("command", "commandWindows")
    for field in fields:
        text = hook.get(field)
        if not isinstance(text, str):
            continue
        mentioned |= bool(MENTIONS_PROGRAM.search(text))
        segments = _segments(text)
        kinds.append(_command_kind(segments) if segments is not None else "unsure")
    if kinds and all(k == "ours" for k in kinds):
        return "ours"
    return "unsure" if mentioned or "unsure" in kinds else None


def _calls(hook, name):
    """Whether a hook's command or arguments name a program file at all (run or not)."""
    if not isinstance(hook, dict):
        return False
    texts = [hook.get("command"), hook.get("commandWindows")] + list(hook.get("args") or [])
    return any(isinstance(t, str) and re.search(r"(?<![\w.])" + re.escape(name) + r"(?![\w.])", t) for t in texts)


def _hook_file(side):
    """The app's settings with the old hooks, in the settings folder written down at setup."""
    return app_home_of(record(), side) / ("settings.json" if side == "claude" else "hooks.json")


def _each_hook(data):
    """(event, hook) for every hook in an app's settings."""
    hooks = data.get("hooks") if isinstance(data, dict) and isinstance(data.get("hooks"), dict) else {}
    for event, groups in hooks.items():
        for g in groups if isinstance(groups, list) else []:
            for h in (g.get("hooks") or []) if isinstance(g, dict) else []:
                yield event, h


def _hooks_in(data):
    """[(event, hook, 'ours'|'unsure')] for hooks in an app's settings that run the room's programs."""
    return [(e, h, k) for e, h in _each_hook(data) for k in [_ours(h)] if k]


def _legacy_hooks(side):
    """(file, [(event, hook)] of the old way's hooks, [(event, hook)] unsure) in the app's own
    settings. The plugin's own hooks are in the plugin, not there."""
    path = _hook_file(side)
    found = _hooks_in(read_json(path, {}))
    return (path, [(e, h) for e, h, k in found if k == "ours"],
            [(e, h) for e, h, k in found if k == "unsure"])


def legacy_unsure(side):
    """What looks like the old way but cannot be judged so: listed for the person, never taken."""
    path, _, unsure = _legacy_hooks(side)
    out = [f"{path} 的 {e} 掛勾（叫的程式不在共用資料夾，或看不出在哪）" for e, _ in unsure]
    return out + [str(p) for p in legacy_shortcuts(side)[1]]


def legacy_items(side):
    """What the old way put on this computer for a side, by item: listed, never taken away here."""
    items = []
    path, found, _ = _legacy_hooks(side)
    if found:
        items.append({"id": "hooks", "where": str(path),
                      "what": f"{APP_NAME[side]} 設定裡直接跑討論室程式的舊掛勾 {len(found)} 個（"
                              + "、".join(sorted({e for e, _ in found})) + "）"})
    skill = app_home_of(record(), side) / "skills" / "discord-ai-room"
    if skill.is_dir():
        items.append({"id": "skill", "where": str(skill), "what": "舊的說明檔（外掛自己帶了一份，兩份會重複）"})
    shortcuts = legacy_shortcuts(side)[0]
    if shortcuts:
        items.append({"id": "shortcut", "where": "、".join(str(p) for p in shortcuts),
                      "paths": [str(p) for p in shortcuts],
                      "what": "舊的開機捷徑（外掛已經有自己的，這個用不到了）" if own_starts(our_shortcut(side)) else
                              "舊的開機捷徑（現在靠它開機啟動；清的時候會先補好外掛自己的，補不上就留著它）"})
    if side == "codex" and (ROOM / "codex_hook.cmd").is_file():
        items.append({"id": "hook_script", "where": str(ROOM / "codex_hook.cmd"),
                      "what": "舊掛勾用的啟動檔（舊掛勾拿掉後才能拿）"})
    legacy = read_json(LEGACY_RECORD, {}).get("sides")
    if isinstance(legacy, dict) and side in legacy:
        items.append({"id": "record", "where": str(LEGACY_RECORD), "what": "舊安裝工具的紀錄裡這一邊那筆"})
    return items


def taken_over(side):
    """Whether the plugin really runs this side here, so the old way's pieces may go: set up and not
    waiting, its own programs in the shared folder as it put them, a whole core it can use, and still
    on in its app. (True, "") or (False, why)."""
    rec = record()
    mine = mine_of(rec, side)
    if not mine:
        return False, "這一邊還沒用外掛設定好"
    if mine.get("blocked"):
        text = read_json(problem_path(side), {}).get("text") or "見設定面板"
        return False, f"外掛的設定停在半路（{text}）"
    installed = mine.get("installed") if isinstance(mine.get("installed"), dict) else {}
    if not installed or release(installed) != release(mine):
        return False, "外掛的程式還沒放進共用資料夾"
    core = core_info(ROOM)
    if core is None or any(not (ROOM / name).is_file() for name in CORE):
        return False, "共用程式不完整"
    if not can_use(mine.get("needs_core_api") or LEGACY_NEEDS, core["api"]):
        return False, "外掛搭不上這台的共用程式"
    for name, digest in (mine.get("files") or {}).items():
        if not (ROOM / name).is_file() or sha(ROOM / name) != digest:
            return False, f"共用資料夾的 {name} 跟外掛放進去的不一樣"
    home = app_home_of(rec, side)
    seen = app_presence(side, home)
    if seen != "installed":  # the same settings folder the old hooks are taken from
        return False, {"absent": f"{APP_NAME[side]} 裡的外掛已經拿掉了", "disabled": f"{APP_NAME[side]} 裡的外掛關著"}.get(
            seen, f"看不出 {APP_NAME[side]}（{home}）裡有沒有這個外掛")
    return True, ""


def without_old_hooks(path, backup, tries=3, held_tries=5):
    """Take the old way's hooks out of an app's settings file and nothing else. The app may save the
    file at any moment: one snapshot is read, kept as the backup and changed; right before each try
    at putting the new file in, the file is read again, and if it is no longer the snapshot all
    starts over (at most `tries` times). A file another program holds (Windows) is also started over
    from a new snapshot, never put in from the old one (at most `held_tries` times)."""
    changed = held = 0
    while True:
        snap = path.read_bytes()
        data = json.loads(snap.decode("utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("hooks"), dict):
            raise ValueError("看不懂這個檔的掛勾")
        backup.write_bytes(snap)
        events = data["hooks"]
        for event in list(events):
            groups = []
            for g in events[event] if isinstance(events[event], list) else []:
                if isinstance(g, dict) and isinstance(g.get("hooks"), list):
                    g = dict(g, hooks=[h for h in g["hooks"] if _ours(h) != "ours"])
                    if not g["hooks"]:
                        continue
                groups.append(g)
            if groups:
                events[event] = groups
            else:
                events.pop(event)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
        if path.read_bytes() != snap:  # the app saved it meanwhile: read it again
            tmp.unlink()
            changed += 1
            if changed >= tries:
                raise RuntimeError(f"App 一直在改這個檔，試了 {tries} 次都沒動；等一下再跑一次")
            continue
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # held by the app for a moment: start over from what it holds then
            tmp.unlink()
            held += 1
            if held >= held_tries:
                raise RuntimeError(f"這個檔一直被別的程式占用，試了 {held_tries} 次都沒動；等一下再跑一次")
            time.sleep(0.2)


def own_starts(ours):
    """What a shortcut of setup's own (our_shortcut's answer) starts is there: its Python and program."""
    return bool(ours) and all(Path(p).is_file() for p in [
        ours["target"], *(a or b for a, b in re.findall(r'"([^"]+\.py)"|(\S+\.py)', ours["args"]))])


def own_shortcut(side):
    """(its fingerprint, "") once setup's own sign-in shortcut of a side is there and starts what is
    installed now, made or made anew for it; (None, why) when it is not. A side handed over from the
    old way whose program was already running never got one, and one made for a Python that is gone
    starts nothing: the old way's shortcut is then what starts it at sign-in, and may not go before
    this. Judged and made by setup's own program (`do shortcut`: its locks, its note), so the install
    lock must not be held here."""
    root = mine_of(record(), side).get("root")
    places = [HERE / "plugin_setup.py"] + ([Path(root) / "lib" / "plugin_setup.py"] if root else [])
    setup = next((p for p in places if p.is_file()), None)
    if setup is None:
        return None, "找不到外掛的設定程式"
    import subprocess
    try:
        r = subprocess.run([sys.executable, "-I", "-B", str(setup), "do", "shortcut", "--side", side],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"), stdin=subprocess.DEVNULL,
                           creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"外掛自己的開機捷徑沒放好（{type(exc).__name__}）"
    try:
        said = json.loads(r.stdout)
        lnk = said["facts"].get("lnk") if said["state"] == "done" else None
        why = str(said["say"]).rstrip("。")
    except (ValueError, KeyError, TypeError, AttributeError):
        lnk, why = None, ""
    return (lnk, "") if lnk else (None, why or f"外掛自己的開機捷徑沒放好（結束碼 {r.returncode}）")


def legacy_scope(side):
    """Which install of a side the old way's list belongs to: its app settings folder and generation."""
    rec = record()
    return str(app_home_of(rec, side)), mine_of(rec, side).get("gen")


def legacy(side, remove=(), dry_run=False):
    """List the old way's pieces for a side; take away the ones named in `remove` (the person was
    asked first): copied or moved to trash/<date>/ before anything changes. Only once the plugin
    really runs this side (taken_over), so a side that works the old way is never left with nothing.
    What was listed is taken only if this side was not set up again meanwhile (its settings folder
    and install generation, read again in the install lock, are as they were when it was listed)."""
    scope = legacy_scope(side)  # before the list: a change after this is seen in the lock
    as_listed = {str(p): file_sha(p) for p in STARTUP.glob("*.lnk")} if remove and not dry_run else {}  # and so here
    ok, why = taken_over(side)
    report = {"side": side, "items": legacy_items(side), "removed": [], "failed": [], "backup": None,
              "kept": [], "set_up": ok, "not_yet": why or None, "unsure": legacy_unsure(side)}
    if side == "codex" and CODEX_CONNECTOR.is_dir():
        report["kept"].append(f"{CODEX_CONNECTOR}（Codex 的 Discord 連線設定和金鑰，外掛版照舊用）")
    remove = list(LEGACY_ITEMS) if "all" in remove else [r for r in LEGACY_ITEMS if r in remove]
    if not remove:
        return report
    if not ok:
        raise RuntimeError(f"{why}：外掛還沒真的接手這一邊，舊裝法先留著（不然這一邊會什麼都沒有）。")
    there = {i["id"]: i for i in report["items"]}
    if "hook_script" in remove and "hooks" in there and "hooks" not in remove:
        raise RuntimeError("舊掛勾還在、會叫這個啟動檔：要一起拿掉舊掛勾，才能拿掉它。")
    if dry_run:
        report["removed"] = [p for r in remove if r in there for p in there[r].get("paths", [there[r]["where"]])]
        return report
    own, no_own = own_shortcut(side) if "shortcut" in remove and "shortcut" in there else (None, "")
    bin_ = TRASH / time.strftime("%Y%m%d") / f"legacy-{side}-{time.strftime('%H%M%S')}"

    def to_trash(path, name=None, check=None):
        def move():
            bin_.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(bin_ / (name or path.name)))
        retry(move, check=check)

    def still_called():
        """Why the old hooks' start file may not go: a hook left (unsure, or the owner's own) names it."""
        callers = sorted({e for e, h in _each_hook(read_json(_hook_file(side), {})) if _calls(h, "codex_hook.cmd")})
        return f"{_hook_file(side)} 還有掛勾（{'、'.join(callers)}）叫這個檔，先留著" if callers else ""

    def still_needed(p):
        """Why an old shortcut may not go: nothing else would start this side at sign-in, or the file is
        no longer the very one listed, or no longer the old way's (the wait may have been long)."""
        ours = our_shortcut(side)
        if not own_starts(ours) or ours["lnk"] != own:
            return "外掛自己的開機捷徑剛才變了，開機還要靠它，先留著"
        if p not in map(str, legacy_shortcuts(side)[0]) or not as_listed.get(p) or file_sha(p) != as_listed[p]:
            return "這個捷徑在清的途中變了，或現在讀不到，不確定還是舊裝法的，留著沒動"
        return ""

    with install_lock():
        ok, why = taken_over(side)  # again, under the lock: the other side may have just changed things
        if not ok:
            raise RuntimeError(f"{why}：外掛還沒真的接手這一邊，舊裝法先留著。")
        if legacy_scope(side) != scope:
            raise RuntimeError("這一邊在這期間重新設定過（App 的設定資料夾或安裝代次變了），這次什麼都沒動；再跑一次。")
        for item in remove:
            if item not in there:
                continue
            path = Path(there[item]["where"])
            if item == "hook_script" and "hooks" in there and there["hooks"]["where"] not in report["removed"]:
                report["failed"].append(f"{path}：舊掛勾沒拿掉，它們還會叫這個檔，先留著")
                continue
            try:
                if item == "hooks":
                    bin_.mkdir(parents=True, exist_ok=True)
                    without_old_hooks(path, bin_ / path.name)
                elif item == "record":
                    data = read_json(path, {})
                    bin_.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, bin_ / path.name)
                    data["sides"].pop(side, None)
                    write_json(path, data)
                elif item == "shortcut":
                    if no_own:
                        report["failed"].append(f"{path}：{no_own}，開機還要靠它，先留著")
                        continue
                    for p in there[item]["paths"]:
                        try:
                            to_trash(Path(p), check=lambda: still_needed(p))
                            report["removed"].append(p)
                        except (CheckFailed, OSError) as exc:
                            report["failed"].append(f"{p}：{exc}")
                    continue
                elif item == "hook_script":
                    to_trash(path, check=still_called)
                else:
                    to_trash(path, "skill-discord-ai-room" if item == "skill" else None)
                report["removed"].append(str(path))
            except (CheckFailed, OSError, RuntimeError, ValueError) as exc:
                report["failed"].append(f"{path}：{exc}")
    report["backup"] = str(bin_) if bin_.exists() else None
    report["items"] = legacy_items(side)
    return report


# ---------------------------------------------------------------- command line

APP_NAME = {"claude": "Claude", "codex": "Codex"}


def _print_side(rep, dry_run, pad="  "):
    verb = "會移除" if dry_run else "已移除"
    if rep.get("again"):
        print(f"{pad}這一邊之前移除過：照當時記下的樣子再清一次（之後改過的留著）。")
    print(f"{pad}{verb} {len(rep.get('removed') or [])} 個，登記的對話 {rep.get('conversations', 0)} 個。")
    for p in rep.get("python_copies") or []:
        print(f"{pad}討論室自己的 Python {'會' if dry_run else ''}一起直接刪（不進 trash）：{p}")
    for p, why in rep.get("python_kept") or []:
        print(f"{pad}討論室的 Python 資料夾裡這份留著（{PYTHON_KEPT.get(why, why)}）：{p}")
    for p in rep.get("in_use") or []:
        print(f"{pad}使用中，之後再清：{p}")
    if rep.get("in_use") and rep.get("later") is False:
        print(f"{pad}之後再清的程式沒能啟動：這些檔等程式停了，再移除一次。")
    for p in rep.get("changed") or []:
        print(f"{pad}改過，留著：{p}")
    for p in rep.get("unreadable") or []:
        print(f"{pad}讀不到、核對不了，留著：{p}")
    for p in rep.get("added") or []:
        print(f"{pad}不在這次移除的清單上（後來才有，或看不出是這一邊的），留著：{p}")
    disc = rep.get("discord") or {}
    for label, key in (("Discord 上會清", "planned"), ("Discord 上清了", "done"),
                       ("Discord 上沒清掉、要你手動刪", "failed"), ("Discord 上留著", "kept")):
        for what in disc.get(key) or []:
            print(f"{pad}{label}：{what}")
    for src, dest in rep.get("token_moved") or []:
        print(f"{pad}設定存的機器人金鑰" + (f"會移到 trash 資料夾：{src}" if dry_run else f"移到了：{dest}"))
    for p in rep.get("token_not_moved") or []:
        print(f"{pad}設定存的機器人金鑰還開著、沒移走：{p}")
    if rep.get("sides_removed"):
        print(f"{pad}sides.json 裡這一邊的機器人設定{'會拿掉' if dry_run else '拿掉了'}。")
    for p in rep.get("tokens_kept") or []:
        print(f"{pad}這一邊機器人的金鑰還在，要不要刪由你決定：{p}")
    said = keep_said(rep.get("keep"), dry_run)
    if said:
        print(f"{pad}自動重新啟動：{said}")


def keep_said(keep, dry_run=False):
    """What a removal did with KEEP's task, as one sentence ("" when there was none)."""
    state = (keep or {}).get("state")
    return {
        "kept_for_other": "排程留著，給另一邊用",
        "deleted": "排程會一起拿掉" if dry_run else "排程拿掉了（查過，已經不在）",
        "delete_unsure": "排程刪了，但查不到它是不是真的不在了；到「工作排程器」看一下，還在就自己刪",
        "kept_disabled": "排程是你關掉的，照你的留著；它要用的 Python 可能會被移除，不要了就到「工作排程器」自己刪",
        "kept_changed": "排程被改過，照你改的留著；它要用的 Python 可能會被移除，不要了就到「工作排程器」自己刪",
        "unknown": "查不到排程的狀態，沒有動它；到「工作排程器」看一下",
        "absent": "排程已經不在",
        "error": "排程沒處理成，到「工作排程器」看一下",
        "name_mismatch": "排程的紀錄寫的名字和這台現在的不一樣，兩個都沒動；到「工作排程器」看一下",
    }.get(state, "")


def _print_app(out, dry_run, pad="  "):
    if not out:
        return
    app = APP_NAME[out["side"]]
    if not out["ids"]:
        print(f"{pad}{app} App 裡沒有這個外掛。")
    elif out["manual"]:
        print(f"{pad}要你到 {app} App 的外掛清單手動移除 {', '.join(out['ids'])}。")
        for why in out["failed"]:
            print(f"{pad}  原因：{why}")
    elif dry_run:
        print(f"{pad}會用 {app} 的命令列拿掉 {', '.join(out['ids'])}。")
    else:
        print(f"{pad}已用 {app} 的命令列拿掉 {', '.join(out['removed'])}；{app} 重開後生效。")
    if out.get("not_closed"):
        print(f"{pad}{out['not_closed']}")


def print_removal(rep, dry_run):
    first = rep.get("both")
    if first:
        app = APP_NAME[first["side"]]
        print(f"另一邊（{app}）：")
        if first.get("error"):
            print(f"  它自己的移除沒做完：{first['error']}")
        elif first["how"] == "這台沒設定":
            print("  這台沒設定過，沒有要清的檔。")
        elif first["how"] == "移除過，之後再清":
            print("  之前移除過，還有檔等著清（不是舊裝法）：")
            for p in first["record"]["in_use"]:
                print(f"  使用中，之後再清：{p}")
            for p in first["record"]["kept"]:
                print(f"  改過，留著：{p}")
            if first["record"].get("app_wait"):
                print(f"  {app} App 裡的外掛還沒確認拿掉：{', '.join(first['record']['app_wait'])}"
                      f"（看的是 {first['record'].get('app_home')} 的清單）")
        elif first["how"] == "舊裝法":
            print("  是外掛以前的裝法：這裡不動，照舊裝法交接清單處理（會先問你）。")
        else:
            _print_side(first["report"] or {}, dry_run, "  ")
        _print_app(first.get("app"), dry_run)
    if rep.get("stopped") and not rep.get("record_kept"):
        print("停：" + rep["stopped"])
        return
    if first:
        print(f"這一邊（{APP_NAME[rep['side']]}）：")
    _print_side(rep, dry_run, "  " if first else "")
    if rep.get("record_kept"):  # what was done is listed above; what was not, here
        print("停：" + rep["stopped"])
        return
    _print_app(rep.get("plugin_out"), dry_run, "  " if first else "")
    if rep.get("kept_for_you"):
        print("共用資料夾裡留著這些，要不要刪由你決定：")
        for p in rep["kept_for_you"]:
            print("  " + p)
    if rep.get("cleared"):
        print("兩邊都移除完了，空鎖檔、移除紀錄、清空的名冊、收件程式的紀錄檔也直接刪了（不進 trash）：")
        for p in rep["cleared"]:
            print("  " + p)
    elif dry_run and rep.get("other_side") is None:
        print("兩邊都移除完、沒有東西在等時，空鎖檔、移除紀錄、清空的名冊、收件程式的紀錄檔也直接刪（不進 trash）。")


def preload():
    """A background step imports up front what it would import later: the Python it runs from may
    lose its library ZIP to a removal meanwhile (another side's)."""
    import atexit  # noqa: F401
    import subprocess  # noqa: F401
    import tempfile  # noqa: F401
    if os.name == "nt":
        import ctypes  # noqa: F401
        import msvcrt  # noqa: F401


def round_from_text(text):
    """A removal round given as JSON (round_of), or None when there is none or it does not read."""
    try:
        data = json.loads(text) if text else None
    except ValueError:
        return None
    return round_of(data) if isinstance(data, dict) and isinstance(data.get("id"), str) else None


def next_of_ours(wait=HOOK_LOCK_WAIT, tidy=True):
    """What runs of ours next after a removal does first: THE APP CONFIRM; with `tidy`, THE LAST TIDY
    and THE STAND-IN's sweep. Never raises: it must not stop what runs it. {side: why not} of the
    App parts it could not confirm."""
    said = {}
    try:
        said = {s: why for s, why in confirm_apps(wait).items() if why}
        if tidy:
            clear_leftovers(wait)
            sweep_stand_ins()
    except Exception:  # noqa: BLE001 - whatever it is, what runs it goes on
        pass
    return said


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["run"]:  # run --side S PROGRAM [ARGS...]: everything after PROGRAM is its own
        if len(argv) < 4 or argv[1] != "--side" or argv[2] not in SIDES:
            sys.stderr.write("usage: plugin_life.py run --side claude|codex PROGRAM [ARGS...]\n")
            return 2
        return run(argv[2], argv[3], argv[4:])
    ap = argparse.ArgumentParser(description="Discord AI room plugin: install, check, remove")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("ensure")
    e.add_argument("--side", choices=SIDES, required=True)
    e.add_argument("--create", action="store_true", help="setup: also before config.json exists, "
                   "and write down this Python for the hooks")
    e.add_argument("--with-manager", dest="manager", action="store_true", default=None)
    e.add_argument("--without-manager", dest="manager", action="store_false")
    s = sub.add_parser("status")
    s.add_argument("--side", choices=SIDES, required=True)
    s.add_argument("--json", action="store_true")
    c = sub.add_parser("cleanup", help="started by an always-on program that found its plugin removed")
    c.add_argument("--side", choices=SIDES, required=True)
    c.add_argument("--after", type=int, help="wait for this program to end first")
    t = sub.add_parser("later", help="started by a removal: try again what a program still held")
    t.add_argument("--side", choices=SIDES, required=True)
    t.add_argument("--for", dest="tries_for", type=float, default=600.0, help="seconds to keep trying")
    f = sub.add_parser("finish", help="started by a removal, from a stand-in: this side's plugin out of its "
                       "App (--take), then both Apps' parts confirmed and the last tidy, for a while")
    f.add_argument("--side", choices=SIDES, required=True)
    f.add_argument("--after", type=int, help="wait for this program to end first")
    f.add_argument("--for", dest="for_", type=float, default=FINISH_FOR, help="seconds to keep confirming")
    f.add_argument("--run", help="the removal's run: its receipt says how the App step went")
    f.add_argument("--take", action="store_true", help="take the plugin out with the App's command line first")
    f.add_argument("--home", help="the App's settings folder")
    f.add_argument("--app-mark", help="the App's list as the look showed it (app_mark)")
    f.add_argument("--round", help="the removal round (JSON, round_of)")
    w = sub.add_parser("allow", help="setup: add this side's Bot for the other side")
    w.add_argument("--side", choices=SIDES, required=True)
    w.add_argument("--bot", required=True)
    w.add_argument("--guild")
    u = sub.add_parser("uninstall")
    u.add_argument("--side", choices=SIDES, required=True)
    u.add_argument("--dry-run", action="store_true")
    u.add_argument("--json", action="store_true")
    u.add_argument("--both", action="store_true", help="the other side too: its own removal step, then "
                   "its plugin out of its app with the app's command line")
    u.add_argument("--remove-plugin", action="store_true", help="last, this side's plugin out of its app")
    u.add_argument("--expect", help="what the look confirmed showed of this side (side_mark): nothing is "
                   "done when a look now differs (asked by the other side's removal of both)")
    g = sub.add_parser("legacy", help="the old way (1.9.x) on this computer: list it, or take away "
                       "the items named (ask the owner first; copied or moved to trash before)")
    g.add_argument("--side", choices=SIDES, required=True)
    g.add_argument("--remove", nargs="+", default=[], choices=LEGACY_ITEMS + ("all",))
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--json", action="store_true")
    sub.add_parser("keep", help="started by KEEP's task: start a set-up side's always-on program that is not running")
    a = ap.parse_args(argv)

    if a.cmd == "keep":
        return keep_pass()
    if a.cmd == "ensure":
        next_of_ours(tidy=False)  # a removal's App part another run of ours left (THE APP CONFIRM)
        try:
            if a.create and copy_standing(note_exe()) == "unfinished":
                raise RuntimeError(UNFINISHED)  # before anything is put in place
            broken = usable(note_exe()) if a.create else ""  # as it is now, never from a record
            if broken:
                raise RuntimeError(broken_text(note_exe(), broken))
            # With --create the Python is checked again under the install lock, before anything is
            # placed, and python.txt written there too (ensure's note). The note of an earlier
            # removal stays: an always-on program started before it, that has not looked yet, must
            # still end; one started after it is not touched by it.
            ok, text = ensure(a.side, create=a.create, with_manager=a.manager, note=a.create)
        except NoteBusy as exc:  # all in place; python.txt not switched yet (THE ORDER)
            print(f"等：{exc}")
            return 1
        except (RuntimeError, OSError, SystemExit) as exc:
            print(f"停：{exc}")
            return 1
        print(text or ("都在、都是這一版。" if ok else "沒有動。"))
        return 0 if ok else 1
    if a.cmd == "cleanup":
        cleanup(a.side, a.after)
        return 0
    if a.cmd == "later":
        preload()
        held = hold_stand_in()
        try:
            later(a.side, retry_for=max(0.0, min(a.tries_for, 3600.0)))
        finally:
            leave_stand_in(held)
        return 0
    if a.cmd == "finish":
        preload()
        held = hold_stand_in()
        try:
            take = bool(a.take and a.home and a.app_mark)
            finish(a.side, a.after, max(0.0, min(a.for_, 3600.0)), a.run, a.home, a.app_mark,
                   round_from_text(a.round), take)
        finally:
            leave_stand_in(held)
        return 0
    if a.cmd == "allow":
        ok, text = allow_bot(a.side, a.bot, a.guild)
        print(text or "已經在允許名單裡。")
        return 0 if ok else 1
    if a.cmd == "status":
        next_of_ours()
        st = status(a.side)
        if a.json:
            print(json.dumps(st, ensure_ascii=False, indent=1))
        else:
            print(f"這個外掛：{a.side} {st['plugin_version']}（{st['plugin_root']}）")
            print(f"共用資料夾：{st['room']}（{'已設定' if st['set_up'] else '還沒設定'}）")
            print(f"共用程式：{release_name(st['core']) if st['core'] else '沒有'}")
            for name, info in st["sides"].items():
                print(f"  {name}：" + ("沒裝" if not info else f"{info['via']} {info['version'] or ''}".strip()))
            if st["problem"]:
                print("問題：" + st["problem"])
        return 0
    if a.cmd == "uninstall":
        try:
            if a.both or a.remove_plugin:
                if a.expect is not None:
                    raise RuntimeError("--expect 只給一邊自己的移除步驟用。")
                rep = remove(a.side, both=a.both, remove_plugin=a.remove_plugin, dry_run=a.dry_run)
            else:  # its --json is read by the other side's plugin
                rep = uninstall(a.side, dry_run=a.dry_run, expect=a.expect)
        except (TimeoutError, RuntimeError) as exc:
            print("停：" + str(exc))
            return 1
        if a.json:
            print(json.dumps(rep, ensure_ascii=False, indent=1))
        elif rep.get("look_changed"):
            print("停：" + CHANGED)
            return 1
        else:
            print_removal(rep, a.dry_run)
        return 1 if rep.get("stopped") else 0
    if a.cmd == "legacy":
        try:
            rep = legacy(a.side, a.remove, dry_run=a.dry_run)
        except (TimeoutError, RuntimeError) as exc:
            print("停：" + str(exc))
            return 1
        if a.json:
            print(json.dumps(rep, ensure_ascii=False, indent=1))
            return 1 if rep["failed"] else 0
        if a.remove:
            verb = "會拿掉" if a.dry_run else "拿掉了"
            for p in rep["removed"]:
                print(f"{verb}：{p}")
            for why in rep["failed"]:
                print(f"沒拿掉：{why}")
            if rep["backup"]:
                print(f"拿掉前的樣子放在：{rep['backup']}")
        left = rep["items"]
        if left:
            print("還在的舊裝法：" if a.remove else "舊裝法留下的：")
        else:
            print("這一邊沒有舊裝法留下的東西。")
        for i in left:
            print(f"  [{i['id']}] {i['what']}：{i['where']}")
        for k in rep["kept"]:
            print(f"  照舊留著：{k}")
        for k in rep.get("unsure") or []:
            print(f"  看不準是不是舊裝法的，沒列進去、也不會拿：{k}")
        if left and rep.get("not_yet"):
            print(f"現在還不能拿：{rep['not_yet']}。")
        return 1 if rep["failed"] else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
