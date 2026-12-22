#!/usr/bin/env python
"""Compare the installed Discord AI room programs with this repository, and update them.

    python tools/install.py --side codex --check    compare only, change nothing
    python tools/install.py --side codex            back up what is there, then install
    python tools/install.py --side claude [--check] [--with-manager]

What it touches: the programs and the skill, nothing else.
What it never touches: config.json, registry.json, local.md, state/, tokens, hooks.json, settings.json.

It also says whether this computer's Codex hooks.json still matches the hook template of this
version. It never edits hooks.json: that, and asking JJ to trust the changed hook, stay manual
(README, "更新掛勾"). For the Claude side it says whether settings.json has the three hooks of this
version, and for either side whether an always-on collector is running. Both are only reported.

Either every file is replaced or none is: if one cannot be written, the ones already replaced are
put back from the backup. The installed version is recorded per side, because Claude and Codex
on one computer are updated separately (they share only the core, ai_room.py).

Exit code: 0 = done or nothing to do, 1 = stopped (it says why).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ROOM = Path(os.environ.get("AI_ROOM_HOME") or Path.home() / ".ai-room")
CODEX = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
CLAUDE = Path(os.environ.get("CLAUDE_HOME") or Path.home() / ".claude")
# Where the Codex side reads channel.json: fixed in ai_room_codex.py, not under CODEX_HOME.
CONNECTOR = Path.home() / ".codex" / "mcp" / "discord"
RECORD = ROOM / "installed.json"
HOOKS_TEMPLATE = "codex/hooks.template.json"
MARKS = re.compile(r"__(CMD_EXE|AI_ROOM_DIR|PYTHON_EXE)__")


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest().upper()


def plan(side, with_manager=False):
    """[(file in the repository, where it is installed)]"""
    out = [("core/ai_room.py", ROOM / "ai_room.py"), ("core/ai_room_check.py", ROOM / "ai_room_check.py")]
    if side == "codex":
        out += [("codex/ai_room_codex.py", ROOM / "ai_room_codex.py"),
                ("codex/codex_hook.cmd", ROOM / "codex_hook.cmd"),
                ("codex/skill/discord-ai-room/SKILL.md", CODEX / "skills" / "discord-ai-room" / "SKILL.md")]
    else:
        out += [("claude/skill/discord-ai-room/SKILL.md", CLAUDE / "skills" / "discord-ai-room" / "SKILL.md")]
        if with_manager or (ROOM / "ai_room_manager.py").exists():
            out += [("manager/ai_room_manager.py", ROOM / "ai_room_manager.py")]
    return out


def check_sums(needed):
    """Why this checkout must not be installed, or "" if it is sound. The list has to exist, be
    well formed, cover everything about to be installed, and every listed file has to match."""
    sums = REPO / "SHA256SUMS"
    if not sums.exists():
        return "找不到 SHA256SUMS。"
    listed = {}
    for n, line in enumerate(sums.read_text("utf-8").splitlines(), 1):
        if not line.strip():
            continue
        m = re.fullmatch(r"([0-9A-Fa-f]{64})\s+\*?(\S.*)", line.strip())
        if not m:
            return f"SHA256SUMS 第 {n} 行格式不對。"
        listed[m.group(2).strip()] = m.group(1).upper()
    missing = [rel for rel in needed if rel not in listed]
    if missing:
        return "SHA256SUMS 沒有列到這些要用的檔案：" + "、".join(missing)
    bad = [rel for rel, want in listed.items() if not (REPO / rel).is_file() or sha(REPO / rel) != want]
    if bad:
        return "這些檔案跟 SHA256SUMS 不符，可能沒抓完整或被改過：" + "、".join(bad)
    return ""


def hooks_state():
    """(matches, what to tell the reader) for this computer's Codex hooks.json against the
    template of this version: same command shape and timeout for every event in the template."""
    try:
        template = json.loads((REPO / HOOKS_TEMPLATE).read_text("utf-8"))["hooks"]
    except (OSError, ValueError, KeyError):
        return False, "讀不到這一版的掛勾範本。"
    path = CODEX / "hooks.json"
    try:
        mine = json.loads(path.read_text("utf-8-sig")).get("hooks") or {}
    except (OSError, ValueError, AttributeError):
        return False, f"讀不到 {path}，沒辦法確認掛勾。"
    wrong = []
    for event, groups in template.items():
        for want in (h for g in groups for h in g.get("hooks", [])):
            shape = re.escape(want.get("command", ""))
            for mark in ("__CMD_EXE__", "__AI_ROOM_DIR__", "__PYTHON_EXE__"):
                shape = shape.replace(re.escape(mark), ".+?")
            found = [h for g in (mine.get(event) or []) for h in g.get("hooks", [])
                     if re.fullmatch(shape, h.get("command", "")) and h.get("timeout") == want.get("timeout")
                     and not MARKS.search(h.get("command", ""))]
            if not found:
                wrong.append(event)
    if wrong:
        return False, "這台的 hooks.json 跟這一版的範本不一樣：" + "、".join(sorted(set(wrong))) + "。"
    return True, "這台的 hooks.json 跟這一版的範本一致。"


def claude_hooks_state():
    """(all there, what to tell the reader) for the three Claude Code hooks of this version in this
    computer's settings.json: the waiter at the end of a turn (Stop) and when the conversation's
    process starts (SessionStart), and the look between steps (PostToolUse)."""
    path = CLAUDE / "settings.json"
    try:
        mine = json.loads(path.read_text("utf-8-sig")).get("hooks") or {}
    except (OSError, ValueError, AttributeError):
        return False, f"讀不到 {path}，沒辦法確認掛勾。"

    def has(event, needle):
        return any(needle in json.dumps(h, ensure_ascii=False)
                   for g in (mine.get(event) or []) if isinstance(g, dict) for h in g.get("hooks", []))

    left = sorted({event for event, groups in mine.items() if isinstance(groups, list)
                   for g in groups if isinstance(g, dict) for h in g.get("hooks", [])
                   if "ai_room" in json.dumps(h, ensure_ascii=False) and MARKS.search(json.dumps(h, ensure_ascii=False))})
    if left:
        return False, (f"{path} 的 {'、'.join(left)} 還有沒換掉的標記（__AI_ROOM_DIR__、__PYTHON_EXE__），"
                       "要換成這台的絕對路徑（正斜線）。")

    missing = [name for name, there in (("Stop（閒著時等訊息）", has("Stop", "ai_room.py")),
                                       ("SessionStart（重開後不用先跑一輪就開始等）", has("SessionStart", "ai_room.py")),
                                       ("PostToolUse（工作中每個步驟後看收件匣）", has("PostToolUse", "ai_room_check.py")))
               if not there]
    if missing:
        return False, "這台 Claude 的 settings.json 還沒有：" + "、".join(missing) + "。照 claude/settings-hook.json 加（DEPLOYMENT.md「Claude 桌面 App 的 Code 工作階段」第 2 步；改設定，先問擁有者）。"
    return True, "這台 Claude 的 settings.json 三個掛勾都在。"


def collector_running(side):
    """Is an always-on collector alive for this side? (It holds this lock while it lives.)"""
    path = ROOM / "state" / f"receiver-{side}.lock"
    if os.name != "nt" or not path.exists():
        return False
    import msvcrt
    try:
        with open(path, "a+") as f:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        return False
    except OSError:
        return True


def strings_in(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings_in(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings_in(item)


def placeholders():
    """The placeholder values of this version's setting templates, like "<伺服器編號>"."""
    found = set()
    for rel in ("codex/config.template.json", "claude/config.template.json", "codex/connector/channel.json"):
        try:
            data = json.loads((REPO / rel).read_text("utf-8-sig"))
        except (OSError, ValueError):
            continue
        found.update(v for v in strings_in(data) if v.startswith("<") and v.endswith(">"))
    return found


def settings_state(side):
    """What is wrong with the hand-written settings the programs read, or None. Unreadable, the
    programs quietly treat them as empty, so nothing is collected or woken and the errors they give
    point elsewhere."""
    files = [ROOM / "config.json"]
    if side == "codex":
        files.append(CONNECTOR / "channel.json")
    told = []
    for path in files:
        if not path.exists():
            told.append(f"還沒有 {path}（第一次安裝照 DEPLOYMENT.md「從 GitHub 安裝及填寫本機設定」寫）。")
            continue
        try:
            data = json.loads(path.read_text("utf-8-sig"))
        except UnicodeDecodeError:
            told.append(f"{path} 不是 UTF-8 存的（例如 Windows PowerShell 的 > 會存成 UTF-16），程式讀不懂；用記事本另存成 UTF-8。")
            continue
        except ValueError as exc:
            told.append(f"{path} 的 JSON 格式不對（第 {getattr(exc, 'lineno', '?')} 行第 {getattr(exc, 'colno', '?')} 欄："
                        f"{getattr(exc, 'msg', exc)}），程式會當成空的，什麼都收不到。常見原因：路徑用了反斜線，改成正斜線。")
            continue
        except OSError as exc:
            told.append(f"讀不到 {path}（{type(exc).__name__}）。")
            continue
        if not isinstance(data, dict):
            told.append(f"{path} 最外層要是一個 {{…}} 物件，現在是 {type(data).__name__}；照範本的樣子寫。")
            continue
        left = sorted(placeholders() & set(strings_in(data)))
        if left:
            told.append(f"{path} 裡還有範本的佔位字（{'、'.join(left)}），要換成這次部署的實際值。")
    return "設定：" + " ".join(told) if told else None


def collector_stale(side):
    """A running collector keeps the files it started with: replacing them does not change it. It
    writes down which files it runs (state/receiver-<side>.json, from 1.9.6 on). Returns what to
    tell when it runs other files than the installed ones, or cannot tell; None when all is well.
    Said on every run, --check too, until it is started again. Both sides share the core, so the
    other side's collector is looked at too."""
    if not collector_running(side):
        return None
    name = {"codex": "Codex", "claude": "Claude"}[side]
    command = "ai_room_codex.py serve" if side == "codex" else "ai_room_manager.py 或 ai_room.py serve --side claude"
    how = (f"先在工作管理員（「詳細資料」分頁，加上「命令列」欄）確認那個程序的命令列有 {command}，"
           "再結束它（PowerShell：Stop-Process -Id <程序編號>），然後用原本開它的方式啟動一次："
           "「啟動」資料夾裡的捷徑（README「常駐收件」），或登出再登入。重開前，對話照舊收得到訊息。")
    try:
        record = json.loads((ROOM / "state" / f"receiver-{side}.json").read_text("utf-8"))
        pid, files = int(record["pid"]), dict(record["files"])
    except (OSError, ValueError, KeyError, TypeError):
        return (f"常駐收件要重開：{name} 那一邊的收件程式是 1.9.6 以前的版本啟動的，看不出它跑的是哪一版；"
                "剛更新過的話，它還在跑舊版。" + how.replace("<程序編號>", "<它的程序編號>"))
    old = [n for n, digest in sorted(files.items())
           if not (ROOM / n).is_file() or sha(ROOM / n).lower() != str(digest).lower()]
    if not old:
        return None
    return (f"常駐收件要重開：{name} 那一邊的收件程式（程序 {pid}）還在跑舊版（{'、'.join(old)} 跟裝好的不一樣）。"
            + how.replace("<程序編號>", str(pid)))


def commit():
    try:
        r = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def differing(side, with_manager=False):
    return [(REPO / rel, dest, rel) for rel, dest in plan(side, with_manager)
            if not dest.exists() or sha(dest) != sha(REPO / rel)]


def replace_all(todo):
    """Replace every file or none. Returns the backup folder (or None when nothing existed)."""
    backup = ROOM / "backup" / time.strftime("%Y%m%d-%H%M%S")
    staged, done = [], []
    try:
        for src, dest, rel in todo:  # everything is copied next to its place first
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".new")
            shutil.copy2(src, tmp)
            staged.append(tmp)
        for src, dest, rel in todo:
            if dest.exists():
                backup.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, backup / rel.replace("/", "__"))
        for src, dest, rel in todo:
            had = dest.exists()
            os.replace(dest.with_name(dest.name + ".new"), dest)
            done.append((dest, rel, had))
    except OSError as exc:
        for dest, rel, had in done:  # put back what was already replaced
            try:
                if had:
                    shutil.copy2(backup / rel.replace("/", "__"), dest)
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


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Check / update the Discord AI room programs from this repository")
    ap.add_argument("--side", choices=["codex", "claude"], required=True)
    ap.add_argument("--check", action="store_true", help="compare only")
    ap.add_argument("--with-manager", action="store_true", help="claude side: also install the always-on helper")
    args = ap.parse_args(argv)
    other = "claude" if args.side == "codex" else "codex"

    plugins = {}
    try:
        plugins = json.loads((ROOM / "plugins.json").read_text("utf-8-sig")).get("sides") or {}
    except (OSError, ValueError, AttributeError):
        pass
    if plugins and not args.check:
        print("停：這台已經換成外掛版（" + "、".join(sorted(plugins)) + "），程式由外掛自己更新。"
              "這個工具不比版本、會直接蓋掉外掛放的程式，所以不再用它；要更新，在 Claude 或 Codex 的外掛清單更新。")
        return 1

    version = (REPO / "VERSION").read_text("utf-8").strip()
    record = {}
    try:
        record = json.loads(RECORD.read_text("utf-8"))
    except (OSError, ValueError):
        pass
    sides = record.get("sides") if isinstance(record.get("sides"), dict) else {}
    print(f"版本庫：{version}" + (f"（{commit()}）" if commit() else ""))
    print(f"這台 {args.side} 這一邊裝的：{(sides.get(args.side) or {}).get('version', '沒有紀錄（第一次用這個工具，或是手動裝的）')}")

    needed = [rel for rel, _ in plan(args.side, args.with_manager)] + ["VERSION"]
    if args.side == "codex":
        needed.append(HOOKS_TEMPLATE)
    why = check_sums(needed)
    if why:
        print("停：" + why)
        return 1

    todo = differing(args.side, args.with_manager)
    for rel, dest in plan(args.side, args.with_manager):
        state = "沒裝" if not dest.exists() else ("相同" if sha(dest) == sha(REPO / rel) else "不同")
        print(f"  {state}  {rel}  →  {dest}")
    print("  （ai_room.py 是 Claude 和 Codex 共用的核心：換它，同一台的另一邊也會跟著用新的。）")

    hooks_ok, hooks_text = (True, "")
    if args.side == "codex":
        hooks_ok, hooks_text = hooks_state()
        print("掛勾：" + hooks_text + ("" if hooks_ok else
              "裝完程式後請照 README 的「更新掛勾」做，並請 JJ 到 Codex「設定 → 掛勾」重新信任。這個工具不會改 hooks.json。"))
    else:
        print("掛勾：" + claude_hooks_state()[1] + "這個工具不會改 settings.json。")
    problem = settings_state(args.side)
    if problem:
        print(problem)
    print("常駐收件：" + ("這一邊有在跑。" if collector_running(args.side) else
                      "這一邊現在沒有在跑。沒有它，忙碌中的對話要等那一輪結束才收得到訊息，訊息上也不會有 ⏳（README「常駐收件」）。"))

    if args.check:
        print(f"要更新的檔案：{len(todo)} 個。這次只比對，沒有改任何東西。" if todo else "程式都是最新的，不用更新。")
    elif not todo:
        print("程式都是最新的，沒有改任何東西。")
    else:
        try:
            backup = replace_all(todo)
        except RuntimeError as exc:
            print(f"停：換檔案時失敗（{exc}）。已經換掉的都放回原樣了，這台還是更新前的狀態。")
            return 1
        print(f"已更新 {len(todo)} 個檔案。" + (f"舊檔備份在 {backup}" if backup else ""))
        print("等待 Discord 的程式下一次啟動就會用新版：讓對話跑完一輪即可。")
        if any(rel.startswith("manager/") for _, _, rel in todo):
            print("常駐程式要重開才會用新版：結束正在跑的 ai_room_manager.py，再用 pythonw 啟動一次。")
    for side in (args.side, other):  # the other side runs the shared core too
        stale = collector_stale(side)
        if stale:
            print(stale)

    if not args.check:
        sides[args.side] = {"version": version, "commit": commit(), "when": time.strftime("%Y-%m-%d %H:%M:%S")}
        if args.side == "codex":
            sides["codex"]["hooks_match"] = hooks_ok
        ROOM.mkdir(parents=True, exist_ok=True)
        RECORD.write_text(json.dumps({"sides": sides}, ensure_ascii=False, indent=1), "utf-8")

    # the other side on this computer is a separate update
    other_installed = (ROOM / "ai_room_codex.py").exists() if other == "codex" else (CLAUDE / "skills" / "discord-ai-room" / "SKILL.md").exists()
    if other_installed:
        left = [rel for _, _, rel in differing(other)]
        if left:
            print(f"另外：這台的 {other} 那一邊還有 {len(left)} 個檔跟版本庫不同（{'、'.join(left)}），"
                  f"要另外用 --side {other} 更新。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
