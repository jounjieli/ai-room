#!/usr/bin/env python
"""Write the two plugins under plugins/ from the sources in this repository.

    python tools/build_plugins.py           rewrite plugins/claude and plugins/codex
    python tools/build_plugins.py --check   only say whether plugins/ is what the sources make

It is also the one place that hands out build numbers: tools/builds.json (committed) keeps the last
number and the content it was given to (a hash of both plugins as built with build 0). When what it
builds differs, the number goes up by one, the ledger is rewritten and CORE_BUILD in core/ai_room.py
follows; --check fails while the ledger is not what is built, so changed content never ships under an
old number. The number goes into bundle.json (the plugin's and its core's) and CORE_BUILD; the
plugins compare (version, build), the build only between equal versions. Never a time.
The ledger also keeps plugin_life.py's REMOVAL with a fingerprint of all the code a removal reaches
from its entry points (REMOVAL_CODE): a change there with the same REMOVAL builds nothing and fails --check.

The programs, skills and the two setup panels inside the plugins are copies: edit core/, claude/,
codex/, manager/ and plugin/, then run this. The tests fail while plugins/ and the sources differ. The two plugins'
manifests and the two marketplace files get their version from VERSION here too.

Claude reads .claude-plugin/marketplace.json; Codex reads .agents/plugins/marketplace.json, and
only that one when both are there (it takes the first it finds), so each lists only its own plugin.
"""
import argparse
import ast
import filecmp
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
NAME = "discord-ai-room"
MARKET = "ai-room"
AUTHOR = {"name": "ai-room"}
DESCRIPTION = {
    "claude": "讓這台的 Claude 對話透過私人 Discord 頻道，跟別台電腦和 Codex 的對話互相交辦、回報和叫醒。",
    "codex": "讓這台的 Codex 對話透過私人 Discord 頻道，跟別台電腦和 Claude 的對話互相交辦、回報和叫醒。",
}
# Which core API each side's programs work with. Raise the upper end only after the side's
# programs were tested with that core; the core keeps names that ai_room_codex.py and the manager
# use (tests/test_plugins.py looks).
NEEDS_CORE_API = {"claude": [1, 1], "codex": [1, 1]}
CORE = ("ai_room.py", "ai_room_check.py", "plugin_life.py")
# The python.txt forms this build's hook.cmd reads (plugin_life.NOTE_FORMS): 2 = also python\<tag>\python.exe
# inside the shared folder. The other side's setup reads it from bundle.json before writing that form.
PYTHON_NOTE_FORMS = 2
FILES = {  # (source in this repository, where it goes inside the plugin)
    "claude": [
        ("core/ai_room.py", "lib/ai_room.py"),
        ("core/ai_room_check.py", "lib/ai_room_check.py"),
        ("manager/ai_room_manager.py", "lib/ai_room_manager.py"),
        ("plugin/plugin_life.py", "lib/plugin_life.py"),
        ("plugin/plugin_setup.py", "lib/plugin_setup.py"),  # setup steps: the Claude panel, the Codex chat guide
        ("plugin/hook.cmd", "lib/hook.cmd"),
        ("plugin/python_pin.json", "lib/python_pin.json"),  # the Python release setup downloads
        ("claude/skill/discord-ai-room/SKILL.md", "skills/discord-ai-room/SKILL.md"),
        ("claude/panel/register.tsx", "hooks/register.tsx"),  # the setup panel: hooks.json names it under modules
        ("claude/panel/panel-state.d.ts", "types/index.d.ts"),  # its state contract, named in plugin.json
    ],
    "codex": [
        ("core/ai_room.py", "lib/ai_room.py"),
        ("core/ai_room_check.py", "lib/ai_room_check.py"),
        ("codex/ai_room_codex.py", "lib/ai_room_codex.py"),
        ("manager/ai_room_manager.py", "lib/ai_room_manager.py"),  # the helper, when it runs on this side (D2)
        ("plugin/plugin_life.py", "lib/plugin_life.py"),
        ("plugin/plugin_setup.py", "lib/plugin_setup.py"),  # setup steps: the Claude panel, the Codex chat guide
        ("plugin/hook.cmd", "lib/hook.cmd"),
        ("plugin/python_pin.json", "lib/python_pin.json"),  # the Python release setup downloads
        ("codex/skill/discord-ai-room/SKILL.md", "skills/discord-ai-room/SKILL.md"),
        # Codex's setup guide (Codex has no panel): the pinned Python is filled in (FILLED)
        ("codex/skill/dcroom-setup/SKILL.md", "skills/dcroom-setup/SKILL.md"),
        # the other three of the four commands both sides have (Claude: the panel's /dcroom-*)
        ("codex/skill/dcroom-status/SKILL.md", "skills/dcroom-status/SKILL.md"),
        ("codex/skill/dcroom-manager/SKILL.md", "skills/dcroom-manager/SKILL.md"),
        ("codex/skill/dcroom-remove/SKILL.md", "skills/dcroom-remove/SKILL.md"),
        # the Codex setup panel: an MCP server Codex starts as .mcp.json says (plugin.json names that
        # file under mcpServers), its page and what finds Node for it. Outside lib/: none of it is a
        # program the shared folder gets, so none of it is in bundle.json
        ("codex/panel/server.mjs", "panel/server.mjs"),
        ("codex/panel/page.html", "panel/page.html"),
        ("codex/panel/launch.cmd", "panel/launch.cmd"),
        ("codex/panel/mcp.json", ".mcp.json"),
    ],
}
# What the swap in main() replaces inside plugins/<side>: every top folder and top file a build writes.
PARTS = ("bin", "lib", "skills", "hooks", "types", "panel", ".claude-plugin", ".codex-plugin", ".mcp.json")
# Sources whose {{pin.<field>}} marks are filled from plugin/python_pin.json, the one pin: the Codex
# guide downloads the same Python the panel does with PowerShell (no Python yet), so the text holds
# the pin's values; tests/test_codex_guide.py checks the built text against the pin.
FILLED = {"codex/skill/dcroom-setup/SKILL.md"}
PIN_MARK = re.compile(r"\{\{pin\.([a-z_0-9]+)\}\}")
KEPT = {  # written by hand inside plugins/, copied as they are
    "claude": ["hooks/hooks.json"],
    "codex": ["hooks/hooks.json"],
}
CONSTANT = re.compile(r'^(CORE_VERSION|CORE_API|DATA_FORMAT)\s*=\s*("?)([0-9.]+)\2', re.M)
BUILD_LINE = re.compile(r"^CORE_BUILD\s*=\s*(\d+)", re.M)
LEDGER = REPO / "tools" / "builds.json"
LIFE = REPO / "plugin" / "plugin_life.py"
REMOVAL_LINE = re.compile(r"^REMOVAL\s*=\s*(\d+)", re.M)
# What a removal does and decides, in plugin/plugin_life.py: all the code its entry points reach. The
# ledger keeps a fingerprint of it next to REMOVAL (the number by which `--both` hands the other side's
# removal over, or not): when any of it changes and REMOVAL does not, nothing is built and --check
# fails (THE RULE at REMOVAL there). THE FINGERPRINT FOLLOWS THE CALLS (B1F14): from these names, every
# top-level function, class and assignment of plugin_life.py that a reached one names (called, passed
# as an argument, read: any name in its syntax tree) is reached too, so a helper, a checker or a
# constant a removal starts to use counts as soon as it is named; nobody keeps a list of them. Listed
# here: the entry points (the removal's own, and those the setup panel calls) and the field tables with
# their checker. Comments, docstrings and layout do not count.
REMOVAL_CODE = (
    "uninstall", "later", "cleanup", "remove", "take_plugin_out",  # the removal's entry points
    "settle_removal", "begin_removal", "app_wait_done", "look_marks", "marks_known", "round_of",  # setup's
    "finish", "confirm_apps", "next_of_ours", "finish_argv", "manual_step",  # THE FINISH, THE APP CONFIRM
    "INSTALL_SPEC", "REMOVAL_SPEC", "SHORTCUT_SPEC", "APP_LIST_SPEC", "misfit")  # the field tables, checker


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8", newline="\n")


def fill_pin(text, pin):
    """text with each {{pin.<field>}} mark replaced by the pin's value: needs as a PowerShell list
    ('ssl', 'ctypes', ...), the rest as they are. Raises ValueError for a field the pin has not, or a
    value that cannot stand inside a PowerShell '...' string."""
    def value(m):
        field = m.group(1)
        if field not in pin:
            raise ValueError(f"python_pin.json 沒有 {field}（{m.group(0)}）")
        got = pin[field]
        items = got if field == "needs" else [got]
        if not all(isinstance(x, (str, int)) and not isinstance(x, bool) and "'" not in str(x)
                   and not set(str(x)) & set("\r\n`$") for x in items):
            raise ValueError(f"python_pin.json 的 {field} 不能放進說明文字")
        return ", ".join(f"'{x}'" for x in got) if field == "needs" else str(got)
    return PIN_MARK.sub(value, text)


class CannotBuild(Exception):
    """A source a build needs is not there, or cannot be used as it is. Nothing was written."""


def mcp_problems(data, side):
    """Why Codex could start no server from a .mcp.json's content `data` (a JSON object) once it sits
    at the top of the `side` plugin, a line for each cause; [] when it can. It has to name at least
    one server; each server a program (command, a string), its arguments (args, a list of strings) and
    the plugin's own folder to start in (cwd "."), and every argument that names a file of the plugin
    (it begins with a dot and a slash of either kind) has to name one this build puts there (FILES)."""
    servers = data.get("mcpServers")
    if not isinstance(servers, dict) or not servers:
        return ["mcpServers 是空的或不是物件（Codex 啟動不了任何伺服器）"]
    shipped = {dest for _, dest in FILES[side]}
    out = []
    for name, server in servers.items():
        if not isinstance(server, dict) or not isinstance(server.get("command"), str) or not server["command"] \
                or not isinstance(server.get("args"), list) or not all(isinstance(a, str) for a in server["args"]):
            out.append(f"伺服器 {name} 的 command 要是字串、args 要是字串清單")
            continue
        if server.get("cwd") != ".":
            out.append(f"伺服器 {name} 的 cwd 要是 \".\"（從外掛自己的資料夾啟動）")
        for arg in server["args"]:
            if arg.startswith((".\\", "./")) and arg.replace("\\", "/")[2:] not in shipped:
                out.append(f"伺服器 {name} 要啟動 {arg}，外掛裡沒有這個檔")
    return out


def missing_sources(sides=("claude", "codex"), repo=REPO):
    """Why a build cannot be made from `repo`: a line for each source of FILES that is not there, for
    a .mcp.json source that is not a JSON object, and for one Codex could start no server from
    (mcp_problems: no server, or one that starts a file the build does not put in the plugin). []
    when it can."""
    out = []
    for side in sides:
        for src, dest in FILES[side]:
            if not (repo / src).is_file():
                out.append(f"找不到 {src}（{side} 外掛的 {dest} 要從它產生）")
            elif dest == ".mcp.json":
                try:
                    data = json.loads((repo / src).read_bytes().decode("utf-8"))
                    if not isinstance(data, dict):
                        raise ValueError("not an object")
                except ValueError as exc:
                    out.append(f"{src} 不是一個 JSON 物件（{side} 外掛的 {dest}）：{exc}")
                else:
                    out += [f"{src} 的{why}（{side} 外掛的 {dest}）" for why in mcp_problems(data, side)]
    return out


def core_constants(text):
    found = {name: value for name, _, value in CONSTANT.findall(text)}
    return found.get("CORE_VERSION", "0"), int(found.get("CORE_API", 0)), int(found.get("DATA_FORMAT", 0))


def core_build_of(text):
    found = BUILD_LINE.search(text)
    return int(found.group(1)) if found else 0


def patched_core(text, core_version=None, core_api=None, data_format=None, core_build=None):
    """The same core with other constants (tests; and the build number of each build)."""
    if core_build is not None:
        text = BUILD_LINE.sub(f"CORE_BUILD = {int(core_build)}", text, count=1)
    if core_version is not None:
        text = re.sub(r'^CORE_VERSION\s*=\s*"[^"]*"', f'CORE_VERSION = "{core_version}"', text, count=1, flags=re.M)
    if core_api is not None:
        text = re.sub(r"^CORE_API\s*=\s*\d+", f"CORE_API = {core_api}", text, count=1, flags=re.M)
    if data_format is not None:
        text = re.sub(r"^DATA_FORMAT\s*=\s*\d+", f"DATA_FORMAT = {data_format}", text, count=1, flags=re.M)
    return text


def build(out, version=None, core_version=None, core_api=None, needs=None, sides=("claude", "codex"),
          repo=REPO, data_format=None, build_no=None):
    """Write the plugins into out/<side>/ and the two marketplace files into out/.. (when out is
    repo/plugins). Overrides are for tests. `build_no`: the build number (default: the ledger's)."""
    missing = missing_sources(sides, repo)
    if missing:  # before anything is written: never a plugin with a part left out
        raise CannotBuild("沒有建置：" + "；".join(missing))
    version = version or (repo / "VERSION").read_text("utf-8").strip()
    build_no = ledger()["build"] if build_no is None else int(build_no)
    for side in sides:
        root = out / side
        if root.exists():
            shutil.rmtree(root)
        files = {}
        for src, dest in FILES[side]:
            data = (repo / src).read_bytes()
            if src == "core/ai_room.py":
                data = patched_core(data.decode("utf-8"), core_version, core_api, data_format,
                                    build_no).encode("utf-8")
            if src in FILLED:
                pin = json.loads((repo / "plugin" / "python_pin.json").read_text("utf-8"))
                data = fill_pin(data.decode("utf-8"), pin).encode("utf-8")
            (root / dest).parent.mkdir(parents=True, exist_ok=True)
            (root / dest).write_bytes(data)
            if dest.startswith("lib/") and dest.endswith(".py"):
                files[Path(dest).name] = sha_bytes(data)
        for rel in KEPT[side]:
            src = repo / "plugins" / side / rel
            if src.resolve() != (root / rel).resolve():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, root / rel)
        cv, api, fmt = core_constants((root / "lib" / "ai_room.py").read_text("utf-8"))
        dump(root / "lib" / "bundle.json", {
            "plugin": NAME, "side": side, "version": version, "build": build_no,
            "core": {"version": cv, "build": build_no, "api": api, "format": fmt,
                     "files": {n: files[n] for n in CORE}},
            "needs_core_api": list((needs or {}).get(side) or NEEDS_CORE_API[side]),
            "python_note": PYTHON_NOTE_FORMS,
            "files": files,
        })
        if side == "claude":
            dump(root / ".claude-plugin" / "plugin.json", {
                "name": NAME, "version": version, "description": DESCRIPTION[side], "author": AUTHOR,
                "types": "./types/index.d.ts"})
        else:
            dump(root / ".codex-plugin" / "plugin.json", {
                "name": NAME, "version": version, "description": DESCRIPTION[side], "author": AUTHOR,
                "skills": "./skills/", "hooks": "./hooks/hooks.json", "mcpServers": "./.mcp.json",
                "interface": {"displayName": "Discord AI 討論室",
                              "shortDescription": "Codex 對話透過私人 Discord 頻道和別的 AI 互相交辦、叫醒",
                              "developerName": AUTHOR["name"], "category": "Productivity"}})
    return version


def write_marketplaces(top, version):
    dump(top / ".claude-plugin" / "marketplace.json", {
        "name": MARKET, "owner": AUTHOR, "description": "Discord AI 討論室：幾台電腦上的 Claude 和 Codex 對話透過私人 Discord 頻道互相交辦和叫醒。",
        "plugins": [{"name": NAME, "source": "./plugins/claude", "description": DESCRIPTION["claude"],
                     "version": version}]})
    dump(top / ".agents" / "plugins" / "marketplace.json", {
        "name": MARKET, "interface": {"displayName": "AI 討論室"},
        "plugins": [{"name": NAME, "source": {"source": "local", "path": "./plugins/codex"},
                     "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                     "category": "Productivity"}]})


def ledger(path=None):
    """{build, content, removal} of tools/builds.json; build 0, no content and no removal entry when
    there is none yet. removal: {level, code}, the REMOVAL recorded and the fingerprint of its code."""
    try:
        data = json.loads(Path(path or LEDGER).read_text("utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    removal = data.get("removal") if isinstance(data.get("removal"), dict) else {}
    removal = {"level": int(removal.get("level") or 0), "code": str(removal.get("code") or "")} if removal else {}
    return {"build": int(data.get("build") or 0), "content": str(data.get("content") or ""), "removal": removal}


def _canon(node):
    """One node of Python's syntax tree as text, the same on every Python that reads it: no comments,
    no docstrings, no layout; fields left empty are left out (newer Pythons add some, empty)."""
    if isinstance(node, list):
        return "[" + ",".join(_canon(n) for n in node) + "]"
    if not isinstance(node, ast.AST):
        return repr(node)
    parts = [type(node).__name__]
    for name in node._fields:
        value = getattr(node, name, None)
        if name == "body" and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and value \
                and isinstance(value[0], ast.Expr) and isinstance(getattr(value[0], "value", None), ast.Constant) \
                and isinstance(value[0].value.value, str):
            value = value[1:]  # its docstring
        if value is None or (isinstance(value, list) and not value):
            continue
        parts.append(f"{name}={_canon(value)}")
    return "(" + " ".join(parts) + ")"


def top_level(tree):
    """{name: [nodes]}: the top-level functions, classes and assignments of a module's syntax tree."""
    found = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names = [node.name]
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [n.id for target in targets for n in ast.walk(target) if isinstance(n, ast.Name)]
        else:
            names = []
        for name in names:
            found.setdefault(name, []).append(node)
    return found


def removal_names(text, defs=None):
    """Every top-level name of plugin_life.py's `text` a removal reaches (THE FINGERPRINT FOLLOWS THE
    CALLS): REMOVAL_CODE, and each name a reached one names, called or not. Raises ValueError when
    one of REMOVAL_CODE is not there (renamed: the list follows it)."""
    defs = top_level(ast.parse(text)) if defs is None else defs
    missing = [n for n in REMOVAL_CODE if n not in defs]
    if missing:
        raise ValueError("plugin_life.py 裡找不到 " + "、".join(missing) + "（改了名字就改 REMOVAL_CODE）")
    reached, todo = set(), list(REMOVAL_CODE)
    while todo:
        name = todo.pop()
        if name in reached or name not in defs:
            continue  # a builtin, an import or a name of an inner scope: not plugin_life.py's own
        reached.add(name)
        todo += [n.id for node in defs[name] for n in ast.walk(node) if isinstance(n, ast.Name)]
    return reached


def removal_code(text):
    """The fingerprint of what a removal does and decides in plugin_life.py's `text`: the code of
    every name it reaches (removal_names). Raises ValueError as removal_names does."""
    defs = top_level(ast.parse(text))
    h = hashlib.sha256()
    for name in sorted(removal_names(text, defs)):
        h.update(f"{name}\0{''.join(_canon(node) for node in defs[name])}\n".encode("utf-8"))
    return h.hexdigest()


def removal_now(text=None):
    """{level, code} of plugin_life.py (`text`, else the repository's): its REMOVAL and removal_code."""
    text = LIFE.read_text("utf-8") if text is None else text
    found = REMOVAL_LINE.search(text)
    return {"level": int(found.group(1)) if found else 0, "code": removal_code(text)}


def removal_problem(was, now):
    """Why the ledger's removal entry `was` may not become `now`; "" when it may (or there is none yet).
    The rule: the removal's code or field table changed, so REMOVAL goes up; it never goes down."""
    if not (was or {}).get("code"):
        return ""
    if now["level"] < was["level"]:
        return f"plugin/plugin_life.py 的 REMOVAL 從 {was['level']} 降成 {now['level']}：它只能往上加"
    if now["level"] == was["level"] and now["code"] != was["code"]:
        return (f"移除的程式或欄位表（REMOVAL_CODE）變了，plugin/plugin_life.py 的 REMOVAL 還是 {now['level']}："
                f"請加到 {now['level'] + 1}，再跑 python tools/build_plugins.py")
    return ""


def tree_hash(folder):
    """One sha256 over every file under a folder (its path and its bytes), in a fixed order."""
    h = hashlib.sha256()
    for f in sorted(p for p in Path(folder).rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        h.update(f.relative_to(folder).as_posix().encode("utf-8") + b"\0")
        h.update(hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def content_hash():
    """What a build number is given to: both plugins and the marketplace files, built with build 0."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        version = build(tmp / "plugins", build_no=0)
        write_marketplaces(tmp, version)
        return tree_hash(tmp)


def next_build():
    """The ledger after this build: the same number while the content is the same, else one more; the
    removal entry as plugin_life.py has it now (main checks removal_problem first)."""
    now, last = content_hash(), ledger()
    removal = removal_now()
    if now == last["content"]:
        return dict(last, removal=removal)
    return {"build": last["build"] + 1, "content": now, "removal": removal}


def ledger_problems():
    """Why the ledger (or CORE_BUILD in core/ai_room.py) does not match what is built; [] when it does."""
    last, out = ledger(), []
    if content_hash() != last["content"]:
        out.append("tools/builds.json（內容變了，建置號還沒加：請跑 python tools/build_plugins.py）")
    if core_build_of((REPO / "core" / "ai_room.py").read_text("utf-8")) != last["build"]:
        out.append(f"core/ai_room.py 的 CORE_BUILD 不是帳上的 {last['build']}")
    try:
        removal = removal_now()
    except ValueError as exc:
        out.append(f"tools/build_plugins.py 的 REMOVAL_CODE（{exc}）")
    else:
        if removal != last["removal"]:
            out.append("tools/builds.json 的 removal（" + (removal_problem(last["removal"], removal) or
                       "這一版的 REMOVAL 和它的程式指紋還沒記下：請跑 python tools/build_plugins.py") + "）")
    return out


def differences(a, b, rel=""):
    """Paths (relative) that differ between two folders."""
    out = []
    cmp = filecmp.dircmp(a, b, ignore=["__pycache__"])
    out += [f"{rel}{n}（只在產生的）" for n in cmp.left_only]
    out += [f"{rel}{n}（只在 plugins/）" for n in cmp.right_only]
    for n in cmp.common_files:
        if (Path(a) / n).read_bytes() != (Path(b) / n).read_bytes():
            out.append(f"{rel}{n}")
    for d in cmp.common_dirs:
        out += differences(Path(a) / d, Path(b) / d, f"{rel}{d}/")
    return out


def check():
    missing = missing_sources()
    if missing:  # nothing can be built to compare with
        return missing
    problems = ledger_problems()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        version = build(tmp / "plugins")
        write_marketplaces(tmp, version)
        diff = differences(tmp / "plugins", REPO / "plugins", "plugins/")
        for rel in (".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json"):
            if not (REPO / rel).is_file() or (REPO / rel).read_bytes() != (tmp / rel).read_bytes():
                diff.append(rel)
    return problems + diff


class HalfSwapped(OSError):
    """A swap stopped part-way, and some part could not be moved back: plugins/ is neither the old nor the new."""


def swap_in(made, live, sides=("claude", "codex")):
    """The parts a build wrote under made/<side> (PARTS) put in place of those under live/<side>: all
    of them, or none. Every new part is first copied beside its place (<part>.new), while nothing
    live is touched. Then each old part is moved aside (<part>.old) and the new one moved in, by
    renaming only: Windows refuses to rename a folder while a program has a file open in it, so a
    part in use stops the swap before anything is deleted. A failure moves back what was moved,
    removes the copies and is raised (OSError): the plugins are as they were, the hand-written files
    in them (KEPT) too; should a part not move back either, HalfSwapped (an OSError) names it. The
    old parts are deleted only once every new one is in; those that could not be deleted are
    returned ([] when all went). A <part>.old that a run killed between its two renames left as the
    only copy is moved back first."""
    def gone(path):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif path.exists() or path.is_symlink():
            path.unlink()

    plan, moved = [], []
    try:
        for side in sides:
            for part in PARTS:
                dest, built = live / side / part, made / side / part
                new, old = dest.with_name(part + ".new"), dest.with_name(part + ".old")
                if old.exists() and not dest.exists():
                    old.rename(dest)
                plan.append((dest, new, old))
                gone(new)
                gone(old)
                if built.is_dir():
                    shutil.copytree(built, new)
                elif built.exists():
                    new.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(built, new)
        for dest, new, old in plan:
            if dest.exists():
                dest.rename(old)
                moved.append((old, dest))
            if new.exists():
                new.rename(dest)
                moved.append((dest, new))
    except OSError as exc:
        stuck = []
        for now, was in reversed(moved):
            try:
                now.rename(was)
            except OSError:
                stuck.append(str(now))
        for _, new, _ in plan:
            try:
                gone(new)
            except OSError:
                pass
        if stuck:
            raise HalfSwapped(f"{type(exc).__name__}: {exc}; not moved back: {', '.join(stuck)}") from exc
        raise
    left = []
    for _, _, old in plan:
        try:
            gone(old)
        except OSError:
            left.append(old)
    return left


def release_problem(ref="origin/main", repo=REPO):
    """Why what is here cannot be published over `ref` (what is public now; fetch it first), or "".
    An app updates an installed plugin by its version alone: 2.1.1 build 113 was published over 2.1.1
    build 108, and `claude plugin update` called the old one the latest. So other plugins/ need a higher
    VERSION. What cannot be looked up is said and counts as a problem, never as fine."""
    def git(*args):
        ran = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=60)
        if ran.returncode:
            raise ValueError(ran.stderr.decode("utf-8", "replace").strip()[-200:])
        return ran.stdout.decode("utf-8", "replace").strip()

    try:
        if git("status", "--porcelain", "--", "VERSION", "plugins"):
            return "VERSION 或 plugins/ 還有沒提交的改動，先提交再查。"
        if git("rev-parse", "HEAD:plugins") == git("rev-parse", f"{ref}:plugins"):
            return ""
        here, there = git("show", "HEAD:VERSION"), git("show", f"{ref}:VERSION")
        if tuple(map(int, here.split("."))) > tuple(map(int, there.split("."))):
            return ""
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return f"查不到 {ref} 的版本，不能當成可以發布：{exc}"
    return (f"外掛內容跟 {ref} 不同，版本號卻沒有變大（這裡 {here}，那裡 {there}）。"
            "已經裝了那一版的電腦會更新不到，先提高 VERSION 和 CORE_VERSION。")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--release", nargs="?", const="origin/main", metavar="REF",
                    help="before publishing: --check, and other plugins/ than REF's need a higher VERSION")
    a = ap.parse_args(argv)
    if a.release is not None and not a.release.strip():
        print("--release 後面的名稱是空的：寫公開的那一版（例如 origin/main），或整個不寫。什麼都沒做。")
        return 1
    if a.check or a.release is not None:  # what goes out is plugins/: first that it is what the sources give
        diff = check()
        if diff:
            print("plugins/ 跟原始檔產生的不一樣，請跑 python tools/build_plugins.py：")
            for d in diff:
                print("  " + d)
            return 1
        print("plugins/ 跟原始檔一致。")
        if a.release is None:
            return 0
        why = release_problem(a.release)
        print("不能發布：" + why if why else "版本號可以發布。")
        return 1 if why else 0
    try:  # before anything is written: a changed removal goes out only under a higher REMOVAL
        why = removal_problem(ledger()["removal"], removal_now())
    except ValueError as exc:
        why = str(exc)
    why = why or "；".join(missing_sources())  # nor a plugin with a source missing
    if why:
        print("沒有建置：" + why)
        return 1
    given = next_build()
    # Build aside (the number goes into the copy being built: neither the ledger nor CORE_BUILD has to
    # be written for it), then swap the generated parts in, all or none. Only once they are in are the
    # ledger and CORE_BUILD written: a swap that fails leaves the number, the core and plugins/ as they were.
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        version = build(tmp, build_no=given["build"])
        try:
            left = swap_in(tmp, REPO / "plugins")
        except HalfSwapped as exc:
            print(f"換到一半停住，有的沒能放回去，plugins/ 現在新舊混在一起；建置號和 CORE_BUILD 照舊（{exc}）。"
                  "關掉正在用 plugins/ 裡檔案的程式，再跑一次就會整個重換。")
            return 1
        except OSError as exc:
            print(f"沒有換上去，plugins/、建置號和 CORE_BUILD 都照舊（{type(exc).__name__}: {exc}）。"
                  "關掉正在用 plugins/ 裡檔案的程式，再跑一次。")
            return 1
    if given != ledger():
        dump(LEDGER, given)
    core = REPO / "core" / "ai_room.py"
    text = core.read_bytes().decode("utf-8")
    if core_build_of(text) != given["build"]:
        core.write_bytes(patched_core(text, core_build=given["build"]).encode("utf-8"))
    write_marketplaces(REPO, version)
    if left:
        print("新的都換上去了，換下來的舊資料夾沒刪掉，請手動刪除：" + "、".join(str(p) for p in left))
        return 1
    print(f"兩個外掛都寫好了（{version}，建置 {given['build']}）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
