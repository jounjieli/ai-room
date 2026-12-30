"""Windows management window backend. Talks only to this account's two local plugin managers.
No token traffic or command strings cross the UI boundary."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "core"))
sys.path.insert(0, str(ROOT / "plugin"))
import plugin_life as life
import plugin_setup as wizard

ID = "discord-ai-room@ai-room"
DEFAULT = dict(per_30min=40, day_warn=300, day_pause=600)
CONFIG = life.ROOM / "config.json"


def home(side):
    var = "CODEX_HOME" if side == "codex" else "CLAUDE_CONFIG_DIR"
    return Path(os.environ.get(var) or Path.home() / ("." + side))


def installed(side):
    base = home(side) / "plugins"
    cache = base / "cache" / "ai-room" / "discord-ai-room"
    if side == "claude":
        rec = life.read_json(base / "installed_plugins.json", {})
        entries = rec.get("plugins", {}).get(ID, [])
        for ent in entries:
            if ent.get("scope") == "user" and ent.get("installPath"):
                return Path(ent["installPath"])
        return None
    if not cache.is_dir():
        return None
    versions = [p for p in cache.iterdir() if (p / "lib/bundle.json").is_file()
                and all(t.isdigit() for t in p.name.split("."))]
    return max(versions, key=lambda p: tuple(map(int, p.name.split("."))), default=None)


def bundle(folder):
    return life.read_json(folder / "lib/bundle.json", {}) if folder else {}


def read_config():
    raw = CONFIG.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict) or not isinstance(data.get("limits", {}), dict):
        raise ValueError("設定檔格式有誤，未覆寫。")
    return data, hashlib.sha256(raw).hexdigest()


def configured(data):
    if not data.get("main") or not data.get("guild"):
        return False
    if isinstance(data.get("sides"), dict):
        return True
    # The setup wizard stores per-client entries separately. Never merge them into config.json.
    extra = life.read_json(life.ROOM / "sides.json", {})
    sides = extra.get("sides") if isinstance(extra, dict) else None
    return isinstance(sides, dict) and any(isinstance(sides.get(key), dict) and sides[key].get("bot_id")
                                          for key in ("codex", "claude"))


def save(mode, values, revision):
    if mode not in ("notify", "auto") or len(values) != 3:
        raise ValueError("請選擇模式並填妥三個門檻。")
    if any(type(i) is not int or not 1 <= i <= 999999 for i in values) or values[1] >= values[2]:
        raise ValueError("門檻須為 1 到 999999 的整數，24 小時第一次提醒須低於第二次。")
    if not CONFIG.is_file() or CONFIG.is_symlink():
        raise ValueError("請先完成討論室設定。")
    with life.install_lock(8), life.FileLock("room-setup.lock", 5, "正在設定，請稍後重試。"):
        data, digest = read_config()
        if not configured(data):
            raise ValueError("請先完成討論室設定。")
        if digest != revision:
            raise ValueError("設定已由其他視窗更新，請重新整理後再儲存。")
        data.setdefault("limits", {}).update(dict(zip(DEFAULT, values)), mode=mode)
        if hashlib.sha256(CONFIG.read_bytes()).hexdigest() != digest:
            raise ValueError("設定剛有變動，請重新整理後再儲存。")
        life.write_json(CONFIG, data)
        if read_config()[0] != data:
            raise RuntimeError("請重新整理並確認這次設定。")


def registry_warning(report):
    """Read only the error summary from the collector. A failed read need not mean bad data."""
    if report.get("skipped") != "registry":
        return ""
    help_text = "請把這個畫面截圖給負責討論室的對話協助修復，先不要刪除 registry.json。"
    wrong = report.get("wrong")
    if not isinstance(wrong, list):
        return "讀不到共用名冊。重新整理後若仍停收，" + help_text
    if not wrong:
        return "共用名冊格式有誤。" + help_text
    labels = []
    for item in wrong[:5]:
        name = "".join(ch for ch in item[:40] if ch.isprintable()).strip() if isinstance(item, str) else ""
        labels.append(name or "未填名牌")
    return "共用名冊中「" + "」、「".join(labels) + "」的登記資料有誤。" + help_text


def setup_finished(side):
    """Use the wizard's per-platform marks, including its pre-wizard migration rule.

    Merely beginning setup writes plugins.json, and the other platform may have
    created the shared room. Neither fact alone enables a collector update.
    """
    try:
        if not CONFIG.is_file():
            return False
        config = read_config()[0]
        if not config.get("guild") or not config.get("main"):
            return False
        record = life.mine_of(life.record(), side)
        if not record or not life.side_bot(side):
            return False
        progress = wizard.progress_now(side)
        progress = wizard.own_room(progress, progress.get("guild"))
        return wizard.status_from(side, progress, record) is None
    except Exception:
        # A failed read must not suggest resetting the current bot or keys.
        return False


def install_message(side, unchanged=False):
    platform = "Codex" if side == "codex" else "Claude"
    checked = "外掛與安裝包一致。" if unchanged else "外掛已安裝並核對。"
    reload = ("請重開 Codex，到「設定 → 掛勾」核對信任。" if side == "codex"
              else "請在 Claude Code 輸入 /reload-plugins 並核對掛勾。")
    if setup_finished(side):
        next_step = "若要切換收件版本，到「更新與移除」按「啟用新版收件」。"
    else:
        next_step = "回「安裝與設定」按「讀取設定進度」，依右欄提示繼續。"
    return platform + " " + checked + reload + next_step


def state(side, sessions):
    p = installed(side)
    b = bundle(p)
    note = life.read_json(life.STATE / ("receiver-" + side + ".json"), {})
    poll = life.read_json(life.STATE / ("poller-" + side + ".json"), {})
    ctl = life.read_json(life.STATE / ("control-" + side + ".json"), {})
    last = poll.get("round") or {}
    pid = note.get("pid")
    version = note.get("core") or {}
    alive = bool(pid and pid == poll.get("pid") and life.lock_in_use("receiver-" + side + ".lock"))
    ts = last.get("t") or 0
    whole = poll.get("whole") or {}
    presence = life.app_presence(side, home(side))
    current = bool(alive and note.get("started") and ts >= note["started"] and 0 <= time.time() - ts < 240
                   and not poll.get("released") and not last.get("released"))
    live = bool(current and whole.get("began") == note["started"]
                and whole.get("t") == ts and last.get("read")
                and not any(last.get(key) for key in ("held", "failed", "skipped")))
    warning = registry_warning(last) if current else ""
    enabled = bool(b and presence == "installed")
    current_package = enabled and same_package(ROOT / "plugins" / side, p)
    return dict(installed=enabled, presence=presence, matches=current_package,
                can_activate=current_package and setup_finished(side),
                version=b.get("version"), build=b.get("build"),
                sessions=(None if sessions is None or warning else
                          sum(s.get("side") == side for s in sessions if isinstance(s, dict))),
                registry_warning=warning,
                manual=bool(ctl.get("stop")), paused=len(ctl.get("paused") or {}),
                receiving=live, active=version.get("build") if alive else None,
                effective=bool(live and presence == "installed" and version.get("build", 0) >= 108),
                failed=len(last.get("failed") or []),
                last=datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S") if ts else "")


def overview():
    path = life.ROOM / "registry.json"
    data = life.read_json(path, {}) if path.exists() else {"sessions": []}
    sessions = data.get("sessions")
    if not isinstance(sessions, list) or not all(isinstance(s, dict) for s in sessions):
        sessions = None
    cfg, revision = read_config() if CONFIG.exists() else ({}, "")
    lim = {**DEFAULT, **cfg.get("limits", {})}
    return dict(ready=configured(cfg), revision=revision,
                mode="notify" if lim.get("mode") == "notify" else "auto",
                thresholds=[lim[k] for k in DEFAULT],
                package=bundle(ROOT / "plugins/codex").get("build"),
                **{s: state(s, sessions) for s in life.SIDES})


def same_package(source, target):
    return bool(target and source.is_dir() and all(
        (target / f.relative_to(source)).is_file() and (target / f.relative_to(source)).read_bytes() == f.read_bytes()
        for f in source.rglob("*") if f.is_file() and "__pycache__" not in f.parts))


def install(side):
    """Use the official CLI, then check the selected cache. Never approve a hook."""
    source = ROOT / "plugins" / side
    target = bundle(source)
    existing = installed(side)
    before = bundle(existing)
    if not target.get("build") or target.get("side") != side:
        raise ValueError("找不到完整安裝包。")
    if before.get("build", 0) > target["build"]:
        raise ValueError("已安裝的版本較新，請改用新版管理工具。")
    where = home(side)
    presence = life.app_presence(side, where)
    if presence == "disabled":
        raise ValueError("外掛已停用，請先在應用程式開啟外掛。")
    if presence == "installed" and same_package(source, existing):
        return install_message(side, unchanged=True)
    exe, detail = life.app_cli(side, where, (ID,) if before and presence == "installed" else ())
    if not exe and side == "codex" and not before:
        exe = next((path for path in life.codex_desktop()
                    if life._app_run(path, side, where, ["plugin", "--help"], 60)[0] == 0), None)
    if not exe:
        raise ValueError("找不到可用的 " + side + " 命令列，請先安裝該程式。")
    def call(*args):
        return life._app_run(exe, side, where, ["plugin", *args], 180)[0] == 0
    if not before or presence == "absent":
        call("marketplace", "add", str(ROOT))
    if side == "claude":
        sources = life.read_json(where / "plugins" / "known_marketplaces.json", {})
        origin = (sources.get("ai-room") or {}).get("source") or {}
        if origin.get("source") in ("github", "git") and not call("marketplace", "update", "ai-room"):
            raise ValueError("Claude 無法更新 ai-room 市集，尚未執行外掛更新。請核對市集連線。")
        ok = call("update" if before and presence != "absent" else "install", ID, "--scope", "user")
    else:
        ok = call("add", ID)
    if not ok or life.app_presence(side, where) != "installed":
        raise ValueError("應用程式未確認安裝成功。請檢查外掛啟用狀態及 ai-room 市集來源。")
    if not same_package(source, installed(side)):
        raise ValueError("沒有讀回相同版本。請核對 ai-room 市集來源與此安裝包，然後重新整理。")
    return install_message(side)


def activate(side):
    """Refresh an existing collector without changing the bot, its manager, or startup policy."""
    target = installed(side)
    if life.app_presence(side, home(side)) != "installed":
        raise ValueError("無法確認外掛已啟用。請先在應用程式檢查外掛。")
    if not same_package(ROOT / "plugins" / side, target):
        raise ValueError("請先安裝與此管理工具相同版本的外掛。")
    if not setup_finished(side):
        raise ValueError("尚未確認這一邊已完成設定。請到「安裝與設定」按「讀取設定進度」，依提示繼續。")
    sys.path.insert(0, str(target / "lib"))
    # Import the installed copy, not the standalone manager's source copy.
    sys.modules.pop("plugin_life", None)
    sys.modules.pop("plugin_setup", None)
    import plugin_setup as setup
    pl = setup.pl
    if not pl.PLUGIN.samefile(target) or not pl.ROOM.samefile(life.ROOM):
        raise ValueError("外掛位置與共用設定不一致。")
    manager = pl.helper_side() == side
    program = "ai_room_codex.py" if side == "codex" else "ai_room.py"
    ok, reason = pl.ensure(side, with_manager=manager, program=program)
    if not ok:
        raise ValueError("無法同步已安裝的外掛，請檢查應用程式設定。")
    argv = setup.collector_argv(side, manager)
    if not argv or not argv[0]:
        raise ValueError("請先完成 Python 與啟動設定。")
    with setup.own_lock("start-" + side + ".lock", 30, "另一個視窗正在啟動收件。"):
        lock = "receiver-" + side + ".lock"
        if setup.collector_old(side):
            setup.stop_old_collector(side)
            end = time.monotonic() + 110
            while setup.lock_held(lock) and setup.collector_old(side) and time.monotonic() < end:
                time.sleep(1)
        if not setup.lock_held(lock):
            result = setup.start_resident(side, "program", argv, "start")
            if result.get("why"):
                raise ValueError("未啟動收件，請至設定面板檢查啟動狀態。")
    end = time.monotonic() + 100
    while time.monotonic() < end:
        report = state(side, [])
        if report["effective"] and report["active"] >= bundle(target)["build"] and not setup.collector_old(side):
            return "新版收件程式已完成輪詢。"
        time.sleep(1)
    raise ValueError("尚未確認新版收件程式完成輪詢，請重新整理。")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["status", "save", "install", "activate"])
    p.add_argument("--side", choices=life.SIDES)
    p.add_argument("--mode", choices=["auto", "notify"])
    p.add_argument("--values", nargs=3, type=int)
    p.add_argument("--revision")
    a = p.parse_args()
    try:
        message = ""
        if a.action == "save":
            save(a.mode, a.values or [], a.revision)
            message = "已儲存，兩邊的新版收件程式在下一輪套用。"
        if a.action in ("install", "activate"):
            if not a.side:
                raise ValueError("請選擇對象。")
            message = (install if a.action == "install" else activate)(a.side)
        out = dict(ok=True, message=message, **overview())
    except (ValueError, TimeoutError) as e:
        out = dict(ok=False, message=str(e)[:190])
    except Exception as e:
        out = dict(ok=False, message="未能完成操作，請重新整理。(" + type(e).__name__ + ")")
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
