"""Tests for tools/install.py, in temporary folders (nothing on this computer is touched)."""
import contextlib, importlib.util, io, json, os, shutil, sys, tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
home = Path(tempfile.mkdtemp(prefix="airoom-inst-"))
os.environ["AI_ROOM_HOME"] = str(home / "room")
os.environ["CODEX_HOME"] = str(home / "codex")
os.environ["CLAUDE_HOME"] = str(home / "claude")
spec = importlib.util.spec_from_file_location("inst", REPO / "tools" / "install.py")
inst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inst)
inst.CONNECTOR = home / "connector"  # the Codex side's channel.json; not under CODEX_HOME
ok = True


def check(name, cond):
    global ok
    print(("PASS " if cond else "FAIL ") + name)
    ok &= bool(cond)


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = inst.main(list(argv))
    return rc, out.getvalue()


def record():
    try:
        return json.loads(inst.RECORD.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


VERSION = (REPO / "VERSION").read_text("utf-8").strip()

rc, out = run("--side", "codex", "--check")
check("--check on an empty computer changes nothing", rc == 0 and not inst.ROOM.exists() and "只比對" in out)

rc, out = run("--side", "codex")
files = [dest for _, dest in inst.plan("codex")]
check("install puts every file in place, identical", rc == 0 and all(d.exists() for d in files)
      and not inst.differing("codex") and f"已更新 {len(files)} 個檔案" in out
      and (inst.ROOM / "ai_room_check.py").exists())
if rc != 0 or not record():  # show why (e.g. SHA256SUMS not regenerated after a change: run tools/make_sums.py)
    print(f"install rc={rc}", out, sep="\n")
check("version is recorded for that side only", record()["sides"]["codex"]["version"] == VERSION and "claude" not in record()["sides"])
check("hooks.json missing: said so, never created", "讀不到" in out and not (inst.CODEX / "hooks.json").exists()
      and record()["sides"]["codex"]["hooks_match"] is False)

template = (REPO / "codex" / "hooks.template.json").read_text("utf-8")
(inst.CODEX / "hooks.json").write_text(template.replace("__CMD_EXE__", "C:/WINDOWS/System32/cmd.exe")
                                       .replace("__AI_ROOM_DIR__", "C:/Users/x/.ai-room").replace("__PYTHON_EXE__", "C:/py/python.exe"), "utf-8")
rc, out = run("--side", "codex", "--check")
check("a hooks.json made from this template is recognised", "跟這一版的範本一致" in out)
good_hooks = (inst.CODEX / "hooks.json").read_bytes()
(inst.CODEX / "hooks.json").write_text(template, "utf-8")
rc, out = run("--side", "codex", "--check")
check("the template merged with its marks left in is not taken as set up", "跟這一版的範本不一樣" in out)
(inst.CODEX / "hooks.json").write_bytes(good_hooks)
old_hooks = json.loads((inst.CODEX / "hooks.json").read_text("utf-8"))
old_hooks["hooks"]["Stop"][0]["hooks"][0]["timeout"] = 86400
(inst.CODEX / "hooks.json").write_text(json.dumps(old_hooks), "utf-8")
rc, out = run("--side", "codex")
rc2, out2 = run("--side", "codex")
check("an older hooks.json is reported every time, not just once", "不一樣：Stop" in out and "不一樣：Stop" in out2
      and record()["sides"]["codex"]["hooks_match"] is False)

core, bridge = inst.ROOM / "ai_room.py", inst.ROOM / "ai_room_codex.py"
core.write_text("old core", "utf-8"); bridge.write_text("old bridge", "utf-8")
real_replace, calls = os.replace, []


def failing(src, dst):
    calls.append(dst)
    if len(calls) == 2:
        raise PermissionError("file in use")
    return real_replace(src, dst)


inst.os.replace = failing
rc, out = run("--side", "codex")
inst.os.replace = real_replace
check("if one file cannot be replaced, the others are put back and it says it stopped",
      rc == 1 and core.read_text("utf-8") == "old core" and bridge.read_text("utf-8") == "old bridge"
      and "還是更新前的狀態" in out and not list(inst.ROOM.glob("*.new")))

rc, out = run("--side", "codex")
backups = list((inst.ROOM / "backup").glob("*/core__ai_room.py"))
check("a normal update backs the old files up first", rc == 0 and not inst.differing("codex")
      and any(b.read_text("utf-8") == "old core" for b in backups))

bridge.write_text("old bridge", "utf-8")
rc, out = run("--side", "claude")
check("updating one side says the other still has old files, and records only its own",
      rc == 0 and "codex 那一邊還有 1 個檔" in out and record()["sides"]["claude"]["version"] == VERSION)
check("Claude settings.json missing: said so, never created", "讀不到" in out and "settings.json" in out
      and not (inst.CLAUDE / "settings.json").exists())
check("no collector running is said plainly", "常駐收件：這一邊現在沒有在跑" in out)
(inst.CLAUDE / "settings.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [
    {"type": "command", "command": "[ -f C:/x/.ai-room/ai_room.py ] && py C:/x/.ai-room/ai_room.py wait --side claude"}]}]}}), "utf-8")
rc, out = run("--side", "claude", "--check")
check("only the waiter hook there: the other two are reported missing",
      "還沒有：SessionStart（" in out and "PostToolUse（" in out and "Stop（" not in out)
hook_template = (REPO / "claude" / "settings-hook.json").read_text("utf-8")
(inst.CLAUDE / "settings.json").write_text(hook_template.replace("__AI_ROOM_DIR__", "C:/x/.ai-room").replace("__PYTHON_EXE__", "C:/py/python.exe"), "utf-8")
before = (inst.CLAUDE / "settings.json").read_bytes()
rc, out = run("--side", "claude", "--check")
check("a settings.json made from this template is recognised, and left alone", "三個掛勾都在" in out and (inst.CLAUDE / "settings.json").read_bytes() == before)
(inst.CLAUDE / "settings.json").write_text(hook_template, "utf-8")
rc, out = run("--side", "claude", "--check")
check("Claude hooks with the marks left in are reported", "還有沒換掉的標記" in out and "三個掛勾都在" not in out)
(inst.CLAUDE / "settings.json").write_bytes(before)

settings = inst.ROOM / "config.json"
rc, out = run("--side", "claude", "--check")
check("no config.json yet: said so", "設定：還沒有" in out and "config.json" in out)
settings.write_text(r'{"guild": "1", "sides": {"claude": {"token_file": "C:\Users\x\t.env"}}}', "utf-8")
rc, out = run("--side", "claude", "--check")
check("a config.json with backslash paths is reported with where and why", "JSON 格式不對" in out and "反斜線" in out)
settings.write_bytes(json.dumps({"guild": "1", "main": "2"}).encode("utf-8-sig"))
rc, out = run("--side", "claude", "--check")
check("a config.json saved with a byte-order mark is fine", "設定：" not in out)
settings.write_text(json.dumps({"guild": "<伺服器編號>"}, ensure_ascii=False), "utf-8")
rc, out = run("--side", "claude", "--check")
check("template placeholders left in are reported", "佔位字" in out and "<伺服器編號>" in out)
settings.write_text(json.dumps({"guild": "1", "machine": "QA <Lab>"}), "utf-8")
rc, out = run("--side", "claude", "--check")
check("angle brackets that are not a template placeholder are not reported", "設定：" not in out)
for root in ("null", "[]", '"text"'):
    settings.write_text(root, "utf-8")
    rc, out = run("--side", "claude", "--check")
    check(f"a config.json whose top is {root} is reported", "最外層要是一個" in out)
settings.write_text(json.dumps({"guild": "1"}), "utf-16")
rc, out = run("--side", "claude", "--check")
check("a config.json saved as UTF-16 is reported", "不是 UTF-8" in out)
settings.write_text(json.dumps({"guild": "1"}), "utf-8")
(inst.CODEX / "mcp" / "discord").mkdir(parents=True, exist_ok=True)
(inst.CODEX / "mcp" / "discord" / "channel.json").write_text(json.dumps({"expectedBotId": "1"}), "utf-8")
rc, out = run("--side", "codex", "--check")
check("with a custom CODEX_HOME the Codex side looks for channel.json where the collector reads it",
      str(inst.CONNECTOR / "channel.json") in out and str(inst.CODEX / "mcp") not in out)
inst.CONNECTOR.mkdir(parents=True, exist_ok=True)
(inst.CONNECTOR / "channel.json").write_text("{", "utf-8")
rc, out = run("--side", "codex", "--check")
check("a broken channel.json there is reported", "設定：" in out and "channel.json" in out)
(inst.CONNECTOR / "channel.json").write_text(json.dumps({"expectedBotId": "1"}), "utf-8")
rc, out = run("--side", "codex", "--check")
check("a good channel.json there and a good config.json: nothing to say", "設定：" not in out)
settings.unlink()
if os.name == "nt":
    import msvcrt
    (inst.ROOM / "state").mkdir(parents=True, exist_ok=True)
    held = open(inst.ROOM / "state" / "receiver-claude.lock", "a+")
    msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
    rc, out = run("--side", "claude", "--check")
    check("a running collector is seen", "常駐收件：這一邊有在跑" in out)
    held.close()
    rc, out = run("--side", "claude", "--check")
    check("and its absence too", "常駐收件：這一邊現在沒有在跑" in out)

if os.name == "nt":
    import hashlib, msvcrt
    lock = open(inst.ROOM / "state" / "receiver-codex.lock", "a+")
    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    note = inst.ROOM / "state" / "receiver-codex.json"
    note.unlink(missing_ok=True)
    rc, out = run("--side", "codex", "--check")
    check("a collector started before 1.9.6 cannot tell what it runs: said so, with how to restart it",
          "1.9.6 以前的版本啟動的" in out and "ai_room_codex.py serve" in out)
    digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    files = {"ai_room.py": digest(core), "ai_room_codex.py": digest(bridge)}
    note.write_text(json.dumps({"pid": 4242, "started": 1, "files": files}), "utf-8")
    rc, out = run("--side", "codex", "--check")
    check("a collector running the installed files: nothing said", "常駐收件要重開" not in out)
    bridge.write_text("old bridge", "utf-8")
    rc, out = run("--side", "codex")
    check("after an update it says the collector still runs the old file, by number and name",
          rc == 0 and "程序 4242" in out and "ai_room_codex.py 跟裝好的不一樣" in out and "Stop-Process -Id 4242" in out)
    rc, out = run("--side", "codex", "--check")
    check("and keeps saying it when nothing is left to update", "程式都是最新的" in out and "程序 4242" in out)
    files["ai_room_codex.py"] = digest(bridge)
    note.write_text(json.dumps({"pid": 4343, "started": 2, "files": files}), "utf-8")
    rc, out = run("--side", "codex", "--check")
    check("started again with the new files: nothing said", "常駐收件要重開" not in out)
    other = open(inst.ROOM / "state" / "receiver-claude.lock", "a+")
    msvcrt.locking(other.fileno(), msvcrt.LK_NBLCK, 1)
    (inst.ROOM / "state" / "receiver-claude.json").write_text(json.dumps(
        {"pid": 5151, "started": 3, "files": {"ai_room.py": "0" * 64}}), "utf-8")
    rc, out = run("--side", "codex", "--check")
    check("the other side's collector running an old core is told too, and which side it is",
          "Claude 那一邊的收件程式（程序 5151）" in out and "ai_room.py 跟裝好的不一樣" in out
          and "Codex 那一邊" not in out and "命令列" in out)
    other.close()
    lock.close()
    rc, out = run("--side", "codex", "--check")
    check("no collector running: nothing said about restarting", "常駐收件要重開" not in out)

tmp = home / "repo"
shutil.copytree(REPO, tmp, ignore=shutil.ignore_patterns(".git", "__pycache__"))
inst.REPO = tmp
needed = [rel for rel, _ in inst.plan("codex")] + ["VERSION", inst.HOOKS_TEMPLATE]
check("a sound checkout passes", inst.check_sums(needed) == "")
sums = (tmp / "SHA256SUMS").read_text("utf-8")
(tmp / "SHA256SUMS").write_text("\n".join(l for l in sums.splitlines() if l.endswith("VERSION")) + "\n", "utf-8")
check("a list that leaves out what is installed is refused", "沒有列到" in inst.check_sums(needed))
(tmp / "SHA256SUMS").write_text(sums + "not a hash line\n", "utf-8")
check("a malformed list is refused", "格式不對" in inst.check_sums(needed))
(tmp / "SHA256SUMS").write_text(sums, "utf-8")
(tmp / "core" / "ai_room.py").write_text("tampered", "utf-8")
check("a changed file is refused", "不符" in inst.check_sums(needed))
(tmp / "SHA256SUMS").unlink()
check("no list at all is refused", "找不到" in inst.check_sums(needed))
rc, out = run("--side", "codex", "--check")
check("and the tool stops instead of comparing", rc == 1 and out.strip().endswith("找不到 SHA256SUMS。"))

print("ALL OK" if ok else "SOME FAILED")
