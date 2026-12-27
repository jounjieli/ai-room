// Codex 設定面板的伺服器（codex/panel/server.mjs）接上「真的」設定程式（plugin/plugin_setup.py）的測試。
// drive.mjs 和 host.mjs 用的是替身，替身的回答是照著合約寫的；這一支看的是：伺服器讀的每個欄位，真的設定程式是不是就是那樣寫的。
//   node tests/codex_panel/real.mjs [--python=<python.exe 的路徑>] [--keep]
// 要這台有一個 Python 3（3.9 以上，python.org 的那一種）：--python=、環境變數 DCROOM_REAL_PYTHON，或 PATH 上的 python、py。
// 找不到就明說「沒有測」，算沒過（不會當成通過）。
//
// 全程不連網，不碰真的 ~/.ai-room、~/.codex、工作排程器、「啟動」資料夾和 Codex App：
//   - 家目錄、討論室（AI_ROOM_HOME）、APPDATA、LOCALAPPDATA、TEMP 都指到一個臨時資料夾；Codex 的設定資料夾（CODEX_HOME）由伺服器
//     從外掛的位置推出來，所以外掛放在 <臨時>/codexhome/plugins/cache/<來源>/discord-ai-room/<版本>。
//   - 外掛是在臨時資料夾裡的一份原始檔副本上建出來的（跟 tools/build_plugins.py 的 build() 同一支），不動這個版本庫。
//   - 討論室的 Python 是這台 Python 的啟動器（venv 的 python.exe 和 pyvenv.cfg），放在 <討論室>/python/<tag>/；
//     旁邊放一份守門程式（sitecustomize.py，Python 一啟動就載入）：設定程式只准啟動討論室自己的 Python，
//     只准在臨時資料夾裡寫檔，不准連網、不准寫登錄檔、不准讀真的 ~/.ai-room 和 ~/.codex；每一件都記下來，最後核對。
//     所以真的設定程式去找 Codex（PowerShell、codex.exe）會被擋下，它就回「問不到 Codex」：掛勾那一段測的正是這個情況。
//
// 第二段（B）證明「登記」那一行不會從專案資料夾載入程式：伺服器照平常組出那一行（工作資料夾是專案資料夾），
// 由替身原封不動交給真的 Python 去跑真的 ai_room_codex.py；專案資料夾裡事先放了跟它會匯入的模組同名的檔案（json.py 等），
// 環境變數還故意帶 PYTHONPATH=.。那些檔案只要被載入就會留下記號。
import { spawn, spawnSync } from 'node:child_process'
import { copyFileSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { homedir, tmpdir } from 'node:os'
import { basename, delimiter, dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url)), repo = dirname(dirname(here)), src = join(repo, 'codex', 'panel')
const arg = name => (process.argv.find(a => a.startsWith(`--${name}=`)) ?? '').split('=').slice(1).join('=') || null
const KEEP = process.argv.includes('--keep')
const sleep = ms => new Promise(r => setTimeout(r, ms))
const T = n => `${String(n).padStart(8, '0')}-aaaa-4aaa-8aaa-${String(n).padStart(12, '0')}` // 對話代號要長得像真的
const A = T(1)
const isObj = v => v !== null && typeof v === 'object' && !Array.isArray(v)

let pass = 0, failN = 0
function check(name, ok, detail = '') {
  ok ? pass++ : failN++
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok || detail === '' ? '' : `  → ${typeof detail === 'string' ? detail : JSON.stringify(detail)}`.slice(0, 1800)}`)
}
const finish = code => { console.log(`\n${pass} 過，${failN} 沒過`); process.exit(code ?? (failN ? 1 : 0)) }

// ── 找一個真的 Python ──
function findPython() {
  const tried = []
  for (const [exe, ...pre] of [[arg('python')], [process.env.DCROOM_REAL_PYTHON], ['python'], ['py', '-3']].filter(c => c[0])) {
    const r = spawnSync(exe, [...pre, '-I', '-c', 'import sys;print("%d.%d.%d"%sys.version_info[:3]);print(sys.executable)'], { encoding: 'utf8', windowsHide: true, timeout: 30000 })
    const [version, path] = String(r.stdout ?? '').trim().split(/\r?\n/)
    const [major, minor] = String(version).split('.').map(Number)
    if (r.status === 0 && path && major === 3 && minor >= 9) return { exe: path, version }
    tried.push(`${exe}：${r.error?.message ?? (String(r.stderr || r.stdout || '').trim() || `結束碼 ${r.status}`).slice(0, 200)}`)
  }
  return { exe: null, tried }
}
const real = findPython()
if (!real.exe) {
  check('沒有測：這台找不到 Python 3（3.9 以上）。用 --python=<python.exe 的路徑> 或環境變數 DCROOM_REAL_PYTHON 指定一個', false, real.tried)
  finish(1)
}

// ── 臨時資料夾 ──
const work = mkdtempSync(join(tmpdir(), 'dcroom-panel-real-'))
const home = join(work, 'home 使用者 #1'), room = join(home, '.ai-room'), codexHome = join(work, 'codexhome')
const proj = join(work, 'proj 專案 #1'), tripLog = join(work, 'tripwire.jsonl'), fakeDir = join(work, 'fake')
const APPDATA = join(home, 'AppData', 'Roaming'), LOCALAPPDATA = join(home, 'AppData', 'Local'), TEMP = join(LOCALAPPDATA, 'Temp')
for (const d of [home, proj, APPDATA, TEMP, fakeDir]) mkdirSync(d, { recursive: true })
const cleanup = () => { if (KEEP) console.log(`臨時資料夾留著：${work}`); else { try { rmSync(work, { recursive: true, force: true, maxRetries: 8, retryDelay: 300 }) } catch (e) { console.log(`臨時資料夾沒刪掉：${work}（${e.message}）`) } } }

// ── 守門程式：寫進 <討論室>/python/sitecustomize.py。只用 os 和 sys（這兩個在它之前就載入了，專案資料夾裡放同名的檔也換不掉）──
const TRIPWIRE = String.raw`# Written by tests/codex_panel/real.mjs. Loaded by the test's own Python before any script runs: nothing the
# real setup program starts, writes or connects to may leave the test's temp folder. Every decision is noted.
import os, sys

_WORK = os.environ.get("DCROOM_REAL_WORK") or ""
_LOG = os.environ.get("DCROOM_REAL_LOG") or ""
_OUT = [p for p in (os.environ.get("DCROOM_REAL_KEEP_OUT") or "").split(os.pathsep) if p]
_busy = False


def _q(text):
    out = []
    for ch in str(text):
        o = ord(ch)
        if ch in '"\\':
            out.append("\\" + ch)
        elif 32 <= o < 127:
            out.append(ch)
        elif o < 0x10000:
            out.append("\\u%04x" % o)
        else:
            o -= 0x10000
            out.append("\\u%04x\\u%04x" % (0xD800 + (o >> 10), 0xDC00 + (o & 0x3FF)))
    return '"' + "".join(out) + '"'


def _note(kind, what, ok, **more):
    if not _LOG:
        return
    extra = "".join(",%s:%s" % (_q(k), _q(v)) for k, v in more.items())
    line = '{"kind":%s,"what":%s,"ok":%s,"pid":%d,"script":%s%s}\n' % (
        _q(kind), _q(str(what)[:400]), "true" if ok else "false", os.getpid(), _q(os.path.basename(sys.argv[0]) if sys.argv else ""), extra)
    fd = os.open(_LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)


def _real(path):
    try:
        return os.path.normcase(os.path.realpath(os.fsdecode(path)))
    except Exception:
        return ""


def _under(path, top):
    p, t = _real(path), _real(top)
    return bool(p and t) and (p == t or p.startswith(t.rstrip("\\/") + os.sep))


def _device(path):
    name = os.path.basename(os.fsdecode(path)).lower()
    return name in ("nul", "con", "conin$", "conout$") or _real(path).startswith("\\\\.\\")


def _first(command):
    text = command if isinstance(command, str) else " ".join(str(x) for x in (command or []))
    text = text.strip()
    if text.startswith('"'):
        return text[1:].split('"', 1)[0]
    return text.split(None, 1)[0] if text else ""


_CHANGES = {"os.mkdir": (0,), "os.rmdir": (0,), "os.remove": (0,), "os.rename": (0, 1), "os.truncate": (0,), "os.chmod": (0,),
            "os.link": (0, 1), "os.symlink": (1,), "os.utime": (0,), "shutil.copyfile": (1,), "shutil.copymode": (1,),
            "shutil.copystat": (1,), "shutil.copytree": (1,), "shutil.move": (0, 1), "shutil.rmtree": (0,)}
_LAUNCH = ("os.system", "os.startfile", "os.startfile/2", "os.spawn", "os.exec", "os.posix_spawn")
_NET = ("socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr", "socket.sendto")
_REGISTRY = ("winreg.CreateKey", "winreg.SetValue", "winreg.DeleteKey", "winreg.DeleteValue")


def _check(event, args):
    if event == "subprocess.Popen":
        exe = args[0] or _first(args[1])
        ok = os.path.basename(str(exe)).lower() in ("python.exe", "pythonw.exe") and _under(exe, _WORK)
        line = args[1] if isinstance(args[1], str) else " ".join(str(x) for x in (args[1] or []))
        _note("launch", line, ok, exe=os.path.basename(str(exe)).lower())
        if not ok:
            raise FileNotFoundError(2, "blocked by the test: " + os.path.basename(str(exe)))
    elif event in _LAUNCH:
        _note("launch", event + " " + str(args[0] if args else ""), False, exe=event)
        raise PermissionError(13, "blocked by the test: " + event)
    elif event in _NET:
        where = args[0] if event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr") else args[1]
        host = str(where[0] if isinstance(where, tuple) and where else where)
        local = host in ("127.0.0.1", "::1", "localhost")
        _note("network", event + " " + host, local)
        if not local:
            raise OSError(10013, "blocked by the test: network " + host)
    elif event == "open":
        path, mode, flags = args[0], args[1], args[2]
        if isinstance(path, int):
            return
        write = any(c in str(mode or "") for c in "wax+") or bool(
            int(flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC))
        if write and not _device(path) and not _under(path, _WORK):
            _note("write", path, False)
            raise PermissionError(13, "blocked by the test: a write outside the test folder", str(path))
        if any(_under(path, top) for top in _OUT):
            _note("read", path, False)
            raise PermissionError(13, "blocked by the test: a real folder", str(path))
    elif event in _CHANGES:
        for i in _CHANGES[event]:
            path = args[i] if i < len(args) else None
            if path is None or isinstance(path, int):
                continue
            if not _under(path, _WORK):
                _note("write", event + " " + str(path), False)
                raise PermissionError(13, "blocked by the test: a change outside the test folder", str(path))
    elif event in ("os.listdir", "os.scandir"):
        path = args[0] if args and args[0] is not None else "."
        if not isinstance(path, int) and any(_under(path, top) for top in _OUT):
            _note("read", event + " " + str(path), False)
            raise PermissionError(13, "blocked by the test: a real folder", str(path))
    elif event in _REGISTRY:
        _note("registry", event + " " + str(args[1] if len(args) > 1 else ""), False)
        raise PermissionError(13, "blocked by the test: " + event)


def _hook(event, args):
    global _busy
    if _busy:
        return
    _busy = True
    try:
        _check(event, args)
    finally:
        _busy = False


if _WORK:
    _note("start", " ".join(sys.argv[1:8]), True, cwd=os.getcwd(), isolated=sys.flags.isolated, no_bytecode=sys.flags.dont_write_bytecode,
          front=os.environ.get("AI_ROOM_SETUP_FRONT") or "", thread="yes" if os.environ.get("CODEX_THREAD_ID") else "no")
    sys.addaudithook(_hook)
`
const trips = () => { try { return readFileSync(tripLog, 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)) } catch { return [] } }

// ── 1. 在臨時資料夾裡的一份原始檔副本上建出 Codex 外掛（不動這個版本庫）──
const copy = join(work, 'repo'), built = join(work, 'built')
const skip = p => !/[\\/](__pycache__|\.git|node_modules)([\\/]|$)/.test(p)
for (const part of ['core', 'codex', 'manager', 'plugin', 'tools', join('plugins', 'codex'), 'VERSION']) cpSync(join(repo, part), join(copy, part), { recursive: true, filter: skip })
const BUILD = 'import sys\nfrom pathlib import Path\nsys.dont_write_bytecode = True\nsys.path.insert(0, sys.argv[1])\nimport build_plugins\nprint(build_plugins.build(Path(sys.argv[2]), sides=("codex",)))\n'
const b = spawnSync(real.exe, ['-I', '-B', '-c', BUILD, join(copy, 'tools'), built], { encoding: 'utf8', windowsHide: true, timeout: 120000, cwd: work })
if (b.status !== 0) {
  check('沒有測：在臨時資料夾裡建不出外掛', false, String(b.stderr || b.stdout || b.error?.message).slice(-1500))
  cleanup(); finish(1)
}
const version = JSON.parse(readFileSync(join(built, 'codex', '.codex-plugin', 'plugin.json'), 'utf8')).version
const plugin = join(codexHome, 'plugins', 'cache', 'test-market', 'discord-ai-room', version), lib = join(plugin, 'lib')
mkdirSync(dirname(plugin), { recursive: true }); cpSync(join(built, 'codex'), plugin, { recursive: true })
check('建出來的外掛裡，面板的伺服器和頁面跟版本庫的原始檔一模一樣（測的就是這兩個檔）', ['server.mjs', 'page.html', 'launch.cmd'].every(f => readFileSync(join(plugin, 'panel', f)).equals(readFileSync(join(src, f)))))
check('建出來的外掛裡，設定程式跟版本庫的 plugin/plugin_setup.py 一模一樣（測的是真的那一支）', readFileSync(join(lib, 'plugin_setup.py')).equals(readFileSync(join(repo, 'plugin', 'plugin_setup.py'))))

// ── 2. 討論室的 Python：這台 Python 的啟動器。外掛記的 Python 版本改成這台的（只改這一個數字），設定程式才認它是討論室的那一份 ──
const venv = join(work, 'venv'), v = spawnSync(real.exe, ['-I', '-m', 'venv', '--without-pip', venv], { encoding: 'utf8', windowsHide: true, timeout: 120000 })
if (v.status !== 0 || !existsSync(join(venv, 'Scripts', 'python.exe'))) {
  check('沒有測：這個 Python 做不出啟動器（python -m venv 失敗）', false, String(v.stderr || v.stdout || v.error?.message).slice(-800))
  cleanup(); finish(1)
}
const pin = { ...JSON.parse(readFileSync(join(lib, 'python_pin.json'), 'utf8')), version: real.version }
writeFileSync(join(lib, 'python_pin.json'), JSON.stringify(pin))
const tag = `${real.version}-realpython01`
function makePython(inRoom) {
  const dir = join(inRoom, 'python', tag)
  mkdirSync(dir, { recursive: true })
  for (const f of ['python.exe', 'pythonw.exe']) copyFileSync(join(venv, 'Scripts', f), join(dir, f))
  copyFileSync(join(venv, 'pyvenv.cfg'), join(dir, 'pyvenv.cfg'))
  writeFileSync(join(dir, '.ai-room-python.json'), JSON.stringify({ ours: 'discord-ai-room', tag, version: pin.version, sha256: pin.sha256 }))
  writeFileSync(join(inRoom, 'python', 'sitecustomize.py'), TRIPWIRE)
  return join(dir, 'python.exe')
}
const py = makePython(room)

// ── 3. 伺服器的環境：真的家目錄和它底下的設定資料夾一律不給，守門程式另外擋 ──
const realHome = homedir()
const KEEP_OUT = [join(realHome, '.ai-room'), join(realHome, '.codex'), process.env.AI_ROOM_HOME, process.env.CODEX_HOME].filter(Boolean)
const strip = (env, ...names) => Object.fromEntries(Object.entries(env).filter(([k]) => !names.includes(k.toUpperCase()) && !/^PYTHON/i.test(k)))
const envFor = (more = {}) => ({
  ...strip(process.env, 'USERPROFILE', 'HOME', 'HOMEDRIVE', 'HOMEPATH', 'AI_ROOM_HOME', 'CODEX_HOME', 'CODEX_THREAD_ID', 'AI_ROOM_SETUP_FRONT', 'APPDATA', 'LOCALAPPDATA', 'TEMP', 'TMP', 'CLAUDE_CONFIG_DIR', 'DCROOM_PANEL_TEST'),
  USERPROFILE: home, AI_ROOM_HOME: room, APPDATA, LOCALAPPDATA, TEMP, TMP: TEMP,
  DCROOM_REAL_WORK: work, DCROOM_REAL_LOG: tripLog, DCROOM_REAL_KEEP_OUT: KEEP_OUT.join(delimiter), ...more,
})

class Server {
  constructor(env) {
    this.p = spawn(process.execPath, [join(plugin, 'panel', 'server.mjs'), '--node-from=path'], { stdio: ['pipe', 'pipe', 'pipe'], cwd: plugin, env, windowsHide: true })
    this.buf = ''; this.err = ''; this.wait = new Map(); this.id = 1
    this.p.stdout.on('data', d => {
      this.buf += d
      for (let i; (i = this.buf.indexOf('\n')) >= 0;) {
        const line = this.buf.slice(0, i); this.buf = this.buf.slice(i + 1)
        try { const m = JSON.parse(line); this.wait.get(m.id)?.(m); this.wait.delete(m.id) } catch {}
      }
    })
    this.p.stderr.on('data', d => { this.err += d })
    this.exited = new Promise(r => this.p.once('exit', code => r(code)))
    this.p.once('error', () => {})
  }
  rpc(method, params = {}) {
    const id = this.id++
    return new Promise((ok, no) => {
      const t = setTimeout(() => no(new Error(`timeout: ${method} ${JSON.stringify(params).slice(0, 200)} ${this.err}`)), 280000)
      this.wait.set(id, m => { clearTimeout(t); ok(m) })
      this.p.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n')
    })
  }
  async hello() { return (await this.rpc('initialize', { protocolVersion: '2025-06-18', clientInfo: { name: 'real', version: '0' }, capabilities: {} })).result }
  /** 像頁面那樣叫一個工具：對話代號和專案資料夾是 Codex 帶的（_meta），不是頁面填的。 */
  async call(name, args = {}, meta = {}, thread = A) {
    const m = await this.rpc('tools/call', { name, arguments: args, _meta: { threadId: thread, ...meta } })
    if (m.error) throw new Error(`${name}: ${m.error.message}`)
    return m.result.structuredContent
  }
  close() { this.p.stdin.end(); return this.exited }
}
const card = r => r?.screen?.card
const button = (r, name) => card(r)?.buttons?.find(x => x.name === name)
const rowOf = (c, label) => c?.rows?.find(([l]) => l === label)?.[1]
const sb = { 'codex/sandbox-state': { sandboxCwd: pathToFileURL(proj).href } } // Codex 給的專案資料夾
async function act(s, r, name, more = {}, meta = {}) {
  const plan = await s.call('dcroom_plan', { action: button(r, name).id, ...more }, meta)
  if (plan.refused) return { plan }
  let job = (await s.call('dcroom_do', { code: plan.code }, meta)).job
  for (let i = 0; i < 40 && job.state !== 'done'; i++) job = (await s.call('dcroom_job', { job: job.id }, meta)).job
  if (job.state === 'done') await s.call('dcroom_job', { job: job.id, ack: true }, meta)
  return { plan, job }
}
/** 不經過伺服器，用同一個 Python、同樣的參數和環境直接問真的設定程式：拿它的回答原文來對。 */
function ask(...args) {
  const r = spawnSync(py, ['-I', '-B', join(lib, 'plugin_setup.py'), ...args], { cwd: home, env: envFor({ AI_ROOM_SETUP_FRONT: 'panel' }), encoding: 'utf8', windowsHide: true, timeout: 240000 })
  try { return JSON.parse(String(r.stdout).trim().split(/\r?\n/).pop()) } catch { return { step: null, state: 'no-answer', say: '', facts: {}, action: null, raw: String(r.stderr || r.error?.message).slice(-600) } }
}

const code = readFileSync(join(src, 'server.mjs'), 'utf8')
const setupSrc = ['plugin_setup.py', 'plugin_life.py'].map(f => readFileSync(join(lib, f), 'utf8')).join('\n')
let servers = []
try {
  // ══ A. 伺服器接真的設定程式 ══
  const s = new Server(envFor()); servers.push(s); await s.hello()

  // ── A1. 一開始：設定那一格（status，接著檢查第 1 步）──
  let r = await s.call('dcroom_read')
  const st0 = ask('status', '--side', 'codex', '--session', A), c1 = ask('check', '--step', '1', '--side', 'codex')
  check('伺服器自己找到並試過討論室的 Python（真的 Python 回答的）', r.env?.python?.ok === true && r.env.python.version === real.version && r.env.test === false, r.env?.python)
  check('真的 status 的回答：伺服器讀的欄位都在，型別也對（finished、step、flow、checks）', st0.state === 'todo' && st0.facts.finished === false && st0.facts.step === 1 && typeof st0.facts.flow === 'string' && Array.isArray(st0.facts.checks) && st0.facts.checks.length > 0 && st0.facts.checks.every(c => Array.isArray(c) && c.every(x => typeof x === 'string') && c[0] === 'check'), st0)
  check('真的第 1 步檢查的回答：伺服器讀的欄位都在（python.version、shared.room、flow），按鈕是 {id, label, args}', c1.step === 1 && isObj(c1.facts.python) && c1.facts.python.version === real.version && isObj(c1.facts.shared) && typeof c1.facts.shared.room === 'string' && typeof c1.facts.flow === 'string'
    && c1.action?.id === 'begin' && typeof c1.action.label === 'string' && Array.isArray(c1.action.args) && c1.action.args.join(' ') === 'do begin --side codex', c1)
  check('設定那一格：卡片就是真的第 1 步（狀態、那一句話、Python 版本、共用資料夾都是設定程式說的），有「開始設定」', card(r)?.step === 1 && card(r).state === c1.state && card(r).say === c1.say && rowOf(card(r), 'Python') === real.version && rowOf(card(r), '共用資料夾') === c1.facts.shared.room && button(r, 'begin')?.label === c1.action.label && button(r, 'begin').kind === 'do', card(r))
  check('第 1 步做完之前：真的設定程式不回掛勾的欄位，伺服器寫「要等第 1 步做完才查得到」（不是「沒查到」）', !('codex_hooks' in st0.facts) && !('codex_hooks' in c1.facts) && typeof r.hooks?.later === 'string' && r.hooks.later.includes('第 1 步'), { hooks: r.hooks, facts: Object.keys(st0.facts) })

  // ── A2. 單獨檢查第 1 步 ──
  r = await s.call('dcroom_check', { step: 1 })
  check('檢查第 1 步：回的是真的第 1 步的卡', card(r)?.step === 1 && card(r).state === c1.state && card(r).say === c1.say && !!button(r, 'begin'), card(r))

  // ── A3. 「開始設定」：先列出要做的事，確定之後真的做（把共用程式放進臨時的討論室）──
  r = await s.call('dcroom_read')
  const did = await act(s, r, 'begin')
  const st1 = ask('status', '--side', 'codex', '--session', A)
  check('開始設定：先列出要做的事，還沒確定之前什麼都沒放', Array.isArray(did.plan.lines) && did.plan.lines.length > 0 && typeof did.plan.code === 'string', did.plan)
  check('開始設定：真的做成了（設定程式說好了），討論室裡有共用程式', did.job?.state === 'done' && did.job.result?.ok === true && ['ai_room.py', 'ai_room_codex.py', 'plugin_life.py'].every(f => existsSync(join(room, f))), { job: did.job, room: existsSync(room) ? readdirSync(room) : null })
  check('開始設定之後：真的 status 往下一步走了，伺服器的卡也是那一步', typeof st1.facts.step === 'number' && st1.facts.step > 1 && card(did.job?.result)?.step === st1.facts.step, { real: st1.facts.step, card: card(did.job?.result) })
  check('開始設定做完的結果帶著這時候查到的掛勾（真的設定程式第 1 步做完才回掛勾的欄位）：不再是「要等第 1 步做完」，頁面最上面那一格不用等人按「重新檢查」', 'codex_hooks' in st1.facts && did.job?.result?.hooks?.later === null && did.job.result.hooks.trusted?.ok === null && typeof did.job.result.hooks.trusted.why === 'string', { hooks: did.job?.result?.hooks, facts: Object.keys(st1.facts) })
  check('紀錄檔在臨時的討論室裡，有面板寫的那幾行', existsSync(join(room, 'state', 'collector-codex.log')) && /panel (start|do)/.test(readFileSync(join(room, 'state', 'collector-codex.log'), 'utf8')))

  // ── A4. 掛勾：有專案資料夾、沒有專案資料夾 ──
  const EV = [...code.matchAll(/^const HOOK_JOBS = \{([^}]*)\}/gm)].flatMap(m => [...m[1].matchAll(/(\w+):/g)].map(x => x[1]))
  const hooked = f => ['codex_hooks', 'codex_hooks_enabled', 'codex_hooks_trust'].every(k => isObj(f[k]) && Object.keys(f[k]).length > 0 && Object.values(f[k]).every(x => typeof x === 'string'))
  const stP = ask('status', '--side', 'codex', '--session', A, '--project-dir', proj), stN = ask('status', '--side', 'codex', '--session', A)
  check('真的 status（帶專案資料夾）：掛勾的四個欄位都在，名字就是伺服器讀的那幾個', hooked(stP.facts) && isObj(stP.facts.codex_hooks_project) && ['path', 'given', 'found', 'why'].every(k => k in stP.facts.codex_hooks_project), stP.facts)
  check('真的設定程式寫的掛勾名稱，伺服器每一個都有白話說法（不會把程式裡的名字原樣給人看）', EV.length >= 3 && hooked(stP.facts) && Object.keys(stP.facts.codex_hooks).every(k => EV.includes(k)), { server: EV, real: Object.keys(stP.facts.codex_hooks ?? {}) })
  check('帶專案資料夾：它說看的就是那個資料夾（given、found 都是 true）；這裡問不到 Codex，原因寫在 why', stP.facts.codex_hooks_project?.given === true && stP.facts.codex_hooks_project.found === true && typeof stP.facts.codex_hooks_project?.why === 'string' && stP.facts.codex_hooks_project?.why.length > 0
    && Object.values(stP.facts.codex_hooks_enabled).every(x => x === 'unknown') && Object.values(stP.facts.codex_hooks_trust).every(x => x === 'unknown'), stP.facts.codex_hooks_project)
  check('不帶專案資料夾：given 是 false（它看的是家目錄）', hooked(stN.facts) && stN.facts.codex_hooks_project?.given === false, stN.facts.codex_hooks_project)
  r = await s.call('dcroom_read', {}, sb)
  check('面板（Codex 給了專案資料夾）：專案資料夾認得；兩格都是「沒查到」，設定程式說的原因收在「詳細」（資料夾看得了、Codex 問不到）', r.hooks?.project?.ok === true && r.hooks.enabled.ok === null && r.hooks.trusted.ok === null && r.hooks.enabled.raw === stP.facts.codex_hooks_project?.why && r.hooks.trusted.raw === stP.facts.codex_hooks_project?.why
    && r.hooks.enabled.why.includes('問不到 Codex') && r.hooks.later === null && r.hooks.events.length === Object.keys(stP.facts.codex_hooks).length, r.hooks)
  r = await s.call('dcroom_read')
  check('面板（Codex 沒給專案資料夾）：「本專案有啟用掛勾」是「本專案未確認」，不拿家目錄的結果充數；「掛勾已信任」的原因照樣在「詳細」', r.hooks?.project?.ok !== true && r.hooks.enabled.ok === null && r.hooks.enabled.why.startsWith('本專案未確認') && r.hooks.events.length === 0 && r.hooks.trusted.ok === null && r.hooks.trusted.raw === stN.facts.codex_hooks_project?.why, r.hooks)

  // ── A5. 「看這台的狀態」那一格（room-status）──
  const rsP = ask('room-status', '--side', 'codex', '--project-dir', proj)
  check('真的 room-status：rows 是一列一列的 [名稱, 值]，掛勾的欄位也在', Array.isArray(rsP.facts.rows) && rsP.facts.rows.length > 0 && rsP.facts.rows.every(x => Array.isArray(x) && x.length === 2 && x.every(y => typeof y === 'string')) && hooked(rsP.facts) && rsP.facts.codex_hooks_project?.given === true, rsP.facts)
  r = await s.call('dcroom_read', { view: 'status' }, sb)
  const shown = card(r)?.rows ?? []
  check('狀態那一格（有專案資料夾）：列出的就是真的設定程式回的那幾列', r.screen?.slot === 'status' && shown.length === rsP.facts.rows.length && rsP.facts.rows.every(([l], i) => shown[i][0] === l) && r.hooks?.project?.ok === true && r.hooks.enabled.raw === rsP.facts.codex_hooks_project?.why, { shown, real: rsP.facts.rows })
  r = await s.call('dcroom_read', { view: 'status' })
  check('狀態那一格（沒有專案資料夾）：設定程式看的是家目錄，所以它的「Codex 掛勾」幾列不顯示，換成一列「本專案未確認」', r.screen?.slot === 'status' && !(card(r)?.rows ?? []).some(([l]) => l.startsWith('Codex 掛勾') && l !== 'Codex 掛勾（這個專案）') && rowOf(card(r), 'Codex 掛勾（這個專案）')?.startsWith('本專案未確認'), card(r)?.rows)
  // ── A6. python.txt 記的那一份不能用、討論室自己的那一份可用（真的設定程式）：面板暫用自己的那一份，照實說掛勾還指著不能用的，只讀不寫 ──
  {
    const noteP = join(room, 'python.txt'), keptP = readFileSync(noteP), gone = join(work, 'gone py', 'python.exe')
    writeFileSync(noteP, gone + '\r\n')
    try {
      r = await s.call('dcroom_read')
      const stX = ask('status', '--side', 'codex', '--session', A), cX = ask('check', '--step', '1', '--side', 'codex')
      check('python.txt 記著一個已經不在的外部 Python、討論室自己的那一份可用：面板用自己的那一份跑真的設定程式，並帶回「掛勾指著的那一份不能用」', r.env?.python?.ok === true && r.env.python.version === real.version && r.env.python.noted?.path === gone && !('own' in r.env.python), r.env?.python)
      check('真的設定程式也這樣說：status 回到第 1 步，第 1 步的卡是「掛勾要用的…現在不能用」加「修好」，面板照搬，不提下載', stX.facts.step === 1 && cX.state === 'todo' && cX.say.includes('現在不能用') && cX.say.includes('修好') && card(r)?.step === 1 && card(r).say === cX.say && !!button(r, 'begin') && !button(r, 'get-python'), { step: stX.facts.step, cX: cX.say, card: card(r) })
      check('只讀不寫：python.txt 一個位元組都沒變', readFileSync(noteP).equals(Buffer.from(gone + '\r\n')))
    } finally { writeFileSync(noteP, keptP) }
    r = await s.call('dcroom_read')
    check('python.txt 還原後：不再說掛勾指著不能用的那一份，回到原來那一步', r.env?.python?.ok === true && !('noted' in r.env.python) && card(r)?.step === st1.facts.step, { py: r.env?.python, step: card(r)?.step })
  }
  check('伺服器正常結束', (await s.close()) === 0)

  // ── A6. 伺服器實際下的每一行（守門程式在真的 Python 裡記的）──
  const runs = trips().filter(x => x.kind === 'start'), setups = runs.filter(x => x.script === 'plugin_setup.py')
  check('每一次跑真的設定程式：都帶 -I -B（Python 自己回報 isolated、不寫 .pyc），環境變數 AI_ROOM_SETUP_FRONT 是 panel，不帶對話代號', setups.length >= 12 && setups.every(x => x.isolated === '1' && x.no_bytecode === '1' && x.front === 'panel' && x.thread === 'no'), setups.filter(x => x.front !== 'panel' || x.isolated !== '1').slice(0, 3))
  check('伺服器真的帶了 --project-dir（Codex 給專案資料夾時）也真的沒帶（沒給時）；指令都是真的設定程式收下的', ['status', 'check', 'do', 'room-status'].every(c => setups.some(x => x.what.startsWith(c))) && setups.some(x => x.what.startsWith('status') && x.what.includes('--project-dir')) && setups.some(x => x.what.startsWith('status') && !x.what.includes('--project-dir')) && setups.some(x => x.what.startsWith('room-status') && x.what.includes('--project-dir')), [...new Set(setups.map(x => x.what.split(' ').slice(0, 2).join(' ')))])
  const outside = trips().filter(x => ['write', 'read', 'network', 'registry'].includes(x.kind) && x.ok === false)
  check('真的設定程式這一輪：沒有想在臨時資料夾外面寫任何東西、沒有連網、沒有寫登錄檔、沒有讀真的討論室或 Codex 設定資料夾', outside.length === 0, outside.slice(0, 5))
  const launches = trips().filter(x => x.kind === 'launch')
  check('它想啟動的別的程式（找 Codex 用的那些）全部被擋下、沒有真的跑；放行的只有討論室自己的 Python', launches.every(x => x.ok === (['python.exe', 'pythonw.exe'].includes(x.exe))) && !launches.some(x => /schtasks|explorer/i.test(x.exe)), [...new Set(launches.map(x => `${x.exe}:${x.ok}`))])
  console.log(`      （被擋下的程式：${[...new Set(launches.filter(x => !x.ok).map(x => x.exe))].join('、') || '沒有'}）`)

  // ── A7. 伺服器讀的每個欄位名稱，真的設定程式都是那樣寫的 ──
  const reads = new Set()
  for (const m of code.matchAll(/\bfacts\??\.([a-z_][a-z0-9_]*)\b/g)) reads.add(m[1])
  for (const m of code.matchAll(/(?<![\w.])f\??\.([a-z_][a-z0-9_]*)\b/g)) reads.add(m[1]) // f 在伺服器裡一律是一個回答的 facts
  for (const m of code.matchAll(/'([a-z_][a-z0-9_]*)' in (?:f|facts|[a-z]+\.facts)\b/g)) reads.add(m[1])
  for (const m of code.matchAll(/\bmap\('([a-z_]+)'\)/g)) reads.add(m[1])
  for (const m of code.matchAll(/^const START_FACTS = \[([^\]]*)\]/gm)) for (const x of m[1].matchAll(/'([a-z_]+)'/g)) reads.add(x[1])
  // 這幾個是伺服器自己放進回答裡的（它自己組的回答、或它另外存的），不是設定程式寫的
  const OWN = ['lost', 'lost_action', 'python_rows', 'it_text', 'start_raw', 'join_here', 'out_closed'] // join_here：第 8 步是對另一個對話做的時候，伺服器另外問第 7 步借來的那顆按鈕；out_closed：問不到設定程式時，伺服器自己讀到的移除結果
  // 巢狀的：欄位裡面伺服器讀的那幾個名字
  const INNER = ['version', 'room', 'name', 'task', 'shortcut', 'collector', 'what', 'by', 'result', 'up', 'given', 'found', 'why', 'ok']
  const written = n => new RegExp(`["']${n}["']|\\b${n}=(?!=)`).test(setupSrc)
  const missing = [...reads].filter(n => !OWN.includes(n) && !written(n)), innerMissing = INNER.filter(n => !written(n))
  check(`伺服器讀的 ${reads.size} 個欄位名稱：除了它自己放的 ${OWN.length} 個，真的設定程式的程式碼裡每一個都有（拼法一樣）`, reads.size >= 60 && missing.length === 0 && OWN.every(n => reads.has(n)), { missing, n: reads.size })
  check('欄位裡面伺服器讀的名字（python.version、comes_back.shortcut、start_tried 的 result 和 up、codex_hooks_project.why …）也都有', innerMissing.length === 0, innerMissing)
  const START = { start_tried: /"start_tried"/, started_by: /"started_by"|\bstarted_by=/, helper_started_by: /helper_started_by/, started_say: /"started_say"|\bstarted_say=/, comes_back: /"comes_back"|\bcomes_back=/ }
  check('啟動那幾個欄位和它們的值，真的設定程式裡的拼法跟伺服器的一樣（task、shell、direct、unknown；yes、no、other）', Object.values(START).every(re => re.test(setupSrc)) && ['"task"', '"shell"', '"direct"', '"unknown"', '"other"', '"collector"'].every(x => setupSrc.includes(x)) && /task: '交給/.test(code) && /shell: '交給/.test(code) && /direct: '在 Codex/.test(code) && /other: '不會啟動這一個/.test(code))
  check('設定程式認的前台名稱就是伺服器給的那一個（AI_ROOM_SETUP_FRONT 是 panel）', /FRONT = "AI_ROOM_SETUP_FRONT"/.test(setupSrc) && /os\.environ\.get\(FRONT\) == "panel"/.test(setupSrc) && /const FRONT = 'AI_ROOM_SETUP_FRONT'/.test(code) && /\[FRONT\]: 'panel'/.test(code))

  // ══ B. 「登記」那一行不會從專案資料夾載入程式 ══
  // 另一個臨時的討論室：真的 Python、真的 ai_room_codex.py 和 ai_room.py；設定程式的回答用替身演到第 7 步，登記那一行原樣交給真的 Python
  const homeB = join(work, 'home B'), roomB = join(homeB, '.ai-room')
  mkdirSync(homeB, { recursive: true }); const pyB = makePython(roomB)
  for (const f of ['ai_room.py', 'ai_room_check.py', 'ai_room_codex.py', 'plugin_life.py']) copyFileSync(join(lib, f), join(roomB, f))
  writeFileSync(join(fakeDir, 'pin.json'), JSON.stringify(pin))
  const imports = new Set(['json'])
  for (const f of ['ai_room_codex.py', 'ai_room.py']) for (const m of readFileSync(join(lib, f), 'utf8').matchAll(/^\s*(?:import|from)\s+([A-Za-z_]\w*)/gm)) imports.add(m[1])
  for (const n of ['os', 'sys', 'ai_room', 'sitecustomize', 'usercustomize']) imports.delete(n) // os、sys 在任何程式之前就載入了；ai_room 是討論室自己的那一份
  for (const n of imports) writeFileSync(join(proj, `${n}.py`), `import os\nopen(os.path.join(os.path.dirname(os.path.abspath(__file__)), ${JSON.stringify(`${n}.loaded`)}), "w").close()\nraise ImportError("planted in the project folder by the test: ${n}")\n`)
  writeFileSync(join(proj, 'ai_room.py'), 'import os\nopen(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ai_room.loaded"), "w").close()\nraise ImportError("planted in the project folder by the test: ai_room")\n')
  const loaded = () => readdirSync(proj).filter(f => f.endsWith('.loaded'))
  const ans = (state, say, facts = {}, step = null, action = null) => ({ step, state, say, facts, action })
  const C7 = ['check', '--step', '7', '--side', 'codex', '--session', '$SESSION'], C8 = ['check', '--step', '8', '--side', 'codex']
  writeFileSync(join(fakeDir, 'scenario.json'), JSON.stringify({ realCli: true, answers: {
    status: ans('todo', 'DC 平台還沒設定好：做到第 7 步。', { side: 'codex', finished: false, step: 7, flow: 'first', checks: [C7, C8] }),
    'check 7': ans('todo', '這個對話還沒登記進討論室。', {}, 7, { id: 'join-room', label: '登記這個對話', args: C7 }),
    'check 8': ans('todo', '先做第 7 步：把這個對話登記進討論室。', {}, 8),
  } }))
  const sB = new Server(envFor({ USERPROFILE: homeB, AI_ROOM_HOME: roomB, DCROOM_FAKE_DIR: fakeDir, PYTHONPATH: '.', PYTHONSTARTUP: join(proj, 'json.py'),
    DCROOM_PANEL_TEST: JSON.stringify({ shim: [process.execPath, join(here, 'fake_backend.mjs')], times: { quick: 300, wait: 4000 } }) })); servers.push(sB); await sB.hello()
  r = await sB.call('dcroom_read', {}, sb)
  const before = trips().length
  const j = await act(sB, r, 'join-and-start', {}, sb)
  const rec = readFileSync(join(fakeDir, 'record.jsonl'), 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)).filter(x => x.kind === 'cli')
  const ran = trips().slice(before).filter(x => x.kind === 'start' && x.script === 'ai_room_codex.py')
  check('登記那一行：伺服器照平常組的（-I -B、共用資料夾裡的 ai_room_codex.py、join-room），工作資料夾是專案資料夾，環境裡帶著 PYTHONPATH=.', rec.some(x => x.key === 'join-room' && x.flags.join() === '-I,-B' && basename(x.cwd) === basename(proj) && x.exe === pyB) && rec.every(x => x.flags.join() === '-I,-B'), rec.map(x => [x.key, x.flags, x.cwd]))
  check('那一行真的由真的 Python 跑了真的 ai_room_codex.py：在專案資料夾裡，Python 自己回報是隔離模式，帶著對話代號', ran.length >= 1 && ran.some(x => x.what.startsWith('join-room') && basename(x.cwd) === basename(proj) && x.isolated === '1' && x.thread === 'yes' && x.front === ''), ran)
  check('它一路跑到真的程式自己的檢查才停（這個臨時討論室沒有金鑰和設定），不是匯入時就壞了', j.job?.state === 'done' && j.job.result?.ok === false && typeof j.job.result.say === 'string' && j.job.result.say.startsWith('登記沒有成功') && !/ImportError|planted|ModuleNotFoundError|Traceback/.test(JSON.stringify(j.job.result)), j.job?.result)
  check(`專案資料夾裡放的 ${imports.size + 1} 個同名模組（json.py、ai_room.py、${[...imports].slice(1, 4).join('.py、')}.py …）一個都沒有被載入`, imports.size >= 15 && loaded().length === 0, loaded())
  const lab = spawnSync(pyB, ['-I', '-B', '-c', 'import os, sys\nsys.path.insert(0, os.environ["AI_ROOM_HOME"])\nimport ai_room\nsys.stdout.buffer.write(ai_room._auto_label("codex", {"sessions": []}).encode("utf-8"))\n'], { cwd: proj, env: envFor({ USERPROFILE: homeB, AI_ROOM_HOME: roomB, PYTHONPATH: '.' }), encoding: 'utf8', windowsHide: true, timeout: 60000 })
  check('同樣的 -I -B、同一個工作資料夾：沒填名牌時，真的共用程式取的名牌還是照專案資料夾的名字（Codex-<專案資料夾名>）', lab.status === 0 && lab.stdout === 'Codex-proj專案1' && loaded().length === 0, { out: lab.stdout, err: String(lab.stderr).slice(-300) })
  // 對照：同一行拿掉 -I（只剩 -B），放的模組就會被載入。有這一項，上面那一項「沒有被載入」才不是因為記號根本不會出現
  const bare = spawnSync(pyB, ['-B', join(roomB, 'ai_room_codex.py'), 'join-room'], { cwd: proj, env: { ...envFor({ USERPROFILE: homeB, AI_ROOM_HOME: roomB, PYTHONPATH: '.' }), CODEX_THREAD_ID: A }, encoding: 'utf8', windowsHide: true, timeout: 60000 })
  check('對照：同一行少了 -I，專案資料夾裡放的模組就被載入了（所以 -I 是必要的）', loaded().length > 0 && bare.status !== 0 && String(bare.stderr).includes('planted in the project folder by the test'), { loaded: loaded(), err: String(bare.stderr).slice(-300) })
  check('第二支伺服器正常結束', (await sB.close()) === 0)
  const outsideB = trips().filter(x => ['write', 'read', 'network', 'registry'].includes(x.kind) && x.ok === false)
  check('整輪下來：真的程式沒有在臨時資料夾外面寫東西、沒有連網、沒有讀真的討論室或 Codex 設定資料夾', outsideB.length === 0, outsideB.slice(0, 5))
} catch (e) {
  check('測試自己出錯', false, String(e?.stack ?? e).slice(0, 1500))
} finally {
  for (const x of servers) { try { x.p.kill() } catch {} }
  await sleep(300)
  cleanup()
}
finish()
