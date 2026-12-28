#!/usr/bin/env python
"""Setup steps of a Discord AI room plugin: what the Claude setup panel (and Codex's chat guide) runs.
One copy sits in each plugin's lib folder, next to plugin_life.py.

    plugin_setup.py check --step 1 [--side claude]               where step 1 stands
    plugin_setup.py private-python --tag TAG [--side claude]     finish the Python the panel downloaded into
                                                                 python/TAG (run by that Python itself)
    plugin_setup.py python-attempt [--failed TAG --attempt ID]   write a download down and make its folder;
                                                                 a failed one is written down, not deleted
    plugin_setup.py do begin [--side claude] [--handover]        put the programs in place
    plugin_setup.py do token-window [--side claude]              open the token window and return at once
    plugin_setup.py check --step 4 [--side claude]               where the Bot's token stands (polled)
    plugin_setup.py token-prompt [--side claude]                 the token window itself (prints no JSON)
    plugin_setup.py do guild --link LINK [--side claude]         the Discord server (a link or its ID)
    plugin_setup.py do guild --guild-id ID [--side claude]       the same, the ID only (the panel's way)
    plugin_setup.py check --step 2 [--side claude]               which server, if any
    plugin_setup.py invite-url [--side claude] [--with-manager]  the link that invites the Bot
    plugin_setup.py check --step 5 [--side claude] [--with-manager]   the Bot is in the server, with its rights
    plugin_setup.py do channel [--use LINK_OR_ID] [--give-up ID] [--side claude]  make #ai-room and the roster thread (or take one)
    plugin_setup.py do channel --channel-id ID [--in-guild ID]     take one by its ID only (the panel's way)
    plugin_setup.py check --step 6 [--side claude]               who typed !我 there (polled)
    plugin_setup.py do confirm-owner --user ID [--machine NAME] [--with-manager] [--side claude]
                                                                 that is the owner: write config.json (once)
    plugin_setup.py check --flow second [--side claude] [--with-manager]   the second side: this Bot into #ai-room
    plugin_setup.py do switch-bot --from MARK [--side claude]    use the saved token's Bot instead of config.json's entry
    plugin_setup.py check --step 7 --session ID [--side claude]  this conversation registered, shown in the roster
    plugin_setup.py do start [--with-manager] [--side claude]    startup shortcut, and start collecting now
    plugin_setup.py check --step 8 [--resend ID] [--side claude] collecting runs; the wake test (polled)
    plugin_setup.py check --step 8 --watch [--side codex]        the same, and a background check that asks
                                                                 again until done (no panel polls for Codex)
    plugin_setup.py status [--session ID] [--side claude]        finished or not, and the checks to run from
                                                                 here (files only: no Discord; nothing written
                                                                 but a relay_bots note config.json no longer needs)
    plugin_setup.py status --project-dir DIR [--side codex]      the same, the Codex hooks looked at for that
                                                                 project's folder (room-status takes it too);
                                                                 without it: for the folder this runs in
    plugin_setup.py do relay-ask --id ID --keep|--drop --mark M [--side claude]
                                                                 a relay_bots id of a side gone from its app
                                                                 (status and check ask): keep it, or take it
                                                                 out of config.json (a copy in trash first)
    plugin_setup.py removal [--both] [--relay keep|drop] [--manager move|stop] [--side claude]
                                                                 what removing would do (nothing changes),
                                                                 and a confirm button carrying what it showed
                                                                 (--relay: the owner's choice for this side's
                                                                 Bot in config.json's relay_bots, when asked;
                                                                 --manager: the helper runs on this side and
                                                                 the other stays: move it there first, or stop)
    plugin_setup.py removal --confirm --mark M [--both] [--relay keep|drop] [--manager move|stop] [--side claude]
                                                                 remove, when a look now shows the same;
                                                                 this side's plugin last, on its own
    plugin_setup.py room-status [--side claude]                  this computer's DC platform, read now: setup
                                                                 on each side, each side collecting, where the
                                                                 helper is set and really runs, the apps
                                                                 (/dcroom-status, $dcroom-status; reads only)
    plugin_setup.py manager [--side claude]                      the always-on helper: where it is, and the
                                                                 choices (/dcroom-manager, $dcroom-manager)
    plugin_setup.py manager --to claude|codex|off [--side claude] what that change would do (nothing changes),
                                                                 and a confirm button carrying what it showed
    plugin_setup.py manager --to T --confirm --mark M [--side claude]
                                                                 turn it on there, move it, or turn it off,
                                                                 when a look now shows the same
    plugin_setup.py manager --tidy-commands --mark M [--side claude]
                                                                 delete only the helper's slash commands still
                                                                 written down for a side that does not run it
                                                                 (the look's 「清掉舊的斜線指令」), when a look
                                                                 now shows the same
    plugin_setup.py plugin-out-result --run R --home H --pid P [--side claude]
                                                                 how that last part went (the removal screen asks)

The token window is a window of its own: the owner pastes the Bot's token into its input box, which
shows one * per character; it is checked with Discord and kept encrypted (DPAPI). It never passes
through the app, an argument, a pipe or this program's answers. `do token-window` starts it with
pythonw (no console); where tkinter cannot draw, the same questions are asked in a console that echoes
one * per character. It may also be started directly, e.g.
`cmd /c start "" python plugin_setup.py token-prompt --side claude`.

Every command prints one JSON object and nothing else:

    {"step": 1, "state": "...", "say": "...", "facts": {...}, "action": {...} or null}

    state   done     this step is finished
            todo     the owner does the next thing (often: press the button `action` names)
            waiting  something else is under way; ask again in a moment
            stuck    it went wrong; `say` tells why and what to do
            blocked  it may not go on until the owner answers the question in `say`
    say     plain Traditional Chinese for the owner
    facts   machine-readable; never a secret
    action  null, or {"id", "label", "args"}: the button to show, and the arguments to run this
            program with when it is pressed

Progress is kept in state/setup-<side>.json under the shared folder (~/.ai-room, or AI_ROOM_HOME):
IDs and short words only. save_progress refuses anything that looks like a token or a path.

Exit codes: 0 done, todo or waiting; 1 stuck or blocked; 2 bad use (still one JSON object).
"""
import sys

sys.dont_write_bytecode = True  # nothing may appear in the plugin's folder, not even __pycache__

import argparse  # noqa: E402
import base64  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import queue  # noqa: E402
import re  # noqa: E402
import secrets  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import urllib.parse  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import plugin_life as pl  # noqa: E402

STATES = ("done", "todo", "waiting", "stuck", "blocked")
MIN_PYTHON = (3, 9)
BEGIN_WAIT = 10.0  # the panel waits for this command; it asks again rather than hang
# What may be kept in the progress file: IDs, short words, times. Never a path, never a secret.
SAFE_TEXT = re.compile(r"^[\w\- .:]{0,40}$")
TOKEN_LIKE = re.compile(r"[\w-]{20,}\.[\w-]{4,}\.[\w-]{20,}")  # a Discord bot token's three parts
SEALED = re.compile(r"[0-9a-f]{64}")  # the SHA-256 of the encrypted token file, as its record keeps it
STEPS = (1, 2, 4, 5, 6, 7, 8)  # the steps this version can check


# ---------------------------------------------------------------- the answer every command prints

def answer(step, state, say, facts=None, action=None):
    if state not in STATES:
        raise ValueError(f"unknown state {state}")
    return {"step": step, "state": state, "say": say, "facts": facts or {}, "action": action}


def button(id_, label, *args):
    return {"id": id_, "label": label, "args": list(args)}


def exit_code(result):
    return 0 if result["state"] in ("done", "todo", "waiting") else 1


# ---------------------------------------------------------------- progress file (IDs only)

def progress_path(side):
    return pl.STATE / f"setup-{side}.json"


def load_progress(side):
    return pl.read_json(progress_path(side), {})


def progress_now(side):
    """The side's progress read for certain, where what is read decides something or is written
    back (THE TAKE-OVER, build 103): {} when there is none; OSError (pl.RecordUnreadable) when it
    cannot be read now, after a few tries. load_progress reads that as an empty one: the time the
    switch began would read as "never", and a write of it back would take all that was kept."""
    for left in (4, 3, 2, 1, 0):
        try:
            return pl.read_record(progress_path(side)) or {}
        except pl.RecordUnreadable:
            if not left:
                raise
            time.sleep(0.05)


def check_safe(value, where="progress"):
    """Raise ValueError when a value is not plain IDs and short words (a token, a path, long text)."""
    if isinstance(value, dict):
        for k, v in value.items():
            check_safe(k, where)
            check_safe(v, f"{where}.{k}")
    elif isinstance(value, list):
        for v in value:
            check_safe(v, where)
    elif isinstance(value, str):
        if where.endswith(".sealed") and SEALED.fullmatch(value):
            return  # the SHA-256 of the encrypted token file: not a secret
        if TOKEN_LIKE.search(value) or not SAFE_TEXT.match(value):
            raise ValueError(f"{where}: only IDs and short words may be kept")
    elif value is not None and not isinstance(value, (bool, int)):
        raise ValueError(f"{where}: {type(value).__name__} may not be kept")


def save_progress(side, data):
    write_safe(progress_path(side), data)


def write_safe(path, data):
    """Write a state file whole (a temp file, then renamed), LF only; IDs and short words only."""
    check_safe(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes((json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    try:
        pl.retry(lambda: os.replace(tmp, path))
    finally:
        if tmp.exists():
            tmp.unlink()  # not replaced: nothing half-written is left beside it


# ---------------------------------------------------------------- what is on this computer

def python_facts():
    """This Python; `private`: it is a finished copy of our own (python/<tag>/), `pin`: the version
    setup downloads, `store`: the Microsoft Store's Python (refused: starting at sign-in breaks),
    `note`: why python.txt cannot name it in a form both sides' hooks read ("" when it can:
    plugin_life.note_problem, the pointer check; the panel reads it before it uses a Python)."""
    v = sys.version_info
    pin = pl.python_pin()
    return {"path": sys.executable, "version": f"{v[0]}.{v[1]}.{v[2]}", "ok": tuple(v[:2]) >= MIN_PYTHON,
            "private": pl.note_inside(sys.executable) is not None, "pin": pin["version"] if pin else None,
            "store": pl.is_store(sys.executable) or pl.is_store(sys.prefix), "note": pl.note_problem()}


STORE = ("Microsoft Store 版的 Python 不能用（開機自動啟動會失效）。按「下載 Python」讓設定面板下載討論室自己的 Python，"
         "或從 python.org 裝一份 Python 3.9 以上。")


def get_python_button(label="下載 Python"):
    return {"id": "get-python", "label": label, "args": []}


def flow_of(progress):
    """first: this side builds the room (server, channel, owner). second: the shared folder was
    already set up (by the other side, or the old way), so those are used as they are."""
    if not (pl.ROOM / "config.json").is_file():
        return "first"
    return "first" if progress.get("config_written") else "second"


def legacy_facts(side, progress):
    items = pl.legacy_items(side)
    ids = sorted(i["id"] for i in items)
    answered = set(progress.get("legacy_answer") or [])
    return {"items": items, "ids": ids, "unsure": pl.legacy_unsure(side),
            "answered": bool(ids) and set(ids) <= answered}


def step1_facts(side, progress):
    rec = pl.record()
    mine = pl.mine_of(rec, side)
    flow = flow_of(progress)
    return {
        "side": side, "windows": os.name == "nt", "python": python_facts(),
        "legacy": legacy_facts(side, progress),
        "shared": {"room": str(pl.ROOM), "exists": pl.ROOM.is_dir(),
                   "config": (pl.ROOM / "config.json").is_file()},
        "flow": flow, "next_step": 2 if flow == "first" else 3,
        "this_side": {"on_record": bool(mine), "blocked": bool(mine.get("blocked")),
                      "version": mine.get("version"), "python_note": pl.PYTHON_NOTE.is_file()},
        "other_side": pl.side_info(rec, pl.other(side)),
        "problem": pl.read_json(pl.problem_path(side), {}).get("text"),
    }


# ---------------------------------------------------------------- step 1: install

def begin_button(side):
    return button("begin", "開始設定", "do", "begin", "--side", side)


def legacy_list(items):
    return "；".join(f"{i['what']}（{i['where']}）" for i in items)


CLEAR_LEGACY = "清掉舊裝法"


def legacy_left_row(side):
    """B2: once setup is done, what the old way (1.9.x) still left for this side, as one 「標籤：值」
    row with what to say to have it taken (the AI lists it, asks, then runs `legacy --remove`);
    None when nothing is left. Files only."""
    items = pl.legacy_items(side)
    if not items:
        return None
    return [f"{pl.APP_NAME[side]} 舊裝法留下的", legacy_list(items) + f"（要清，跟 AI 說「{CLEAR_LEGACY}」）"]


def legacy_left_said(side):
    """The same in one short sentence, for the screen that has the list as a row of its own."""
    return (f"{pl.APP_NAME[side]} 這邊還有舊裝法留下的東西，不影響使用；要看是哪些、要清掉，跟 AI 說「{CLEAR_LEGACY}」。")


def check_step1(side):
    progress = load_progress(side)
    facts = step1_facts(side, progress)
    py, legacy, mine = facts["python"], facts["legacy"], facts["this_side"]
    app, other = pl.APP_NAME[side], pl.APP_NAME[pl.other(side)]
    if not py["ok"]:
        return answer(1, "stuck", f"這個 Python 是 {py['version']}，太舊了。請裝 Python 3.9 以上，再打開這個面板。", facts)
    if py["store"]:
        return answer(1, "stuck", STORE, facts, get_python_button())
    if py["note"] and not (mine["on_record"] and mine["python_note"] and not pl.noted_usable()):
        # 「開始設定」 would write python.txt for this Python: never offered when it cannot be written
        return answer(1, "stuck", py["note"] + "沒有用它設定，什麼都沒有動。", facts, get_python_button())
    if legacy["ids"] and not legacy["answered"]:
        return answer(1, "blocked",
                      f"這台有外掛以前的裝法（舊裝法）留下的 {app} 東西：{legacy_list(legacy['items'])}。"
                      "外掛和舊裝法都在，同一則訊息會叫醒兩次。要交接嗎？按「交接並繼續」會先設定外掛；"
                      "設定好以後，狀態（設定面板或 /dcroom-status）會列出還留著的；跟 AI 說「清掉舊裝法」，"
                      "它會列給你看，你說好才拿掉（拿掉前會備份）。不想交接，就先別設定。",
                      facts, button("handover", "交接並繼續", "do", "begin", "--side", side, "--handover"))
    unsure = ("另外有看不準是不是舊裝法的東西，不會動它們：" + "；".join(legacy["unsure"]) + "。") if legacy["unsure"] else ""
    if mine["on_record"] and mine["blocked"]:
        return answer(1, "stuck", f"上次放程式時停在半路：{facts['problem'] or '原因沒寫下來'}。照上面說的處理後，再按「開始設定」。",
                      facts, begin_button(side))
    broken = pl.noted_usable() if mine["on_record"] and mine["python_note"] else ""
    if broken:  # the Python the hooks use, as it is now: step 1 again, to put a checked one in
        facts["this_side"]["python_note_broken"] = broken
        return answer(1, "todo", f"掛勾要用的{pl.broken_text(pl.noted_python(), broken)}"
                      "按「修好」換成檢查過、能用的 Python（面板正在用的這一份）；它也不能用時，面板會提議下載。" + unsure,
                      facts, button("begin", "修好", "do", "begin", "--side", side))
    if mine["on_record"] and mine["python_note"]:
        if facts["flow"] == "first":
            say = f"第 1 步好了：找到 Python {py['version']}，程式放進共用資料夾（{facts['shared']['room']}）了。下一步：建 Discord 伺服器。"
        else:
            say = (f"第 1 步好了：程式放進共用資料夾了。這台已經設定過 Discord，伺服器、頻道和你是誰都沿用；"
                   f"下一步：建這一邊（{app}）自己的機器人。")
        return answer(1, "done", say + unsure, facts)
    if facts["flow"] == "first":
        say = (f"找到 Python {py['version']}。這台還沒有設定好的共用資料夾，會從頭建 Discord 討論室，大約 20～30 分鐘。"
               f"按「開始設定」，程式會放進 {facts['shared']['room']}。")
    else:
        who = f"{other} 那一邊" if facts["other_side"] else "之前"
        say = (f"找到 Python {py['version']}。這台{who}已經設定過 Discord，伺服器、頻道和你是誰都沿用；"
               f"{app} 這一邊只要建自己的機器人、給金鑰、登記一個對話。按「開始設定」。")
    return answer(1, "todo", say + unsure, facts, begin_button(side))


def do_begin(side, handover=False, wait=BEGIN_WAIT):
    """plugin_life ensure --create: the shared core and this side's programs in place, and the
    Python the hooks use written down. Not while the old way is here and the owner has not answered."""
    progress = load_progress(side)
    items = pl.legacy_items(side)
    if handover:
        progress["legacy_answer"] = sorted({i["id"] for i in items} | set(progress.get("legacy_answer") or []))
        save_progress(side, progress)  # the owner's answer holds, whatever happens next
    elif items and not {i["id"] for i in items} <= set(progress.get("legacy_answer") or []):
        return check_step1(side)  # blocked: the question first
    py = python_facts()
    if not py["ok"] or py["store"]:
        return check_step1(side)
    if pl.copy_standing(pl.note_exe()) == "unfinished":  # the same gate as python.txt's, before anything
        return answer(1, "stuck", pl.UNFINISHED, step1_facts(side, progress), {"id": "get-python", "label": "再試一次", "args": []})
    if py["note"]:  # the pointer check, before anything is written (ensure asks it again under the lock)
        return answer(1, "stuck", py["note"] + "沒有用它設定，什麼都沒有動。", step1_facts(side, progress), get_python_button())
    broken = pl.usable(pl.note_exe())  # this Python as it is now, before anything is put in place
    if broken:
        return answer(1, "stuck", pl.broken_text(pl.note_exe(), broken) + "沒有用它設定。按「再試一次」下載一份討論室自己的 Python。",
                      step1_facts(side, progress), {"id": "get-python", "label": "再試一次", "args": []})
    busy = pl.install_lock(wait).busy
    try:
        # The checks above only refuse early: under the install lock this Python is checked again
        # right before anything is placed, and python.txt is written there (plugin_life ensure's note).
        ok, text = pl.ensure(side, create=True, wait=wait, note=True)
        if text == busy:
            return answer(1, "waiting", "另一邊正在安裝或移除，等一下再按「開始設定」。",
                          step1_facts(side, progress), begin_button(side))
    except pl.NoteBusy as exc:  # all in place; python.txt not switched yet (THE ORDER, plugin_life)
        facts = step1_facts(side, progress)
        facts["pending"] = pl.switch_pending()
        return answer(1, "stuck", str(exc), facts, begin_button(side))
    except (RuntimeError, OSError, SystemExit) as exc:
        ok, text = False, str(exc)
    if ok:
        progress["begun"] = pl.now()
        save_progress(side, progress)
    else:
        return answer(1, "stuck", f"放程式時停住了：{text}", step1_facts(side, progress), begin_button(side))
    result = check_step1(side)
    result["facts"]["told"] = text
    return result


PRIVATE_SAY = {
    "adopted": "討論室自己的 Python {version} 下載好、檢查過了。",
    "other_copy": "另一邊已經有一份檢查過的討論室 Python {version}，兩邊都用那一份；剛下載的這份留著不用。",
    "no_pin": "外掛裡記下載版本的檔案（python_pin.json）壞了或不見了，請重新安裝外掛。",
    "not_this_copy": "設定程式不是用剛下載的那份 Python 跑的，沒有動它。按「再試一次」。",
    "version": "下載的 Python 版本和外掛記的不一樣，沒有用它。按「再試一次」。",
    "modules": "下載的 Python 少了討論室要用的部分（ssl、ctypes 之類），沒有用它。",
    "hash": "下載的檔案和官方的不一樣，沒有用它。按「再試一次」。",
    "stale_mark": "這份 Python 的完成標記不是外掛記的這次下載，也沒有官方檔案可以重新核對，先不用它。按「再試一次」。",
}
# THE CHOICE RECORD of this download not on disk as written (plugin_life.ChoiceUnconfirmed's reason).
PRIVATE_UNCONFIRMED = {
    "write": "記下「這次用哪一份」的紀錄寫不進去（可能有程式開著它）",
    "readback": "記下「這次用哪一份」的紀錄讀回來和寫的不一樣",
}


def do_private_python(side, tag):
    """The panel downloaded and unpacked the pinned Python into python/<tag>/ and runs this with it:
    plugin_life.adopt_private checks it, marks it ours and points python.txt at it (one way for both
    sides). Then step 1's check, as this copy sees it."""
    pin = pl.python_pin() or {}
    try:
        ok, why, used = pl.adopt_private(tag, side)
    except TimeoutError as exc:
        return answer(1, "waiting", str(exc), {"private": {"ok": False, "why": "busy", "tag": tag}})
    except pl.NoteBusy as exc:  # finished and written down; only the switch (and the ZIP) left
        # used: the copy adopt_private chose (this one, or an older finished copy), never this tag by default
        return answer(1, "stuck", str(exc).replace("再按一次", "再按「開始設定」"),
                      {"private": {"ok": False, "why": "note_busy", "tag": tag, "used": exc.used,
                                   "version": pin.get("version"), "pending": pl.switch_pending()},
                       "python": python_facts()}, begin_button(side))
    except pl.ChoiceUnconfirmed as exc:  # stopped at THE GATE: python.txt and the ZIP as they were
        say = PRIVATE_UNCONFIRMED.get(exc.reason, exc.reason)
        return answer(1, "stuck", f"下載的 Python 檢查好了，但{say}，所以沒有切換：python.txt 和下載的檔案都照原樣，"
                      "掛勾照常用原本的 Python。按「再試一次」。",
                      {"private": {"ok": False, "why": "unconfirmed", "reason": exc.reason, "tag": tag, "used": None,
                                   "version": pin.get("version")}, "python": python_facts()})
    except SystemExit as exc:  # the check right before the switch failed: nothing switched
        return answer(1, "stuck", str(exc), {"private": {"ok": False, "why": "modules", "tag": tag}, "python": python_facts()})
    facts = {"ok": ok, "why": why, "tag": tag, "used": used, "version": pin.get("version")}
    say = PRIVATE_SAY.get(why, why).format(version=pin.get("version") or "?")
    if not ok:
        return answer(1, "stuck", say, {"private": facts, "python": python_facts()})
    result = check_step1(side)
    result["facts"]["private"] = facts
    result["say"] = say + result["say"]
    return result


def do_python_attempt(side, failed=None, attempt=None):
    """For an entry that downloads with a Python at hand: `begin` writes the attempt down under the
    install lock, makes its folder and records what that folder is; `--failed TAG --attempt ID`
    writes that attempt down as failed (plugin_life.fail_private_attempt). Nothing is deleted: a
    failed try's folder stays until the last side's removal."""
    try:
        if failed:
            noted = pl.fail_private_attempt(failed, attempt or "")
            return answer(1, "done" if noted else "stuck", "記下這次下載沒有成功；暫存留著，移除外掛時一起處理。" if noted else
                          "這個資料夾不是這次下載記下、還在進行的嘗試，沒有動它。", {"attempt": {"tag": failed, "failed": noted}})
        tag, attempt = pl.begin_private_attempt(side)
    except TimeoutError as exc:
        return answer(1, "waiting", str(exc), {"attempt": None})
    except (RuntimeError, OSError) as exc:
        return answer(1, "stuck", f"沒辦法開始下載：{exc}", {"attempt": None})
    return answer(1, "todo", "", {"attempt": {"tag": tag, "id": attempt, "folder": str(pl.PRIVATE / tag)}})


# ---------------------------------------------------------------- step 4: the Bot's token, in a window of its own

WINDOWS = os.name == "nt"  # the token is kept with Windows' DPAPI; other systems are not supported yet
WINDOW_LIFE = 15 * 60.0  # seconds: the token window closes itself after this
CLOSE_AFTER_OK = 8.0  # seconds the window stays open to show how it ended
WINDOW_LOCK_WAIT = 10.0  # seconds the window waits for the install lock before it says "busy"
WINDOW_START = 20.0  # seconds a window the panel just started may take to hold its own lock
CREATE_NEW_CONSOLE = 0x00000010
DETACHED_PROCESS = 0x00000008  # the token window's pythonw only (it draws its own): never a console program (NO WINDOW)
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
TOKEN_SHAPE = re.compile(r"^[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{20,}$")
# Application flags in GET /oauth2/applications/@me. GUESS (from memory of Discord's docs; check it
# against a real app in part 5): 1<<18 GATEWAY_MESSAGE_CONTENT (verified bots), 1<<19
# GATEWAY_MESSAGE_CONTENT_LIMITED (under 100 servers: what the portal's switch sets). Either one is "on".
CONTENT_INTENT = (1 << 18) | (1 << 19)
PROBLEMS = {
    "empty": "沒有貼到東西。到 Developer Portal 的 Bot 頁按 Reset Token、再按 Copy，回來貼上。",
    "app_id": "這是一串數字，像是 Application ID，不是金鑰。金鑰要在 Bot 頁按 Reset Token 才看得到，是用兩個點分成三段的長字串。",
    "client_secret": "這像是 OAuth2 頁的 Client Secret，不是機器人的金鑰。金鑰在 Bot 頁按 Reset Token 拿。",
    "public_key": "這像是 General Information 頁的 Public Key，不是機器人的金鑰。金鑰在 Bot 頁按 Reset Token 拿。",
    "format": "這不像機器人的金鑰（應該是用兩個點分成三段的長字串），可能只複製到一部分。再按一次 Copy 再貼。",
    "bad_token": "Discord 說這把金鑰不能用：打錯了、只貼到一部分，或之後又按過 Reset Token。到 Bot 頁按 Reset Token，複製新的那把再貼。",
    "not_bot": "這把金鑰不是機器人的。到 Bot 頁按 Reset Token，拿機器人的金鑰。",
    "install_link": "Installation 頁的 Install Link 還設著：要改成 None（按 Save Changes），Public Bot 才關得掉。",
    "public": "Public Bot 開著：別人拿到邀請連結也能把機器人拉進他的伺服器。到 Bot 頁把 Public Bot 關掉（按 Save Changes）。",
    "intent": "Message Content Intent 沒開：機器人會讀不到訊息內容。到 Bot 頁打開 Message Content Intent（按 Save Changes）。",
    "code_grant": "Bot 頁的 Requires OAuth2 Code Grant 開著：邀請機器人會失敗。把它關掉（按 Save Changes）。",
    "rate_limited": "Discord 說太快了，等一下再試。",
    "network": "連不到 Discord（網路斷了，或被防火牆擋住）。網路好了再試一次。",
    "discord": "Discord 回了錯誤，沒有檢查完。等一下再試一次。",
    "removed": "這一邊的外掛已經移除了（或還沒做完第 1 步），金鑰沒有存。",
    "busy": "另一邊正在安裝或移除，金鑰還沒存。等一下再試。",
    "not_windows": "加密存放金鑰目前只支援 Windows，這個系統還不支援；金鑰沒有存，也不會改存成純文字。",
    "write": "金鑰存不進去（Windows 加不了密，或檔案被別的程式占著）。再試一次；一直不行就重開電腦再試。",
    "closed": "金鑰視窗關掉了，金鑰沒有存。",
    "timeout": "金鑰視窗開了 15 分鐘，自己關了，金鑰沒有存。",
    "error": "金鑰視窗出錯了，金鑰沒有存。",
}
DROP = ("bad_token", "not_bot")  # this token is no good: the window asks for another one
# Where the owner goes back to from the token window: the Claude panel, or the Codex conversation
# whose setup guide opened it. The Codex plugin's own panel runs every command with FRONT set to
# "panel" (the window and the background check started from one inherit it): the Codex side's texts
# then say the panel, as the Claude side's do. Any other value, or none: word for word as before.
BACK = {"claude": "設定面板", "codex": "Codex 對話"}
FRONT = "AI_ROOM_SETUP_FRONT"

# What the window uses to talk to the owner. Tests put stand-ins here; nothing real opens in a test.
spawn = subprocess.Popen


def load_tk():
    """tkinter, for the small window with an input box; None when this Python has none."""
    try:
        import tkinter
    except ImportError:
        return None
    return tkinter


def tell(text):
    print(text, flush=True)


def set_title(text):
    if WINDOWS and sys.stdin is not None and sys.stdin.isatty():
        import ctypes
        ctypes.windll.kernel32.SetConsoleTitleW(text)


def ensure_console():
    """pythonw has no console. When the box cannot open there, make one to ask in (Windows only)."""
    if sys.stdout is not None or not WINDOWS:
        return
    import ctypes
    ctypes.windll.kernel32.AllocConsole()
    sys.stdout = sys.stderr = open("CONOUT$", "w", encoding="utf-8", buffering=1)
    sys.stdin = open("CONIN$", "r", encoding="utf-8")


def core():
    """The core this plugin carries (lib/ai_room.py): its Discord calls and its encrypted token file."""
    import ai_room
    return ai_room


def token_path(side):
    return pl.setup_token_paths(side)[0]  # ~/.ai-room/<side>-bot.dpapi


def result_path(side):
    return pl.STATE / f"setup-token-{side}.json"


def load_result(side):
    return pl.read_json(result_path(side), {})


def problem_text(problems):
    return "".join(PROBLEMS.get(p, p) for p in problems)


def window_button(side, again=False):
    return button("token-window", "再開一次金鑰視窗" if again else "打開金鑰視窗", "do", "token-window", "--side", side)


def window_lock_name(side):
    """The lock the token window itself holds from before it shows until it closes: one per side."""
    return f"token-window-{side}.lock"


def window_open(side, res):
    """The token window is there: its process holds the window lock; or the panel started it a moment
    ago (the record says so, that process lives) and it has not taken the lock yet. The lock alone
    keeps it to one window: a second one that cannot take it ends before it shows anything."""
    if lock_held(window_lock_name(side)):
        return True
    try:
        return bool(res.get("open")) and time.time() < float(res.get("since") or 0) + WINDOW_START \
            and pl._pid_alive(int(res["pid"]))
    except (KeyError, TypeError, ValueError):
        return False


def id_in_token(token):
    """The Bot's ID, which the first part of a Bot token holds (base64); None when it does not."""
    first = token.split(".")[0]
    try:
        text = base64.urlsafe_b64decode(first + "=" * (-len(first) % 4)).decode("ascii")
    except (ValueError, UnicodeDecodeError):
        return None
    return text if re.fullmatch(r"\d{15,22}", text) else None


def clean(text):
    text = str(text or "").strip().strip("\"'").strip()
    return text[4:].strip() if text.lower().startswith("bot ") else text


def token_shape(token):
    """What is wrong with the pasted text by its shape alone; None when it looks like a Bot token."""
    if not token:
        return "empty"
    if re.fullmatch(r"\d{15,22}", token):
        return "app_id"
    if re.fullmatch(r"[0-9a-f]{64}", token):
        return "public_key"
    if re.fullmatch(r"[A-Za-z0-9_-]{32}", token):
        return "client_secret"
    if not TOKEN_SHAPE.match(token) or not id_in_token(token):
        return "format"
    return None


def install_link_set(app):
    """GUESS (check against a real app in part 5): an install link shows as `custom_install_url`, as
    `install_params`, or as `oauth2_install_params` under `integration_types_config`; with Install
    Link "None" none of them is there."""
    if app.get("custom_install_url") or app.get("install_params"):
        return True
    types = app.get("integration_types_config")
    return isinstance(types, dict) and any(isinstance(v, dict) and v.get("oauth2_install_params")
                                           for v in types.values())


def app_flags(app):
    try:
        return int(app.get("flags") or 0)
    except (TypeError, ValueError):
        return 0


def settings_problems(app):
    """What must change in the Developer Portal. `bot_public` and `bot_require_code_grant` are
    documented application fields; the flag bits and the install link are guesses (see above)."""
    out = []
    if install_link_set(app):
        out.append("install_link")  # first: Public Bot cannot be turned off while it is set
    if app.get("bot_public"):
        out.append("public")
    if not app_flags(app) & CONTENT_INTENT:
        out.append("intent")
    if app.get("bot_require_code_grant"):
        out.append("code_grant")
    return out


def ask_discord(token):
    """(problems, facts) for a token of the right shape: GET /users/@me, then GET
    /oauth2/applications/@me (the Bot's own application; no permission needed), through the core's
    Discord calls. facts: bot_id, app_id, flags, and name (shown in the window only)."""
    c = core()
    try:
        me = c.api(token, "GET", "/users/@me")
        if not isinstance(me, dict) or not me.get("bot"):
            return ["not_bot"], {}
        app = c.api(token, "GET", "/oauth2/applications/@me")
    except c.RateLimited:
        return ["rate_limited"], {}
    except RuntimeError as exc:  # "Discord <status>: ..."
        status = re.match(r"Discord (\d{3})", str(exc))
        return (["bad_token"] if status and status.group(1) == "401" else ["discord"]), {}
    except OSError:
        return ["network"], {}
    except ValueError:  # not JSON
        return ["discord"], {}
    if not isinstance(app, dict) or not re.fullmatch(r"\d{15,22}", str(me.get("id") or "")):
        return ["discord"], {}
    facts = {"bot_id": str(me["id"]), "app_id": str(app.get("id") or ""), "flags": app_flags(app),
             "name": str(me.get("username") or "")}
    return settings_problems(app), facts


def still_installed(side, since):
    """The token may be kept: this side is on the plugins' record, and no removal note was written
    after `since` (when the window opened)."""
    if not pl.mine_of(pl.record(), side):
        return False
    note = pl.read_json(pl.STATE / f"removed-{side}.json", {})
    try:
        return float(note.get("when") or 0) <= since or note.get("restart") is True  # a restart is no removal
    except (TypeError, ValueError):
        return False


def _write_result(side, since, **fields):
    """setup-token-<side>.json: {ok, bot_id, app_id, flags, problems, open, pid, until, since, when}.
    No secret. `ok`, the IDs and `sealed` speak for the token file kept, and only while `sealed` is
    that file's SHA-256 (record_matches); the rest for the window."""
    data = kept_fields(load_result(side))
    data.update(fields)
    data["ok"] = bool(data["ok"])
    data["problems"] = list(data["problems"] or [])
    data["since"] = int(since)
    data["when"] = pl.now()
    write_safe(result_path(side), data)


def kept_fields(res):
    """What of the record on file is carried into the next write, each field as it must be: a field
    in any other form (a SHA-256 of 63 or upper-case hex, a long text) is dropped, never written back,
    so a damaged record never stops the window from opening or noting its result."""
    out = {"ok": res.get("ok") is True}
    for key, form in (("bot_id", SNOWFLAKE), ("app_id", SNOWFLAKE), ("sealed", SEALED)):
        value = res.get(key)
        out[key] = value if isinstance(value, str) and form.fullmatch(value) else None
    for key in ("flags", "pid", "until"):
        value = res.get(key)
        out[key] = value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
    out["open"] = res.get("open") is True
    problems = res.get("problems")
    out["problems"] = [p for p in problems if isinstance(p, str) and p in PROBLEMS] if isinstance(problems, list) else []
    if not out["sealed"]:
        out.update(ok=False, bot_id=None, app_id=None, flags=None)  # "kept" speaks only with its file's SHA-256
    return out


def note_window(side, since, **fields):
    """Write the window's result, only while this side is still installed. False when it may not."""
    try:
        with pl.install_lock(WINDOW_LOCK_WAIT):
            if not still_installed(side, since):
                return False
            _write_result(side, since, **fields)
            return True
    except TimeoutError:
        return False
    except OSError:
        return None  # not written (the file is held): the window goes on; the panel reads the token file itself


def snapshot(side):
    """The encrypted token file read once: (its bytes, their SHA-256), or (None, None) without one.
    Whatever is said of the file (its SHA-256, the token in it, Discord's answer for that token) is
    said from these same bytes, so a file replaced between two reads never mixes two files. DPAPI's
    output is no secret; the token itself is never hashed."""
    try:
        blob = token_path(side).read_bytes()
    except OSError:
        return None, None
    return blob, hashlib.sha256(blob).hexdigest()


def sealed_of(side):
    """The SHA-256 of the encrypted token file as it is now, or None without one."""
    return snapshot(side)[1]


def token_in(blob):
    """The token these encrypted bytes hold (this Windows user's DPAPI), or "" when they do not."""
    if not blob:
        return ""
    try:
        return core()._dpapi(blob, False).decode("utf-8").strip()
    except (OSError, ValueError):
        return ""


def record_matches(side, res=None, sealed=None):
    """The record speaks for the token file: it says kept, and the SHA-256 it keeps (64 lower-case
    hex, else no record) is that of the file's bytes (`sealed`, read once by the caller; else read
    now). A missing or other one sends step 4 back."""
    res = load_result(side) if res is None else res
    kept = res.get("sealed")
    sealed = sealed_of(side) if sealed is None else sealed
    return bool(res.get("ok")) and isinstance(kept, str) and bool(SEALED.fullmatch(kept)) and kept == sealed


def close_window(side, since, why):
    """The window ends without a token kept: the last problem stays, so the panel can still name it."""
    last = [p for p in (load_result(side).get("problems") or []) if p not in ("closed", "timeout")]
    note_window(side, since, problems=last + [why], open=False)


def keep_token(side, token, since, facts, may_keep=None):
    """Keep a token Discord accepted, encrypted (the core's write_token), and say so in the result;
    only while this side is still installed, and only if `may_keep()` (the window not cancelled)
    says yes right before the write. The file's replacement decides: once it is replaced the token is
    kept, whatever happens to the record. Returns None (kept and recorded), UNRECORDED (kept; the
    record could not be written, step 4's 「再查一次」 writes it from the file), or the problem (not
    kept: a first save left no file, a replacement left the old one as it was)."""
    try:
        with pl.install_lock(WINDOW_LOCK_WAIT):
            if not still_installed(side, since):
                return "removed"
            if may_keep is not None and not may_keep():
                return "closed"  # cancelled while Discord was asked: the token on file stays as it was
            try:
                core().write_token(token_path(side), token)
            except ValueError:
                return "format"
            except OSError:
                return "write" if WINDOWS else "not_windows"
            # Read back once in the lock: the record names these bytes only when they hold this very
            # token (the one Discord was asked about). Replaced meanwhile by another: not said to be
            # kept (READBACK); the token right and only the record not written: kept (UNRECORDED).
            blob, sealed = snapshot(side)
            if sealed is None or token_in(blob) != token:
                return READBACK
            try:
                _write_result(side, since, ok=True, bot_id=facts["bot_id"], app_id=facts["app_id"],
                              flags=facts["flags"], sealed=sealed, problems=[], open=False)
            except OSError:
                return UNRECORDED
            return None
    except TimeoutError:
        return "busy"


UNRECORDED = "unrecorded"  # keep_token: the token is kept and reads back right; only its record is not written
READBACK = "readback"  # keep_token: the file read back is not this token (replaced meanwhile): not said kept
# How the token window ends (its exit code): kept and recorded; not kept (or cancelled, or removed);
# kept and read back right, only the panel's record not written; written, but read back as another.
KEPT, NOT_KEPT, KEPT_UNRECORDED, READ_BACK_OTHER = 0, 1, 2, 3


class Attempt:
    """One check of one token, from 「確定」 to its answer: whether 取消 was pressed, whether its write
    began, and how the write ended (None, "kept" or "failed"). Each check has its own, so nothing
    one check left behind is read by the next."""

    def __init__(self):
        self.cancelled = self.writing = False
        self.outcome = None


class TokenCheck:
    """What the window does with what the owner gives it, however it was typed (the box or the
    console): check its shape, ask Discord, keep it. It holds the last token of the right shape, so
    that after a fix in the Developer Portal an empty answer checks the same token again. What one
    check decides (取消, the write) lives in its Attempt; `attempt` is the check under way, or the next."""

    def __init__(self, side, since, guard):
        self.side, self.since, self.guard = side, since, guard  # guard: the clock and the window never write at once
        self.token = ""
        self.turn = threading.Lock()  # 取消 and the write decide one after the other
        self.attempt = Attempt()

    def stop(self):
        """取消 while a token is checked: True when it will not be kept (its write had not begun, or
        failed); False while it is being written or once it was, so the window waits for that answer."""
        with self.turn:
            attempt = self.attempt
            attempt.cancelled = True
            return not attempt.writing or attempt.outcome == "failed"

    def may_keep(self, attempt):
        """Right before the write: go on only when this check was not cancelled; then 取消 comes too late."""
        with self.turn:
            attempt.writing = not attempt.cancelled
            return attempt.writing

    def settle(self, attempt, problems):
        """The check is over: its write's outcome noted and 取消 read under the same lock. True when
        it was cancelled and nothing was kept (the window ends). A check that kept nothing and was not
        cancelled hands a fresh Attempt to the next one before the window takes input again."""
        with self.turn:
            if attempt.writing:
                attempt.outcome = "failed" if problems else "kept"
            if attempt.cancelled:
                return attempt.outcome != "kept"
            if problems:
                self.attempt = Attempt()
            return False

    def give(self, typed, say=tell):
        """Check what was typed. Returns (end, text): end None asks again; else how the window ends
        (its exit code): KEPT, KEPT_UNRECORDED (kept, only the panel's record not written),
        READ_BACK_OTHER (written, but the file read back holds another token: not said kept), or
        NOT_KEPT (this side was removed or the window was cancelled). `say` shows
        "checking" before Discord is asked."""
        attempt = self.attempt  # 取消 from here on is this check's
        token = clean(typed) or self.token
        problem = token_shape(token)
        if problem:
            self.token = ""
            with self.guard:
                note_window(self.side, self.since, problems=[problem])
            if self.settle(attempt, [problem]):
                return 1, PROBLEMS["closed"]  # the window is gone and says so itself
            return None, PROBLEMS[problem]
        self.token = token
        say(CHECKING)
        with self.guard:
            problems, facts = (["closed"], {}) if self.cancelled(attempt) else ask_discord(token)
            outcome = None
            if not problems:
                problem = keep_token(self.side, token, self.since, facts, lambda: self.may_keep(attempt))
                outcome = problem if problem in (UNRECORDED, READBACK) else None  # written all the same
                problems = [problem] if problem and not outcome else []
            cancelled = self.settle(attempt, problems)
            if problems and problems not in (["closed"], ["removed"]):
                note_window(self.side, self.since, problems=problems)
            if cancelled and attempt.writing:  # 取消 came during the write, which failed: the window waited
                close_window(self.side, self.since, "closed")
        if cancelled:  # before the write the window is already gone, and says so itself
            self.token = ""
            return 1, PROBLEMS["closed"] if not attempt.writing else WRITE_CANCELLED
        if not problems:
            self.token = ""
            closing = f"這個視窗 {CLOSE_AFTER_OK:g} 秒後自己關掉。"
            if outcome == READBACK:  # not said to be kept: the file holds another token now
                return READ_BACK_OTHER, back_to(READBACK_SAY, self.side) + closing
            kept = f"好了：機器人「{facts['name']}」（ID {facts['bot_id']}）的金鑰檢查過、加密存好了。"
            if outcome == UNRECORDED:
                return KEPT_UNRECORDED, kept + back_to(UNRECORDED_SAY, self.side) + closing
            return KEPT, kept + back_to("回到設定面板繼續。", self.side) + closing
        if problems == ["removed"] or problems[0] in DROP:
            self.token = ""
        return (1 if problems == ["removed"] else None), problem_text(problems)

    def cancelled(self, attempt):
        with self.turn:
            return attempt.cancelled

    def closed(self):
        with self.guard:
            close_window(self.side, self.since, "closed")

    def failed(self):
        with self.guard:
            note_window(self.side, self.since, problems=["error"], open=False)


CHECKING = "向 Discord 確認中…"
UNRECORDED_SAY = ("金鑰是對的，只有設定面板的紀錄寫不進去（檔案被別的程式占著）；"
                  "回到設定面板按「再查一次」，它會照存好的金鑰補上。")
READBACK_SAY = ("讀回不符：金鑰寫進去了，可是讀回來的不是剛才這把（金鑰檔同時被別的程式換掉了），所以不能說已經存好。"
                "回到設定面板看第 4 步：它會照現在的金鑰檔重新檢查（「再查一次」）；不對就再開一次金鑰視窗。")


def back_to(text, side):
    """A text of the window or of setup that sends the owner back to the Claude panel, for this
    side: Codex's guide has no panel, the owner goes back to the Codex conversation that guides setup
    (a space before it after a Chinese letter, as the other texts write Latin words). Claude's, and
    Codex's when its own panel runs this (FRONT): as is."""
    if side == "claude" or (side == "codex" and os.environ.get(FRONT) == "panel"):
        return text
    place = BACK.get(side, BACK["claude"])
    return re.sub(r"(?<=[\u3400-\u9fff])設定面板", " " + place, text).replace("設定面板", place)
WRITE_CANCELLED = "金鑰存不進去，這次沒有存；照你按的「取消」，視窗關掉了。已經存著的金鑰沒有動。"
WINDOW_TITLE = "Discord AI 討論室：機器人金鑰"
WHERE = "到 Discord Developer Portal → 你的應用程式 → Bot 頁，按 Reset Token，再按 Copy，回來貼在這裡。"
AGAIN = "改好了就直接按「確定」再檢查一次（或貼上新的金鑰）。"
INTRO = ("Discord AI 討論室：貼上 {app} 機器人的金鑰\n"
         "1. " + WHERE + "\n"
         "2. 按滑鼠右鍵或 Ctrl+V 貼上（畫面上每個字只顯示一個 *），再按 Enter。\n"
         "金鑰只在這個視窗裡，檢查過後加密存在這台電腦，不會經過 {app} 的對話。\n"
         "這個視窗 15 分鐘後會自己關掉。\n")


def token_prompt(side):
    """The token window: ask for the token until it is kept, the owner closes the window, or the
    15 minutes are up. Talks to the owner only; returns its exit code: KEPT (0), KEPT_UNRECORDED (2:
    kept, only the panel's record not written), READ_BACK_OTHER (3: written, but read back as another
    token, so not said kept), else NOT_KEPT (1). It holds this
    side's window lock from before it shows anything until it closes: a second window started
    meanwhile (two quick presses) cannot take it and ends at once, showing nothing."""
    try:
        with pl.FileLock(window_lock_name(side), 0, "another token window is open"):
            return _token_prompt(side)
    except TimeoutError:
        return 1  # the window already open is the one


def _token_prompt(side):
    since = time.time()
    set_title(WINDOW_TITLE)
    if not WINDOWS:
        tell(PROBLEMS["not_windows"])
        note_window(side, since, problems=["not_windows"], open=False)
        return 1
    guard = threading.Lock()

    def give_up():
        with guard:
            close_window(side, since, "timeout")
            tell("\n" + PROBLEMS["timeout"] + back_to("回到設定面板可以再開一次。", side))
            os._exit(1)

    with guard:
        opened = note_window(side, since, open=True, pid=os.getpid(), until=int(since + WINDOW_LIFE), problems=[])
    if opened is False:  # None: not written, which keeps no one from pasting the token
        ensure_console()
        tell(PROBLEMS["removed"] + back_to("回到設定面板看看。", side))
        time.sleep(CLOSE_AFTER_OK)
        return 1
    clock = threading.Timer(WINDOW_LIFE, give_up)
    clock.daemon = True
    clock.start()
    try:
        return ask_until_kept(TokenCheck(side, since, guard))
    finally:
        clock.cancel()


def tk_box(check):
    """tkinter's box, or None when this Python has no tkinter (the room's own Python has none) or it
    cannot draw."""
    tk = load_tk()
    if tk is None:
        return None
    try:
        return TokenBox(tk, check)
    except tk.TclError:  # no Tcl/Tk files, or nowhere to draw
        return None


def win32_box(check):
    """The box built from Windows' own controls, or None when it cannot be made."""
    win = load_win32()
    if win is None:
        return None
    try:
        return Win32Box(win, check)
    except OSError:
        return None


def make_box(check):
    """The small window with an input box: tkinter's while the owner has not yet tried the Windows
    one (it replaces tkinter's once he has), else the Windows one; None when neither can be made."""
    return tk_box(check) or win32_box(check)


def ask_until_kept(check):
    """The small window with an input box when one can be made; the console when none opens."""
    box = make_box(check)
    if box is not None:
        if sys.stdout is not None and sys.stdout.isatty():
            tell("金鑰請貼在跳出來的小視窗裡；這個視窗不用理它。")
        return box.run()
    ensure_console()
    return console_window(check)


# ------------------------------------------------ the token window as a small window with an input box

POLL_MS = 100  # how often the box looks for the check's answer
FRONT_MS = 1500  # the box stays above other windows this long after it opens, then behaves normally
COLORS = {"info": "#444444", "problem": "#b00020", "ok": "#1b7f2a"}
FONT = ("Microsoft JhengHei UI", 10)
V_KEY = 86  # Windows' key code for V: Ctrl+V pastes whatever the keyboard layout calls that key


class TokenBox:
    """The token window drawn with tkinter: a title naming the step, where to copy the token, an
    entry showing one * per character, 「確定」 (or Enter) and 「取消」, and a status line where each
    check's result appears. A problem keeps it open for a corrected token; success closes it after
    CLOSE_AFTER_OK seconds. The check runs beside the window, so the window keeps answering."""

    def __init__(self, tk, check):
        self.tk, self.check = tk, check
        self.root = tk.Tk()  # TclError when it cannot be drawn: the caller falls back to the console
        self.answers = queue.Queue()
        self.busy = False
        self.end = None  # how the window ended: 0 kept, 1 not
        self.build(pl.APP_NAME[check.side])

    def build(self, app):
        tk, root = self.tk, self.root
        root.title(WINDOW_TITLE)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.cancel)
        root.report_callback_exception = self.crashed
        frame = tk.Frame(root, padx=16, pady=12)
        frame.pack()
        tk.Label(frame, text=f"第 4 步：貼上 {app} 機器人的金鑰", font=FONT + ("bold",)).pack(anchor="w")
        tk.Label(frame, text=WHERE, font=FONT, wraplength=440, justify="left").pack(anchor="w", pady=(6, 8))
        self.entry = tk.Entry(frame, show="*", width=52, font=FONT)
        self.entry.pack(fill="x")
        self.entry.bind("<Return>", self.submit)
        self.entry.bind("<KP_Enter>", self.submit)
        self.entry.bind("<Control-KeyPress>", self.ctrl_key)
        self.menu = tk.Menu(root, tearoff=0)
        self.menu.add_command(label="貼上", command=self.paste)
        self.entry.bind("<Button-3>", self.right_click)
        row = tk.Frame(frame)
        row.pack(anchor="e", pady=(8, 4))
        self.ok = tk.Button(row, text="確定", width=8, command=self.submit)
        self.ok.pack(side="left", padx=(0, 8))
        self.cancel_button = tk.Button(row, text="取消", width=8, command=self.cancel)
        self.cancel_button.pack(side="left")
        tk.Label(frame, text=f"畫面上只顯示 *。金鑰檢查過後加密存在這台電腦，不會經過 {app} 的對話；"
                             "這個視窗 15 分鐘後自己關掉。", font=FONT, wraplength=440, justify="left",
                 fg=COLORS["info"]).pack(anchor="w")
        self.status = tk.Label(frame, text="貼上後按「確定」或 Enter。", font=FONT, wraplength=440,
                               justify="left", fg=COLORS["info"])
        self.status.pack(anchor="w", pady=(6, 0))

    def front(self):
        """Bring the box to the front once: above other windows briefly, then not."""
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(FRONT_MS, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()
        self.entry.focus_set()

    def show(self, text, kind="info"):
        self.status.config(text=text, fg=COLORS[kind])

    def ready(self, state):
        for widget in (self.entry, self.ok):
            widget.config(state=state)

    def paste(self):
        self.entry.event_generate("<<Paste>>")

    def ctrl_key(self, event):
        if getattr(event, "keycode", None) == V_KEY:
            self.paste()
            return "break"  # the entry's own Ctrl+V would paste a second time
        return None

    def right_click(self, event):
        self.menu.tk_popup(event.x_root, event.y_root)
        self.menu.grab_release()
        return "break"

    def submit(self, event=None):
        if self.busy or self.end is not None:
            return "break"
        typed = self.entry.get()
        self.busy = True
        self.ready("disabled")
        threading.Thread(target=self.work, args=(typed,), daemon=True).start()
        self.root.after(POLL_MS, self.poll)
        return "break"

    def work(self, typed):
        """Beside the window: the check, which may wait on Discord. Talks back only through the queue."""
        try:
            self.answers.put(("end",) + self.check.give(typed, say=lambda text: self.answers.put(("say", text))))
        except Exception as exc:
            self.answers.put(("error", type(exc).__name__))

    def poll(self):
        while not self.answers.empty():
            item = self.answers.get()
            if item[0] == "say":
                self.show(item[1])
            elif item[0] == "end":
                self.finish(item[1], item[2])
            else:
                self.check.failed()
                self.finish(1, back_to(f"{PROBLEMS['error']}（{item[1]}）回設定面板再開一次。", self.check.side))
        if self.busy:
            self.root.after(POLL_MS, self.poll)

    def finish(self, end, text):
        self.busy = False
        if end is None:
            if self.check.token:
                text += AGAIN
            else:
                self.entry.config(state="normal")
                self.entry.delete(0, "end")
            self.show(text, "problem")
            self.ready("normal")
            self.entry.focus_set()
            return
        self.end = end
        self.show(text, "ok" if end in (KEPT, KEPT_UNRECORDED) else "problem")
        self.cancel_button.config(text="關閉")
        self.root.after(int(CLOSE_AFTER_OK * 1000), self.root.destroy)

    def cancel(self):
        if self.busy:
            self.show("正在向 Discord 確認，請稍等。")
            return
        if self.end is None:
            self.end = 1
            self.check.closed()
        self.root.destroy()

    def crashed(self, kind, value, tb):
        """Something in the box went wrong: say only what kind of error (never a message, which
        might hold what was pasted), and close."""
        self.busy = False
        if self.end is None:
            self.check.failed()
        self.end = 1
        self.show(back_to(f"{PROBLEMS['error']}（{kind.__name__}）回設定面板再開一次。", self.check.side), "problem")
        self.root.after(int(CLOSE_AFTER_OK * 1000), self.root.destroy)

    def run(self):
        self.front()
        self.root.mainloop()
        if self.end is None:  # the window went away without 取消 (never expected)
            self.end = 1
            self.check.closed()
        return self.end


# ------------------------------------------------ the token window built from Windows' own controls

# Windows messages, styles and ids the box uses (winuser.h).
WM_DESTROY, WM_CLOSE, WM_SETFONT, WM_COMMAND, WM_TIMER = 0x0002, 0x0010, 0x0030, 0x0111, 0x0113
WM_CTLCOLORSTATIC, WM_DPICHANGED, WM_APP, DM_GETDEFID = 0x0138, 0x02E0, 0x8000, 0x0400
EM_SETPASSWORDCHAR, BM_CLICK, DC_HASDEFID = 0x00CC, 0x00F5, 0x534B
IDOK, IDCANCEL = 1, 2
WS_CHILD, WS_VISIBLE, WS_TABSTOP, WS_GROUP = 0x40000000, 0x10000000, 0x00010000, 0x00020000
WS_CAPTION, WS_SYSMENU, WS_MINIMIZEBOX = 0x00C00000, 0x00080000, 0x00020000
WS_EX_CONTROLPARENT, WS_EX_APPWINDOW, WS_EX_CLIENTEDGE = 0x00010000, 0x00040000, 0x00000200
ES_PASSWORD, ES_AUTOHSCROLL, BS_DEFPUSHBUTTON, SS_NOPREFIX = 0x0020, 0x0080, 0x0001, 0x0080
BOX_STYLE, BOX_EX = WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX, WS_EX_CONTROLPARENT | WS_EX_APPWINDOW
TIMER_FRONT, TIMER_CLOSE, TIMER_TEST = 1, 2, 3
BOX_W, BOX_H, MARGIN = 480, 292, 16  # the box's inside, in pixels at 100% scaling
# Where each part sits at 100% scaling: (x, y, width, height); the box scales them for the screen.
PLACES = {"title": (16, 12, 448, 22), "where": (16, 40, 448, 40), "edit": (16, 86, 448, 26),
          "ok": (280, 120, 88, 28), "cancel": (376, 120, 88, 28), "note": (16, 158, 448, 40),
          "status": (16, 202, 448, 78)}
FONT_PT = 10


def colorref(hex_color):
    """'#rrggbb' as Windows' COLORREF (0x00bbggrr)."""
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return r | g << 8 | b << 16


class Win32:
    """The few Windows calls the box makes, through ctypes (user32, gdi32, kernel32). Each method is
    one call or two; tests put tests/fake_win32.py's stand-in in its place, so no window opens there."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes as w
        self.c, self.w = ctypes, w
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi = ctypes.WinDLL("gdi32")
        lresult = ctypes.c_ssize_t
        self.WNDPROC = ctypes.WINFUNCTYPE(lresult, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        msg_args = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        pmsg = ctypes.POINTER(w.MSG)
        ints = [ctypes.c_int] * 4
        self.sign(self.user, {
            "DefWindowProcW": (lresult, msg_args), "SendMessageW": (lresult, msg_args),
            "PostMessageW": (w.BOOL, msg_args),
            "CreateWindowExW": (w.HWND, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD] + ints
                                + [w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]),
            "RegisterClassExW": (w.ATOM, [ctypes.c_void_p]), "LoadCursorW": (w.HANDLE, [w.HINSTANCE, ctypes.c_void_p]),
            "SetWindowTextW": (w.BOOL, [w.HWND, w.LPCWSTR]), "GetWindowTextLengthW": (ctypes.c_int, [w.HWND]),
            "GetWindowTextW": (ctypes.c_int, [w.HWND, w.LPWSTR, ctypes.c_int]),
            "EnableWindow": (w.BOOL, [w.HWND, w.BOOL]), "ShowWindow": (w.BOOL, [w.HWND, ctypes.c_int]),
            "SetWindowPos": (w.BOOL, [w.HWND, w.HWND] + ints + [w.UINT]),
            "SetForegroundWindow": (w.BOOL, [w.HWND]), "SetFocus": (w.HWND, [w.HWND]),
            "SetTimer": (ctypes.c_size_t, [w.HWND, ctypes.c_size_t, w.UINT, ctypes.c_void_p]),
            "KillTimer": (w.BOOL, [w.HWND, ctypes.c_size_t]), "DestroyWindow": (w.BOOL, [w.HWND]),
            "PostQuitMessage": (None, [ctypes.c_int]), "GetMessageW": (w.BOOL, [pmsg, w.HWND, w.UINT, w.UINT]),
            "IsDialogMessageW": (w.BOOL, [w.HWND, pmsg]), "TranslateMessage": (w.BOOL, [pmsg]),
            "DispatchMessageW": (lresult, [pmsg]), "GetSysColorBrush": (w.HBRUSH, [ctypes.c_int]),
            "InvalidateRect": (w.BOOL, [w.HWND, ctypes.c_void_p, w.BOOL]),
            "GetSystemMetrics": (ctypes.c_int, [ctypes.c_int]),
            "AdjustWindowRectEx": (w.BOOL, [ctypes.POINTER(w.RECT), w.DWORD, w.BOOL, w.DWORD]),
            # Windows 10 1607 and later; older ones fall back (see dpi_aware, dpi, outer):
            "SetProcessDpiAwarenessContext": (w.BOOL, [ctypes.c_void_p]), "SetProcessDPIAware": (w.BOOL, []),
            "GetDpiForWindow": (w.UINT, [w.HWND]),
            "AdjustWindowRectExForDpi": (w.BOOL, [ctypes.POINTER(w.RECT), w.DWORD, w.BOOL, w.DWORD, w.UINT])})
        self.sign(self.gdi, {
            "CreateFontW": (w.HFONT, [ctypes.c_int] * 5 + [w.DWORD] * 8 + [w.LPCWSTR]),
            "DeleteObject": (w.BOOL, [w.HGDIOBJ]), "SetTextColor": (w.COLORREF, [w.HDC, w.COLORREF]),
            "SetBkMode": (ctypes.c_int, [w.HDC, ctypes.c_int])})
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetModuleHandleW.restype, kernel.GetModuleHandleW.argtypes = w.HMODULE, [w.LPCWSTR]
        self.instance = kernel.GetModuleHandleW(None)
        self.procs = []  # the window procedures handed to Windows, kept alive here

    @staticmethod
    def sign(dll, table):
        """Give each call its result and argument types (64-bit safe); a call this Windows lacks is skipped."""
        for name, (res, args) in table.items():
            try:
                fn = getattr(dll, name)
            except AttributeError:
                continue
            fn.restype, fn.argtypes = res, args

    def has(self, name):
        return hasattr(self.user, name)

    def failed(self, what):
        err = self.c.get_last_error()
        return OSError(err, f"{what} failed ({err})")

    def dpi_aware(self):
        """Draw sharp on every screen: per-monitor aware (v2), or system aware on older Windows."""
        if self.has("SetProcessDpiAwarenessContext"):
            self.user.SetProcessDpiAwarenessContext(self.c.c_void_p(-4))
        else:
            self.user.SetProcessDPIAware()

    def register(self, name, handler):
        """A window class whose window procedure is `handler(hwnd, msg, wparam, lparam)`."""
        w, c = self.w, self.c

        class WNDCLASSEXW(c.Structure):
            _fields_ = [("cbSize", w.UINT), ("style", w.UINT), ("lpfnWndProc", self.WNDPROC),
                        ("cbClsExtra", c.c_int), ("cbWndExtra", c.c_int), ("hInstance", w.HINSTANCE),
                        ("hIcon", w.HICON), ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH),
                        ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR), ("hIconSm", w.HICON)]
        proc = self.WNDPROC(handler)
        self.procs.append(proc)
        cls = WNDCLASSEXW(cbSize=c.sizeof(WNDCLASSEXW), lpfnWndProc=proc, hInstance=self.instance,
                          hCursor=self.user.LoadCursorW(None, c.c_void_p(32512)),  # IDC_ARROW
                          hbrBackground=self.user.GetSysColorBrush(15), lpszClassName=name)  # COLOR_BTNFACE
        if not self.user.RegisterClassExW(c.byref(cls)):
            raise self.failed("RegisterClassExW")

    def create(self, cls, text, style, ex=0, parent=None, id_=0):
        hwnd = self.user.CreateWindowExW(ex, cls, text, style, 0, 0, 0, 0, parent, id_ or None, self.instance, None)
        if not hwnd:
            raise self.failed("CreateWindowExW")
        return hwnd

    def default(self, hwnd, msg, wparam, lparam):
        return self.user.DefWindowProcW(hwnd, msg, wparam, lparam)

    def send(self, hwnd, msg, wparam=0, lparam=0):
        return self.user.SendMessageW(hwnd, msg, wparam, lparam)

    def post(self, hwnd, msg, wparam=0, lparam=0):
        return bool(self.user.PostMessageW(hwnd, msg, wparam, lparam))

    def set_text(self, hwnd, text):
        self.user.SetWindowTextW(hwnd, text)

    def get_text(self, hwnd):
        """The control's text; the buffer it was read into is zeroed before it goes."""
        buf = self.c.create_unicode_buffer(self.user.GetWindowTextLengthW(hwnd) + 1)
        try:
            self.user.GetWindowTextW(hwnd, buf, len(buf))
            return buf.value
        finally:
            self.c.memset(buf, 0, self.c.sizeof(buf))

    def enable(self, hwnd, on):
        self.user.EnableWindow(hwnd, bool(on))

    def show(self, hwnd):
        self.user.ShowWindow(hwnd, 5)  # SW_SHOW

    def topmost(self, hwnd, on):
        # HWND_TOPMOST (-1) or HWND_NOTOPMOST (-2); SWP_NOSIZE | SWP_NOMOVE, and no activation when it ends
        self.user.SetWindowPos(hwnd, self.c.c_void_p(-1 if on else -2), 0, 0, 0, 0, 0x3 if on else 0x13)

    def foreground(self, hwnd):
        self.user.SetForegroundWindow(hwnd)

    def focus(self, hwnd):
        self.user.SetFocus(hwnd)

    def move(self, hwnd, x, y, width, height):
        self.user.SetWindowPos(hwnd, None, x, y, width, height, 0x14)  # SWP_NOZORDER | SWP_NOACTIVATE

    def set_timer(self, hwnd, id_, ms):
        self.user.SetTimer(hwnd, id_, max(int(ms), 10), None)

    def kill_timer(self, hwnd, id_):
        self.user.KillTimer(hwnd, id_)

    def destroy(self, hwnd):
        self.user.DestroyWindow(hwnd)

    def quit(self):
        self.user.PostQuitMessage(0)

    def invalidate(self, hwnd):
        self.user.InvalidateRect(hwnd, None, True)

    def screen(self):
        return self.user.GetSystemMetrics(0), self.user.GetSystemMetrics(1)  # SM_CXSCREEN, SM_CYSCREEN

    def dpi(self, hwnd):
        return (self.user.GetDpiForWindow(hwnd) if self.has("GetDpiForWindow") else 0) or 96

    def outer(self, width, height, dpi):
        """The window's size for an inside of width x height: its frame and title bar added."""
        r = self.w.RECT(0, 0, width, height)
        if self.has("AdjustWindowRectExForDpi"):
            self.user.AdjustWindowRectExForDpi(self.c.byref(r), BOX_STYLE, False, BOX_EX, dpi)
        else:
            self.user.AdjustWindowRectEx(self.c.byref(r), BOX_STYLE, False, BOX_EX)
        return r.right - r.left, r.bottom - r.top

    def rect_at(self, lparam):
        """The RECT a WM_DPICHANGED points to, as (x, y, width, height)."""
        r = self.w.RECT.from_address(lparam)
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def font(self, dpi, bold=False):
        height = -((FONT_PT * dpi + 36) // 72)  # points to pixels at this screen's scaling
        return self.gdi.CreateFontW(height, 0, 0, 0, 700 if bold else 400, 0, 0, 0, 1, 0, 0, 5, 0, FONT[0])

    def drop(self, handle):
        if handle:
            self.gdi.DeleteObject(handle)

    def paint_static(self, hdc, rgb):
        """WM_CTLCOLORSTATIC: this colour on the window's own background; returns the brush."""
        self.gdi.SetTextColor(hdc, rgb)
        self.gdi.SetBkMode(hdc, 1)  # TRANSPARENT
        return self.user.GetSysColorBrush(15)

    def loop(self, hwnd):
        """Hand messages out until the window is gone. IsDialogMessage gives Enter to 確定, Esc to
        取消 and Tab to the next control."""
        msg = self.w.MSG()
        while self.user.GetMessageW(self.c.byref(msg), None, 0, 0) > 0:
            if not self.user.IsDialogMessageW(hwnd, self.c.byref(msg)):
                self.user.TranslateMessage(self.c.byref(msg))
                self.user.DispatchMessageW(self.c.byref(msg))


def load_win32():
    """Windows' own controls through ctypes; None on other systems or when ctypes is missing."""
    if not WINDOWS:
        return None
    try:
        return Win32()
    except (ImportError, OSError, AttributeError):
        return None


class Win32Box:
    """The token window built from Windows' own controls, for Pythons without tkinter (the room's
    own Python has none). It does what TokenBox does: a title naming the step, where to copy the
    token, an input box showing one * per character (Windows' password box: nothing can be copied
    out of it), 「確定」 (or Enter) and 「取消」 (or Esc), and a status line where each check's result
    appears. A problem keeps it open for a corrected token; success closes it after CLOSE_AFTER_OK
    seconds. The check runs beside the window and answers through WM_APP. 取消 while Discord is
    asked closes it at once, and the token is then not kept (TokenCheck.stop). What was typed is
    read once, then the input box is emptied; nothing typed is ever shown, logged or printed."""

    count = 0  # window classes registered by this program (each box its own)

    def __init__(self, win, check, visible=True):
        self.win, self.check, self.visible = win, check, visible
        self.answers = queue.Queue()
        self.busy = self.stopped = False
        self.end = None  # how the window ended: 0 kept, 1 not
        self.kind, self.shown, self.crash = "info", "", None
        self.fonts, self.hwnd, self.test = (), None, None
        win.dpi_aware()
        Win32Box.count += 1
        name = f"AiRoomTokenBox{os.getpid()}-{Win32Box.count}"
        win.register(name, self.handle)
        try:
            self.build(name, pl.APP_NAME[check.side])
        except BaseException:
            if self.hwnd:
                win.destroy(self.hwnd)
            raise

    def build(self, cls, app):
        win = self.win
        title = WINDOW_TITLE if not getattr(self.check, "trying", False) else f"{WINDOW_TITLE}（試用）"
        self.hwnd = win.create(cls, title, BOX_STYLE, BOX_EX)
        child = WS_CHILD | WS_VISIBLE
        self.parts = {
            "title": win.create("STATIC", f"第 4 步：貼上 {app} 機器人的金鑰", child | SS_NOPREFIX, parent=self.hwnd),
            "where": win.create("STATIC", WHERE, child | SS_NOPREFIX, parent=self.hwnd),
            "edit": win.create("EDIT", "", child | WS_TABSTOP | WS_GROUP | ES_PASSWORD | ES_AUTOHSCROLL,
                               WS_EX_CLIENTEDGE, self.hwnd, 100),
            "ok": win.create("BUTTON", "確定", child | WS_TABSTOP | WS_GROUP | BS_DEFPUSHBUTTON, parent=self.hwnd,
                             id_=IDOK),
            "cancel": win.create("BUTTON", "取消", child | WS_TABSTOP, parent=self.hwnd, id_=IDCANCEL),
            "note": win.create("STATIC", f"畫面上只顯示 *。金鑰檢查過後加密存在這台電腦，不會經過 {app} 的對話；"
                                         "這個視窗 15 分鐘後自己關掉。", child | SS_NOPREFIX, parent=self.hwnd),
            "status": win.create("STATIC", "貼上後按「確定」或 Enter。", child | SS_NOPREFIX, parent=self.hwnd)}
        self.edit = self.parts["edit"]
        win.send(self.edit, EM_SETPASSWORDCHAR, ord("*"))
        self.place(win.dpi(self.hwnd))

    def place(self, dpi, rect=None):
        """Fonts and places for this screen's scaling; the window centred, or where Windows says
        (`rect`, on WM_DPICHANGED)."""
        win, old = self.win, self.fonts
        self.fonts = (win.font(dpi), win.font(dpi, bold=True))
        scale = lambda v: (v * dpi + 48) // 96  # noqa: E731
        for name, hwnd in self.parts.items():
            x, y, w, h = PLACES[name]
            win.move(hwnd, scale(x), scale(y), scale(w), scale(h))
            win.send(hwnd, WM_SETFONT, self.fonts[name == "title"], 1)
        for font in old:
            win.drop(font)
        if rect is None:
            w, h = win.outer(scale(BOX_W), scale(BOX_H), dpi)
            sw, sh = win.screen()
            rect = (max((sw - w) // 2, 0), max((sh - h) // 3, 0), w, h)
        win.move(self.hwnd, *rect)

    def handle(self, hwnd, msg, wparam, lparam):
        """The window procedure. Whatever goes wrong in it is shown by its kind only."""
        try:
            return int(self.on(hwnd, msg, wparam, lparam) or 0)
        except Exception as exc:
            try:
                self.crashed(type(exc).__name__)
            except Exception:
                pass
            return 0

    def on(self, hwnd, msg, wparam, lparam):
        if hwnd != self.hwnd:
            return self.win.default(hwnd, msg, wparam, lparam)
        if msg == WM_COMMAND and wparam & 0xFFFF in (IDOK, IDCANCEL):
            self.submit() if wparam & 0xFFFF == IDOK else self.cancel()
        elif msg == WM_CLOSE:
            self.cancel()
        elif msg == WM_APP:
            self.answer()
        elif msg == WM_TIMER:
            self.timer(wparam)
        elif msg == WM_CTLCOLORSTATIC and lparam in (self.parts["note"], self.parts["status"],
                                                     self.parts["title"], self.parts["where"]):
            kind = self.kind if lparam == self.parts["status"] else "info" if lparam == self.parts["note"] else None
            return self.win.paint_static(wparam, colorref(COLORS[kind]) if kind else 0)
        elif msg == WM_DPICHANGED:
            self.place(wparam & 0xFFFF, self.win.rect_at(lparam))
        elif msg == DM_GETDEFID:
            return IDOK | DC_HASDEFID << 16  # Enter presses 確定
        elif msg == WM_DESTROY:
            self.win.quit()
        else:
            return self.win.default(hwnd, msg, wparam, lparam)
        return 0

    def timer(self, which):
        if which == TIMER_FRONT:
            self.win.kill_timer(self.hwnd, TIMER_FRONT)
            self.win.topmost(self.hwnd, False)
        elif which == TIMER_CLOSE:
            self.win.kill_timer(self.hwnd, TIMER_CLOSE)
            self.win.destroy(self.hwnd)
        elif which == TIMER_TEST and self.test is not None and next(self.test, "done") == "done":
            self.win.kill_timer(self.hwnd, TIMER_TEST)
            self.test = None

    def front(self):
        """Show the box and bring it to the front once: above other windows briefly, then not."""
        win = self.win
        win.show(self.hwnd)
        win.topmost(self.hwnd, True)
        win.foreground(self.hwnd)
        win.focus(self.edit)
        win.set_timer(self.hwnd, TIMER_FRONT, FRONT_MS)

    def show(self, text, kind="info"):
        self.kind, self.shown = kind, text
        self.win.set_text(self.parts["status"], text)
        self.win.invalidate(self.parts["status"])

    def ready(self, on):
        self.win.enable(self.edit, on)
        self.win.enable(self.parts["ok"], on)
        self.win.focus(self.edit if on else self.parts["cancel"])

    def submit(self):
        if self.busy or self.end is not None:
            return
        typed = self.win.get_text(self.edit)
        self.win.set_text(self.edit, "")  # read once: the box keeps nothing
        self.busy = True
        self.ready(False)
        threading.Thread(target=self.work, args=(typed,), name="token-check", daemon=True).start()

    def work(self, typed):
        """Beside the window: the check, which may wait on Discord. Talks back only through the
        queue, then wakes the window with WM_APP (nothing happens when the window is gone)."""
        def tell_box(item):
            self.answers.put(item)
            self.win.post(self.hwnd, WM_APP)
        try:
            tell_box(("end",) + self.check.give(typed, say=lambda text: tell_box(("say", text))))
        except Exception as exc:
            tell_box(("error", type(exc).__name__))

    def answer(self):
        while not self.answers.empty():
            item = self.answers.get()
            if self.end is not None:
                continue  # already ended (cancelled, or crashed): nothing more to show
            if item[0] == "say":
                self.show(item[1])
            elif item[0] == "end":
                self.finish(item[1], item[2])
            else:
                self.check.failed()
                self.finish(1, back_to(f"{PROBLEMS['error']}（{item[1]}）回設定面板再開一次。", self.check.side))

    def finish(self, end, text):
        self.busy = False
        if end is None:
            self.show(text + (AGAIN if self.check.token else ""), "problem")
            self.ready(True)
            return
        self.end = end
        self.show(text, "ok" if end in (KEPT, KEPT_UNRECORDED) else "problem")
        self.win.set_text(self.parts["cancel"], "關閉")
        self.win.set_timer(self.hwnd, TIMER_CLOSE, CLOSE_AFTER_OK * 1000)

    def cancel(self):
        """取消, Esc or the window's X. While Discord is asked the window closes at once and the
        token is not kept, unless it is already being written (or was): then it says so and waits
        for that check's answer, which ends the window either way (TokenCheck.stop and settle)."""
        if self.end is None:
            if self.busy and not self.check.stop():
                self.show("金鑰正在加密存放，請稍等。")
                return
            self.end, self.stopped = 1, True  # the result is written once the window is gone (run)
        self.win.destroy(self.hwnd)

    def crashed(self, kind):
        """Something in the box went wrong: say only what kind of error (never a message, which
        might hold what was pasted), and close."""
        self.busy, self.crash = False, kind
        if self.end is None:
            self.check.failed()
        self.end = 1
        self.show(back_to(f"{PROBLEMS['error']}（{kind}）回設定面板再開一次。", self.check.side), "problem")
        self.win.set_timer(self.hwnd, TIMER_CLOSE, CLOSE_AFTER_OK * 1000)

    def run(self):
        if self.visible:
            self.front()
        self.win.loop(self.hwnd)
        for font in self.fonts:
            self.win.drop(font)
        self.fonts = ()
        if self.stopped or self.end is None:  # cancelled, or gone some other way
            self.end = 1
            self.check.closed()  # waits for a check still asking Discord; it keeps nothing now
        return self.end


# ------------------------------------------------ trying the Windows box, and its self-test

TRY_PAUSE = 1.5  # seconds the try waits after the shape check, so 取消 while "checking" can be tried too
TRY_CHECKING = "試用：只看格式，不會送去 Discord…"
TRY_OK = ("格式看起來是機器人的金鑰。試用到這裡：沒有送去 Discord、沒有存，也沒有印出來。"
          f"這個視窗 {CLOSE_AFTER_OK:g} 秒後自己關掉。")
SELF_TEST_TEXT = "self-test"  # what the self-test types into the box: nothing secret


class TryCheck:
    """The check behind `token-prompt --try`: the shape alone, then the same pause and ending as the
    real one. Nothing is sent to Discord, kept or written, and nothing typed is printed."""
    trying = True

    def __init__(self, side):
        self.side, self.token, self.attempt = side, "", Attempt()

    def give(self, typed, say=tell):
        attempt = self.attempt  # 取消 from here on is this check's
        problem = token_shape(clean(typed))
        if problem:
            self.attempt = Attempt()  # the next check starts clean
            return None, PROBLEMS[problem]
        say(TRY_CHECKING)
        time.sleep(TRY_PAUSE)
        return (1, PROBLEMS["closed"]) if attempt.cancelled else (0, TRY_OK)

    def stop(self):
        self.attempt.cancelled = True
        return True

    def closed(self):
        pass

    def failed(self):
        pass


def try_window(side):
    """token-prompt --try: the owner tries the Windows box on his own screen before it replaces
    tkinter's. Returns 0 when a token of the right shape went in."""
    win = load_win32()
    if win is None:
        tell("這種視窗只有 Windows 開得起來。")
        return 1
    try:
        box = Win32Box(win, TryCheck(side))
    except OSError as exc:
        tell(f"視窗開不起來（{type(exc).__name__}）。")
        return 1
    return box.run()


class SelfCheck:
    """The check the self-test gives the box: it notes whether the typed text reached it, keeps nothing."""

    def __init__(self, side):
        self.side, self.token, self.got, self.ended = side, "", [], None

    def give(self, typed, say=tell):
        self.got.append(typed == SELF_TEST_TEXT)
        say(SELF_TEST_TEXT)
        return None, SELF_TEST_TEXT

    def stop(self):
        return True

    def closed(self):
        self.ended = "closed"

    def failed(self):
        self.ended = "failed"


def self_test_steps(box, seen, ticks=50):
    """What the self-test does, one step per timer tick: text in with WM_SETTEXT, 確定 clicked
    (BM_CLICK; WM_COMMAND when a hidden button does not take the click), the answer waited for,
    then the window closed."""
    win = box.win
    win.set_text(box.edit, SELF_TEST_TEXT)  # SetWindowText sends WM_SETTEXT
    seen["typed"] = win.get_text(box.edit) == SELF_TEST_TEXT
    yield
    win.send(box.parts["ok"], BM_CLICK)
    seen["clicked"] = box.busy or bool(box.check.got)
    if not seen["clicked"]:
        win.send(box.hwnd, WM_COMMAND, IDOK, 0)
    for _ in range(ticks):
        if box.check.got and not box.busy:
            break
        yield
    seen["answered"] = box.check.got == [True] and box.shown == SELF_TEST_TEXT and not box.busy
    seen["emptied"] = win.get_text(box.edit) == ""
    win.post(box.hwnd, WM_CLOSE)
    yield "done"


def self_test(side, win=None):
    """token-prompt --self-test: the Windows box made hidden on this desktop and worked through
    (self_test_steps). Returns what happened, with nothing secret in it."""
    win = win or load_win32()
    if win is None:
        return {"ok": False, "why": "no_win32"}
    check = SelfCheck(side)
    try:
        box = Win32Box(win, check, visible=False)
    except OSError as exc:
        return {"ok": False, "why": "create", "error": type(exc).__name__}
    seen = {}
    box.test = self_test_steps(box, seen)
    win.set_timer(box.hwnd, TIMER_TEST, 100)
    end = box.run()
    seen.update(ended=check.ended, end=end, error=box.crash)
    seen["ok"] = bool(seen.get("typed") and seen.get("answered") and seen.get("emptied")
                      and check.ended == "closed" and not seen["error"])
    return seen


# ------------------------------------------------ the token window in the console (when there is no box)

TWO_CODE = ("\x00", "\xe0")  # arrow and function keys come as one of these, then a second code
BACKSPACE = ("\b", "\x7f")
CTRL_C, CTRL_V = "\x03", "\x16"


def console_key():
    import msvcrt
    return msvcrt.getwch()


def console_put(text):
    if sys.stdout is not None:
        sys.stdout.write(text)
        sys.stdout.flush()


def clipboard_text():
    """The text on the clipboard, for a console that hands Ctrl+V over as a key; "" when none."""
    import ctypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(13)  # CF_UNICODETEXT
        text = kernel32.GlobalLock(handle) if handle else None
        if not text:
            return ""
        try:
            return ctypes.wstring_at(text)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def read_starred(prompt, key=None, put=None):
    """Read one line in the console, showing one * per character (never the character): Backspace
    takes the last one back, arrow and function keys are ignored, Ctrl+C gives up, and a paste counts
    like typing (it arrives as keys, or as Ctrl+V when the console does not paste by itself). Enter
    ends the line. Without a Windows console nothing is asked (EOFError: the window ends): getpass
    would show what is typed when it cannot hide it."""
    key = key or (console_key if WINDOWS else None)
    if key is None:
        raise EOFError("no console that hides what is typed")
    put = put or console_put
    put(prompt)
    chars = []
    while True:
        c = key()
        if c == "\r" or (c == "\n" and chars):  # a lone \n is what is left of a pasted line end
            put("\n")
            return "".join(chars)
        if c == CTRL_C:
            put("\n")
            raise KeyboardInterrupt
        if c in TWO_CODE:
            key()
            continue
        if c in BACKSPACE:
            if chars:
                chars.pop()
                put("\b \b")
            continue
        typed = [ch for ch in (clipboard_text() if c == CTRL_V else c) if ch >= " " and ch != "\x7f"]
        chars.extend(typed)
        put("*" * len(typed))


read_secret = read_starred  # tests put a stand-in here


def console_window(check):
    tell(INTRO.format(app=pl.APP_NAME[check.side]))
    while True:
        prompt = "金鑰（貼上後按 Enter）：" if not check.token else "改好了就直接按 Enter 再檢查一次（或貼上新的金鑰）："
        try:
            typed = read_secret(prompt)
        except (EOFError, KeyboardInterrupt):
            check.closed()
            return 1
        end, text = check.give(typed)
        tell(text + ("" if end == 0 else "\n"))
        if end is not None:
            time.sleep(CLOSE_AFTER_OK)
            return end


# ------------------------------------------------ opening the window from the panel

def console_python():
    """The Python that runs this, as a console program (pythonw.exe has no window to type in)."""
    exe = Path(sys.executable)
    if pl.same_text(exe.name, "pythonw.exe") and (exe.parent / "python.exe").is_file():
        return str(exe.parent / "python.exe")
    return str(exe)


def box_python():
    """pythonw.exe beside this Python, so the box opens with no console behind it; None when there is
    none or it fails the present check (it is the very file launched, checked itself)."""
    w = Path(console_python()).with_name("pythonw.exe")
    return str(w) if w.is_file() and not pl.usable(w) else None


def window_argv(side, python):
    return [python, "-I", "-B", str(Path(__file__).resolve()), "token-prompt", "--side", side]


def launch(side, w):
    """Start the window holding none of this program's handles (so whoever waits for our answer is
    not kept waiting), out of the caller's job when the job allows it: pythonw with no console when
    there is a checked one (w, from box_python; the box makes a console itself if it cannot draw),
    else a console of its own."""
    argv = window_argv(side, w or console_python())
    flags = DETACHED_PROCESS if w else CREATE_NEW_CONSOLE
    kw = {"stdin": None, "stdout": None, "stderr": None, "close_fds": True,
          "cwd": str(pl.ROOM) if pl.ROOM.is_dir() else None}
    try:
        return spawn(argv, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB, **kw)
    except OSError:  # the job does not allow breaking away
        return spawn(argv, creationflags=flags, **kw)


def do_token_window(side):
    """Open the token window and return at once; the panel then polls check --step 4. One window
    at a time."""
    if not WINDOWS or not pl.mine_of(pl.record(), side) or window_open(side, load_result(side)):
        return check_step4(side)
    since = time.time()
    w = box_python()
    fell_back = w is None and Path(console_python()).with_name("pythonw.exe").is_file()
    broken = pl.usable(console_python()) if w is None else ""
    if broken:  # nothing that passed its check to open the window with
        return answer(4, "stuck", f"金鑰視窗打不開：{pl.broken_text(console_python(), broken)}回第 1 步換一個能用的 Python。",
                      {"side": side}, window_button(side))
    try:
        child = launch(side, w)
    except OSError as exc:
        return answer(4, "stuck", f"金鑰視窗打不開（{type(exc).__name__}）。再按一次試試。", {"side": side},
                      window_button(side))
    note_window(side, since, open=True, pid=child.pid, until=int(since + WINDOW_LIFE), problems=[])
    got = check_step4(side)
    if fell_back:  # say so: a console window, not the box
        got["facts"]["window_python"] = console_python()
        got["say"] = "旁邊的 pythonw.exe 不能用，金鑰視窗改用 python.exe 開（會是黑色的主控台視窗）。" + got["say"]
    return got


def token_readable(blob, res):
    """The kept token (these bytes, the ones whose SHA-256 was compared) reads back for this Windows
    user and is the Bot's on record. Never shown."""
    token = token_in(blob)
    return bool(token) and id_in_token(token) == res.get("bot_id")


def token_reads(side):
    """Step 4's mark for `status` (local only: DPAPI, nothing asked of Discord): the record speaks for
    the token file as it is, and the file reads back for this Windows user as the Bot's on record:
    the judgment step 4's own check makes. A file whose bytes are as recorded but that this Windows
    user can no longer open (the password reset by an administrator, the folder brought from another
    computer) is step 4 again: its check says so and offers the token window. Before this the status
    went on with 「設定好了」 while that side's collector, with no token, collected nothing and said
    nothing."""
    blob, sealed = snapshot(side)
    res = load_result(side)
    return record_matches(side, res, sealed) and token_readable(blob, res)


def recheck_button(side):
    return button("token-recheck", "再查一次", "check", "--step", "4", "--side", side)


def recheck_token(side, facts):
    """The token file is there but its record is missing or for another file (a record that could not
    be written, or the file replaced since): ask Discord with that file's token, then, in the install
    lock, write the record for that very file, only if it is still the same and this side still
    installed. The file is what was kept; the record is rebuilt from it."""
    since = time.time()
    blob, sealed = snapshot(side)  # one read: its SHA-256, its token and Discord's answer all for these bytes
    token = token_in(blob)
    if not sealed or not token or not id_in_token(token):
        return answer(4, "stuck", "存好的金鑰讀不出來（檔案壞了，或不是這個 Windows 使用者存的）。"
                                  "按「再開一次金鑰視窗」，再貼一次金鑰。", facts, window_button(side, again=True))
    problems, got = ask_discord(token)
    token = ""
    if problems:
        return answer(4, "stuck", "存好的金鑰：" + problem_text(problems) + "改好後按「再查一次」；要換金鑰就按「再開一次金鑰視窗」。",
                      dict(facts, problems=problems), recheck_button(side))
    try:
        with pl.install_lock(WINDOW_LOCK_WAIT):
            if not still_installed(side, since):
                return answer(4, "todo", "先做第 1 步：按「開始設定」把程式放好。", facts, begin_button(side))
            if snapshot(side)[0] != blob:  # not the very bytes Discord's answer is for: nothing written
                return answer(4, "waiting", "金鑰檔剛換過，要再查一次。", facts, recheck_button(side))
            _write_result(side, since, ok=True, bot_id=got["bot_id"], app_id=got["app_id"], flags=got["flags"],
                          sealed=sealed, problems=[])
    except TimeoutError:
        return answer(4, "waiting", "別的設定正在進行，等一下再查一次。", facts, recheck_button(side))
    except OSError:
        return answer(4, "stuck", "金鑰存著，可是設定面板的紀錄寫不進去（檔案被別的程式占著）。關掉占著它的程式，"
                                  "再按「再查一次」。", facts, recheck_button(side))
    return check_step4(side, recheck=False)


def check_step4(side, recheck=True):
    res = load_result(side)
    problems = [p for p in (res.get("problems") or []) if isinstance(p, str)]
    opened = window_open(side, res)
    blob, sealed = snapshot(side)  # read once: compared and decrypted from the same bytes
    matches = sealed is not None and record_matches(side, res, sealed)
    facts = {"side": side, "ok": matches, "bot_id": res.get("bot_id"), "app_id": res.get("app_id"),
             "flags": res.get("flags"), "problems": problems, "window_open": opened,
             "token_saved": blob is not None}
    if not WINDOWS:
        return answer(4, "stuck", PROBLEMS["not_windows"], facts)
    if not pl.mine_of(pl.record(), side):
        return answer(4, "todo", "先做第 1 步：按「開始設定」把程式放好。", facts, begin_button(side))
    if opened:
        say = "金鑰視窗開著：在 Bot 頁按 Reset Token、Copy，貼進那個視窗的輸入框（只會顯示 *），按「確定」。"
        if problems:
            say += "視窗剛才說：" + problem_text(problems)
        return answer(4, "waiting", say, facts)
    if not matches and facts["token_saved"]:
        if recheck:
            return recheck_token(side, facts)
        return answer(4, "waiting", "金鑰檔剛換過，要再查一次。", facts, recheck_button(side))
    if res.get("ok"):
        if matches and token_readable(blob, res):
            return answer(4, "done", f"第 4 步好了：機器人（ID {res.get('bot_id')}）的金鑰檢查過、加密存好了。"
                                     "下一步：邀請機器人進伺服器。", facts)
        return answer(4, "stuck", "存好的金鑰讀不出來（檔案不見了、壞了，或不是這個 Windows 使用者存的）。"
                                  "按「再開一次金鑰視窗」，再貼一次金鑰。", facts, window_button(side, again=True))
    if problems:
        return answer(4, "stuck", problem_text(problems) + "改好後按「打開金鑰視窗」再貼一次。", facts, window_button(side))
    used = in_use_answer(side, facts)
    if used:
        return used
    return answer(4, "todo", "到 Developer Portal 的 Bot 頁按 Reset Token、Copy，再按「打開金鑰視窗」，"
                             "在跳出來的小視窗貼上（只會顯示 *）。金鑰不會經過這個對話。", facts, window_button(side))


# ---------------------------------------------------------------- step 2: the Discord server

SNOWFLAKE = re.compile(r"[0-9]{17,20}")  # a Discord ID (ASCII digits: \d also takes full-width ones)
DISCORD_EPOCH_MS = 1420070400000  # 2015-01-01: Discord IDs count their time from here
DISCORD_HOST = r"(?:https?://)?(?:(?:www|ptb|canary)\.)?discord(?:app)?\.com"
CHANNEL_LINK = re.compile(DISCORD_HOST + r"/channels/([^/?#\s]+)(?:/([^/?#\s]+))?(?:/([^/?#\s]+))?/?(?:[?#]\S*)?",
                          re.IGNORECASE)
INVITE_LINK = re.compile(r"(?:https?://)?(?:(?:www\.)?discord\.gg/|" + DISCORD_HOST + r"/invite/)\S+", re.IGNORECASE)
GUILD_PROBLEMS = {
    "empty": "沒有貼到東西。在 Discord 左邊的伺服器圖示上按右鍵，選「複製伺服器 ID」（或進一個頻道、按右鍵「複製連結」），回來貼上。",
    "invite": "這是邀請別人進伺服器的連結（discord.gg/…），看不出是哪個伺服器。請在伺服器裡的頻道按右鍵「複製連結」，或在伺服器圖示上按右鍵「複製伺服器 ID」。",
    "dm": "這是私人訊息的連結，不是伺服器的。請到你建的伺服器裡，在頻道上按右鍵「複製連結」。",
    "bot_invite": "這是邀請機器人的連結（oauth2），不是伺服器的連結。請在伺服器裡的頻道上按右鍵「複製連結」。",
    "portal": "這是 Developer Portal 的網址（應用程式的頁面），不是伺服器的。請回 Discord，在伺服器裡的頻道上按右鍵「複製連結」。",
    "other_site": "這不是 Discord 的連結。請在 Discord 伺服器裡的頻道上按右鍵「複製連結」，回來貼上。",
    "bad_link": "這個 Discord 連結裡找不到伺服器的編號。請在伺服器裡的頻道上按右鍵「複製連結」再貼。",
    "bad_id": "這串數字不像 Discord 的伺服器 ID（應該是 17 到 20 位數字），可能只複製到一部分。再複製一次。",
    "junk": "看不懂貼上的東西。請貼伺服器的連結（https://discord.com/channels/…）或伺服器 ID（17 到 20 位數字）。",
}


def snowflake_ok(text):
    """A Discord ID by its form: 17-20 digits whose time part is not in the future."""
    if not SNOWFLAKE.fullmatch(text or ""):
        return False
    return (int(text) >> 22) + DISCORD_EPOCH_MS <= (time.time() + 86400) * 1000


def parse_guild_link(text):
    """(guild, channel, problem) from what the owner pasted: a server link
    (https://discord.com/channels/<server>), a link to a channel or message in it, or the bare
    server ID. Only the form is checked; whether the Bot gets in is step 5's question. The panel
    reads links the same way before it runs anything (claude/panel/register.tsx, parseLink; the
    two are fed the same samples by tests/test_setup.py)."""
    text = str(text or "").strip().strip("<>\"'").strip()
    if not text:
        return None, None, "empty"
    if re.fullmatch(r"[0-9]+", text):
        return (text, None, None) if snowflake_ok(text) else (None, None, "bad_id")
    if INVITE_LINK.fullmatch(text):
        return None, None, "invite"
    m = CHANNEL_LINK.fullmatch(text)
    if m:
        guild, channel = m.group(1), m.group(2)
        if guild.lower() == "@me":
            return None, None, "dm"
        if not snowflake_ok(guild):
            return None, None, "bad_link"
        return guild, (channel if snowflake_ok(channel) else None), None
    if re.match(DISCORD_HOST + r"/(?:api/)?oauth2/", text, re.IGNORECASE):
        return None, None, "bot_invite"
    if re.match(DISCORD_HOST + r"/developers", text, re.IGNORECASE):
        return None, None, "portal"
    if re.match(DISCORD_HOST + r"(?:/|$)", text, re.IGNORECASE):
        return None, None, "bad_link"
    if re.match(r"(?:https?://|www\.)\S+$", text, re.IGNORECASE) or re.match(r"[\w-]+(\.[\w-]+)+/\S*$", text):
        return None, None, "other_site"
    return None, None, "junk"


def config_guild():
    cfg = pl.read_json(pl.ROOM / "config.json", {})
    guild = str(cfg.get("guild") or "") if isinstance(cfg, dict) else ""
    return guild or None


def room_guild(side, progress=None):
    """The server this side is set up for: on the second flow, the one config.json already names;
    otherwise the one pasted at step 2 (kept in progress)."""
    progress = load_progress(side) if progress is None else progress
    if flow_of(progress) == "second" and config_guild():
        return config_guild()
    guild = progress.get("guild")
    return str(guild) if guild else None


def check_step2(side):
    progress = load_progress(side)
    flow, guild = flow_of(progress), room_guild(side, progress)
    facts = {"side": side, "flow": flow, "guild": guild}
    if guild and flow == "second":
        return answer(2, "done", f"伺服器沿用這台已經設定好的（ID {guild}），不用再貼。", facts)
    if guild:
        return answer(2, "done", f"第 2 步好了：伺服器 ID {guild}。機器人進不進得去，第 5 步再查。", facts)
    return answer(2, "todo", "在 Discord 建一個自己的伺服器（左邊的「＋」→ 自己建立 → 僅供我和我的朋友使用），"
                             "然後在伺服器裡的頻道上按右鍵「複製連結」，貼到這裡。", facts)


def do_guild(side, link=None, guild_id=None):
    """Keep the server's ID from what the owner pasted (only the ID; never the link as pasted).
    The panel reads the link itself and gives only the ID (guild_id), still checked here."""
    progress = load_progress(side)
    if guild_id is not None:
        guild, channel, problem = (guild_id, None, None) if snowflake_ok(guild_id) else (None, None, "bad_id")
    else:
        guild, channel, problem = parse_guild_link(link)
    facts = {"side": side, "flow": flow_of(progress), "guild": guild, "channel": channel, "problem": problem}
    if problem:
        return answer(2, "stuck", GUILD_PROBLEMS[problem], facts)
    here = config_guild() if facts["flow"] == "second" else None
    if here and here != guild:
        facts["guild"] = here
        return answer(2, "stuck", f"這台已經設定好的伺服器是 {here}，你貼的是 {guild}。兩邊要用同一個伺服器："
                                  "請貼那個伺服器的連結，或先決定要用哪一個。", facts)
    if not here and progress.get("guild") != guild:
        progress["guild"] = guild
        save_progress(side, progress)
    result = check_step2(side)
    result["facts"].update(channel=channel, problem=None)
    return result


# ---------------------------------------------------------------- step 5: invite the Bot into the server

# The rights the Bot needs in the server, with the names Discord shows for them in Chinese.
PERMISSIONS = (
    ("view_channel", 1 << 10, "檢視頻道"),
    ("send_messages", 1 << 11, "傳送訊息"),
    ("read_message_history", 1 << 16, "讀取訊息歷史"),
    ("add_reactions", 1 << 6, "新增反應"),
    ("attach_files", 1 << 15, "附加檔案"),
    ("send_messages_in_threads", 1 << 38, "在討論串中傳送訊息"),
    ("create_public_threads", 1 << 35, "建立公開討論串"),
    ("manage_channels", 1 << 4, "管理頻道"),
    ("manage_roles", 1 << 28, "管理身分組"),
)
BIT = {key: bit for key, bit, _ in PERMISSIONS}
BASE_PERMISSIONS = sum(bit for key, bit, _ in PERMISSIONS if key not in ("manage_channels", "manage_roles"))
ADMINISTRATOR = 1 << 3
ALL_PERMISSIONS = (1 << 64) - 1
INVITE = "https://discord.com/oauth2/authorize"


def runs_manager(side, asked=False):
    """This computer runs the manager on this side: asked for (the panel's choice), or config.json
    already says so (manage_roles). Only then does the Bot need Manage Roles."""
    cfg = pl.read_json(pl.ROOM / "config.json", {})
    return bool(asked) or (isinstance(cfg, dict) and cfg.get("manage_roles") == side)


def needed_permissions(flow, manager):
    """Base rights; Manage Channels on the first side (setup makes #ai-room and its roster
    thread); Manage Roles only where the manager runs."""
    bits = BASE_PERMISSIONS
    if flow == "first":
        bits |= BIT["manage_channels"]
    if manager:
        bits |= BIT["manage_roles"]
    return bits


def permission_names(bits):
    return [name for _, bit, name in PERMISSIONS if bits & bit]


def invite_url(app_id, bits, guild):
    """The Bot's invite, for this one server (the owner cannot pick another one on the page)."""
    from urllib.parse import urlencode
    return INVITE + "?" + urlencode([("client_id", app_id), ("scope", "bot"), ("permissions", str(bits)),
                                     ("guild_id", guild), ("disable_guild_select", "true")])


def as_int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def guild_permissions(guild, member, roles, bot_id):
    """The Bot's rights in the whole server: @everyone's plus those of each role it holds. The
    server's owner and Administrator count as every right. (Channel overwrites are step 6's.)"""
    if str(guild.get("owner_id") or "") == str(bot_id):
        return ALL_PERMISSIONS
    by_id = {str(r.get("id")): as_int(r.get("permissions")) for r in roles if isinstance(r, dict)}
    bits = by_id.get(str(guild.get("id")), 0)  # @everyone's role has the server's own ID
    for role in member.get("roles") or []:
        bits |= by_id.get(str(role), 0)
    return ALL_PERMISSIONS if bits & ADMINISTRATOR else bits


def check5_button(side, manager_asked):
    extra = ["--with-manager"] if manager_asked else []
    return button("check-5", "邀請好了，再檢查", "check", "--step", "5", "--side", side, *extra)


def step5_ready(side, manager_asked):
    """(facts, None) when step 5 can be asked about: the Bot's token kept (step 4) and the server
    known (step 2); otherwise (facts, the answer that says what comes first)."""
    progress = load_progress(side)
    flow, guild = flow_of(progress), room_guild(side, progress)
    manager = runs_manager(side, manager_asked)
    bits = needed_permissions(flow, manager)
    res = load_result(side)
    facts = {"side": side, "flow": flow, "guild": guild, "bot_id": res.get("bot_id"), "app_id": res.get("app_id"),
             "manager": manager, "permissions": bits, "needs": permission_names(bits), "invite_url": None}
    if not guild:
        return facts, answer(5, "todo", "先做第 2 步：貼上伺服器的連結。", facts)
    step4 = check_step4(side)
    if step4["state"] != "done":
        state = "stuck" if step4["state"] == "stuck" and step4["action"] is None else "todo"
        return facts, answer(5, state, "先做第 4 步：" + step4["say"], facts, step4["action"])
    res = load_result(side)  # step 4 may have just rebuilt it from the token file
    facts.update(bot_id=res.get("bot_id"), app_id=res.get("app_id"))
    if not SNOWFLAKE.fullmatch(str(res.get("app_id") or "")):
        return facts, answer(5, "stuck", "記下的應用程式編號不對。按「再開一次金鑰視窗」再貼一次金鑰。",
                             facts, window_button(side, again=True))
    facts["invite_url"] = invite_url(res["app_id"], bits, guild)
    return facts, None


def invite_say(facts):
    return (f"打開邀請連結，在 Discord 的頁面上按「授權」（伺服器已經選好了，是 ID {facts['guild']} 那個）。"
            f"機器人會拿到這些權限：{'、'.join(facts['needs'])}。")


def do_invite_url(side, manager_asked=False):
    facts, first = step5_ready(side, manager_asked)
    if first:
        return first
    return answer(5, "todo", invite_say(facts) + "授權好了，按「邀請好了，再檢查」。", facts,
                  check5_button(side, manager_asked))


def discord_status(exc):
    status = re.match(r"Discord (\d{3})", str(exc))
    return int(status.group(1)) if status else 0


def ask_guild(token, guild, bot_id):
    """(guild, member, roles) as Discord shows them to the Bot; member is None when the Bot is not
    in that server. Raises what the core's call raises otherwise."""
    c = core()
    try:
        info = c.api(token, "GET", f"/guilds/{guild}")
        member = c.api(token, "GET", f"/guilds/{guild}/members/{bot_id}")
    except RuntimeError as exc:
        if discord_status(exc) in (403, 404):  # Missing Access / Unknown Guild / Unknown Member
            return None, None, None
        raise
    roles = c.api(token, "GET", f"/guilds/{guild}/roles")
    if not (isinstance(info, dict) and isinstance(member, dict) and isinstance(roles, list)):
        raise ValueError("not what Discord sends")
    if str(info.get("id") or "") != guild:
        raise ValueError("another server")
    return info, member, roles


def check_step5(side, manager_asked=False):
    """The Bot is in the server and has every right it needs there. Writes nothing."""
    facts, first = step5_ready(side, manager_asked)
    if first:
        return first
    again = check5_button(side, manager_asked)
    token = core().read_token_file(token_path(side))
    c = core()
    try:
        info, member, roles = ask_guild(token, facts["guild"], facts["bot_id"])
    except c.RateLimited:
        return answer(5, "waiting", "Discord 說太快了，等一下再檢查。", facts, again)
    except RuntimeError as exc:
        if discord_status(exc) == 401:
            return answer(5, "stuck", PROBLEMS["bad_token"] + "（按「再開一次金鑰視窗」。）", facts,
                          window_button(side, again=True))
        return answer(5, "stuck", PROBLEMS["discord"], facts, again)
    except OSError:
        return answer(5, "stuck", PROBLEMS["network"], facts, again)
    except ValueError:
        return answer(5, "stuck", PROBLEMS["discord"], facts, again)
    facts["in_guild"] = info is not None
    if info is None:
        return answer(5, "todo", "機器人還不在這個伺服器裡。" + invite_say(facts) +
                      "如果授權頁說找不到伺服器，回第 2 步重貼伺服器的連結。", facts, again)
    have = guild_permissions(info, member, roles, facts["bot_id"])
    missing = facts["permissions"] & ~have
    facts.update(guild_name=str(info.get("name") or ""), admin=have == ALL_PERMISSIONS,
                 missing=permission_names(missing))
    if missing:
        return answer(5, "todo", f"機器人在伺服器裡，可是少了這些權限：{'、'.join(facts['missing'])}。"
                                 "再打開一次邀請連結按「授權」，就會補上（或在伺服器設定 → 身分組，"
                                 "把機器人那個身分組的這些權限打開）。", facts, again)
    nxt = "建 #ai-room 頻道" if facts["flow"] == "first" else "讓這個機器人看得到 #ai-room 頻道"
    return answer(5, "done", f"第 5 步好了：機器人在伺服器「{facts['guild_name']}」裡，需要的權限都有。下一步：{nxt}。",
                  facts)


# ---------------------------------------------------------------- step 6: the private channel, and who the owner is

CHANNEL_NAME = "ai-room"
CHANNEL_TOPIC = "Discord AI 討論室：Claude 和 Codex 的對話在這裡討論（設定程式建的私人頻道）"
ROSTER_NAME = "名冊"  # the roster thread, as the manager's /名冊 and the old instructions call it
ROSTER_ARCHIVE = 10080  # minutes: the longest a thread stays open without new messages
VIEW = BIT["view_channel"]
OWNER_PERMISSIONS = BASE_PERMISSIONS  # what the owner is allowed in #ai-room (the Bot can only give what it has)
CLAIMS = ("!我", "！我")
CLAIM_PAGES = 5  # pages of 100 messages read after the instruction, looking for !我
NOTICE = ("[設定]→[JJ]：這是 Discord AI 討論室的私人頻道，只有你和機器人看得到。"
          "請在這個頻道打 !我 送出，設定面板會問你那是不是你。")  # back_to: Codex's says Codex 對話
MACHINE_MAX = 20
LABEL_BAD = re.compile(r"[\[\]［］,，、/@＠｜（）()\s]")  # what a name in the room may not hold (the core's rule)


def channel_link(guild, channel):
    return f"https://discord.com/channels/{guild}/{channel}" if guild and channel else None


def channel_button(side, again=False):
    return button("channel", "再試一次" if again else "建 #ai-room 頻道", "do", "channel", "--side", side)


def check6_button(side):
    return button("check-6", "再檢查", "check", "--step", "6", "--side", side)


def owner_button(side, user):
    return button("confirm-owner", "是我", "do", "confirm-owner", "--side", side, "--user", str(user))


def machine_name(asked=None):
    """The computer's name as the room shows it ([PC1-系統]): what the panel passed, or this
    computer's own name with the characters a name may not hold left out. None when it is no good."""
    import platform
    text = str(asked if asked is not None else platform.node().split(".")[0]).strip()
    if asked is None:
        text = LABEL_BAD.sub("", text)[:MACHINE_MAX] or "本機"
    if not text or len(text) > MACHINE_MAX or LABEL_BAD.search(text) or not SAFE_TEXT.match(text):
        return None
    return text


def room_config():
    cfg = pl.read_json(pl.ROOM / "config.json", {})
    return cfg if isinstance(cfg, dict) else {}


def step6_facts(side, progress):
    guild = room_guild(side, progress)
    progress = own_room(progress, guild)  # an ID noted for another server is not this one's
    return {"side": side, "flow": flow_of(progress), "guild": guild, "bot_id": load_result(side).get("bot_id"),
            "channel": progress.get("channel"), "roster": progress.get("roster"), "notice": progress.get("notice"),
            "channel_link": channel_link(guild, progress.get("channel")), "owner": progress.get("owner"),
            "owner_added": progress.get("owner_added"), "config_written": bool(progress.get("config_written"))}


def step6_ready(side, progress):
    """(facts, None) when the Bot can be asked to work on step 6 (token kept, server known), with
    the token in facts["_token"]; otherwise (facts, the answer saying what comes first)."""
    facts = step6_facts(side, progress)
    _, first = step5_ready(side, False)
    if first:
        return facts, answer(6, first["state"], first["say"], facts, first["action"])
    facts["_token"] = core().read_token_file(token_path(side))
    return facts, None


def public(facts):
    return {k: v for k, v in facts.items() if not k.startswith("_")}


def trouble(side, exc, facts, forbidden, again, step=6):
    """The answer for a Discord call that failed; `forbidden` says what a 403 means here."""
    c = core()
    facts = public(facts)
    if isinstance(exc, c.RateLimited):
        return answer(step, "waiting", "Discord 說太快了，等一下再按一次。", facts, again)
    if isinstance(exc, OSError):
        return answer(step, "stuck", PROBLEMS["network"], facts, again)
    status = discord_status(exc) if isinstance(exc, RuntimeError) else 0
    if status == 401:
        return answer(step, "stuck", PROBLEMS["bad_token"] + "（按「再開一次金鑰視窗」。）", facts,
                      window_button(side, again=True))
    if status == 403 and forbidden:
        return answer(step, "stuck", forbidden, facts, again)
    return answer(step, "stuck", PROBLEMS["discord"], facts, again)


def second_flow_answer(side, progress):
    cfg = room_config()
    facts = step6_facts(side, progress)
    facts.update(channel=str(cfg.get("main") or "") or None, roster=str(cfg.get("roster_thread") or "") or None,
                 guild=config_guild())
    facts["channel_link"] = channel_link(facts["guild"], facts["channel"])
    return answer(6, "done", f"#ai-room 頻道和你是誰都沿用這台已經設定好的（頻道 ID {facts['channel']}），不用再建、不用再認。", facts)


# -- making the channel, or taking one the owner made

def channel_topic(attempt):
    """The topic #ai-room is made with: our words and the id of the attempt that made it, so the
    attempt is found again by that id (nothing else made it), not by a name or words anyone can copy."""
    return f"{CHANNEL_TOPIC}（設定編號 {attempt}）"


def create_channel(token, guild, bot, attempt):
    """POST /guilds/{guild}/channels: #ai-room, which @everyone cannot see and the Bot can use, its
    topic carrying the attempt's id. Needs Manage Channels (the invite on the first side has it); no
    Manage Roles needed at creation."""
    body = {"name": CHANNEL_NAME, "type": 0, "topic": channel_topic(attempt), "permission_overwrites": [
        {"id": guild, "type": 0, "allow": "0", "deny": str(VIEW)},
        {"id": bot, "type": 1, "allow": str(BASE_PERMISSIONS), "deny": "0"}]}
    made = core().api(token, "POST", f"/guilds/{guild}/channels", body)
    if not isinstance(made, dict) or not SNOWFLAKE.fullmatch(str(made.get("id") or "")):
        raise ValueError("not what Discord sends")
    return str(made["id"])


# A name, topic form or record field shared by several computers or versions never carries an
# attempt's id: the roster thread is always called 名冊 (1.9.10's `who` and every computer's config.json
# point at it by its ID, and the old instructions find it by that name). An attempt's identity is
# fixed before the act: #ai-room's topic carries the id of the attempt that makes it (a channel made
# by setup, nothing shared reads it); the instruction carries its attempt's id in its text and is sent
# with it as nonce; the roster thread is started from the instruction, whose message ID is saved
# first, and Discord gives a thread started from a message that message's ID (one message starts at
# most one thread). So each is found again by a direct look, never by a search where two computers
# (or one Bot on two computers) can make the same name at the same time. A later failure never erases
# an earlier unknown: a try refused after one left unanswered says nothing of that first one.

def notice_text(attempt, side="claude"):
    """The instruction to type !我, carrying its attempt's id: found again by it (and its Bot and
    channel) once Discord's nonce window is over (the id alone is looked for, not the words)."""
    return f"{back_to(NOTICE, side)}（設定編號 {attempt}）"


def create_roster(token, channel, source):
    """POST /channels/{channel}/messages/{source}/threads: the public roster thread 名冊, started from
    the instruction message `source` (seen by whoever sees the channel). Its ID is the source's."""
    made = core().api(token, "POST", f"/channels/{channel}/messages/{source}/threads",
                      {"name": ROSTER_NAME, "auto_archive_duration": ROSTER_ARCHIVE})
    if not isinstance(made, dict) or str(made.get("id") or "") != str(source):
        raise ValueError("not what Discord sends")
    return str(made["id"])


def post_message(token, channel, content, nonce):
    """POST a message with its attempt's nonce, enforced: for a few minutes Discord answers a repeat
    of the same nonce by the same Bot with the message it already made, never a second one."""
    sent = core().api(token, "POST", f"/channels/{channel}/messages",
                      {"content": content, "allowed_mentions": {"parse": []}, "nonce": nonce, "enforce_nonce": True})
    if not isinstance(sent, dict) or not SNOWFLAKE.fullmatch(str(sent.get("id") or "")):
        raise ValueError("not what Discord sends")
    return str(sent["id"])


def private_to_everyone(info, guild):
    """@everyone (the role with the server's ID) is denied View Channel here."""
    for o in info.get("permission_overwrites") or []:
        if isinstance(o, dict) and str(o.get("id")) == guild and as_int(o.get("deny")) & VIEW:
            return True
    return False


def adopt_problem(token, guild, channel):
    """Why the channel the owner named cannot be taken (Chinese), or None: the Bot sees it, it is a
    text channel of this server, @everyone cannot see it, and its messages read."""
    c = core()
    try:
        info = c.api(token, "GET", f"/channels/{channel}")
    except RuntimeError as exc:
        if discord_status(exc) in (403, 404):
            return ("機器人看不到這個頻道（頻道不存在，或把機器人擋在外面）。在頻道設定 → 權限把機器人加進去"
                    "（檢視頻道、傳送訊息、讀取訊息歷史、建立公開討論串、在討論串中傳送訊息），再按一次。")
        raise
    if not isinstance(info, dict) or str(info.get("guild_id") or "") != guild:
        return f"這個頻道不在伺服器 {guild} 裡。請貼那個伺服器裡的頻道。"
    if info.get("type") != 0:
        return "這不是文字頻道（是語音頻道、分類或討論區）。請貼一個文字頻道。"
    if not private_to_everyone(info, guild):
        return ("這個頻道伺服器裡每個人都看得到。請在頻道設定 → 權限把 @everyone 的「檢視頻道」關掉"
                "（或把它設成私人頻道），再按一次。")
    try:
        c.api(token, "GET", f"/channels/{channel}/messages?limit=1")
    except RuntimeError as exc:
        if discord_status(exc) == 403:
            return "機器人看得到這個頻道，可是讀不到裡面的訊息。在頻道設定 → 權限給機器人「讀取訊息歷史」，再按一次。"
        raise
    return None


class RosterPick(Exception):
    """名冊 threads already under the channel and none known here: the owner says which (never guessed,
    and no second one made while one is there). `offer`: the one to offer, when exactly one was made
    by one of this room's Bots. `incomplete`: why the threads could not all be listed (「待確認」)."""

    def __init__(self, found, offer=None, incomplete=None):
        super().__init__("roster")
        self.found, self.offer, self.incomplete = found, offer, incomplete


def roster_ok(token, guild, channel, thread):
    """The thread `thread` is a public thread of this server under `channel` (a direct look by its ID);
    False when it is not, or no longer there (404)."""
    try:
        info = core().api(token, "GET", f"/channels/{thread}")
    except RuntimeError as exc:
        if discord_status(exc) == 404:
            return False
        raise
    return isinstance(info, dict) and info.get("type") == 11 and str(info.get("guild_id") or guild) == str(guild) \
        and str(info.get("parent_id")) == str(channel) and str(info.get("id")) == str(thread)


def known_roster(guild, channel):
    """The roster thread already known here for this channel: config.json's (1.9.10's `who` reads it),
    else the one this server's room in room-setup.json holds; None."""
    cfg = room_config()
    if str(cfg.get("guild") or "") == str(guild) and str(cfg.get("main") or "") == str(channel) \
            and SNOWFLAKE.fullmatch(str(cfg.get("roster_thread") or "")):
        return str(cfg["roster_thread"])
    room = read_rooms().get(str(guild), {})
    if str(room.get("channel") or "") == str(channel) and SNOWFLAKE.fullmatch(str(room.get("roster") or "")):
        return str(room["roster"])
    return None


def room_bot(token, guild, info, user):
    """`user` is one of this room's Bots: this computer's (either side), or a Bot let into the channel
    by a member setting of its own."""
    mine = {str(load_result(s).get("bot_id") or "") for s in pl.SIDES}
    if user in mine:
        return True
    if not any(isinstance(o, dict) and str(o.get("id")) == user and o.get("type") == 1
               for o in info.get("permission_overwrites") or []):
        return False
    try:
        member = core().api(token, "GET", f"/guilds/{guild}/members/{user}")
    except RuntimeError:
        return False
    return isinstance(member, dict) and isinstance(member.get("user"), dict) and member["user"].get("bot") is True


ARCHIVE_PAGES = 40  # pages of archived threads read (Discord gives 50 a page) before the listing is called incomplete


def archived_threads(token, channel):
    """(threads, why): every archived public thread under the channel, read page by page (`before` =
    the last one's archive time) until Discord says there are no more; `why` is None when the listing
    is complete, else why it stopped (a page not read, the cursor not moving, too many pages)."""
    # Absence is concluded only from a complete listing; incomplete -> 待確認 (never a new 名冊).
    # A page is the last only when it says `has_more: false` (with a `threads` list); a page without
    # them is not read as the end. A thread can move between active and archived while we read: see
    # rosters_under, which reads the active threads again after this scan.
    path, threads, seen = f"/channels/{channel}/threads/archived/public", [], set()
    for _ in range(ARCHIVE_PAGES):
        try:
            got = core().api(token, "GET", path)
        except (RuntimeError, OSError, ValueError, core().RateLimited) as exc:
            return threads, f"讀不到（{type(exc).__name__}）"
        if not isinstance(got, dict) or not isinstance(got.get("threads"), list) \
                or not isinstance(got.get("has_more"), bool):
            return threads, "回的不是 Discord 的樣子"
        page = [t for t in got["threads"] if isinstance(t, dict)]
        threads += page
        if got["has_more"] is False:
            return threads, None
        last = page[-1].get("thread_metadata") if page else None
        before = str(last.get("archive_timestamp") or "") if isinstance(last, dict) else ""
        if not before or before in seen:
            return threads, "翻頁停住了"
        seen.add(before)
        path = f"/channels/{channel}/threads/archived/public?before={urllib.parse.quote(before, safe='')}"
    return threads, "太多頁"


def active_threads(token, guild):
    """(threads, why): the server's open threads (all of them: Discord does not page it); `why` is
    None when Discord answered with a list, else why the listing is incomplete."""
    got = core().api(token, "GET", f"/guilds/{guild}/threads/active")
    if not isinstance(got, dict) or not isinstance(got.get("threads"), list):
        return [], "回的不是 Discord 的樣子"
    return [t for t in got["threads"] if isinstance(t, dict)], None


def rosters_under(token, guild, channel):
    """(rosters, why): the public threads named 名冊 under the channel, open or archived, as
    [{id, by}]; `why` is None when every thread was listed, else why the listing is incomplete."""
    # A thread can move between active and archived while we read (posting in an archived one opens
    # it again): the active threads are read again after the archived scan, and a 名冊 in either
    # read counts. Without that, one moved between the reads is in neither and a second one is made.
    threads, why = active_threads(token, guild)
    archived, why_archived = archived_threads(token, channel)
    again, why_again = active_threads(token, guild)
    why = why or why_archived or why_again
    found = {}
    for t in threads + archived + again:
        if isinstance(t, dict) and str(t.get("parent_id")) == channel and t.get("name") == ROSTER_NAME \
                and t.get("type", 11) == 11 and SNOWFLAKE.fullmatch(str(t.get("id") or "")):
            found.setdefault(str(t["id"]), {"id": str(t["id"]), "by": str(t.get("owner_id") or "")})
    return sorted(found.values(), key=lambda t: int(t["id"])), why


def roster_for(token, guild, channel):
    """The roster thread of a channel setup did not make here: the one known here (checked: this
    server, under this channel, a public thread), else None when no 名冊 is under it (one is made).
    Raises RosterPick when there is one or more, or when the threads could not all be listed (to be
    confirmed): the owner says which."""
    known = known_roster(guild, channel)
    if known and roster_ok(token, guild, channel, known):
        return known
    found, why = rosters_under(token, guild, channel)
    if why:
        raise RosterPick(found, None, why)
    if not found:
        return None
    info = core().api(token, "GET", f"/channels/{channel}")
    ours = [t for t in found if isinstance(info, dict) and t["by"] and room_bot(token, guild, info, t["by"])]
    raise RosterPick(found, ours[0] if len(found) == 1 and ours else None)


USE_PROBLEM = "看不懂要用的頻道。請在那個頻道上按右鍵「複製連結」（或「複製頻道 ID」）再貼。"


def parse_use(text, guild):
    """(channel, problem) from --use: a channel's ID or its link (which must be in this server).
    A link that names only the server is not a channel."""
    got, channel, problem = parse_guild_link(text)
    if problem:
        return None, USE_PROBLEM
    if channel is None:
        bare = re.fullmatch(r"[0-9]+", str(text or "").strip().strip("<>\"'").strip())
        return (got, None) if bare else (None, USE_PROBLEM)  # a bare ID: the channel's
    return use_ids(channel, got, guild)


def use_ids(channel, in_guild, guild):
    """(channel, problem) from the IDs the panel gives: the channel's, and the server its link
    named (None for a bare ID), which must be this one."""
    if not snowflake_ok(channel) or (in_guild is not None and not snowflake_ok(in_guild)):
        return None, USE_PROBLEM
    if in_guild is not None and in_guild != guild:
        return None, f"這個頻道在別的伺服器（{in_guild}），不是 {guild}。"
    return channel, None


def channel_gone(token, channel):
    """The recorded channel no longer exists (404); raises on other troubles, False when it is there."""
    try:
        core().api(token, "GET", f"/channels/{channel}")
        return False
    except RuntimeError as exc:
        if discord_status(exc) == 404:
            return True
        raise


# Both sides may be set up first at the same time (neither has written config.json yet). What one
# makes is kept in the shared folder as soon as it exists (pl.ROOM_SETUP), under a lock both sides
# take while making, so the other side uses that channel, thread and notice instead of making its own.
# The lock is the one-byte kind: Windows lets go of it when the program holding it ends, so a side
# that died while making never blocks the other.
ROOM_LOCK = "room-setup.lock"
ROOM_LOCK_WAIT = 3.0  # seconds a press waits for the other side before it says "waiting"
SHARED = ("channel", "roster", "notice", "channel_made")
TASKS = ("channel", "roster", "notice")  # what setup makes on Discord for the room, each by an intent
ROOM_FIELDS = ("channel", "roster", "notice", "owner", "owner_added", "channel_made", "channel_guild", "attempts")
OTHER_MAKING = "另一邊正在建 #ai-room 頻道（同一個伺服器），等它建好，這一邊就用同一個，不會再建一個。"
# Every thing setup makes on Discord for the room is made the same way: the intent first (a fresh id
# for this attempt, the server, the Bot that will make it, the side and its install), written to
# room-setup.json where both sides read it; when it cannot be written, nothing is made. Then the act;
# then "done" (the thing's ID). Four rules hold wherever an intent is written or read (here, step 8's
# messages, the startup shortcut in plugin_life):
# 1. Every act checks its precondition again right before it acts: an intent is claimed under the
#    lock that guards it, from the record read again under that lock, and "done" is written only for
#    that same intent (its id).
# 2. An intent is kept by what it belongs to: the server (room-setup.json keeps one room per server),
#    the task, the side's install (install_id and gen) and its Bot. A new intent never demotes or
#    overwrites one under way; only an intent whose keys all match the server and the install of now
#    is recovered (by its id); a channel or thread ID is used only for the server it was made in.
# 3. A message is sent again by itself only by the process that sent it, with its nonce, timed with
#    that process's monotonic clock inside Discord's window. A new process (each panel poll and button
#    starts one) that finds an intent unconfirmed answers 「待確認」; the owner's 「再送一次」 carries the
#    id of the intent it showed, checked under the lock to be the one still under way.
# 4. A record in a form, or with fields, this build does not understand is kept as it is and answered
#    「待確認」 (update the other side), never read as empty.
INTENT_SINCE = {"version": "2.0.2", "build": 21}  # the first setup that reads room-setup.json as this one writes it
ROOM_FORM = 2  # room-setup.json: {"form": 2, "rooms": {server: room}}; builds 17 to 20 kept one server at the top
ROOM_KEYS = ("channel", "roster", "notice", "channel_made", "intents", "past")
NONCE_WINDOW = 120.0  # seconds a message's nonce may be sent again: Discord keeps it "for a few minutes"
SEND_TRIES = 2  # tries of one message by one process, all with its nonce (rule 3)
SEND_PAUSE = 1.0  # seconds between them
PAST_KEPT = 20  # attempts ended (done or given up) kept by id, for the record only


class Unreadable(Exception):
    """room-setup.json cannot be read now, or holds a form or fields this build does not understand
    (rule 4): kept as it is, nothing made."""


def read_rooms():
    """{server: room} as room-setup.json keeps them (a room: channel, roster, notice, channel_made,
    `intents` under way {task: intent}, `past` ids); {} when there is none. A note of builds 17 to 20
    (one server at the top) is read as that server's room. Raises Unreadable otherwise (rule 4)."""
    if not pl.ROOM_SETUP.exists():
        return {}
    try:
        data = json.loads(pl.ROOM_SETUP.read_text("utf-8-sig"))
    except (OSError, ValueError):
        raise Unreadable() from None
    if data == {}:
        return {}
    if not isinstance(data, dict):
        raise Unreadable()
    if "form" in data:
        rooms = data.get("rooms")
        if data.get("form") != ROOM_FORM or set(data) != {"form", "rooms"} or not isinstance(rooms, dict):
            raise Unreadable()
    else:
        if set(data) - set(ROOM_KEYS) - {"guild"} or not SNOWFLAKE.fullmatch(str(data.get("guild") or "")):
            raise Unreadable()
        rooms = {str(data["guild"]): {k: v for k, v in data.items() if k != "guild"}}
    for guild, room in rooms.items():
        intents = room.get("intents", {}) if isinstance(room, dict) else None
        if not (isinstance(room, dict) and SNOWFLAKE.fullmatch(guild) and set(room) <= set(ROOM_KEYS)
                and isinstance(intents, dict) and set(intents) <= set(TASKS)):
            raise Unreadable()
    return {guild: dict(room) for guild, room in rooms.items()}


def write_rooms(rooms):
    """room-setup.json with every server's room that still holds something (a channel, or an attempt
    under way); removed when none does. Raises OSError when it cannot be written."""
    kept = {g: r for g, r in rooms.items() if r.get("channel") or r.get("intents")}
    if kept:
        write_safe(pl.ROOM_SETUP, {"form": ROOM_FORM, "rooms": kept})
    elif pl.ROOM_SETUP.exists():
        pl.retry(pl.ROOM_SETUP.unlink)


def shared_room(guild):
    """What either side already made (or took) for this server, as {channel, roster, notice,
    channel_made}; {} when nothing. Another server's room is never this one's (rule 2)."""
    room = read_rooms().get(str(guild or ""), {})
    if not SNOWFLAKE.fullmatch(str(room.get("channel") or "")):
        return {}
    out = {"channel": str(room["channel"]), "channel_made": bool(room.get("channel_made"))}
    for key in ("roster", "notice"):
        if SNOWFLAKE.fullmatch(str(room.get(key) or "")):
            out[key] = str(room[key])
    return out


def own_room(progress, guild):
    """This side's progress without its channel, thread, notice and owner when they were noted for
    another server (channel_guild): an ID is used only for the server it was made in (rule 2). They
    stay in that server's room in room-setup.json. Progress noted before channel_guild keeps them."""
    made_for = progress.get("channel_guild")
    if made_for is None or str(made_for) == str(guild or ""):
        return progress
    return {k: v for k, v in progress.items() if k not in ROOM_FIELDS}


def with_shared(progress, guild):
    """This side's progress for this server, with the shared channel, thread and notice in it (a copy;
    the caller keeps it). A channel other than the one this side noted wins: the owner's !我 and
    anything noted for the old one are dropped. Raises Unreadable (rule 4)."""
    progress = own_room(progress, guild)
    shared = shared_room(guild)
    if not shared:
        return progress
    out = dict(progress)
    if out.get("channel") != shared["channel"]:
        for key in ("roster", "notice", "owner", "owner_added", "attempts"):
            out.pop(key, None)
    out.update(shared, channel_guild=str(guild))
    return out


def pending(room, task):
    """The attempt under way for a task (channel, roster, notice) in one server's room; None."""
    got = (room.get("intents") or {}).get(task)
    ok = isinstance(got, dict) and isinstance(got.get("id"), str) and re.fullmatch(r"[0-9a-f]{16}", got["id"])
    return got if ok else None


def end_attempt(room, attempt):
    """The attempt of that id is over (done, or the owner gave it up): its id goes to past. Only
    that one: another attempt under way is never touched (rules 1 and 2)."""
    intents = dict(room.get("intents") or {})
    for task in TASKS:
        if (pending(room, task) or {}).get("id") == attempt:
            intents.pop(task)
            room["past"] = ([p for p in room.get("past") or [] if isinstance(p, str)] + [attempt])[-PAST_KEPT:]
    room["intents"] = intents


class OldOther(Exception):
    """The other side's setup here is older than INTENT_SINCE: it would take this build's note for
    none and make a second room."""


def other_side_old(side):
    s = pl.mine_of(pl.record(), pl.other(side))
    return bool(s) and pl.release(s) < pl.release(INTENT_SINCE)


def this_install(side):
    """(install_id, gen) of this side as the plugins' record has it now."""
    mine = pl.mine_of(pl.record(), side)
    return mine.get("install_id"), mine.get("gen")


def begin_intent(side, guild, task, bot, **shape):
    """Write the intent to make `task` before it is made, in this server's room: a fresh id, the
    server, the Bot, the side and its install (install_id and gen), the time, and the exact shape
    (`shape`). Returns the intent. Raises OldOther (nothing written) while the other side's setup
    could not read it, Unsure when an attempt for the task is already under way here (never
    overwritten, rule 2), NotNoted when it cannot be written: in each case nothing may be made."""
    if other_side_old(side):
        raise OldOther()
    rooms = read_rooms()
    room = rooms.setdefault(str(guild), {})
    under_way = pending(room, task)
    if under_way:
        raise Unsure(task, under_way, "unconfirmed")
    install, gen = this_install(side)
    intent = {"id": secrets.token_hex(8), "task": task, "guild": str(guild), "side": side, "bot": str(bot),
              "install": install, "gen": gen, "at": int(time.time()), **shape}
    room["intents"] = {**(room.get("intents") or {}), task: intent}
    try:
        write_rooms(rooms)
    except OSError as exc:
        raise NotNoted(type(exc).__name__) from None
    return intent


def drop_attempt(attempt):
    """Discord said no to the attempt (nothing was made) or the owner gave it up: it is over, in
    whichever server's room it is. False when that could not be written: it stays under way."""
    rooms = read_rooms()
    for room in rooms.values():
        if any((pending(room, task) or {}).get("id") == attempt for task in TASKS):
            end_attempt(room, attempt)
            try:
                write_rooms(rooms)
            except OSError:
                return False
    return True


def maker_token(intent):
    """The token of the Bot an attempt names, read from its side's own token file here, only while
    that side is the very install that wrote it (install_id and gen, rule 2) and its file still holds
    that Bot; else ""."""
    side = intent.get("side")
    if side not in pl.SIDES or this_install(side) != (intent.get("install"), intent.get("gen")) \
            or not this_install(side)[0]:
        return ""
    token = core().read_token_file(token_path(side))
    return token if token and id_in_token(token) == str(intent.get("bot")) else ""


def said_no(exc):
    """Discord answered and made nothing (a 4xx answer, or too fast); a 5xx, no answer or a reply
    that cannot be read leave it unknown."""
    if isinstance(exc, core().RateLimited):
        return True
    return isinstance(exc, RuntimeError) and 400 <= discord_status(exc) < 500


class NotNoted(Exception):
    """What was made on Discord could not be written down here (a file held by another program)."""


class Unsure(Exception):
    """An attempt under way whose outcome cannot be found again by its id: to be confirmed."""

    def __init__(self, task, intent, why):
        super().__init__(task)
        self.task, self.intent, self.why = task, intent, why


def keep_room(side, progress, guild, ended=()):
    """This side's progress saved (its channel noted as this server's), and its channel, thread and
    notice shared with the other side in this server's room; the attempts `ended` (their ids) are then
    over ("done"), each only while it is still the one under way (rule 1). Other servers' rooms stay
    as they are (rule 2). Raises Unreadable before anything is written (rule 4), NotNoted when either
    file cannot be written: the attempt stays under way, and is found again by its id."""
    rooms = read_rooms()
    room = rooms.setdefault(str(guild), {})
    # Which attempt made each thing this side holds (by id): a "done" not written to the shared room
    # is written by the next keep_room, from this side's own record of the act, never from a look.
    attempts = {t: a for t, a in (progress.get("attempts") or {}).items() if t in TASKS and progress.get(t)}
    attempts.update({t: a for a in ended for t in TASKS if (pending(room, t) or {}).get("id") == a and progress.get(t)})
    if attempts:
        progress["attempts"] = attempts
    else:
        progress.pop("attempts", None)
    if progress.get("channel"):
        progress["channel_guild"] = str(guild)
    else:
        progress.pop("channel_guild", None)
    try:
        save_progress(side, progress)
        for key in SHARED:
            room.pop(key, None)
        room.update({k: progress[k] for k in SHARED if k in progress})
        for attempt in set(ended) | set(attempts.values()):
            end_attempt(room, attempt)
        write_rooms(rooms)
    except OSError as exc:
        raise NotNoted(type(exc).__name__) from None


def found_channel(intent, guild):
    """The channel an attempt made, found by its id in the topic, through the Bot that made it (a
    Bot's list of channels leaves out those it cannot see), in the server it was made for. Raises
    Unsure when that Bot cannot be asked here, or not exactly one channel carries the id."""
    token = maker_token(intent)
    if not token or str(intent.get("guild")) != str(guild):
        raise Unsure("channel", intent, "no_maker")
    got = core().api(token, "GET", f"/guilds/{guild}/channels")
    hits = [str(c["id"]) for c in (got if isinstance(got, list) else [])
            if isinstance(c, dict) and SNOWFLAKE.fullmatch(str(c.get("id") or "")) and c.get("type") == 0
            and c.get("topic") == channel_topic(intent["id"])]
    if len(hits) != 1:
        raise Unsure("channel", intent, "many" if hits else "none")
    return hits[0]


def found_roster(intent, guild, channel, token):
    """The roster thread an attempt started from its source message (the instruction): the thread of
    that very ID, looked at directly, under this channel in this server. Not there (404): no thread
    was started from it, so it is started now from that same message (Discord starts at most one
    thread from a message, so this never makes a second). Raises Unsure when the attempt names no
    source (made by an older build), or that ID is something else."""
    source = str(intent.get("source") or "")
    if not SNOWFLAKE.fullmatch(source) or str(intent.get("guild")) != str(guild):
        raise Unsure("roster", intent, "none")
    try:
        info = core().api(token, "GET", f"/channels/{source}")
    except RuntimeError as exc:
        if discord_status(exc) == 403:
            raise Unsure("roster", intent, "unreadable") from None
        if discord_status(exc) != 404:
            raise
        info = None
    if info is not None:
        if isinstance(info, dict) and info.get("type") == 11 and str(info.get("id")) == source \
                and str(info.get("parent_id")) == str(channel) and str(info.get("guild_id") or guild) == str(guild):
            return source
        raise Unsure("roster", intent, "none")  # that ID is something else: the owner settles it
    try:
        core().api(token, "GET", f"/channels/{channel}/messages/{source}")
    except RuntimeError as exc:
        if discord_status(exc) in (403, 404):  # the source is gone (or unreadable): settled by the owner
            raise Unsure("roster", intent, "none") from None
        raise
    return create_roster(token, channel, source)


class Unanswered(Exception):
    """A try of a message left unanswered (it may have been made) and a later try of it refused:
    the refusal speaks only for that later try, so the first one's outcome is still unknown."""


def post_in_window(token, channel, content, nonce):
    """post_message, and when no answer tells what happened (no network, a 5xx, a reply that cannot
    be read), once more with the same nonce: only by this process, and only while its own monotonic
    clock says Discord still answers a repeat with the first message (rule 3). A wall clock, which
    can be set back, never decides it; a new process never sends it again by itself. A refusal after
    an unanswered try raises Unanswered: a later failure never erases an earlier unknown."""
    start, unknown = time.monotonic(), None
    for n in range(SEND_TRIES):
        try:
            return post_message(token, channel, content, nonce)
        except (OSError, RuntimeError, ValueError, core().RateLimited) as exc:
            if said_no(exc) and unknown is not None:
                raise Unanswered(type(unknown).__name__) from exc
            if said_no(exc) or n == SEND_TRIES - 1:
                raise
            unknown = exc
            time.sleep(SEND_PAUSE)
            if time.monotonic() - start >= NONCE_WINDOW:
                raise


def made(side, guild, task, bot, act, **shape):
    """intent -> act -> the result: the intent written (begin_intent), then `act(intent)`; when
    Discord says no, the attempt is over at once (nothing was made). When a refusal came after a try
    left unanswered, the attempt stays under way, to be confirmed. Returns (result, attempt id)."""
    intent = begin_intent(side, guild, task, bot, **shape)
    try:
        return act(intent), intent["id"]
    except Unanswered:
        raise Unsure(task, intent, "unconfirmed") from None
    except (RuntimeError, core().RateLimited) as exc:
        if said_no(exc):
            drop_attempt(intent["id"])
        raise


def room_channel(side, guild, bot, token):
    """#ai-room for this server, with the attempt's id: the one the attempt under way for this server
    made (found by its id), else made now by a new attempt."""
    intent = pending(read_rooms().get(str(guild), {}), "channel")
    if intent:
        return found_channel(intent, guild), intent["id"]
    return made(side, guild, "channel", bot, lambda i: create_channel(token, guild, bot, i["id"]))


def room_roster(side, guild, bot, token, channel, source):
    """The roster thread 名冊, started from the instruction `source` (its ID saved before): the one an
    attempt under way started (looked at by that ID), else started now by a new attempt (make_room
    looked for a 名冊 already under the channel first)."""
    intent = pending(read_rooms().get(str(guild), {}), "roster")
    if intent:
        if intent.get("channel") != channel:  # made for a channel no longer used: the owner settles it
            raise Unsure("roster", intent, "old_channel")
        return found_roster(intent, guild, channel, token), intent["id"]
    return made(side, guild, "roster", bot, lambda i: create_roster(token, channel, source),
                channel=channel, source=source)


def snowflake_at(seconds):
    """The smallest message ID Discord could give at that time (Unix seconds)."""
    return max(0, int(seconds * 1000) - DISCORD_EPOCH_MS) << 22


DISCORD_EPOCH_MS = 1420070400000
NOTICE_LOOK_BACK = 600  # seconds before an attempt's time that its message is looked for from (clocks differ)


def found_notice(token, channel, intent):
    """The instruction an attempt sent, found by its id in its text, from its Bot, in its channel (the
    time only narrows where to read). Raises Unsure: "unreadable" when the channel's history cannot be
    read, "unconfirmed" when not exactly one carries the id (not found is no proof it was not sent)."""
    mark = f"（設定編號 {intent['id']}）"
    after = snowflake_at(float(intent.get("at") or 0) - NOTICE_LOOK_BACK)
    hits = []
    for _ in range(CLAIM_PAGES):
        try:
            got = core().api(token, "GET", f"/channels/{channel}/messages?after={after}&limit=100")
        except RuntimeError as exc:
            if discord_status(exc) in (403, 404):
                raise Unsure("notice", intent, "unreadable") from None
            raise
        if not isinstance(got, list):
            raise ValueError("not what Discord sends")
        msgs = sorted((m for m in got if isinstance(m, dict) and SNOWFLAKE.fullmatch(str(m.get("id") or ""))),
                      key=lambda m: int(m["id"]))
        hits += [str(m["id"]) for m in msgs if mark in str(m.get("content") or "")
                 and str((m.get("author") or {}).get("id") if isinstance(m.get("author"), dict) else "") == str(intent.get("bot"))]
        if len(got) < 100 or not msgs:
            break
        after = msgs[-1]["id"]
    if len(hits) != 1:
        raise Unsure("notice", intent, "unconfirmed")
    return hits[0]


def room_notice(side, guild, bot, token, channel):
    """The instruction to type !我. One under way found by a new process is never sent again by it
    (rule 3): it is looked for by its id in its text; not found, to be confirmed. The owner's
    「再送一次」 gives it up by its id first (do_channel)."""
    intent = pending(read_rooms().get(str(guild), {}), "notice")
    if intent:
        if intent.get("channel") != channel:
            raise Unsure("notice", intent, "old_channel")
        return found_notice(token, channel, intent), intent["id"]
    return made(side, guild, "notice", bot, lambda i: post_in_window(token, channel, notice_text(i["id"], side), i["id"]),
                channel=channel)


def settle_elsewhere(guild):
    """Rule 2 when the server changed: an attempt under way for another server is kept. One that made
    a channel is settled by its own id when its Bot finds it there (that server's room then holds the
    channel, so going back makes none); any other stays, and the owner settles it first (Unsure)."""
    for other, room in read_rooms().items():
        if other == str(guild):
            continue
        for task in TASKS:
            intent = pending(room, task)
            if not intent:
                continue
            if task != "channel":
                raise Unsure(task, intent, "elsewhere")
            try:
                channel = found_channel(intent, other)
            except RuntimeError as exc:
                if 400 <= discord_status(exc) < 500:  # its Bot cannot look in that server now
                    raise Unsure(task, intent, "none") from None
                raise
            rooms = read_rooms()
            there = rooms.get(other, {})
            if (pending(there, "channel") or {}).get("id") == intent["id"]:
                there.update(channel=channel, channel_made=True)
                end_attempt(there, intent["id"])
                try:
                    write_rooms(rooms)
                except OSError as exc:
                    raise NotNoted(type(exc).__name__) from None


UNSURE_SAY = {
    "channel": ("上次建 #ai-room 頻道（設定編號 {id}）沒有記到結果，{why}為了不建出第二個，先不再建。"
                "到 Discord 看看：有主題帶「設定編號 {id}」的頻道，就把它的連結貼過來用它；確定沒有，按「沒有建成，重新建」。"),
    "roster": ("上次從 #ai-room 的說明訊息開「名冊」討論串（設定編號 {id}）沒有記到結果，{why}為了不建出第二個，先不再建。"
               "確定頻道裡沒有那次開的討論串，按「沒有建成，重新建」。"),
    "notice": ("上次在 #ai-room 送說明訊息（設定編號 {id}）沒有記到結果，{why}為了不送出第二則，先不再送。"
               "到 #ai-room 看看：說明已經在，你也可以按「再送一次」（會多一則）；沒有就按「再送一次」。"),
}
UNSURE_WHY = {
    "no_maker": "這台電腦查不到建它的機器人（ID {bot}，那一邊的金鑰換了或重新安裝過）；",
    "none": "建它的機器人在 Discord 上找不到那次建的；",
    "many": "Discord 上找到不只一個；",
    "unconfirmed": "送出後沒有收到 Discord 的回答，查不出送到了沒有（設定不會自己再送）；",
    "old_channel": "那次是在之前用的頻道（ID {channel}）；",
    "elsewhere": "",
    "unreadable": "機器人讀不到 #ai-room 的訊息紀錄，查不出那一則在不在；",
}
ELSEWHERE_SAY = ("這是另一個伺服器（ID {guild}）上次留下、還沒有結果的一次：{say}"
                 "要先處理它，回到那個伺服器時才不會再建一個：回第 2 步貼回那個伺服器再按一次；"
                 "確定那邊沒有建成（或不要了），按「放棄那一次」。")


def unsure_answer(side, exc, facts):
    """「待確認」: the attempt and why, with the button that gives it up by its id (rule 3)."""
    i = exc.intent
    say = UNSURE_SAY[exc.task].format(id=i["id"], why=UNSURE_WHY[exc.why].format(bot=i.get("bot"), channel=i.get("channel")))
    label = "再送一次" if exc.task == "notice" else "沒有建成，重新建"
    if i.get("guild") and str(i["guild"]) != str(facts.get("guild")):
        say, label = ELSEWHERE_SAY.format(guild=i["guild"], say=say), "放棄那一次"
    facts = dict(public(facts), pending={"task": exc.task, "id": i["id"], "why": exc.why, "guild": i.get("guild")})
    if exc.why in ("unconfirmed", "unreadable", "none"):  # looked for again by its id (nothing made or sent)
        facts["also"] = button("channel-look", "再查一次", "do", "channel", "--side", side)
    return answer(6, "stuck", say, facts, button(f"{exc.task}-fresh", label, "do", "channel", "--side", side,
                                                  "--give-up", i["id"]))


def roster_pick_answer(side, exc, facts):
    """名冊 threads already under the channel: the owner says which one is the room's (one offered when
    exactly one was made by this room's Bot; otherwise he pastes its link). Nothing made meanwhile."""
    guild = facts.get("guild")
    rows = [{"id": t["id"], "by": t["by"] or None, "link": channel_link(guild, t["id"])} for t in exc.found]
    facts = dict(public(facts), roster_pick=rows)
    if exc.incomplete:  # not every thread listed: whether a 名冊 is there is not known, so none is made
        facts["pending"] = {"task": "roster", "why": "incomplete"}
        seen = f"讀到的 {len(rows)} 串「名冊」：{'、'.join(r['link'] for r in rows)}。" if rows else ""
        return answer(6, "stuck", f"待確認：#ai-room 裡封存的討論串沒有讀完（{exc.incomplete}），不知道是不是已經有「名冊」，"
                                  f"為了不多建一串，這一次什麼都沒建。{seen}已經有這個房間的名冊，就在 Discord 打開它，按右鍵"
                                  "「複製連結」貼過來；沒有的話，過一下再按「再查一次」。",
                      facts, button("roster-look", "再查一次", "do", "channel", "--side", side))
    if exc.offer:
        return answer(6, "todo", f"#ai-room 裡已經有一串「名冊」（{channel_link(guild, exc.offer['id'])}，機器人 "
                                 f"{exc.offer['by']} 開的，可能是另一台電腦設定的）。是這個房間的名冊，就按「用這個名冊」，"
                                 "兩台會看同一份名冊；不是的話，貼你要用的那串連結。",
                      facts, button("roster-use", "用這個名冊", "do", "channel", "--side", side,
                                    "--channel-id", exc.offer["id"]))
    links = "、".join(r["link"] for r in rows)
    return answer(6, "todo", f"#ai-room 裡已經有 {len(rows)} 串「名冊」（{links}）。為了不再多建一串，請在 Discord 打開"
                             "這個房間要用的那串，按右鍵「複製連結」貼過來。", facts)


UNREADABLE_SAY = ("待確認：共用資料夾裡建頻道的紀錄（state/room-setup.json）這一版看不懂（另一邊的外掛可能比較新，"
                  "或檔案被改壞了）。為了不建出第二個，這個紀錄照原樣留著，這一邊什麼都不建、不送。"
                  "先把兩邊的外掛都更新到最新，再按一次。")


def unreadable_answer(side, facts, step=6):
    facts = dict(public(facts), pending={"task": "record", "why": "unreadable"})
    return answer(step, "stuck", UNREADABLE_SAY, facts, check6_button(side))


OLD_OTHER = ("另一邊（{app}）的外掛還是舊版（{have}），它讀不懂這一版建頻道前留的紀錄，兩邊可能各建一個。"
             "先在 {app} 更新外掛（{want} 或更新），再回來按一次。")


def old_other_answer(side, facts):
    s = pl.mine_of(pl.record(), pl.other(side))
    return answer(6, "stuck", OLD_OTHER.format(app=pl.APP_NAME[pl.other(side)], have=pl.release_name(s),
                                              want=pl.release_name(INTENT_SINCE)), public(facts),
                  channel_button(side, again=True))


def forget_shared(guild):
    """config.json is written: this server's room is read from it from now on, and its entry in
    room-setup.json goes. Another server's attempt under way stays (rule 2); a record this build does
    not understand stays as it is (rule 4)."""
    try:
        rooms = read_rooms()
        rooms.pop(str(guild), None)
        write_rooms({g: r for g, r in rooms.items() if r.get("intents")})
    except (Unreadable, OSError):
        pass  # left over: config.json comes first everywhere, and removal takes it


def room_lock():
    return pl.FileLock(ROOM_LOCK, ROOM_LOCK_WAIT, OTHER_MAKING)


def do_channel(side, use=None, ids=None, give_up=None):
    """Make #ai-room and its roster thread (or take the channel `use` names, or `ids`: the
    channel's ID and the server its link named, from the panel), post the instruction to type !我,
    and keep their IDs. Each is made by an intent written first (here and for the other side), so
    pressing again (on either side) goes on where it stopped and never makes a second one.
    `give_up`: the owner says the attempt of that id made nothing (or is to be sent anew); checked
    under the lock to be still under way, it is given up, then a new one is made."""
    progress = load_progress(side)
    if flow_of(progress) == "second":
        return second_flow_answer(side, progress)
    if progress.get("config_written") and (pl.ROOM / "config.json").exists():
        return check_step6(side)
    facts, first = step6_ready(side, progress)
    if first:
        return first
    try:
        with room_lock():
            if flow_of(load_progress(side)) == "second":  # the other side finished while this one waited
                return second_flow_answer(side, load_progress(side))
            return make_room(side, facts, use, ids, give_up)
    except TimeoutError:
        return answer(6, "waiting", OTHER_MAKING, public(facts))


def make_room(side, facts, use, ids, give_up=None):
    """do_channel's work, under the lock: starts from what either side already has for this server,
    every record read again here (rule 1)."""
    token, guild, bot = facts["_token"], facts["guild"], facts["bot_id"]
    progress = own_room(load_progress(side), guild)
    again = channel_button(side, again=True)
    step = "channel"
    try:
        progress = with_shared(progress, guild)
        if progress != load_progress(side):  # the other side made them, or they were another server's
            keep_room(side, progress, guild)
        if give_up and not drop_attempt(give_up):
            raise NotNoted("PermissionError")
        settle_elsewhere(guild)
        if use is not None or ids is not None:
            channel, problem = use_ids(*ids, guild) if ids is not None else parse_use(use, guild)
            if problem:
                return answer(6, "stuck", problem, public(facts))
            if channel != progress.get("channel") and progress.get("channel") and not progress.get("roster") \
                    and not pending(read_rooms().get(str(guild), {}), "roster") \
                    and roster_ok(token, guild, progress["channel"], channel):
                progress["roster"] = channel  # the owner chose this 名冊 under the room's channel
                keep_room(side, progress, guild)
            elif channel != progress.get("channel"):
                problem = adopt_problem(token, guild, channel)
                if problem:
                    return answer(6, "stuck", problem, public(facts))
                for key in ("roster", "notice", "owner", "owner_added"):
                    progress.pop(key, None)
                progress.update(channel=channel, channel_made=False)
                under_way = pending(read_rooms().get(str(guild), {}), "channel")  # the owner's choice settles it
                keep_room(side, progress, guild, ended=[under_way["id"]] if under_way else [])
        elif progress.get("channel") and channel_gone(token, progress["channel"]):
            for key in ("channel", "roster", "notice", "owner", "owner_added", "channel_made"):
                progress.pop(key, None)
            keep_room(side, progress, guild)
        if not progress.get("channel"):
            channel, attempt = room_channel(side, guild, bot, token)
            progress.update(channel=channel, channel_made=True)
            keep_room(side, progress, guild, ended=[attempt])
        step = "roster"
        if not progress.get("roster") and not pending(read_rooms().get(str(guild), {}), "roster"):
            roster = roster_for(token, guild, progress["channel"])  # the room's 名冊 already there: never a second
            if roster:
                progress["roster"] = roster
                keep_room(side, progress, guild)
        # The instruction first: its message ID is saved before the roster thread is started from it.
        step = "notice"
        if not progress.get("notice"):
            progress["notice"], attempt = room_notice(side, guild, bot, token, progress["channel"])
            keep_room(side, progress, guild, ended=[attempt])
        step = "roster"
        if not progress.get("roster"):
            progress["roster"], attempt = room_roster(side, guild, bot, token, progress["channel"], progress["notice"])
            keep_room(side, progress, guild, ended=[attempt] if attempt else [])
    except Unsure as exc:
        return unsure_answer(side, exc, step6_facts(side, progress))
    except RosterPick as exc:
        return roster_pick_answer(side, exc, step6_facts(side, progress))
    except Unreadable:
        return unreadable_answer(side, step6_facts(side, progress))
    except OldOther:
        return old_other_answer(side, step6_facts(side, progress))
    except NotNoted as exc:
        return answer(6, "stuck", f"這台電腦記不下來（{exc}：檔案被別的程式占著），記下來之前不會在 Discord 上建或送任何東西；"
                                  "已經建好的會照記下的設定編號找回來，不會再建一個。關掉占著它的程式再按一次。",
                      public(step6_facts(side, progress)), again)
    except (RuntimeError, OSError, ValueError, core().RateLimited) as exc:
        facts = step6_facts(side, progress)
        if step == "channel" and isinstance(exc, RuntimeError) and discord_status(exc) == 404:
            return answer(6, "todo", "機器人不在這個伺服器裡了。回第 5 步重新邀請。", facts, check5_button(side, False))
        forbidden = {
            "channel": ("機器人不能建頻道（少了「管理頻道」權限）。回第 5 步按「邀請好了，再檢查」看少了什麼；"
                        "或自己建一個私人文字頻道，把它的連結貼過來。"),
            "roster": "機器人在 #ai-room 不能建討論串（少了「建立公開討論串」權限）。在頻道設定 → 權限給機器人這個權限，再按一次。",
            "notice": "機器人在 #ai-room 不能發言（少了「傳送訊息」權限）。在頻道設定 → 權限給機器人這個權限，再按一次。",
        }[step]
        return trouble(side, exc, facts, forbidden, again)
    return check_step6(side)


# -- finding who typed !我

def shown_name(author):
    """A person's name as Discord shows it (display name, else user name), plain and short."""
    name = str(author.get("global_name") or author.get("username") or "").strip()
    return re.sub(r"[\x00-\x1f\x7f]", "", name)[:40]


def by_a_person(m):
    """A message a person wrote (not a Bot, not a webhook, not Discord itself, not a join notice)."""
    author = m.get("author") if isinstance(m.get("author"), dict) else {}
    return not (author.get("bot") or author.get("system") or m.get("webhook_id")) and m.get("type", 0) in (0, 19)


def first_claim(token, channel, after):
    """(claim, unreadable): the first message after `after` that is !我 (or ！我) written by a
    person, as {id, name, username, message}, or None; and how many messages by people came with
    no text at all (what Discord sends when Message Content Intent is off)."""
    unreadable = 0
    for _ in range(CLAIM_PAGES):
        got = core().api(token, "GET", f"/channels/{channel}/messages?after={after}&limit=100")
        if not isinstance(got, list):
            raise ValueError("not what Discord sends")
        msgs = sorted((m for m in got if isinstance(m, dict) and SNOWFLAKE.fullmatch(str(m.get("id") or ""))),
                      key=lambda m: int(m["id"]))
        for m in msgs:
            if not by_a_person(m):
                continue
            text = str(m.get("content") or "").strip()
            author = m["author"] if isinstance(m.get("author"), dict) else {}
            if text in CLAIMS and SNOWFLAKE.fullmatch(str(author.get("id") or "")):
                return {"id": str(author["id"]), "name": shown_name(author),
                        "username": shown_name({"username": author.get("username")}), "message": str(m["id"])}, unreadable
            if not text and not (m.get("attachments") or m.get("sticker_items") or m.get("embeds")):
                unreadable += 1
        if len(got) < 100 or not msgs:
            break
        after = msgs[-1]["id"]
    return None, unreadable


def check_step6(side):
    """Where step 6 stands: the channel made, then !我 typed by a person, then the owner confirmed
    (config.json written). Writes nothing."""
    progress = load_progress(side)
    if flow_of(progress) == "second":
        return second_flow_answer(side, progress)
    facts = step6_facts(side, progress)
    if progress.get("config_written") and (pl.ROOM / "config.json").exists():
        return done6(side, progress, facts)
    try:
        progress = with_shared(progress, facts["guild"])  # what the other side made counts here too
    except Unreadable:
        return unreadable_answer(side, facts)
    facts, first = step6_ready(side, progress)
    if first:
        return first
    if not (progress.get("channel") and progress.get("roster") and progress.get("notice")):
        if lock_held(ROOM_LOCK):
            return answer(6, "waiting", OTHER_MAKING, public(facts))
        return answer(6, "todo", "按「建 #ai-room 頻道」：機器人會建一個只有你和機器人看得到的頻道 #ai-room，"
                                 "和登記對話用的「名冊」討論串。想用自己建好的私人頻道，就貼那個頻道的連結。",
                      public(facts), channel_button(side))
    again = check6_button(side)
    try:
        claim, unreadable = first_claim(facts["_token"], progress["channel"], progress["notice"])
    except RuntimeError as exc:
        if discord_status(exc) in (403, 404):
            return answer(6, "stuck", "機器人看不到 #ai-room 了（頻道被刪了，或權限改了）。按「再試一次」重新建。",
                          public(facts), channel_button(side, again=True))
        return trouble(side, exc, facts, None, again)
    except (OSError, ValueError, core().RateLimited) as exc:
        return trouble(side, exc, facts, None, again)
    facts = public(facts)
    facts.update(claim=claim, unreadable=unreadable)
    if claim is None:
        say = back_to(f"到 Discord 的 #ai-room 頻道（{facts['channel_link']}），打 !我 送出。"
                      "設定面板會問你那是不是你。", side)
        if unreadable:
            say += ("頻道裡有訊息，機器人卻讀不到內容：到 Developer Portal 的 Bot 頁打開 Message Content Intent"
                    "（按 Save Changes），再打一次 !我。")
        return answer(6, "waiting", say, facts, again)
    who = claim["name"] + (f"（{claim['username']}）" if claim["username"] and claim["username"] != claim["name"] else "")
    return answer(6, "todo", f"第一個在 #ai-room 打 !我 的是「{who}」。是你嗎？是就按「是我」，會把這個帳號記成擁有者"
                             "（只有你叫得動這些對話）。不是你的話，把那則訊息刪掉，自己再打一次 !我。",
                  facts, owner_button(side, claim["id"]))


def done6(side, progress, facts):
    other = source_answer(6, side, facts["bot_id"], facts)
    if other:
        return other
    ready = core_uses(side, facts["bot_id"]) and let_in(side, facts["bot_id"])
    if not (ready and relay_ok(side)):
        return answer(6, "todo", "共用設定寫好了，這一邊的機器人還沒記下。再按一次「是我」。", facts,
                      owner_button(side, progress.get("owner") or ""))
    say = f"第 6 步好了：#ai-room 頻道建好了，你的 Discord 帳號（ID {progress.get('owner')}）記成擁有者。"
    if progress.get("owner_added") is False:
        say += ("（機器人沒有「管理身分組」權限，沒有另外把你加進頻道的權限設定；你是伺服器擁有者或管理員，"
                "本來就看得到。以後若把伺服器交給別人，要自己在頻道設定 → 權限把你加進去。）")
    return answer(6, "done", say + "下一步：把這個對話登記進討論室。", facts)


# -- the owner says "that is me": config.json, once

def owner_config(progress, owner, bot, machine, manager, side):
    """config.json as the core reads it. sides comes from sides.json (setup's), so it is not here."""
    cfg = {"guild": str(progress["guild"]), "main": str(progress["channel"]), "humans": [owner],
           "allow": [owner], "machine": machine, "roster_thread": str(progress["roster"])}
    # This side's Bot is let in, and its answers to slash commands count as his, by allow.json
    # (setup's, following this side's Bot and taken away with the side), not by his file.
    if manager and side == "claude":  # the always-on helper runs here, with this side's Bot
        cfg.update(manage_roles=side)
    return cfg


def write_config_once(cfg):
    """Create config.json with cfg; never replace one that is there (False then). Whole or not at
    all: a temp file, linked into place (which fails when the name is taken)."""
    path = pl.ROOM / "config.json"
    if path.exists():
        return False
    data = (json.dumps(cfg, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    tmp = path.with_name(f"config.json.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    try:
        os.link(tmp, path)
    except FileExistsError:
        return False
    except OSError:  # a drive without links: create it only if it is not there
        try:
            with open(path, "xb") as f:
                f.write(data)
        except FileExistsError:
            return False
    finally:
        tmp.unlink()
    return True


def overwrite_with(info, target, kind, needed):
    """The body for PUT /channels/{c}/permissions/{target} that adds `needed` to what the channel
    `info` already says for that one target: those rights allowed and no longer denied, every other
    right as it was. Every other member's and role's setting is not sent, so it stays."""
    allow = deny = 0
    for o in (info.get("permission_overwrites") or []) if isinstance(info, dict) else []:
        if isinstance(o, dict) and str(o.get("id")) == str(target):
            allow, deny = as_int(o.get("allow")), as_int(o.get("deny"))
            break
    return {"type": kind, "allow": str(allow | needed), "deny": str(deny & ~needed)}


def add_owner(token, channel, owner, made=False):
    """PUT /channels/{channel}/permissions/{owner}: the owner may use #ai-room. Discord wants
    Manage Roles for this, which the Bot has only where the manager runs; True when added, False
    when Discord said no (403). Whoever typed !我 there already sees the channel (server owner or admin).
    In a channel the owner made (not `made` here) what he set for himself stays: only the rights
    missing are added."""
    try:
        info = {} if made else core().api(token, "GET", f"/channels/{channel}")
        core().api(token, "PUT", f"/channels/{channel}/permissions/{owner}",
                   overwrite_with(info, owner, 1, OWNER_PERMISSIONS))
        return True
    except RuntimeError as exc:
        if discord_status(exc) == 403:
            return False
        raise


def note_this_side(side, bot, replaces=None):
    """This side's Bot in sides.json (unless it is there already). `replaces`: the owner chose it
    over his config.json entry for this side, as that entry was ({"replaces": its Bot or "",
    "replaces_file": its token file}); kept while the Bot stays the same."""
    entry = {"bot_id": str(bot), "token_file": str(token_path(side))}
    there = pl.setup_sides().get(side) or {}
    if replaces is None and there.get("bot_id") == entry["bot_id"]:
        replaces = {k: there[k] for k in ("replaces", "replaces_file") if k in there}
    entry.update(replaces or {})
    if there != entry:
        pl.note_side(side, entry)


def core_entry(side):
    """This side's Bot settings as the core will use them: its own config(), read the way the
    collector reads it ({} when there is none)."""
    try:
        entry = (core().config().get("sides") or {}).get(side)
    except Exception:
        return {}
    return entry if isinstance(entry, dict) else {}


def bot_in_use(side):
    """The Bot the core's entry for this side names."""
    return str(core_entry(side).get("bot_id") or "")


def let_in(side, bot):
    """Whether the core lets this side's Bot's messages in (allow empty: everyone is)."""
    try:
        allow = core().config().get("allow")
    except Exception:
        return False
    return not allow or str(bot) in {str(x) for x in allow}


def relay_ok(side):
    """Where config.json says the manager runs with this side's Bot, that Bot answers the owner's
    slash commands for him: allow.json says so for this side (the core follows it)."""
    return room_config().get("manage_roles") != side or side in pl.allow_note()[1]


# -- the owner's config.json relay_bots: changed only on his press, its original in trash first

BACKUP_SAY = "改之前會先備份原檔到 trash"  # said on every button that rewrites the owner's config.json
RELAY_MEANS = "它回應你的斜線指令，在這台電腦還是算你下的"


def setup_bots(side):
    """The Bots setup has on record for this side: sides.json, allow.json and the token check."""
    found = {str((pl.setup_sides().get(side) or {}).get("bot_id") or ""), str(pl.allow_note()[0].get(side) or ""),
             str(load_result(side).get("bot_id") or "")}
    return {b for b in found if SNOWFLAKE.fullmatch(b)}


def write_owner_config(cfg):
    """config.json whole (a temp file, then renamed), only on the owner's own press. It is written
    anew (two-space indent), so the original goes to trash/<date>/ first, its time in its name:
    his own layout is there. Returns where the copy went. When the rename fails (the file locked by
    another program, no permission), config.json is as it was and neither copy is left."""
    path = pl.ROOM / "config.json"
    bin_ = pl.TRASH / time.strftime("%Y%m%d")
    bin_.mkdir(parents=True, exist_ok=True)
    copy = bin_ / f"config-{time.strftime('%H%M%S')}-{os.getpid()}.json"
    tmp = path.with_name(f"config.json.{os.getpid()}.tmp")
    try:
        copy.write_bytes(path.read_bytes())
        tmp.write_bytes((json.dumps(cfg, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        pl.retry(lambda: os.replace(tmp, path))
    except OSError:
        for left in (tmp, copy):
            try:
                left.unlink()
            except OSError:
                pass
        raise
    return copy


def take_out_relays(ids, sides):
    """The owner's 「從 config.json 拿掉」, before anything else: config.json without exactly those
    ids in relay_bots (read strictly; the original to trash first; everything else kept), then the
    allow.json relay entry of `sides` whose Bot is one of them. In the install lock. Raises when it
    could not (OSError, ValueError, TimeoutError): config.json is then as it was; PartlyTaken when
    config.json was written but allow.json was not (noted: the retry finishes that take-out, its
    ids and backup, and is measured like any). Returns (where the original went, "" when none of
    them was listed; when both files were written, the time the collectors are measured by)."""
    with pl.install_lock(WINDOW_LOCK_WAIT):
        path = pl.ROOM / "config.json"
        cfg = json.loads(path.read_bytes().decode("utf-8-sig")) if path.exists() else {}
        if not isinstance(cfg, dict):
            raise ValueError("config.json 不是一個物件")
        listed = cfg.get("relay_bots") if isinstance(cfg.get("relay_bots"), list) else []
        left = [x for x in listed if str(x) not in ids]
        part = partly_note(sides)  # an earlier press wrote config.json already
        copy = (str(write_owner_config(dict(cfg, relay_bots=left))) if len(left) != len(listed)
                else str(part.get("copy") or ""))
        bots, relay = pl.allow_note()
        drop = [s for s in relay if s in sides and str(bots.get(s) or "") in ids]
        if drop:
            try:
                pl.write_allow(bots, [s for s in relay if s not in drop])
            except OSError as exc:
                if copy:  # config.json is written all the same: say so, not "nothing changed"
                    note_partly(set(ids) | set(part.get("ids") or []), drop, copy)
                    raise PartlyTaken(copy, drop, exc) from exc
                raise
        # the half-done take-outs this one finished, side by side: that side's ids are among these
        # (out of config.json now or before) and its allow.json entry is out; another's stays noted
        done = [s for s, rec in partly_notes().items()
                if s in sides and {str(i) for i in rec.get("ids") or []} <= set(map(str, ids))]
        return copy, (note_taken(ids, done_partly=done) if copy or drop or part else time.time())


class PartlyTaken(Exception):
    """config.json was written (its original at `copy`), then allow.json's relay entry of `sides`
    could not be taken out (`exc`)."""

    def __init__(self, copy, sides, exc):
        super().__init__(str(exc))
        self.copy, self.sides, self.exc = copy, sides, exc


def write_failed(exc, name="config.json"):
    """What stopped the write of config.json (or allow.json), in the owner's words."""
    if isinstance(exc, TimeoutError):
        return "另一邊正在安裝或設定，等它做完"
    if isinstance(exc, PermissionError):
        return f"{name} 被別的程式開著鎖住了，或沒有寫入的權限：關掉開著它的程式（例如編輯器）"
    if isinstance(exc, ValueError):
        return f"{name} 讀不懂（格式壞了）：先修好它"
    return f"寫不進去（{type(exc).__name__}）"


# After a take-out, the running collectors must show they judge with the relay Bots read since:
# state/relay-taken.json keeps which ids and when both files were written, until they did.
RELAY_TAKEUP_WAIT = 20.0  # seconds a take-out (or 「再查一次」) waits for that, the collectors poked


def taken_note():
    return pl.STATE / "relay-taken.json"


def note_taken(ids, done_partly=()):
    """Write down the ids just taken out and when (now: after both files were written). Returns
    that time. A note that cannot be written loses only the later 「再查一次」 on status. The half-done
    take-outs stay noted side by side, but for the sides this take-out finished (`done_partly`)."""
    since = time.time()
    try:
        note = pl.read_json(taken_note(), {})
        note = note if isinstance(note, dict) else {}
        old = [str(i) for i in (note.get("ids") or [])]
        keep = {s: rec for s, rec in partly_notes(note).items() if s not in set(done_partly)}
        pl.write_json(taken_note(), {"ids": sorted(set(map(str, ids)) | set(old)), "since": since, "when": pl.now(),
                                     **({"partly": keep} if keep else {})})
    except (OSError, ValueError, TypeError):
        pass
    return since


def partly_notes(note=None):
    """{side: {"ids", "copy": the original config.json, "when"}}: the take-outs left half done
    (config.json written, allow.json's relay entry of that side not), one per side, each as it was
    confirmed. The earlier layout (one record for its "sides") is read as one per side."""
    note = pl.read_json(taken_note(), {}) if note is None else note
    part = note.get("partly") if isinstance(note, dict) else None
    if not isinstance(part, dict):
        return {}
    if "ids" in part:  # the earlier layout
        part = {s: part for s in part.get("sides") or [] if isinstance(s, str)}
    return {s: {"ids": [str(i) for i in rec.get("ids") or []], "copy": str(rec.get("copy") or ""),
                "when": rec.get("when")}
            for s, rec in part.items() if s in pl.SIDES and isinstance(rec, dict)}


def partly_note(sides=None):
    """The half-done take-outs of `sides` (any, when None) together: {"ids": all their ids, "sides",
    "copy": the original config.json, from the first of them}; {} when there is none."""
    recs = sorted(((s, rec) for s, rec in partly_notes().items() if sides is None or s in sides),
                  key=lambda sr: str(sr[1].get("when") or ""))
    if not recs:
        return {}
    ids = sorted({i for _, rec in recs for i in rec["ids"]})
    return {"ids": ids, "sides": sorted(s for s, _ in recs), "copy": next((r["copy"] for _, r in recs if r["copy"]), "")}


def note_partly(ids, sides, copy):
    """Write down a take-out left half done, for each of its `sides` on its own (another side's record
    stays): the retry takes out the same ids, says the same backup, and is measured from when both
    files were written, as any take-out."""
    try:
        note = pl.read_json(taken_note(), {})
        note = note if isinstance(note, dict) else {}
        part = dict(partly_notes(note), **{s: {"ids": sorted(map(str, ids)), "copy": copy, "when": pl.now()}
                                           for s in sides})
        pl.write_json(taken_note(), dict(note, partly=part))
    except (OSError, ValueError, TypeError):
        pass


# A done claim (「已撤回」) is backed by our own action or the current lock holder's report, never by a
# round someone may run later: nobody holding poller-<side>.lock, setup itself takes it for a moment
# and moves the kept entries of unconfirmed source out of older programs' reach (settle_kept); one
# holding it reports a relay read made after the take-out (its round moved them first).
KEPT_SINCE = {"version": "2.0.2", "build": 3}  # the first core whose collectors deliver the moved entries
SETTLE_LOCK_WAIT = 1.0  # seconds setup waits for the install lock before a side counts as not yet


def shared_reads_kept():
    """The collectors that will run here (every one runs the shared folder's ai_room.py) deliver the
    entries settle_kept moves: else moving them would leave the owner's own never delivered."""
    shared = pl.core_info(pl.ROOM)
    return shared is not None and pl.release(shared) >= pl.release(KEPT_SINCE)


def settle_side(side):
    """For a side nobody collects for: "done" once its kept queue is safe from older programs (moved
    here, in its collector lock, inside the install lock so a removal does not run meanwhile and a
    control file it deleted is not made again); "old" when only older collectors will read the queue
    and it holds entries of unconfirmed source (left as they are); "busy" when a collector took the
    lock meanwhile, or it could not be done just now (the next look tries again). Only the core's
    explicit "done" is done: any other answer (busy, one not known) stays waited for."""
    try:
        with pl.install_lock(SETTLE_LOCK_WAIT):
            if not shared_reads_kept():
                return {"done": "done", "unsure": "old"}.get(core().settle_kept(side, move=False), "busy")
            return "done" if core().settle_kept(side) == "done" else "busy"
    except Exception:  # locked, unreadable, not written: not made safe, so not said
        return "busy"


def collectors_pending(ids, since, old=None):
    """The sides whose mail may still be judged with relay Bots read before `since`: someone holds
    poller-<side>.lock and the report of the one holding it (poller-<side>.json: its process alive
    and not let go) has no relay read made since then without `ids`. A side whose lock nobody holds
    counts only once settle_side made its kept queue safe (sides it found running the old install
    are added to `old`). A missing report (a removal deletes it) or one left by the previous holder
    never counts as taken up."""
    out = []
    for s in pl.SIDES:
        if not lock_held(f"poller-{s}.lock", unknown=True):
            done = settle_side(s)
            if done == "old" and old is not None:
                old.append(s)
            if done != "done":
                out.append(s)
            continue
        note = pl.read_json(pl.STATE / f"poller-{s}.json", {})
        read = note.get("relay") if isinstance(note, dict) else None
        try:
            fresh = (isinstance(read, dict) and note_alive(note) and not note.get("released")
                     and float(read.get("t")) >= since and not set(ids) & {str(x) for x in read.get("ids") or []})
        except (TypeError, ValueError):
            fresh = False
        if not fresh:
            out.append(s)
    return out


def relay_still(ids):
    """{id: [where it still counts from]} for those of `ids` the core counts now, read fresh (its own
    config(): config.json's relay_bots and allow.json's per-side relay)."""
    try:
        counted = {str(x) for x in core().config().get("relay_bots") or []}
    except Exception as exc:  # not known: none is said to be taken back
        return {i: [f"共用設定讀不出來（{type(exc).__name__}），不能確定"] for i in ids}
    listed = set(pl.config_relays())
    bots, relay = pl.allow_note()
    out = {}
    for i in ids:
        if i not in counted:
            continue
        where = ["config.json 的 relay_bots（你手寫的）"] if i in listed else []
        where += [f"allow.json：{pl.APP_NAME[s]} 那一邊的機器人也是它" for s in relay
                  if s in pl.APP_NAME and str(bots.get(s) or "") == i]
        out[i] = where or ["共用程式算進來的，看不出從哪來"]
    return out


def still_rows(still):
    return [[f"config.json 的 relay_bots：ID {i}", "還算數，來源：" + "；".join(where) + f"（{RELAY_MEANS}）"]
            for i, where in still.items()]


def relay_verdict(ids, still, behind=(), pending=(), old=()):
    """What the owner is told after taking ids out: 已撤回 only for those nothing counts any more,
    only while no collector runs an older core than the shared folder's (`behind`), and only once
    each side's collector showed it judges with the relays read after the take-out, or its kept
    queue was made safe (`pending`; `old`: those of them only an older core will collect for)."""
    gone = [i for i in ids if i not in still]
    if gone and old and not set(pending) - set(old):
        shared = pl.core_info(pl.ROOM)
        say = (f"ID {'、'.join(gone)} 已從設定拿掉，可是" + "、".join(f"{pl.APP_NAME.get(s, s)} 那一邊" for s in old)
               + "還是舊版安裝（共用資料夾的程式是 " + (pl.release_name(shared) if shared else "沒有") + "），"
               "它等著補送的訊息裡有來源還不能確認的，舊版會照舊當你下的送出。把那一邊更新成這一版外掛"
               f"（共用程式換成 {pl.release_name(KEPT_SINCE)} 以後的）再按「再查一次」，才算撤回。")
    elif gone and behind:
        say = (f"ID {'、'.join(gone)} 從設定拿掉了，可是" + "、".join(f"{pl.APP_NAME.get(s, s)} 那一邊的收件程式還在跑"
                                                          f"{run}" for s, run in behind)
               + f"（共用資料夾的是 {pl.release_name(pl.core_info(pl.ROOM))}）：要重啟收件程式（那一邊設定裡的"
               "「再啟動一次」），換成新的之後才算撤回。")
    elif gone and pending:
        say = (f"ID {'、'.join(gone)} 已從設定拿掉，等收件程式套用："
               + "、".join(f"{pl.APP_NAME.get(s, s)} 那一邊" for s in pending)
               + "的收件程式還沒回報它用新名單判斷，在那之前它收到的斜線指令回應仍可能算你下的。"
               "通常幾秒內就會套用，按「再查一次」看；一直沒套用，就在那一邊設定裡按「再啟動一次」重啟收件程式。")
    else:
        say = f"轉送已撤回：ID {'、'.join(gone)} 回應你的斜線指令不再算你下的。" if gone else ""
    return say + "".join(f"ID {i} 還算數，來源：{'；'.join(w)}（{RELAY_MEANS}）。" for i, w in still.items())


def relay_report(ids, going=(), since=None, wait=0.0):
    """(what to say, still, behind, pending) after ids were taken out, read fresh: the sources that
    still count them (relay_still), the collectors still running an older core (collectors_behind,
    leaving out the sides this removal takes away: they are ending), and those not yet shown to judge
    with the relays read after `since` (collectors_pending; the sides going too, until they ended).
    The collectors are asked for a round now, and looked at again for up to `wait` seconds."""
    since = time.time() if since is None else since
    still = relay_still(ids)
    gone = [i for i in ids if i not in still]
    deadline = time.time() + wait
    if gone and wait:
        for s in [s for s in pl.SIDES if s not in going]:  # those going end instead (no file left behind)
            try:
                core().poke(s)
            except Exception:
                pass  # only a nudge: the collector's own round comes all the same
    while True:
        behind, old = [b for b in collectors_behind() if b[0] not in going], []
        pending = collectors_pending(gone, since, old) if gone and not behind else []
        if not pending or time.time() >= deadline or set(pending) <= set(old):
            break  # an old install does not change by waiting
        time.sleep(0.5)
    if not (gone and (behind or pending)):
        drop_taken(ids)
    return relay_verdict(ids, still, behind, pending, old), still, behind, pending


def drop_taken(ids):
    """The note of taken-out ids ends once they were all looked at and nothing is waited for."""
    note = pl.read_json(taken_note(), {})
    if (isinstance(note, dict) and not note.get("partly")
            and set(map(str, note.get("ids") or [])) <= set(map(str, ids))):
        try:
            taken_note().unlink()
        except OSError:
            pass


def taken_answer(side, facts, wait=0.0):
    """status's and check's answer while ids taken out are not yet taken up by every running
    collector (state/relay-taken.json), else None: what is still waited for, and 「再查一次」."""
    note = pl.read_json(taken_note(), {})
    ids = [str(i) for i in (note.get("ids") or [])] if isinstance(note, dict) else []
    try:
        since = float(note.get("since"))
    except (TypeError, ValueError, AttributeError):
        since = None
    if not ids or since is None:
        return None
    say, still, behind, pending = relay_report(ids, since=since, wait=wait)
    if not (behind or pending):
        return None
    again = button("relay-check", "再查一次", "do", "relay-check", "--side", side)
    restart = restart_button(side, behind)
    return answer(None, "todo", say, dict(facts, relay_taken=ids, collectors_behind=[s for s, _ in behind],
                                          collectors_pending=pending, **({"also": again} if restart else {})),
                  restart or again)


def restart_button(side, behind):
    """「再啟動一次」 when this panel's own side is one still running an older core."""
    return start_button(side, True) if side in {s for s, _ in behind} and pl.mine_of(pl.record(), side) else None


def entry_mark(own):
    """A short mark of the owner's config.json entry for this side (its Bot and token file), for the
    switch button: a press counts only while his entry is what the panel looked at."""
    text = json.dumps([str(own.get("bot_id") or ""), str(own.get("token_file") or "")], ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def file_stamp(path):
    """A short mark of a file's name, size and time ("" when it is not there)."""
    try:
        st = Path(path).stat()
    except (OSError, TypeError, ValueError):
        return ""
    return hashlib.sha256(f"{path}|{st.st_size}|{st.st_mtime_ns}".encode("utf-8")).hexdigest()[:16]


def source_bot(side, path):
    """Which Bot the token in `path` (the file the core reads for this side) belongs to, by the
    setup's own Discord check of it: (Bot ID or "", why not: "missing", "bad_token", "discord").
    The token is read only to ask Discord; never shown, kept or compared. The answer is kept in
    progress for the file and the saved token as they are, so a poll asks once."""
    stamp = file_stamp(path) + file_stamp(token_path(side))
    if not file_stamp(path):
        return "", "missing"
    progress = load_progress(side)
    seen = progress.get("source_check")
    if isinstance(seen, dict) and seen.get("stamp") == stamp:
        return str(seen.get("bot") or ""), str(seen.get("why") or "")
    token = core().read_token_file(path)
    if not token:
        bot, why = "", "missing"
    else:
        try:
            me = core().api(token, "GET", "/users/@me")
        except RuntimeError as exc:
            if discord_status(exc) != 401:
                return "", "discord"  # not kept: asked again at the next look
            me = None
        except (OSError, ValueError, core().RateLimited):
            return "", "discord"
        found = str(me.get("id") or "") if isinstance(me, dict) and me.get("bot") else ""
        bot, why = (found, "") if SNOWFLAKE.fullmatch(found) else ("", "bad_token")
    progress["source_check"] = {"stamp": stamp, "bot": bot, "why": why}
    save_progress(side, progress)
    return bot, why


def core_uses(side, bot):
    """Whether the core, for this side, reads a token the setup's checks found to be `bot`: the one
    the window saved (and checked), or the owner's own file when Discord said it is that Bot."""
    entry = core_entry(side)
    path = str(entry.get("token_file") or "")
    if str(entry.get("bot_id") or "") not in ("", str(bot)) or not path:
        return False
    return pl.same_place(path, token_path(side)) or source_bot(side, path)[0] == str(bot)


def source_answer(step, side, bot, facts):
    """None when the core will read, for this side, the token that was just checked (or the owner's
    own file, checked to be the same Bot). Otherwise config.json (the owner's) names another Bot or
    another token file for this side and he has not chosen yet: the answer saying what the core would
    use, with the button that makes the switch to the saved token his explicit choice. His files are
    never rewritten for it."""
    own = pl.owner_side_entry(side)
    if not own or pl.replaces(pl.setup_sides().get(side), own):
        return None
    old, theirs = str(own.get("bot_id") or ""), str(own.get("token_file") or "")
    app = pl.APP_NAME.get(side, side)
    switch = button("switch-bot", "改用新的機器人", "do", "switch-bot", "--side", side, "--from", entry_mark(own))
    after = "config.json 和你的金鑰檔都不改，你的選擇記在 sides.json，移除這一邊時就回到 config.json 寫的。"
    if old and old != str(bot):
        facts["bot_in_use"] = old
        return answer(step, "todo", f"共用設定（config.json）裡 {app} 這一邊寫的是機器人 {old}，剛驗證的金鑰卻是機器人 {bot} 的。"
                                    f"收件程式會照 config.json 用 {old}。要改用 {bot} 就按「改用新的機器人」：{after}"
                                    f"要繼續用 {old}，就在金鑰視窗改貼 {old} 的金鑰。", facts, switch)
    if theirs and pl.same_place(theirs, token_path(side)):
        return None
    seen, why = source_bot(side, theirs) if theirs else ("", "missing")
    if seen == str(bot):
        return None  # his own file holds a working token of this same Bot: the core uses it as it is
    again = second_button(side) if flow_of(load_progress(side)) == "second" else check6_button(side)
    if why == "discord":
        return answer(step, "waiting", "正在核對收件程式要用的金鑰檔，Discord 現在沒回應。等一下再按「再檢查」。", facts, again)
    facts["bot_in_use"] = old or seen or None
    where = f"金鑰檔 {theirs}" if theirs else "金鑰檔（沒寫）"
    if seen:
        found = f"裡面是機器人 {seen} 的金鑰，剛驗證的卻是機器人 {bot} 的"
    elif why == "bad_token":
        found = "裡面的金鑰 Discord 不收（在 Developer Portal 重設過，或貼錯了）"
    else:
        found = "讀不到金鑰"
    switch = dict(switch, label="改用剛存的金鑰")
    return answer(step, "todo", f"共用設定（config.json）裡 {app} 這一邊用的是{where}，{found}。收件程式會照 config.json 讀那個檔。"
                                f"要改用剛在金鑰視窗存的金鑰（機器人 {bot}）就按「改用剛存的金鑰」：{after}", facts, switch)


def do_switch_bot(side, mark):
    """The owner chose the token the window saved (and its Bot) over his config.json entry for
    this side (`mark`, as the button saw that entry): sides.json says so (config.json untouched),
    then the step is checked again. A button from before his entry changed does nothing."""
    bot = str(load_result(side).get("bot_id") or "")
    progress = load_progress(side)
    own = pl.owner_side_entry(side)
    if SNOWFLAKE.fullmatch(bot) and own and mark == entry_mark(own):
        try:
            note_this_side(side, bot, replaces={"replaces": str(own.get("bot_id") or ""),
                                                "replaces_file": str(own.get("token_file") or "")})
        except TimeoutError:
            return answer(6, "waiting", "另一邊正在安裝或移除，還沒改。等一下再按一次。", {"side": side})
    return check_second(side) if flow_of(progress) == "second" else check_step6(side)


def do_confirm_owner(side, user, manager_asked=False, machine=None):
    """The owner says the account that typed !我 is his: add him to the channel, write config.json
    (only on the first side, only when there is none), and note this side's Bot in sides.json."""
    progress = load_progress(side)
    if (progress.get("config_written") or progress.get("config_pending")) and (pl.ROOM / "config.json").exists():
        return finish_confirm(side, progress)
    if flow_of(progress) == "second":
        return second_flow_answer(side, progress)  # config.json is there and not this side's: untouched
    try:
        progress = with_shared(progress, room_guild(side, progress))
    except Unreadable:
        return unreadable_answer(side, step6_facts(side, progress))
    facts, first = step6_ready(side, progress)
    if first:
        return first
    name = machine_name(machine)
    if name is None:
        return answer(6, "stuck", f"電腦的名字最多 {MACHINE_MAX} 個字，不能有空白或 [ ] ( ) , 、 / @ ｜ 這些字。", public(facts))
    if not (progress.get("channel") and progress.get("roster") and progress.get("notice")):
        return check_step6(side)
    again = check6_button(side)
    try:
        claim, _ = first_claim(facts["_token"], progress["channel"], progress["notice"])
        if claim is None or claim["id"] != str(user):
            return answer(6, "stuck", "第一個打 !我 的不是這個帳號（可能那則訊息刪了，或有人先打了）。按「再檢查」看看現在是誰。",
                          public(facts), again)
        added = add_owner(facts["_token"], progress["channel"], claim["id"], bool(progress.get("channel_made")))
    except (RuntimeError, OSError, ValueError, core().RateLimited) as exc:
        return trouble(side, exc, facts, None, again)
    cfg = owner_config(progress, claim["id"], facts["bot_id"], name, runs_manager(side, manager_asked), side)
    try:
        with pl.install_lock(WINDOW_LOCK_WAIT):
            if not pl.mine_of(pl.record(), side):
                return answer(6, "stuck", "這一邊的外掛已經移除了（或還沒做完第 1 步），共用設定沒有寫。", public(facts))
            progress.update(owner=claim["id"], owner_added=added, config_pending=True)
            save_progress(side, progress)
            if not write_config_once(cfg):
                progress.pop("config_pending", None)
                save_progress(side, progress)
                return check_step6(side)  # someone else's config.json: used as it is
            progress.update(config_written=True)
            progress.pop("config_pending", None)
            save_progress(side, progress)
            forget_shared(progress["guild"])
    except TimeoutError:
        return answer(6, "waiting", "另一邊正在安裝或移除，共用設定還沒寫。等一下再按「是我」。", public(facts),
                      owner_button(side, user))
    return finish_confirm(side, progress)


def finish_confirm(side, progress):
    """config.json is this side's: say so in progress (a crash between the two files is mended
    here) and note this side's Bot in sides.json."""
    cfg = room_config()
    if progress.get("config_pending") and not progress.get("config_written"):
        if str(cfg.get("main") or "") != str(progress.get("channel") or ""):
            progress.pop("config_pending", None)
            save_progress(side, progress)
            return check_step6(side)
        progress.update(config_written=True)
        progress.pop("config_pending", None)
        save_progress(side, progress)
        forget_shared(cfg.get("guild"))
    bot = load_result(side).get("bot_id")
    if bot and not source_answer(6, side, bot, {}):
        try:
            note_this_side(side, bot)
            pl.allow_bot(side, bot, relay=cfg.get("manage_roles") == side or None)
        except TimeoutError:
            pass  # check_step6 asks for "是我" again
    return check_step6(side)


# ---------------------------------------------------------------- the second side: this Bot into #ai-room

HELPER_PERMISSION = BIT["manage_roles"]  # in a channel, Discord calls this right "Manage Permissions"
MANUAL_STEPS = ("在 Discord 的 #ai-room 頻道按齒輪（編輯頻道）→ 權限 → 「＋」新增成員或身分組 → 選這個機器人（ID {bot}），"
                "打開：檢視頻道、傳送訊息、讀取訊息歷史、在討論串中傳送訊息、附加檔案、新增反應、建立公開討論串，"
                "按「儲存變更」。好了按「再檢查」。")


def second_button(side):
    return button("check-second", "再檢查", "check", "--flow", "second", "--side", side)


def helper_api(side, token, method, path, body=None):
    """A call with another side's Bot, through that side's own program (as uninstall does)."""
    return pl.discord_call(side, token, method, path, body)


def channel_permissions(guild, member, roles, channel, bot_id):
    """A Bot's rights in one channel: its server rights, then the channel's overwrites in Discord's
    order (@everyone, its roles together, itself). The server's owner and Administrator: all."""
    bits = guild_permissions(guild, member, roles, bot_id)
    if bits == ALL_PERMISSIONS:
        return bits
    over = {str(o.get("id")): o for o in channel.get("permission_overwrites") or [] if isinstance(o, dict)}
    everyone = over.get(str(guild.get("id")))
    if everyone:
        bits = (bits & ~as_int(everyone.get("deny"))) | as_int(everyone.get("allow"))
    allow = deny = 0
    for role in member.get("roles") or []:
        o = over.get(str(role))
        if o and str(o.get("type")) == "0":
            allow, deny = allow | as_int(o.get("allow")), deny | as_int(o.get("deny"))
    bits = (bits & ~deny) | allow
    me = over.get(str(bot_id))
    if me and str(me.get("type")) == "1":
        bits = (bits & ~as_int(me.get("deny"))) | as_int(me.get("allow"))
    return bits


def helpers(side):
    """[(side, token, bot)] of the Bots already set up here (the other side's) whose token reads."""
    out = []
    for s in pl.SIDES:
        if s == side:
            continue
        bot = str(pl.side_entry(s).get("bot_id") or "")
        try:
            token = pl.side_token(s)
        except Exception:
            token = ""
        if token and SNOWFLAKE.fullmatch(bot):
            out.append((s, token, bot))
    return out


def helper_can_add(s, token, bot, guild, channel):
    """#ai-room as that Bot sees it when it may set permissions there (Manage Permissions there,
    or more); None when it may not."""
    try:
        info = helper_api(s, token, "GET", f"/guilds/{guild}")
        member = helper_api(s, token, "GET", f"/guilds/{guild}/members/{bot}")
        roles = helper_api(s, token, "GET", f"/guilds/{guild}/roles")
        chan = helper_api(s, token, "GET", f"/channels/{channel}")
    except Exception:
        return None
    if not all(isinstance(x, dict) for x in (info, member, chan)) or not isinstance(roles, list):
        return None
    return chan if channel_permissions(info, member, roles, chan, bot) & HELPER_PERMISSION else None


def add_by_helper(side, new_bot, guild, channel):
    """Let a Bot already set up here give this side's Bot the base rights in #ai-room, if it may:
    only the rights missing are added to that Bot's own setting there, nothing else in the channel
    changes. Returns the side whose Bot did it, or None. No Bot gets new rights."""
    for s, token, bot in helpers(side):
        chan = helper_can_add(s, token, bot, guild, channel)
        if chan is None:
            continue
        try:
            helper_api(s, token, "PUT", f"/channels/{channel}/permissions/{new_bot}",
                       overwrite_with(chan, new_bot, 1, BASE_PERMISSIONS))
            return s
        except Exception:
            continue
    return None


def sees_channel(token, guild, channel):
    """True when this Bot reads #ai-room (200, in this server); False on 403 or 404."""
    try:
        info = core().api(token, "GET", f"/channels/{channel}")
    except RuntimeError as exc:
        if discord_status(exc) in (403, 404):
            return False
        raise
    if not isinstance(info, dict) or str(info.get("guild_id") or "") != guild:
        raise ValueError("not what Discord sends")
    return True


def check_second(side, manager_asked=False):
    """The second side: the server already set up, this side's Bot in it (step 5) and able to read
    #ai-room. On 403 a Bot already set up here that may set permissions there lets it in (base
    rights only); otherwise the owner is shown how. Then this Bot goes into allow.json and sides.json."""
    progress = load_progress(side)
    cfg = room_config()
    guild, main = config_guild(), str(cfg.get("main") or "")
    facts = {"side": side, "flow": flow_of(progress), "guild": guild, "channel": main or None,
             "bot_id": load_result(side).get("bot_id"), "added_by": None, "sees_channel": False}
    if facts["flow"] != "second":
        return answer(6, "stuck", "這一邊是第一個設定的（共用設定是它寫的），用一般的第 6 步。", facts)
    if not (guild and SNOWFLAKE.fullmatch(main)):
        return answer(6, "stuck", "這台的共用設定（config.json）沒寫伺服器或 #ai-room 頻道，沒辦法沿用。請先補好它。", facts)
    pasted = str(progress.get("guild") or "")
    if pasted and pasted != guild:
        return answer(6, "stuck", f"這台已經設定好的伺服器是 {guild}，這一邊記下的是 {pasted}。兩邊要用同一個伺服器："
                                  "回第 2 步貼那個伺服器的連結。", facts)
    step5 = check_step5(side, manager_asked)
    if step5["state"] != "done":
        # The panel's invite button needs the link step 5 made, and what it asks for.
        facts.update(invite_url=step5["facts"].get("invite_url"), needs=step5["facts"].get("needs"))
        return answer(6, step5["state"], "先做好第 5 步：" + step5["say"], facts, step5["action"])
    token, bot, again = core().read_token_file(token_path(side)), facts["bot_id"], second_button(side)
    try:
        seen = sees_channel(token, guild, main)
        if not seen:
            facts["added_by"] = add_by_helper(side, bot, guild, main)
            seen = bool(facts["added_by"]) and sees_channel(token, guild, main)
    except (RuntimeError, OSError, ValueError, core().RateLimited) as exc:
        return trouble(side, exc, facts, None, again)
    facts["sees_channel"] = seen
    if not seen:
        return answer(6, "todo", "這一邊的機器人還看不到 #ai-room。" + MANUAL_STEPS.format(bot=bot), facts, again)
    other = source_answer(6, side, bot, facts)
    if other:
        return other
    ok, text = pl.allow_bot(side, bot, guild)
    if not ok:
        return answer(6, "stuck", text, facts)
    note_this_side(side, bot)
    facts["bot_in_use"] = bot_in_use(side) or None
    if not core_uses(side, bot):
        return answer(6, "stuck", f"記下了機器人 {bot}，收件程式要讀的金鑰卻不是它的（機器人 {facts['bot_in_use'] or '沒寫'}）。"
                                  "請看共用設定（config.json）的 sides 這一邊寫了什麼。", facts, again)
    if not progress.get("joined"):
        progress["joined"] = True
        save_progress(side, progress)
    who = f"（{pl.APP_NAME[facts['added_by']]} 那一邊的機器人把它加進去的）" if facts["added_by"] else ""
    return answer(6, "done", f"這一邊的機器人看得到 #ai-room 了{who}，也記進了允許名單。下一步：把這個對話登記進討論室。", facts)


# ---------------------------------------------------------------- step 7: this conversation in the room

JOIN_PROMPT = "加入 Discord"  # what the panel sends into this chat; the skill registers it


def join_button(side, sid):
    """The panel first sends facts["prompt"] into this chat, then runs args to look again."""
    return button("join-room", "登記這個對話", "check", "--step", "7", "--side", side, "--session", sid)


def room_ready(side, step):
    """(facts, None) when the room is set up and this side's Bot is known, with its token in
    facts["_token"]; otherwise (facts, the answer saying what comes first)."""
    cfg = room_config()
    bot = str(pl.side_entry(side).get("bot_id") or "")
    facts = {"side": side, "guild": config_guild(), "channel": str(cfg.get("main") or "") or None,
             "roster": str(cfg.get("roster_thread") or "") or None, "bot_id": bot or None}
    if not (facts["guild"] and facts["channel"]):
        return facts, answer(step, "todo", "先做完第 6 步（#ai-room 頻道和你是誰）。", facts)
    if not bot:
        how = "按「是我」" if flow_of(load_progress(side)) == "first" else "按「再檢查」"
        return facts, answer(step, "todo", f"這一邊的機器人還沒記下：回第 6 步{how}。", facts)
    token = core().token_for(side)
    if not token:
        return facts, answer(step, "stuck", "讀不到這一邊機器人的金鑰。按「再開一次金鑰視窗」，再貼一次金鑰。",
                             facts, window_button(side, again=True))
    facts["_token"] = token
    return facts, None


def registered(side, sid):
    sessions = pl.read_json(pl.ROOM / "registry.json", {}).get("sessions")
    for s in sessions if isinstance(sessions, list) else []:
        if isinstance(s, dict) and s.get("side") == side and s.get("session") == sid:
            return s
    return None


def roster_shows(token, roster, mid, label):
    """The roster message (the core keeps its ID) holds this conversation's tag."""
    msg = core().api(token, "GET", f"/channels/{roster}/messages/{mid}")
    return isinstance(msg, dict) and f"@{label}" in str(msg.get("content") or "")


def check_step7(side, sid):
    """This conversation is on the registry, and the roster message in Discord shows it."""
    facts, first = room_ready(side, 7)
    if first:
        return first
    facts.update(session=sid, label=None, prompt=JOIN_PROMPT)
    entry = registered(side, sid)
    if not entry:
        if side == "codex":  # no panel: the conversation that runs setup registers itself (its guide)
            return answer(7, "todo", "按「登記這個對話」：這個 Codex 對話會自己取一個名牌登記（跟你說「加入 Discord」時一樣），"
                                     "之後在 Discord 打 @名牌 就叫得醒它。", public(facts), join_button(side, sid))
        return answer(7, "todo", f"按「登記這個對話」：面板會在這個對話送出「{JOIN_PROMPT}」，它會自己取一個名牌登記，"
                                 "之後在 Discord 打 @名牌 就叫得醒它。", public(facts), join_button(side, sid))
    label = facts["label"] = str(entry.get("label") or "")
    again = button("check-7", "再檢查", "check", "--step", "7", "--side", side, "--session", sid)
    mid = str(pl.read_json(pl.STATE / f"roster-msg-{side}.json", {}).get("id") or "")
    if not (facts["roster"] and SNOWFLAKE.fullmatch(mid)):
        return answer(7, "waiting", f"登記好了（名牌 {label}），「名冊」討論串的訊息還沒貼上。等一下再檢查。", public(facts), again)
    try:
        shown = roster_shows(facts["_token"], facts["roster"], mid, label)
    except RuntimeError as exc:
        if discord_status(exc) != 404:
            return trouble(side, exc, facts, None, again, step=7)
        shown = False  # deleted: the core posts it again
    except (OSError, ValueError, core().RateLimited) as exc:
        return trouble(side, exc, facts, None, again, step=7)
    if not shown:
        return answer(7, "waiting", f"登記好了（名牌 {label}），「名冊」的訊息還沒跟上。等一下再檢查。", public(facts), again)
    progress = load_progress(side)
    if (progress.get("session"), progress.get("label")) != (sid, label):
        progress.update(session=sid, label=label)
        save_progress(side, progress)
    return answer(7, "done", f"第 7 步好了：這個對話登記成 @{label}，「名冊」討論串也看得到它。下一步：啟動收件程式。",
                  public(facts))


# ---------------------------------------------------------------- step 8: start collecting, and the wake test

START_GRACE = 60  # seconds a collector just started may take to hold its lock
WAKE_PATIENCE = 180  # seconds after the test message before saying it did not arrive
MANAGER = "ai_room_manager.py"
WAKE_TEXT = "[設定]→[{label}]：這是設定面板送的叫醒測試。你被叫醒了，就表示 Discord 叫得到你。不用回覆。"
REFRESH_TEXT = "[設定]→[{label}]：共用程式剛更新，這則只是讓你的等待程序換成新的。不用回覆，直接結束這一輪。"
RESTART_WAIT = 20.0  # how long `start` waits for a collector running replaced programs to end


def start_button(side, again=False):
    return button("start", "再啟動一次" if again else "啟動收件程式", "do", "start", "--side", side)


def lock_held(name, unknown=False):
    """Someone holds this lock under state/ (a running collector, the manager): taking it at once
    fails. Looked at as tools/install.py does: taken for an instant and let go when it is free.
    `unknown`: what a lock file that cannot be opened counts as (the take-up check says held: only
    a lock seen free is free)."""
    path = pl.STATE / name
    if not path.exists():
        return False
    try:
        f = open(path, "a+")
    except OSError:
        return unknown
    try:
        try:
            pl._lock_file(f)
        except OSError:
            return True
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        return False
    finally:
        f.close()


def windowless_python():
    """pythonw.exe beside the Python the hooks use (python.txt), so nothing shows at sign-in; each
    checked as it is now, being the very file the shortcut starts: a pythonw.exe that fails gives way
    to its python.exe when that passes (a minimised console at sign-in). None when neither passes:
    no shortcut is written to either."""
    exe = pl.noted_python() or Path(console_python())
    w = exe.with_name("pythonw.exe")
    for each in ([w] if pl.same_text(exe.name, "python.exe") and w.is_file() else []) + [exe]:
        if not pl.usable(each):
            return str(each)
    return None


def collector_argv(side, manager):
    """What runs at sign-in: on the Claude side the helper when it runs there (it also collects), or
    the plain collector of this side. The Codex side's collector starts the helper there itself. The
    same argv KEEP's pass starts (pl.program_argv)."""
    return pl.program_argv(side, manager, windowless_python())


def shortcut_path(side):
    """This side's startup shortcut: the one setup made, while it is as setup made it; else the first
    of our names no file has. A shortcut of the same name the owner made (or one of ours he changed)
    is his: it is never overwritten, ours takes the next name ("... 2.lnk")."""
    ours = pl.our_shortcut(side)
    if ours:
        return Path(ours["path"])
    base = pl.STARTUP / pl.SHORTCUT[side]
    for n in range(1, 100):
        path = base if n == 1 else base.with_name(f"{base.stem} {n}{base.suffix}")
        if not os.path.lexists(path):
            return path
    raise OSError("no free name for the startup shortcut")


def save_link(path, target, args, workdir, name):
    """Have Windows' shell write a shortcut, as Explorer's "New > Shortcut" does: IShellLinkW and
    IPersistFile through ctypes. Started minimised (pythonw shows nothing anyway). Raises OSError."""
    import ctypes
    ole = ctypes.OleDLL("ole32")
    fresh = ole.CoInitialize(None) == 0  # 1 (S_FALSE): this thread had it already

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]

    def guid(text):
        g = GUID()
        ole.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
        return g

    def call(obj, index, *args):  # method `index` of a COM object's table; a failure raises OSError
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *map(type, args))(table[index])(obj, *args)

    shell_link, persist_file = guid("{000214F9-0000-0000-C000-000000000046}"), guid("{0000010B-0000-0000-C000-000000000046}")
    link, saver = ctypes.c_void_p(), ctypes.c_void_p()
    try:
        ole.CoCreateInstance(ctypes.byref(guid("{00021401-0000-0000-C000-000000000046}")), None, 1,
                             ctypes.byref(shell_link), ctypes.byref(link))
        try:
            call(link, 20, ctypes.c_wchar_p(target))  # SetPath
            call(link, 11, ctypes.c_wchar_p(args))  # SetArguments
            call(link, 9, ctypes.c_wchar_p(workdir))  # SetWorkingDirectory
            call(link, 7, ctypes.c_wchar_p(name))  # SetDescription
            call(link, 15, ctypes.c_int(7))  # SetShowCmd: minimised, not taking focus
            call(link, 0, ctypes.c_void_p(ctypes.addressof(persist_file)), ctypes.c_void_p(ctypes.addressof(saver)))
            call(saver, 6, ctypes.c_wchar_p(str(path)), ctypes.c_int(1))  # IPersistFile::Save
        finally:
            for obj in (saver, link):
                if obj.value:
                    call(obj, 2)  # Release
    finally:
        if fresh:
            ole.CoUninitialize()


def shortcut_ok(side, argv):
    """Setup's own startup shortcut is there, as setup made it, and starts what argv says: the same
    runtime (pl.same_runtime: an 8.3 short name of python.txt and the long one Windows reads back are
    one), the same arguments. Whose shortcut it is stays B2F3's: the intent and the whole file."""
    ours = pl.our_shortcut(side)
    return bool(ours) and pl.same_runtime(ours["target"], argv[0]) and ours["args"] == subprocess.list2cmdline(argv[1:])


class OwnerEdited(OSError):
    """The startup shortcut changed after setup looked at it, before setup replaced it: the owner's."""


REPLACE_TRIES = 5
REPLACE_PAUSE = 0.3  # seconds: Windows refuses a replacement while another program has the file open


def replace_unchanged(tmp, path, was):
    """os.replace(tmp, path), tried again while Windows refuses it, the file in place checked right
    before every try (rule 1) to still have the whole-file fingerprint looked at (`was`; None: no
    file). Changed meanwhile, in any field (the start-in folder edited while a try was refused), it
    is the owner's: OwnerEdited, and it stays as he left it. Held so it cannot be read now is not
    changed (pl.file_sha's rule): it is waited for like a refused replacement."""
    for n in range(REPLACE_TRIES):
        now = pl.file_state(path, was) if was is not None else "gone"
        if now in ("changed", "unreadable") or (was is None and os.path.lexists(path)) \
                or (was is not None and now == "gone"):
            raise OwnerEdited("the shortcut changed since it was looked at")
        try:
            if now == "held":
                raise PermissionError("held so it cannot be read now")
            return os.replace(tmp, path)
        except PermissionError:
            if n == REPLACE_TRIES - 1:
                raise
            time.sleep(REPLACE_PAUSE)


def write_shortcut(side, argv, only=False):
    """Put this side's startup shortcut in place, unless it is right: intent, act, done. The new
    shortcut is made in a temp file first; its fingerprint (SHA-256 of the whole file) and that of
    the file it replaces are written down before anything is replaced (pl.shortcut_intent; when that
    cannot be written, nothing is). Right before the replacement the old file must still have its
    fingerprint: changed meanwhile in any field, it is the owner's and stays. "Done" that cannot be
    written leaves the intent, which names the very file in place: it is completed first, before the
    shortcut is looked at (pl.settle_shortcut), so a new intent never pushes it aside. Never to a
    Python that failed its present check (windowless_python gave none). `only` (THE SWITCH of Python):
    only the shortcut setup made is replaced; when none is setup's own at that moment (gone, the
    owner's, or held by a program so it cannot be read), nothing is made: no second shortcut."""
    if not argv or not argv[0]:
        raise OSError("no Python passed its check to start at sign-in")
    try:
        pl.settle_shortcut(side)
        settled = True
    except OSError:
        settled = False
    if shortcut_ok(side, argv):
        return False
    if not settled:  # the last replacement's "done" cannot be written: no new intent may push it aside
        raise OSError("the startup shortcut's note cannot be written")
    ours = pl.our_shortcut(side)
    if only and not ours:
        raise OSError("no shortcut of setup's own to replace")
    path = Path(ours["path"]) if ours else shortcut_path(side)  # one look decides: the one read as ours, never another name beside it
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.stem}.{os.getpid()}.tmp.lnk")
    args = subprocess.list2cmdline(argv[1:])
    try:
        save_link(tmp, argv[0], args, str(pl.ROOM), f"Discord AI 討論室：{pl.APP_NAME[side]} 的收件程式 {pl.shortcut_mark(side)}")
        was = pl.file_sha(path)
        if os.path.lexists(path) and not (ours and pl.same_place(ours["path"], path) and was == ours["lnk"]):
            raise OSError("a shortcut of that name came meanwhile")  # someone else's: left alone
        intent = {"id": secrets.token_hex(8), "path": str(path), "target": argv[0], "args": args,
                  "lnk": pl.sha(tmp), "was": was}
        pl.shortcut_intent(side, intent)  # not written: nothing is replaced
        replace_unchanged(tmp, path, was)
    finally:
        if tmp.exists():
            tmp.unlink()
    try:
        pl.shortcut_done(side, intent)
    except OSError:
        pass  # the intent names this very file (its fingerprint): pl.our_shortcut knows it
    if not shortcut_ok(side, argv):
        raise OSError("the shortcut does not read back")
    return True


def start_detached(argv, cwd=None):
    """Start an always-on program on its own: a console with no window that what it starts shares
    (pl.APART, never DETACHED_PROCESS: NO WINDOW in plugin_life.py), none of our handles, out of the
    caller's job when the job allows it, so it outlives the panel's command."""
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
          "close_fds": True, "cwd": str(cwd or pl.ROOM)}
    if os.name != "nt":
        return spawn(argv, start_new_session=True, **kw)
    try:
        return spawn(argv, creationflags=pl.APART | CREATE_BREAKAWAY_FROM_JOB, **kw)
    except OSError:  # the job does not allow breaking away
        return spawn(argv, creationflags=pl.APART, **kw)


# THE START ORDER. A program started under the App that runs setup ends with that App: seen on the real
# Codex App (12-25), also when it is started apart and out of the App's job. What Windows' shell starts
# (explorer.exe opening a shortcut) is the shell's own child and stays. So setup's own start of an
# always-on program (start_resident) goes in this order, each step only when the one before did not
# start it:
#   task    KEEP's task is asked to start it (pl.keep_ask): it runs under the task.
#   shell   Windows' shell is asked to open this side's startup shortcut: only the one setup wrote, as
#           setup wrote it, while it starts the very program asked for (startup_link). explorer.exe
#           gives no answer, so this counts only once the program is seen up (resident_up), begun since,
#           as a child of an explorer.exe that ran before the ask (shell_start). The Codex side's helper
#           has no shortcut of its own (the Codex program starts it at sign-in): for it this step is "no".
#   direct  started here (start_detached), under the App: written down (keep-direct.json) and said.
# Before each step the program is looked at again (its own lock, and the process its own note names):
# up meanwhile, nothing more is started. One chain at a time, and no pass of the task beside it: the
# chain runs under the lock of its own operation (pl.ASK_SKIPS: start-<side>.lock, helper-move.lock),
# past which a pass of the task starts nothing (pl.keep_skip), so a pass that comes late (its ask
# withdrawn) never starts the program a second time. Setup's own operations take that lock with
# own_lock, which writes down that this process holds it; a call without it takes it here, and when
# it cannot be had (another process holds it, or the lock file cannot be opened) nothing is started:
# a lock that could not be taken is never counted as held by the caller.
# The shell gives no answer, so its program may come up after the wait for it has run out, when setup
# has already started its own. The program's own lock lets only one of the two run (the other ends by
# itself); which one is read from the lock after a start (_settle), never taken from the start alone.
# What each step did ("tried") and what was confirmed ("by") are kept apart. A step's result is "yes"
# only when the program was seen up (its lock held) by the very process that step started. "by" names
# a route only on that route's own evidence (the pass's receipt, the shell's child seen up, the
# process started here); up or on its way by a route that cannot be told is "unknown", never a guess.
SHELL_WAIT = 10.0  # seconds a program the shell was asked to start may take to hold its own lock
CONFIRM_WAIT = 8.0  # seconds a program the pass or setup itself just started is waited for to hold it
UP_SLACK = 2.0  # seconds two readings of one moment may differ (a note's own time, Windows' creation time)
STARTED = []  # this process's own starts of always-on programs, in order (start_resident's answers)
OWN_LOCKS = set()  # the locks under state/ an operation of this very process holds now (own_lock)


class own_lock:
    """pl.FileLock(name, wait, busy) for an operation of setup's own, written down while it is held
    (OWN_LOCKS). Taking a lock this process holds fails exactly as taking one another process holds:
    start_resident tells the two apart by what is written here, never by the take failing."""

    def __init__(self, name, wait, busy):
        self.name, self.lock = name, pl.FileLock(name, wait, busy)

    def __enter__(self):
        self.lock.__enter__()
        OWN_LOCKS.add(self.name)
        return self

    def __exit__(self, *exc):
        OWN_LOCKS.discard(self.name)
        return self.lock.__exit__(*exc)


def resident_files(side, what, argv):
    """(lock, note) under state/ of the program `argv` starts: the helper's, also when it is the
    Claude side's own program (it collects too; the pass judges it by the same lock: pl._keep_round),
    else this side's collector's."""
    helper = what == "helper" or (len(argv) > 2 and Path(str(argv[2])).name == MANAGER)
    return ("manager.lock", "manager.json") if helper else (f"receiver-{side}.lock", f"receiver-{side}.json")


def process_facts(pid):
    """What Windows says of a process: {"created": when it began (epoch seconds), "parent": the file
    name of the program that started it, "parent_pid", "parent_created": when that one began, "why":
    what kept a part from being read, "parent_seen"}. A part that cannot be told is None (elsewhere
    than Windows, the process gone, no right to look). The parent is named only while a process of its
    number runs that began no later than the process itself: a number Windows gave to another program
    since names nobody. "parent_seen" is less: the file name Windows' list has now under the parent's
    number, also when nothing more may be read of that process (a service's, to a user who is no
    administrator: `parent` is None then); a name, not checked against when it began."""
    out = {"created": None, "parent": None, "parent_pid": None, "parent_created": None, "why": "", "parent_seen": None}
    if os.name != "nt":
        return dict(out, why="not Windows")
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # its own copy: no other caller's argument types

        class Entry(ctypes.Structure):  # PROCESSENTRY32W
            _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                        ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                        ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                        ("exe", wintypes.WCHAR * 260)]

        k32.OpenProcess.restype = k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]

        def created(number):
            handle = k32.OpenProcess(0x1000, False, int(number))  # query limited information
            if not handle:
                return None
            try:
                times = [wintypes.FILETIME() for _ in range(4)]
                if not k32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
                    return None
                return ((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime) / 1e7 - 11644473600.0  # 1601 to 1970
            finally:
                k32.CloseHandle(handle)

        out["created"] = created(pid)
        snap = k32.CreateToolhelp32Snapshot(0x2, 0)  # every process
        if not snap or snap == wintypes.HANDLE(-1).value:
            return dict(out, why=f"no list of processes (error {ctypes.get_last_error()})")
        rows = {}
        try:
            entry = Entry()
            entry.size = ctypes.sizeof(Entry)
            more = k32.Process32FirstW(snap, ctypes.byref(entry))
            while more:
                rows[int(entry.pid)] = (int(entry.parent), entry.exe)
                more = k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            k32.CloseHandle(snap)
        row = rows.get(int(pid))
        if row is None or out["created"] is None:
            return dict(out, why="the process is not there, or may not be looked at")
        if row[0] in rows:
            out["parent_seen"] = rows[row[0]][1]
        began = created(row[0])
        if row[0] not in rows or began is None or began > out["created"]:
            return dict(out, why="the program that started it has ended, or may not be looked at")
        out.update(parent=rows[row[0]][1], parent_pid=row[0], parent_created=began)
    except Exception as exc:  # noqa: BLE001 - cannot be told: said so, never guessed
        out["why"] = f"{type(exc).__name__}: {exc}"
    return out


def resident_up(side, what, argv, since=None):
    """Whether the program `argv` starts is up now, read from the real thing, three answers kept
    apart: {"up": "yes" (its own lock is held), "no" (seen free, or no lock file) or "unknown" (the
    lock file cannot be looked at), "pid": the process holding it, or None}. The process is named
    only when the program's own note names one that runs; with `since`, only one that began at or
    after it, by its note's own time and by Windows' creation time of that process: a note an ended
    program left, or a number given to another program since, names nobody (the lock still says yes)."""
    lock, name = resident_files(side, what, argv)
    held = lock_held(lock, unknown=None)
    if held is not True:
        return {"up": "no" if held is False else "unknown", "pid": None}
    note = pl.read_json(pl.STATE / name, {})
    if not (isinstance(note, dict) and note_alive(note)):
        return {"up": "yes", "pid": None}
    pid = int(note["pid"])
    if since is not None:
        try:
            noted = float(note.get("started") or 0)
        except (TypeError, ValueError):
            noted = 0.0
        made = process_facts(pid)["created"]
        if noted < since - UP_SLACK or made is None or made < since - UP_SLACK:
            pid = None
    return {"up": "yes", "pid": pid}


def startup_link(side, argv):
    """(this side's startup shortcut, "") while it is setup's own, as setup wrote it, and starts the
    very program `argv` is (shortcut_ok); else (None, why not). The shell is asked to open nothing else."""
    try:
        ours = pl.our_shortcut(side)
        if ours and shortcut_ok(side, argv):
            return Path(ours["path"]), ""
        if ours:
            return None, "the startup shortcut starts another program than the one asked for"
        return None, ("the startup shortcut cannot be read now (a program holds it)" if pl.held_shortcut(side)
                      else "no startup shortcut of setup's own")
    except (OSError, ValueError) as exc:
        return None, f"{type(exc).__name__}: {exc}"


def shells_child(seen, asked, sent):
    """Whether what Windows says of a process (`seen`: process_facts) shows that Windows' shell started
    it, after explorer.exe was asked to open a file (`asked`: that explorer.exe's process number,
    `sent`: when). Its parent is an explorer.exe, never the one asked here (that one runs under the
    App), which either ran before the ask (the shell itself), or began since and was itself started by
    svchost.exe: asked to open a file, explorer.exe hands it over to a new explorer.exe that Windows'
    own service host starts, and that one opens it (the published description of this very call; on
    this computer, 12-22, the program's parent was an explorer.exe started by svchost.exe; when that
    explorer.exe began was not written down then). An explorer.exe begun since the ask that the App,
    this process or the explorer.exe asked here started is not the shell's."""
    if not pl.same_text(str(seen.get("parent") or ""), "explorer.exe") or seen.get("parent_created") is None \
            or seen.get("parent_pid") in (None, asked):
        return False
    if seen["parent_created"] < sent:
        return True
    return pl.same_text(str(process_facts(seen["parent_pid"]).get("parent_seen") or ""), "svchost.exe")


def started_from(pid, argv):
    """process_facts of what started the program running as `pid`: of the process itself, or of the
    Python's own launcher above it (a venv's python starts the real one, under the same file name),
    stepped over once; nothing else is stepped over: the App itself is a child of the shell."""
    seen = process_facts(pid)
    if seen.get("parent") and pl.same_text(seen["parent"], Path(str(argv[0])).name):
        seen = process_facts(seen["parent_pid"])
    return seen


def shell_start(side, what, argv, link):
    """THE START ORDER's second step: Windows' shell is asked to open the startup shortcut `link`
    (explorer.exe "<link>", Windows' own explorer.exe by its full path), then the program is waited for
    (SHELL_WAIT). {"result", "pid", "why", "up", "asked", "sent"}: "yes" only when the program is up,
    began since the ask, and is the shell's child (shells_child; never the child of the explorer.exe
    started here, which runs under the App); "no" when the shell could not be asked; "unknown"
    otherwise: not seen up in time (it may still come: `asked`, the explorer.exe started here, and
    `sent`, when, are what a later look tells the shell's child by), or up (`up`) by a process that is
    not seen to be the shell's child. The Python's own launcher between the two is stepped over, once
    (started_from)."""
    exe = Path(os.environ.get("SystemRoot") or os.environ.get("windir") or r"C:\Windows") / "explorer.exe"
    if not exe.is_file():
        return {"result": "no", "pid": None, "why": f"{exe} is not there", "up": False}
    sent = time.time()
    try:
        asked = spawn([str(exe), str(link)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL, close_fds=True, cwd=str(pl.ROOM), creationflags=pl.NO_WINDOW)
    except OSError as exc:
        return {"result": "no", "pid": None, "why": f"{type(exc).__name__}: {exc}", "up": False}
    said = {"asked": getattr(asked, "pid", None), "sent": sent}
    while True:
        now = resident_up(side, what, argv, sent)
        if (now["up"] == "yes" and now["pid"]) or time.time() >= sent + SHELL_WAIT:
            break
        time.sleep(0.5)
    if now["up"] != "yes":
        return dict(said, result="unknown", pid=None, up=False,
                    why=f"explorer.exe was asked; the program did not hold its lock within {SHELL_WAIT:g} s")
    if not now["pid"]:
        return dict(said, result="unknown", pid=None, up=True,
                    why="its lock is held, but its note names no process that began since the ask")
    seen = started_from(now["pid"], argv)
    if shells_child(seen, said["asked"], sent):
        return dict(said, result="yes", pid=now["pid"], why="", up=True)
    return dict(said, result="unknown", pid=now["pid"], up=True,
                why=f"up (process {now['pid']}), but not seen to be the shell's child: started by "
                    f"{seen['parent'] or 'a program that cannot be named'}" + (f" ({seen['why']})" if seen["why"] else ""))


def start_resident(side, what, argv, op):
    """Setup's own start of an always-on program (`what`: "program", or "helper"; `op`: the operation
    asking, whose own lock it holds: pl.ASK_SKIPS, taken with own_lock), by THE START ORDER. First by
    KEEP's task when this side is enrolled, so the program runs under the task, not under the App that
    runs setup: an ask is written, the task run (only after a look right before it finds the task still
    the one the ledger knows, switched on), its receipt waited for (pl.keep_ask). A refusal is said as
    the pass said it; nothing is started. No task, a task that is not ours, a run that fails or no
    answer in time (the ask withdrawn first: a pass that took it answers, setup does not start it too):
    started by setup, but only after the very checks a pass makes (pl.keep_skip: a removal under way,
    an install or update, another move, the plugin off): by the shell (shell_start), else here
    (start_detached), which is written down as running under an App (keep-direct.json, which a pass
    counts as a start a moment ago). A side not enrolled is not asked for and passes the same checks.
    With no scheduler on this computer: started here as before build 82, nothing waited for; the shell
    is not asked either (pl.scheduler gives none elsewhere than Windows and for a home that is not this
    account's own, a test's: neither the real scheduler nor the real shell is reached from there). The
    lock of `op` that this process does not hold is taken here for the chain; one that cannot be had
    (another process holds it, or the file cannot be opened) starts nothing and is said in `why`. The
    program's own lock is the last line either way.

    {"what", "side", "argv", "pid": the process that runs it or was started for it, or None, "why": why
    nothing was started and nothing may be ("" otherwise), "by": the route ("task", "shell", "direct")
    on that route's own evidence, "unknown" when the program is up or on its way and it cannot be told
    by which route, None when nothing was started (it ran already; or `why`), "pending": True when a
    pass of the task took the ask and has not answered (it may be starting it now), "tried": each step
    taken, in order: {"by", "result", "why": the raw cause, "pid": the process that step started, "up":
    resident_up's answer after a step that started one}}. A step's result is "yes" only when the
    program was seen up (its own lock held) by the process that step started; "no" when the step
    started nothing, or what it started is not what holds the lock; "unknown" when it started a process
    not seen holding the lock yet, or the lock is held and it cannot be told by whom. "by" may name a
    route ("task", "direct") whose process was started and is not seen up yet: whether it is up is the
    step's result, never "by". The same is kept in STARTED, for the answer of the command
    (start_facts): of a start that raises too."""
    got = {"what": what, "side": side, "argv": [str(a) for a in argv], "pid": None, "why": "", "by": None, "tried": []}
    STARTED.append(got)
    sched = pl.scheduler()
    if sched is None:  # no scheduler on this computer: as before build 82, nothing written, nobody asked
        return _start_here(got, argv, None)
    name, guard = pl.ASK_SKIPS[op].format(side=side), None
    if name not in OWN_LOCKS:  # not held by this process's own operation: taken here, or nothing is started
        try:
            guard = pl.FileLock(name, 0, "held")
            guard.__enter__()
        except OSError as exc:  # another process holds it (TimeoutError), or the lock file cannot be opened
            got["why"] = f"正在安裝、搬移或啟動（{name}）" if isinstance(exc, TimeoutError) else \
                f"鎖檔 {name} 打不開（{type(exc).__name__}）"
            return got
    try:
        return _start_chain(sched, got, argv, op)
    finally:
        if guard is not None:
            guard.__exit__(None, None, None)


def _settle(got, argv, by, pid, since, wait, shell=None):
    """After a step that started a process for the program (`by`: "task", the pass's receipt names
    `pid`; "direct", the one started here): the program's own lock is waited for (`wait` seconds; 0: one
    look) and who holds it is read (resident_up: a process begun since `since`). The step is written in
    `tried` and `got` gets its route, each only on what was seen:
      held by that process, or by the one its Python's own launcher started: result "yes", route `by`
      held by another process begun since: result "no". With the shell asked before and not seen in
        time (`shell`: {"asked", "sent", "step": its own step in `tried`}), that process seen to be
        the shell's child: route "shell", and the shell's step says "yes" now; else route "unknown"
      held, its note naming no process begun since: result "unknown", route "unknown"
      not held in time: result "unknown"; route `by`, the only process started; "unknown" when the
        shell was asked too, whose program may still come and take the lock first
    True when the process started in this step may be the one that runs (a start here is then written
    down for the pass); False when the lock is held and it is not seen to be that process."""
    side, what, end = got["side"], got["what"], time.time() + wait
    while True:
        now = resident_up(side, what, argv, since)
        if (now["up"] == "yes" and now["pid"]) or time.time() >= end:
            break
        time.sleep(0.25)
    step = {"by": by, "result": "unknown", "why": "", "pid": pid, "up": now["up"]}
    got["tried"].append(step)
    holder = now["pid"] if now["up"] == "yes" else None

    def its(seen):  # the Python's own launcher was started in this step, and started the process that holds the lock
        return seen.get("parent_pid") == pid and pl.same_text(str(seen.get("parent") or ""), Path(str(argv[0])).name)

    if holder and pid and (holder == pid or its(process_facts(holder))):
        step["result"] = "yes"
        got.update(pid=holder, by=by)
        return True
    if holder:
        step.update(result="no", why=f"started as process {pid}, but the program's lock is held by process "
                                     f"{holder}, which is not it")
        route = "unknown"
        if shell and shells_child(started_from(holder, argv), shell["asked"], shell["sent"]):
            route = "shell"
            shell["step"].update(result="yes", pid=holder, up="yes",
                                 why=f"it held its lock only after the {SHELL_WAIT:g} s it was waited for")
        got.update(pid=holder, by=route)
        return False
    if now["up"] == "yes":
        step["why"] = f"started as process {pid}; the program's lock is held, but its note names no process that began since"
        got.update(pid=None, by="unknown")
        return False
    step["why"] = f"started as process {pid}; " + ("its lock cannot be looked at now" if now["up"] == "unknown" else
                                                   f"it did not hold its lock within {wait:g} s" if wait else
                                                   "its lock is not held yet")
    got.update(pid=pid, by="unknown" if shell else by)
    return True


def _start_here(got, argv, key, since=None, wait=0.0, shell=None):
    """THE START ORDER's last step: started here, under the App that runs setup, then read from the
    program's own lock (_settle: `since`, `wait`, `shell`). `key`: what it is written down as for the
    pass (keep-direct.json), unless the lock is seen held by another process; None: nothing written. A
    start that fails is written in `tried` with its cause, and raised as it always was."""
    try:
        child = start_detached(argv)
    except OSError as exc:
        got["tried"].append({"by": "direct", "result": "no", "why": f"{type(exc).__name__}: {exc}", "pid": None})
        raise
    if _settle(got, argv, "direct", int(child.pid), since, wait, shell) and key:
        pl.note_direct(key, int(child.pid))
    return got


def _start_chain(sched, got, argv, op):
    """THE START ORDER where there is a scheduler, under the lock of `op`: see start_resident."""
    side, what, began = got["side"], got["what"], time.time()

    def step(by, result, why="", pid=None, **more):
        got["tried"].append(dict({"by": by, "result": result, "why": why, "pid": pid}, **more))
        return got["tried"][-1]

    def up_already(since):
        """The look before a step: up (its lock held), so nothing is started. Up before the first
        step, nothing was started at all; up since, by a route that cannot be told."""
        now = resident_up(side, what, argv, since)
        if now["up"] == "yes":
            got.update(pid=now["pid"], by=None if since is None else "unknown")
        return now["up"] == "yes"

    if up_already(None):
        return got
    led, rec = pl.keep_ledger(), pl.record()
    ask, cause = None, "this side is not enrolled in the task"
    if side in led["sides"]:  # not enrolled (an install was under way, the task could not be seen): not asked for
        try:
            ask = pl.keep_ask(sched, side, what, op)
            cause = "the task could not be run, or no pass of it answered in time: the ask was withdrawn"
        except (OSError, ValueError) as exc:
            ask, cause = None, f"{type(exc).__name__}: {exc}"
    state = ask.get("state") if ask else None
    if state == "done" and ask.get("why") == "started":  # the pass's own receipt: it started this process
        _settle(got, argv, "task", ask.get("pid"), began, CONFIRM_WAIT)
        return got
    if state == "done":  # the pass found it running: up since the look above, started by neither
        step("task", "no", f"the pass of the task found it {ask.get('why') or 'running'} already")
        got.update(pid=resident_up(side, what, argv, began)["pid"] or ask.get("pid"), by="unknown")
        return got
    if state == "taken":  # a pass took the ask and has not answered: it may be starting it, setup must not too
        step("task", "unknown", "a pass of the task took the ask and has not answered")
        got.update(by="unknown", pending=True)
        return got
    if state == "refused":
        got["why"] = str(ask.get("why") or "")
        step("task", "no", f"the pass of the task refused: {got['why']}")
        return got
    step("task", "no", "the task is not the one the ledger knows, or is switched off: not run"
         if state == "not_ours" else cause)
    entry = led["sides"].get(side)
    entry = entry if isinstance(entry, dict) else {"since": float("inf")}
    if pl.mine_of(rec, side):
        why = pl.keep_skip(side, rec, entry, {"op": op}, automatic=False)
    else:  # a 1.9.x side: no plugin to look at, only what is under way
        own = pl.ASK_SKIPS[op].format(side=side)
        why = next((f"正在安裝、搬移或啟動（{n}）" for n in ("install.lock", "helper-move.lock", f"start-{side}.lock")
                    if n != own and pl.lock_in_use(n)), "")
    if why:
        got["why"] = why
        return got
    if up_already(began):
        return got
    link, why = startup_link(side, argv)
    shell = None  # once the shell was asked and its program not seen in time: what tells its child later
    if link is None:
        step("shell", "no", why)
    else:
        seen = shell_start(side, what, argv, link)
        mark = step("shell", seen["result"], seen["why"], seen["pid"], **({"up": "yes"} if seen["up"] else {}))
        if seen["up"]:  # up: by the shell, or by a route that cannot be told; nothing more is started
            got.update(pid=seen["pid"], by="shell" if seen["result"] == "yes" else "unknown")
            return got
        if seen["result"] == "unknown" and seen.get("sent") is not None:
            shell = {"asked": seen.get("asked"), "sent": seen["sent"], "step": mark}
        now = resident_up(side, what, argv, began)
        if now["up"] == "yes":  # up at the look before setup's own start: no second one is started
            late = bool(shell and now["pid"] and shells_child(started_from(now["pid"], argv), shell["asked"], shell["sent"]))
            if late:  # the shell's own child, after the wait for it ran out
                mark.update(result="yes", pid=now["pid"], up="yes",
                            why=f"it held its lock only after the {SHELL_WAIT:g} s it was waited for")
            got.update(pid=now["pid"], by="shell" if late else "unknown")
            return got
    return _start_here(got, argv, "helper" if what == "helper" and side == "codex" else side, began, CONFIRM_WAIT, shell)


def start_via_task(side, what, argv, op):
    """start_resident's (process id or None, why nothing was started or ""), for what asks no more."""
    got = start_resident(side, what, argv, op)
    return got["pid"], got["why"]


STOPS_WITH = {"claude": "Claude 關掉或更新時它可能跟著停", "codex": "Codex 關掉時它會跟著停"}
BACK_BY_TASK = {"yes": "排程開著，通常幾分鐘內會再把它叫起來",
                "no": "排程現在沒有開著，停了不會在幾分鐘內自己回來",
                "unknown": "排程現在查不到，停了會不會在幾分鐘內自己回來不確定"}
BACK_BY_LINK = {"yes": "下次登入 Windows 時會自己啟動",
                "no": "「啟動」資料夾裡沒有設定放的捷徑，下次登入 Windows 時不會自己啟動",
                "other": "「啟動」資料夾裡設定放的捷徑啟動的是另一個程式，下次登入 Windows 時不會自己啟動這一個",
                "unknown": "「啟動」資料夾裡的捷徑現在讀不到，下次登入 Windows 時會不會自己啟動不確定"}
BACK_BY_COLLECTOR = {"yes": "Codex 的收件程式在跑時，約 5 分鐘內會把它叫起來",
                     "unknown": "Codex 的收件程式有沒有在跑現在查不到，停了會不會在幾分鐘內自己回來不確定"}


def comes_back(side, what="program", argv=None):
    """What brings a program of `side` back once it has stopped, each read now:
    {"task": KEEP's task is there, switched on, the one setup made, and covers this side: "yes", "no",
    "unknown" (the scheduler cannot tell, or the task is one the owner changed); "shortcut": setup's own
    startup shortcut of this side is in place and starts the very program `argv` is: "yes", "no" (none
    of setup's own), "other" (setup's own, starting another program than this one), "unknown" (a
    program holds it). Without `argv` (asked of the side, not of one program): "yes" for any shortcut
    of setup's own. The Codex side's helper (`what`) has no shortcut of its own: the Codex collector
    starts it, at its own start and every few minutes (HELPER_EVERY there), so for it "shortcut" is
    the Codex collector's, and a third fact says whether that collector brings it back now:
    "collector": "yes" (it runs, and config.json names Codex for the helper), "no", "unknown" (its
    lock cannot be looked at)}."""
    try:
        sched, led = pl.scheduler(), pl.keep_ledger()
        state = pl.keep_task(sched, led)[0] if sched is not None else "none"
        task = "unknown" if state in ("unknown", "changed") else \
            "yes" if state in ("ours", "adopt") and side in led["sides"] else "no"
    except Exception:  # noqa: BLE001 - not read: not told
        task = "unknown"
    codex_helper = what == "helper" and side == "codex"
    try:
        starts = pl.program_argv("codex", False, argv[0] if argv else windowless_python()) if codex_helper else argv
        ours = pl.our_shortcut(side)
        link = ("yes" if starts is None or shortcut_ok(side, starts) else "other") if ours else \
            "unknown" if pl.held_shortcut(side) else "no"
    except Exception:  # noqa: BLE001
        link = "unknown"
    out = {"task": task, "shortcut": link}
    if codex_helper:
        try:
            held = lock_held("receiver-codex.lock", unknown=None)
            out["collector"] = "unknown" if held is None else "yes" if held and pl.helper_side() == "codex" else "no"
        except Exception:  # noqa: BLE001
            out["collector"] = "unknown"
    return out


def start_facts(side, result, starts):
    """`result` (an answer) with how this command's own starts of always-on programs went (`starts`:
    STARTED's, from where the command began), what was tried and what was confirmed kept apart:
      start_tried        every step taken, in order: {"what", "side", "by", "result", "why", "pid", "up"}.
                         result "yes": the program was seen up (its own lock held) by the process that
                         step started; "no": the step started nothing, or what it started is not what
                         holds the lock; "unknown": started and not seen up yet, or up by a process
                         that cannot be told to be this step's (start_resident)
      started_by         the route of the side's own program, on that route's own evidence: "task",
                         "shell" or "direct"; "unknown": up or on its way, by a route that cannot be
                         told; absent: none started. "task" and "direct" may be said of a process
                         started and not seen up yet: that it is up is start_tried's "yes" (and the
                         answer's state), never this
      helper_started_by  the same for the helper, when it was started apart from the side's program
      started_say        for the owner, when a start was "direct": it ends with the App that runs this
                         command (`side`'s), and what brings it back is said from what is there now
                         (comes_back), never promised; or "unknown": that it cannot be told
      comes_back         comes_back of the program started "direct" (the last one)
      raw                when the answer is stuck or waiting: the raw cause of every step that was not
                         "yes" (never over 600 characters); left alone when the answer has one already
    `say` stays as it is: the panel shows started_say beside it."""
    tried = [dict(step, what=s["what"], side=s["side"]) for s in starts for step in s["tried"]]
    if not (tried or any(s["by"] for s in starts)):
        return result
    facts, lines, app = result["facts"], [], pl.APP_NAME[side]
    facts["start_tried"] = tried
    for s in starts:
        if not s["by"]:
            continue
        facts["helper_started_by" if s["what"] == "helper" else "started_by"] = s["by"]
        name = pl.KEEP_PROGRAM["helper" if s["what"] == "helper" else s["side"]]
        if s["by"] == "direct":
            back = facts["comes_back"] = comes_back(s["side"], s["what"], s.get("argv"))
            minutes = BACK_BY_TASK[back["task"]] if back["task"] == "yes" or back.get("collector") in (None, "no") \
                else BACK_BY_COLLECTOR[back["collector"]]
            nothing = (back["task"], back.get("collector", "no")) == ("no", "no") and back["shortcut"] in ("no", "other")
            lines.append(f"{name}這次是在 {app} 裡直接啟動的：{STOPS_WITH[side]}。{minutes}；{BACK_BY_LINK[back['shortcut']]}。"
                         + (f"要它回來，到 {RESTART_AT[s['side']]}按「再啟動一次」。" if nothing else ""))
        elif s["by"] == "unknown":
            lines.append(f"{name}這次是誰帶起來的看不出來（排程、捷徑或別的程式都有可能）："
                         f"{app} 關掉時它會不會跟著停，這裡不能確定。")
    if lines:
        facts["started_say"] = "".join(lines)
    causes = [f"{t['what']} {t['by']} {t['result']}: {t['why']}" for t in tried if t["result"] != "yes" and t.get("why")]
    if causes and result["state"] in ("stuck", "waiting") and "raw" not in facts:
        facts["raw"] = "; ".join(causes)[:600]
    return result


def collecting(side, manager):
    """The collector of this side runs (it holds receiver-<side>.lock); with the manager chosen,
    the manager runs too (manager.lock)."""
    return lock_held(f"receiver-{side}.lock") and (not manager or lock_held("manager.lock"))


def runs_old(files):
    """A running program's note of its files ({name: sha256}) names one that is no longer the one in
    the shared folder: it still runs what was there before the last update. None: the note says nothing."""
    if not isinstance(files, dict) or not files:
        return None
    return any(not (pl.ROOM / str(n)).is_file() or pl.sha(pl.ROOM / str(n)) != d for n, d in files.items())


def runs_other_python(note):
    """THE SWITCH of Python (build 91): a running program's own note names the Python that runs it,
    and that is in another folder than the Python python.txt names now: python.txt was pointed
    elsewhere after the program started, which a running program does not follow. None when it cannot
    be told: the note names none (a program from before build 91: its files are older too, so it is
    said to be behind by them), or python.txt names none."""
    noted = pl.noted_python()
    python = note.get("python") if isinstance(note, dict) else None
    if noted is None or not isinstance(python, str) or not python.strip():
        return None
    return not pl.same_place(Path(python).parent, noted.parent)


def collector_old(side, python=True):
    """The collector holding this side's lock runs programs since replaced (its receiver-<side>.json),
    or an older core than the shared folder's (version, then build); with `python` (what a start
    asks: it starts it again either way), also one that another Python runs than python.txt names."""
    note = pl.read_json(pl.STATE / f"receiver-{side}.json", {})
    if not (lock_held(f"receiver-{side}.lock") and isinstance(note, dict)):
        return False
    shared = pl.core_info(pl.ROOM)
    return bool(runs_old(note.get("files"))
                or (shared and isinstance(note.get("core"), dict) and loaded_older(note, shared))
                or (python and runs_other_python(note) is True))


def loaded_older(note, shared):
    """A running program's note says it loaded an older core than `shared` (version, then build), or
    says nothing of it (programs before 2.0.2 did not write it down): what it loaded is the older."""
    loaded = note.get("core") if isinstance(note, dict) else None
    if not isinstance(loaded, dict):
        return True
    return pl.release(loaded) < pl.release(shared)


def note_alive(note):
    try:
        return pl._pid_alive(int(note.get("pid")))
    except (TypeError, ValueError, AttributeError):
        return False


def collectors_behind():
    """[(side, what it runs)] for each side whose mail is collected by a process on an older core than
    the shared folder's: the always-on collector (receiver-<side>.lock, its receiver-<side>.json) and
    whoever holds poller-<side>.lock (its poller-<side>.json, written by the one holding it; a note
    of a process gone, or none, means one that does not write it: an older one)."""
    shared = pl.core_info(pl.ROOM)
    if shared is None:
        return []
    out = []
    for s in pl.SIDES:
        notes = []
        if lock_held(f"receiver-{s}.lock", unknown=True):  # not known to be free: its note must say
            notes.append(pl.read_json(pl.STATE / f"receiver-{s}.json", {}))
        if lock_held(f"poller-{s}.lock", unknown=True):
            notes.append(pl.read_json(pl.STATE / f"poller-{s}.json", {}))
        old = [n for n in notes if not note_alive(n) or loaded_older(n, shared)]
        if old:
            loaded = old[0].get("core") if note_alive(old[0]) and isinstance(old[0].get("core"), dict) else None
            out.append((s, pl.release_name(loaded) if loaded else "更新前的舊版"))
    return out


def waiter_old(sid):
    """This conversation's waiter runs an ai_room.py since replaced, or one too old to say which (the
    waiters of 2.0.0 did not write it down): it cannot write the wake record step 8 looks for."""
    note = pl.read_json(pl.STATE / "waiters" / f"{sid}.json", {})
    return runs_old(note.get("files") if isinstance(note, dict) else None) is not False


def stop_old_collector(side):
    """Have a collector running replaced programs end the way a removal does: the note every collector
    of the plugins looks at each round (state/removed-<side>.json; one started after it is not touched
    by it), marked as a restart so nothing takes it for a removal. Waits for it to let go of its lock."""
    pl.write_json(pl.STATE / f"removed-{side}.json", {"when": time.time(), "at": pl.now(), "restart": True})
    end = time.time() + RESTART_WAIT
    while time.time() < end:
        if not lock_held(f"receiver-{side}.lock"):
            return True
        time.sleep(0.5)
    return not lock_held(f"receiver-{side}.lock")


def just_started(progress):
    """A start made for this side a moment ago (START_GRACE) may still come up: the process it started
    runs; or a pass of the task took the ask and had not answered (started_pending): what it starts is
    no process setup knows."""
    try:
        return time.time() - float(progress.get("started_at") or 0) < START_GRACE \
            and (progress.get("started_pending") is True or pl._pid_alive(int(progress.get("started_pid") or 0)))
    except (TypeError, ValueError):
        return False


def do_start(side, manager=False):
    """`do start`: _do_start's answer, with how its own starts went (start_facts: started_by, what was
    tried, and what to tell the owner when a program was started under the App)."""
    before = len(STARTED)
    return start_facts(side, _do_start(side, manager), STARTED[before:])


def _do_start(side, manager=False):
    """The startup shortcut, and the collector (or the manager, which also collects) started now
    unless one already runs. Never a second one: looked at and started under a lock of its own."""
    facts, first = room_ready(side, 8)
    if first:
        return first
    facts = public(facts)
    if not WINDOWS:
        return answer(8, "stuck", "開機自動啟動目前只支援 Windows，這個系統還不支援。", facts)
    chosen = helper_chosen()
    if manager and chosen and chosen != side:  # one per computer: a move is the owner's own choice
        return answer(8, "stuck", f"常駐小程式已經在 {pl.APP_NAME[chosen]} 那一邊跑。要搬到這一邊，用 /dcroom-manager"
                                  "（或設定面板的「常駐小程式」）先看會做什麼再確定；收件程式照常啟動不用勾它。", facts)
    if manager and side == "codex":  # the Codex collector never runs it itself: the same flow as a move
        start = do_start(side, False)
        if start["state"] in ("stuck", "blocked"):
            return start
        look = helper_preview(side, side) if chosen != side else None
        if look and look["action"]:
            ran = do_helper(side, side, confirm=True, mark=look["action"]["args"][-1])
            if ran["state"] != "done":
                return answer(8, "stuck", "收件程式啟動了，常駐小程式沒開成：" + ran["say"], dict(facts, helper=ran["facts"]))
        elif look:
            return answer(8, "stuck", "收件程式啟動了，常駐小程式沒開成：" + look["say"], dict(facts, helper=look["facts"]))
        else:  # config.json names this side already (R6): the helper started here, checked as a move checks it
            why = helper_up(side)
            if why:
                return answer(8, "stuck", f"收件程式啟動了，常駐小程式沒開成：{why}。", dict(facts, helper=helper_now()),
                              start_button(side, True))
        progress = load_progress(side)
        progress["manager"] = True  # step 8 then checks the helper too, apart from the collector
        save_progress(side, progress)
        return check_step8(side)
    if manager and chosen is None:  # the owner chose it here: config.json says so (its original to trash)
        try:
            set_helper_side(side)
        except (OSError, ValueError) as exc:
            return answer(8, "stuck", f"config.json 沒改成：{write_failed(exc)}", facts, start_button(side, True))
        pl.allow_bot(side, helper_bot(side), relay=True)
    if manager:
        try:
            ok, text = pl.ensure(side, with_manager=True, wait=WINDOW_LOCK_WAIT)
        except (RuntimeError, OSError, SystemExit) as exc:
            ok, text = False, str(exc)
        if not ok or not (pl.ROOM / MANAGER).is_file():
            return answer(8, "stuck", f"常駐小程式放不進去：{text or '這個外掛沒有帶它'}", facts, start_button(side, True))
    argv = collector_argv(side, manager)
    if not argv[0]:  # nothing to start that passed its check: no shortcut to a broken Python
        return answer(8, "stuck", f"收件程式要用的{pl.broken_text(pl.noted_python(), pl.noted_usable() or 'failed')}"
                      "沒有放捷徑。回第 1 步按「開始設定」換一個能用的 Python。", facts)
    try:
        with own_lock(f"start-{side}.lock", WINDOW_LOCK_WAIT, "busy"):
            progress = load_progress(side)
            write_shortcut(side, argv)
            progress["manager"] = bool(manager)
            pl.ensure_keep_task(side, argv[0])  # KEEP: never raises; a refusal is written down, setup goes on
            if collector_old(side) and not stop_old_collector(side):
                what = "跑更新前的舊程式" if collector_old(side, python=False) else "用原本那一份 Python"
                return answer(8, "waiting", f"收件程式還在{what}：已經請它結束，它還沒停下來。等一下再按「再啟動一次」。",
                              facts, start_button(side, True))
            if not collecting(side, manager) and not just_started(progress):
                got = start_resident(side, "program", argv, "start")
                if got["why"]:
                    save_progress(side, progress)
                    return answer(8, "waiting", f"收件程式這次沒有啟動：{got['why']}。等一下再按「再啟動一次」。",
                                  facts, start_button(side, True))
                if not got["by"] and not got["tried"] and not collecting(side, manager):
                    # Nothing was started, for the lock of the program asked for is held; yet this side's
                    # mail is not collected. The helper (it collects too) holds its own lock a moment
                    # before it collects, and one that is ending holds it still: no second one beside it,
                    # and nothing written down as started.
                    save_progress(side, progress)
                    return answer(8, "waiting", "常駐小程式已經有一個在跑（剛啟動，或正在結束），這一邊的收件還沒開始，"
                                                "這次沒有再啟動一個。等一下再按「再啟動一次」。", facts, start_button(side, True))
                progress.update(started_pid=int(got["pid"] or 0), started_at=int(time.time()))
                progress.pop("started_pending", None)
                if got.get("pending"):  # a pass of the task took the ask: it may be starting it right now
                    progress["started_pending"] = True
            progress.setdefault("started_at", int(time.time()))
            save_progress(side, progress)
    except TimeoutError:
        return answer(8, "waiting", "另一個「啟動」還在進行，等一下再看。", facts, start_button(side))
    except OwnerEdited:
        return answer(8, "stuck", "待確認：「啟動」資料夾裡的捷徑在設定換掉它之前剛被改過，照你改的留著，沒有覆寫。"
                                  "看一下它是不是你要的；按「再啟動一次」，設定會另放一個自己的捷徑，你改的那個不動。",
                      dict(facts, shortcut_kept=pl.shortcuts_kept(side, pl.our_shortcut(side))), start_button(side, True))
    except OSError as exc:
        return answer(8, "stuck", f"收件程式啟動不了（{type(exc).__name__}）。再按一次試試。", facts, start_button(side, True))
    return check_step8(side)


def inbox_ids(sid):
    """IDs of the messages waiting in one conversation's inbox (and in one being taken)."""
    ids, folder = set(), pl.STATE / "inbox"
    for p in folder.glob(f"{sid}.jsonl*") if folder.is_dir() else []:
        try:
            lines = p.read_text("utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                ids.add(str(item.get("id")))
    return ids


def waiter_started(sid):
    """When the waiter of this conversation that is waiting now began (whole seconds), or None.
    Claude's Stop hook starts one (`ai_room.py wait`) each time a turn of the conversation ends, so
    a later one means a turn ran and ended in between."""
    note = pl.read_json(pl.STATE / "waiters" / f"{sid}.json", {})
    try:
        pid, started = int(note.get("pid") or 0), int(float(note.get("started") or 0))
    except (TypeError, ValueError):
        return None
    return started if started and not note.get("interrupted") and pl._pid_alive(pid) else None


def idle_since(side, sid):
    """Codex with its app's wake: when this conversation's turn ended and left it to be woken from
    outside (its Stop hook's idle mark, state/idle/<id>.json), whole seconds, or None. A mark whose
    wake is already under way (a notice queued, or being queued) is not waiting any more."""
    if side != "codex":
        return None
    note = pl.read_json(pl.STATE / "idle" / f"{sid}.json", {})
    if not isinstance(note, dict) or note.get("side") != "codex" or note.get("queued") or note.get("queuing"):
        return None
    try:
        return int(float(note.get("since") or 0)) or None
    except (TypeError, ValueError):
        return None


def waiting_since(side, sid):
    """How this conversation waits for mail now, and since when (whole seconds): ("idle", t) for a
    Codex one left to its app's wake, ("waiter", t) for one whose core waiter waits (Claude; Codex
    without the app's wake), (None, None) while it works."""
    since = idle_since(side, sid)
    if since:
        return "idle", since
    since = waiter_started(sid)
    return ("waiter", since) if since else (None, None)


def wake_record(sid, channel, mid, since):
    """The record of a wake of this conversation with message `mid`, written at `since` or later, or
    None (state/woke/<id>.json). Claude's is the core waiter's, ending to wake it (it names that
    waiter); Codex's is its program's once the app took the notice and the wake link opened (via
    "app", naming the turn that had ended)."""
    data = pl.read_json(pl.STATE / "woke" / f"{sid}.json", {})
    wakes = data.get("wakes") if isinstance(data, dict) else None
    key = f"{channel}:{mid}"
    for w in wakes if isinstance(wakes, list) else []:
        try:
            if key in [str(x) for x in w.get("ids") or []] and float(w.get("t") or 0) >= since:
                return w
        except (AttributeError, TypeError, ValueError):
            continue
    return None


def active_after(sid, wake):
    """The conversation was active after the wake `wake`: a turn of it ran since. That turn may be
    the wake's or one the owner started; the files cannot tell (the desktop shows it, part 5's proof).
    None of these is written by the wake itself:
    - a step of it finished since (state/busy/<id>, touched after its steps while mail waits);
    - a turn of it ended since: a newer core waiter (Claude's Stop hook), a newer idle mark (Codex's);
    - Codex: the turn the wake started took over what the notice told (its codex-windows record names
      a turn other than the one that had ended)."""
    try:
        t = float(wake.get("t") or 0)
    except (TypeError, ValueError):
        return False
    try:
        if (pl.STATE / "busy" / sid).stat().st_mtime > t:
            return True
    except OSError:
        pass
    turn = str(wake.get("turn") or "")
    waiter = pl.read_json(pl.STATE / "waiters" / f"{sid}.json", {})
    mark = pl.read_json(pl.STATE / "idle" / f"{sid}.json", {})  # the one the wake took was written before it
    for note, key in ((waiter, "started"), (mark, "since")):
        try:
            if isinstance(note, dict) and float(note.get(key) or 0) > t:
                return True
        except (TypeError, ValueError):
            continue
    window =pl.read_json(pl.STATE / "codex-windows" / f"{sid}.json", {})
    took = str(window.get("turn_id") or "") if isinstance(window, dict) and not window.get("pending") else ""
    return wake.get("via") == "app" and bool(took) and took != turn


def wake_facts(side, sid, channel, mid, progress):
    """What the core's files say of the test message, as separate facts:
    - delivered: the collector put it in the conversation's inbox (still there, or taken since);
    - read: the conversation was shown it by `read` (read/), which a person may also have asked for;
    - turn_after: it was told of it or shown it, and a turn ran and ended since (a newer waiter or
      idle mark), whoever started that turn;
    - woke: a wake of it was asked for with the test message (woke/), after it was sent: the core's
      waiter ended for it (Claude), or the app took the notice and the wake link opened (Codex);
    - active_after_wake: a turn of it ran after that wake, as far as the files show (whoever started it)."""
    told = pl.read_json(pl.STATE / "notified" / f"{sid}.json", {})
    told = isinstance(told, dict) and any(isinstance(v, dict) and str(v.get("id")) == mid for v in told.values())
    shown = pl.read_json(pl.STATE / "read" / f"{sid}.json", {})
    shown = isinstance(shown, dict) and isinstance(shown.get(channel), list) and mid in [str(x) for x in shown[channel]]
    waiting = mid in inbox_ids(sid)
    mark = pl.read_json(pl.STATE / f"marks-{side}.json", {}).get(mid)
    taken = isinstance(mark, dict) and mark.get("ch") == channel and sid not in (mark.get("waiting") or [])
    # wake_sent is taken before the POST: a wake may be written before Discord's answer comes back.
    sent, before = int(progress.get("wake_sent") or 0), progress.get("wake_waiter")
    later = waiting_since(side, sid)[1]
    turn_ran = bool(before) and later is not None and later > max(int(before), sent - 1)
    wake = wake_record(sid, channel, mid, sent - 1)
    return {"delivered": waiting or told or shown or taken or wake is not None, "read": shown,
            "turn_after": (told or shown) and turn_ran, "woke": wake is not None,
            "active_after_wake": wake is not None and active_after(sid, wake)}


def wake_word(seen):
    """The one-word summary the panel showed before these three facts (kept for older panels)."""
    return "woke" if seen["woke"] else "read" if seen["read"] else "delivered" if seen["delivered"] else None


def intent_ok(intent):
    return isinstance(intent, dict) and bool(re.fullmatch(r"[0-9a-f]{16}", str(intent.get("id") or "")))


def same_maker(intent, side, bot):
    """The attempt was made by this side's install of now (install_id and gen) with this Bot (rule 2)."""
    install, gen = this_install(side)
    return bool(install) and (intent.get("bot"), intent.get("install"), intent.get("gen")) == (bot, install, gen)


def last_sent(progress, key):
    """The ids that name the last of one of step 8's messages that was sent: its attempt's id (and,
    for the wake test, its message ID, the only one progress noted before attempts were)."""
    ids = {progress.get(f"{key}_attempt")} | ({progress.get("wake_test")} if key == "wake" else set())
    return {str(i) for i in ids if i}


def shown_attempt(progress, key):
    """What the older 「再送一次」 (--again, carrying no id) stands for: the attempt under way, else the
    last one sent; None when there is neither."""
    under_way = progress.get(f"{key}_intent")
    if intent_ok(under_way):
        return under_way["id"]
    return progress.get(f"{key}_attempt") or (progress.get("wake_test") if key == "wake" else None)


def step8_send(side, key, token, channel, content, resend, needed, finish, **shape):
    """intent -> act -> done for one of step 8's messages (key "wake": the test; "refresh": the update
    notice), all under this side's step 8 lock with its progress read again there (rule 1), so two
    checks never both send. An attempt under way is never sent again by a new process: Unsure
    (「待確認」), unless `resend` is its id (the owner chose to send again from the panel showing that
    very attempt): it is given up, then a new one is made. `resend` naming the last one sent asks for
    a new one; naming neither, nothing is sent. Without `resend`, `needed(progress)` decides from what
    is read under the lock (another check may have sent it meanwhile). The intent (a fresh id, used as
    the message's nonce; the channel, the sending Bot, this install, and `shape`) is written first;
    when it cannot be (OSError), nothing is sent. Sent (post_in_window: again only by this process);
    then `finish(progress, message id, intent)` and "done" are written only while the intent on file
    is this very one. Returns the message's ID, or None when nothing was sent. TimeoutError: another
    check holds the lock."""
    name, bot = f"{key}_intent", id_in_token(token)
    with pl.FileLock(f"step8-{side}.lock", ROOM_LOCK_WAIT, "busy"):
        progress = load_progress(side)
        under_way = progress.get(name)
        if intent_ok(under_way):
            if resend != under_way["id"]:
                raise Unsure(key, under_way, "unconfirmed" if same_maker(under_way, side, bot) else "no_maker")
            progress[f"{key}_past"] = ([p for p in progress.get(f"{key}_past") or [] if isinstance(p, str)]
                                       + [under_way["id"]])[-PAST_KEPT:]  # given up by the owner
            progress.pop(name)
        elif resend is not None:
            if str(resend) not in last_sent(progress, key):
                return None  # not what the panel showed any more: another check sent since
        elif not needed(progress):
            return None
        install, gen = this_install(side)
        intent = {"id": secrets.token_hex(8), "channel": channel, "bot": bot, "install": install, "gen": gen,
                  "at": int(time.time()), **shape}
        progress[name] = intent
        save_progress(side, progress)
        try:
            mid = post_in_window(token, channel, content, intent["id"])
        except Unanswered:  # a refusal after a try left unanswered: the first may be there; kept, to confirm
            raise Unsure(key, intent, "unconfirmed") from None
        except (RuntimeError, core().RateLimited) as exc:
            if said_no(exc):  # Discord made nothing: the attempt is over
                progress = load_progress(side)
                if intent_ok(progress.get(name)) and progress[name]["id"] == intent["id"]:
                    progress.pop(name)
                    try:
                        save_progress(side, progress)
                    except OSError:
                        pass  # left under way: to be confirmed
            raise
        progress = load_progress(side)
        if not intent_ok(progress.get(name)) or progress[name]["id"] != intent["id"]:
            raise Unsure(key, intent, "unconfirmed")  # not this attempt's any more: nothing written for it
        progress.pop(name)
        progress[f"{key}_attempt"] = intent["id"]
        finish(progress, mid, intent)
        save_progress(side, progress)
        return mid


STEP8_UNSURE = {
    "wake": "上次送叫醒測試（設定編號 {id}）沒有收到 Discord 的回答，{why}為了不送出第二則，先不再送。",
    "refresh": "上次送更新通知（設定編號 {id}）沒有收到 Discord 的回答，{why}為了不送出第二則，先不再送。",
}


def resend_button(id_, label, side, attempt):
    """「再送一次」 for step 8, carrying the id of the attempt the panel shows (rule 3)."""
    more = ["--resend", str(attempt)] if attempt else ["--again"]
    return button(id_, label, "check", "--step", "8", "--side", side, *more)


def step8_unsure(side, exc, facts):
    i = exc.intent
    why = UNSURE_WHY[exc.why].format(bot=i.get("bot"), channel=i.get("channel"))
    return answer(8, "stuck", STEP8_UNSURE[exc.task].format(id=i["id"], why=why) + "到 #ai-room 看看；要再送一則，按「再送一次」。",
                  dict(facts, pending={"task": exc.task, "id": i["id"], "why": exc.why}),
                  resend_button(f"{exc.task}-again", "再送一次", side, i["id"]))


def step8_failed(side, exc, facts):
    """The answer for a step 8 send that raised: to confirm, busy, not written, or Discord's trouble."""
    if isinstance(exc, Unsure):
        return step8_unsure(side, exc, facts)
    if isinstance(exc, TimeoutError):
        return answer(8, "waiting", "另一個檢查正在送訊息，等一下再看。", facts)
    if isinstance(exc, OSError):  # also the intent not written: then nothing was sent
        return step8_trouble(side, exc, facts)
    return trouble(side, exc, facts, "機器人在 #ai-room 不能發言（少了「傳送訊息」權限）。", None, step=8)


def step8_trouble(side, exc, facts):
    """An OSError in a step 8 send: no network (Discord asked), or this side's progress not written
    (then nothing was sent)."""
    if isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 32, 33):
        return answer(8, "stuck", f"這台電腦記不下來（{type(exc).__name__}：檔案被別的程式占著），記下來之前不會送訊息。"
                                  "關掉占著它的程式再按一次。", facts, button("wake-again", "再試一次", "check", "--step", "8",
                                                                     "--side", side))
    return trouble(side, exc, facts, None, None, step=8)


def cursor_ready(side, channel):
    """The collector has looked at #ai-room once: a message sent from now on is one it reads (its
    first look only notes where the channel stands)."""
    cursors = pl.read_json(pl.STATE / f"poll-cursor-{side}.json", {})
    return isinstance(cursors, dict) and bool(cursors.get(channel))


def check_step8(side, again=False, resend=None):
    """Collecting runs (shortcut there, collector holding its lock), then the wake test: this side's
    Bot writes to the conversation registered at step 7 by its tag while it waits for mail, and the
    files show a wake of it was asked for with that message (done); whether the desktop went on with
    a new turn is a fact of its own, shown when the files show it. Once that was seen for this test of
    this conversation, a later check that no longer finds the wake's record (kept a day) is done all the
    same, said as passed before (PASSED BEFORE). `resend`: the id of the attempt the panel showed,
    which the owner chose to send again (step8_send checks it under the lock)."""
    try:
        pl.settle_shortcut(side)  # a shortcut replaced whose "done" was not written: done now
    except OSError:
        pass
    progress = load_progress(side)
    facts, first = room_ready(side, 8)
    if first:
        return first
    token, facts = facts["_token"], public(facts)
    sid, label = progress.get("session"), progress.get("label")
    manager = bool(progress.get("manager")) and helper_chosen() == side  # config.json says where it runs
    ours = pl.our_shortcut(side)
    facts.update(session=sid, label=label, manager=manager, shortcut=bool(ours),
                 shortcut_name=Path(ours["path"]).name if ours else None,
                 shortcut_kept=pl.shortcuts_kept(side, ours),  # the owner's, of our name: untouched
                 collecting=collecting(side, manager), collector_running=lock_held(f"receiver-{side}.lock"),
                 helper_running=lock_held("manager.lock") if manager else None, wake=None, wake_sent=False, delivered=None, read=None,
                 woke=None, turn_after=None, active_after_wake=None,
                 # Either side may run it (D2), only where no other side does already.
                 can_manager=helper_chosen() in (None, side),
                 extra=f"@{label} 測試" if label else None,
                 # What the panel's "this computer runs the manager" choice starts at: as last
                 # started, else as config.json says (manage_roles).
                 manager_default=manager if "manager" in progress else runs_manager(side))
    entry = registered(side, sid) if sid and label else None
    if not entry:
        return answer(8, "todo", "先做第 7 步：把這個對話登記進討論室。", facts)
    if "started_at" not in progress:
        return answer(8, "todo", "按「啟動收件程式」：會在「啟動」資料夾放一個捷徑（登入 Windows 時自動收件），"
                                 "並在 Windows 的「工作排程器」加一個每 5 分鐘檢查一次的排程"
                                 "（程式停了就叫它起來；移除外掛時一起拿掉），"
                                 "現在也先啟動一次。" + ("要不要讓這台兼跑常駐小程式（斜線指令、名牌身分組），在面板上選。"
                                                      if facts["can_manager"] else ""), facts, start_button(side))
    argv = collector_argv(side, manager)
    if not argv[0]:
        return answer(8, "stuck", f"收件程式要用的{pl.broken_text(pl.noted_python(), pl.noted_usable() or 'failed')}"
                      "回第 1 步按「開始設定」換一個能用的 Python。", facts)
    if not shortcut_ok(side, argv):
        return answer(8, "todo", "「啟動」資料夾裡的捷徑不見了（或被改了）。按「再啟動一次」放回去。", facts,
                      start_button(side, True))
    # Collecting and the helper each said on its own (R6): one running says nothing of the other.
    if not facts["collector_running"]:
        if just_started(progress):
            return answer(8, "waiting", "收件程式剛啟動，等它準備好。", facts)
        log = pl.STATE / f"collector-{side}.log"
        return answer(8, "stuck", f"收件程式沒有在跑（啟動後又停了）。按「再啟動一次」；一直不行，看看 {log} 最後幾行。",
                      facts, start_button(side, True))
    if manager and not facts["helper_running"]:
        if just_started(progress):
            return answer(8, "waiting", "常駐小程式剛啟動，等它準備好。", facts)
        log = pl.STATE / "manager.log"
        return answer(8, "stuck", f"收件程式在跑，常駐小程式沒有在跑（斜線指令沒人回答）。按「再啟動一次」；"
                                  f"一直不行，看看 {log} 最後幾行。", facts, start_button(side, True))
    if collector_old(side, python=False):
        return answer(8, "todo", "共用程式更新了，收件程式卻還在跑更新前的舊程式。按「再啟動一次」換成新的。", facts,
                      start_button(side, True))
    if collector_old(side):  # THE SWITCH of Python: python.txt names another Python than the one that runs it
        return answer(8, "todo", f"收件程式{python_line(receiver_note(side))}。按「再啟動一次」。", facts,
                      start_button(side, True))
    main = facts["channel"]
    subscribed = core().channels_for(entry, main)
    if not subscribed:
        return answer(8, "todo", "請先讓這個對話加入主頻道或一個討論串，再測試喚醒。", facts)
    channel = main if main in subscribed else subscribed[0]
    place = "#ai-room" if channel == main else "這個對話已加入的討論串"
    if not cursor_ready(side, channel):
        return answer(8, "waiting", f"收件程式在跑了，等它第一次看過{place}，再送叫醒測試。", facts)
    test = progress.get("wake_test")
    # What the owner's 「再送一次」 names, for each message: the attempt the panel showed (--resend), or
    # for the older button (--again) the one shown when this check began.
    ask = {k: resend if resend is not None else shown_attempt(progress, k) if again else None for k in ("wake", "refresh")}
    under_way = {k: progress[f"{k}_intent"] for k in ask if intent_ok(progress.get(f"{k}_intent"))}
    bot = id_in_token(token)

    def unsure(key):  # rule 3: an attempt under way found by this new process is to be confirmed
        i = under_way[key]
        return step8_unsure(side, Unsure(key, i, "unconfirmed" if same_maker(i, side, bot) else "no_maker"), facts)

    if "wake" in under_way and ask["wake"] != under_way["wake"]["id"]:
        return unsure("wake")
    if ask["wake"] or ask["refresh"] or not test or progress.get("wake_session") != sid or under_way:
        how, idle = waiting_since(side, sid)
        # Codex's app wake is the collector's own (collector_old above); only a waiter can be older.
        old_waiter = how == "waiter" and waiter_old(sid)
        if "refresh" in under_way and old_waiter and ask["refresh"] != under_way["refresh"]["id"]:
            return unsure("refresh")
        if idle is None:  # working (or its turn not ended yet): mail would be told between steps, not wake it
            return answer(8, "waiting", f"等 @{label} 這個對話這一輪結束、開始等 Discord 的訊息，再送叫醒測試"
                                        "（正在工作的對話是在步驟之間被告知，不算自己醒來）。", facts)
        if old_waiter:
            # Its waiter began before the shared programs were updated and writes no wake record: one
            # message of setup's wakes it, its turn ends, and the Stop hook starts a new waiter with them.
            if progress.get("refresh_for") == idle and ask["refresh"] is None and "refresh" not in under_way:
                if time.time() - float(progress.get("refresh_sent") or 0) >= 2 * WAKE_PATIENCE:
                    return answer(8, "stuck", f"更新通知送出 {2 * WAKE_PATIENCE // 60} 分鐘了，@{label} 這個對話的等待程序"
                                              "還是更新前那個（沒醒來，或這一輪還沒結束）。把這個對話打開看看，"
                                              "再按「再送一次」。", facts,
                                  resend_button("refresh-again", "再送一次", side, progress.get("refresh_attempt")))
            else:
                try:
                    step8_send(side, "refresh", token, channel, REFRESH_TEXT.format(label=label), ask["refresh"],
                               lambda p: p.get("refresh_for") != idle,
                               lambda p, mid, i: p.update(refresh_for=idle, refresh_sent=i["at"]), **{"for": idle})
                except (Unsure, OSError, RuntimeError, ValueError, core().RateLimited) as exc:
                    return step8_failed(side, exc, facts)
            return answer(8, "waiting", f"@{label} 這個對話的等待程序是更新前開的，寫不出叫醒紀錄。已經送一則讓它醒來跑一輪、"
                                        "換上新的；換好了就送叫醒測試。", facts)

        def wake_done(p, mid, i):
            if intent_ok(p.get("refresh_intent")):  # its waiter is a new one now: that notice's work is done
                p["refresh_past"] = ([x for x in p.get("refresh_past") or [] if isinstance(x, str)]
                                     + [p["refresh_intent"]["id"]])[-PAST_KEPT:]
            p.pop("refresh_intent", None)
            # wake_sent is the intent's time, before the first POST: a wake may be written before Discord answers.
            p.update(wake_test=mid, wake_session=sid, wake_channel=i["channel"], wake_sent=i["at"], wake_ok=False,
                     wake_waiter=idle, wake_via=how)

        try:
            step8_send(side, "wake", token, channel, back_to(WAKE_TEXT, side).format(label=label), ask["wake"],
                       lambda p: not p.get("wake_test") or p.get("wake_session") != sid, wake_done, session=sid)
        except (Unsure, OSError, RuntimeError, ValueError, core().RateLimited) as exc:
            return step8_failed(side, exc, facts)
        progress = load_progress(side)
        test = progress.get("wake_test")
        if not test or progress.get("wake_session") != sid:
            return check_step8(side)  # nothing sent here (the attempt shown is no longer the last): look again
    seen = wake_facts(side, sid, progress.get("wake_channel") or main, test, progress)
    if progress.get("wake_ok") and not seen["woke"]:
        # PASSED BEFORE (F7): wake_ok is written only by a check that read the wake's record for this
        # very test of this very conversation (a test sent anew clears it, wake_done; another
        # conversation gets a test of its own above). That record is kept a day, the last 20 wakes:
        # once it has aged out, a later check (the collector started again after an update) is still
        # done, as `status` says by the same mark, never waiting or stuck again. Said as passed before,
        # never as a wake seen now; the facts of the test stay "not looked at" (what its files say now
        # is no evidence either way), so the panel shows no row of it.
        return answer(8, "done", f"設定完成：收件程式在跑。@{label} 的叫醒測試之前就通過了，這次沒有重測"
                                 f"（當時的叫醒紀錄只留一天）。想自己再試一次，可以在 {place} 打「@{label} 測試」。",
                      dict(facts, woke_before=True))
    facts.update(wake=wake_word(seen), wake_sent=True, delivered=seen["delivered"], read=seen["read"], woke=seen["woke"],
                 turn_after=seen["turn_after"], active_after_wake=seen["active_after_wake"])
    if seen["woke"]:
        if not progress.get("wake_ok"):
            progress["wake_ok"] = True
            save_progress(side, progress)
        # Done on the wake asked for with the test. Activity after it is only that: a turn the owner
        # started counts too, so it never says the wake started one.
        went_on = ("要求叫醒之後，看到這個對話有活動（是不是叫醒開的那一輪，要在桌面上看）。" if seen["active_after_wake"] else
                   "桌面有沒有接著跑一輪，要在桌面上看（這個對話應該多了一輪，讀了這則測試）。")
        return answer(8, "done", f"設定完成：機器人在 {place} 點名 @{label}，測試送進了它的收件匣，也要求了叫醒。{went_on}"
                                 f"想自己再試一次，可以在 {place} 打「@{label} 測試」。", facts)
    resend = resend_button("wake-again", "再送一次測試", side, progress.get("wake_attempt") or test)
    if time.time() - float(progress.get("wake_sent") or 0) < WAKE_PATIENCE:
        say = (f"叫醒測試被讀到了，之後也有新的回合，但沒有 @{label} 被它叫醒的紀錄（可能是有人叫它讀的）。等一下。"
               if seen["turn_after"] and seen["read"]
               else f"叫醒測試被讀到了，等 @{label} 這一輪跑完。" if seen["read"]
               else f"叫醒測試已經在 @{label} 的收件匣，等它醒來。" if seen["delivered"]
               else f"機器人在 {place} 點名了 @{label}，等收件程式收到。")
        return answer(8, "waiting", say, facts)
    if seen["read"]:
        return answer(8, "stuck", f"測試訊息被讀到了，卻看不出 @{label} 是自己醒來的（讀取也可能是有人叫它讀的）。"
                                  "讓這個對話閒著，再按「再送一次測試」。", facts, resend)
    if seen["delivered"]:
        return answer(8, "stuck", f"測試訊息在 @{label} 的收件匣裡，對話卻沒醒來。把這個對話打開（或送一句話給它），"
                                  "再按「再送一次測試」。", facts, resend)
    return answer(8, "stuck", "等了 3 分鐘，收件程式沒有把測試訊息交給這個對話。如果在 Discord 打過 !停，先打 !繼續；"
                              "再按「再送一次測試」。", facts, resend)


# Codex has no panel to ask step 8 again while its conversation waits: its guide starts this
# background check (`check --step 8 --watch`), then ends the conversation's turn. The wake test is
# the panel's own (check_step8, nothing else): sent once the turn has ended (the Stop hook's idle
# mark), and done once the wake of it is written down. The woken conversation asks step 8 itself.
# It keeps no file of its own (two at once only ask twice, as two panels polling do: step 8 sends
# under its own lock), and it stops once this side is not installed any more (a removal meanwhile).
WATCH_EVERY = 5.0  # seconds between two checks (the panel asks as often)
WATCH_LIMIT = 15 * 60.0  # the background check gives up after this (the panel's polling stops too)


def watch_argv(side):
    return [console_python(), "-I", "-B", str(Path(__file__).resolve()), "check", "--step", "8", "--side", side,
            "--watching"]


def start_watch(side):
    """`check --step 8 --watch`: step 8 as it stands now; while it is waiting, a background check
    (watch_step8) is started to keep asking. facts["watch"]: "started", or False (not needed, or it
    could not start: said)."""
    got = check_step8(side)
    if got["state"] != "waiting":
        got["facts"]["watch"] = False
        return got
    try:
        start_detached(watch_argv(side))
    except OSError as exc:
        got["facts"]["watch"] = False
        got["say"] += f"（背景檢查啟動不了：{type(exc).__name__}；之後要再跑一次這個檢查。）"
        return got
    got["facts"]["watch"] = "started"
    return got


def watch_step8(side, every=None, limit=None):
    """The background check (`--watching`): step 8 again every `every` seconds while it is waiting;
    it stops at the first other answer (done, or one that needs the owner), after `limit` seconds, or
    once this side is not installed. What it does is written where step 8 writes; its own answer goes
    nowhere."""
    every = WATCH_EVERY if every is None else every
    limit = WATCH_LIMIT if limit is None else limit
    end = time.monotonic() + limit
    while True:
        if not pl.mine_of(pl.record(), side):  # removed meanwhile: nothing of this side is asked again
            return answer(8, "todo", "這一邊沒有裝著了，背景檢查停了。", {"side": side, "watch": "ended"})
        got = check_step8(side)
        if got["state"] != "waiting" or time.monotonic() >= end:
            return got
        time.sleep(every)


# ---------------------------------------------------------------- removal from the panel

# The panel first shows what a removal would do (plugin_life.py's own dry run) as three cards: what
# goes, what stays and why, what the owner does by hand. Pressing the confirm button runs it. This
# side's plugin goes last, from a program of its own started after this command has answered: the
# panel lives in that plugin and may unload with it. The owner's Discord server, channels and Bots
# are never touched.
# The panel waits at most 10 minutes for a removal (its engine allows no more): the confirm's look
# again at the other side 45 seconds, the other side's own step 4 minutes, its app's command line up
# to 4 (a look, then the removal), this side's look at its app 1.
OTHER_SIDE_WAIT = 240
LOOK_WAIT = 45
DISCORD_STAYS = ("Discord 伺服器、頻道、機器人", "不動，它們是你的。不要了，自己到 Discord 和 Developer Portal 刪。")


def removal_button(side, both, mark, relay=None, label=None, manager=None):
    return button("remove-confirm", label or ("確定兩邊都刪" if both else "確定只刪這邊"),
                  "removal", "--side", side, *(["--both"] if both else []), *(["--relay", relay] if relay else []),
                  *(["--manager", manager] if manager == "move" else []), "--confirm", "--mark", mark)


def helper_goes_with(side, both):
    """The side this removal could move the helper to first (THE HELPER ON EITHER SIDE): the helper
    runs on the side going, and the other side stays on this computer. None otherwise (it goes with
    the side, as before; with the last side it goes too)."""
    other = pl.other(side)
    if both or helper_chosen() != side or not pl.mine_of(pl.record(), other):
        return None
    return other


def helper_choice_buttons(side, relay, other, choice):
    base = ["removal", "--side", side, *(["--relay", relay] if relay else [])]
    return [button("remove-helper-move", f"先把常駐小程式搬到 {pl.APP_NAME[other]} 再刪", *base, "--manager", "move"),
            button("remove-helper-stop", "常駐小程式跟著停", *base, "--manager", "stop")]


def removal_mark(side, both, marks, relay=None, helper=None):
    """What a look at a removal showed, in a few letters: which sides and, for each, its app
    settings folder and install id, the paths, shortcuts and Discord items it lists, and its app's
    plugin list (pl.look_marks); and config.json's relay_bots ids it asked about with the owner's
    choice for them (`relay`: [ids, choice]). Its confirm button carries it; the removal looks again
    first and does nothing when the two differ (reinstalled, moved, changed meanwhile), and each
    side's own step checks its part again as it goes."""
    shown = {"side": side, "both": both, "sides": marks, **({"relay": relay} if relay and relay[0] else {}),
             **({"helper": helper} if helper else {})}  # the helper moved first: what its look showed
    return hashlib.sha256(json.dumps(shown, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def removal_relay(sides):
    """config.json's relay_bots ids that are, or were, a Bot of the sides going, by any record still
    there: sides.json, allow.json, the token check, config.json's own entry for the side. Read before
    the removal takes those records away. The early 2.0.0 setup put this side's Bot there; any listed
    there can give the owner's slash commands, so the owner says keep or take out."""
    cfg = room_config()
    listed = cfg.get("relay_bots") if isinstance(cfg.get("relay_bots"), list) else []
    entries = cfg.get("sides") if isinstance(cfg.get("sides"), dict) else {}
    known = set()
    for s in sides:
        own = entries.get(s) if isinstance(entries.get(s), dict) else {}
        known |= setup_bots(s) | {str(own.get("bot_id") or "")}
    out = [str(x) for x in listed if str(x) in known]
    # a take-out of these sides left half done (config.json written, allow.json not): the same ids
    return out + [i for i in partly_note(sides).get("ids") or [] if i not in out]


def relay_rows(ids, choice, done=None, still=None):
    """(goes, stays, by hand) rows for those ids: asked about until the owner chose, then as chosen.
    `done`: after the removal, where the original config.json went ("" when none was there any more);
    `still`: those that count all the same, with where from (relay_still)."""
    name = "config.json 的 relay_bots：ID " + "、".join(ids)
    if not ids:
        return [], [], []
    rest = still_rows(still or {})
    if choice == "drop":
        if done is None:
            return [[name, f"按確定後第一件事：從 config.json 拿掉（{BACKUP_SAY}）；改不了就停，什麼都不動"]], [], []
        return [[name, f"拿掉了（原檔備份在 {done}）" if done else "已經不在 config.json 裡了"]], rest, []
    if choice == "keep":
        return [], rest or [[name, "照你選的留著"]], []
    return [], [], [[name, "這一邊的機器人（現在或以前的），列在那裡就能替你下斜線指令。"
                           "先選「relay_bots 留著」或「從 config.json 拿掉」，再按確定"]]


# The background cleanup (a plugin taken out of its app) never touches config.json: it notes the
# relay_bots ids that were that side's Bot (pl.relay_ask), and status and check ask about them.
ASK_SAY = ("把本機金鑰移到 trash 不會讓它在 Discord 失效；config.json 還列著它，它回應你的斜線指令"
           "（例如同一個機器人還在別台電腦跑）在這台電腦就算你下的。")


def strict_relays():
    """config.json's relay_bots ids, or None when it cannot be read just now."""
    path = pl.ROOM / "config.json"
    try:
        cfg = json.loads(path.read_bytes().decode("utf-8-sig")) if path.exists() else {}
    except (OSError, ValueError):
        return None
    listed = cfg.get("relay_bots") if isinstance(cfg, dict) else None
    return [str(x) for x in listed] if isinstance(listed, list) else []


def relay_asks():
    """The note, each id only while config.json still lists it (one no longer there ends)."""
    note = pl.relay_ask()
    listed = strict_relays() if note else None
    if listed is None:
        return note
    left = {i: e for i, e in note.items() if i in listed}
    if left != note:
        try:
            pl.write_relay_ask(left)
        except OSError:
            pass
    return left


def ask_mark(i, entry):
    return hashlib.sha256(json.dumps([i, entry.get("side"), entry.get("from")]).encode("utf-8")).hexdigest()[:16]


def ask_buttons(side, i, entry, drop_label="從 config.json 拿掉"):
    args = ("do", "relay-ask", "--side", side, "--id", i, "--mark", ask_mark(i, entry))
    return button("relay-ask-drop", drop_label, *args, "--drop"), button("relay-ask-keep", "留著", *args, "--keep")


def ask_answer(side, facts):
    """status's and check's answer while the note has an id, else None: one id at a time,
    「從 config.json 拿掉」 or 「留著」. Before it, a take-out not yet taken up by a running collector."""
    taken = taken_answer(side, facts)
    if taken:
        return taken
    asks = relay_asks()
    if not asks:
        return None
    i = sorted(asks)[0]
    e = asks[i]
    app = pl.APP_NAME.get(e.get("side"), "有一邊的")
    drop, keep = ask_buttons(side, i, e)
    return answer(None, "todo", f"{app} 外掛從 App 拿掉了，config.json 的 relay_bots 還列著 ID {i}"
                                f"（{str(e.get('from') or '')[:80]}）。{ASK_SAY}要從 config.json 拿掉，還是留著"
                                f"（{BACKUP_SAY}）？", dict(facts, relay_ask=sorted(asks), also=keep), drop)


def do_relay_ask(side, i, how, mark):
    """The owner's press on ask_answer's buttons, while the note is as shown: keep (the note for
    that id goes) or take out (config.json first, as a removal does; the note goes once written)."""
    e = relay_asks().get(i)
    if not e or ask_mark(i, e) != mark:
        return answer(None, "stuck", "面板看過之後，這筆紀錄變了，請重新看一次。", {"side": side})
    if how == "drop":
        try:
            backup, since = take_out_relays([i], [])
        except (OSError, ValueError, TimeoutError) as exc:
            drop, keep = ask_buttons(side, i, e, "再試一次")
            return answer(None, "todo", f"config.json 沒改成：{write_failed(exc)}。什麼都沒動，好了再按「再試一次」。",
                          {"side": side, "relay_ask": [i], "also": keep}, drop)
    try:
        with pl.install_lock(WINDOW_LOCK_WAIT):
            pl.write_relay_ask({k: v for k, v in pl.relay_ask().items() if k != i})
    except (OSError, TimeoutError):
        pass  # the note is only a prompt: it ends anyway once config.json no longer lists the id
    if how == "keep":
        return status(side)
    say, still, behind, pending = relay_report([i], since=since, wait=RELAY_TAKEUP_WAIT)
    again = button("relay-check", "再查一次", "do", "relay-check", "--side", side) if pending else None
    return answer(None, "todo" if still or behind or pending else "done", say,
                  {"side": side, "stay": True, "keep": still_rows(still), "collectors_behind": [s for s, _ in behind],
                   "collectors_pending": pending, "remove": relay_rows([i], "drop", backup)[0]},
                  restart_button(side, behind) or again)


def plugin_out_note(side):
    """Written only when taking this side's plugin out of its app in the background failed (THE
    FINISH writes it: pl.plugin_out_note)."""
    return pl.plugin_out_note(side)


def plugin_out_end(side):
    """The receipt of the last background plugin-out (pl.plugin_out_end): {run, state (done, failed,
    skipped, manual), what it saw}."""
    return pl.plugin_out_end(side)


def note_plugin_out_end(side, run, state, **seen):
    pl.note_plugin_out_end(side, run, state, **seen)


def side_rows(rep, app, dry_run):
    """(goes, stays, by hand) rows, each [label, value], of one side's uninstall report."""
    p = f"{app} " if app else ""
    goes, stays, hand = [], [], []
    if rep.get("again"):  # no install record, a removal record: removed before, cleanup pending
        stays.append([f"{p}之前移除過", "照當時記下的樣子再清一次；之後改過的留著"])
    removed = rep.get("removed") or []
    links = [r for r in removed if pl.same_place(Path(r).parent, pl.STARTUP)]
    files = [r for r in removed if r not in links and not pl.private_part(r)]
    if files:
        goes.append([f"{p}共用資料夾裡的程式和紀錄", f"{len(files)} 個檔"])
    for copy in rep.get("python_copies") or []:  # THE LAST SIDE'S PYTHON: one row a copy, never its files
        goes.append([f"{p}討論室自己的 Python（設定時下載的那份；直接刪，不進 trash）", copy])
    for path, why in rep.get("python_kept") or []:
        stays.append([f"{p}討論室 Python 資料夾裡的一份（{pl.PYTHON_KEPT.get(why, why)}）", path])
    if rep.get("conversations"):
        goes.append([f"{p}登記的對話", f"{rep['conversations']} 個（從名冊拿掉）"])
    for r in links:
        goes.append([f"{p}開機自動啟動", Path(r).name])
    disc = rep.get("discord") or {}
    for what in (disc.get("planned") if dry_run else disc.get("done")) or []:
        goes.append([f"{p}Discord 上這台建的", what])
    if rep.get("token_moved"):
        goes.append([f"{p}機器人金鑰", "移到 trash 資料夾（不是刪掉）"])
    if rep.get("allow_removed"):
        goes.append([f"{p}允許名單", f"機器人 {rep['allow_removed']}"])
    if rep.get("sides_removed"):
        goes.append([f"{p}sides.json", "這一邊的機器人設定"])
    for what in disc.get("kept") or []:
        stays.append([f"{p}Discord 上留著", what])
    for path in rep.get("shortcut_kept") or []:
        stays.append([f"{p}開機捷徑（不是設定建的，或建了之後被改過；不動）", path])
    for label, key in (("改過的檔（改過，留著）", "changed"), ("讀不到、核對不了的檔（留著）", "unreadable"),
                       ("不在這次移除清單上的檔（後來才有，或看不出是這一邊的；留著）", "added"),
                       ("使用中，之後再清（程式放開後照原樣才刪）", "in_use"),
                       ("另一邊還在用的常駐小程式檔（留著）", "for_other")):
        for path in folded(rep.get(key) or []):
            stays.append([f"{p}{label}", path])
    for path in rep.get("tokens_kept") or []:
        stays.append([f"{p}你自己指定的金鑰檔（要不要刪由你決定）", path])
    keep, said = (rep.get("keep") or {}).get("state"), pl.keep_said(rep.get("keep"), dry_run)
    if said:
        (goes if keep == "deleted" else hand if keep in ("delete_unsure", "unknown", "error", "name_mismatch") else stays).append(
            [f"{p}自動重新啟動", said])
    for what in disc.get("failed") or []:
        hand.append([f"{p}Discord 上沒清掉，要你自己刪", what])
    for path in rep.get("token_not_moved") or []:
        hand.append([f"{p}金鑰檔還開著、沒移走（關掉程式再移除一次）", path])
    return goes, stays, hand


def folded(paths):
    """Paths as rows: the files of one copy of our own Python as one row (its folder, how many)."""
    rows, copies = [], {}
    for path in paths:
        part = pl.private_part(path)
        if part is None:
            rows.append(path)
        else:
            copies[str(part)] = copies.get(str(part), 0) + 1
    return rows + [f"{folder}（討論室自己的 Python，{n} 個檔）" for folder, n in sorted(copies.items())]


def app_rows(out, dry_run, later=False):
    """(goes, by hand) rows for a plugin taken out of its app. `later`: this side's own, which a
    program of its own takes out after this command (see plugin_out_later)."""
    if not out or not out.get("ids"):
        return [], []
    side, ids = out["side"], "、".join(out["ids"])
    app, cli = pl.APP_NAME[side], f"{pl.CLI[side]} plugin {pl.CLI_REMOVE[side]}"
    if out.get("manual"):
        why = "；".join(out.get("failed") or [])
        then = "" if dry_run else "；拿掉後會自動確認、做最後整理"
        return [], [[f"{app} 外掛", pl.manual_step(side, out["ids"]) + (f"（{why}）" if why else "") + then]]
    if later:
        return [[f"{app} 外掛", f"最後在背景用 {cli} 拿掉 {ids}，{app} 重開後就不見了"]], []
    if dry_run:
        return [[f"{app} 外掛", f"用 {cli} 拿掉 {ids}"]], []
    closed = f"；{out['not_closed']}" if out.get("not_closed") else ""
    return [[f"{app} 外掛", f"拿掉了 {', '.join(out.get('removed') or [])}，{app} 重開後生效{closed}"]], []


def left_for_owner(reports):
    """What stays in the shared folder once the last side is gone: everything the programs did not
    put there (as uninstall lists it), whether the removal has run or is only being looked at. The
    core's list of conversations (registry.json) is the programs': emptied, it goes last (THE LAST TIDY)."""
    gone = {str(pl.ROOM / n) for n in pl.CORE} | {str(p) for p in (pl.RECORD, pl.LEGACY_RECORD, pl.PYTHON_NOTE,
                                                                     pl.FORMAT_NOTE, pl.ALLOW_NOTE, pl.SIDES_NOTE)}
    if pl.registry_ours(pl.read_registry()):
        gone.add(str(pl.ROOM / "registry.json"))
    copies = set()
    for rep in filter(None, reports):
        gone |= set(rep.get("removed") or []) | {src for src, _ in rep.get("token_moved") or []}
        gone |= set(rep.get("cleared") or [])
        copies |= set(rep.get("python_copies") or []) | {path for path, _ in rep.get("python_kept") or []}
    if not pl.ROOM.is_dir():
        return []
    left = [p for p in pl.ROOM.iterdir() if p.name not in ("state", "__pycache__", pl.PRIVATE.name) and str(p) not in gone]
    # python/: the copies of our own Python have rows of their own (side_rows); anything else there is his
    try:
        left += [p for p in pl.PRIVATE.iterdir() if str(p) not in copies | gone]
    except FileNotFoundError:
        pass
    except OSError:
        left.append(pl.PRIVATE)  # cannot be listed now: it stays, as a whole
    return sorted(map(str, left))


def removal_rows(side, rep, own, dry_run):
    """The three cards of a removal: the other side first when both go, then this side, its plugin last."""
    goes, stays, hand = [], [], []
    first = rep.get("both")
    both = first is not None
    if both:
        app = pl.APP_NAME[first["side"]]
        if first.get("error"):
            hand.append([f"{app} 自己的移除沒做完", first["error"]])
        elif first["how"] == "這台沒設定":
            stays.append([app, "這台沒設定過，沒有要清的檔"])
        elif first["how"] == "移除過，之後再清":  # its removal record: not the old way, nothing to do by hand
            stays.append([app, "之前移除過，還有檔等著清（不是舊裝法）"])
            for path in first["record"]["in_use"]:
                stays.append([f"{app} 使用中，之後再清（程式放開後照原樣才刪）", path])
            for path in first["record"]["kept"]:
                stays.append([f"{app} 改過的檔（改過，留著）", path])
            if first["record"].get("app_wait"):  # its local parts are gone; its App part waits
                stays.append([f"{app} App 裡的外掛還沒確認拿掉", "、".join(first["record"]["app_wait"])
                              + f"（看的是 {first['record'].get('app_home')} 的清單）"])
        elif first["how"] == "舊裝法":
            hand.append([app, "是外掛以前的裝法：這裡不動，照舊裝法交接清單處理（會先問你）"])
        else:
            for card, rows in zip((goes, stays, hand), side_rows(first.get("report") or {}, app, dry_run)):
                card += rows
        g, h = app_rows(first.get("app"), dry_run)
        goes += g
        hand += h
    if both and rep.get("pending") is True:  # the other side's plugin stayed in its app (only this key's meaning)
        other = pl.APP_NAME[first["side"]]
        hand.append([f"{pl.APP_NAME[side]}（這一邊）", f"還沒動：先到 {other} App 的外掛清單手動移除外掛，"
                                                      "再回來按一次「移除…」→「兩邊都刪」。"])
    if not rep.get("stopped"):
        for card, rows in zip((goes, stays, hand), side_rows(rep, pl.APP_NAME[side] if both else "", dry_run)):
            card += rows
        # The last side: the shared programs go too. A look at both sides runs each side's own
        # dry run, so this side's still sees the other one there: it is the last all the same.
        last = not rep.get("other_side") or (both and dry_run and first.get("report") is not None)
        if last:
            goes.append(["共用程式", "沒有一邊在用了，一起拿掉（被改過的留著）"])
            cleared = rep.get("cleared") or []
            goes.append(["空鎖檔、移除紀錄、清空的名冊、收件程式的紀錄檔", f"直接刪了 {len(cleared)} 個（不進 trash）" if cleared else
                         "兩邊都移除完、沒有東西在等了就直接刪（不進 trash）"])
            for path in left_for_owner([rep, first.get("report") if both else None]):
                stays.append(["你的檔（設定、筆記、附件；不刪）", path])
        else:
            stays.append(["共用程式和設定", f"留著：{pl.APP_NAME[pl.other(side)]} 那一邊還在用"])
        g, h = app_rows(own, dry_run, later=True)  # this side's own plugin: always last, on its own
        goes += g
        hand += h
    note = pl.read_json(plugin_out_note(side), {})
    if note.get("failed"):
        hand.append([f"{pl.APP_NAME[side]} 外掛", "上次在背景沒拿掉（" + "；".join(map(str, note["failed"]))[:200]
                     + f"）：{pl.manual_step(side, note.get('ids') or [pl.PLUGIN_NAME])}"])
    stays.append(list(DISCORD_STAYS))
    return goes, stays, hand


def plugin_out_later(side, home, app_mark, round_=None):
    """Start the last part on its own: THE FINISH (pl.finish), from a new stand-in in the system's temp
    folder (never this Python or this plugin's folder: the removal, or the App, takes them). Once this
    command has ended it takes this side's plugin out of its App with the App's own command line
    (the desktop app's own when none is on PATH), only while the App's record of it is as the look
    showed (`app_mark`); when no command line can, the owner does it by hand (pl.manual_step: the
    receipt says "manual") and it only confirms. Either way it then reads both Apps' lists back for a
    while (THE APP CONFIRM) and runs THE LAST TIDY. `round_`: the removal's round (THE ONE RECORD),
    whose record already holds this App part. Returns what it looked at; `later`: the App's command
    line takes it out in the background; `watch`: THE FINISH was started; `check`: the out-check the
    removal screen (or the Codex conversation) asks how it went with."""
    out = pl.take_plugin_out(side, home, dry_run=True)
    out.update(later=False, watch=False)
    if not out["ids"]:
        return out
    run = os.urandom(8).hex()  # this removal's: its receipt says which removal it was
    take = None if out["manual"] else {"home": home, "mark": app_mark, "round": round_}
    out["check"] = ["plugin-out-result", "--side", side, "--run", run, "--home", str(home)]
    try:
        if out["manual"]:  # the owner takes it out: the receipt says so before anything is started
            pl.note_plugin_out_end(side, run, "manual", ids=out["ids"], failed=out["failed"])
        argv = pl.finish_argv(side, os.getpid(), run_id=run, take=take)
        if argv is None:
            raise OSError("系統暫存資料夾裡放不下替身")
        child = start_detached(argv, cwd=Path(tempfile.gettempdir()))  # not the plugin's folder: the app deletes it
    except (OSError, ValueError) as exc:
        why = f"背景程式沒啟動（{type(exc).__name__}）"
        out.update(manual=True, failed=[*out["failed"], why])
        try:
            pl.note_plugin_out_end(side, run, "failed", ids=out["ids"], failed=out["failed"])
        except OSError:
            pass
        return out
    out.update(later=take is not None, watch=True)
    out["check"] += ["--pid", str(int(child.pid))]
    return out


def tidy_row(side, last):
    """THE LAST TIDY's part of a removal, in so many words. Never that state/ may be deleted whole
    (build 67): what stays there stays on purpose (the name-tag roles' record, a file of the owner's).
    Once nothing waits (the tidy has run) it lists what is left, by name, or says nothing is."""
    if not last:
        return ["最後整理", f"不用做：{pl.APP_NAME[pl.other(side)]} 那一邊還在用"]
    return ["最後整理", tidy_said()]


def tidy_said():
    """Whether THE LAST TIDY is done, in so many words, once the last side is gone: the one judgment
    the removal's summary (tidy_row) and the status (room-status) both use. Done once nothing waits
    (still_waiting): what it left on purpose (the name-tag roles' record, the owner's own files) is
    listed by name, never taken for undone; while anything waits, when it will be done."""
    if pl.path_state(pl.STATE) == "absent":
        return TIDY_NOTHING_LEFT
    try:
        waits = pl.still_waiting()
    except OSError:
        waits = "unsure"
    return TIDY_LATER if waits else tidy_left()


TIDY_LATER = (f"App 的外掛確認拿掉後自動做：背景會看 {int(pl.FINISH_FOR // 60)} 分鐘，過了就等下次打開設定面板或對話時做；"
              "做完後這裡會列出留下來、要你處理的東西")
TIDY_NOTHING_LEFT = "做完了：程式的小檔都清掉了，沒有留下要你處理的東西（config.json、trash、你的筆記留著）"
TIDY_LIST_MAX = 12


def tidy_left():
    """What THE LAST TIDY left under state/, in plain words: the name-tag roles this computer made
    (roles-sync.json still lists them: the owner removes them in Discord), and each file it kept
    because it is not as ours would be (or a program still holds it), by name."""
    try:
        files = sorted(p for p in pl.STATE.rglob("*") if p.is_file())
    except OSError:
        return "做完了，可是 state 資料夾現在讀不到，沒辦法列出留下的東西"
    names = [str(p.relative_to(pl.STATE)) for p in files]
    if not names:
        return TIDY_NOTHING_LEFT
    said = []
    made = pl.read_json(pl.STATE / "roles-sync.json", {}).get("made")
    if isinstance(made, dict) and made:
        roles = "、".join(str(n) for n in made.values())
        said.append(f"名牌身分組要你自己在 Discord 刪：{roles}（伺服器設定 → 身分組）；"
                    "刪完後 state 裡的 roles-sync.json 也可以刪")
        names = [n for n in names if n != "roles-sync.json"]
    if names:
        shown = "、".join(names[:TIDY_LIST_MAX]) + (f" 等 {len(names)} 個" if len(names) > TIDY_LIST_MAX else "")
        said.append(f"state 裡這些檔不是程式寫的樣子（可能是你放的），沒動它們：{shown}")
    return "做完了。" + "；".join(said)


# Codex: the background part that takes the plugin out runs under the Codex App (the removal's command
# started it) and ends with it. Closed or restarted in those seconds, the plugin stays in Codex with no
# receipt (measured 2/2 on the isolated app-server, 12-25). So the row says to wait, before "restart".
OUT_STAY_OPEN = ("這一段做完之前先別關閉或重開 Codex：現在關掉，背景這一段會跟著停，外掛會留在 Codex 裡。"
                 "確認拿掉之後再重開 Codex 才生效")
REMOVAL_LEFT = "上次的移除沒做完：這台的檔案拿掉了，可是外掛還在 {app} 裡（多半是 {app} 在背景拿掉外掛之前就關掉或重開了）。"


def removal_left(side):
    """This side's removal still waits for its App part after THE APP CONFIRM has just run: the plugin
    is still in the App's list, or the list cannot be read now. {listed, step, say} for the setup
    screen, which would otherwise look like a computer never set up; None when nothing waits."""
    try:
        note = pl.app_waits().get(side)
    except OSError:
        return None
    if note is None:
        return None
    snap = pl.app_snapshot(side, note["app_home"]) if note.get("app_home") else {"state": "unknown", "ids": []}
    listed = None if snap["state"] == "unknown" else bool(snap["ids"])
    if listed is False:  # read for certain, without the plugin: the confirm closes it by itself next time
        return None
    step = pl.manual_step(side, snap["ids"] or [pl.PLUGIN_NAME])
    app = pl.APP_NAME[side]
    say = (REMOVAL_LEFT.format(app=app) if listed else
           f"上次的移除還在等 {app} 把外掛拿掉，可是現在讀不到 {app} 的外掛清單，不知道拿掉了沒。")
    say += (f"要移除完：{step}。拿掉之後，討論室的程式下次在這台跑到時會自動確認、清掉剩下的幾個小紀錄檔"
            "（這台沒有別的討論室程式的話，那幾個小檔會留在 .ai-room 裡，不影響使用）。"
            "要繼續用：照下面的步驟重新設定就可以。")
    return {"listed": listed, "step": step, "say": say}


def app_part(out):
    """One App's plugin, as a removal's part: taken out (confirmed by reading the App's list back), in
    the background, or by the owner's hand (the exact step)."""
    side = out["side"]
    app, label = pl.APP_NAME[side], f"{pl.APP_NAME[side]} App 裡的外掛"
    if out.get("manual"):
        return [label, f"要你動手：{pl.manual_step(side, out['ids'])}；拿掉後會自動確認"]
    if out.get("later"):
        cli = f"{pl.CLI[side]} plugin {pl.CLI_REMOVE[side]}"
        if side == "codex":  # the background part was started under the App and ends with it: said before he restarts
            return [label, f"幾秒後在背景用 {cli} 拿掉，拿掉後讀回 App 的清單確認。{OUT_STAY_OPEN}"]
        return [label, f"幾秒後在背景用 {cli} 拿掉，這個面板也會跟著不見，拿掉後讀回 App 的清單確認；重開 {app} 後生效"]
    if out.get("removed"):
        return [label, f"拿掉了，已讀回 App 的清單確認；重開 {app} 後生效"]
    return [label, "App 裡沒有這個外掛"]


def removal_parts(side, rep, own, waiting):
    """THE THREE PARTS of a removal done, each its own row: this computer's files, each App's plugin,
    THE LAST TIDY (the panel shows them; the Codex conversation says them, in `say`)."""
    rows = [["這台的檔案", "拿掉了" + ("；有幾個檔還在使用中，之後再清：程式放開後照原樣自己刪，不用你動手"
                                      if waiting else "")]]
    first = rep.get("both") or {}
    for out in (first.get("app"), own):
        if out and out.get("ids"):
            rows.append(app_part(out))
    rows.append(tidy_row(side, not rep.get("other_side")))
    return rows


def do_removal(side, both=False, confirm=False, mark=None, relay=None, manager=None):
    """Without confirm: what a removal would do (nothing changes), and a button carrying what it
    showed (removal_mark). With it: the removal itself, only when a look now shows the same, and
    this side's plugin out of its app last, on its own. `relay`: the owner's choice (keep or drop)
    for config.json's relay_bots ids of the sides going; there is no button until he chose. drop:
    config.json is written first of all (take_out_relays); when it cannot be, nothing else is done.
    Once written it stays, whatever fails next; 已撤回 is said only for ids the core no longer counts."""
    rec = pl.record()
    try:  # before the record goes with this side; a side removed before: its removal record's folder
        home = pl.app_home_of(rec, side, pl.removal_record(side, live=False))
    except pl.RecordUnreadable:
        home = pl.app_home_of(rec, side)  # the removal below stops on it, before anything
    going = [side, pl.other(side)] if both else [side]
    relay_ids = removal_relay(going)  # before its records go
    relay = relay if relay_ids else None
    helper_to = helper_goes_with(side, both)
    manager = (manager or "stop") if helper_to else None
    facts = {"side": side, "both": both, "confirmed": confirm, "plugin_later": False,
             "relay_ids": relay_ids, "relay_choice": relay,
             "helper_to": helper_to, "helper_choice": manager}
    if pl.in_hook():  # a hook may run from the very plugin folder the removal takes away
        return answer(None, "stuck", "移除不在掛勾裡做：請在設定面板或對話裡做。", facts)
    helper_seen = helper_mark(helper_to) if manager == "move" else None
    backup, since = None, None
    try:
        if confirm:  # the same look again (the apps' command lines not asked): each side, each app
            look = pl.remove(side, both=both, dry_run=True, other_timeout=LOOK_WAIT, ask_apps=False)
            if look.get("record_unreadable") or look.get("app_unknown"):  # cannot be read now: nothing done
                return answer(None, "stuck", "停了：" + look["stopped"], facts)
            expect = pl.look_marks(side, look, rec)  # from the App lists this look checked
            if not look.get("stopped") and not pl.marks_known(expect):  # one App list unknown: no act at all
                return answer(None, "stuck", "停了：" + pl.APP_UNKNOWN, facts)
            if (look.get("stopped") or (relay_ids and not relay)
                    or mark != removal_mark(side, both, expect, [relay_ids, relay], helper_seen)):
                return answer(None, "stuck", pl.CHANGED, facts)
            if manager == "move":  # the owner chose it: the helper moves first; the removal waits for it
                moved = do_helper(side, helper_to, confirm=True, mark=helper_seen)
                facts.update(helper=moved["facts"])
                if moved["state"] != "done":
                    return answer(None, "stuck", "常駐小程式沒搬成，移除暫停了，什麼都沒刪：" + moved["say"]
                                  + "要移除的話，再看一次，選「常駐小程式跟著停」或等搬得過去。", facts)
                look = pl.remove(side, both=both, dry_run=True, other_timeout=LOOK_WAIT, ask_apps=False)
                if look.get("stopped") or look.get("record_unreadable") or look.get("app_unknown"):
                    return answer(None, "stuck", "常駐小程式搬好了；移除停了：" + (look.get("stopped") or pl.APP_UNKNOWN), facts)
                expect = pl.look_marks(side, look, rec)  # the same removal, the helper now the other side's
                if not pl.marks_known(expect):
                    return answer(None, "stuck", "常駐小程式搬好了；移除停了：" + pl.APP_UNKNOWN, facts)
            rounds, why = pl.begin_removal(side, both=both, app_after=True)  # THE ONE RECORD: first of all
            if rounds is None:  # not written: config.json, allow.json and the rest not touched
                return answer(None, "stuck", "停了：" + why, facts)
            if relay == "drop":  # right after the record; when it cannot be written, nothing else is done
                try:
                    backup, since = take_out_relays(relay_ids, going)
                except PartlyTaken as part:
                    return partly_taken(side, both, relay_ids, part)
                except (OSError, ValueError, TimeoutError) as exc:
                    return answer(None, "todo", f"config.json 沒改成：{write_failed(exc)}。移除還沒開始，什麼都沒動；"
                                                "好了再按「再試一次」。",
                                  dict(facts, confirmed=False), removal_button(side, both, mark, relay, "再試一次"))
            rep = pl.remove(side, both=both, dry_run=False, other_timeout=OTHER_SIDE_WAIT, expect=expect, app_after=True)
            own = None if rep.get("stopped") else plugin_out_later(side, home, expect[side]["plugin"],
                                                                   (rep.get("rounds") or {}).get(side))
        else:
            rep = pl.remove(side, both=both, remove_plugin=True, dry_run=True, other_timeout=OTHER_SIDE_WAIT)
            own = rep.get("plugin_out")
    except (RuntimeError, TimeoutError, OSError) as exc:
        if backup is None:
            return answer(None, "stuck", f"移除沒有做：{exc}", facts)
        rep, own = {"stopped": f"移除沒做完：{exc}"}, None  # config.json stays as he chose
    goes, stays, hand = removal_rows(side, rep, own, dry_run=not confirm)
    verdict, still, behind, pending = (relay_report(relay_ids, going, since, RELAY_TAKEUP_WAIT if backup is not None else 0)
                                       if relay else ("", {}, [], []))  # read fresh: what counts now
    for card, rows in zip((goes, stays, hand), relay_rows(relay_ids, relay, backup, still)):
        card[0:0] = rows
    behind, pending = (behind, pending) if backup is not None else ([], [])
    revoked = backup is not None and not still and not behind and not pending
    first = rep.get("both") or {}
    # Left for the owner: what stopped or needs his hands. Files in use (in_use, later_note) clean
    # themselves once let go: never counted here.
    left = bool(rep.get("stopped") or rep.get("pending") is True or first.get("error")
                or (first.get("app") or {}).get("manual") or (own or {}).get("manual"))
    waiting = bool(rep.get("in_use") or (first.get("report") or {}).get("in_use")
                   or (first.get("record") or {}).get("in_use"))
    if revoked and own and own.get("check"):  # the background part's failure says the relay went all the same
        own["check"] = [*own["check"], "--revoked"]
    facts.update({"remove": goes, "keep": stays, "by_hand": hand, "plugin_later": bool(own and own.get("later")),
                  "plugin_watch": bool(own and own.get("watch")),
                  "parts": removal_parts(side, rep, own, waiting) if confirm and not rep.get("stopped") else [],
                  "stopped": rep.get("stopped"), "plugin_out_check": (own or {}).get("check"),
                  "relay_still": sorted(still), "collectors_behind": [s for s, _ in behind],
                  "collectors_pending": pending})
    lead = ("轉送已撤回，外掛仍在：" if revoked and left else verdict if backup is not None else "")
    if rep.get("stopped"):
        return answer(None, "todo" if backup is not None else "stuck", lead + "停了：" + rep["stopped"], facts)
    if not confirm:
        what = "兩邊（Claude 和 Codex）" if both else "這一邊（" + pl.APP_NAME[side] + "）"
        if relay_ids and not relay:
            return answer(None, "todo", f"移除{what}之前先看一下：下面是會拿掉的、留著的、要你自己做的。"
                                        "config.json 的 relay_bots 裡有這一邊的機器人，先選留著還是拿掉，確定的按鈕才會出來。",
                          facts)
        marks = pl.look_marks(side, rep, rec)  # from the App lists this look checked (THE ONE SOURCE)
        if not pl.marks_known(marks):  # an App list not read for certain: no confirm button
            return answer(None, "stuck", pl.APP_UNKNOWN, facts)
        helper_say = ""
        if helper_to:
            facts["choices"] = helper_choice_buttons(side, relay, helper_to, manager)
            helper_say = (f"常駐小程式在這一邊跑：{'會先搬到 ' + pl.APP_NAME[helper_to] + ' 那一邊（搬不過去就暫停移除，什麼都不刪），再移除' if manager == 'move' else '會跟著停（斜線指令、名牌身分組沒人管）'}；"
                          "可以在下面改。")
        return answer(None, "todo", f"移除{what}之前先看一下：下面是會拿掉的、留著的、要你自己做的。" + helper_say +
                                    "確定了再按下面的按鈕。", facts,
                      removal_button(side, both, removal_mark(side, both, marks, [relay_ids, relay], helper_seen), relay,
                                     ("先搬常駐小程式，再刪這邊" if manager == "move" else None), manager))
    say = lead + "".join(f"{label}：{value}。" for label, value in facts["parts"])
    if hand:
        say += "還有幾件要你自己做，看「要你做的事」。"
    if pending:
        say += "回設定後，設定頁會再問一次收件程式套用了沒（「再查一次」）。"
    return answer(None, "todo" if (still and backup is not None) or behind or pending or (revoked and left) else "done",
                  say, facts)


def partly_taken(side, both, relay_ids, part):
    """config.json was written, then allow.json was not: what is done, what is not and why, with a
    fresh look (its own confirm button, which the removal will take) instead of the old mark."""
    names = "、".join(pl.APP_NAME.get(s, s) for s in part.sides)
    lead = (f"config.json 已改：relay_bots 拿掉了 ID {'、'.join(relay_ids)}（原檔備份在 {part.copy}）。"
            f"allow.json 裡 {names} 那一邊的轉送沒拿掉：{write_failed(part.exc, 'allow.json')}，"
            "所以它回應你的斜線指令現在還算你下的；移除還沒開始。好了再按下面的確定（已經重新看過一次）。")
    look = do_removal(side, both, relay="drop")  # the same ids (partly_note), still to be taken out
    look["say"] = lead + look["say"]
    look["facts"].update(relay_partly={"config_backup": part.copy, "allow_sides": list(part.sides),
                                       "why": write_failed(part.exc, "allow.json")})
    return look


def plugin_out(side, home, after, app_mark, run, round_=None):
    """The App step of THE FINISH run here at once (the older entry): this side's plugin out of its
    app (pl.finish_take), its receipt, then the App confirm and the last tidy once."""
    return finish_answer(side, pl.finish(side, after, 0.0, run, home, app_mark, round_, take=True))


def finish_answer(side, out):
    """How THE FINISH (pl.finish) went, as an answer: its App step, the App parts still waiting."""
    app = pl.APP_NAME[side]
    took = out.get("app") or {}
    if took.get("skipped"):
        return answer(None, "done", f"{app} 重新裝過或設定過了：背景這支什麼都沒做。", dict(out, skipped=True))
    if took.get("error") or took.get("manual") or took.get("failed"):
        step = pl.manual_step(side, took.get("ids") or [pl.PLUGIN_NAME])
        return answer(None, "stuck", f"{app} 外掛沒拿掉：{step}；拿掉後會自動確認。", out)
    if took:
        return answer(None, "done", f"{app} 外掛拿掉了。", out)
    waits = pl.app_waits()
    if waits:
        said = out.get("confirmed") or {}
        return answer(None, "todo", "App 的外掛還沒確認拿掉：" + "；".join(
            f"{pl.APP_NAME[s]}：{pl.NOT_CLOSED[said.get(s) or 'unsure']}" for s in waits), out)
    return answer(None, "done", "App 的外掛都確認拿掉了。", out)


def removal_round(text):
    """The removal round plugin-out was given (--round), or None when there is none or it does not read."""
    return pl.round_from_text(text)


def plugin_out_result(side, run, home, pid, revoked=False):
    """How the background plugin-out of one removal (`run`) went, for the removal screen still open:
    its own final state; still running; or, when it ended without one, what the app's record says
    (gone: done; still listed or unknown: to be checked by the owner, never done)."""
    got = _plugin_out_result(side, run, home, pid)
    if revoked and got["state"] == "stuck":  # the removal took the relay out first: that stays
        got["say"] = "轉送已撤回，外掛仍在：" + got["say"]
    return got


def _plugin_out_result(side, run, home, pid):
    app = pl.APP_NAME[side]
    pl.next_of_ours()  # THE APP CONFIRM and THE LAST TIDY, as any run of ours after a removal
    end = pl.read_json(plugin_out_end(side), {})
    state = end.get("state") if run and end.get("run") == run else None
    snap = pl.app_snapshot(side, home) if home else {"state": "unknown", "ids": []}
    out_now = snap["state"] != "unknown" and not snap["ids"]  # read for certain, without the plugin
    step = pl.manual_step(side, (end.get("ids") if state else None) or snap["ids"] or [pl.PLUGIN_NAME])

    def told(how, say, app_text, **more):
        last = not pl.record()["sides"]
        return answer(None, how, say, {"parts": [[f"{app} App 裡的外掛", app_text], tidy_row(side, last)], **more})
    if state == "skipped":
        return told("done", f"{app} 重新裝過或設定過了：背景那支什麼都沒做。", "重新裝過或設定過了，背景那支沒動它")
    if state == "done" or out_now:
        return told("done", f"{app} 外掛拿掉了，讀回 App 的清單確認過；重開 {app} 後就不見了。",
                    f"拿掉了，已讀回 App 的清單確認；重開 {app} 後生效")
    if state == "failed":
        why = "；".join(map(str, end.get("failed") or ["沒說原因"]))[:200]
        return told("stuck", f"{app} 外掛沒拿掉，要你手動移除：{step}。拿掉後會自動確認、做最後整理。",
                    f"要你動手：{step}；拿掉後會自動確認",
                    by_hand=[[f"{app} 外掛", f"背景沒拿掉（{why}）：{step}；拿掉後會自動確認"]])
    if state == "manual":
        return told("stuck", f"{app} 外掛要你手動拿掉：{step}。拿掉後會自動確認、做最後整理。",
                    f"要你動手：{step}；拿掉後會自動確認",
                    by_hand=[[f"{app} 外掛", f"{step}；拿掉後會自動確認"]])
    if pid and pl._pid_alive(pid):
        return told("waiting", f"{app} 外掛正在背景拿掉。", "正在背景拿掉")
    seen = f"{app} 的紀錄裡還有 {'、'.join(snap['ids'])}" if snap["ids"] else f"看不到 {app} 的紀錄（讀不到不算拿掉）"
    return told("stuck", f"待確認：背景那支結束了，沒有留下結果，{seen}。{step}；拿掉後會自動確認。",
                f"待確認：{step}；拿掉後會自動確認",
                by_hand=[[f"{app} 外掛", f"待確認（背景沒留下結果）：{step}；拿掉後會自動確認"]])


# ---------------------------------------------------------------- the always-on helper, either side (D2)
#
# One per computer (state/manager.lock), on the side config.json names ("manage_roles": "claude" or
# "codex"), with that side's Bot. `manager` looks (nothing changes); `manager --to S` shows what a
# change would do; `manager --to S --confirm --mark M` (the owner's press on what he saw) does it: on,
# off, or move. Both plugins run the same flow (dcroom-manager). A move: the new side's Bot checked
# (server, #ai-room, Manage Roles, the name-tag roles below its highest role), the helper's file on
# that side's record, its relay in allow.json (setup's own; the owner's relay_bots in config.json are
# never touched), config.json changed (the original to trash first), the old helper gone, the new one
# started and seen connected with its commands read back from Discord; only then are the old side's
# own commands (by the ids its Bot wrote down, for that Bot and this server) deleted and its relay
# taken out. Anything short of that goes back: config.json, allow.json and the record as they were,
# the old side's helper started again, the new side's commands deleted. The name-tag roles stay
# (roles-sync.json): the new side's helper keeps them. Collecting never stops: on the Claude side the
# helper hands it back to the plain collector before it ends; on the Codex side it never collected.

HELPER_LEAVE = 25.0   # seconds a change waits for the helper running now to let go of manager.lock
HELPER_ONLINE = 60.0  # seconds it waits for the new one to connect and register its commands
HELPER_BEAT = 180.0   # a heartbeat older than this: not connected (it writes one about every minute)
HELPER_TO = ("claude", "codex", "off")
HELPER_ROLE_PERMISSIONS = BASE_PERMISSIONS | BIT["manage_roles"]


def side_here(side):
    """`side` is on this computer: its plugin's install record, or a 1.9.x install (side_state
    "installed" or "legacy"). A side taken away (removed, or its removal under way) is not."""
    return pl.side_state(pl.record(), side) in ("installed", "legacy")


def helper_chosen():
    """The side config.json names to run the helper (manage_roles) while that side is on this
    computer; None otherwise. A removal never rewrites config.json, so after the side that ran the
    helper was removed it still names that side: that counts as no helper (B1), never as a side to
    start, stop or speak for. config.json is changed only by the owner's own on, off or move."""
    side = pl.helper_side()
    return side if side and side_here(side) else None


def helper_gone():
    """The side config.json still names for the helper although that side was taken away, or None."""
    side = pl.helper_side()
    return side if side and not side_here(side) else None


def helper_button(id_, label, to, mark=None):
    return button(id_, label, "manager", "--to", to, *(["--confirm", "--mark", mark] if mark else []))


def helper_note():
    note = pl.read_json(pl.STATE / "manager.json", {})
    return note if isinstance(note, dict) else {}


def helper_now():
    """What runs now, from the real thing: manager.lock held, and the heartbeat of the process holding
    it (state/manager.json: its side, process, last answered heartbeat). Never a setting or a PID alone."""
    running = lock_held("manager.lock", unknown=True)
    note = helper_note()
    side = note.get("side") if running and note_alive(note) and note.get("side") in pl.SIDES else None
    try:
        beat = float(note.get("beat") or 0) if side else 0.0
    except (TypeError, ValueError):
        beat = 0.0
    age = time.time() - beat if beat else None
    return {"chosen": helper_chosen(), "running": running, "side": side,
            "connected": age is not None and age < HELPER_BEAT, "beat_age": None if age is None else int(age)}


def helper_bot(side):
    return str(pl.side_entry(side).get("bot_id") or "")


def helper_commands_back(side):
    """The helper's slash commands, read back from Discord with `side`'s Bot: every one it wrote down
    (commands-<side>.json, for this Bot and this server) is listed under the same id and name, and
    all of its commands are there. (True, "") or (False, why)."""
    guild, bot = str(room_config().get("guild") or ""), helper_bot(side)
    noted = pl.read_json(pl.STATE / f"commands-{side}.json", {})
    ids = noted.get("ids") if isinstance(noted, dict) else None
    if not (isinstance(ids, dict) and str(noted.get("app")) == bot and str(noted.get("guild")) == guild):
        return False, "斜線指令還沒登記"
    want = set(pl.manager_commands())
    if want and set(ids) != want:
        return False, "登記的斜線指令不齊"
    token = pl.side_token(side)
    if not token:
        return False, "讀不到這一邊的金鑰"
    try:
        listed = pl.discord_call(side, token, "GET", f"/applications/{bot}/guilds/{guild}/commands")
    except Exception as exc:
        return False, f"讀不回 Discord 上的斜線指令（{type(exc).__name__}）"
    have = {str(c.get("id")): c.get("name") for c in listed if isinstance(c, dict)} if isinstance(listed, list) else {}
    wrong = [n for n, i in ids.items() if have.get(str(i)) != n]
    return (not wrong), ("Discord 上少了：" + "、".join("/" + n for n in wrong) if wrong else "")


TIDY_COMMANDS = "清掉舊的斜線指令"
TIDY_COMMANDS_HOW = f"到常駐小程式（/dcroom-manager；Codex 是 $dcroom-manager）按「{TIDY_COMMANDS}」再刪"


def leftover_commands():
    """{side: {name: id}}: the helper's slash commands still written down for a side that does not run
    it (config.json's manage_roles names the other side, or none): no helper answers them. Only a
    record for that side's Bot and this server, as everything that deletes them checks (the ids it
    wrote down; a same-named command not written down is never one of them). Files only."""
    guild, chosen, out = str(room_config().get("guild") or ""), helper_chosen(), {}
    for s in pl.SIDES:
        if s == chosen:
            continue
        noted = pl.read_json(pl.STATE / f"commands-{s}.json", {})
        ids = noted.get("ids") if isinstance(noted, dict) else None
        bot = helper_bot(s)
        if isinstance(ids, dict) and ids and bot and guild and str(noted.get("app")) == bot \
                and str(noted.get("guild")) == guild:
            out[s] = {str(n): str(i) for n, i in ids.items()}
    return out


def tidy_mark(left):
    """What a look at the leftover commands showed: them, the side running the helper, each side's
    Bot and the server. The tidy's button carries it; a look now that differs does nothing."""
    shown = {"left": left, "chosen": helper_chosen(), "bots": {s: helper_bot(s) for s in pl.SIDES},
             "guild": str(room_config().get("guild") or "")}
    return hashlib.sha256(json.dumps(shown, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def tidy_button(left):
    return button("helper-tidy", TIDY_COMMANDS, "manager", "--tidy-commands", "--mark", tidy_mark(left))


def leftover_rows(left):
    return [[f"{pl.APP_NAME[s]} 機器人留下的斜線指令", "、".join("/" + n for n in names)
             + f"（常駐小程式不在這一邊跑，沒人回答；「{TIDY_COMMANDS}」只刪記下編號的這幾個）"]
            for s, names in left.items()]


def took_row(side, took, left=False):
    """One side's commands taken away (take_helper_commands), as a row: what went, what did not and
    how to try again. `left`: those a side not running the helper had left."""
    text = ("刪了：" + "、".join(took["done"]) if took["done"] else "沒有要刪的")
    if took["failed"]:
        text += "；沒刪成：" + "；".join(took["failed"]) + f"（還記著編號：{TIDY_COMMANDS_HOW}）"
    return [f"{pl.APP_NAME[side]} 機器人" + ("留下的斜線指令" if left else "的斜線指令"), text]


def do_tidy_commands(side, mark):
    """`manager --tidy-commands --mark M`: only the helper's slash commands still written down for a
    side that does not run it (leftover_commands), deleted one by one by the ids written down (that
    Bot, this server), when a look now shows the same as the button's. Nothing else changes."""
    facts = {"side": side, "confirmed": True}
    if pl.in_hook():
        return answer(None, "stuck", "常駐小程式不在掛勾裡改：請在設定面板或對話裡做。", facts)
    rows = []
    try:
        with pl.FileLock("helper-move.lock", WINDOW_LOCK_WAIT, "busy"):
            left = leftover_commands()
            if left and mark != tidy_mark(left):
                return answer(None, "stuck", pl.CHANGED, dict(facts, rows=leftover_rows(left)))
            for s in left:
                rows.append(took_row(s, pl.take_helper_commands(s, noted_only=True), left=True))
    except TimeoutError:
        return answer(None, "waiting", "另一個常駐小程式的變更還在進行，等一下再看。", facts)
    after = leftover_commands()
    facts.update(rows=rows, helper=helper_now())
    if not rows:
        return answer(None, "done", "沒有留下的斜線指令要清。", facts)
    if after:
        facts["tidy_commands"] = tidy_button(after)
        return answer(None, "stuck", "還有沒刪成的（Discord 那邊出錯），還記著編號；等一下再按一次"
                      f"「{TIDY_COMMANDS}」。", facts)
    return answer(None, "done", "舊的斜線指令清掉了（只刪記下編號的那幾個，機器人別的指令沒動）。", facts)


def helper_bot_check(side):
    """(ok, facts, why) for running the helper with `side`'s Bot: in the server, sees #ai-room, has the
    rights the helper needs (Manage Roles too), and every name-tag role this computer made is below
    its highest role (Discord lets a Bot manage only those). When it lacks one: the invite link with
    the same rights step 5 asks for."""
    cfg = room_config()
    guild, channel, bot = str(cfg.get("guild") or ""), str(cfg.get("main") or ""), helper_bot(side)
    app = str(load_result(side).get("app_id") or bot)
    facts = {"side": side, "bot": bot, "guild": guild, "invite_url": None}
    if SNOWFLAKE.fullmatch(app) and guild:
        facts["invite_url"] = invite_url(app, HELPER_ROLE_PERMISSIONS, guild)
    token = pl.side_token(side)
    if not (guild and channel and bot and token):
        return False, facts, f"{pl.APP_NAME[side]} 這一邊的機器人還沒設定好（先用 /dcroom-setup 做完）"
    c = core()
    try:
        info, member, roles = ask_guild(token, guild, bot)
        if info is None:
            return False, facts, f"{pl.APP_NAME[side]} 的機器人不在這個伺服器裡（打開邀請連結按「授權」）"
        have = guild_permissions(info, member, roles, bot)
        missing = HELPER_ROLE_PERMISSIONS & ~have
        facts["missing"] = permission_names(missing)
        if missing:
            return False, facts, (f"{pl.APP_NAME[side]} 的機器人少了這些權限：{'、'.join(facts['missing'])}"
                                  "（再打開一次邀請連結按「授權」）")
        if not sees_channel(token, guild, channel):
            return False, facts, f"{pl.APP_NAME[side]} 的機器人看不到 #ai-room（照 /dcroom-setup 第 6 步讓它看得到）"
    except c.RateLimited:
        return False, facts, "Discord 說太快了，等一下再試"
    except (RuntimeError, ValueError, OSError) as exc:
        return False, facts, f"問不到 Discord（{type(exc).__name__}）"
    position = {str(r.get("id")): as_int(r.get("position")) for r in roles if isinstance(r, dict)}
    top = max([position.get(str(r), 0) for r in member.get("roles") or []] or [0])
    made = pl.read_json(pl.STATE / "roles-sync.json", {}).get("made")
    above = [str(name) for role, name in (made.items() if isinstance(made, dict) else ())
             if str(role) in position and position[str(role)] >= top]
    facts["roles_above"] = above
    if above and str(info.get("owner_id") or "") != bot:
        return False, facts, (f"名牌身分組 {'、'.join(above)} 排在 {pl.APP_NAME[side]} 機器人最高的身分組上面，"
                              "它管不到；到伺服器設定 → 身分組，把機器人的身分組拖到它們上面")
    return True, facts, ""


def helper_mark(to):
    """What a look at a change showed, in a few letters: the side config.json names, what runs, the
    relay in allow.json, each side's Bot and the owner's relay_bots. The confirm carries it; a look
    now that differs does nothing."""
    bots, relay = pl.allow_note()
    shown = {"to": to, "chosen": helper_chosen(), "running": helper_now()["side"], "relay": sorted(relay),
             "bots": {s: helper_bot(s) for s in pl.SIDES}, "allow": bots, "owner": pl.config_relays(),
             "sides": sorted(pl.record()["sides"])}
    return hashlib.sha256(json.dumps(shown, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def helper_rows(now=None, read_back=True):
    """The helper as 「標籤：值」 rows, read from the real thing (`read_back`: its commands read back
    from Discord too; without it, files and locks only)."""
    now = now or helper_now()
    chosen, gone = now["chosen"], helper_gone()
    rows = [["設定在哪一邊", pl.APP_NAME[chosen] if chosen else
             f"沒開（原本設定在 {pl.APP_NAME[gone]} 那一邊，那一邊已經移除；要開，在常駐小程式選在這一邊開）" if gone else
             "沒開（config.json 沒有 manage_roles）"],
            ["實際在跑", (f"{pl.APP_NAME[now['side']]} 那一邊" if now["side"] else
                          "有程式拿著它的鎖，可是沒有它的心跳" if now["running"] else "沒在跑")]]
    if now["side"]:
        rows.append(["連上 Discord", f"是（{now['beat_age']} 秒前有心跳）" if now["connected"] else "沒有（沒有最近的心跳）"])
        if read_back:
            ok, why = helper_commands_back(now["side"]) if now["connected"] else (False, "")
            rows.append(["斜線指令", "讀回 Discord 確認在" if ok else (why or "還沒確認")])
        rows += helper_register_rows(helper_note())
    return rows + leftover_rows(leftover_commands())


REGISTER_ERRORS = {"RateLimited": "Discord 說太快了", "BadListing": "Discord 回的指令清單看不懂",
                   "NotTaken": "Discord 沒收下其中幾個", "RuntimeError": "Discord 回了錯誤",
                   "OSError": "連不上 Discord", "ConnectionError": "連不上 Discord", "TimeoutError": "連不上 Discord",
                   "URLError": "連不上 Discord"}


def helper_register_rows(note):
    """What the running helper's manager.json says of putting its slash commands in, as rows, only
    when they are not all in place: still trying (the last failure's kind), some left alone (the Bot
    already has a command of that name not made here), or on Discord but not written down here."""
    rows, ok = [], note.get("commands_ok")
    left = note.get("commands_left") if isinstance(note.get("commands_left"), dict) else {}
    if ok is False and note.get("commands_error") == "NotSaved":
        rows.append(["斜線指令登記", "Discord 上登記好了，可是這台沒記下它們的編號（會自己再試著記；"
                                     "記下之前，移除時刪不到它們）"])
    elif ok is False:
        kind = str(note.get("commands_error") or "")
        try:
            wait = max(0, int(float(note.get("commands_next") or 0) - time.time()))
        except (TypeError, ValueError):
            wait = None
        rows.append(["斜線指令登記", f"還沒全部放上去，還在試（上次：{REGISTER_ERRORS.get(kind, f'出錯（{kind}）')}"
                                     f"；試了 {as_int(note.get('commands_tries'))} 次"
                                     + (f"，約 {wait} 秒後再試）" if wait is not None else "）")])
    if left:
        rows.append(["沒放上去的斜線指令", "、".join("/" + str(n) for n in left)
                     + "（機器人已經有同名、不是這裡做的指令，沒動它）"])
    return rows


def helper_choices(side, now):
    """The changes the owner can look at from here (each only a look: its confirm comes after)."""
    rec, chosen, out = pl.record(), now["chosen"], []
    for s in pl.SIDES:
        if s != chosen and pl.mine_of(rec, s):
            out.append(helper_button(f"helper-{s}", (f"搬到 {pl.APP_NAME[s]} 那邊" if chosen else
                                                     f"在 {pl.APP_NAME[s]} 那邊開"), s))
    if chosen:
        out.append(helper_button("helper-off", "關掉常駐小程式", "off"))
    return out


def helper_look(side):
    """`manager`: which side runs the helper, whether it really runs and is connected, and what can
    be done. Reads only."""
    now = helper_now()
    facts = {"side": side, "helper": now, "rows": helper_rows(now), "choices": helper_choices(side, now)}
    chosen = now["chosen"]
    gone = helper_gone()
    if not chosen and gone:
        say = f"常駐小程式沒開：原本設定在 {pl.APP_NAME[gone]} 那一邊，那一邊已經移除（斜線指令、名牌身分組沒人管）。"
    elif not chosen:
        say = "常駐小程式沒開（斜線指令、名牌身分組沒人管；兩邊照常收件）。"
    elif now["side"] == chosen and now["connected"]:
        say = f"常駐小程式在 {pl.APP_NAME[chosen]} 那一邊跑，連上 Discord 了。"
    elif now["side"] and now["side"] != chosen:
        say = f"設定寫 {pl.APP_NAME[chosen]}，實際在跑的是 {pl.APP_NAME[now['side']]} 那一邊的（它幾秒內會自己結束）。"
    else:
        say = f"常駐小程式設定在 {pl.APP_NAME[chosen]} 那一邊，現在沒有連上（{helper_back_how(chosen)}）。"
    say += "要改，按下面的選項先看會做什麼；確定了才會動。"
    return answer(None, "done", say + with_leftovers(facts), facts)


def helper_back_how(chosen):
    """What brings the helper back on this computer as it is set up now: KEEP's task when it is ours
    and covers that side; else on the Codex side its collector (every few minutes), on the Claude side
    only a sign-in or step 8's 「再啟動一次」."""
    sched, led = pl.scheduler(), pl.keep_ledger()
    if sched is not None and chosen in led["sides"] and pl.keep_task(sched, led)[0] in ("ours", "adopt"):
        return "自動重新啟動通常幾分鐘內會叫它起來，連續失敗時會久一點"
    if chosen == "codex":
        return "Codex 的收件程式在跑的話，幾分鐘內會叫它起來；不然重開機，或到 Codex 的設定面板（或打 $dcroom-setup）第 8 步按「再啟動一次」"
    return "重開機，或到 Claude 的設定面板（/dcroom-setup）第 8 步按「再啟動一次」"


def with_leftovers(facts):
    """The tidy's button in `facts` when commands are left on a side that does not run the helper, and
    a sentence saying so ("" when none)."""
    left = leftover_commands()
    if not left:
        return ""
    facts["tidy_commands"] = tidy_button(left)
    return ("；".join(f"{pl.APP_NAME[s]} 機器人還留著 " + "、".join("/" + n for n in names) for s, names in left.items())
            + f"（沒人回答）：按「{TIDY_COMMANDS}」只刪這些。")


def helper_plan(to):
    """(rows of what a change would do, the relay change in allow.json, why it cannot, facts)."""
    chosen, rec = helper_chosen(), pl.record()
    app = lambda s: pl.APP_NAME[s]  # noqa: E731
    facts = {"to": to, "from": chosen}
    if to == (chosen or "off"):
        return [], None, "已經是這樣了，不用改。", facts
    rows = [["config.json", f"manage_roles 改成 {to}（改之前備份原檔到 trash）" if to != "off"
             else "拿掉 manage_roles（改之前備份原檔到 trash）"]]
    if to != "off":
        if not pl.mine_of(rec, to):
            return [], None, f"{app(to)} 這一邊還沒裝在這台，先用 /dcroom-setup 裝好。", facts
        ok, bot_facts, why = helper_bot_check(to)
        facts["bot_check"] = bot_facts
        if not ok:
            return [], None, why + "。都好了再看一次。", facts
        rows.append([f"{app(to)} 的機器人", "在伺服器裡、看得到 #ai-room、有「管理身分組」、名牌身分組都在它下面（剛查過）"])
        rows.append(["程式", f"常駐小程式記到 {app(to)} 那一邊（移除時跟著它走）；"
                             + ("開機時由 Codex 的收件程式叫它起來" if to == "codex" else "開機捷徑改成它（它也收 Claude 的信）")])
        rows.append(["上線", f"等它連上 Discord、讀回斜線指令都在（最多 {int(HELPER_ONLINE)} 秒）；沒做到就全部回到原樣"])
    if chosen:
        rows.append([f"{app(chosen)} 那一邊", "它的常駐小程式會自己結束；"
                     + ("Claude 的收件交回一般收件程式，不會停" if chosen == "claude" else "Codex 的收件程式照跑")])
        rows.append([f"{app(chosen)} 機器人的斜線指令", "新的一邊確認好之後才刪（照它記下的編號，只刪這一套）"
                     if to != "off" else "從 Discord 拿掉（照它記下的編號，只刪這一套）"])
    relay = {"add": to if to != "off" else None, "drop": chosen}
    said = [f"加上 {app(to)} 的機器人（它回應你的斜線指令算你下的）"] if relay["add"] else []
    said += [f"拿掉 {app(chosen)} 的機器人"] if chosen else []
    rows.append(["allow.json（設定程式自己管的代發）", "；".join(said)])
    own = pl.config_relays()
    rows.append(["config.json 的 relay_bots（你手填的）", ("不動：" + "、".join(own)) if own else "沒有，不動"])
    rows.append(["名牌身分組", "留著，由新的一邊接著管" if to != "off" else "留著（關掉後沒人更新，要刪自己到伺服器設定刪）"])
    rows.append(["兩邊收件", "照常，不受影響"])
    return rows, relay, "", facts


def helper_preview(side, to):
    """`manager --to S`: what the change would do, and its confirm button. Nothing changes."""
    rows, relay, why, facts = helper_plan(to)
    facts.update(side=side, rows=rows, confirmed=False, helper=helper_now())
    if why:
        return answer(None, "stuck" if rows == [] and "已經" not in why else "done", why, facts)
    what = ("關掉常駐小程式" if to == "off" else
            f"把常駐小程式{'搬到' if facts['from'] else '開在'} {pl.APP_NAME[to]} 那一邊")
    return answer(None, "todo", f"{what}之前先看一下會做什麼；確定了再按下面的按鈕。", facts,
                  helper_button("helper-confirm", "確定" + what, to, helper_mark(to)))


def wait_for(test, seconds, every=0.5):
    end = time.time() + seconds
    while True:
        if test():
            return True
        if time.time() >= end:
            return False
        time.sleep(every)


def helper_argv(side):
    """What starts the helper on `side`: the Claude side's sign-in program (it also collects), or
    the helper alone with the Codex Bot (the Codex program collects and starts it at sign-in)."""
    if side == "claude":
        return collector_argv("claude", True)
    return [windowless_python(), "-B", str(pl.ROOM / MANAGER), "--side", side]


def helper_start(side):
    if not side_here(side):  # never a program for a side taken off this computer (B1)
        raise OSError(f"{side} is not installed here")
    argv = helper_argv(side)
    if not argv[0]:
        raise OSError("no usable Python")
    if not lock_held("manager.lock"):
        why = start_resident(side, "helper", argv, "helper-move")["why"]  # under helper-move.lock: the caller's, or taken there
        if why:
            raise OSError(why)


def helper_up(side):
    """R6: config.json already names `side` for the helper and nothing moves it, so no move starts it
    (helper_change): started here when it does not run, then checked as a move checks it (its heartbeat
    from this side, connected, its slash commands read back from Discord). "" when ready, else why not."""
    try:
        with own_lock("helper-move.lock", WINDOW_LOCK_WAIT, "busy"):
            helper_start(side)
            if wait_for(lambda: helper_now()["side"] == side and helper_now()["connected"]
                        and helper_commands_back(side)[0], HELPER_ONLINE, every=1.0):
                return ""
    except TimeoutError:
        return "另一個常駐小程式的變更還在進行，等一下再按「再啟動一次」"
    except OSError as exc:  # a reason said in words (start_resident's), else its kind
        return f"啟動不了（{exc if str(exc) and not str(exc).isascii() else type(exc).__name__}）"
    now = helper_now()
    return (f"{int(HELPER_ONLINE)} 秒內沒看到它在跑" if now["side"] != side else
            "沒有連上 Discord" if not now["connected"] else helper_commands_back(side)[1] or "斜線指令沒讀回來")


def claude_signin(on):
    """The Claude side's sign-in shortcut and its progress follow the helper: the helper (it also
    collects) when it runs there, else the plain collector. Only a shortcut setup made is changed."""
    progress = load_progress("claude")
    if progress:
        progress["manager"] = bool(on)
        save_progress("claude", progress)
    try:
        if WINDOWS and pl.our_shortcut("claude"):
            argv = collector_argv("claude", on)
            if argv[0] and not shortcut_ok("claude", argv):
                write_shortcut("claude", argv)
    except OSError as exc:  # OwnerEdited too: his shortcut stays as he made it
        return f"Claude 的開機捷徑沒改（{type(exc).__name__}）：到 /dcroom-setup 第 8 步按「再啟動一次」"
    return ""


def set_helper_side(to):
    """config.json's manage_roles: `to`, or none ("off"). The original to trash first."""
    cfg = json.loads((pl.ROOM / "config.json").read_bytes().decode("utf-8-sig"))  # strict: never written over a broken one
    if not isinstance(cfg, dict):
        raise ValueError("config.json is not an object")
    if to in pl.SIDES:
        cfg["manage_roles"] = to
    else:
        cfg.pop("manage_roles", None)
    return write_owner_config(cfg)


def helper_change(to):
    """The change itself (helper_plan says what): (ok, rows done, why not). On failure everything
    goes back to how it was, the old side's helper started again."""
    old, done = helper_chosen(), []
    named = pl.helper_side()  # as config.json says it, a removed side's too (its helper may still run)
    restore = named if named and side_here(named) else old  # a go-back never names a side taken away
    relay_before = pl.allow_note()[1]
    app = pl.APP_NAME
    placed = False

    def back(why):
        undo = []
        try:
            if pl.helper_side() != restore:
                set_helper_side(restore or "off")
                undo.append("config.json 改回原樣" if restore == named else "config.json 拿掉了 manage_roles"
                            f"（原本寫的 {app[named]} 那一邊已經移除）")
        except (OSError, ValueError) as exc:
            undo.append(f"config.json 沒改回去（{type(exc).__name__}）")
        if to in pl.SIDES:
            wait_for(lambda: helper_now()["side"] != to, HELPER_LEAVE)
            took = pl.take_helper_commands(to, noted_only=True)  # by the ids it wrote down, as it made each
            if took["done"]:
                undo.append(f"{app[to]} 機器人剛登記的斜線指令刪了")
            if took["failed"]:
                undo.append(f"{app[to]} 機器人剛登記的斜線指令沒刪成：" + "；".join(took["failed"])
                            + f"（還記著編號：{TIDY_COMMANDS_HOW}）")
            if to not in relay_before:
                pl.allow_bot(to, helper_bot(to), relay=False)
            if placed:
                pl.place_helper(to, False)
        if old:
            claude_signin(old == "claude")
            try:
                if not wait_for(lambda: not lock_held("manager.lock"), HELPER_LEAVE):
                    undo.append(f"常駐小程式還沒停下來，{app[old]} 那一邊的沒重新啟動（用 /dcroom-status 看）")
                else:
                    helper_start(old)
                    # Said only once it is seen: the lock held and its own note saying the old side
                    if wait_for(lambda: helper_now()["side"] == old, HELPER_ONLINE):
                        undo.append(f"{app[old]} 那一邊的常駐小程式重新啟動、跑起來了")
                    else:
                        undo.append(f"{app[old]} 那一邊的常駐小程式啟動了，{int(HELPER_ONLINE)} 秒內還沒看到它跑起來"
                                    "（用 /dcroom-status 看）")
            except OSError:
                undo.append(f"{app[old]} 那一邊的常駐小程式沒重新啟動（重開機會回來）")
        elif to == "claude":
            claude_signin(False)
        return False, done + [["回到原樣", "；".join(undo) or "沒動到什麼"]], why

    if to in pl.SIDES:
        ok, text = pl.place_helper(to, True)
        if not ok:
            return False, done, f"常駐小程式放不到 {app[to]} 那一邊：{text}"
        placed = True
        pl.allow_bot(to, helper_bot(to), relay=True)
    try:
        copy = set_helper_side(to)
    except (OSError, ValueError) as exc:
        return back(f"config.json 沒改成：{write_failed(exc)}")
    done.append(["config.json", f"manage_roles {'改成 ' + to if to in pl.SIDES else '拿掉了'}（原檔備份在 {copy}）"])
    # The helper of the side named before lets go first: a side just removed too (its helper ends
    # within seconds of its removal), never started over while it still holds manager.lock
    if (old or named) and not wait_for(lambda: not lock_held("manager.lock"), HELPER_LEAVE):
        return back(f"{app[old or named]} 那一邊的常駐小程式 {int(HELPER_LEAVE)} 秒內沒結束（可能還在跑更新前的版本；重開機後再試）")
    if to in pl.SIDES:
        note = claude_signin(to == "claude") if "claude" in (to, old) else ""
        if note:
            done.append(["開機捷徑", note])
        try:
            helper_start(to)
        except OSError as exc:
            return back(f"{app[to]} 那一邊的常駐小程式啟動不了（{type(exc).__name__}）")
        if not wait_for(lambda: helper_now()["side"] == to and helper_now()["connected"]
                        and helper_commands_back(to)[0], HELPER_ONLINE, every=1.0):
            now = helper_now()
            why = ("沒有連上 Discord" if not now["connected"] else helper_commands_back(to)[1] or "斜線指令沒讀回來")
            return back(f"{app[to]} 那一邊的常駐小程式 {int(HELPER_ONLINE)} 秒內沒準備好：{why}")
        done.append([f"{app[to]} 那一邊", "常駐小程式在跑、連上 Discord，斜線指令讀回來確認在"])
    elif old == "claude":
        note = claude_signin(False)
        if note:
            done.append(["開機捷徑", note])
    if old:
        done.append(took_row(old, pl.take_helper_commands(old)))
        pl.allow_bot(old, helper_bot(old), relay=False)
        pl.place_helper(old, False)
        done.append([f"{app[old]} 那一邊", "常駐小程式結束了；收件照常"])
    for s in leftover_commands():  # every other side that does not run it now: only what it wrote down
        if s != old:
            done.append(took_row(s, pl.take_helper_commands(s, noted_only=True), left=True))
    if old == "claude" and side_here("claude") and not lock_held("receiver-claude.lock"):
        argv = collector_argv("claude", False)
        if argv[0] and not wait_for(lambda: lock_held("receiver-claude.lock"), 10):
            start_resident("claude", "program", argv, "helper-move")  # the helper hands it back before it ends; this when it could not
    done.append(["allow.json", "代發：" + ("、".join(app[s] for s in pl.allow_note()[1]) or "沒有")])
    return True, done, ""


def do_helper(side, to, confirm=False, mark=None):
    """`manager [--to S [--confirm --mark M]]`."""
    if pl.in_hook():
        return answer(None, "stuck", "常駐小程式不在掛勾裡改：請在設定面板或對話裡做。", {"side": side})
    if to is None:
        return helper_look(side)
    if not confirm:
        return helper_preview(side, to)
    rows, relay, why, facts = helper_plan(to)
    facts.update(side=side, confirmed=True)
    if why:
        return answer(None, "stuck", why, facts)
    if mark != helper_mark(to):
        return answer(None, "stuck", pl.CHANGED, facts)
    if not WINDOWS and to in pl.SIDES:
        return answer(None, "stuck", "常駐小程式目前只支援 Windows。", facts)
    before = len(STARTED)
    try:
        with own_lock("helper-move.lock", WINDOW_LOCK_WAIT, "busy"):
            ok, done, why = helper_change(to)
    except TimeoutError:
        return answer(None, "waiting", "另一個常駐小程式的變更還在進行，等一下再看。", facts)
    facts.update(rows=done, helper=helper_now(), ok=ok)
    left = with_leftovers(facts)  # what could not be deleted: named, with the one action that retries it
    if not ok:
        return start_facts(side, answer(None, "stuck", f"沒改成，已經回到原樣：{why}。" + left, facts), STARTED[before:])
    what = "關掉了" if to == "off" else f"現在在 {pl.APP_NAME[to]} 那一邊跑"
    return start_facts(side, answer(None, "done", f"常駐小程式{what}。兩邊照常收件。" + left, facts), STARTED[before:])


# -- the status both sides show (dcroom-status): each read from the real thing

def collecting_row(side):
    """Whether mail for this side's conversations is collected now: the always-on collector's lock
    held, or a waiter's (poller lock), and when the last round ran (its cursor)."""
    if lock_held(f"receiver-{side}.lock", unknown=True):
        how = "在收（常駐收件程式在跑）"
    elif lock_held(f"poller-{side}.lock", unknown=True):
        how = "在收（閒著的對話自己在等信）"
    else:
        how = "沒在收（收件程式沒在跑）"
    cursor = pl.read_json(pl.STATE / f"poll-cursor-{side}.json", {})
    try:
        last = time.time() - float(cursor.get("__last_poll") or 0) if isinstance(cursor, dict) and cursor.get("__last_poll") else None
    except (TypeError, ValueError):
        last = None
    return how + (f"；上次收件 {int(last)} 秒前" if last is not None and last >= 0 else "")


# A RESIDENT PROGRAM STILL ON THE OLD BUILD (X4). An update replaces the files; a collector or a helper
# already running goes on with what it loaded until it is started again (the next sign-in, or 「再啟動
# 一次」). Only step 8's own check said so (collector_old); once setup was finished nothing did, while
# the status said 「在收（常駐收件程式在跑）」 and 「設定好了」. Both status answers now say it, one line
# for each program, judged exactly as step 8 judges it: the running program's own note (the files it
# runs, the core it loaded) against the shared folder. Nothing is restarted here. The side asking
# gets step 8's button for its own collector (start_button: `do start`, which ends the old one and
# starts the new); the other side's is started again from that side: whether `do start` starts the
# helper with it (--with-manager) is that side's own choice, which only its panel or guide knows.
# What cannot be told is not said: a note of a process that is gone, a lock that cannot be looked at.
# The helper is judged on its own note (manager.json: the core it loaded and its files' hashes, as a
# collector writes them), whether it collects (the Claude side's) or runs apart (the Codex side's).
# A helper from before it wrote these down is said to be of a version not known (HELPER_UNKNOWN),
# unless it is the very process that collects: then the collector's note is its own.

RESTART_AT = {"claude": "Claude 的設定面板（/dcroom-setup）", "codex": "Codex 的設定面板（或打 $dcroom-setup）"}


def receiver_note(side):
    note = pl.read_json(pl.STATE / f"receiver-{side}.json", {})
    return note if isinstance(note, dict) else {}


def behind_line(note):
    """「還在跑更新前的版本（建置 X），要再啟動一次才會用新的（建置 Y）」: X from the running program's own
    note, Y from the shared folder. Between two versions the versions are named too. A number that
    is not known, or the same on both (only the files differ), is left out."""
    shared = pl.core_info(pl.ROOM) or {}
    loaded = note.get("core") if isinstance(note.get("core"), dict) else {}
    short = not loaded.get("version") or str(loaded.get("version")) == str(shared.get("version"))

    def name(info):
        build = pl.build_of(info)
        return " ".join(x for x in ("" if short else str(info.get("version") or ""), f"建置 {build}" if build else "") if x)

    was, new = name(loaded), name(shared)
    if was == new:
        was = new = ""
    return "還在跑更新前的版本" + (f"（{was}）" if was else "") + "，要再啟動一次才會用新的" + (f"（{new}）" if new else "")


def receiver_behind(side):
    """That line for this side's always-on collector while it still runs what an update replaced
    (collector_old, as step 8 judges it), else None; None too when its note is of a process gone."""
    note = receiver_note(side)
    return behind_line(note) if note_alive(note) and collector_old(side, python=False) else None


HELPER_UNKNOWN = "看不出在跑哪個版本（它開始跑時沒有記下來），再啟動一次就看得出來"


def helper_collects(now):
    """The helper running now is the very process that collects for its side (the Claude side's):
    the collector's note, of a process that runs, has the helper's process id."""
    side, note = now["side"], helper_note()
    if not side:
        return False
    collector = receiver_note(side)
    return note_alive(collector) and collector.get("pid") == note.get("pid")


def helper_behind(now):
    """That line for the helper running now (`now`: helper_now()), else None, from its own note
    (manager.json: the core it loaded and the hashes of its files, as a collector writes them),
    whichever process collects. A note of a helper from before it wrote these down: when that
    helper is the collector, the collector's note is the same process's; otherwise HELPER_UNKNOWN,
    never said to be up to date or old."""
    side, note = now["side"], helper_note()
    if not side:
        return None
    files = note.get("files") if isinstance(note.get("files"), dict) and note.get("files") else None
    core = note.get("core") if isinstance(note.get("core"), dict) else None
    if files is None and core is None:
        return receiver_behind(side) if helper_collects(now) else HELPER_UNKNOWN
    shared = pl.core_info(pl.ROOM)
    old = runs_old(files) or (shared is not None and core is not None and loaded_older(note, shared))
    return behind_line(note) if old else None


# THE SWITCH of Python (build 91). python.txt is the one file the hooks read, every run; the sign-in
# shortcut, KEEP's task and a program already running each hold the Python they were written or started
# with. So after python.txt is pointed at another Python (the room's own, downloaded on a computer that
# was set up with the owner's), those three still use the one before it, and nothing moves them by
# itself: when the owner later takes that Python away, they stop without a word. switch_left lists
# them, read now; `do repoint` moves them, both sides, and only what is there and still setup's own: a
# shortcut that is the owner's (or gone) and a task that is absent, switched off or changed stay exactly
# as they are, nobody is enrolled, no second shortcut is made (「再啟動一次」, `do start`, is the owner's
# own ask to put them in place again). A program is ended and started again only when its own note says
# another Python runs it, one side after the other: a side that did not come back keeps the next one
# from being ended. Every step may be run again; what is left is said place by place, never "the rest".
PYTHON_WAS = "還指著原本的 Python（{path}）"
REPOINT_WAIT = 20.0  # seconds a program started for the switch is waited for to say which Python runs it
PASS_WAIT = 15.0  # seconds a pass of KEEP's task under way is waited for before a program is ended
ROUND_WAIT = 30.0  # seconds a program started for the switch is waited for to report a round it collected (THE TAKE-OVER)
ROUND_FRESH = 120.0  # a round older than this says nothing of now (a collector looks every 4 to 30 seconds)
HELPER_FOLLOWS = 330.0  # seconds a collector started again is given to bring its side's helper back (it looks every 5 minutes)


def python_line(note):
    return f"還在用原本的 Python（{note.get('python')}），要再啟動一次才會改用討論室現在用的那一份"


def started_sides(rec):
    """The sides THE SWITCH covers: on record, and started under the plugin before (KEEP's ledger has
    the side, or its progress says a start ran)."""
    led = pl.keep_ledger()
    return [s for s in pl.SIDES if pl.mine_of(rec, s) and (s in led["sides"] or load_progress(s).get("started_at"))]


def side_argv(side):
    """(argv, manager) of a side's always-on program as it was last started (step 8's own judgment:
    the helper when it was started there and config.json still names this side), with python.txt's
    Python as it is now."""
    progress = load_progress(side)
    # as step 8 judges it: a progress that does not say (one written anew, one from before it was
    # kept there) leaves it to config.json, never to "the plain collector"
    asked = bool(progress.get("manager")) if "manager" in progress else runs_manager(side)
    manager = asked and helper_chosen() == side
    return collector_argv(side, manager), manager


def helper_apart(now):
    """The helper runs as a process of its own (the Codex side's: its collector starts it), so the
    collector's start does not start it again."""
    return bool(now["side"]) and note_alive(helper_note()) and not helper_collects(now)


def switch_left(rec, now, side=None):
    """[(what, its side, the line)]: each place that still starts or runs an always-on program with a
    Python in another folder than the one python.txt names, of the sides THE SWITCH covers
    (started_sides: what is listed is what `do repoint` moves), and a side's collector that setup
    asked to end and that is not back (collector_down: what `do repoint` brings back). Setup's own shortcut of a side; the
    task as the scheduler shows it now (ours: the action the ledger wrote; one that cannot be read
    now: what the ledger last wrote, said as that), for `side` when it is enrolled; a side's running
    collector, and the helper when it is a process of its own, by their own notes (one whose files
    are older too is said by programs_behind: one start does both). Reads only."""
    noted = pl.noted_python()
    if noted is None or not WINDOWS:
        return []
    out, sides = [], started_sides(rec)
    for s in sides:
        ours = pl.our_shortcut(s)
        if ours and ours.get("target") and not pl.same_place(Path(ours["target"]).parent, noted.parent):
            out.append((f"{pl.APP_NAME[s]} 的開機捷徑", s, PYTHON_WAS.format(path=ours["target"])))
        note = receiver_note(s)
        if note_alive(note) and collector_old(s) and not collector_old(s, python=False):
            out.append((f"{pl.APP_NAME[s]} 的收件程式", s, python_line(note)))
        elif collector_down(s):  # ended for the switch (or a start) and not back: the same button brings it back
            out.append((f"{pl.APP_NAME[s]} 的收件程式", s, "被請去結束之後還沒啟動回來，現在沒在收訊息"))
        elif unsaid(s, note):  # it cannot be told which Python runs it: said, with the button, never taken for moved
            out.append((f"{pl.APP_NAME[s]} 的收件程式", s, UNSAID_LEFT))
        elif owed_left(s):  # the switch started it again and has not seen it collect: asked again from here
            out.append((f"{pl.APP_NAME[s]} 的收件程式", s, HELD_LEFT if switch_owes(s) == float("inf") else OWED_LEFT))
    led = pl.keep_ledger()
    enrolled = [s for s in sides if s in led["sides"]]

    def elsewhere(action):  # the Python an action of the task names, when it is in another folder than python.txt's
        exe = action.get("exe") if isinstance(action, dict) else None
        return str(exe) if exe and not pl.same_place(Path(str(exe)).parent, noted.parent) else None
    wrote = elsewhere(led.get("action"))
    meant = elsewhere(led["intent"].get("action")) if isinstance(led.get("intent"), dict) else None
    sched = pl.scheduler() if enrolled and (wrote or meant) else None  # asked only when what setup wrote names another Python
    if sched is not None:
        try:
            state = pl.keep_task(sched, led)[0]
        except Exception:  # noqa: BLE001 - not read now: said from what the ledger last wrote
            state = "unknown"
        exe = meant if state == "adopt" else wrote if state in ("ours", "unknown") else None
        if exe:
            line = PYTHON_WAS.format(path=exe) if state != "unknown" else f"現在查不到；上次寫的是原本的 Python（{exe}）"
            out.append(("自動重新啟動的排程", side if side in enrolled else enrolled[0], line))
    if helper_apart(now) and now["side"] in sides and not helper_behind(now) and runs_other_python(helper_note()) is True:
        out.append(("常駐小程式", now["side"], python_line(helper_note())))
    return out


def repoint_button(side):
    return button("repoint", "把這幾處也換過去", "do", "repoint", "--side", side)


def left_said(left):
    return "還沒跟著換的：" + "；".join(f"{what}{line}" for what, _, line in left) + "。"


def repoint_shortcut(side, argv, manager=None):
    """A side's sign-in shortcut follows python.txt, only while it is setup's own and as setup made
    it (claude_signin's rule): "moved", "same", "not_ours" (none of setup's, or the owner changed it:
    it stays, and no second one is made), "held" (setup's own, which a program holds now so it cannot
    be read: not touched, asked again), "edited" (changed while it was being replaced: his), or
    "failed". THE SWITCH changes the Python, never which program a shortcut starts: where the Claude
    side's starts the other of the two (the helper, the plain collector) than `manager` says (what
    side_argv made of the progress and config.json), it goes on starting the one it starts now,
    with python.txt's Python. Under the side's start lock (the caller's)."""
    try:
        pl.settle_shortcut(side)
        ours = pl.our_shortcut(side)
        if not ours:
            return "held" if pl.held_shortcut(side) else "not_ours"
        if manager is not None and side == "claude":
            starts = pl.HELPER in str(ours.get("args") or "")
            if starts != bool(manager):
                argv = collector_argv(side, starts)
        return "moved" if write_shortcut(side, argv, only=True) else "same"
    except OwnerEdited:
        return "edited"
    except OSError:
        return "failed"


def ended_by_ask(side):
    """This side's collector does not run since setup asked it to end (stop_old_collector's note,
    marked a restart: a start, or a switch cut short before its own start) and none was started
    after: the last note of a collector is of one begun before that ask. Who asked brings it back.
    When that ask was made (its time), else 0.0."""
    gone, note = pl.read_json(pl.STATE / f"removed-{side}.json", {}), receiver_note(side)
    try:
        when = float(gone.get("when") or 0) if isinstance(gone, dict) and gone.get("restart") is True else 0.0
        return when if when > float(note.get("started") or 0) else 0.0
    except (TypeError, ValueError):
        return 0.0


UNSAID_LEFT = "看不出它用哪一份 Python（它跑的是討論室更新前的程式，不會記下來；外掛把討論室的程式更新好之後才看得出來）"
OWED_LEFT = "換 Python 時重新啟動過，還沒看到它收到信"
HELD_LEFT = "設定紀錄這一刻讀不到（檔案正被別的程式開著），看不出這一邊換好了沒"  # not read now: neither owed nor done


def unsaid(side, note=None):
    """This side's collector runs, and its own note, of a process that runs, names no Python (a
    core from before build 91 writes none) while its files are the shared folder's as they are (one
    whose files were replaced since is behind by them: collector_old, a start does both). Which
    Python runs it cannot be told from here: it is not ended on that, and never said to have moved."""
    note = receiver_note(side) if note is None else note
    return bool(note_alive(note) and lock_held(f"receiver-{side}.lock") and runs_other_python(note) is None
                and pl.noted_python() is not None and not collector_old(side, python=False))


def switch_began(side):
    """THE TAKE-OVER, across asks: written into the side's progress (the time) right before THE
    SWITCH asks its running program to end, or starts one that is down. From then on the switch has
    this side's program to see collecting (switch_owes), whatever becomes of the one it starts. In
    milliseconds (a progress keeps whole numbers only): the program ended began before it, however
    short a while, and the one started begins after it. OSError when the progress cannot be read
    now (progress_now): nothing is written over what was kept, and nothing is ended on a time
    that is not kept."""
    progress = progress_now(side)
    progress["switch_ms"] = int(time.time() * 1000)
    save_progress(side, progress)


def switch_owes(side):
    """When THE SWITCH last ended or started this side's program (switch_began), as long as no
    always-on program of this side begun since then has collected. Else 0.0. That is the
    collector's own to say, at the time, and it stays said: THE TAKE-OVER'S MARK in the report of
    its rounds (the core's _note_round: a whole round, by what this side's conversations followed
    then, handed out, made by the always-on program; kept through later rounds, through the
    program's end and through whoever collects next). Never the last round alone: one that read
    the main channel and not a thread a conversation follows took nothing over, and a later round
    held back, or a program gone, does not undo a take-over that was made (Codex's review of
    9bcd03e). Whether it collects NOW is collected(), asked before another side's program is ended.
    One the switch started that ended before a whole round is still owed, on the next ask as well:
    it is started again, and the side after it is not ended. One that collected and ended later is
    no longer the switch's: the owner's own stop is never undone."""
    try:
        at = float(progress_now(side).get("switch_ms") or 0) / 1000.0  # not read now is not "never"
        if not at:
            return 0.0
        report = pl.read_json(pl.STATE / f"poller-{side}.json", {})
        whole = report.get("whole") if isinstance(report, dict) else None
        try:
            if isinstance(whole, dict) and float(whole["began"]) > at:
                return 0.0
        except (KeyError, TypeError, ValueError):
            pass  # a mark that names no program: none
        return at
    except Exception:  # noqa: BLE001 - not read now: nothing is taken for seen
        return float("inf")


def owed_left(side):
    """The switch still owes this side a take-over (switch_owes) and the same button can do
    something about it: its program runs (it is looked at again), or a start may be made, or is
    refused only for this moment. One whose plugin is off or gone is not started from here."""
    if not switch_owes(side):
        return False
    if lock_held(f"receiver-{side}.lock", unknown=True):
        return True
    why = start_refused(side)
    return not why or refusal_passes(why)


def start_refused(side):
    """Why a start of `side`'s program asked for now would be refused ("" when it may be made): what
    setup's own start and a pass of the task both look at (pl.keep_skip, as the ask of a start): a
    removal under way, an install or a move, the plugin off or gone from its App. Read before a
    running program is asked to end: one that could not be started again is left running."""
    try:
        rec, entry = pl.record(), pl.keep_ledger()["sides"].get(side)
        if pl.mine_of(rec, side):
            return pl.keep_skip(side, rec, entry if isinstance(entry, dict) else {"since": float("inf")},
                                {"op": "start"}, automatic=False)
        own = pl.ASK_SKIPS["start"].format(side=side)  # a 1.9.x side, as _start_chain looks: only what is under way
        return next((f"正在安裝、搬移或啟動（{n}）" for n in ("install.lock", "helper-move.lock", f"start-{side}.lock")
                     if n != own and pl.lock_in_use(n)), "")
    except Exception as exc:  # noqa: BLE001 - not read: nothing is ended
        return f"現在看不出能不能把它啟動回來（{type(exc).__name__}）"


def refusal_passes(why):
    """That refusal (start_refused's) is of this moment: something under way, or not readable now.
    The others last until the owner changes something (the plugin off or out of its App, the side
    removed): a program is not to be started from here then."""
    return why.startswith(("正在", "紀錄暫時", "現在看不出"))


def collector_down(side):
    """This side's collector does not run because setup asked it to end and nothing was started since
    (ended_by_ask), no start made after that ask may still come up, and a start may be made now: the
    one `do repoint` brings back, so it is listed and the button is there. Reads only."""
    if lock_held(f"receiver-{side}.lock", unknown=True):
        return False
    asked = ended_by_ask(side)
    if not asked:
        return False
    progress = load_progress(side)
    if just_started(progress) and float(progress.get("started_at") or 0) + 1 >= asked:
        return False
    return not start_refused(side)


TAKEN = ("yes", "none")  # collected(): the next side's program may be ended


def entry_whole(entry):
    """Is a registry entry what a registration writes: what the core takes for one (_is_entry: a side
    that is one of the two exactly, a conversation and its tag named by text, its threads and other
    names lists of text or none), with nothing blank around the conversation's id? One that is not
    cannot be told to be another side's, so collected() reads no side into it; the registry is left
    as it is. Told by what is written, not by listing what may be wrong with it."""
    return core()._is_entry(entry) and entry["session"] == entry["session"].strip()


def collected(side, note=None, said=None):
    """THE TAKE-OVER: whether this side's collector, as it runs now (`note`, its own), is seen
    collecting. Before the other side's program is ended for the switch, the one before it must be:
      "none"     no conversation of this side is registered now: no round is made, none is waited for
      "yes"      the report of the one holding poller-<side>.lock is this very process's, and its
                 last round, made after this program began (the core's THE ROUND'S REPORT), read the
                 main channel and every thread this side's conversations follow now, but for those
                 the round found gone; nothing new in them is read all the same. Never by the time
                 of the last poll (it moves on after five minutes of nothing read), by what a round
                 returned, or by an error file being there or not
      "token"    that round was skipped: the collector has no token this Windows user can read
      "failing"  that round could not read the main channel, or a thread they follow (which ones:
                 `said["unread"]`, when a dict is given)
      "held"     that round read what is needed and handed out nothing of it: a channel (one this
                 side follows or not) could not be read just then, and the collector waits for it,
                 up to five minutes, lest a stop said there be passed by (`said["unread"]`: which)
      "old"      the collector runs a core that does not report its rounds (before build 94)
      "entry"    the registry holds an entry that is not what a registration writes (entry_whole()):
                 it may be this side's, and waiting does not mend it (which ones, by their tags:
                 `said["entries"]`, when a dict is given). Never "none" then.
      "no"       no round of its own after it began (yet), or none in the last two minutes (nor one
                 dated after now: the clock was set back, the next round says); one from before a
                 conversation joined, or followed another thread (a thread first seen in a round is
                 read by the next); or what is needed now cannot be told here: the registry cannot
                 be read this moment, or is not whole (never "none" then)."""
    note = receiver_note(side) if note is None else note
    try:
        c = core()
        main = str(c.config()["main"])
        try:
            data = c.registry_now()  # read for certain: one half written is not "nobody is registered"
        except c.NotARegistry as exc:
            data = exc.data  # whole, but not a registry: only to tell which entries are wrong ("entry")
        sessions = data.get("sessions") if c.REGISTRY.exists() else []
        if not isinstance(sessions, list):
            return "no"
        odd = [entry for entry in sessions if not entry_whole(entry)]
        if odd:
            if isinstance(said, dict):
                said["entries"] = [str(e.get("label") or "")[:40] if isinstance(e, dict) else "" for e in odd]
            return "entry"
        need = set()
        for entry in sessions:
            if entry.get("side") == side:
                need |= {main} | {str(ch) for ch in c.channels_for(entry, main)}
    except Exception:  # noqa: BLE001
        return "no"
    if not need:
        return "none"
    report = pl.read_json(pl.STATE / f"poller-{side}.json", {})
    if not isinstance(report, dict) or not note.get("pid") or report.get("pid") != note.get("pid") \
            or report.get("released") or not lock_held(f"poller-{side}.lock"):
        return "no"
    if "round" not in report:
        return "old"
    got = report["round"]
    try:
        if not isinstance(got, dict) or float(got["t"]) < float(note.get("started") or 0) \
                or not 0 <= time.time() - float(got["t"]) <= ROUND_FRESH:
            return "no"
    except (KeyError, TypeError, ValueError):
        return "no"
    if got.get("skipped"):
        return "token" if got["skipped"] == "token" else "no"  # "none": a conversation joined since
    read, failed, gone = ({str(ch) for ch in got.get(k) or []} for k in ("read", "failed", "gone"))
    if main not in read or need & failed:
        if isinstance(said, dict):
            said["unread"] = sorted((need & failed) | ({main} - read))
        return "failing"
    if got.get("held"):
        if isinstance(said, dict):
            said["unread"] = sorted(failed)
        return "held"
    return "yes" if need <= read | gone else "no"


def repoint_program(side, argv, helper=False):
    """A side's always-on program, ended and started again only when it runs and its own note says
    another Python runs it than python.txt names; or says nothing of its Python while it runs files
    since replaced (one from before build 91: started while python.txt named the Python before, and to
    be started again for its files anyway); or `helper`: the helper runs on this side as a process of
    its own with the Python before (it ends by the same ask, and the collector started again brings
    it back with its own Python). One that does not run because setup asked it to end before and
    nothing was started since (ended_by_ask: a switch cut short, a start refused) is brought back.
    Before a running one is asked to end: a start must be possible now (start_refused), and a pass of
    the task under way is let end. {"state": not_running | same | unknown (its lock or its note cannot
    be read, or it has just begun; "why": "held" when the side's progress, where the switch keeps
    its time, cannot be read now: nothing done) | blocked (a start would be refused now: not ended)
    | changed (while the pass was waited for, the program, python.txt, which program this side runs
    or whether it may be started changed: not ended, looked at anew by the next ask)
    | down (ended before, and a start is refused this moment) | moved (up again, its note names
    python.txt's, and it is seen collecting: THE TAKE-OVER, "collects": how) | silent (it runs on
    python.txt's and is not seen collecting, "why": collected()'s: the next side is not ended) |
    pending (started, not seen up on it yet) |
    waiting (a pass under way: nothing done; or asked to end and not ended yet) | failed (ended, not
    started: the next ask brings it back) | busy, "why"; "started": this ask started it}."""
    lock = f"receiver-{side}.lock"
    try:
        with own_lock(f"start-{side}.lock", WINDOW_LOCK_WAIT, "busy"):
            held = lock_held(lock, unknown=None)
            if held is None:
                return {"state": "unknown"}
            if held:
                note = receiver_note(side)
                other = runs_other_python(note) if note_alive(note) else None
                if other is None and note_alive(note) and collector_old(side, python=False):
                    other = True  # from before build 91: no Python in its note, and behind by its files anyway
                if other is False and helper:
                    other = True  # the helper beside it still runs with the Python before
                if other is None:  # "unsaid": a process that runs, and its note names no Python
                    return {"state": "unknown", **({"why": "unsaid"} if note_alive(note) else {})}
                if other is False:  # on python.txt's already (an earlier ask started it): seen collecting, or the next is not ended
                    said = {}
                    how = collected(side, note, said)
                    if how in TAKEN:
                        return {"state": "same"}
                    if not (how == "old" and collector_old(side, python=False)):
                        return {"state": "silent", "why": how, **said}
                    # it cannot say what it reads, and runs files since replaced: started again as
                    # one on the Python before is, so that the one started says
                why = start_refused(side)
                if why:
                    return {"state": "blocked", "why": why}
                # A pass of the task under way began before the shortcut and the task were pointed anew: it
                # is let end first, so nothing it sees free is started with the Python before.
                if not wait_for(lambda: not pl.lock_in_use(pl.KEEP_LOCK), PASS_WAIT):
                    return {"state": "waiting", "why": "pass"}
                # Looked at again after that wait, right before the ask to end: the very program read
                # before it, what would start it (python.txt, which program this side runs), and
                # whether it may be started. One that changed meanwhile is not ended on what was read.
                again = receiver_note(side)
                if not lock_held(lock) or not note_alive(again) or again.get("pid") != note.get("pid") \
                        or side_argv(side)[0] != list(argv):
                    return {"state": "changed"}
                why = start_refused(side)
                if why:
                    return {"state": "blocked", "why": why}
                try:
                    switch_began(side)  # from here on the switch has this side's program to see collecting
                except OSError:  # its progress cannot be read or written now: left running as it is
                    return {"state": "unknown", "why": "held"}
                if not stop_old_collector(side):
                    return {"state": "waiting", "why": "stop"}
            else:
                # Ended by setup's ask and not started since, or started by the switch and gone
                # before it was seen collecting (switch_owes): brought back. One that did not run
                # before the switch came to it is the owner's to start.
                asked = ended_by_ask(side) or switch_owes(side)
                if not asked:
                    return {"state": "not_running"}
                if asked == float("inf"):  # whether the switch has it to bring back cannot be read now:
                    return {"state": "unknown", "why": "held"}  # not started, nor taken for the owner's to start
                try:
                    progress = progress_now(side)
                except OSError:  # whether a start made a moment ago may still come up cannot be read now
                    return {"state": "unknown", "why": "held"}
                if just_started(progress) and float(progress.get("started_at") or 0) + 1 >= asked:
                    return {"state": "pending"}  # a start made after that ask may still come up: never a second one beside it
                why = start_refused(side)
                if why:  # of this moment: asked again; one that lasts (its plugin off or gone): not started from here
                    return {"state": "down" if refusal_passes(why) else "not_running", "why": why}

            def up():  # the lock held by a program whose own note, of a process that runs, names python.txt's
                now = receiver_note(side)
                return lock_held(lock) and note_alive(now) and runs_other_python(now) is False
            def taken(out):  # THE TAKE-OVER: up on python.txt's is "moved" only once it is seen collecting
                wait_for(lambda: collected(side) not in ("no", "failing", "held"), ROUND_WAIT, every=1.0)
                said = {}
                how = collected(side, None, said)
                return dict(out, state="moved", collects=how) if how in TAKEN else dict(out, state="silent", why=how, **said)
            if not switch_owes(side):
                switch_began(side)  # one that was down (a start cut short): the switch starts it, and has it to see collecting
            got = start_resident(side, "program", argv, "start")
            if got["why"]:
                return {"state": "failed", "why": got["why"]}
            if not got["by"] and not got["tried"]:  # nothing was started here: its lock was held again already
                return taken({}) if up() else {"state": "failed", "why": "這次沒有啟動任何程式"}
            try:
                progress = progress_now(side)
                progress.update(started_pid=int(got["pid"] or 0), started_at=int(time.time()))
                progress.pop("started_pending", None)
                if got.get("pending"):
                    progress["started_pending"] = True
                save_progress(side, progress)
            except OSError:
                pass  # not kept this time: what was kept is never written over unread
            if not wait_for(up, REPOINT_WAIT):
                return {"state": "pending", "by": got.get("by"), "started": True}
            return taken({"by": got.get("by"), "started": True})
    except TimeoutError:
        return {"state": "busy"}
    except OSError as exc:
        return {"state": "failed", "why": type(exc).__name__}


SHORTCUT_SAID = {"moved": "換好了", "same": "本來就是這一份", "busy": "另一個「啟動」或「換過去」還在進行，這次沒動",
                 "not_ours": "沒動：「啟動」資料夾裡沒有設定自己放的捷徑（不在，或你改過），照原樣留著；你改過的那一個如果還指著原本的 Python，要你自己改",
                 "held": "這次讀不到（檔案正被別的程式開著），沒動",
                 "edited": "沒動：剛被改過，照你改的留著；它如果還指著原本的 Python，要你自己改", "failed": "沒換成，等一下再按一次"}
TASK_SAID = {"ours": "本來就是這一份", "moved": "換好了", "none": "這台不用排程", "absent": "沒動：這台沒有這個排程",
             "disabled": "沒動：你把排程關掉了，照你的留著；它裡面寫的還是原本的 Python",
             "changed": "沒動：排程被改過，照你改的留著；它如果還指著原本的 Python，要你自己改",
             "unknown": "查不到排程現在的狀態，這次沒動", "refused": "沒換成：Windows 不讓建立排程",
             "busy": "另一邊正在安裝或移除，這次沒動", "error": "沒換成，等一下再按一次"}
PROGRAM_SAID = {"not_running": "現在沒在跑；下次啟動就用新的", "same": "本來就是這一份",
                "unknown": "看不出它用哪一份 Python（它剛啟動、紀錄還沒寫好，或它的紀錄和鎖檔讀不到），這次沒動",
                "blocked": "沒動：現在沒辦法把它啟動回來，所以沒有請它結束",
                "changed": "沒動：等排程檢查的那幾秒裡，這一邊的收件程式、Python 或設定變了，所以沒有請它結束；再按一次會重新看",
                "down": "已經結束，這一刻還不能啟動回來；等一下再按一次會把它啟動回來",
                "moved": "重新啟動好了，用新的這一份", "pending": "已經重新啟動，還沒看到它用新的這一份起來，等一下再看狀態",
                "busy": "另一個「啟動」或「換過去」還在進行，這次沒動", "failed": "已經結束，還沒啟動回來；再按一次會把它啟動回來"}
PROGRAM_UNSAID = ("看不出它用哪一份 Python：它跑的是討論室更新前的程式，不會記下自己用哪一份，這次沒動；"
                  "重開 App 讓外掛把討論室的程式更新好，再按一次")
PROGRAM_HELD = "這一邊的設定紀錄這一刻讀不到（檔案正被別的程式開著），這次沒動；等一下再按一次"
PROGRAM_WAITS = {"pass": "排程正在檢查，等它跑完再換；收件程式照原樣在跑",
                 "stop": "已經請它結束，它還沒停下來；再按一次會把它啟動回來"}
# THE TAKE-OVER not seen (collected()): the program runs on the new Python; the other side's, where
# there is one ({other}), is not ended
PROGRAM_SILENT = {"no": "已經用新的這一份在跑，還沒看到它收完一輪信；{other}等一下再按一次",
                  "failing": "已經用新的這一份在跑，但它這一輪讀不到 Discord（網路不通，或機器人進不了頻道）；{other}等一下再按一次",
                  "held": "已經用新的這一份在跑，但有頻道或串這一刻連不上，它怕漏掉你在那裡說的「!停」，"
                          "先把這一輪收到的信扣著不發（最多 5 分鐘）；{other}等一下再按一次",
                  "token": "已經用新的這一份在跑，但這一邊的金鑰讀不出來，收不到信；{other}到{at}的第 4 步重新貼金鑰，再按一次",
                  "old": "已經用新的這一份在跑，但這一支收件程式是舊版，不會回報它收到什麼，沒辦法確認；{other}"
                         "重開 App 讓外掛把討論室的程式更新好，再按一次",
                  "entry": "已經用新的這一份在跑，但名冊上有登記的資料不完整（多半是加入時對話編號多帶了空白），"
                           "看不出是哪一邊的對話；{other}請 AI 用名冊檔裡一模一樣的編號執行 leave-room 把它移掉、"
                           "再讓那個對話重新加入，然後再按一次"}
PROGRAM_COLLECTS = {"none": "（這一邊沒有登記的對話，現在沒有信要收）"}


def entries_said(labels):
    """Which registry entries are not what a registration writes, said after PROGRAM_SILENT's
    "entry": by their tags, those that have one. The registry is not changed from here."""
    if not labels:
        return ""
    named = [f"[{x}]" for x in labels if x][:5]
    bare = len([x for x in labels if not x])
    return f"（是名冊上的 {'、'.join(named + ([f'沒有名牌的 {bare} 筆'] if bare else []))}）"


def unread_said(channels, held=False):
    """Which channels the round could not read, said after PROGRAM_SILENT's "failing": the main
    channel by that name, a thread by its number (setup does not know thread names). Nobody is taken
    out of a thread for it: once the Bot may read it again the next round does, and the ask goes on.
    `held` (after "held"): only which; it reads again by itself, or the round goes on without it."""
    if not channels:
        return ""
    try:
        main = str(core().config()["main"])
    except Exception:  # noqa: BLE001
        main = ""
    names = ["主頻道" if ch == main else f"編號 {ch} 的串" for ch in channels[:5]]
    if held:
        return f"（連不上的是{'、'.join(names)}{'等' if len(channels) > 5 else ''}）"
    return (f"（讀不到的是{'、'.join(names)}{'等' if len(channels) > 5 else ''}"
            "；是機器人被擋在外面的話，把它的權限加回去之後再按一次，不用讓對話退出那個串）")
REPOINT_OK = {"shortcut": ("moved", "same", "not_ours", "edited"), "task": ("ours", "moved", "none", "absent", "disabled", "changed"),
              "program": ("not_running", "same", "moved")}
REPOINT_BUDGET = 200.0  # seconds `do repoint` gives itself (a panel waits 240 for it, then ends the process)
REPOINT_SIDE = 130.0  # the most one side's program takes: its lock 10, a pass 15, its end 20, its start 26, coming up 20, a round 30, and the scheduler's own answers


def do_repoint(side):
    """`do repoint`: THE SWITCH of Python, after python.txt was pointed at another Python. The sides
    that were started under the plugin, in one order whoever asks (two panels pressed at once never
    end both sides: the second finds the first side's start lock taken, moves nothing of that side
    and ends no side after it): each side's own shortcut (under its start lock), the task once, then
    each side's program, one after the other (one that did not come back keeps the next from being
    ended). A running program is ended only when what starts it
    again was moved (its shortcut, the task) and there is time left to see it up; one that setup ended
    before and that does not run is brought back whatever else. The answer lists every place, as it
    was left; how each program was started again is told as `do start` tells it (start_facts), and
    what it has for the owner (one started under the App that runs this ends with that App) is in the
    answer's own sentence too: the one line every panel and the guide show, whether or not they know
    of started_say. `stay`: the answer is a result to read (a panel does not walk on past it)."""
    before = len(STARTED)
    got = start_facts(side, _do_repoint(side), STARTED[before:])
    if got["facts"].get("started_say"):
        got["say"] += got["facts"]["started_say"]
    return got


def _do_repoint(side):
    began = time.monotonic()
    facts = {"side": side, "rows": [], "stay": True}
    if not WINDOWS:
        return answer(None, "stuck", "開機自動啟動和自動重新啟動目前只支援 Windows，沒有東西要換。", facts)
    noted = pl.noted_python()
    if noted is None or pl.noted_usable():
        return answer(None, "stuck", "掛勾要用的 Python 現在不能用，捷徑、排程和收件程式都沒有動。先到第 1 步把它修好。", facts)
    started = started_sides(pl.record())
    sides = [s for s in pl.SIDES if s in started]
    rows, argvs, links, busy, again = [["掛勾用的 Python", str(noted)]], {}, {}, set(), False
    for s in sides:  # 1. each side's own shortcut
        argvs[s], manager = side_argv(s)
        if not argvs[s][0]:
            got = "failed"
        else:
            try:
                with own_lock(f"start-{s}.lock", WINDOW_LOCK_WAIT, "busy"):
                    got = repoint_shortcut(s, argvs[s], manager)
            except TimeoutError:
                got = "busy"
        links[s] = got in REPOINT_OK["shortcut"]
        if got == "busy":
            busy.add(s)  # another start or switch has this side now: its program may be down this moment
        again = again or not links[s]
        rows.append([f"{pl.APP_NAME[s]} 的開機捷徑", SHORTCUT_SAID[got]])
    exe, task_ok = next((argvs[s][0] for s in sides if argvs[s][0]), None), True
    if sides:  # 2. the task, once
        task = pl.repoint_keep_task(exe) if exe else {"state": "error"}
        said = "moved" if task.get("moved") else task.get("state")
        task_ok = said in REPOINT_OK["task"]
        again = again or not task_ok
        rows.append(["自動重新啟動的排程", TASK_SAID.get(said, TASK_SAID["error"])])
        facts["task"] = task
    now = helper_now()
    apart = now["side"] if helper_apart(now) and now["side"] in sides else None
    helper_old = bool(apart) and not helper_behind(now) and runs_other_python(helper_note()) is True
    held, with_helper, follows = False, False, False
    for s in sides:  # 3. the programs, one side after the other
        name = f"{pl.APP_NAME[s]} 的收件程式"
        if not argvs[s][0]:
            rows.append([name, "沒動：現在沒有能用的 Python 可以啟動它"])
            # as any side left as it is: one that runs and is not seen collecting, or that this
            # switch took down, keeps the next from being ended; one the owner keeps off does not
            again, held = True, held or bool(switch_owes(s)) or (
                lock_held(f"receiver-{s}.lock", unknown=True) and collected(s) not in TAKEN)
            continue
        if lock_held(f"receiver-{s}.lock", unknown=True):  # a running one is ended only when it can be seen back on the new one
            why = "前一邊還沒換好，先不停這一邊" if held else \
                "它的開機捷徑還沒換成，先不重新啟動它（不然它可能又用回原本的 Python）" if not links[s] else \
                "排程還沒換成，先不重新啟動它（不然它可能又用回原本的 Python）" if not task_ok else \
                "這一次的時間快用完了，再按一次接著換" if REPOINT_BUDGET - (time.monotonic() - began) < REPOINT_SIDE else ""
            if why:
                rows.append([name, f"還沒動：{why}"])
                # left running as it is: the next is ended only when this one is seen collecting
                again, held = True, held or s in busy or collected(s) not in TAKEN
                continue
        for_helper = helper_old and apart == s
        if for_helper:  # its collector, on python.txt's already and begun a moment ago, brings it back by itself: not ended again for it
            note = receiver_note(s)
            try:
                young = time.time() - float(note.get("started") or 0) < HELPER_FOLLOWS
            except (TypeError, ValueError):
                young = False
            if note_alive(note) and runs_other_python(note) is False and young:
                for_helper, follows = False, True
        got = repoint_program(s, argvs[s], helper=for_helper)
        if got["state"] == "waiting":
            said = PROGRAM_WAITS[got["why"]]
        elif got["state"] == "silent":
            said = PROGRAM_SILENT[got["why"]].format(at=RESTART_AT[s], other="另一邊先不動，" if len(sides) > 1 else "") \
                + unread_said(got.get("unread"), got["why"] == "held") + entries_said(got.get("entries"))
        elif got["state"] == "unknown" and got.get("why") == "unsaid":
            said = PROGRAM_UNSAID
        elif got["state"] == "unknown" and got.get("why") == "held":
            said = PROGRAM_HELD
        else:
            said = PROGRAM_SAID[got["state"]] \
                + (f"（{got['why']}）" if got["state"] in ("failed", "blocked", "down", "not_running") and got.get("why") else "") \
                + (PROGRAM_COLLECTS.get(got.get("collects"), "") if got["state"] == "moved" else "")
        rows.append([name, said])
        if got["state"] not in REPOINT_OK["program"]:
            again = True
            # asked to end, not seen back, not seen collecting, or no longer the program (the
            # Python, the choice) this ask read at its start: the next is not ended. Nor after one
            # left running as it was (a start would be refused now; which Python runs it cannot be
            # told), unless that one is seen collecting: the next may be the only one that does.
            held = held or got["state"] in ("waiting", "pending", "failed", "busy", "down", "silent", "changed") \
                or collected(s) not in TAKEN
        with_helper = with_helper or (apart == s and bool(got.get("started")))
    if with_helper:
        rows.append(["常駐小程式", f"跟著 {pl.APP_NAME[apart]} 的收件程式一起結束；那一支起來之後會再把它帶起來（最慢約 5 分鐘），到時候再看狀態"])
    elif follows:
        rows.append(["常駐小程式", f"還在用原本的 Python；{pl.APP_NAME[apart]} 的收件程式剛重新啟動過，最慢約 5 分鐘會把它帶起來，這次沒有再重新啟動收件程式"])
    elif helper_old:  # it moves only with its side's collector, which was not started again this time
        rows.append(["常駐小程式", f"還在用原本的 Python。它跟著 {pl.APP_NAME[apart]} 的收件程式重新啟動，這次那一支沒有重新啟動；等它在跑的時候再按一次"])
        again = True
    facts.update(rows=rows, left=[[what, line] for what, _, line in switch_left(pl.record(), helper_now(), side)])
    if not sides:
        return answer(None, "done", "這台還沒有用外掛啟動過收件程式，沒有東西要換；掛勾已經用新的 Python。", facts)
    said = "；".join(f"{place}：{result}" for place, result in rows[1:])  # every place, in the one sentence a panel shows
    if again:
        return answer(None, "waiting", f"有幾處還沒換完，等一下再按一次。{said}。", facts, repoint_button(side))
    if with_helper or follows:  # the helper is not seen on python.txt's yet: to be looked at again, with nothing to press that ends a program
        return answer(None, "waiting", f"開機捷徑、排程和收件程式都看過了；常駐小程式還要等它跟著起來（最慢約 5 分鐘），到時候再看一次狀態。{said}。", facts)
    return answer(None, "done", f"開機捷徑、排程和收件程式都看過了。{said}。", facts)


def programs_behind(rec, now):
    """[(what it is called, its side, the line)] for each installed side's collector and the helper."""
    out = [(f"{pl.APP_NAME[s]} 的收件程式", s, receiver_behind(s)) for s in pl.SIDES if pl.mine_of(rec, s)]
    out.append(("常駐小程式", now["side"], helper_behind(now)))
    return [(what, s, line) for what, s, line in out if line]


def behind_said(side, behind):
    """For the side asking: which programs, the line, and where each is started again."""
    lines = {}
    for what, _, line in behind:
        lines.setdefault(line, []).append(what)
    sides = [s for s in pl.SIDES if any(s == at for _, at, _ in behind)]
    how = (["按「再啟動一次」" + ("換這一邊的" if len(sides) > 1 else "")] if side in sides else []) \
        + [f"{pl.APP_NAME[s]} 那一邊的，到 {RESTART_AT[s]}按「再啟動一次」" for s in sides if s != side]
    return "；".join("、".join(names) + line for line, names in lines.items()) + "。" + "；".join(how) + "。"


# Query the app only on explicit setup/status requests. hook-seen-codex.txt is shared by every
# project and written before hook dispatch. It identifies neither a trusted hook nor its source.
CODEX_EVENTS = {"postToolUse": "PostToolUse", "stop": "Stop", "interrupt": "Interrupt"}
HOOK_WORDS = {"trusted": "已信任", "untrusted": "尚未信任", "modified": "內容已變更，需重新審查",
              "disabled": "已停用", "missing": "缺少掛勾", "unknown": "查不到"}


def codex_hook_query(exe, home, cwd, timeout):
    """One bounded stdio app-server session. Only initialize and hooks/list, never a trust change.
    Started in the folder asked about, as it always was; in a folder Windows will not start a program
    in (a path of 259 characters or more, though it is a folder), started where this command runs: the
    request names the folder either way, and Codex answers for it from anywhere."""
    def start(**where):
        return subprocess.Popen([str(exe), "app-server", "--stdio"], env=pl.codex_env(home), stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=pl.NO_WINDOW, **where)

    try:
        process = start(cwd=cwd)
    except OSError:
        process = start()
    received = queue.Queue()
    deadline = time.monotonic() + timeout

    def listen():
        try:
            for line in process.stdout:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if isinstance(message, dict) and "id" in message and "method" not in message:
                    received.put(message)
        finally:
            received.put(None)

    def send(method, **fields):
        process.stdin.write((json.dumps(dict(method=method, **fields)) + "\n").encode("utf8"))
        process.stdin.flush()
        if "id" in fields:
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError
                try:
                    message = received.get(timeout=left)
                except queue.Empty:
                    raise TimeoutError from None  # started, and never answered: too slow, not broken
                if message is None:
                    raise ValueError("closed")
                if message["id"] == fields["id"]:
                    if not isinstance(message.get("result"), dict):
                        raise ValueError("unsupported")
                    return message["result"]

    reader = threading.Thread(target=listen, daemon=True)
    reader.start()
    try:
        send("initialize", id=1, params={"clientInfo": {"name": "ai_room_status", "version": "1.0"},
                                        "capabilities": {"experimentalApi": True}})
        send("initialized")
        return send("hooks/list", id=2, params={"cwds": [str(cwd)]})
    finally:
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()  # only the short-lived probe we just created
            process.wait(timeout=2)
        reader.join(timeout=1)
        if not reader.is_alive():
            process.stdout.close()


HOOK_UNKNOWN = {"enabled": "unknown", "trust": "unknown"}
HOOK_TRUST = ("trusted", "untrusted", "modified")


def plugin_hooks(reply, cwd, plugin_id):
    """The rows a hooks/list reply has of this plugin for the folder `cwd` (maybe none), or None when
    the reply cannot be read: not the one unambiguous answer for that folder, or one with errors."""
    data = reply.get("data") if isinstance(reply, dict) else None
    if not isinstance(data, list):
        return None
    matching = [row for row in data if isinstance(row, dict) and isinstance(row.get("cwd"), str)
                and pl.same_place(row["cwd"], cwd)]
    if len(matching) != 1 or matching[0].get("errors"):
        return None
    hooks = matching[0].get("hooks")
    if not isinstance(hooks, list) or not all(isinstance(h, dict) for h in hooks):
        return None
    return [h for h in hooks if h.get("pluginId") == plugin_id and h.get("source") == "plugin"]


def loaded_source(reply, cwd, plugin_id, cache):
    """The hooks.json the Codex app itself says this plugin's hooks are loaded from, for the folder
    `cwd`: (the file, "") when every row it has of the plugin names the same file, and that file is
    there now and is this plugin's own in Codex's plugin cache
    (<cache>/<market>/<name>/<version>/hooks/hooks.json). (None, "") when the reply cannot be read or
    lists none of the plugin's hooks; (None, why) when its rows name more than one file, or a file
    that is not this plugin's: nothing is said of hooks whose place is not clear.

    Why the app is asked and not only the plugins' record: the record names the folder the plugin was
    last installed from, and it is written when one of the plugin's hooks first runs. After the app
    replaces the plugin with another version, and until the new hooks are trusted and have run once,
    the record still names the old folder (deleted, or still there beside the new one), while the
    app already lists the new one's hooks. Their trust is what the app says of these very rows:
    none is carried over from the old folder."""
    ours = plugin_hooks(reply, cwd, plugin_id)
    if not ours:
        return None, ""
    paths = [h.get("sourcePath") for h in ours]
    if not all(isinstance(p, str) and p for p in paths):
        return None, "Codex lists a hook of the plugin without the file it is from"
    if not all(pl.same_place(p, paths[0]) for p in paths[1:]):
        return None, "Codex lists the plugin's hooks from more than one place"
    name, _, market = plugin_id.partition("@")
    file = Path(paths[0])
    try:
        parts = file.resolve().relative_to(cache.resolve()).parts
    except (OSError, ValueError):
        parts = ()
    if len(parts) != 5 or [x.lower() for x in parts[:2] + parts[3:]] != [market.lower(), name.lower(), "hooks", "hooks.json"] \
            or not file.is_file():
        return None, "Codex lists the plugin's hooks from a file that is not this plugin's in its plugin cache"
    return file, ""


def hook_details(reply, cwd, plugin_id, source):
    """Only an unambiguous entry in this project's plugin counts. A failed read never means absent.
    {event: {"enabled", "trust"}}, each on its own, or None when the reply cannot be read. enabled:
    "yes", "no", "unknown" or "missing". A project that switches hooks (or the plugin) off for itself
    is answered with none of the plugin's hooks at all: "missing", the same as a plugin that has no
    such hook (seen on Codex 0.180, 12-25); "no" is the one switch of a single hook, which is the
    user's own and shows in every project alike. trust: "trusted", "untrusted", "modified", "unknown"
    or "missing". It is kept once for every project, but a reply says it only of the hooks it lists:
    for a project that lists none, it is read from a folder that does (codex_hook_look)."""
    ours = plugin_hooks(reply, cwd, plugin_id)
    if ours is None:
        return None
    details = {}
    for event, label in CODEX_EVENTS.items():
        rows = [h for h in ours if h.get("eventName") == event]
        if not rows:
            details[label] = {"enabled": "missing", "trust": "missing"}
            continue
        h = rows[0]
        origin = h.get("sourcePath")
        if len(rows) != 1 or not isinstance(origin, str) or not origin or not pl.same_place(origin, source):
            details[label] = dict(HOOK_UNKNOWN)
            continue
        known = isinstance(h.get("currentHash"), str) and h["currentHash"] and h.get("trustStatus") in HOOK_TRUST
        details[label] = {"enabled": "yes" if h.get("enabled") is True else "no" if h.get("enabled") is False else "unknown",
                          "trust": h["trustStatus"] if known else "unknown"}
    return details


def hook_word(detail):
    """The one state the status has always said of a hook (HOOK_WORDS), from its two parts: missing;
    disabled when it is switched off for this project (whatever its trust); its trust when it is
    switched on and the trust is known; else unknown."""
    if detail["enabled"] == "missing":
        return "missing"
    if detail["enabled"] == "no":
        return "disabled"
    return detail["trust"] if detail["enabled"] == "yes" and detail["trust"] in HOOK_TRUST else "unknown"


def hook_states(reply, cwd, plugin_id, source):
    """hook_details as one state for each event (hook_word), or None when the reply cannot be read."""
    details = hook_details(reply, cwd, plugin_id, source)
    return None if details is None else {label: hook_word(d) for label, d in details.items()}


HOOK_FIND = 15  # seconds Windows gets to say where the Codex App is: 4 on a busy computer, more when it is full
HOOK_ASK = 15  # seconds for asking it, all questions of one look together
HOOK_SLOW = "finding the Codex program took too long"  # the Codex panel knows this one: busy, not broken


def codex_hook_look(home, root, cwd, shared_trust=False):
    """(hook_details of the project folder `cwd`, asked of the Codex app; why it could not be read, ""
    when it was). Every part is unknown when the app cannot be asked or its answer cannot be read,
    and `why` is the raw cause. `shared_trust`: when the project's answer lists none of the plugin's
    hooks (they are switched off there, or not there at all), the trust, which Codex keeps once for
    every project, is asked once more of Codex's own settings folder (`home`), a folder no project
    switches anything off for: listed there, each hook's trust is what that answer says, while
    "enabled" stays what the project's own answer said (never taken from another folder); listed
    there neither, both stay "missing"; that second answer not read, the trust is "unknown" and `why`
    says so.

    Which hooks.json the rows must be from: the one the app's own answer names (loaded_source: one
    file, this plugin's, in the plugin cache), else the recorded folder's (`root`). So a plugin the
    app has just replaced with another version is read as it is now (its new hooks, their own trust:
    not trusted yet), not as unknown until the new hooks have run once. An answer whose rows name
    more than one file, or a file that is not this plugin's, leaves every part unknown."""
    unknown = {label: dict(HOOK_UNKNOWN) for label in CODEX_EVENTS.values()}
    none = why = "no Codex program was found to ask"
    slow = []

    def programs():
        """The one the collector found and ran here (its own note), at once; then those looked for now,
        which takes seconds, and longer than it may on a computer that is full."""
        kept = pl.read_json(pl.STATE / "codex-app.json", {})
        first = kept.get("exe") if isinstance(kept, dict) and kept.get("runs") is True else None
        first = first if isinstance(first, str) and Path(first).is_file() else None
        if first:
            yield first
        began = time.monotonic()
        found = pl.codex_desktop(timeout=HOOK_FIND)
        if not found and time.monotonic() - began >= HOOK_FIND:
            slow.append(True)
        yield from (exe for exe in found if exe != first)

    try:
        cache = home / "plugins" / "cache"
        try:
            market, name, version = root.resolve().relative_to(cache.resolve()).parts
        except ValueError:
            market = name = version = ""
        if name != pl.PLUGIN_NAME or not market or not version:
            return unknown, "the plugin is not in Codex's plugin cache"
        plugin_id = f"{name}@{market}"
        source = root / "hooks" / "hooks.json"
        gone = "" if source.is_file() else "the plugin's hooks/hooks.json is not there"  # until the app names another
        if not home.is_dir():
            return unknown, "Codex's settings folder is not there"
        spent = 0.0
        for exe in programs():
            left = HOOK_ASK - spent
            if left <= 0:
                break
            began = time.monotonic()
            deadline = began + left
            try:
                reply = codex_hook_query(exe, home, cwd, left)
                seen, odd = loaded_source(reply, cwd, plugin_id, cache)
                if odd:
                    return unknown, odd
                result = hook_details(reply, cwd, plugin_id, seen or source)
                if not result:
                    why = "Codex's answer about this folder could not be read"
                    continue
                if not (shared_trust and all(d["enabled"] == "missing" for d in result.values())) \
                        or pl.same_place(cwd, home):
                    return (unknown, gone) if gone and not seen else (result, "")
                try:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise TimeoutError
                    again = codex_hook_query(exe, home, home, left)
                    seen, odd = loaded_source(again, home, plugin_id, cache)
                    other = None if odd else hook_details(again, home, plugin_id, seen or source)
                    cause = odd or ("" if other else "Codex's answer could not be read")
                except (OSError, ValueError, queue.Empty, subprocess.SubprocessError) as exc:
                    other, cause = None, f"{type(exc).__name__}: {exc}".rstrip(": ")
                if gone and not seen and not cause:
                    return unknown, gone  # listed nowhere, and the recorded folder is not there: as it always was
                for label, d in result.items():
                    d["trust"] = other[label]["trust"] if other else "unknown"
                return result, cause and f"this folder lists none of the plugin's hooks, and their trust could not be asked: {cause}"
            except (OSError, ValueError, queue.Empty, subprocess.SubprocessError) as exc:
                why = "Codex could not be asked: " + f"{type(exc).__name__}: {exc}".rstrip(": ")
                continue
            finally:
                spent += time.monotonic() - began
    except (OSError, ValueError, RuntimeError) as exc:
        why = f"{type(exc).__name__}: {exc}".rstrip(": ")
    return unknown, HOOK_SLOW if slow and why == none else why


def codex_hook_details(home, root, cwd):
    """hook_details of the project folder `cwd`, asked of the Codex app; every part unknown when it
    cannot be asked or its answer cannot be read (codex_hook_look, without its cause)."""
    return codex_hook_look(home, root, cwd)[0]


def codex_hook_states(home, root, cwd):
    """codex_hook_details as one state for each event (hook_word)."""
    return {label: hook_word(d) for label, d in codex_hook_details(home, root, cwd).items()}


def project_folder(given):
    """(the folder whose hooks are looked at, why it cannot be). `given` (--project-dir): the project
    of the conversation, as the Codex panel knows it; it counts only as a full path on a drive of this
    computer that is a folder now, and is never replaced by another folder: (it, why not). None: the
    folder this command runs in, as the text guide runs it inside the project."""
    if given is None:
        return Path.cwd(), ""
    path = Path(given)
    if not (path.is_absolute() and re.fullmatch(r"[A-Za-z]:", path.drive)):
        return path, "not a full path on a drive of this computer"
    try:
        return path, "" if path.is_dir() else "not a folder"
    except (OSError, ValueError) as exc:
        return path, f"{type(exc).__name__}: {exc}"


def with_codex_hooks(side, result, project=None):
    """The existing step and wake history stay separate from the current hook observation. Codex
    switches hooks on and off for each project and keeps their trust once for all, so the observation
    is of one project's folder (project_folder: `project`, else where this command runs). A folder
    given that cannot be looked at leaves every part unknown: no other folder is asked about in its
    place. facts: codex_hooks {event: state} and its rows as they always were (one word for both
    parts: "disabled" hides the trust); codex_hooks_enabled {event: "yes" / "no" / "unknown" /
    "missing"} and codex_hooks_trust {event: "trusted" / "untrusted" / "modified" / "unknown" /
    "missing"}, the two parts apart (hook_details says what each word means); codex_hooks_project
    {"path", "given": --project-dir named it, "found": the folder can be looked at (the folder alone:
    not whether Codex answered), "why": the raw cause when the folder cannot be looked at, or when it
    can and Codex could not be asked or its answer not read ("" when all was read)}. With a project
    given whose own answer lists none of the plugin's hooks, the trust is asked once more where it is
    kept for every project (codex_hook_look); without one, the one question as it always was."""
    if side != "codex" or not WINDOWS or result["state"] == "blocked":
        return result
    rec = pl.record()
    mine = pl.mine_of(rec, side)
    if not mine or not mine.get("root"):
        return result
    cwd, why = project_folder(project)
    found = not why
    if found:
        details, why = codex_hook_look(pl.app_home_of(rec, side), Path(mine["root"]), cwd, shared_trust=project is not None)
    else:
        details = {label: dict(HOOK_UNKNOWN) for label in CODEX_EVENTS.values()}
    states = {label: hook_word(d) for label, d in details.items()}
    facts = result["facts"]
    facts["codex_hooks"] = states
    facts["codex_hooks_enabled"] = {label: d["enabled"] for label, d in details.items()}
    facts["codex_hooks_trust"] = {label: d["trust"] for label, d in details.items()}
    facts["codex_hooks_project"] = {"path": str(cwd), "given": project is not None, "found": found, "why": why}
    rows = [[f"Codex 掛勾 {event}", HOOK_WORDS[state]] for event, state in states.items()]
    if "rows" in facts:
        facts["rows"].extend(rows)
    else:
        # Keep the existing step text and next action intact. The setup guide reports both.
        facts["codex_hook_rows"] = rows
    return result


KEEP_REFUSED = {"create": "建排程時被拒絕，可能是這台的設定不允許"}


def keep_uncovered(rec, led):
    """Sides set up here that KEEP does not cover: setup finished, its programs started by setup, or
    its collector running now (a side handed over from an older install, whose setup never got that far)."""
    return [s for s in pl.SIDES if pl.mine_of(rec, s) and s not in led["sides"]
            and ("started_at" in load_progress(s) or lock_held(f"receiver-{s}.lock")
                 or status_from(s, load_progress(s), pl.mine_of(rec, s)) is None)]


def keep_row(rec=None):
    """「自動重新啟動」 as one row, read now: the task (from the scheduler), the pass's heartbeat, the
    sides it covers, what backs off, what setup started under an App. Reads only."""
    rec = rec or pl.record()
    sched, led = pl.scheduler(), pl.keep_ledger()
    if sched is None:
        return ["自動重新啟動", "這台不用排程（只靠登入 Windows 時的捷徑）" if WINDOWS else "這個系統還不支援"]
    state = pl.keep_task(sched, led)[0]
    beat = pl.read_json(pl.KEEP_BEAT, {})
    beat = beat if isinstance(beat, dict) else {}
    if state in ("ours", "adopt"):
        try:
            ago = int((time.time() - float(beat["when"])) // 60)
            value = f"開著；上次檢查 {ago} 分鐘前"
        except (KeyError, TypeError, ValueError):
            value = "開著；還沒檢查過"
    elif state == "disabled":
        value = "你把排程關掉了，照你的留著，沒有動它（只靠登入 Windows 時的捷徑）"
    elif state == "changed":
        value = "排程被改過，照你改的留著，沒有動它"
    elif state == "unknown":
        value = "查不到排程現在的狀態，等一下再看"
    elif isinstance(led.get("refused"), dict):
        why = KEEP_REFUSED.get(led["refused"].get("why"), "沒建成")
        value = f"這台不能建排程（{why}），只靠登入 Windows 時的捷徑"
    else:
        value = "還沒有排程（按「再啟動一次」就會建）" if not led.get("xml_sha") else "排程不見了（按「再啟動一次」會再建）"
    more = [f"{pl.APP_NAME[s]} 那一邊還沒加入（在那一邊按「加入自動重新啟動」，或請那邊的 AI 跑 do keep --side {s}；"
            "只是加入，不會啟動或重啟任何程式）" for s in keep_uncovered(rec, led)]
    programs = beat.get("programs") if isinstance(beat.get("programs"), dict) else {}
    for key, st in programs.items():
        try:
            left = float(st.get("backoff_until") or 0) - time.time()
        except (AttributeError, TypeError, ValueError):
            continue
        if left > 0 and key in pl.KEEP_PROGRAM:
            more.append(f"{pl.KEEP_PROGRAM[key]}連續幾次都沒起來，約 {max(1, int(round(left / 3600)))} 小時後再試")
    direct = pl.read_json(pl.KEEP_DIRECT, {})
    for key, d in (direct.items() if isinstance(direct, dict) else ()):
        if key in pl.KEEP_PROGRAM and note_alive(d if isinstance(d, dict) else {}):
            more.append(f"{pl.KEEP_PROGRAM[key]}上次是在 App 裡直接啟動的（App 更新時會跟著停；"
                        "通常幾分鐘內會再叫它起來，連續失敗時會久一點）")
    return ["自動重新啟動", "；".join([value] + more)]


def keep_button(side):
    return button("keep", "加入自動重新啟動", "do", "keep", "--side", side)


KEEP_SAY = {
    "ours": ("done", "這一邊加入自動重新啟動了：收件程式或常駐小程式停了，通常幾分鐘內會被叫起來（連續失敗時會久一點）。"),
    "refused": ("stuck", "這台不能建排程（{why}）：只靠登入 Windows 時的捷徑。其他設定照常。"),
    "disabled": ("done", "排程是你關掉的，照你的留著，沒有打開它；這一邊記下來了，你自己打開排程就會用到。"),
    "changed": ("done", "排程被改過，照你改的留著，沒有動它；這一邊記下來了。"),
    "unknown": ("waiting", "查不到排程現在的狀態，什麼都沒改，這一邊也還沒加入。等一下再按一次。"),
    "readback": ("waiting", "排程剛建好，但還讀不回來確認；這一邊先記下來了。等一下再按一次。"),
    "busy": ("waiting", "另一邊正在安裝或移除，等一下再按一次。"),
    "none": ("stuck", "這台不用排程（只靠登入 Windows 時的捷徑）。"),
    "error": ("stuck", "沒做成（{why}），再按一次試試。"),
}


def do_shortcut(side):
    """`do shortcut`: this side's own sign-in shortcut, there and starting what is installed now: put
    in place when there is none, made anew when it starts something else (a Python that is gone).
    Nothing is started. For a side handed over from an older install that never ran `do start` under
    the plugin. Asked by plugin_life.legacy before it takes the old way's shortcut away: `lnk` is the
    fingerprint of the one that passed. What it starts is read with three locks held, in the order the
    others take them: the helper's move (claude_signin changes which program this side starts), this
    side's start, the install. So a move, a start, an update or a removal is over before, or waits."""
    facts = {"side": side}
    if not WINDOWS:
        return answer(None, "stuck", "開機捷徑目前只支援 Windows。", facts)
    try:
        with own_lock("helper-move.lock", WINDOW_LOCK_WAIT, "busy"), \
                own_lock(f"start-{side}.lock", WINDOW_LOCK_WAIT, "busy"), pl.install_lock(WINDOW_LOCK_WAIT):
            if not pl.mine_of(pl.record(), side):
                return answer(None, "stuck", "這一邊還沒用外掛裝好。", facts)
            if pl.held_shortcut(side):  # a second one beside it would start this side twice
                return answer(None, "stuck", "外掛自己的開機捷徑正被別的程式用著，現在看不出好不好。", facts)
            argv = side_argv(side)[0]
            if not argv[0]:
                return answer(None, "stuck", f"要用的{pl.broken_text(pl.noted_python(), pl.noted_usable() or 'failed')}", facts)
            if not all(Path(a).is_file() for a in argv if str(a).endswith(".py")):
                return answer(None, "stuck", "收件程式的檔案不在。", facts)
            facts["made"] = write_shortcut(side, argv)
            facts["lnk"] = (pl.our_shortcut(side) or {}).get("lnk")
    except TimeoutError:
        return answer(None, "waiting", "另一個安裝、移除或啟動還在進行，等一下再試。", facts)
    except (OSError, RuntimeError) as exc:
        return answer(None, "stuck", f"開機捷徑沒放好：{write_failed(exc) if isinstance(exc, OSError) else exc}", facts)
    return answer(None, "done", "開機捷徑放好了。", facts)


def do_keep(side):
    """`do keep`: enrol this side in KEEP and put the task in place as `do start` does, nothing
    started: for a side handed over from an older install that never ran `do start` under the plugin."""
    facts = {"side": side}
    if not WINDOWS:
        return answer(None, "stuck", "自動重新啟動目前只支援 Windows。", facts)
    if not pl.mine_of(pl.record(), side):
        return answer(None, "stuck", "這一邊還沒用外掛裝好，先用 /dcroom-setup 裝好。", facts)
    exe = collector_argv(side, False)[0]
    if not exe:
        return answer(None, "stuck", f"要用的{pl.broken_text(pl.noted_python(), pl.noted_usable() or 'failed')}"
                      "回第 1 步按「開始設定」換一個能用的 Python。", facts)
    got = pl.ensure_keep_task(side, exe)
    said = "readback" if got.get("why") == "readback" else got.get("state")
    state, say = KEEP_SAY.get(said, KEEP_SAY["error"])
    why = KEEP_REFUSED.get(got.get("why"), got.get("why") or "")
    facts.update(keep=got, row=keep_row())
    return answer(None, state, say.format(why=why), facts, keep_button(side) if state != "done" else None)


def room_status(side):
    """`room-status`: setup's progress on each side, each side's collecting, the helper (which side,
    really running and connected), each App's plugin and the last tidy. Reads only; nothing changes."""
    pl.next_of_ours()
    rec = pl.record()
    rows = []
    for s in pl.SIDES:
        mine = pl.mine_of(rec, s)
        if not mine:
            rows.append([f"{pl.APP_NAME[s]} 設定", "沒裝在這台"])
            continue
        progress = load_progress(s)
        at = status_from(s, own_room(progress, progress.get("guild")), mine)
        rows.append([f"{pl.APP_NAME[s]} 設定", "做完了" if at is None else f"做到第 {at} 步"])
        old = legacy_left_row(s) if at is None else None
        if old:
            rows.append(old)
    now = helper_now()
    behind = programs_behind(rec, now)  # A RESIDENT PROGRAM STILL ON THE OLD BUILD
    for s in pl.SIDES:
        rows.append([f"{pl.APP_NAME[s]} 收件", collecting_row(s) if pl.mine_of(rec, s) else "沒裝"])
        rows += [[what, f"{line}。到 {RESTART_AT[s]}按「再啟動一次」"] for what, at, line in behind
                 if at == s and what != "常駐小程式"]
    rows += [["常駐小程式：" + label, value] for label, value in helper_rows(now)]
    rows += [["常駐小程式：版本", line + (f"（它就是 {pl.APP_NAME[at]} 的收件程式，一起再啟動）" if helper_collects(now) else "")]
             for what, at, line in behind if what == "常駐小程式"]
    if rec["sides"]:
        rows.append(keep_row(rec))
    noted = pl.noted_python()
    if rec["sides"] and noted is not None:  # THE SWITCH of Python: the one the hooks use, and each place still on another
        rows.append(["掛勾用的 Python", f"{noted}（{'這台原本的' if pl.noted_copy() is None else '討論室自己的'}）"])
        rows += [[what, f"{line}。到 {RESTART_AT[side]}按「把這幾處也換過去」（那裡先出現「再啟動一次」就先按它）"]
                 for what, _, line in switch_left(rec, now, side)]
    for s in pl.SIDES:
        snap = pl.app_snapshot(s, pl.app_home_of(rec, s))
        rows.append([f"{pl.APP_NAME[s]} App 裡的外掛", "讀不到" if snap["state"] == "unknown" else
                     ("在（" + "、".join(snap["ids"]) + "）") if snap["ids"] else "沒有"])
    waits = pl.app_waits()
    if waits:
        rows.append(["移除", "等 App 拿掉外掛：" + "、".join(pl.APP_NAME[s] for s in waits)])
    if not rec["sides"]:
        rows.append(["最後整理", tidy_said()])  # as the removal's summary says it (one judgment)
    facts = {"side": side, "rows": rows, "helper": now}
    return answer(None, "done", "這台 DC 平台的狀態（都是現在讀的，沒有改任何東西）。", facts)


# ---------------------------------------------------------------- where setup stands (the panel's band)

def in_use_before(side, progress):
    """SET UP BEFORE THIS SETUP (build 112): this side's Bot and token were put in place before the
    plugins had a setup, and are in use: there is nothing to do again. Before this such a side stood at
    step 4 for good, and the panel told its owner to make the Bot again and reset its token, which cuts
    off the one in use. True, False, or None: a file that would tell is there and cannot be read now,
    which is never "not set up" (IN_USE_UNSURE). Files only, all of it needed: nothing this setup keeps
    for the side (one begun here goes on here), mail collected once, its Bot known, its token there (the
    Claude side's read, and that Bot's; the Codex program's own is only looked for). Not the registry:
    a broken one says nothing of the Bot (Codex's review of 92de399); status tells of it by itself."""
    if sealed_of(side) or any(progress.get(k) for k in ("config_written", "joined", "session", "wake_ok")):
        return False
    if not (pl.STATE / f"poll-cursor-{side}.json").exists():
        return False
    try:
        settings = isinstance(json.loads((pl.ROOM / "config.json").read_text("utf-8-sig")), dict)
    except (OSError, ValueError):
        settings = False
    if not settings:
        return None
    bot = str(pl.side_bot(side) or "")
    if side == "codex":
        if not any(p.is_file() for p in pl.token_paths(side)):
            return False
        return True if bot else None  # its token is there; whose it is was not read now
    named = pl.side_entry(side).get("token_file")
    if not bot or not isinstance(named, str) or not Path(named).is_file():
        return False
    try:
        Path(named).read_bytes()
    except OSError:
        return None
    return id_in_token(core().token_for(side) or "") == bot


IN_USE_UNSURE = ("現在讀不到這台原本的設定檔或金鑰檔（可能別的程式正開著），所以看不出設定好了沒。"
                 "等一下按「重新檢查」。先不要重建機器人，也不要重設金鑰。")


def in_use_answer(side, facts):
    """What step 4 says of a side IN USE BEFORE this setup, or None: it goes through step 4. The answer
    that cannot tell has no step: a panel draws step 4 without a Bot made here as "make the Bot"."""
    progress = load_progress(side)
    used = False if flow_of(progress) == "first" else in_use_before(side, progress)
    if used is None:
        return answer(None, "stuck", IN_USE_UNSURE, facts)
    if used:
        return answer(4, "done", "第 4 步不用做：這台原本的機器人和金鑰正在用，照舊沿用，不用重設。", facts)
    return None


def registry_said(side):
    """What to say first of a side set up whose collector stopped because the registry cannot be read,
    or "". A read that failed for a moment is not one: its collector's last round says so too."""
    c = core()
    try:
        c.registry_now()
        return ""
    except c.NotARegistry as exc:
        wrong = c._wrong_entries(exc.data)
    except OSError:
        last = pl.read_json(pl.STATE / f"poller-{side}.json", {}).get("round")
        if not isinstance(last, dict) or last.get("skipped") != "registry":
            return ""
        wrong = None
    return (f"名冊檔讀不出來（{c._wrong_said(wrong)}），這台的對話先停止收信，訊息沒有丟。請先不要刪 registry.json，"
            "把這句話貼給負責討論室的對話，請它修。機器人和金鑰沒有壞，不用重設。")


def status_from(side, progress, mine):
    """The step setup stands at, read from the files, and the Python python.txt names run as it is
    now (a file says only what was checked once): the first step whose mark is missing."""
    first = flow_of(progress) == "first"
    marks = [
        (1, bool(mine) and not mine.get("blocked") and pl.PYTHON_NOTE.is_file() and not pl.noted_usable()),
        (2, not first or bool(progress.get("guild"))),
        (4, token_reads(side)),  # local only: a missing or other record, or a token this Windows user cannot open, is step 4 again
        (5, not first or bool(progress.get("channel") and progress.get("roster") and progress.get("notice"))),
        (6, bool(progress.get("config_written")) if first else bool(progress.get("joined"))),
        (7, bool(progress.get("session") and progress.get("label"))),
        (8, bool(progress.get("wake_ok"))),
    ]
    at = next((step for step, ok in marks if not ok), None)
    return None if at not in (None, 1) and not first and in_use_before(side, progress) else at


def check_args(side, step, sid, first):
    if step == 6 and not first:
        return ["check", "--flow", "second", "--side", side]
    if step == 7:
        return ["check", "--step", "7", "--side", side, "--session", sid] if sid else None
    return ["check", "--step", str(step), "--side", side]


def status(side, sid=None):
    """Whether setup is finished on this computer, and the checks the panel runs, in order, from the
    step it stands at (the panel stops at the first that is not done). Reads files only. A relay_bots
    id the background cleanup noted is asked about before anything else (ask_answer)."""
    pl.next_of_ours()  # a removal's App part left waiting, the last tidy, a stand-in left (never raises)
    progress = load_progress(side)
    progress = own_room(progress, progress.get("guild"))  # a channel noted for another server is not step 6 done
    at = status_from(side, progress, pl.mine_of(pl.record(), side))
    first = flow_of(progress) == "first"
    order = (1, 2, 4, 5, 6, 7, 8) if first else (1, 4, 6, 7, 8)
    checks = [] if at is None else [check_args(side, s, sid, first) for s in order if s >= at]
    facts = {"side": side, "finished": at is None, "step": at, "flow": "first" if first else "second",
             "checks": [c for c in checks if c], "token_files": [str(p) for p in pl.token_paths(side)]}
    left = removal_left(side) if at is not None else None
    if left:  # a removal whose App part never ended (the App was closed first): not a computer never set up
        facts["removal_left"] = left
    asked = ask_answer(side, facts)
    if asked:
        return asked
    if at == 4 and not first and in_use_before(side, progress) is None:
        return answer(None, "stuck", IN_USE_UNSURE, {k: v for k, v in facts.items() if k not in ("finished", "step", "checks")})
    if at is None:  # done: the helper's part too, from its lock and heartbeat (files only)
        now = helper_now()
        facts["helper_rows"] = helper_rows(now, read_back=False)
        facts["keep_row"] = keep_row()
        left = leftover_commands()
        if left:  # its block offers the tidy of the commands no helper answers
            facts["tidy_commands"] = tidy_button(left)
        old = legacy_left_row(side)  # what step 1 promised to list once the plugin took over
        facts["legacy_left"] = old
        facts["in_use_before"] = in_use_before(side, progress)
        said = (registry_said(side) + "DC 平台設定好了。" + ("沿用這台原本的機器人和金鑰，不用再設定一次。" if facts["in_use_before"] else "")
                + (legacy_left_said(side) if old else ""))
        behind = programs_behind(pl.record(), now)  # A RESIDENT PROGRAM STILL ON THE OLD BUILD
        noted = pl.noted_python()
        if noted is not None and pl.noted_copy() is None:  # the owner's own Python (not a copy of ours), usable now
            pin = pl.python_pin()
            facts["python_own"] = {"path": str(noted), "pin": pin["version"] if pin else None}
        left = switch_left(pl.record(), now, side)  # THE SWITCH of Python: what still uses the one before
        if left:
            facts["python_left"] = [[what, line] for what, _, line in left]
            said += left_said(left)
        if not behind:
            uncovered = WINDOWS and pl.scheduler() is not None and side in keep_uncovered(pl.record(), pl.keep_ledger())
            return answer(None, "done", said, facts,
                          repoint_button(side) if left else keep_button(side) if uncovered else None)
        if not any(s == side for _, s, _ in behind):  # the other side's only: said, started again from there
            return answer(None, "done", said + behind_said(side, behind), facts, repoint_button(side) if left else None)
        # Step 8's own button; and what the panel's choice 「兼跑常駐小程式」 starts at, as step 8 says
        # it (as last started, else config.json): the panel adds --with-manager by it, so the helper
        # that collects on this side is started again as the helper, not as a plain collector.
        manager = bool(progress.get("manager")) and pl.helper_side() == side
        facts["manager_default"] = manager if "manager" in progress else runs_manager(side)
        return answer(None, "done", said + behind_said(side, behind), facts, start_button(side, True))
    return answer(at, "todo", f"DC 平台還沒設定好：做到第 {at} 步。", facts)


# ---------------------------------------------------------------- command line

class Usage(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Usage(message)


def parser():
    ap = Parser(prog="plugin_setup.py", description="Discord AI room setup steps (one JSON answer each)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--step", type=int, choices=STEPS)
    c.add_argument("--flow", choices=("second",), help="the second side: this Bot into #ai-room")
    c.add_argument("--side", choices=pl.SIDES)
    c.add_argument("--with-manager", action="store_true",
                   help="this computer runs the manager (step 5, and the second flow's step 5)")
    c.add_argument("--session", help="this conversation's ID (step 7)")
    c.add_argument("--again", action="store_true", help="send the wake test once more (step 8; older buttons)")
    c.add_argument("--resend", help="the id of the step 8 attempt the panel showed, to send again (step 8)")
    c.add_argument("--watch", action="store_true",
                   help="step 8: also keep checking in the background until done (Codex's guide: its turn ends first)")
    c.add_argument("--watching", action="store_true", help=argparse.SUPPRESS)  # that background check itself
    d = sub.add_parser("do")
    d.add_argument("what", choices=("begin", "token-window", "guild", "channel", "confirm-owner", "start", "switch-bot",
                                    "relay-ask", "relay-check", "keep", "repoint", "shortcut"))
    d.add_argument("--id", help="the relay_bots id the owner decides on (do relay-ask)")
    how = d.add_mutually_exclusive_group()
    for flag, text in (("--keep", "keep it"), ("--drop", "take it out of config.json")):
        how.add_argument(flag, dest="how", action="store_const", const=flag[2:], help=f"do relay-ask: {text}")
    d.add_argument("--mark", help="the note as the panel showed it (do relay-ask)")
    d.add_argument("--from", dest="from_bot", help="the mark of config.json's entry for this side, as shown (do switch-bot)")
    d.add_argument("--side", choices=pl.SIDES)
    d.add_argument("--handover", action="store_true", help="the owner said yes to handing over the old way")
    d.add_argument("--wait", type=float, default=BEGIN_WAIT, help="seconds to wait for the install lock")
    d.add_argument("--link", default="", help="the server's link, a channel link in it, or its ID (do guild)")
    d.add_argument("--guild-id", help="the server's ID only, as the panel read it from the link (do guild)")
    d.add_argument("--use", help="a private channel the owner made: its link or ID (do channel)")
    d.add_argument("--channel-id", help="that channel's ID only, as the panel read it (do channel)")
    d.add_argument("--in-guild", help="the server the channel's link named (do channel, with --channel-id)")
    d.add_argument("--give-up", help="the owner says this unfinished attempt (its id) made nothing: try anew (do channel)")
    d.add_argument("--user", default="", help="the account the owner says is his (do confirm-owner)")
    d.add_argument("--machine", help="this computer's name in the room (do confirm-owner; default: its own name)")
    d.add_argument("--with-manager", action="store_true",
                   help="this computer runs the manager (do confirm-owner, do start)")
    i = sub.add_parser("invite-url", help="the link that invites this side's Bot into the server")
    i.add_argument("--side", choices=pl.SIDES)
    i.add_argument("--with-manager", action="store_true", help="this computer runs the manager: add Manage Roles")
    p = sub.add_parser("private-python", help="finish the pinned Python downloaded into python/TAG (run by it)")
    p.add_argument("--tag", required=True, help="the copy's folder under python/ (version-letters)")
    p.add_argument("--side", choices=pl.SIDES)
    p = sub.add_parser("python-attempt", help="write a download of the pinned Python down and make its folder;"
                                              " --failed writes a failed one down (its folder stays)")
    p.add_argument("--failed", metavar="TAG", help="the attempt's folder under python/")
    p.add_argument("--attempt", metavar="ID", help="the id `python-attempt` gave")
    p.add_argument("--side", choices=pl.SIDES)
    s = sub.add_parser("status", help="finished or not, and the checks to run from here (files only)")
    s.add_argument("--side", choices=pl.SIDES)
    s.add_argument("--session", help="this conversation's ID (for the step 7 check)")
    s.add_argument("--project-dir", help="the conversation's project folder: the Codex hooks are looked at for it, "
                                         "not for the folder this runs in (the Codex panel runs it elsewhere)")
    w = sub.add_parser("token-prompt", help="the token window itself (started by do token-window)")
    w.add_argument("--side", choices=pl.SIDES)
    trial = w.add_mutually_exclusive_group()
    trial.add_argument("--try", dest="try_box", action="store_true",
                       help="open the Windows box to try it: the shape is checked, nothing is sent, kept or printed")
    trial.add_argument("--self-test", action="store_true",
                       help="work the Windows box through, hidden; print what happened (nothing secret)")
    r = sub.add_parser("removal", help="what removing would do; with --confirm, do it (the plugin last)")
    r.add_argument("--side", choices=pl.SIDES)
    r.add_argument("--both", action="store_true", help="the other side too (its own removal step first)")
    r.add_argument("--confirm", action="store_true", help="the owner pressed the confirm button: remove")
    r.add_argument("--mark", help="what the look showed (its confirm button carries it)")
    r.add_argument("--relay", choices=("keep", "drop"),
                   help="config.json's relay_bots ids of the sides going: keep them, or take them out (the owner's choice)")
    r.add_argument("--manager", choices=("move", "stop"),
                   help="the helper runs on the side going and the other stays: move it there first, or stop it with the side")
    m = sub.add_parser("manager", help="the always-on helper: which side runs it; with --to, what a change would do; "
                                       "with --confirm, do it (on, off, move)")
    m.add_argument("--side", choices=pl.SIDES)
    m.add_argument("--to", choices=HELPER_TO, help="claude or codex (turn on there, or move there), or off")
    m.add_argument("--confirm", action="store_true", help="the owner pressed the confirm button: do it")
    m.add_argument("--tidy-commands", action="store_true",
                   help="delete only the helper's slash commands still written down for a side that does not run it")
    m.add_argument("--mark", help="what the look showed (its confirm button carries it)")
    rs = sub.add_parser("room-status", help="this computer's DC platform: setup, collecting, the helper, the apps (reads only)")
    rs.add_argument("--side", choices=pl.SIDES)
    rs.add_argument("--project-dir", help="the conversation's project folder (as for status)")
    o = sub.add_parser("plugin-out", help="started by removal --confirm: this side's plugin out of its app")
    o.add_argument("--side", choices=pl.SIDES)
    o.add_argument("--home", required=True, help="the app's settings folder, as written down before removal")
    o.add_argument("--after", type=int, default=0, help="wait for this program (the removal) to end first")
    o.add_argument("--app-mark", required=True, help="the app's record of the plugin as the look showed (pl.app_mark)")
    o.add_argument("--run", required=True, help="which removal started it (its final state carries it)")
    o.add_argument("--round", default="", help="the removal's round (JSON: id, app_home, install, gen): only its record is closed")
    f = sub.add_parser("finish", help="THE FINISH run here (as started from its stand-in: plugin_life.py finish)")
    f.add_argument("--side", choices=pl.SIDES)
    f.add_argument("--after", type=int, default=0)
    f.add_argument("--for", dest="for_", type=float, default=pl.FINISH_FOR)
    f.add_argument("--run")
    f.add_argument("--take", action="store_true")
    f.add_argument("--home")
    f.add_argument("--app-mark")
    f.add_argument("--round", default="")
    q = sub.add_parser("plugin-out-result", help="how the background plugin-out went (the open removal screen asks)")
    q.add_argument("--side", choices=pl.SIDES)
    q.add_argument("--run", required=True, help="which removal started it (another one's final state does not count)")
    q.add_argument("--home", default="", help="the app's settings folder (its record is looked at when no final state)")
    q.add_argument("--pid", type=int, default=0, help="the background program")
    q.add_argument("--revoked", action="store_true", help="the removal took the relay out first (said on a failure)")
    return ap


def side_of(asked):
    """The side this plugin is for; --side must agree with it."""
    b = pl.bundle_or_none()
    mine = b["side"] if b else None
    if asked and mine and asked != mine:
        raise Usage(f"這是 {mine} 的外掛，不是 {asked} 的。")
    if not (asked or mine):
        raise Usage("要說是哪一邊（--side claude 或 --side codex）。")
    return asked or mine


def run(argv):
    a = parser().parse_args(argv)
    side = side_of(a.side)
    if a.cmd == "check":
        if (a.step is None) == (a.flow is None):
            raise Usage("要 --step 或 --flow second，只能一個。")
        if (a.watch or a.watching) and a.step != 8:
            raise Usage("--watch 只用在第 8 步（check --step 8）。")
        asked = ask_answer(side, {"side": side})  # a relay_bots id of a side gone from its app: asked first
        if asked:
            return asked
        if a.flow:
            return check_second(side, a.with_manager)
        if a.step == 5:
            return check_step5(side, a.with_manager)
        if a.step == 7:
            if not pl.SESSION_ID.fullmatch(a.session or ""):
                raise Usage("--session 要是這個對話的編號。")
            return check_step7(side, a.session)
        if a.step == 8:
            if a.resend is not None and not (re.fullmatch(r"[0-9a-f]{16}", a.resend) or SNOWFLAKE.fullmatch(a.resend)):
                raise Usage("--resend 要是面板給的設定編號。")
            if a.watching:
                return watch_step8(side)
            if a.watch:
                return start_watch(side)
            return check_step8(side, a.again, a.resend)
        return {1: check_step1, 2: check_step2, 4: check_step4, 6: check_step6}[a.step](side)
    if a.cmd == "invite-url":
        return do_invite_url(side, a.with_manager)
    if a.cmd == "status":
        if a.session is not None and not pl.SESSION_ID.fullmatch(a.session):
            raise Usage("--session 要是這個對話的編號。")
        return with_codex_hooks(side, status(side, a.session), a.project_dir)
    if a.cmd == "removal":
        if a.confirm and not a.mark:
            raise Usage("--confirm 要帶預覽給的 --mark：先看一次再按確定。")
        return do_removal(side, both=a.both, confirm=a.confirm, mark=a.mark, relay=a.relay, manager=a.manager)
    if a.cmd == "manager":
        if a.tidy_commands:
            if a.to or a.confirm or not re.fullmatch(r"[0-9a-f]{16}", a.mark or ""):
                raise Usage("--tidy-commands 只帶看的時候給的 --mark：先看一次（manager）再按。")
            return do_tidy_commands(side, a.mark)
        if a.confirm and not (a.to and re.fullmatch(r"[0-9a-f]{16}", a.mark or "")):
            raise Usage("--confirm 要帶 --to 和預覽給的 --mark：先看一次再按確定。")
        return do_helper(side, a.to, a.confirm, a.mark)
    if a.cmd == "room-status":
        return with_codex_hooks(side, room_status(side), a.project_dir)
    if a.cmd == "plugin-out":
        return plugin_out(side, a.home, a.after, a.app_mark, a.run, removal_round(a.round))
    if a.cmd == "finish":
        take = bool(a.take and a.home and a.app_mark)
        return finish_answer(side, pl.finish(side, a.after, max(0.0, min(a.for_, 3600.0)), a.run, a.home,
                                             a.app_mark, removal_round(a.round), take))
    if a.cmd == "plugin-out-result":
        return plugin_out_result(side, a.run, a.home, a.pid, a.revoked)
    if a.cmd == "private-python":
        if not pl.PRIVATE_TAG.match(a.tag):
            raise Usage("--tag 要是 python 資料夾裡那份的名字（版本-字母）。")
        return do_private_python(side, a.tag)
    if a.cmd == "python-attempt":
        if a.failed and not (pl.PRIVATE_TAG.match(a.failed) and a.attempt):
            raise Usage("--failed 要是 python 資料夾裡那份的名字，加上 --attempt。")
        return do_python_attempt(side, a.failed, a.attempt)
    if a.what == "token-window":
        return do_token_window(side)
    if a.what == "guild":
        return do_guild(side, a.link, a.guild_id)
    if a.what == "channel":
        if a.in_guild is not None and a.channel_id is None:
            raise Usage("--in-guild 要和 --channel-id 一起給。")
        if a.give_up is not None and not re.fullmatch(r"[0-9a-f]{16}", a.give_up):
            raise Usage("--give-up 要是面板給的設定編號（16 個 0-9a-f）。")
        return do_channel(side, a.use, None if a.channel_id is None else (a.channel_id, a.in_guild), a.give_up)
    if a.what == "confirm-owner":
        if not SNOWFLAKE.fullmatch(a.user or ""):
            raise Usage("--user 要是 Discord 帳號的 ID（check --step 6 找到的那個）。")
        return do_confirm_owner(side, a.user, a.with_manager, a.machine)
    if a.what == "start":
        return do_start(side, a.with_manager)
    if a.what == "keep":  # KEEP: enrol a side handed over from an older install (nothing is started)
        return do_keep(side)
    if a.what == "shortcut":  # before the old way's goes: setup's own in its place (nothing is started)
        return do_shortcut(side)
    if a.what == "repoint":  # THE SWITCH of Python: the shortcut, the task and the programs follow python.txt
        return do_repoint(side)
    if a.what == "switch-bot":
        if not re.fullmatch(r"[0-9a-f]{16}", a.from_bot or ""):
            raise Usage("--from 要是按鈕上的那個記號（config.json 裡這一邊原本的設定）。")
        return do_switch_bot(side, a.from_bot)
    if a.what == "relay-ask":
        if not (a.how in ("keep", "drop") and SNOWFLAKE.fullmatch(a.id or "") and re.fullmatch(r"[0-9a-f]{16}", a.mark or "")):
            raise Usage("do relay-ask 要 --id、--keep 或 --drop，和按鈕上的 --mark。")
        return do_relay_ask(side, a.id, a.how, a.mark)
    if a.what == "relay-check":  # 「再查一次」: did the running collectors take a take-out up
        return taken_answer(side, {"side": side}, wait=RELAY_TAKEUP_WAIT) or status(side)
    return do_begin(side, handover=a.handover, wait=a.wait)


def window_main(argv):
    """token-prompt: talks to the owner in its own window and prints no JSON. Whatever goes wrong,
    only the kind of error is shown (never a message, which might hold what was pasted)."""
    try:
        a = parser().parse_args(argv)
        side = side_of(a.side)
    except Usage as exc:
        tell(f"設定程式的用法不對：{exc}")
        return 2
    if a.self_test:
        try:
            seen = self_test(side)
        except Exception as exc:
            seen = {"ok": False, "why": "error", "error": type(exc).__name__}
        tell(json.dumps(seen, ensure_ascii=False))
        return 0 if seen["ok"] else 1
    try:
        if a.try_box:
            return try_window(side)
        return token_prompt(side)
    except Exception as exc:
        tell(back_to(f"{PROBLEMS['error']}（{type(exc).__name__}）關掉這個視窗，回設定面板再開一次。", side))
        try:
            if not a.try_box:  # a try writes nothing, not even this
                note_window(side, time.time() - WINDOW_LIFE, problems=["error"], open=False)
        except Exception:
            pass
        time.sleep(CLOSE_AFTER_OK)
        return 1


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["token-prompt"]:
        return window_main(argv)
    try:
        result = run(argv)
        code = exit_code(result)
    except Usage as exc:
        result, code = answer(None, "stuck", f"設定程式的用法不對：{exc}", {"usage": True}), 2
    except Exception as exc:  # the panel always gets one answer it can show
        result, code = answer(None, "stuck", f"設定程式出錯了：{type(exc).__name__}: {exc}", {"error": type(exc).__name__}), 1
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
