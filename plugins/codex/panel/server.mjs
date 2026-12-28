// DC 平台設定面板（Codex 這一邊）的本機 MCP 伺服器：給 Codex 桌面版一個對話旁的分頁，加六個只有那一頁叫得到的工具。
// 合約在 tests/codex_panel/CONTRACT.md。幾條不能破的規矩：
//   - 頁面永遠不送指令列：它只送這支程式發給那個對話的代號；會改東西的事要先「列出要做什麼」拿一次性的確認碼。
//   - 這支程式自己不連網、不帶任何常駐程式：每個啟動的程式都等它結束（有時限），只從 run() 一個地方啟動。
//   - 機器人的金鑰不經過這裡：只叫設定程式開金鑰視窗。頁面送來像金鑰的字，整個呼叫不做、不記。
//   - 外掛資料夾裡什麼都不寫。紀錄寫在討論室的 state 資料夾，沿用收件程式那一份紀錄檔的名字和格式
//     （移除時認得它、會一起清掉），每行開頭加 panel。
//   - 是／不是／沒查到 三種結果分開回，沒查到一定帶原因。
import { spawn } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import { appendFileSync, closeSync, constants, createReadStream, existsSync, mkdirSync, openSync, readFileSync, readdirSync, realpathSync, renameSync, statSync, writeFileSync, writeSync } from 'node:fs'
import { homedir } from 'node:os'
import { basename, dirname, isAbsolute, join, relative, resolve, sep } from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url)) // <外掛>/panel
const ROOT = dirname(here) // 外掛資料夾：只讀
const LIB = join(ROOT, 'lib')
const SETUP = join(LIB, 'plugin_setup.py')
const arg = name => (process.argv.find(a => a.startsWith(`--${name}=`)) ?? '').split('=').slice(1).join('=') || null
const NODE_FROM = ['path', 'app', 'store'].includes(arg('node-from')) ? arg('node-from') : 'unknown' // launch.cmd 找到的是哪一個：app（App 資料夾裡的）、store（商店版套件裡的）、path
const VERSION = (() => { try { return String(JSON.parse(readFileSync(join(ROOT, '.codex-plugin', 'plugin.json'), 'utf8')).version) } catch { return 'dev' } })()
const NAME = 'dcroom-setup', TITLE = 'DC 平台設定', SIDE = 'codex'
const URI = `ui://${NAME}/main`, MIME = 'text/html;profile=mcp-app'
const PROTOCOL = '2026-07-28' // 回這一版，幾個對話才會共用一支程式（照試驗外掛的做法）
// Codex 從外掛資料夾啟動我們；不離開的話 Windows 會鎖住資料夾，移除外掛會失敗。Python 也一律從家目錄跑。
try { process.chdir(homedir()) } catch {}
const HOME = homedir()
const ROOM = process.env.AI_ROOM_HOME || join(HOME, '.ai-room') // 跟 plugin_life.py 一樣的算法
const STATE = join(ROOM, 'state')
const LOG = join(STATE, `collector-${SIDE}.log`)
const STARTED = Date.now()
// 只給測試用：{"shim":[程式, 參數…], "times":{…}}。有它的時候，每個要啟動的程式都改成「替身 原本的程式 原本的參數」。
const TEST = (() => { try { const v = JSON.parse(process.env.DCROOM_PANEL_TEST || 'null'); return v && Array.isArray(v.shim) && v.shim.length && v.shim.every(x => typeof x === 'string') ? v : null } catch { return null } })()
const T = { run: 120000, look: 240000, remove: 600000, helper: 240000, fetch: 300000, unpack: 60000, probe: 20000, walk: 240000,
  quick: 8000, wait: 20000, life: 300000, step7: 40000, every: 3000, call: 285000, spare: 5000, job: 720000, jobSpare: 30000, ...(TEST?.times ?? {}) }
// Codex 的工具上限是 300 秒：讀和查這兩種當場回答的呼叫，整個最多 call 這麼久（剩不到 spare 就不再多問）
// 確定過的工作：整件最多 job 這麼久（每一步各自的時限加起來會超過它，所以另外有這一個總時限）；頁面照 job + jobSpare 追進度

const iso = () => new Date().toISOString()
const sleep = ms => new Promise(r => setTimeout(r, ms))
const isObj = v => v !== null && typeof v === 'object' && !Array.isArray(v)
const tail8 = id => (typeof id === 'string' && id ? id.slice(-8) : null)
const bad = (message, code = -32602) => Object.assign(new Error(message), { code })
const tri = (ok, why, more = {}) => (why ? { ok, why, ...more } : { ok, ...more })
const refuse = (why, tool, ctx) => { log('refused', { tool, thread: tail8(ctx?.thread), why }); return { refused: why } }
const cause = e => `${e?.code ? `${e.code} ` : ''}${String(e?.message ?? e)}`.slice(0, 300)
const lastLine = text => String(text).trim().split(/\r?\n/).pop() ?? ''

// ── 像金鑰的字：不用、不記 ──
const TOKEN_LIKE = /[\w-]{20,}\.[\w-]{4,}\.[\w-]{20,}/ // Discord 機器人金鑰的三段（跟 plugin_setup.py 的 TOKEN_LIKE 一樣）
const hasToken = v => (typeof v === 'string' ? TOKEN_LIKE.test(v) : Array.isArray(v) ? v.some(hasToken) : isObj(v) ? Object.values(v).some(hasToken) : false)
const scrub = s => String(s).replace(new RegExp(TOKEN_LIKE.source, 'g'), '［像金鑰的字，已遮掉］')
/** 錯誤輸出留頭和尾（原因常在第一行，後面是收尾）。先遮掉像金鑰的字再切：先切的話，切口可能把金鑰切成認不出來的半截。 */
function tailOf(text, n = 300) {
  const t = String(text ?? '').trim(), head = Math.floor(n / 3), more = 2000
  if (t.length <= n) return scrub(t)
  return `${scrub(t.slice(0, head + more)).slice(0, head)} … ${scrub(t.slice(-(n - head + more))).slice(-(n - head))}`
}
const MAX_ARGS = 4000 // 頁面送的只有代號、確認碼和一小段貼上的字；更長的不看（檢查像不像金鑰的那一條，遇到很長的字會算很久）
const tooBig = a => { try { return JSON.stringify(a).length > MAX_ARGS } catch { return true } }
const TOO_BIG = '送來的內容太長，面板沒有處理。'
const TOKEN_REFUSED = '這看起來像機器人的金鑰，面板沒有用它，也沒有記下來。金鑰只貼進金鑰視窗；貼錯地方的金鑰，請到 Developer Portal 的 Bot 頁按 Reset Token 作廢。'

// ── 紀錄：格式跟收件程式的一樣（月-日 時:分:秒 開頭）。讀取時不建任何東西；使用者確定過的動作才會建 state 資料夾 ──
let logState = null, removedHere = false, saidStart = false
/** 這支程式還沒寫過時，照檔案說：收件程式也寫同一個檔。 */
const logNow = () => logState ?? (existsSync(LOG) ? tri(true) : tri(null, '還沒有需要記的事'))
function stamp() { const d = new Date(), p = n => String(n).padStart(2, '0'); return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())} ` }
function removedSince() { // 這一邊在這支程式啟動之後被移除了：紀錄檔不見就不再建（照收件程式的規矩）
  if (removedHere) return true
  try { // 同一個檔也用來叫舊的收件程式重啟（restart: true）：那不是移除
    const note = JSON.parse(readFileSync(join(STATE, `removed-${SIDE}.json`), 'utf8'))
    return note.restart !== true && Number(note.when) * 1000 > STARTED
  } catch { return false }
}
function log(kind, data = {}, make = false) {
  try {
    if (!existsSync(STATE)) {
      if (!make || removedSince()) { logState = tri(false, '討論室的資料夾還沒建，所以還沒有紀錄檔'); return false }
      mkdirSync(STATE, { recursive: true })
    }
    const lines = []
    if (!saidStart) lines.push(`${stamp()}panel start ${JSON.stringify({ pid: process.pid, version: VERSION, node: process.version, nodeFrom: NODE_FROM, nodePath: process.execPath, test: !!TEST })}`)
    lines.push(scrub(`${stamp()}panel ${kind} ${JSON.stringify(data)}`).slice(0, 2000))
    const text = lines.join('\n') + '\n'
    if (removedSince()) { // 不帶「沒有就建」：不見的紀錄檔就讓它不見
      let fd
      try { fd = openSync(LOG, constants.O_WRONLY | constants.O_APPEND) } catch { logState = tri(false, '這一邊已經移除，紀錄檔不再建立'); return false }
      try { writeSync(fd, text) } finally { closeSync(fd) }
    } else {
      try { if (statSync(LOG).size > 200_000) renameSync(LOG, `${LOG}.1`) } catch { /* 還沒有，或正被別人用著 */ }
      appendFileSync(LOG, text, 'utf8')
    }
    saidStart = true
    logState = tri(true)
    return true
  } catch (e) { logState = tri(null, '紀錄檔寫不進去', { raw: cause(e) }); return false }
}

// ── 給 Python 的環境：Codex 可能沒給 LOCALAPPDATA、TEMP 這些，補齊；CODEX_HOME 從外掛的位置推 ──
const CODEX_HOME = (() => {
  const up = n => resolve(ROOT, ...Array(n).fill('..')) // <CODEX_HOME>/plugins/cache/<來源>/<名稱>/<版本>
  if (basename(up(3)).toLowerCase() === 'cache' && basename(up(4)).toLowerCase() === 'plugins') return tri(true, null, { path: up(5) })
  return tri(null, '這份面板不是從 Codex 的外掛資料夾啟動的，看不出 Codex 的設定資料夾在哪', { path: null })
})()
const FILLED = []
const FRONT = 'AI_ROOM_SETUP_FRONT' // 設定程式看到它是 panel，Codex 這一邊的話就說「設定面板」，不說「Codex 對話」
const BASE_ENV = (() => {
  const env = { ...process.env }
  const key = n => Object.keys(env).find(k => k.toLowerCase() === n.toLowerCase())
  const get = n => env[key(n)]
  const put = (n, v) => { for (let k; (k = key(n));) delete env[k]; if (v != null) env[n] = v }
  const fill = (n, v) => { if (!get(n) && v) { put(n, v); FILLED.push(n) } }
  fill('USERPROFILE', HOME)
  fill('SystemRoot', get('windir') || 'C:\\Windows')
  fill('LOCALAPPDATA', join(HOME, 'AppData', 'Local'))
  fill('APPDATA', join(HOME, 'AppData', 'Roaming'))
  fill('TEMP', get('TMP') || join(get('LOCALAPPDATA'), 'Temp')) // 沒有 TEMP 時 Python 的 tempfile 會退到工作資料夾
  fill('TMP', get('TEMP'))
  fill('ComSpec', join(get('SystemRoot'), 'System32', 'cmd.exe'))
  put('CODEX_THREAD_ID', null) // 只有登記和退出登記那兩個指令才給（envWith）
  put(FRONT, null) // 只給設定程式（SETUP_ENV）；Codex 那邊剛好有同名的變數也不往下傳
  if (CODEX_HOME.path) put('CODEX_HOME', CODEX_HOME.path)
  return env
})()
const SYSROOT = BASE_ENV.SystemRoot ?? Object.entries(BASE_ENV).find(([k]) => k.toLowerCase() === 'systemroot')?.[1] ?? 'C:\\Windows'
const SYS32 = join(SYSROOT, 'System32')
const envWith = extra => ({ ...BASE_ENV, ...extra })
const SETUP_ENV = envWith({ [FRONT]: 'panel' }) // 每一次跑 plugin_setup.py 都帶；ai_room_codex.py 和其他程式不帶

// ── 啟動程式：全部從這裡，等它結束，時間到就砍。沒有 detached、沒有 unref ──
function run(exe, args, { cwd = HOME, env = BASE_ENV, timeoutMs = T.run, input = '' } = {}) {
  return new Promise(done => {
    const full = [...(TEST?.shim ?? []), exe, ...args] // 正式和測試走同一行：測試只是在前面多放替身
    let out = '', err = '', over = false, timer = null, grace = null, c
    const end = more => { if (over) return; over = true; clearTimeout(timer); clearTimeout(grace); done({ code: null, stdout: out, stderr: err, ...more }) }
    try { c = spawn(full[0], full.slice(1), { cwd, env, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] }) } catch (e) { return end({ error: cause(e) }) }
    timer = setTimeout(() => { try { c.kill() } catch {} ; end({ timedOut: true }) }, timeoutMs)
    c.stdout.setEncoding('utf8'); c.stderr.setEncoding('utf8')
    c.stdout.on('data', d => { if (out.length < 4e6) out += d })
    c.stderr.on('data', d => { if (err.length < 1e6) err += d })
    c.once('error', e => end({ error: cause(e) }))
    c.once('exit', code => { grace = setTimeout(() => end({ code }), 400) }) // 它帶起來的程式可能還握著管線：不等它們
    c.once('close', code => end({ code }))
    c.stdin.on('error', () => {})
    c.stdin.end(input)
  })
}
const reasonOf = r => { const said = tailOf(r.stderr) || tailOf(r.stdout); return scrub(r.error ?? (r.timedOut ? '等太久沒有回應' : `結束碼 ${r.code}${said ? `：${said}` : ''}`)) }

// ── 討論室自己的 Python：只認 <討論室>/python/<版本-代號>/ 裡、設定程式標記過、現在跑得起來的那一份 ──
const TAG = /^\d+\.\d+\.\d+-[0-9a-z]{6,20}$/, MARKER = '.ai-room-python.json', CLAIM = '.ai-room-fetch', OURS = 'discord-ai-room'
const PROBE = `import sys, json
def gone(name):
    try:
        __import__(name)
    except BaseException:
        return True
    return False
print(json.dumps({'path': sys.executable, 'version': '%d.%d.%d' % sys.version_info[:3], 'missing': [n for n in sys.argv[1:] if gone(n)]}))
`
const real = p => { try { return realpathSync.native(p) } catch { return resolve(p) } }
const samePath = (a, b) => real(a).toLowerCase() === real(b).toLowerCase()
function readPin() {
  try {
    const pin = JSON.parse(readFileSync(join(LIB, 'python_pin.json'), 'utf8'))
    const ok = /^\d+\.\d+\.\d+$/.test(pin?.version) && typeof pin.url === 'string' && pin.url.startsWith('https://www.python.org/ftp/python/') &&
      /^[0-9a-f]{64}$/.test(pin.sha256) && typeof pin.size === 'string' && Number.isInteger(pin.max_bytes) && pin.max_bytes > 0 &&
      Array.isArray(pin.needs) && pin.needs.length > 0 && pin.needs.every(n => typeof n === 'string' && /^[A-Za-z_][A-Za-z0-9_.]*$/.test(n))
    return ok ? pin : null
  } catch { return null }
}
/** python.txt 第一行寫的那一份如果在討論室的 python 資料夾裡，回它的資料夾名稱；其他情況 null。
 *  用磁碟上的實際路徑比，不用文字比：帳號名稱有中文時，設定程式寫進去的是 8.3 短名（資料夾名稱那一段也會被縮短），文字對不上。 */
function notedTag() {
  try {
    const line = readFileSync(join(ROOM, 'python.txt'), 'utf8').split(/\r?\n/)[0].trim()
    if (!line || !(INSIDE_NOTE.test(line) || isAbsolute(line))) return null
    const exe = real(INSIDE_NOTE.test(line) ? join(ROOM, line) : line), tag = basename(dirname(exe))
    return basename(exe).toLowerCase() === 'python.exe' && TAG.test(tag) && dirname(dirname(exe)).toLowerCase() === join(real(ROOM), 'python').toLowerCase() ? tag : null
  } catch { return null }
}
function copies() { // python.txt 寫的那一份先看，再看其他的
  const tags = [], first = notedTag()
  if (first) tags.push(first)
  try { for (const e of readdirSync(join(ROOM, 'python'), { withFileTypes: true })) if (e.isDirectory() && TAG.test(e.name) && !tags.includes(e.name)) tags.push(e.name) } catch {}
  return tags
}
function copyOf(tag, pin) { // 只看檔案：標記是這一版的、python.exe 真的在討論室的資料夾裡（中間沒有連到別處）
  const folder = join(ROOM, 'python', tag), exe = join(folder, 'python.exe')
  try {
    const mark = JSON.parse(readFileSync(join(folder, MARKER), 'utf8'))
    if (!(mark?.ours === OURS && mark.tag === tag && mark.version === pin.version && mark.sha256 === pin.sha256)) return null
    const st = statSync(exe)
    // 只解開左邊：兩邊都解開的話，連到別處的資料夾兩邊會解到同一個地方，永遠相等
    if (!st.isFile() || !(st.size > 0) || real(exe).toLowerCase() !== join(real(ROOM), 'python', tag, 'python.exe').toLowerCase()) return null
    return { path: exe, sig: `${st.size}:${st.mtimeMs}` }
  } catch { return null }
}
// 討論室自己的那一份：版本要跟 pin 一模一樣。這台原本的那一份（own）：照 plugin_life.py 的 PYTHON_MIN，夠新就可以
const OWN_MIN = [3, 9]
const newEnough = v => { const m = /^(\d+)\.(\d+)\.\d+$/.exec(String(v)); return !!m && (+m[1] > OWN_MIN[0] || (+m[1] === OWN_MIN[0] && +m[2] >= OWN_MIN[1])) }
async function probe(exe, pin, timeoutMs = T.probe, own = false) {
  const r = await run(exe, ['-I', '-', ...pin.needs], { input: PROBE, timeoutMs })
  if (r.error) return { ok: null, spawn: true, raw: reasonOf(r) }
  let got = null
  try { got = JSON.parse(lastLine(r.stdout)) } catch {}
  if (!isObj(got)) return { ok: null, raw: reasonOf(r) }
  const fits = (own ? newEnough(got.version) : got.version === pin.version) && Array.isArray(got.missing) && got.missing.length === 0 && typeof got.path === 'string' && samePath(got.path, exe)
  return fits ? { ok: true, version: got.version } : { ok: false, raw: scrub(`回答的是 ${String(got.path).slice(0, 200)}，版本 ${got.version}，少了 ${JSON.stringify(got.missing)}`) }
}
// ── python.txt 記的那一份：討論室現在就在用的。它記的是討論室資料夾以外的 Python（這台原本的那一份）時照用，
//    不要求另外下載、也不改 python.txt；只認 python.txt 這一行，不去找 Windows 登記的或 PATH 上的 ──
const INSIDE_NOTE = /^python\\[^\\/]+\\python\.exe$/i // hook.cmd 讀的另一種寫法：討論室資料夾裡的那一份
const isStore = p => p.split(/[\\/]+/).some(x => x.toLowerCase() === 'windowsapps' || x.slice(0, 31).toLowerCase() === 'pythonsoftwarefoundation.python') // plugin_life.is_store：不試跑
function notedOwn() { // 第一行（hook.cmd 也只讀第一行）是討論室資料夾以外的完整路徑：回那個路徑；其他情況 null
  let line
  try { line = readFileSync(join(ROOM, 'python.txt'), 'utf8').split(/\r?\n/)[0].trim() } catch { return null }
  if (!line || INSIDE_NOTE.test(line) || !isAbsolute(line)) return null
  return real(line).toLowerCase().startsWith((join(real(ROOM), 'python') + sep).toLowerCase()) ? null : line
}
function ownOf(path) { // 只看檔案：在不在、是不是檔案
  try { const st = statSync(path); return st.isFile() && st.size > 0 ? { path, sig: `${st.size}:${st.mtimeMs}` } : null } catch { return null }
}
const PLUGIN_GONE = '外掛的檔案已經不在 Codex 裡了（剛移除，或外掛換了版本），這一頁不能再用。請關掉這一頁；要繼續用討論室，重新安裝外掛之後再打開'
let kept = null, lastFetch = null // 這次執行中確認過的那一份；上一次下載怎麼失敗的
async function findPython(fresh = false) {
  const pin = readPin()
  // 連設定程式都不在：不是壞了一個檔，是整個外掛資料夾不見了（剛從 Codex 移除，或換了版本）。這時候不叫人「重新安裝」
  if (!pin) return tri(null, existsSync(SETUP) ? '外掛裡記 Python 版本的檔案讀不到，請重新安裝外掛' : PLUGIN_GONE, { pin: null })
  const failed = []
  const noted = notedOwn() // python.txt 記著這台原本的 Python：先用它（掛勾現在就是用它在跑）
  let ownBad = null
  if (noted) {
    const c = isStore(noted) ? null : ownOf(noted)
    if (c && !fresh && kept?.path === c.path && kept.sig === c.sig) return tri(true, null, { path: c.path, version: kept.version, pin, own: true })
    const p = c ? await probe(c.path, pin, T.probe, true) : { raw: isStore(noted) ? '是 Microsoft Store 版的 Python' : '檔案不在了' }
    if (p.ok === true) { kept = { ...c, version: p.version }; return tri(true, null, { path: c.path, version: p.version, pin, own: true }) }
    ownBad = { path: noted, raw: p.raw }; log('python-noted-not-usable', { raw: p.raw })
  }
  // 原本那一份不能用、討論室自己的那一份可以：面板先用後者，但掛勾（hook.cmd 只讀 python.txt）還指著不能用的那一份。
  // 帶回去讓頁面照實說；這裡只讀不寫，python.txt 要到第 1 步的「修好」才會換
  const hooksBad = ownBad ? { hooksBad: ownBad } : {}
  for (const tag of copies()) {
    const c = copyOf(tag, pin)
    if (!c) continue
    if (!fresh && kept?.path === c.path && kept.sig === c.sig) return tri(true, null, { path: c.path, version: pin.version, pin, ...hooksBad })
    const p = await probe(c.path, pin)
    if (p.ok === true) { kept = { ...c, version: pin.version }; return tri(true, null, { path: c.path, version: pin.version, pin, ...hooksBad }) }
    failed.push(p.raw); log('python-not-usable', { tag, raw: p.raw })
  }
  kept = null
  // python.txt 記的那一份不能用、也沒有別的可以頂：說是哪一份不能用，再提下載（下載好之後兩邊都會改用新的那一份）
  if (ownBad) return tri(null, '這台原本用的 Python 現在不能用', { raw: failed[0] ?? ownBad.raw, pin, broken: true, own: true, noted: ownBad.path })
  return failed.length ? tri(null, '這台有討論室的 Python，但它現在跑不起來，或回答的不是它自己', { raw: failed[0], pin, broken: true })
    : tri(false, '這台還沒有討論室自己的 Python', { pin })
}

// ── 設定程式的回答：一行 JSON（plugin_setup.py 的合約），只讀最後一行 ──
const STATES = ['done', 'todo', 'waiting', 'stuck', 'blocked']
const STATE_WORDS = { done: '好了', todo: '輪到你', waiting: '等一下', stuck: '卡住了', blocked: '要你決定' }
const said = (state, say, facts = {}, step = null, action = null) => ({ step, state, say, facts, action })
function readAnswer(line) {
  let got
  try { got = JSON.parse(line) } catch { return null }
  if (!isObj(got) || typeof got.say !== 'string' || !STATES.includes(got.state) || !isObj(got.facts)) return null
  if (!(got.action === null || (isObj(got.action) && Array.isArray(got.action.args)))) return null
  if ('lost' in got.facts && typeof got.facts.lost !== 'boolean') return null
  if ('private' in got.facts && !isObj(got.facts.private)) return null
  return got
}
async function runWith(py, args, timeoutMs = T.run) {
  const r = await run(py, ['-I', '-B', SETUP, ...args], { timeoutMs, env: SETUP_ENV })
  const got = r.error || r.timedOut ? null : readAnswer(lastLine(r.stdout))
  if (got) return got
  const raw = r.error ? reasonOf(r) : r.timedOut ? `等了 ${Math.round(timeoutMs / 1000)} 秒沒有回答` : `結束碼 ${r.code}。${tailOf(r.stderr)}`
  log('no-answer', { cmd: args.slice(0, 3), raw })
  // 給人看的那一句只說白話；程式的原始訊息放 facts.raw，卡片收在「詳細」裡
  return said('stuck', r.error ? '設定程式跑不起來。' : r.timedOut ? `設定程式等了 ${Math.max(1, Math.round(timeoutMs / 1000))} 秒沒有回答。` : '設定程式沒有好好回答。', { lost: true, raw })
}
const statusArgs = ctx => ['status', '--side', SIDE, ...(ctx.thread ? ['--session', ctx.thread] : []), ...(ctx.project.ok === true ? ['--project-dir', ctx.project.dir] : [])]
const LOST_ACTION = '這一步可能已經做完了，所以沒有再跑一次；下面是重新查到的現況：'
const LOST_LOOK = '這次沒看完，什麼都沒有改；再按一次看。'
const TOO_SLOW = '檢查花的時間太久，先停在這裡（後面的還沒看）。按「重新檢查」再看一次。'
const isLost = a => a.facts.lost === true || Array.isArray(a.facts.lost_action)
/** 只看不做的指令：回答掉了也確定什麼都沒改，不用再問現況。 */
const looksOnly = args => args[0] === 'room-status' || (['manager', 'removal'].includes(args[0]) && !args.includes('--confirm') && !args.includes('--tidy-commands'))
/** 這一次工具呼叫還剩多少時間：讀和查是 T.call，確定過的工作整件是 T.job。 */
const leftOf = ctx => (ctx.until ? ctx.until - Date.now() : Infinity)
/** 一步自己的時限，但不超過整件剩下的時間：總時限用完之後，後面的步驟馬上算成「等太久」，不再各等一輪。 */
const within = (ctx, ms) => Math.max(1, Math.min(ms, leftOf(ctx)))
/** 每一次叫設定程式都走這裡。回答掉了絕不重跑原本那一條：丟掉記住的 Python、重新找，只問一次唯讀的 status。 */
async function runSetup(ctx, args, timeoutMs = T.run) {
  if (leftOf(ctx) < T.spare) return said('stuck', TOO_SLOW, { stay: true, slow: true }) // 時間用完了：這一條沒有跑（連 Python 都不再試跑）
  const py = await findPython()
  if (py.ok !== true) return pythonOffer(py)
  if (leftOf(ctx) < T.spare) return said('stuck', TOO_SLOW, { stay: true, slow: true })
  const got = await runWith(py.path, args, Math.min(timeoutMs, leftOf(ctx)))
  if (got.facts.lost !== true) return got
  kept = null
  if (looksOnly(args)) return { ...got, say: `${got.say}${LOST_LOOK}` }
  if (leftOf(ctx) < T.spare) return got // 快到這次呼叫的上限：不再多問，照「沒有回答」回
  const again = await findPython(true)
  if (again.ok !== true) return { ...pythonOffer(again), facts: { ...pythonOffer(again).facts, lost_action: args.slice(0, 2) } }
  if (leftOf(ctx) < T.spare) return got
  const status = await runWith(again.path, statusArgs(ctx), Math.min(T.run, leftOf(ctx)))
  if (status.facts.lost === true) return got
  if (args[0] === 'status') return status
  return { ...status, state: 'stuck', say: `${got.say.trim()} ${LOST_ACTION}${status.say}`, facts: { ...status.facts, stay: true, lost_action: args.slice(0, 2), raw: got.facts.raw } }
}

// ── 沒有 Python：第 1 步先下載 ──
// 貼給 Codex 的那一句要帶著原因：只打 $dcroom-setup 的話，技能會先請人回來開面板
const PASTE = '$dcroom-setup 面板卡住了，請在對話裡帶我做'
const PASTE_NOTE = `面板一直過不去時，把「${PASTE}」貼給 Codex，由它在對話裡一步一步帶你做。`
const FETCH_FAILED = {
  net: '連不上 python.org', mismatch: '下載的檔案和官方的不一樣，沒有用它', unpack: '解壓縮失敗', place: '共用資料夾裡建不了這次下載要用的資料夾',
  blocked: '這台電腦不讓這個 Python 執行（可能是 AppLocker 或智慧型應用程式控制）', modules: '下載的 Python 少了討論室要用的部分，或回答的不是它自己，沒有用它',
  finish: '新下載的 Python 收尾時沒有回答，不知道有沒有裝好', pin: '外掛裡記 Python 版本的檔案讀不到，請重新安裝外掛',
  slow: '下載太慢，時限內沒有下載完',
}
const IT_TEXT = '請允許這台電腦連到 www.python.org，並允許執行 %USERPROFILE%\\.ai-room\\python 裡的 python.exe。' // 卡上獨立一格，可以一鍵複製
const getPython = label => ({ id: 'get-python', label, args: [] })
function pythonOffer(py) {
  const pin = py.pin
  if (!pin) return said('stuck', `${py.why}。`, { python: null, private: { offer: false } }, 1)
  // 大小、來源、權限各一列，不擠在一段話裡
  const base = { python: null, python_rows: [['大小', `約 ${pin.size}`], ['來源', 'python.org'], ['管理員權限', '不用'], ['會不會動到別的程式', '不會（你自己裝的 Python 也不會）'], ['移除外掛時', '會一起刪掉']] }
  if (lastFetch) {
    const it = ['net', 'unpack', 'blocked', 'place'].includes(lastFetch.why)
    const end = it ? '可能是公司網路或電腦的管理設定擋住了，可以按「再試一次」；公司電腦可以把下面「給 IT 的話」傳給 IT。'
      : lastFetch.why === 'slow' ? '換一個比較快的網路，再按「再試一次」。'
        : lastFetch.why === 'mismatch' ? '為了安全，設定停在這裡。檔案可能在網路上被換過：換個網路（例如手機熱點）再按「再試一次」；一直這樣，請把這段話給 IT 看。' : '按「再試一次」。'
    return said('stuck', `下載 Python 沒有成功：${lastFetch.say}。${end}`, { ...base, private: { failed: lastFetch.why, version: pin.version }, raw: lastFetch.raw, ...(it ? { it_text: IT_TEXT } : {}) }, 1, getPython('再試一次'))
  }
  // 這台原本用的那一份壞了：下載之後 python.txt 會改記新的那一份，Claude 和 Codex 兩邊的掛勾都跟著換，先講明
  if (py.ok === null && py.own === true) return said('stuck', `${py.why}（${py.noted}）。按「下載 Python」改用討論室自己的一份：下載好之後，Claude 和 Codex 兩邊都會改用它，你原本的 Python 不會被動到。`, { ...base, private: { offer: true, version: pin.version, broken: true, own: true }, raw: py.raw }, 1, getPython(`下載 Python（${pin.size}）`))
  if (py.ok === null) return said('stuck', `${py.why}。按「重新下載 Python」換一份新的。`, { ...base, private: { offer: true, version: pin.version, broken: true }, raw: py.raw }, 1, getPython(`重新下載 Python（${pin.size}）`))
  return said('todo', '討論室在每台電腦都用一份自己的 Python，這台還沒有。要幫你下載嗎？', { ...base, private: { offer: true, version: pin.version } }, 1, getPython(`下載 Python（${pin.size}）`))
}
const offersPython = a => a?.action?.id === 'get-python' && a.facts.python === null
// 狀態、常駐小程式、移除這三格沒有下載 Python 的按鈕（它在設定那一格）：不照搬「要幫你下載嗎？」，只說看不到什麼、去哪裡下載
const noPythonSay = what => `這台沒有能用的討論室 Python，設定程式跑不起來，所以現在看不到${what}。要下載 Python，按「回設定」。`
const NO_PYTHON_SAY = { status: noPythonSay('這台的狀態'), manager: noPythonSay('常駐小程式的狀況'), removal: noPythonSay('有什麼可以移除') }

// ── 這次呼叫是哪個對話、哪個專案 ──
const SESSION = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/ // 跟 plugin_life.py 的 SESSION_ID 一樣
const NO_THREAD = '沒有收到這個對話的代號，所以不做。請關掉這一頁，從對話的「開新分頁」再打開一次。'
const STALE = '這個按鈕不是這個對話目前畫面上的（畫面可能是舊的，或是別的對話的）。按「重新檢查」再試。'
const sessions = new Map(), codes = new Map(), jobs = new Map()
const newSession = () => ({ manager: null, botMade: false, buttons: new Map(), links: new Map(), slotIds: {}, finished: null, flow: null, standing: null,
  hooks: null, lastSetup: null, managerAns: null, removal: null, removalLeft: null, started: null, job: null })
function ctxOf(meta) {
  const id = meta?.threadId, thread = typeof id === 'string' && SESSION.test(id) ? id : null
  if (thread && !sessions.has(thread)) { if (sessions.size >= 200) sessions.delete(sessions.keys().next().value); sessions.set(thread, newSession()) }
  const said_ = thread ? tri(true) : typeof id === 'string' && id ? tri(null, '收到的對話代號樣子不對，面板不敢用它') : tri(false, 'Codex 沒有告訴面板這是哪個對話')
  return { thread, threadSaid: said_, session: thread ? sessions.get(thread) : newSession(), project: projectOf(meta) }
}
/** 這個對話的專案資料夾：Codex 給的 file:/// 網址。拿不到或不是本機存在的資料夾，就是「沒確認」，不拿家目錄代填。 */
function projectOf(meta) {
  const raw = meta?.['codex/sandbox-state']?.sandboxCwd
  if (typeof raw !== 'string' || !raw) return tri(null, 'Codex 沒有告訴面板這個對話的專案資料夾', { dir: null })
  let dir
  try {
    const u = new URL(raw)
    if (u.protocol !== 'file:' || u.host) throw new Error('不是本機的 file:/// 網址')
    dir = fileURLToPath(u)
  } catch (e) { return tri(null, 'Codex 給的專案資料夾位置看不懂', { dir: null, raw: cause(e) }) }
  if (!/^[A-Za-z]:[\\/]/.test(dir)) return tri(false, '專案資料夾不在這台電腦的磁碟上', { dir: null })
  try { if (!statSync(dir).isDirectory()) return tri(false, 'Codex 給的專案位置不是資料夾', { dir: null }) } catch (e) { return tri(e?.code === 'ENOENT' ? false : null, e?.code === 'ENOENT' ? 'Codex 給的專案資料夾現在不在了' : '專案資料夾讀不到', { dir: null, raw: cause(e) }) }
  return tri(true, null, { dir })
}

// ── 掛勾：「已信任」和「這個專案有沒有啟用」分開，各自三態 ──
const HOOK_WORDS = { trusted: '已信任', untrusted: '還沒信任', modified: '內容變了，要重新審查', disabled: '停用中', missing: '這個專案沒有載入它（專案關掉了掛勾，或 Codex 裡沒有它）', unknown: '查不到' }
const HOOK_NOTE = '掛勾是讓對話在回合結束後待命、被 Discord 的訊息叫醒用的：沒信任或停用時，這個專案的對話叫不醒。' +
  '外掛更新後，Codex 會要你重新信任掛勾：到 Codex 的設定 → 掛勾 → discord-ai-room 看一遍再按信任。這要在 Codex 的設定裡按，面板不會替你按。'
const HOOK_BUSY = /took too long|TimeoutError|TimeoutExpired/ // 設定程式的原話：不是壞了，是這次等不到回答（plugin_setup.py 的 HOOK_SLOW 和逾時）
const HOOK_JOBS = { Stop: '回合結束後待命（被叫醒靠它）', PostToolUse: '工作中看到收件提示', Interrupt: '處理取消' } // 給人看的說法，不用程式裡的名字
const HOOK_LATER = '掛勾要等第 1 步做完才查得到'
const HOOK_WHERE = '要讓這個專案的對話被叫醒，到 Codex 的設定 → 掛勾 → discord-ai-room 看它們的狀態'
const HOOK_STEP8 = '最上面「環境和掛勾」那一格有要處理的掛勾：掛勾停用或還沒信任時，這個對話不會進入待命，叫醒測試會一直停在「等一下」。'
/** 設定程式有沒有真的看了這個專案的掛勾：面板給了專案資料夾，而且它說看得了。沒給的時候它看的是家目錄，那不算。 */
function lookedAt(project, facts) {
  const seen = facts?.codex_hooks_project
  return project.ok === true && (!isObj(seen) || (seen.given === true && seen.found === true))
}
function hooksOf(project, facts, early = false) {
  const map = k => (isObj(facts?.[k]) ? Object.entries(facts[k]).filter(([, v]) => typeof v === 'string') : [])
  const jobs = list => list.map(([n]) => HOOK_JOBS[n] ?? n).join('、')
  const words = map('codex_hooks'), live = ['trusted', 'untrusted', 'modified']
  // 新的設定程式把「信任」和「啟用」分開回；舊的只有一個字（停用時看不到信任），從那個字推
  const trust = map('codex_hooks_trust').length ? map('codex_hooks_trust') : words.map(([n, v]) => [n, live.includes(v) ? v : 'unknown'])
  const on = map('codex_hooks_enabled').length ? map('codex_hooks_enabled') : words.map(([n, v]) => [n, live.includes(v) ? 'yes' : v === 'disabled' ? 'no' : v === 'missing' ? 'missing' : 'unknown'])
  const any = (list, t) => list.some(([, v]) => t(v)), all = (list, t) => list.length > 0 && list.every(([, v]) => t(v))
  // 資料夾看得了（found），設定程式卻問不到 Codex、或讀不懂它的回答：原因它寫在 why（程式的原話），收在「詳細」裡
  const seen = isObj(facts?.codex_hooks_project) ? facts.codex_hooks_project : null
  const asked = typeof seen?.why === 'string' && seen.why ? { raw: seen.why.slice(0, 300) } : {}, cant = !asked.raw ? '' : HOOK_BUSY.test(asked.raw)
    ? '：這次等太久，Codex 還沒回答。電腦忙的時候會這樣，不代表掛勾壞了；等一下按「重新檢查」' : '：設定程式這次問不到 Codex，原因在「詳細」'
  const trusted = !trust.length ? tri(null, '設定程式這次沒有回報掛勾的狀態')
    : any(trust, v => v === 'untrusted' || v === 'modified') ? tri(false, '有掛勾還沒信任，或內容變了要重新審查')
      : all(trust, v => v === 'trusted') ? tri(true)
        : all(trust, v => v === 'missing') ? tri(null, 'Codex 裡找不到這個外掛的掛勾，所以沒有信任狀態可看', asked)
          : !any(trust, v => v === 'unknown') ? tri(null, '有掛勾在 Codex 裡找不到，所以看不到它的信任狀態', asked) // 其餘的已信任、少了的那幾個是 missing：不是「查不到」
            : tri(null, `有掛勾查不到信任狀態${cant}`, asked)
  // 「沒有載入」要跟信任一起看：Codex 裡有（信任查得到）而這個專案沒有，是專案把掛勾關了；兩邊都沒有，是 Codex 裡根本沒有；信任沒問到，就分不出來
  const off = on.filter(([, v]) => v === 'no'), gone = on.filter(([, v]) => v === 'missing'), trustOf = n => trust.find(([t]) => t === n)?.[1]
  const goneWhy = () => (gone.every(([n]) => live.includes(trustOf(n))) ? `這個專案沒有載入這些掛勾，Codex 裡卻有：是這個專案把掛勾（或這個外掛）關掉了：${jobs(gone)}。要讓這個專案的對話被叫醒，要在這個專案把它打開`
    : gone.every(([n]) => trustOf(n) === 'missing') ? `Codex 裡找不到這個外掛的這些掛勾（不只是這個專案）：${jobs(gone)}。外掛可能沒有裝好，或 Codex 還沒重新載入：重開 Codex 再按「重新檢查」`
      : `這個專案沒有載入這些掛勾：${jobs(gone)}。是這個專案把它們關掉了，還是 Codex 裡根本沒有，這次沒查到${asked.raw ? '（原因在「詳細」）' : ''}`)
  const looked = lookedAt(project, facts)
  const enabled = project.ok !== true ? tri(null, `本專案未確認：${project.why}`)
    : !looked ? tri(null, '本專案未確認：設定程式看不了這個專案資料夾', { raw: String(facts.codex_hooks_project.why ?? '').slice(0, 200) })
      : !on.length ? tri(null, '設定程式這次沒有回報掛勾的狀態')
        : off.length ? tri(false, `這個專案有掛勾停用了：${jobs(off)}。${HOOK_WHERE}${gone.length ? `。另外，${goneWhy()}` : ''}`, gone.length ? asked : {})
          : gone.length ? tri(false, goneWhy(), asked)
            : all(on, v => v === 'yes') ? tri(true) : tri(null, `查不到這個專案的掛勾有沒有啟用${cant}`, asked)
  // later：第 1 步做完之前設定程式不回掛勾，那不是「沒查到」，是還沒到那一步
  return { trusted, enabled, project, events: looked ? words.map(([name, state]) => ({ name, state, word: HOOK_WORDS[state] ?? HOOK_WORDS.unknown })) : [], note: HOOK_NOTE,
    later: early && !trust.length && !on.length ? HOOK_LATER : null }
}

// ── 連結：只取出編號；看不懂就回固定的話（跟 plugin_setup.py 的 parse_guild_link 同一套樣本）──
const DISCORD_HOST = '(?:https?://)?(?:(?:www|ptb|canary)\\.)?discord(?:app)?\\.com'
const CHANNEL_LINK = new RegExp(`^${DISCORD_HOST}/channels/([^/?#\\s]+)(?:/([^/?#\\s]+))?(?:/([^/?#\\s]+))?/?(?:[?#]\\S*)?$`, 'i')
const INVITE_LINK = new RegExp(`^(?:https?://)?(?:(?:www\\.)?discord\\.gg/|${DISCORD_HOST}/invite/)\\S+$`, 'i')
const DISCORD_ID = /^[0-9]{17,20}$/
const LINK_PROBLEMS = {
  empty: '沒有貼到東西。在 Discord 左邊的伺服器圖示上按右鍵，選「複製伺服器 ID」（或進一個頻道、按右鍵「複製連結」），回來貼上。',
  invite: '這是邀請別人進伺服器的連結（discord.gg/…），看不出是哪個伺服器。請在伺服器裡的頻道按右鍵「複製連結」，或在伺服器圖示上按右鍵「複製伺服器 ID」。',
  dm: '這是私人訊息的連結，不是伺服器的。請到你建的伺服器裡，在頻道上按右鍵「複製連結」。',
  bot_invite: '這是邀請機器人的連結（oauth2），不是伺服器的連結。請在伺服器裡的頻道上按右鍵「複製連結」。',
  portal: '這是 Developer Portal 的網址（應用程式的頁面），不是伺服器的。請回 Discord，在伺服器裡的頻道上按右鍵「複製連結」。',
  other_site: '這不是 Discord 的連結。請在 Discord 伺服器裡的頻道上按右鍵「複製連結」，回來貼上。',
  bad_link: '這個 Discord 連結裡找不到伺服器的編號。請在伺服器裡的頻道上按右鍵「複製連結」再貼。',
  bad_id: '這串數字不像 Discord 的伺服器 ID（應該是 17 到 20 位數字），可能只複製到一部分。再複製一次。',
  junk: '看不懂貼上的東西。請貼伺服器的連結（https://discord.com/channels/…）或伺服器 ID（17 到 20 位數字）。',
}
const CHANNEL_PROBLEM = '看不懂要用的頻道。請在那個頻道上按右鍵「複製連結」（或「複製頻道 ID」）再貼。'
function parseLink(pasted) {
  const text = String(pasted ?? '').trim().replace(/^[<>"']+|[<>"']+$/g, '').trim()
  const no = problem => ({ guild: null, channel: null, problem, bare: false })
  if (!text) return no('empty')
  if (/^[0-9]+$/.test(text)) return DISCORD_ID.test(text) ? { guild: text, channel: null, problem: null, bare: true } : no('bad_id')
  if (INVITE_LINK.test(text)) return no('invite')
  const m = CHANNEL_LINK.exec(text)
  if (m) {
    const [guild, channel] = [m[1] ?? '', m[2] ?? '']
    if (guild.toLowerCase() === '@me') return no('dm')
    if (!DISCORD_ID.test(guild)) return no('bad_link')
    return { guild, channel: DISCORD_ID.test(channel) ? channel : null, problem: null, bare: false }
  }
  if (new RegExp(`^${DISCORD_HOST}/(?:api/)?oauth2/`, 'i').test(text)) return no('bot_invite')
  if (new RegExp(`^${DISCORD_HOST}/developers`, 'i').test(text)) return no('portal')
  if (new RegExp(`^${DISCORD_HOST}(?:/|$)`, 'i').test(text)) return no('bad_link')
  if (/^(?:https?:\/\/|www\.)\S+$/i.test(text) || /^[\p{L}\p{N}_-]+(?:\.[\p{L}\p{N}_-]+)+\/\S*$/u.test(text)) return no('other_site')
  return no('junk')
}
function linkArgs(what, pasted) { // 給設定程式的參數（只有編號），或要顯示的那句話
  const got = parseLink(pasted)
  if (what === 'guild') return got.guild ? ['do', 'guild', `--guild-id=${got.guild}`, '--side', SIDE] : LINK_PROBLEMS[got.problem ?? 'junk'] ?? LINK_PROBLEMS.junk
  if (got.channel) return ['do', 'channel', `--channel-id=${got.channel}`, `--in-guild=${got.guild}`, '--side', SIDE]
  if (got.guild && got.bare) return ['do', 'channel', `--channel-id=${got.guild}`, '--side', SIDE]
  return CHANNEL_PROBLEM
}

// ── 設定程式給的按鈕：只認得這幾種樣子，其餘不放上去 ──
const DO_WHAT = new Set(['begin', 'token-window', 'guild', 'channel', 'confirm-owner', 'start', 'switch-bot', 'relay-ask', 'relay-check', 'keep', 'repoint'])
function safeArgv(v) {
  if (!Array.isArray(v) || !v.length || v.length > 24) return false
  if (!v.every(x => typeof x === 'string' && x.length <= 300 && !/[\0-\x1f]/.test(x) && !TOKEN_LIKE.test(x))) return false
  if (!['check', 'do', 'manager', 'removal'].includes(v[0]) || (v[0] === 'do' && !DO_WHAT.has(v[1]))) return false
  const i = v.indexOf('--side')
  return i < 0 || v[i + 1] === SIDE
}
const MANAGER_COMMANDS = [['check', '--step', '5'], ['check', '--flow', 'second'], ['do', 'confirm-owner'], ['do', 'start']]
function withManager(args, on) { // 這幾個指令的結果跟「這台兼不兼跑常駐小程式」有關
  const bare = args.filter(a => a !== '--with-manager')
  if (!MANAGER_COMMANDS.some(c => c.every((w, i) => bare[i] === w))) return [...args]
  return on ? [...bare, '--with-manager'] : bare
}
const managerSaid = a => (typeof a?.facts?.manager_default === 'boolean' ? a.facts.manager_default : a?.facts?.manager === true)
const managerOn = s => s.manager ?? managerSaid(s.lastSetup)
const isAction = a => isObj(a) && typeof a.id === 'string' && /^[a-z0-9-]{1,40}$/.test(a.id) && typeof a.label === 'string' && Array.isArray(a.args) && a.args.every(x => typeof x === 'string')
const actionsOf = v => (Array.isArray(v) ? v.filter(isAction) : [])
const rowsOf = v => (Array.isArray(v) ? v.filter(r => Array.isArray(r) && r.length === 2 && r.every(x => typeof x === 'string')) : [])
const JOIN_ASK = { field: 'label', label: '名牌（可不填，用預設的）：', placeholder: '例如 Codex-專案名', required: false }
function classify(a) {
  if (!isAction(a)) return null
  const v = a.args, base = { name: a.id, label: a.label.slice(0, 60) }
  if (a.id === 'get-python' && !v.length) return { ...base, kind: 'do', plan: { how: 'get-python' } }
  if (!safeArgv(v)) return null
  if (a.id === 'join-room') return { name: 'join-and-start', label: '登記並啟動', kind: 'do', plan: { how: 'join' }, ask: JOIN_ASK }
  if (v[0] === 'check') {
    if (v.includes('--watch') || v.includes('--watching')) return null
    const i = v.indexOf('--step'), step = i >= 0 ? Number(v[i + 1]) : v[v.indexOf('--flow') + 1] === 'second' ? 'second' : null
    if (step !== 'second' && ![1, 2, 4, 5, 6, 7, 8].includes(step)) return null
    if (v.includes('--resend') || v.includes('--again')) return { ...base, kind: 'do', plan: { how: 'backend', argv: v } } // 會再送一則訊息
    return { ...base, kind: 'check', call: { tool: 'dcroom_check', args: { step } } }
  }
  if (v[0] === 'do') return { ...base, kind: 'do', plan: v[1] === 'start' ? { how: 'start' } : v[1] === 'repoint' ? { how: 'repoint' } : { how: 'backend', argv: v } }
  const acts = v.includes('--confirm') || v.includes('--tidy-commands')
  if (acts) return { ...base, kind: 'do', plan: { how: 'backend', argv: v, slot: v[0] === 'manager' ? 'manager' : 'removal' } }
  return { ...base, kind: 'view', pick: true, argv: v }
}

// ── 畫面 ──
const STEP_TITLES = ['裝外掛', '建 Discord 伺服器', '建機器人', '輸入機器人金鑰', '邀機器人進伺服器', '建頻道和名冊、認你本人', '登記這個對話', '啟動和驗收']
const SECOND_STEP6 = '讓機器人看得到 #ai-room'
const TO_DO = {
  1: '按「開始設定」，把程式放進共用資料夾。',
  2: '按「開 Discord」建一個自己的伺服器（已經有就跳過），在伺服器的頻道上按右鍵「複製連結」，貼到下面。',
  3: '按「開開發者網站」→ New Application 建一個應用程式（真人驗證要你自己點），照下面三項設好，再按「建好了」。',
  4: '在 Bot 頁按 Reset Token、Copy，再按「打開金鑰視窗」，貼進跳出來的小視窗（只顯示 *）。金鑰不經過這一頁，也不經過這個對話。',
  5: '按「打開邀請連結」，在 Discord 的頁面按「授權」，再按下面的檢查按鈕。',
  6: '按「建 #ai-room 頻道」，到那個頻道打 !我 送出；面板問你時按「是我」。',
  7: '按「登記並啟動」：這個對話會登記進討論室，接著啟動收件程式。',
  8: '在這個對話隨便送一句話，等它回完。這一輪結束後，面板會送一則測試訊息，確認這個對話被叫醒。',
}
// 「要做的事」要跟卡上的按鈕和現況對得上：同一步在不同狀態說的話不一樣
const SECOND_TO_DO6 = '讓這一邊的機器人看得到 #ai-room：照下面說的做，好了按「再檢查」。'
const WINDOW_TO_DO = '在 Bot 頁按 Reset Token、Copy，貼進已經開著的金鑰視窗（只顯示 *），按那個視窗的「確定」。金鑰不經過這一頁，也不經過這個對話。'
const WINDOW_NOTE = '金鑰視窗已經開著，可能在 Codex 視窗後面：到工作列找「Discord AI 討論室：機器人金鑰」。15 分鐘沒用會自己關，關了這裡會再出現「打開金鑰視窗」。'
const START_TO_DO = '按下面的啟動按鈕。', START_PICK_TO_DO = '選這台要不要兼跑常駐小程式，再按下面的啟動按鈕。'
const WOKEN_TO_DO = '測試已經送出：讓這個對話閒著，等它自己醒來，不用再送話。'
// 面板把按鈕改了名字的地方，同一張卡上的話也由面板自己寫（設定程式的原話叫人按的是原本的名字，這一頁沒有那個按鈕）
const JOIN_SAY = '按「登記並啟動」：這個對話會自己取一個名牌登記（也可以在下面自己填），接著啟動收件程式；之後在 Discord 打 @名牌 就叫得醒它。'
// 第 3 步是面板自己的，設定程式這時說的是第 4 步的話（叫人按「打開金鑰視窗」，這張卡上還沒有那個按鈕）
const BOT_SAY = '機器人要你自己在 Discord 的開發者網站建，面板看不到你建了沒：建好後按「建好了」，下一步再輸入它的金鑰。'
// 第 8 步的叫醒測試是對第 7 步登記的那個對話做的。開這一頁的是另一個對話時，不能叫人「在這個對話」送話
const ELSE_TO_DO = who => `叫醒測試是對第 7 步登記的那個對話（${who}）做的，不是這個對話：到那個對話隨便送一句話，等它回完。`
const ELSE_WOKEN_TO_DO = who => `測試已經送給第 7 步登記的那個對話（${who}），不是這個對話：讓那個對話閒著，等它自己醒來。`
const ELSE_NOTE = who => `這一步的叫醒測試是對第 7 步登記的那個對話（${who}）做的，不是開這一頁的這個對話：要送的那一句話請到那個對話送，在這裡送沒有用。`
const ELSE_JOIN = '要改成測這個對話，按「登記並啟動」：這個對話會登記進討論室，之後的叫醒測試就改成對它做。'
const ELSE_AIM = '這個對話也登記著。要改成測這個對話，按「改成測這個對話」。'
const PYTHON_TO_DO = '按下面的按鈕下載討論室自己的 Python：設定程式要用 Python，這台還沒有能用的。下載好就接著按「開始設定」。'
const PYTHON_AGAIN_TO_DO = '按「再試一次」重新下載。', PYTHON_NEW_TO_DO = '按下面的按鈕換一份新的 Python。'
const PYTHON_OWN_TO_DO = '按下面的按鈕下載討論室自己的 Python，取代原本那一份。' // python.txt 記的那一份（這台原本的）不能用了
// 設定完成、討論室用的是這台原本的 Python（python.txt 寫的那一份，能用）：照常顯示，多一句提醒和一顆按鈕
const SWITCH_LABEL = '改用討論室自己的 Python'
const OWN_NOTE = path => `討論室現在用的是這台原本的 Python（${path}）。那一份被更新、搬走或移除時，掛勾和收件程式會跟著不能用。按「${SWITCH_LABEL}」，掛勾、開機捷徑、排程和兩邊的收件程式會一起換過去；你原本的 Python 不會被動到。`
const SWITCH_BUSY = `討論室自己的 Python 已經準備好了，但 python.txt 正在被使用，掛勾還沒換過去；開機捷徑、排程和收件程式都沒有動。等一下再按一次「${SWITCH_LABEL}」（不會重新下載）。`
const SWITCH_UNREAD = `討論室自己的 Python 準備好了，但讀回 python.txt，掛勾還不是用它；開機捷徑、排程和收件程式都沒有動。再按一次「${SWITCH_LABEL}」（不會重新下載）。還是一樣的話，可能是另一邊的外掛版本太舊、讀不懂新的寫法：先把那一邊更新，再按。`
const REPOINT_LATER = '這一次剩的時間不夠把開機捷徑、排程和收件程式換完，所以還沒動它們。按「把這幾處也換過去」接著換（卡上沒有這一顆，表示沒有東西要換）。'
function todoOf(step, a, flow, leave, other = null) {
  const f = a.facts
  if (step === 6 && flow === 'second') return SECOND_TO_DO6
  if (step === 4 && f.window_open === true) return WINDOW_TO_DO
  if (step !== 8) return TO_DO[step] ?? ''
  if (a.action?.id === 'start') return f.can_manager === true ? START_PICK_TO_DO : START_TO_DO
  if (a.state !== 'waiting' || leave) return '' // 卡住了、或要按別的按鈕：讓「面板說」講
  if (other) return f.wake_sent === true ? ELSE_WOKEN_TO_DO(other) : ELSE_TO_DO(other)
  return f.wake_sent === true ? WOKEN_TO_DO : TO_DO[8]
}
const WAKE_NOTES = ['請在這個對話隨便送一句話（例如「好」），等它回完：這一輪結束後，叫醒測試才會送出，這個對話應該會自己醒來。',
  '萬一這個對話看起來一直沒結束、你打的字送不進去，按 Codex 的停止鍵就好。']
const STUCK_TURN = '這個對話現在登記著，收件程式卻沒有在跑：這個對話下一輪結束時可能一直等 Discord、你打的字送不進去，那時按 Codex 的停止鍵。不想等可以按「退出登記」。'
const UNSURE_TURN = '這個對話現在登記著，收件程式卻沒確認起來：這個對話下一輪結束時可能一直等 Discord、你打的字送不進去，那時按 Codex 的停止鍵。不想等可以按「退出登記」。'
const TEST_NOTE = '測試用的替身在跑：這一頁的結果不是真的（正式環境不會出現這一句）。'
const NO_THREAD_NOTE = '沒有收到這個對話的代號：這一頁只能看，按鈕都不會做事。'
const LINK_START = { discord: 'https://discord.com/app', portal: 'https://discord.com/developers/applications', python: 'https://www.python.org/downloads/windows/',
  invite: 'https://discord.com/oauth2/authorize?', room: 'https://discord.com/channels/' }
const URL_SHAPE = /^https:\/\/[A-Za-z0-9.-]+\/[A-Za-z0-9/?&=%_.:+~@-]*$/ // 沒有空白、引號、逗號
const okUrl = (which, url) => typeof url === 'string' && url.length <= 600 && URL_SHAPE.test(url) && Object.hasOwn(LINK_START, which) &&
  (['invite', 'room'].includes(which) ? url.startsWith(LINK_START[which]) : url === LINK_START[which])
const word = v => (typeof v === 'string' ? v : typeof v === 'number' ? String(v) : '')
const yesNo = (v, yes, no) => (v === true ? yes : v === false ? no : '')
const words = v => (Array.isArray(v) ? v.filter(x => typeof x === 'string').join('、') : '')
function roomOf(f) {
  if (typeof f.channel_link === 'string' && f.channel_link.startsWith(LINK_START.room)) return f.channel_link
  const [g, c] = [word(f.guild), word(f.channel)]
  return DISCORD_ID.test(g) && DISCORD_ID.test(c) ? `${LINK_START.room}${g}/${c}` : null
}
function shownStep(a, made, flow) { // 第 3 步沒有後端檢查：第 4 步還沒東西時，先顯示第 3 步
  if (!a || typeof a.step !== 'number') return null
  const f = a.facts, problems = Array.isArray(f.problems) ? f.problems.length : 0
  if (a.step === 4 && a.state === 'todo' && !made && f.ok !== true && f.window_open !== true && !problems) return 3
  if (a.step === 6 && flow === 'second' && typeof f.invite_url === 'string') return 5
  return a.step
}
function factRows(step, a) {
  const f = a.facts, rows = [], add = (l, v) => { if (v) rows.push([l, v]) }, obj = v => (isObj(v) ? v : {})
  if (step === 1) {
    add('Python', word(obj(f.python).version)); add('共用資料夾', word(obj(f.shared).room))
    add('做法', f.flow === 'first' ? '從頭建 Discord 討論室' : f.flow === 'second' ? '沿用這台已經設定好的' : '')
  } else if (step === 2) add('伺服器 ID', word(f.guild))
  else if (step === 3) { add('安裝連結（Installation → Install Link）', 'None'); add('公開機器人（Bot → Public Bot）', '關'); add('讀訊息內容（Bot → Message Content Intent）', '開') }
  else if (step === 4) { add('金鑰視窗', yesNo(f.window_open, '開著', '關著')); add('機器人 ID', word(f.bot_id)); add('金鑰', f.ok === true && f.token_saved === true ? '檢查過、加密存好了' : '') }
  else if (step === 5) { add('伺服器', word(f.guild_name) || word(f.guild)); add('機器人在伺服器裡', yesNo(f.in_guild, '是', '還沒')); add('要給的權限', words(f.needs)); add('還少', words(f.missing)) }
  else if (step === 6) { add('頻道', roomOf(f) ?? word(f.channel)); add('名冊討論串', word(f.roster)); add('打 !我 的人', word(obj(f.claim).name)); add('擁有者', word(f.owner))
    add('機器人看得到頻道', f.sees_channel === true ? '是' : a.action?.id === 'check-second' ? '還沒' : ''); add('幫忙加的', f.added_by === 'claude' ? 'Claude 那一邊的機器人' : '') }
  else if (step === 7) add('名牌', word(f.label) && `@${word(f.label)}`)
  else if (step === 8) {
    add('開機自動啟動', yesNo(f.shortcut, '已設', '還沒')); add('收件程式', yesNo(f.collector_running ?? f.collecting, '在跑', '沒在跑'))
    if (f.wake_sent === true) {
      add('送達收件匣', yesNo(f.delivered, '是', '還沒')); add('被讀到', yesNo(f.read, '是', '還沒')); add('已要求喚醒', yesNo(f.woke, '是（叫醒紀錄寫著這則測試）', '還沒看到'))
      add('喚醒後看到對話活動', f.active_after_wake === true ? '是（不一定是喚醒開的那一輪）' : f.woke === true ? '要在桌面上看' : '還沒')
    }
    add('自己再試（可不做）', word(f.extra) && `在 #ai-room 打「${word(f.extra)}」`)
  }
  return rows
}
// 啟動常駐程式的結果（設定程式的 start_facts）。三件事分開說，不混在一起：
//   試過哪些方式（start_tried）：一步一列。unknown 是「送出了、還沒看到起來」或「看不出是誰帶的」，不是失敗
//   這次走哪一條路（started_by）：只是路線。排程和直接啟動這兩條，說的可能是還沒起來的程式；有沒有起來看「收件程式」那一列和卡片的狀態
//   停了之後會不會回來（comes_back）：直接啟動時才有，都是現在查到的，不是保證
const START_FACTS = ['start_tried', 'started_by', 'helper_started_by', 'started_say', 'comes_back']
const PROGRAM = { program: '收件程式', helper: '常駐小程式' }
const TRIED_BY = { task: '工作排程器', shell: '「啟動」資料夾的捷徑', direct: '在 Codex 底下直接啟動' }
function triedWord(t) {
  if (t.result === 'yes') return '這一步帶起來了'
  if (t.result === 'no') return t.up === 'yes' ? '不是這一步帶起來的（那時候程式已經在跑）' : '這一步沒有帶起來'
  return t.up === 'yes' ? '程式在跑，看不出是不是這一步帶起來的（不算失敗）' : '已經送出，那時候還沒看到它起來（不算失敗）'
}
const ROUTE = { task: '交給 Windows 的工作排程器', shell: '交給 Windows 開「啟動」資料夾的捷徑', direct: '在 Codex 底下直接啟動（Codex 關掉它會跟著停）', unknown: '看不出來' }
const routeRow = name => `${name}這次的啟動方式（不代表已經起來）`
const BACK_TASK = { yes: '會（排程開著，通常幾分鐘內）', no: '不會（排程現在沒有開著）', unknown: '查不到' }
const BACK_LINK = { yes: '會', no: '不會（「啟動」資料夾裡沒有設定放的捷徑）', other: '不會啟動這一個（那個捷徑啟動的是另一個程式）', unknown: '查不到（捷徑現在讀不到）' }
const BACK_COLLECTOR = { yes: '會（收件程式在跑時，約 5 分鐘內）', no: '不會（收件程式沒在跑，或常駐小程式不是設在 Codex 這一邊）', unknown: '查不到' }
/** comes_back 說的是哪一個程式：Codex 的常駐小程式才有 collector 那一項；不然就是直接啟動的那一個。 */
const backName = f => ('collector' in f.comes_back || (f.started_by !== 'direct' && f.helper_started_by === 'direct') ? PROGRAM.helper : PROGRAM.program)
function startRows(f) {
  const rows = [], tried = Array.isArray(f.start_tried) ? f.start_tried.filter(isObj) : []
  for (const t of tried) rows.push([`啟動時試過（${PROGRAM[t.what] ?? PROGRAM.program}）：${TRIED_BY[t.by] ?? '別的方式'}`, triedWord(t)]) // 一步一列
  if (Object.hasOwn(ROUTE, f.started_by)) rows.push([routeRow(PROGRAM.program), ROUTE[f.started_by]])
  if (Object.hasOwn(ROUTE, f.helper_started_by)) rows.push([routeRow(PROGRAM.helper), ROUTE[f.helper_started_by]])
  if (isObj(f.comes_back)) {
    const name = backName(f), back = f.comes_back
    if (Object.hasOwn(BACK_TASK, back.task)) rows.push([`${name}停了之後：工作排程器會不會叫它起來`, BACK_TASK[back.task]])
    if (Object.hasOwn(BACK_LINK, back.shortcut)) rows.push([`${name}停了之後：下次登入 Windows 會不會自己啟動`, BACK_LINK[back.shortcut]])
    if (Object.hasOwn(BACK_COLLECTOR, back.collector)) rows.push([`${name}停了之後：Codex 的收件程式會不會叫它起來`, BACK_COLLECTOR[back.collector]])
  }
  return rows
}
/** 設定程式照現況寫的話（started_say）原樣用。它沒寫、卻是直接啟動時，面板只說確定的事：不保證它會回來，也不叫人去按這張卡上沒有的按鈕。 */
function startNote(f) {
  if (typeof f.started_say === 'string' && f.started_say) return f.started_say
  const name = f.started_by === 'direct' ? PROGRAM.program : f.helper_started_by === 'direct' ? PROGRAM.helper : null
  if (!name) return null
  return `${name}這次是在 Codex 底下直接啟動的：Codex 關掉它會跟著停。之後會不會自己回來，${isObj(f.comes_back) ? '看上面「停了之後」那幾列：都是現在查到的，不是保證。' : '設定程式這次沒有說，面板不能確定。'}`
}
/** 啟動卡住或還在等的時候，設定程式把沒成的那幾步的原因放在 raw：跟著啟動的結果一起留（start_raw），卡還沒好之前都收在「詳細」裡。 */
const startFacts = f => ({ ...Object.fromEntries(START_FACTS.filter(k => k in f).map(k => [k, f[k]])),
  ...(typeof (f.start_raw ?? f.raw) === 'string' && (f.start_raw ?? f.raw) && Array.isArray(f.start_tried) ? { start_raw: f.start_raw ?? f.raw } : {}) })
const startRaw = (f, a) => (typeof f.start_raw === 'string' && f.start_raw && a.state !== 'done' ? f.start_raw : null)
const carry = (from, to) => ({ ...to, facts: { ...startFacts(from.facts), ...to.facts } })
/** 啟動的回答才有「是誰帶起來的」；之後每次檢查都沒有。記在這個對話上，第 8 步的卡每次重畫都放回去（不然 5 秒後第一次自動檢查就不見）。 */
function remember(ctx, st) { const kept_ = startFacts(st.facts); ctx.session.started = Object.keys(kept_).length ? kept_ : null }
/** 發給這個對話的按鈕和連結：同一格（slot）只留最新一張卡的，舊的作廢。 */
function issue(ctx, slot, buttons, links) {
  const s = ctx.session, rev = randomUUID().slice(0, 8), ids = [], names = new Set()
  for (const id of s.slotIds[slot] ?? []) { s.buttons.delete(id); s.links.delete(id) }
  const outB = buttons.map(b => {
    let n = b.name
    for (let i = 2; names.has(n); i++) n = `${b.name}-${i}`
    names.add(n)
    const id = `${rev}.${n}`
    s.buttons.set(id, { ...b, slot }); ids.push(id)
    return { id, name: b.name, label: b.label, kind: b.kind, primary: b.primary === true, call: b.kind === 'do' ? null : b.pick ? { tool: 'dcroom_read', args: { view: slot, pick: id } } : b.call, ask: b.ask ?? null }
  })
  const outL = links.map(l => { const id = `${rev}.${l.which}`; s.links.set(id, l.url); ids.push(id); return { id, ...l } })
  s.slotIds[slot] = ids
  return { rev, buttons: outB, links: outL }
}
/** 登記留著、收件程式卻沒確認在跑：這個對話下一輪結束時可能一直等。每次畫卡都從現況重算，不靠上一次工作的結果（按「重新檢查」之後也要在）。 */
function strandedOf(ctx, a) {
  if (!ctx.thread || ![7, 8].includes(a.step) || ['done', 'waiting'].includes(a.state) || a.facts.collector_running === true) return false
  const got = entryOf(ctx.thread)
  return got.ok !== true || got.entry !== null // 名冊讀不到時當作還登記著
}
/** 第 8 步的叫醒測試是對設定進度記著的那個對話（第 7 步登記的）做的。開這一頁的是另一個對話、而那一個還在名冊上時，回它給人看的名字；不然 null。
 *  （那一個已經不在名冊上時，設定程式說的是「先做第 7 步」，走 backTo7 原本那條路。） */
function aimedElsewhere(ctx, a) {
  const sid = a.facts.session
  if (!ctx.thread || a.step !== 8 || typeof sid !== 'string' || !SESSION.test(sid) || sid === ctx.thread) return null
  const got = entryOf(sid)
  if (got.ok !== true || !got.entry) return null
  const label = word(a.facts.label) || word(got.entry.label)
  return label ? `@${label}` : '名牌查不到'
}
function setupScreen(ctx, a, more = {}) {
  const s = ctx.session, flow = s.flow, noPy = offersPython(a) || (a.step === 1 && a.facts.python === null)
  s.lastSetup = a
  const step = noPy ? 1 : shownStep(a, s.botMade, flow), allDone = s.finished === true && typeof a.step !== 'number' && a.state === 'done'
  // 啟動那一次問到的「是誰帶起來的」：之後每次重畫都放回卡上，直到設定程式說收件程式停了（卡住、或又叫人按啟動）
  const stoppedNow = a.facts.collector_running === false && !['done', 'waiting'].includes(a.state)
  const f = s.started && (allDone || (a.step === 8 && !stoppedNow)) ? { ...s.started, ...a.facts } : a.facts
  const leave = more.leave === true || strandedOf(ctx, a)
  const current = step ?? s.standing ?? 1, B = [], L = [], rows = noPy ? rowsOf(f.python_rows) : [...factRows(step, a), ...startRows(f)], groups = [], notes = [...(s.removalLeft && !allDone ? [s.removalLeft] : []), ...(more.notes ?? [])]
  const push = (b, primary = false) => { if (b) B.push(primary ? { ...b, primary: true } : b) }
  const unknown = x => { if (x && !classify(x)) { notes.push(`設定程式給了一個面板不認得的按鈕（${String(x?.label ?? '').slice(0, 30)}），沒有放上來。${PASTE_NOTE}`); log('unknown-button', { id: String(x?.id).slice(0, 40) }) } }
  if (step === 3) push({ name: 'bot-made', label: '建好了', kind: 'check', call: { tool: 'dcroom_check', args: { step: 3 } } }, true)
  else { push(classify(a.action), true); unknown(a.action); push(classify(f.also)); unknown(f.also) }
  const paste = { field: 'text', placeholder: 'https://discord.com/channels/…', required: true }
  if (step === 2) push({ name: 'link-guild', label: '送出', kind: 'do', plan: { how: 'link', what: 'guild' }, ask: { ...paste, label: '伺服器連結：' } }, true)
  // 機器人還不在伺服器裡時，設定程式會說「回第 2 步重貼伺服器的連結」：這一頁回不去，所以在這張卡上就能重貼（設定程式隨時收）
  if (step === 5 && flow !== 'second' && f.in_guild !== true) push({ name: 'link-guild', label: '改用這個伺服器', kind: 'do', plan: { how: 'link', what: 'guild' }, ask: { ...paste, label: '貼錯伺服器？重貼伺服器連結：' } })
  // 叫醒測試對的是另一個對話：給一條改成這個對話的路。這個對話還沒登記時是第 7 步的「登記並啟動」（backTo7 問來的）；已經登記著就只要再查一次第 7 步
  const other = step === 8 ? aimedElsewhere(ctx, a) : null, joinHere = other ? classify(a.facts.join_here) : null
  if (joinHere?.name === 'join-and-start') push(joinHere)
  else if (other && entryOf(ctx.thread).entry) push({ name: 'aim-here', label: '改成測這個對話', kind: 'check', call: { tool: 'dcroom_check', args: { step: 7 } } })
  if (step === 6 && flow !== 'second' && !f.channel) push({ name: 'use-channel', label: '用這個頻道', kind: 'do', plan: { how: 'link', what: 'channel' }, ask: { ...paste, label: '或用自己建好的私人頻道，貼它的連結：' } })
  if (step === 6 && flow !== 'second' && f.channel && Array.isArray(f.roster_pick)) push({ name: 'use-channel', label: '用貼上的這一串', kind: 'do', plan: { how: 'link', what: 'channel' }, ask: { ...paste, label: '貼這個房間要用的「名冊」討論串的連結：' } })
  const joins = B.some(b => b.name === 'join-and-start')
  if (step === 5 || joins || (step === 8 && f.can_manager === true)) {
    const on = managerOn(s), known = s.manager !== null || typeof f.manager_default === 'boolean' || typeof f.manager === 'boolean'
    const pick = v => ({ tool: 'dcroom_check', args: { step: a.step === 6 && flow === 'second' ? 'second' : a.step, withManager: v } })
    rows.push(['這台兼跑常駐小程式（斜線指令、名牌身分組）', known ? (on ? '是' : '否') : '你還沒選（沒選就照這台上次的設定）'])
    // 還不知道現況時不放「改成…」的開關（那等於說現在是另一邊）：給兩顆明講的
    if (known) push({ name: 'manager-toggle', label: on ? '改成不兼跑' : '改成兼跑', kind: 'check', call: pick(!on) })
    else { push({ name: 'manager-on', label: '兼跑', kind: 'check', call: pick(true) }); push({ name: 'manager-off', label: '不兼跑', kind: 'check', call: pick(false) }) }
  }
  if (leave) { push({ name: 'leave-room', label: '退出登記', kind: 'do', plan: { how: 'leave' } }); notes.push(a.facts.collector_running === false && more.leave !== true ? STUCK_TURN : UNSURE_TURN) }
  if (allDone) {
    groups.push({ title: '常駐小程式（斜線指令、名牌身分組）', rows: rowsOf(f.helper_rows) })
    rows.push(...rowsOf([f.keep_row]), ...rowsOf([f.legacy_left]))
    // 換 Python：掛勾每次都讀 python.txt；開機捷徑、排程和正在跑的收件程式各自記著當初那一份，要另外換（設定程式列出來的那幾處，按鈕是它給的「把這幾處也換過去」）
    const left = rowsOf(f.python_left), own = isObj(f.python_own) && typeof f.python_own.path === 'string' && f.python_own.path ? f.python_own.path.slice(0, 300) : null
    if (left.length) groups.push({ title: '還沒跟著換到新的 Python 的地方', rows: left })
    // 討論室用的是這台原本的 Python：照常顯示，另外提醒一句，給一顆換成討論室自己那一份的按鈕（按了才換）
    if (own) { notes.push(OWN_NOTE(own)); if (readPin()) push({ name: 'switch-python', label: SWITCH_LABEL, kind: 'do', plan: { how: 'switch-python' } }) }
    push(classify(f.tidy_commands))
    push({ name: 'open-manager', label: '常駐小程式：開、關、搬…', kind: 'view', call: { tool: 'dcroom_read', args: { view: 'manager' } } })
    push({ name: 'open-status', label: '看這台的狀態', kind: 'view', call: { tool: 'dcroom_read', args: { view: 'status' } } })
  }
  const link = (which, label, url) => { if (okUrl(which, url)) L.push({ which, label, url }); else if (url) { notes.push(`「${label}」的網址樣子不對，面板沒有放上來。`); log('bad-url', { which }) } }
  if (noPy && isObj(f.private) && typeof f.private.failed === 'string') link('python', '打開 python.org', LINK_START.python)
  if (step === 2) link('discord', '開 Discord', LINK_START.discord)
  if (step === 3 || step === 4) link('portal', '開開發者網站', LINK_START.portal)
  if (step === 5 && typeof f.invite_url === 'string') link('invite', '打開邀請連結', f.invite_url)
  if (step === 6 || step === 8) link('room', '開 #ai-room', roomOf(f))
  if (noPy && lastFetch) notes.push(PASTE_NOTE)
  // 叫醒測試還沒送出、收件程式在跑的時候才叫人去對話送一句話；送出之後就只是等
  const waking = step === 8 && !leave && f.wake_sent !== true && (a.state === 'waiting' || (a.state === 'todo' && f.collector_running === true))
  if (other) notes.push(`${ELSE_NOTE(other)}${B.some(b => b.name === 'join-and-start') ? ELSE_JOIN : B.some(b => b.name === 'aim-here') ? ELSE_AIM : ''}`)
  else if (waking) notes.push(...WAKE_NOTES)
  if (step === 8 && a.state === 'waiting' && (s.hooks?.trusted.ok === false || s.hooks?.enabled.ok === false)) notes.push(HOOK_STEP8)
  if (step === 4 && f.window_open === true) notes.push(WINDOW_NOTE)
  if (startNote(f)) notes.push(startNote(f))
  if (isLost(a) && !notes.includes(PASTE_NOTE)) notes.push(PASTE_NOTE)
  if (!ctx.thread) notes.push(NO_THREAD_NOTE)
  if (TEST) notes.push(TEST_NOTE)
  const second = flow === 'second'
  // 第二邊沒有第 2 步要做：照樣列出來、寫明沿用，編號才不會從 1 跳到 3
  const steps = STEP_TITLES.map((t, i) => ({ n: i + 1, title: !second ? t : i === 1 ? `${t}（沿用這台已經有的）` : i === 5 ? SECOND_STEP6 : t,
    mark: allDone || i + 1 < current || (second && i === 1) ? 'done' : i + 1 === current ? 'now' : 'todo' }))
  const name = second && step === 6 ? SECOND_STEP6 : STEP_TITLES[(step ?? 1) - 1]
  // 沿用這台已有設定時第 2 步不用做：不寫「共 8 步」
  const title = allDone ? '設定完成' : noPy ? '第 1 步：先準備 Python' : step === null ? TITLE : second ? `第 ${step} 步：${name}` : `第 ${step} 步／共 8 步：${name}`
  const poll = a.state === 'waiting' && [1, 2, 4, 5, 6, 7, 8].includes(a.step) && ctx.thread ? { tool: 'dcroom_check', args: { step: a.step === 6 && second ? 'second' : a.step }, everyMs: 5000, maxMs: 900000 } : null
  const pv = isObj(f.private) ? f.private : {}
  const todo = allDone || step === null ? '' : noPy ? (typeof pv.failed === 'string' ? PYTHON_AGAIN_TO_DO : pv.broken === true ? (pv.own === true ? PYTHON_OWN_TO_DO : PYTHON_NEW_TO_DO) : a.action ? PYTHON_TO_DO : '') : todoOf(step, a, flow, leave, other)
  const out = issue(ctx, 'setup', B, L)
  // 面板自己寫「面板說」的兩張卡：第 3 步（設定程式沒有這一步），和第 7 步自己那顆「登記並啟動」（第 8 步借來的那一顆不算）
  const say = step === 3 ? BOT_SAY : a.action?.id === 'join-room' && joins && a.state === 'todo' ? JOIN_SAY : a.say
  return { slot: 'setup', finished: s.finished, flow, locked: noPy, steps,
    card: { rev: out.rev, step, state: a.state, stateWord: STATE_WORDS[a.state], title, todo, say, raw: rawOf(a) ?? startRaw(f, a), copy: copyOf_(f), rows, groups, notes, buttons: out.buttons, links: out.links, poll } }
}
const rawOf = a => (typeof a.facts.raw === 'string' && a.facts.raw ? a.facts.raw : null) // 程式的原始訊息：頁面收在「詳細」裡，不放進主要那一句
const copyOf_ = f => (typeof f.it_text === 'string' ? { label: '給 IT 的話', text: f.it_text } : null) // 一格可以一鍵複製的字
function plainScreen(ctx, slot, a, { title, rows = [], groups = [], buttons = [], notes = [], poll = null, say = a.say, state = a.state, stateWord = STATE_WORDS[state] }) {
  const out = issue(ctx, slot, buttons, []), all = [...notes, ...(ctx.thread ? [] : [NO_THREAD_NOTE]), ...(TEST ? [TEST_NOTE] : [])]
  return { slot, finished: null, flow: null, locked: false, steps: [],
    card: { rev: out.rev, step: null, state, stateWord, title, todo: '', say, raw: rawOf(a), copy: null, rows, groups, notes: all, buttons: out.buttons, links: out.links, poll: ctx.thread ? poll : null } }
}
function managerScreen(ctx, a) {
  const f = a.facts, B = actionsOf(f.choices).map(classify).filter(c => c?.kind === 'view')
  ctx.session.managerAns = a
  const confirm = f.confirmed === false ? classify(a.action) : null
  if (confirm?.kind === 'do' && confirm.name === 'helper-confirm') B.push({ ...confirm, primary: true })
  const tidy = classify(f.tidy_commands)
  if (tidy?.kind === 'do') B.push(tidy)
  return plainScreen(ctx, 'manager', a, { title: '常駐小程式（斜線指令、名牌身分組）', rows: [...rowsOf(f.rows), ...startRows(f)], buttons: B, notes: startNote(f) ? [startNote(f)] : [] }) // 卡住或在等時，沒成的那幾步的原因在回答自己的 raw 裡（plainScreen 會放進「詳細」）
}
const REMOVAL_CARDS = [['parts', '進度'], ['remove', '會拿掉'], ['keep', '留著（為什麼）'], ['by_hand', '要你做的事']]
const outCheckOf = a => { // 移除按了確定之後，背景那一段（把外掛從 Codex 拿掉）怎麼問
  const v = a?.facts?.plugin_out_check
  return a && a.facts.confirmed === true && ['done', 'todo'].includes(a.state) && Array.isArray(v) && v.length <= 12 && v[0] === 'plugin-out-result' &&
    v.every(x => typeof x === 'string' && x.length <= 400 && !/[\0-\x1f]/.test(x) && !TOKEN_LIKE.test(x)) ? v : null
}
/** 外掛正由背景那一段從 Codex 拿掉、還沒有結果。那一段是在 Codex 底下啟動的：這時候 Codex 關掉或重開，它會跟著停，外掛留在 Codex 裡（隔離實測 2/2）。
 *  所以這時候卡不寫「好了」，結果也不寫「做好了」。外掛要你自己拿掉的那一種（plugin_later 不是 true）不算：沒有東西在背景拿。 */
const outPending = a => !!outCheckOf(a) && a.facts.plugin_later === true
const OUT_WAIT_NOTE = '外掛正在從 Codex 拿掉，通常不到半分鐘。先別關閉或重開 Codex：現在關掉，背景這一段會跟著停，外掛會留在 Codex 裡。等這張卡寫「好了」再重開。'
const OUT_WAIT_SAY = '這台的檔案拿掉了，外掛還在從 Codex 拿掉。先別關閉或重開 Codex，等這張卡寫「好了」。'
// 外掛真的從 Codex 拿掉之後，外掛資料夾（設定程式、記 Python 版本的檔案）跟著不見，面板問不到設定程式：下面這幾句是面板自己讀到結果時說的
const APP_ROW = 'Codex App 裡的外掛' // 設定程式「進度」裡那一列的標籤（plugin_setup.py 的 app_part）
const OUT_SEEN_DONE = '拿掉了，背景那一段留下的紀錄確認過；重開 Codex 後生效'
const OUT_SEEN_SKIPPED = 'Codex 重新裝過或設定過了，背景那一段沒有動它'
const OUT_DONE_NOTE = '外掛已經從 Codex 拿掉了，現在可以關閉或重開 Codex。這一頁是外掛的一部分，之後不能再用，關掉就好。'
const OUT_HAND = '到 Codex 的外掛清單看 discord-ai-room 還在不在：不在就是拿掉了，重開 Codex 就好；還在就在那裡把它移除，再重開 Codex'
const RELAY_ROW = '設定檔裡要你決定的機器人編號'
const RELAY_ASK = '這一邊的機器人（現在或以前的）列在設定檔裡，就能替你下斜線指令。先按「機器人編號留著」或「從設定檔拿掉」，確定的按鈕才會出來。'
const HELPER_ROW = '常駐小程式（先搬再刪／跟著停）'
/** 這張卡是哪一個範圍的：設定程式這次的回答自己說的（facts.both）。不另外記在對話上，兩次「先看一次」交錯回來時，卡上寫的和確定按鈕帶的才會是同一個。 */
const bothOf = (a, argv) => (typeof a.facts.both === 'boolean' ? a.facts.both : Array.isArray(argv) && argv.includes('--both'))
function removalScreen(ctx, a, notes = []) {
  const f = a.facts, done = f.confirmed === true, both = f.both === true, B = []
  const ids = Array.isArray(f.relay_ids) ? f.relay_ids.filter(x => typeof x === 'string' && /^\d+$/.test(x)) : []
  const asking = !done && ids.length > 0 && !['keep', 'drop'].includes(f.relay_choice) // 面板把那兩顆改了名字：這時候卡上的話也由面板寫
  const groups = REMOVAL_CARDS.map(([k, t]) => ({ title: done && k === 'remove' ? '拿掉了' : t,
    rows: asking && k === 'by_hand' ? rowsOf(f[k]).filter(([l]) => !l.includes('relay_bots')) : rowsOf(f[k]) })).filter(g => g.rows.length)
  const rows = [['要移除', both ? '兩邊都刪（Claude 和 Codex）' : '只刪這邊（Codex）']]
  if (!done) {
    const base = ['removal', '--side', SIDE, ...(both ? ['--both'] : [])], view = (name, label, argv, primary) => ({ name, label, kind: 'view', pick: true, argv, primary })
    B.push(view('remove-this', '只刪這邊', ['removal', '--side', SIDE], !both), view('remove-both', '兩邊都刪', ['removal', '--side', SIDE, '--both'], both))
    if (ids.length) {
      // 這兩顆是面板自己組的：已經選了「先搬常駐小程式再刪」的話要一起帶著，不然一按就變回「跟著停」（設定程式自己那兩顆也帶著 --relay）
      const moves = f.helper_choice === 'move' ? ['--manager', 'move'] : []
      rows.push([RELAY_ROW, `${ids.join('、')}${f.relay_choice === 'keep' ? '（選了留著）' : f.relay_choice === 'drop' ? '（選了拿掉）' : '（還沒選）'}`])
      B.push(view('relay-keep', '機器人編號留著', [...base, ...moves, '--relay', 'keep'], f.relay_choice === 'keep'), view('relay-drop', '從設定檔拿掉', [...base, ...moves, '--relay', 'drop'], f.relay_choice === 'drop'))
    }
    // 常駐小程式怎麼辦的兩顆：目前選的那一顆標出來，另外一列寫現在是哪一個
    const picks = actionsOf(f.choices).map(x => { const c = classify(x), i = x.args.indexOf('--manager'); return c?.kind === 'view' ? { ...c, primary: i >= 0 && x.args[i + 1] === f.helper_choice } : null }).filter(Boolean)
    if (picks.some(c => c.name.startsWith('remove-helper-'))) rows.push([HELPER_ROW, f.helper_choice === 'move' ? '先搬到另一邊再刪' : '跟著停'])
    B.push(...picks)
    const c = classify(a.action)
    if (f.confirmed === false && c?.kind === 'do' && c.name === 'remove-confirm') B.push({ ...c, primary: true })
  }
  const wait = outPending(a)
  return plainScreen(ctx, 'removal', a, { title: '移除 Discord 討論室', rows, groups, buttons: B, notes: wait ? [OUT_WAIT_NOTE, ...notes] : notes,
    ...(wait ? { state: 'waiting', stateWord: '正在移除' } : f.out_closed === 'unsure' ? { stateWord: '待確認' } : {}),
    say: asking ? `移除${both ? '兩邊（Claude 和 Codex）' : '這一邊（Codex）'}之前先看一下：下面是會拿掉的、留著的、要你自己做的。${RELAY_ASK}` : a.say,
    poll: outCheckOf(a) ? { tool: 'dcroom_check', args: { step: 'plugin-out' }, everyMs: 5000, maxMs: 180000 } : null })
}

// ── 看設定做到哪：status，再從它說的那一步一個一個檢查，到第一個還沒好的 ──
function keepStatus(ctx, st) {
  const s = ctx.session, f = st.facts
  if (f.finished === true || f.finished === false) s.finished = f.finished
  if (f.flow === 'first' || f.flow === 'second') s.flow = f.flow
  if (typeof f.step === 'number' || (f.step === null && 'finished' in f)) s.standing = f.step
  // 上次的移除沒做完（這台的檔案拿掉了，外掛還在 Codex 裡）：設定程式說的那一句，放在設定卡的提醒最上面。不然看起來像一台沒設定過的電腦
  if ('finished' in f) s.removalLeft = isObj(f.removal_left) && typeof f.removal_left.say === 'string' && f.removal_left.say ? f.removal_left.say.slice(0, 600) : null
  s.hooks = hooksOf(ctx.project, f, typeof f.step === 'number' && f.step <= 1)
}
async function askStatus(ctx) {
  let got = await runSetup(ctx, statusArgs(ctx))
  if (got.facts.usage === true && ctx.project.ok === true) { // 舊一點的設定程式不認得 --project-dir：再問一次不帶它的，掛勾就是「本專案未確認」
    ctx.project = tri(null, '這一版的設定程式還不會分專案查掛勾', { dir: null })
    got = await runSetup(ctx, statusArgs(ctx))
  }
  keepStatus(ctx, got)
  return got
}
/** 第 8 步說「先做第 7 步」卻沒給按鈕：設定進度記著登記過，名冊上已經沒有這個對話（收回登記、退出登記之後都是這樣）。改問第 7 步，把登記的按鈕帶回來。 */
async function backTo7(ctx, a) {
  if (!ctx.thread || a.step !== 8 || isLost(a)) return a
  // 第 8 步是對另一個還登記著的對話做的、而這個對話不在名冊上：卡還是第 8 步那一張，另外問第 7 步，把登記這個對話的按鈕借過來
  const other = aimedElsewhere(ctx, a)
  if (!other && (a.state !== 'todo' || a.action)) return a
  const got = entryOf(ctx.thread)
  if (got.ok !== true || got.entry !== null) return a
  const seven = await runSetup(ctx, ['check', '--step', '7', '--side', SIDE, '--session', ctx.thread])
  if (seven.step !== 7 || seven.state === 'done' || isLost(seven)) return a
  if (!other) return seven
  return seven.action?.id === 'join-room' ? { ...a, facts: { ...a.facts, join_here: seven.action } } : a
}
/** 這個對話最近一次問現況時查到的掛勾。設定那一格的每個回答（讀、查一步、做完一件事）都帶著：最上面「環境和掛勾」那一格才會跟著步驟走，不會停在第一次讀到的。
 *  還沒有 Python：掛勾還查不到，不拿之前的來充數。這個對話還沒問過現況（沒有對話代號的呼叫每次都是）：null，頁面留著原本那一份。 */
const hooksNow = (ctx, shown = ctx.session.lastSetup) => (offersPython(shown) ? hooksOf(ctx.project, {}, true) : ctx.session.hooks)
const walk = async ctx => backTo7(ctx, await walkSteps(ctx))
async function walkSteps(ctx) {
  const until = Math.min(Date.now() + T.walk, ctx.until ?? Infinity), s = ctx.session
  const status = await askStatus(ctx)
  const asks = Array.isArray(status.facts.relay_ask) && status.facts.relay_ask.length > 0
  if (status.state === 'stuck' || status.facts.finished === true || asks || offersPython(status) || isLost(status)) return status
  let shown = status
  // 沒有對話代號的呼叫只能看：第 8 步的檢查可能送出叫醒測試，不跑
  const sends = c => !ctx.thread && c[c.indexOf('--step') + 1] === '8'
  const checks = Array.isArray(status.facts.checks) ? status.facts.checks.filter(c => safeArgv(c) && c[0] === 'check' && !c.includes('--watch') && !c.includes('--resend') && !c.includes('--again') && !sends(c)) : []
  for (const args of checks) {
    const left = until - Date.now()
    if (left < Math.min(3000, T.spare)) return { ...shown, state: 'stuck', say: TOO_SLOW, facts: { ...shown.facts, stay: true }, action: null }
    s.lastSetup = shown
    shown = await runSetup(ctx, withManager(args, managerOn(s)), Math.min(T.run, left))
    if (shown.state !== 'done' || isLost(shown)) return shown
  }
  if (leftOf(ctx) < T.spare) return shown // 快到這次呼叫的上限：不再多問一次現況
  const again = await askStatus(ctx)
  return again.facts.finished === true || isLost(again) ? again : shown
}

// ── 工具：讀 ──
async function toolRead(ctx, a) {
  const view = a.view ?? 'setup', s = ctx.session
  if (!['setup', 'status', 'manager', 'removal'].includes(view)) throw bad('Unknown view')
  ctx.until = Date.now() + T.call
  if (view === 'setup') {
    const py = await findPython(true) // 「重新檢查」：Python 也重新找
    const shown = await walk(ctx)
    const job = s.job && (s.job.state === 'running' || !s.job.acked) ? jobView(s.job) : null // 做完的那一件一直帶著，到頁面說「這個結果顯示過了」為止
    return { view, version: VERSION, now: iso(), thread: ctx.threadSaid,
      env: { node: { version: process.version, from: NODE_FROM, path: process.execPath }, python: tri(py.ok, py.why, py.ok === true ? { version: py.version, ...(py.own ? { own: true, path: real(py.path) } : {}), ...(py.hooksBad ? { noted: { path: py.hooksBad.path, ...(py.hooksBad.raw ? { raw: py.hooksBad.raw } : {}) } } : {}) } : { ...(py.raw ? { raw: py.raw } : {}), ...(py.broken ? { broken: true } : {}), ...(py.own ? { own: true, path: py.noted } : {}) }), // own：用的（或不能用的）是 python.txt 記的、這台原本的 Python；path 是它在哪（python.txt 可能記短檔名，顯示完整的）
        pin: py.pin ? { version: py.pin.version, size: py.pin.size, source: 'python.org' } : null, codexHome: tri(CODEX_HOME.ok, CODEX_HOME.why), filled: [...FILLED],
        log: { ...logNow(), path: LOG }, test: !!TEST },
      hooks: hooksNow(ctx, shown) ?? hooksOf(ctx.project, {}), screen: setupScreen(ctx, shown), job, paste: PASTE }
  }
  if (view === 'status') {
    const args = ['room-status', '--side', SIDE, ...(ctx.project.ok === true ? ['--project-dir', ctx.project.dir] : [])]
    let got = await runSetup(ctx, args, T.look)
    if (got.facts.usage === true && ctx.project.ok === true) { ctx.project = tri(null, '這一版的設定程式還不會分專案查掛勾', { dir: null }); got = await runSetup(ctx, args.slice(0, 3), T.look) }
    s.hooks = hooksOf(ctx.project, got.facts)
    // 沒確認專案時，設定程式列的「Codex 掛勾」幾列看的是別的資料夾：拿掉，換成一列說明
    const rows = lookedAt(ctx.project, got.facts) ? rowsOf(got.facts.rows) : [...rowsOf(got.facts.rows).filter(([l]) => !l.startsWith('Codex 掛勾')), ...(isLost(got) || offersPython(got) ? [] : [['Codex 掛勾（這個專案）', s.hooks.enabled.why]])]
    return { view, screen: plainScreen(ctx, 'status', got, { title: 'DC 平台的狀態', rows, notes: isLost(got) ? [PASTE_NOTE] : [], ...(offersPython(got) ? { say: NO_PYTHON_SAY.status } : {}) }), hooks: s.hooks }
  }
  let argv = [view, '--side', SIDE]
  if (a.pick !== undefined) {
    if (!ctx.thread) return refuse(NO_THREAD, 'dcroom_read', ctx)
    const b = typeof a.pick === 'string' ? s.buttons.get(a.pick) : null
    if (!b || b.kind !== 'view' || b.slot !== view || !safeArgv(b.argv) || b.argv[0] !== view || b.argv.includes('--confirm')) return refuse(STALE, 'dcroom_read', ctx)
    argv = b.argv
  } else if (view === 'removal' && ctx.thread && outCheckOf(s.removal)) return outCheck(ctx).then(r => ({ view, ...r })) // 移除按了確定、背景那一段還在做：重新讀這一格是接著問進度，不是重新開一張「要不要移除」
  // 這個對話的移除已經有結果、外掛資料夾也不在了：留著結案的那張卡。設定程式跟外掛一起拿掉了，再叫它只會得到「外掛的檔案不在了」，把做完的移除說成卡住
  else if (view === 'removal' && ctx.thread && s.removal?.facts?.confirmed === true && !existsSync(SETUP)) return { view, screen: removalScreen(ctx, s.removal, s.removal.state === 'done' ? [OUT_DONE_NOTE] : []) }
  const got = await runSetup(ctx, argv, T.look), title = view === 'manager' ? '常駐小程式' : '移除 Discord 討論室'
  // 沒有 Python：設定程式沒跑。這一格沒有下載的按鈕，所以不照搬「要幫你下載嗎？」那一句，改說看不到什麼、去哪裡下載
  if (offersPython(got)) return { view, screen: plainScreen(ctx, view, got, { title, say: NO_PYTHON_SAY[view] }) }
  if (isLost(got)) return { view, screen: plainScreen(ctx, view, got, { title, notes: [PASTE_NOTE] }) }
  if (view === 'manager') return { view, screen: managerScreen(ctx, got) }
  return { view, screen: removalScreen(ctx, keepRemoval(ctx, got, argv)) }
}
/** 記住這個對話最新的一張移除卡；它是哪一個範圍的，跟著這一次的回答走。 */
function keepRemoval(ctx, got, argv) {
  return (ctx.session.removal = { ...got, facts: { ...got.facts, both: bothOf(got, argv) } })
}

// ── 工具：查一步 ──
async function toolCheck(ctx, a) {
  const s = ctx.session, step = a.step
  if (a.withManager !== undefined && typeof a.withManager !== 'boolean') throw bad('withManager must be a boolean')
  ctx.until = Date.now() + T.call
  if (typeof a.withManager === 'boolean' && ctx.thread) s.manager = a.withManager
  if (step === 'plugin-out') return outCheck(ctx)
  if (step === 3) {
    if (!ctx.thread) return refuse(NO_THREAD, 'dcroom_check', ctx)
    s.botMade = true
    return { screen: setupScreen(ctx, await walk(ctx)), hooks: hooksNow(ctx) } // 先畫卡、再拿掛勾：照剛畫的那張卡
  }
  if (step !== 'second' && ![1, 2, 4, 5, 6, 7, 8].includes(step)) throw bad('Unknown step')
  if (step === 7 && !ctx.thread) return refuse(NO_THREAD, 'dcroom_check', ctx)
  const args = step === 'second' ? ['check', '--flow', 'second', '--side', SIDE] : ['check', '--step', String(step), '--side', SIDE, ...(step === 7 ? ['--session', ctx.thread] : [])]
  const got = await runSetup(ctx, withManager(args, managerOn(s)))
  if (got.state === 'done' && got.facts.stay !== true && !isLost(got)) return { screen: setupScreen(ctx, await walk(ctx)), hooks: hooksNow(ctx) } // 這一步好了：往下走
  return { screen: setupScreen(ctx, await backTo7(ctx, got)), hooks: hooksNow(ctx) }
}
function withParts(shown, newer) { // 同一個標籤換成新的說法
  return [...shown.map(([l, v]) => [l, newer.find(([n]) => n === l)?.[1] ?? v]), ...newer.filter(([l]) => !shown.some(([o]) => o === l))]
}
/** 移除做完的那一句，是設定程式把「進度」的每一列串起來的（「標籤：說法。」）。某一列換了說法，那一句裡的同一段也跟著換：
 *  「進度」寫拿掉了，「面板說」不能還寫著「幾秒後在背景…拿掉」。 */
function sayWithParts(say, was, now) {
  let out = typeof say === 'string' ? say : ''
  for (const [label, value] of now) {
    const old = was.find(([l]) => l === label)?.[1]
    if (old !== undefined && old !== value) out = out.replace(`${label}：${old}。`, () => `${label}：${value}。`)
  }
  return out
}
const flagOf = (args, name) => { const i = args.indexOf(name); return i >= 0 && typeof args[i + 1] === 'string' ? args[i + 1] : null }
/** 背景那一段自己留下的紀錄，面板直接讀（只在問不到設定程式的時候），只認這一次移除的（run 一樣）：
 *  它每次都寫的那一張（state/plugin-out-end-codex.json）；最後整理把那一張收走之後，是它放進 trash/<日期>/ 的報告（finish-codex-<時間>.json，拿掉了哪些寫在 app.removed）。
 *  回 'done'、'skipped'、'failed'、'manual'；沒有這一次的紀錄回 null。 */
function outReceipt(args) {
  const run = flagOf(args, '--run')
  if (!run || !/^[0-9a-f]{8,64}$/.test(run)) return null
  const read = p => { try { const st = statSync(p); if (!st.isFile() || st.size > 262144) return null; const v = JSON.parse(readFileSync(p, 'utf8')); return isObj(v) && v.run === run ? v : null } catch { return null } }
  const end = read(join(STATE, `plugin-out-end-${SIDE}.json`))
  if (end && ['done', 'skipped', 'failed', 'manual'].includes(end.state)) return end.state
  const trash = join(ROOM, 'trash'), name = new RegExp(`^finish-${SIDE}-\\d{6}\\.json$`)
  let days = []
  try { days = readdirSync(trash).filter(d => /^\d{8}$/.test(d)).sort().reverse().slice(0, 2) } catch {}
  for (const day of days) {
    let files = []
    try { files = readdirSync(join(trash, day)).filter(f => name.test(f)).sort().reverse().slice(0, 40) } catch {}
    for (const f of files) {
      const app = read(join(trash, day, f))?.app
      if (!isObj(app)) continue
      if (app.skipped === true) return 'skipped'
      return Array.isArray(app.removed) && app.removed.length > 0 && !(Array.isArray(app.failed) && app.failed.length > 0) && app.manual !== true ? 'done' : 'failed'
    }
  }
  return null
}
/** 背景那一段還在不在跑（設定程式給的那一條裡帶著它的編號）。 */
function outAlive(args) {
  const pid = Number(flagOf(args, '--pid'))
  if (!Number.isInteger(pid) || pid <= 0) return false
  try { process.kill(pid, 0); return true } catch (e) { return e?.code === 'EPERM' }
}
/** 「面板說」裡 Codex 外掛那一段換成現在的說法；原本那一句裡沒有這一段，就只說這一段。 */
function sayNow(say, was, parts, text) {
  const out = sayWithParts(say, was, parts)
  return out.includes(`${APP_ROW}：${text}。`) ? out : `${APP_ROW}：${text}。`
}
/** 問不到設定程式時，移除卡怎麼收：讀得到這一次的結果就照它說（拿掉了才寫「好了」）；背景那一段還在跑就繼續等；
 *  它結束了卻沒有結果是「待確認」，告訴人去哪裡看。不叫人重新安裝外掛，也不把「正在背景拿掉」留在做完的卡上。 */
function outBySelf(ctx, shown, args) {
  const s = ctx.session, how = outReceipt(args), was = rowsOf(shown.facts.parts)
  if (how === 'done' || how === 'skipped') {
    const text = how === 'done' ? OUT_SEEN_DONE : OUT_SEEN_SKIPPED, parts = withParts(was, [[APP_ROW, text]])
    s.removal = { ...shown, say: sayNow(shown.say, was, parts, text), facts: { ...shown.facts, parts, plugin_out_check: null, out_closed: how } }
    return removalScreen(ctx, s.removal, how === 'done' ? [OUT_DONE_NOTE] : [])
  }
  if (how === null && outAlive(args)) return removalScreen(ctx, shown) // 背景那一段還在跑、還沒留下結果：卡照舊「正在移除」，繼續自己查
  const hand = rowsOf(shown.facts.by_hand)
  if (how !== null && hand.some(([l]) => l === 'Codex 外掛')) { // 卡上已經列著「外掛要你自己拿掉」那一件：不再列第二次，也不把卡改成「卡住了」
    s.removal = { ...shown, facts: { ...shown.facts, plugin_out_check: null, out_closed: how } }
    return removalScreen(ctx, s.removal)
  }
  const unsure = how === null, text = `${unsure ? '待確認' : '要你動手'}：${OUT_HAND}`, parts = withParts(was, [[APP_ROW, text]])
  s.removal = { ...shown, state: 'stuck', say: `${unsure ? '待確認：背景那一段結束了，面板讀不到它留下的結果。' : '背景那一段沒有把外掛從 Codex 拿掉。'}請${OUT_HAND}。`,
    facts: { ...shown.facts, parts, plugin_out_check: null, out_closed: unsure ? 'unsure' : how, by_hand: [...hand.filter(([l]) => l !== 'Codex 外掛'), ['Codex 外掛', OUT_HAND]] } }
  return removalScreen(ctx, s.removal)
}
async function outCheck(ctx) {
  const s = ctx.session, shown = s.removal, args = outCheckOf(shown)
  if (!ctx.thread || !args) return refuse('這個對話沒有在等的移除。', 'dcroom_check', ctx)
  const py = await findPython()
  // 設定程式問不到：外掛拿掉之後它和記 Python 版本的檔案都跟著不見（成功的移除多半走到這裡），或討論室的 Python 跟著移除了。改讀背景那一段自己留下的紀錄
  if (py.ok !== true || !existsSync(SETUP)) return { screen: outBySelf(ctx, shown, args) }
  const got = await runWith(py.path, args)
  if (got.facts.lost === true) return { screen: existsSync(SETUP) ? removalScreen(ctx, shown, ['這一次沒查到，面板會再問。']) : outBySelf(ctx, shown, args) } // 問到一半外掛被拿掉了
  const was = rowsOf(shown.facts.parts), parts = withParts(was, rowsOf(got.facts.parts)), say = sayWithParts(shown.say, was, parts)
  // 要你動手的事照標籤合併：卡上已經列著的那一件（移除當下就知道外掛要手動拿掉）不再列第二次，也不因為它把「好了」的卡改成「卡住了」
  const mine = rowsOf(shown.facts.by_hand), more = rowsOf(got.facts.by_hand).filter(([l]) => !mine.some(([o]) => o === l))
  if (got.state === 'waiting') s.removal = { ...shown, say, facts: { ...shown.facts, parts } }
  else if (got.state !== 'stuck' || !more.length) s.removal = { ...shown, say, facts: { ...shown.facts, parts, plugin_out_check: null } }
  else s.removal = { ...shown, state: 'stuck', say: got.say, facts: { ...shown.facts, parts, plugin_out_check: null, by_hand: [...mine, ...more] } }
  return { screen: removalScreen(ctx, s.removal) }
}

// ── 工具：列出要做什麼（不做事），發一次性的確認碼 ──
const LABEL = /^[\p{L}\p{N}_.-]{1,40}$/u
/** 沒填名牌時會叫什麼：共用程式用工作資料夾的名字取（留中英數、底線、連字號，最多 16 個字），撞名再加 -2、-3。 */
function defaultLabel(ctx) {
  const known = ctx.project.ok === true, name = basename(known ? ctx.project.dir : HOME).replace(/[^0-9A-Za-z\u4e00-\u9fff_-]/g, '').slice(0, 16)
  return known ? `用預設的 @Codex-${name}（照專案資料夾的名字；已經有人用就加 -2）` : `用預設的 @Codex-${name}（沒收到專案資料夾，照家目錄的名字取；想用別的請按取消，在名牌那一格自己填）`
}
const REPOINT_LINES = ['設定自己放的開機捷徑和自動重新啟動的排程，改指到掛勾現在用的那一份 Python；你改過、關掉或刪掉的不會動，也不會新建', '正在跑、還在用原本那一份 Python 的收件程式會重新啟動一次（Claude 和 Codex 兩邊，一邊起來了才換下一邊），每一邊中間大約十幾秒收不到訊息']
function linesFor(b, run, ctx) {
  const s = ctx.session, v = run.argv ?? [], f = s.lastSetup?.facts ?? {}, flag = n => (v.includes(n) ? v[v.indexOf(n) + 1] : null), eq = n => v.find(x => x.startsWith(`${n}=`))?.slice(n.length + 1)
  const begin = [`把討論室的程式放進這台的共用資料夾（${ROOM}）`, '記下討論室之後要用哪一份 Python', '不會連到 Discord，也不會啟動任何程式']
  const start = ['啟動收件程式（在背景收 Discord 的訊息、叫醒對話）', '在 Windows 的「啟動」資料夾放一個捷徑：登入 Windows 時自動啟動', '在「工作排程器」加一個每 5 分鐘檢查一次的排程：程式停了會試著叫它起來，不會定時叫醒對話；移除外掛時一起拿掉',
    `這台兼跑常駐小程式（斜線指令、名牌身分組）：${run.manager === true ? '是（另一邊已經在跑的話，這台就不兼跑）' : run.manager === false ? '否' : '你沒選過，照這台上次的設定（啟動前會先查，進度裡會寫出是兼跑還是不兼跑）'}`, '條件到齊時，用機器人在 #ai-room 送一則叫醒測試給這個對話，並在背景繼續檢查（最多 15 分鐘）']
  switch (b.name) {
    case 'get-python': return [`從 python.org 下載 Python ${run.pin.version}（約 ${run.pin.size}）：下載最多約 5 分鐘，之後解壓縮、試跑、收尾通常不到 1 分鐘`, `放進 ${join(ROOM, 'python')}：不用管理員權限，不動你自己裝的 Python`, '核對下載的檔案和官方公布的一不一樣，不一樣就不用', '試跑沒問題才交給設定程式收尾；移除外掛時會一起刪掉', ...(notedOwn() ? ['這台現在用的是你原本的 Python：下載好之後，Claude 和 Codex 兩邊都會改用新的這一份（你原本的 Python 不會被動到）'] : [])]
    case 'begin': return begin
    case 'handover': return ['記下「舊裝法交接給外掛」這個決定', ...begin, '舊裝法留下的東西這一步不動：之後會列給你看，你說好才拿掉']
    case 'token-window': return ['在你的桌面開一個小視窗，讓你貼機器人的金鑰（只顯示 *）', '金鑰只進那個小視窗：不經過這一頁，也不經過這個對話', '視窗 15 分鐘沒用會自己關；它可能被別的視窗蓋住，要找一下']
    case 'link-guild': return [`記下你的 Discord 伺服器（編號 ${eq('--guild-id')}）`, '只是記下來，不會在伺服器裡做任何事']
    case 'use-channel': return [`改用你指定的頻道或討論串（編號 ${eq('--channel-id')}）`, '用機器人讀一下它，確認看得到', '需要時在裡面建「名冊」討論串和一則說明']
    case 'channel': return ['用機器人在你的伺服器建一個只有你和機器人看得到的頻道 #ai-room', '在裡面建一個「名冊」討論串，貼一則說明', '已經建過就沿用，不會建第二個']
    case 'confirm-owner': return [`把 Discord 帳號${word(f.claim?.name) ? ` ${word(f.claim.name)}` : ''}（編號 ${flag('--user')}）記成這台討論室的擁有者`, '把伺服器、頻道和擁有者寫進討論室的設定檔', `這台兼跑常駐小程式（斜線指令、名牌身分組）：${v.includes('--with-manager') ? '是' : '否'}`]
    case 'join-and-start': return [`把這個對話登記進討論室（名牌：${run.label ? `@${run.label}` : defaultLabel(ctx)}），並在 #ai-room 送一則「加入討論」`, ...start, '收件程式沒起來時：只把這一次新加、之後沒被別人改過的登記收回；本來就登記著的不會動']
    case 'start': return start
    case 'leave-room': return ['把這個對話從討論室的名冊退出（之後在 Discord 點名它也不會被叫醒）', '在 #ai-room 送一則「離開討論」', '收件程式和其他設定都不動']
    case 'wake-again': case 'refresh-again': return ['用機器人在 #ai-room 再送一則測試訊息給這個對話']
    case 'keep': return ['把 Codex 這一邊加入自動重新啟動（「工作排程器」每 5 分鐘檢查一次的排程）', '只是加入：不會啟動或重啟任何程式']
    case 'switch-python': return [`這台已經有下載好、檢查過的討論室 Python 就直接用；沒有才從 python.org 下載 Python ${run.pin.version}（約 ${run.pin.size}），放進 ${join(ROOM, 'python')}`, '不用管理員權限，不動你自己裝的 Python', '掛勾改用這一份（只改 python.txt 這一個檔；Claude 和 Codex 兩邊的掛勾都讀它）', ...REPOINT_LINES, '哪一處沒換成會逐項列出來，可以再按一次']
    case 'repoint': return [...REPOINT_LINES, '掛勾用的 Python（python.txt）不會改', '哪一處沒換成會逐項列出來，可以再按一次']
    case 'remove-confirm': return ['照剛才看到的清單移除（設定程式會再看一次，跟剛才不一樣就不做）：', ...rowsOf(s.removal?.facts?.remove).map(([l, x]) => `拿掉 ${l}：${x}`), '你的 Discord 伺服器、頻道和機器人不會動', '最後會把這個外掛從 Codex 拿掉，這一頁之後可能自己關掉；最久約 10 分鐘', '外掛拿掉之前先別關閉或重開 Codex（這張卡會寫「正在移除」，寫「好了」之後再重開）']
    case 'helper-confirm': return [`${b.label.replace(/^確定/, '')}（設定程式會再看一次，跟剛才不一樣就不做）`, ...rowsOf(s.managerAns?.facts?.rows).map(([l, x]) => `${l}：${x}`), '搬的時候最多約 4 分鐘']
    case 'helper-tidy': return ['刪掉常駐小程式留在 Discord 上、已經沒有人回答的斜線指令', '別的都不動']
    case 'relay-ask-drop': return [`把機器人編號 ${flag('--id')} 從討論室的設定檔拿掉：之後它回應你的斜線指令，在這台電腦不再算你下的`, '改之前先把原本的設定檔備份到討論室的 trash 資料夾', '機器人本身、Discord 上的東西都不動']
    case 'relay-ask-keep': return [`機器人編號 ${flag('--id')} 留在討論室的設定檔裡，之後不再問這一題`, '設定檔和別的東西都不動']
    case 'relay-check': return ['再看一次：正在跑的收件程式換用新的設定了沒', '只是查，不改任何設定']
    case 'switch-bot': return ['這一邊改用剛才金鑰視窗存的那個機器人', '你的設定檔和金鑰檔都不改：這個選擇另外記著，移除這一邊時就回到設定檔寫的', '接著重新檢查這一步']
    case 'roster-use': return [`把 #ai-room 裡已經有的那一串「名冊」（編號 ${flag('--channel-id')}）當成這個房間的名冊`, '不會再建新的一串；需要時在裡面貼一則說明']
    case 'roster-look': case 'channel-look': return ['用機器人再查一次 #ai-room 裡現有的東西', '查到上次那一個就接著用，不會多建']
    default: return [`請設定程式做「${b.label}」這一步`]
  }
}
async function toolPlan(ctx, a) {
  if (!ctx.thread) return refuse(NO_THREAD, 'dcroom_plan', ctx)
  for (const k of ['text', 'label']) if (a[k] !== undefined && typeof a[k] !== 'string') throw bad(`${k} must be a string`)
  if (a.withManager !== undefined && typeof a.withManager !== 'boolean') throw bad('withManager must be a boolean')
  const s = ctx.session, b = typeof a.action === 'string' ? s.buttons.get(a.action) : null
  if (!b || b.kind !== 'do') return refuse(STALE, 'dcroom_plan', ctx)
  if (s.job?.state === 'running') return refuse('上一個動作還在跑，等它做完再按。', 'dcroom_plan', ctx)
  if (typeof a.withManager === 'boolean') s.manager = a.withManager
  const p = b.plan, run = { how: p.how, slot: p.slot ?? 'setup' }
  if (p.how === 'backend') {
    run.argv = withManager(p.argv, managerOn(s))
    run.timeoutMs = p.argv[0] === 'removal' ? T.remove : p.argv[0] === 'manager' ? T.helper : T.run
  } else if (p.how === 'link') {
    const args = linkArgs(p.what, a.text ?? '')
    if (typeof args === 'string') return refuse(args, 'dcroom_plan', ctx)
    Object.assign(run, { how: 'backend', argv: args, timeoutMs: T.run })
  } else if (p.how === 'get-python' || p.how === 'switch-python') {
    run.pin = readPin()
    if (!run.pin) return refuse(FETCH_FAILED.pin, 'dcroom_plan', ctx)
  } else if (p.how === 'join' || p.how === 'start') {
    const label = (a.label ?? '').trim()
    if (p.how === 'join' && label && (!LABEL.test(label) || label === '全部')) return refuse('名牌只能用文字、數字、底線、連字號或點號，最多 40 字，也不能叫「全部」。', 'dcroom_plan', ctx)
    if (p.how === 'join') run.label = label || null
    // 兼不兼跑常駐小程式：在面板上選過就照選的。沒選過：「啟動」照卡上寫的預設；「登記並啟動」到執行時才問設定程式（這裡不為了問而多跑東西）
    run.manager = p.how === 'start' ? managerOn(s) && s.lastSetup?.facts?.can_manager !== false : s.manager
  }
  for (const [k, c] of codes) if (Date.now() - c.at > T.life) codes.delete(k)
  const code = randomUUID()
  codes.set(code, { thread: ctx.thread, button: a.action, name: b.name, label: b.label, run, at: Date.now() })
  return { code, name: b.name, label: b.label, lines: linesFor(b, run, ctx), goodForSeconds: Math.round(T.life / 1000) }
}
/** 拿確認碼換一次執行。不管對不對，這個確認碼都立刻作廢。 */
function take(ctx, code) {
  const c = typeof code === 'string' ? codes.get(code) : undefined
  if (c) codes.delete(code)
  const why = !ctx.thread ? NO_THREAD
    : !c ? '這個確認已經用過、過期了，或不是面板發的。請重新按一次按鈕。'
      : c.thread !== ctx.thread ? '這個確認是另一個對話拿的，這裡不能用。'
        : Date.now() - c.at > T.life ? '這個確認超過 5 分鐘，過期了。請重新按一次按鈕。' : null
  return why ? refuse(why, 'dcroom_do', ctx) : c
}

// ── 工作：確定過的動作在這裡跑，頁面用工作編號問進度（Codex 的工具最多等 300 秒）──
const jobView = j => ({ id: j.id, name: j.name, label: j.label, state: j.state, startedAt: j.startedAt, endedAt: j.endedAt, lines: [...j.lines], result: j.result, followMs: T.job + T.jobSpare })
async function toolDo(ctx, a) {
  const c = take(ctx, a.code)
  if (c.refused) return c
  const s = ctx.session
  if (s.job?.state === 'running') return refuse('上一個動作還在跑，等它做完再按。', 'dcroom_do', ctx)
  const job = { id: randomUUID(), thread: ctx.thread, name: c.name, label: c.label, state: 'running', startedAt: iso(), endedAt: null, lines: [], result: null, acked: false }
  ctx.until = Date.now() + T.job // 整件的時限：每一步都只拿得到剩下的時間（runSetup、within）
  for (const [k, j] of jobs) if (j.state === 'done' && Date.now() - Date.parse(j.endedAt) > 3600_000) jobs.delete(k)
  jobs.set(job.id, job); s.job = job
  if (c.run.argv?.[0] === 'removal') removedHere = true // 從這裡開始，不見的紀錄檔就不再建
  log('do', { thread: tail8(ctx.thread), name: c.name, how: c.run.how, argv: c.run.argv }, true)
  job.done = (async () => {
    let result
    try { result = await RUNNERS[c.run.how](ctx, c.run, t => job.lines.push(t)) } catch (e) {
      log('do-crashed', { name: c.name, raw: cause(e), at: String(e?.stack ?? '').split('\n')[1]?.trim().slice(0, 160) })
      result = { ok: null, say: '面板的程式出錯了，不知道這一步有沒有做成。按「重新檢查」看現況。', raw: cause(e), rollback: null, screen: null }
    }
    // 設定那一格的事做完時多半重看過現況（第 1 步做完，掛勾才查得到）：結果帶著那時候的掛勾，頁面不用為了它再讀一次
    Object.assign(job, { result: { rollback: null, ...result, hooks: result.screen?.slot === 'setup' ? hooksNow(ctx) : null }, state: 'done', endedAt: iso() })
    log('did', { thread: tail8(ctx.thread), name: c.name, ok: result.ok, state: result.screen?.card?.state, raw: result.raw, rollback: result.rollback })
    leave()
  })()
  await Promise.race([job.done, sleep(T.quick)])
  return { job: jobView(job) } // 這個回答可能到不了頁面（分頁剛好關掉）：不在這裡算「交代過了」
}
async function toolJob(ctx, a) {
  const j = typeof a.job === 'string' ? jobs.get(a.job) : undefined
  if (!ctx.thread) return refuse(NO_THREAD, 'dcroom_job', ctx)
  if (!j || j.thread !== ctx.thread) return refuse('這個對話沒有這個工作（可能是別的對話的，或面板重開過）。按「重新檢查」看現況。', 'dcroom_job', ctx)
  if (a.ack !== undefined && typeof a.ack !== 'boolean') throw bad('ack must be a boolean')
  await Promise.race([j.done, sleep(a.ack === true ? 0 : T.wait)])
  if (a.ack === true && j.state === 'done') j.acked = true // 頁面說：這個工作編號的結果已經顯示在畫面上了。只有這樣才不再帶它
  return { job: jobView(j) }
}
/** 這一步有沒有做成。討論室的 Python 不見了（回來的是「要不要下載」那張卡）：設定程式根本沒跑，不算做成。 */
const okOf = a => (isLost(a) ? null : offersPython(a) ? false : !['stuck', 'blocked'].includes(a.state))
/** 「啟動」回的是「等一下」、又給了啟動的按鈕：這一次什麼都沒啟動（別的安裝、搬移或啟動正佔著，或舊的還沒停）。那不是「正在起來」，等也等不到。 */
const notStarted = st => st.state === 'waiting' && st.action?.id === 'start'
/** 沒啟動的原因。設定程式這時多半沒有原始訊息（原因只寫在它那一句裡）：把那一句也留下，「詳細」和紀錄檔才找得到為什麼。 */
const whyNotStarted = st => [st.facts.raw, st.say].filter(x => typeof x === 'string' && x).join('｜').slice(0, 600) || undefined
/** 啟動沒成時，設定程式的話叫人按的是它自己那顆啟動按鈕。這張卡上的那一顆叫別的名字時（收回登記後卡回到第 7 步，是「登記並啟動」），話裡的名字跟著改：
 *  結果那一句不叫人去按卡上沒有的按鈕。卡上沒有啟動的按鈕就照原話。 */
const START_LABELS = ['再啟動一次', '啟動收件程式']
function sayOnCard(text, screen) {
  const b = screen?.card?.buttons?.find(x => x.name === 'start') ?? screen?.card?.buttons?.find(x => x.name === 'join-and-start')
  if (!b || typeof text !== 'string') return text
  return START_LABELS.filter(n => n !== b.label).reduce((t, n) => t.replaceAll(`「${n}」`, () => `「${b.label}」`), text)
}
// 跑共用資料夾裡的 ai_room_codex.py（登記、退出登記）。-I：不看 PYTHON* 環境變數、不把工作資料夾和使用者的 site-packages 放進找模組的路徑。
// 登記那一條在專案資料夾跑（預設名牌照它的名字取）：專案裡剛好有 json.py 這種檔名，也不會被當成模組載入。
const CLI_FLAGS = ['-I', '-B']
const RUNNERS = {
  async backend(ctx, r) {
    const got = await runSetup(ctx, r.argv, r.timeoutMs), lost = isLost(got) || offersPython(got)
    // 有些按鈕做完回的就是「現況」（例如機器人編號選了留著、再查一次）：那不是某一步的卡，照平常那樣從現況往下看
    const now = !lost && Array.isArray(got.facts.checks) && 'finished' in got.facts
    if (lost || r.slot === 'setup') return { ok: okOf(got), say: now ? '' : got.say, raw: got.facts.raw, screen: setupScreen(ctx, now || (got.state === 'done' && got.facts.stay !== true && !lost) ? await walk(ctx) : await backTo7(ctx, got)) }
    if (r.slot === 'manager') return { ok: okOf(got), say: got.say, screen: managerScreen(ctx, got) }
    const kept = keepRemoval(ctx, got, r.argv), screen = removalScreen(ctx, kept)
    // 背景那一段還沒有結果：這一步是「開始了，還沒做完」，不是「做好了」（pending；頁面照這個寫）
    return outPending(kept) ? { ok: null, pending: true, say: OUT_WAIT_SAY, screen } : { ok: okOf(got), say: got.say, screen }
  },
  async start(ctx, r, say) {
    say('啟動收件程式…')
    ctx.session.started = null
    const st = await runSetup(ctx, withManager(['do', 'start', '--side', SIDE], r.manager === true), T.helper)
    if (isLost(st) || offersPython(st) || ['stuck', 'blocked'].includes(st.state)) return { ok: okOf(st), say: st.say, raw: st.facts.raw, screen: setupScreen(ctx, st) } // 沒啟動成：不往下查
    if (notStarted(st)) { // 這次什麼都沒啟動：不等它起來，只看一次現況。卡照現況畫（不用那張「等一下」的：它會叫頁面一直自動檢查、叫人去對話送話）
      say('這次沒有啟動，看收件程式現在的狀況…')
      const screen = setupScreen(ctx, await backTo7(ctx, await runSetup(ctx, ['check', '--step', '8', '--side', SIDE])))
      return { ok: false, say: sayOnCard(st.say, screen), raw: whyNotStarted(st), screen }
    }
    remember(ctx, st)
    say('看收件程式有沒有起來…')
    const w = await runSetup(ctx, ['check', '--step', '8', '--side', SIDE, '--watch'])
    return { ok: okOf(w), say: w.say, raw: w.facts.raw ?? startRaw(startFacts(st.facts), w) ?? undefined, screen: setupScreen(ctx, await backTo7(ctx, carry(st, w))) }
  },
  'get-python': runFetch, 'switch-python': runSwitch, repoint: (ctx, r, say) => repointNow(ctx, say), join: runJoin,
  async leave(ctx, r, say) {
    const py = await findPython()
    if (py.ok !== true) return { ok: false, say: `${py.why}，所以沒辦法退出登記。`, screen: setupScreen(ctx, pythonOffer(py)) }
    say('退出登記…')
    const l = await run(py.path, [...CLI_FLAGS, join(ROOM, 'ai_room_codex.py'), 'leave-room'], { env: envWith({ CODEX_THREAD_ID: ctx.thread }), timeoutMs: within(ctx, T.run) })
    const end = entryOf(ctx.thread), gone = end.ok === true && !end.entry
    if (gone) ctx.session.started = null
    if (!gone) log('leave-failed', { thread: tail8(ctx.thread), raw: reasonOf(l), registry: end.why })
    return { ok: gone ? true : end.ok === true ? false : null, say: gone ? '這個對話已經退出登記。' : end.ok === true ? `退出登記沒有成功：${reasonOf(l)}` : `看不出有沒有退出登記（${end.why}）`,
      raw: gone ? undefined : reasonOf(l), screen: setupScreen(ctx, await walk(ctx)) }
  },
}

// ── 下載討論室自己的 Python（照 dcroom-setup 技能的做法：自己的資料夾、核對 SHA-256、解壓縮、試跑、由新的 Python 收尾）──
// 前兩句各自包起來：公司電腦的「受限語言模式」不准設這兩樣，失敗就略過，不要還沒連線就停。
// 下載失敗時只印一行原因（UTF-8）：PowerShell 原本的錯誤是主控台的編碼，原因在第一行、後面一大段收尾。
const PS_FETCH = "$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'; " +
  'try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}; try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}; ' +
  'try { Invoke-WebRequest -UseBasicParsing -Uri $env:AI_ROOM_FETCH_URL -OutFile $env:AI_ROOM_FETCH_OUT } ' +
  'catch { $m = [string]$_.Exception.Message; try { [Console]::Error.WriteLine($m) } catch { Write-Output $m }; exit 1 }'
const sha256 = file => new Promise(done => { const h = createHash('sha256'); createReadStream(file).on('data', d => h.update(d)).on('end', () => done(h.digest('hex'))).on('error', () => done(null)) })
/** 交給設定程式收尾，用這一份 Python 自己跑：標記成討論室的、把 python.txt 指過去。
 *  回 { why: null, say }（換好了）、{ why: 'busy', say }（這一份做好、也記下來了，只剩 python.txt 正被使用、還沒換過去：這不算換好）或 { why, text, raw }（沒成）。 */
async function adoptCopy(ctx, exe, tag) {
  const fin = await runWith(exe, ['private-python', '--tag', tag, '--side', SIDE], within(ctx, T.run)) // 回答掉了不重跑：之後重新找一次 Python、重新查現況
  if (fin.facts.lost === true) return { why: 'finish', text: FETCH_FAILED.finish, raw: fin.facts.raw }
  const pv = isObj(fin.facts.private) ? fin.facts.private : null
  // 設定程式自己出錯時的回答沒有 private：照它說的話回，結果算「不知道」（標記檔可能已經寫了）
  if (!pv) return { why: 'finish', text: fin.say.replace(/[。，]+$/, ''), raw: `error=${String(fin.facts.error ?? 'no-private').slice(0, 40)}` }
  if (pv.why === 'note_busy') return { why: 'busy', say: fin.say }
  if (pv.ok !== true) return { why: 'refused', text: fin.say.replace(/[。，]+$/, ''), raw: `why=${String(pv.why).slice(0, 40)}` }
  return { why: null, say: fin.say }
}
/** 開機捷徑、排程和正在跑的收件程式，換到掛勾現在用的那一份 Python（設定程式的 do repoint，兩邊一起）。
 *  「等一下」（有幾處還沒換完）不算做好了：結果是「開始了，還沒做完」，哪幾處在那一句話裡逐項列著。 */
async function repointNow(ctx, say, lead = '') {
  // 這次呼叫剩的時間不夠設定程式把兩邊換完：不開始。做到一半被時限結束掉，收件程式可能停著沒起來；其餘幾處留給「把這幾處也換過去」（那是新的一次呼叫，時間是滿的）
  if (leftOf(ctx) < T.helper + T.spare) return { ok: null, pending: true, say: `${lead}${REPOINT_LATER}`, raw: 'why=no-time', screen: setupScreen(ctx, await walk(ctx)) }
  say('把開機捷徑、排程和收件程式換到掛勾現在用的 Python…')
  const got = await runSetup(ctx, ['do', 'repoint', '--side', SIDE], T.helper), lost = isLost(got) || offersPython(got), wait = !lost && got.state === 'waiting'
  return { ok: lost ? okOf(got) : wait ? null : got.state === 'done', ...(wait ? { pending: true } : {}), say: `${lost ? '' : lead}${got.say}`, raw: got.facts.raw, screen: setupScreen(ctx, await walk(ctx)) }
}
/** 設定完成、討論室用的是這台原本的 Python 時的那一顆：換成討論室自己的一份，再把其餘幾處一起換過去。
 *  已經有下載好、標記是這一版、試跑得起來的一份就用它（上一次 python.txt 被佔著沒換成，再按就是走這裡）；沒有才下載。
 *  python.txt 沒換成（被佔著、或讀回來不是討論室的那一份）就停：捷徑、排程和收件程式都不動。 */
async function runSwitch(ctx, r, say) {
  const pin = r.pin, shown = async () => setupScreen(ctx, await walk(ctx))
  const after = async fin => {
    if (fin.why === 'busy') return { ok: null, pending: true, say: SWITCH_BUSY, raw: 'why=note_busy', screen: await shown() }
    const tag = notedTag() // 讀回來：設定程式選的可能是另一份做好的，那也算；要的是 python.txt 現在寫的是討論室資料夾裡、做好的那一份
    if (notedOwn() !== null || !tag || !copyOf(tag, pin)) return { ok: false, say: SWITCH_UNREAD, raw: 'why=not-noted', screen: await shown() }
    kept = null
    return repointNow(ctx, say, '掛勾已經改用討論室自己的 Python。')
  }
  for (const tag of copies()) {
    const c = copyOf(tag, pin)
    if (!c) continue
    say('這台已經有討論室自己的 Python，試跑…')
    if ((await probe(c.path, pin, within(ctx, T.probe))).ok !== true) continue
    say('交給設定程式換過去…')
    const fin = await adoptCopy(ctx, c.path, tag)
    if (fin.why && fin.why !== 'busy') return { ok: fin.why === 'finish' ? null : false, say: `沒有換成討論室自己的 Python：${fin.text}。`, raw: fin.raw, screen: await shown() }
    return after(fin)
  }
  return runFetch(ctx, r, say, after)
}
async function runFetch(ctx, r, say, after = null) {
  const pin = r.pin
  const end = async (why, text, raw) => { // 失敗的那一份留著不刪：移除外掛時一起處理
    lastFetch = why ? { why, say: text, raw } : null
    if (why) log('python-download-failed', { why, raw })
    kept = null
    return { ok: !why ? true : why === 'finish' ? null : false, say: why ? `下載 Python 沒有成功：${text}。` : text, raw, screen: setupScreen(ctx, await walk(ctx)) }
  }
  const id = randomUUID().replace(/-/g, ''), tag = `${pin.version}-${id.slice(0, 12)}`, folder = join(ROOM, 'python', tag), zip = join(folder, 'python.zip.part')
  try { mkdirSync(join(ROOM, 'python'), { recursive: true }); mkdirSync(folder); writeFileSync(join(folder, CLAIM), id, { flag: 'wx' }) } catch (e) { return end('place', FETCH_FAILED.place, cause(e)) }
  const top = dirname(ROOM), rel = p => relative(top, p) // curl 和 tar 拿相對路徑：帳號名稱是什麼字都不影響
  say(`正在從 python.org 下載 Python ${pin.version}（約 ${pin.size}）…`)
  // 兩種下載方式共用一個時限（T.fetch，約 5 分鐘）。curl 的 --max-time 是每一次嘗試的，--retry-max-time 讓它超過時間就不再重來
  const until = Date.now() + T.fetch
  // -q 要排第一個：不讀擁有者自己的 curl 設定檔（.curlrc、_curlrc），他替自己設的代理、輸出位置、略過憑證檢查都不帶進來
  let got = await run(join(SYS32, 'curl.exe'), ['-q', '--fail', '--location', '--proto', '=https', '--proto-redir', '=https', '--tlsv1.2', '--ssl-revoke-best-effort', '--retry', '3', '--retry-delay', '2', '--retry-max-time', '270',
    '--connect-timeout', '20', '--max-time', '280', '--max-filesize', String(pin.max_bytes), '--silent', '--show-error', '--output', rel(zip), pin.url], { cwd: top, timeoutMs: within(ctx, T.fetch) })
  if (got.code !== 0) {
    const first = reasonOf(got), left = until - Date.now()
    if (left < T.fetch / 5) return end('slow', FETCH_FAILED.slow, `curl：${first}`) // 時間幾乎用完：網路慢，換一種方式也一樣慢，不再等一輪
    say('換另一種方式再下載一次…')
    got = await run(join(SYS32, 'WindowsPowerShell', 'v1.0', 'powershell.exe'), ['-NoProfile', '-NonInteractive', '-Command', PS_FETCH],
      { cwd: top, timeoutMs: within(ctx, left), env: envWith({ AI_ROOM_FETCH_URL: pin.url, AI_ROOM_FETCH_OUT: rel(zip) }) })
    if (got.code !== 0) return end('net', FETCH_FAILED.net, `curl：${first}；PowerShell：${reasonOf(got)}`)
  }
  say('核對下載的檔案…')
  let size = 0
  try { size = statSync(zip).size } catch {}
  const sum = size > 0 && size <= pin.max_bytes ? await sha256(zip) : null
  if (sum !== pin.sha256) return end('mismatch', FETCH_FAILED.mismatch, `大小 ${size}，SHA-256 ${sum ?? '沒算'}`)
  say('解壓縮…')
  got = await run(join(SYS32, 'tar.exe'), ['-xf', rel(zip), '-C', rel(folder)], { cwd: top, timeoutMs: within(ctx, T.unpack) })
  if (got.code !== 0) return end('unpack', FETCH_FAILED.unpack, reasonOf(got))
  say('試跑這份 Python…')
  const exe = join(folder, 'python.exe'), p = await probe(exe, pin, within(ctx, T.probe))
  if (p.ok !== true) return end(p.spawn ? 'blocked' : 'modules', FETCH_FAILED[p.spawn ? 'blocked' : 'modules'], p.raw)
  say('交給設定程式收尾…')
  const fin = await adoptCopy(ctx, exe, tag)
  if (fin.why && fin.why !== 'busy') return end(fin.why, fin.text, fin.raw)
  if (after) { lastFetch = null; kept = null; return after(fin) }
  if (fin.why !== 'busy') return end(null, fin.say)
  // 下載、檢查都好了，但 python.txt 正被使用、還沒換過去：不說「做好了」。設定程式那一句寫著接下來按什麼
  const done = await end(null, fin.say)
  return { ...done, ok: null, pending: true, raw: 'why=note_busy' }
}

// ── 登記並啟動。收回登記的條件：這一次新加的、之後沒被別人改過；本來就登記著的永遠不動；看不清楚就不收回 ──
function entryOf(thread) { // 名冊（registry.json）裡這個對話的那一筆
  try {
    const data = JSON.parse(readFileSync(join(ROOM, 'registry.json'), 'utf8').replace(/^\uFEFF/, ''))
    const list = Array.isArray(data?.sessions) ? data.sessions : []
    return { ok: true, entry: list.find(e => isObj(e) && e.side === SIDE && e.session === thread) ?? null }
  } catch (e) {
    if (e?.code === 'ENOENT') return { ok: true, entry: null }
    log('registry-unreadable', { raw: cause(e) })
    return { ok: null, entry: null, why: '名冊的檔案讀不到，或內容壞了', raw: cause(e) }
  }
}
const stable = v => JSON.stringify(v, (k, x) => (isObj(x) ? Object.fromEntries(Object.keys(x).sort().map(n => [n, x[n]])) : x))
async function runJoin(ctx, r, say) {
  const py = await findPython()
  if (py.ok !== true) return { ok: false, say: `${py.why}，所以沒有登記。`, screen: setupScreen(ctx, pythonOffer(py)) }
  const cli = join(ROOM, 'ai_room_codex.py'), env = envWith({ CODEX_THREAD_ID: ctx.thread }), before = entryOf(ctx.thread)
  let added = null
  const back = async () => {
    if (before.ok !== true) return { done: null, why: `登記之前${before.why}，看不出這次有沒有新加登記，所以沒有收回` }
    if (before.entry) return { done: false, why: '這個對話本來就登記著，沒有動它' }
    const now = entryOf(ctx.thread)
    if (now.ok !== true) return { done: null, why: `現在${now.why}，所以沒有收回` }
    if (!now.entry) return { done: false, why: added ? '這次的登記已經不在名冊上了' : '這次沒有登記上去，沒有東西要收回' }
    if (!added) return { done: null, why: '看不出名冊上這一筆是不是這次新加的，所以沒有收回' }
    if (stable(now.entry) !== added) return { done: false, why: '這次的登記之後被更新過，沒有收回' }
    if (leftOf(ctx) < T.spare) return { done: false, why: '這件事已經做到時間上限，沒有再去收回這次的登記；卡上有「退出登記」可以按' } // 不拿剩下的一點點時間去跑一條會改名冊的指令
    say('收件程式沒起來，收回這次的登記…')
    const l = await run(py.path, [...CLI_FLAGS, cli, 'leave-room'], { env, timeoutMs: within(ctx, T.run) })
    const end = entryOf(ctx.thread)
    if (end.ok === true && !end.entry) return { done: true, why: '這次新加的登記已經收回' }
    log('leave-failed', { thread: tail8(ctx.thread), raw: reasonOf(l), registry: end.why })
    return { done: end.ok === true ? false : null, why: `收回登記沒有成功：${reasonOf(l)}` }
  }
  const stays = () => { const left = entryOf(ctx.thread); return left.ok !== true || !!left.entry }
  /** 明確沒做成：照條件收回。收回了就重新看一次現況（卡會回到第 7 步）。 */
  const fail = async (shown, text, raw) => {
    const rollback = await back()
    const a = rollback.done === true || !shown ? await walk(ctx) : shown
    const screen = setupScreen(ctx, a, { leave: stays() && a.facts.collector_running !== true })
    return { ok: false, say: sayOnCard(text, screen), raw, rollback, screen }
  }
  /** 結果不明：現況已經查過（回答掉了的那一次會改查 status），不自動收回，留一個「退出登記」給使用者按。 */
  const unclear = async (shown, text, raw) => {
    const a = shown ?? await walk(ctx), screen = setupScreen(ctx, a, { leave: stays() })
    return { ok: null, say: sayOnCard(text, screen), raw: raw ?? a.facts.raw, rollback: { done: false, why: '結果不明，所以沒有收回登記' }, screen }
  }
  say('登記這個對話…')
  // 只有這一條在專案資料夾跑：沒填名牌時，共用程式用工作資料夾的名字取名牌（Codex-<專案資料夾名>），跟在對話裡說「加入 Discord」一樣
  const j = await run(py.path, [...CLI_FLAGS, cli, 'join-room', ...(r.label ? [`--label=${r.label}`] : [])], { env, cwd: ctx.project.ok === true ? ctx.project.dir : HOME, timeoutMs: within(ctx, T.run) })
  const after = entryOf(ctx.thread)
  if (before.ok === true && !before.entry && after.ok === true && after.entry) added = stable(after.entry)
  if (j.error || j.timedOut || j.code !== 0) log('join-failed', { thread: tail8(ctx.thread), raw: reasonOf(j) })
  if (j.error || j.timedOut) return unclear(null, `不知道登記有沒有成功：${reasonOf(j)}`, reasonOf(j))
  if (j.code !== 0) return fail(null, `登記沒有成功：${tailOf(lastLine(j.stderr) || `結束碼 ${j.code}`)}`, reasonOf(j)) // 登記失敗時名冊可能已經多了一筆
  say('確認名冊看得到這個對話…')
  const c7 = ['check', '--step', '7', '--side', SIDE, '--session', ctx.thread], c8 = ['check', '--step', '8', '--side', SIDE]
  let last = await runSetup(ctx, c7)
  for (const until = Math.min(Date.now() + T.step7, ctx.until ?? Infinity); last.state === 'waiting' && !isLost(last) && Date.now() < until;) { await sleep(T.every); last = await runSetup(ctx, c7) }
  if (isLost(last)) return unclear(last, `不知道登記有沒有完成：${last.say}`)
  if (last.state !== 'done') return fail(last, last.say, last.facts.raw) // 收件程式還沒啟動
  let manager = r.manager
  if (manager !== false) { // 沒選過：照這台上次的設定；選了兼跑：另一邊已經在跑就不兼跑
    say('看這台之前怎麼設定的…')
    const look = await runSetup(ctx, c8)
    if (isLost(look)) return unclear(look, `登記好了，但看不到這台的設定，所以還沒啟動收件程式：${look.say}`)
    if (manager === null) { manager = look.step === 8 && look.facts.manager_default === true; say(`這台上次的設定：${manager ? '兼跑' : '不兼跑'}常駐小程式，照這個啟動。`) }
    if (look.facts.can_manager === false) manager = false
  }
  say('啟動收件程式…')
  ctx.session.started = null
  const st = await runSetup(ctx, withManager(['do', 'start', '--side', SIDE], manager === true), T.helper)
  // 「等一下、再按啟動」也是沒啟動成（notStarted）：不能當成「正在起來」去等它，那樣登記會留著、原因也不見
  const failed = !isLost(st) && (['stuck', 'blocked'].includes(st.state) || notStarted(st))
  if (!isLost(st) && !failed) remember(ctx, st)
  let w
  if (isLost(st) || failed) { // 啟動的回答掉了（不重跑）或說沒成功：只看一次現況
    say(failed ? '啟動沒有成功，看收件程式現在的狀況…' : '啟動的回答沒有收到，改查現況…')
    w = await runSetup(ctx, c8)
  } else {
    say('看收件程式有沒有起來…')
    w = await runSetup(ctx, [...c8, '--watch'])
  }
  if (isLost(w)) return unclear(w, `不知道收件程式有沒有啟動：${w.say}`)
  const shown = carry(st, w), running = w.step === 8 && typeof w.facts.collector_running === 'boolean' ? w.facts.collector_running : null
  const text = failed ? st.say : w.say, raw = (failed ? (notStarted(st) ? whyNotStarted(st) : st.facts.raw) : w.facts.raw) ?? startRaw(shown.facts, w) ?? undefined
  if (['done', 'waiting'].includes(w.state) || running === true) { // 收件程式在跑或正在起來：登記留著
    const ok = !failed && !['stuck', 'blocked'].includes(w.state), screen = setupScreen(ctx, shown)
    return { ok, say: sayOnCard(text, screen), raw, rollback: ok ? null : { done: false, why: running === true ? '收件程式在跑，登記留著' : '收件程式正在啟動，登記留著' }, screen }
  }
  if (running === false) return fail(shown, text, raw)
  return unclear(shown, `看不出收件程式有沒有在跑：${text}`, raw)
}

// ── 工具：開網址。只開這個對話目前卡上的連結，而且再驗一次固定的開頭；交給 Windows 的殼去開，瀏覽器不算我們帶起來的 ──
async function toolOpen(ctx, a) {
  if (!ctx.thread) return refuse(NO_THREAD, 'dcroom_open_url', ctx)
  const url = typeof a.which === 'string' ? ctx.session.links.get(a.which) : undefined, which = String(a.which ?? '').split('.').pop()
  if (!url || !okUrl(which, url)) return refuse('這個連結不是這個對話目前畫面上的。按「重新檢查」再試。', 'dcroom_open_url', ctx)
  const r = await run(join(SYSROOT, 'explorer.exe'), [url], { timeoutMs: 15000 }) // explorer 的結束碼不代表有沒有開成
  if (r.error || r.timedOut) { log('open-url-failed', { which, raw: reasonOf(r) }); return { asked: false, url, opened: tri(false, '沒辦法請 Windows 打開這個網址，請把它複製到瀏覽器。', { raw: reasonOf(r) }) } }
  return { asked: true, url, opened: tri(null, '已經請 Windows 打開；面板看不到瀏覽器有沒有真的開。沒開的話，把這個網址複製到瀏覽器。') }
}

// ── MCP ──
const READS = { readOnlyHint: true, destructiveHint: false, openWorldHint: false }
const CHECKS = { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: true }
const WRITES = { readOnlyHint: false, destructiveHint: true, idempotentHint: false, openWorldHint: true }
const PAGE_ONLY = { ui: { visibility: ['app'] } } // 模型看不到這些工具，不佔對話的上下文
const obj = (properties = {}, required = []) => ({ type: 'object', properties, required })
const TOOLS = [
  { name: 'open_dcroom_setup', title: TITLE, description: 'Opens the Discord AI room setup panel beside this conversation. Changes nothing.', inputSchema: obj(), annotations: READS,
    _meta: { ui: { resourceUri: URI, visibility: ['app'] }, 'openai/ui': { entrypoints: [{ type: 'thread' }] } } }, // 全部只給面板用：模型看不到入口，不能替使用者把面板開起來
  { name: 'dcroom_read', title: '重新檢查', description: 'Reads where setup stands for the panel. Changes no setting; it runs the checks of the steps in order, and at step 8 that check may send the one wake test in Discord.', annotations: CHECKS, _meta: PAGE_ONLY,
    inputSchema: obj({ view: { type: 'string', enum: ['setup', 'status', 'manager', 'removal'] }, pick: { type: 'string' } }) },
  { name: 'dcroom_check', title: '查一步', description: 'Checks one setup step for the panel.', annotations: CHECKS, _meta: PAGE_ONLY,
    inputSchema: obj({ step: { enum: [1, 2, 3, 4, 5, 6, 7, 8, 'second', 'plugin-out'] }, withManager: { type: 'boolean' } }, ['step']) },
  { name: 'dcroom_plan', title: '列出要做什麼', description: 'Says what one button of the panel would do and gives a one-time code for it. Does nothing else.', annotations: READS, _meta: PAGE_ONLY,
    inputSchema: obj({ action: { type: 'string' }, text: { type: 'string' }, label: { type: 'string' }, withManager: { type: 'boolean' } }, ['action']) },
  { name: 'dcroom_do', title: '確定', description: 'Does what a one-time code was given for, after the person confirmed in the panel.', annotations: WRITES, _meta: PAGE_ONLY,
    inputSchema: obj({ code: { type: 'string' } }, ['code']) },
  { name: 'dcroom_job', title: '看進度', description: 'Reads how a confirmed action of the panel is going; with ack, the page says it has shown that result.', annotations: READS, _meta: PAGE_ONLY, inputSchema: obj({ job: { type: 'string' }, ack: { type: 'boolean' } }, ['job']) },
  { name: 'dcroom_open_url', title: '開網址', description: 'Opens one link shown on the panel in the browser.', annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: true }, _meta: PAGE_ONLY,
    inputSchema: obj({ which: { type: 'string' } }, ['which']) },
]
const CALLS = { dcroom_read: toolRead, dcroom_check: toolCheck, dcroom_plan: toolPlan, dcroom_do: toolDo, dcroom_job: toolJob, dcroom_open_url: toolOpen }
async function handle(method, params) {
  switch (method) {
    case 'initialize': return { protocolVersion: PROTOCOL, capabilities: { tools: {}, resources: {}, experimental: { 'codex/sandbox-state': {} } }, serverInfo: { name: NAME, title: TITLE, version: VERSION } }
    case 'ping': return {}
    case 'tools/list': return { tools: TOOLS }
    case 'resources/list': return { resources: [{ uri: URI, name: TITLE, mimeType: MIME }] }
    case 'resources/templates/list': return { resourceTemplates: [] }
    case 'resources/read': {
      if (params.uri !== URI) throw bad('Unknown resource')
      let page
      try { page = readFileSync(join(here, 'page.html'), 'utf8') } catch (e) { log('page-missing', { raw: cause(e) }); throw bad('The panel page is missing from the plugin', -32603) }
      return { contents: [{ uri: URI, mimeType: MIME, text: page.replaceAll('__VERSION__', VERSION),
        _meta: { ui: { prefersBorder: false, csp: {}, permissions: { clipboardWrite: {} } }, 'openai/ui': { availableDisplayModes: ['inline', 'fullscreen'], preferredDisplayMode: 'fullscreen' } } }] }
    }
    case 'tools/call': {
      const a = isObj(params.arguments) ? params.arguments : {}
      if (params.name === 'open_dcroom_setup') return { content: [{ type: 'text', text: 'ok' }], structuredContent: { version: VERSION } }
      if (!Object.hasOwn(CALLS, params.name)) throw bad('Unknown tool')
      const ctx = ctxOf(params._meta)
      // 太長的不看（先擋，後面那條檢查才不會算很久）；像金鑰的字：不做，紀錄裡也只留這一句
      const out = tooBig(a) ? refuse(TOO_BIG, params.name, ctx) : hasToken(a) ? refuse(TOKEN_REFUSED, params.name, ctx) : await CALLS[params.name](ctx, a)
      return { content: [{ type: 'text', text: out.refused ? 'refused' : 'ok' }], structuredContent: out }
    }
    default: throw bad('Method not found', -32601)
  }
}

process.stdout.on('error', () => {}) // App 先關掉管線時，不要因為寫不出去而報錯
const send = m => process.stdout.write(JSON.stringify({ jsonrpc: '2.0', ...m }) + '\n')
const rl = createInterface({ input: process.stdin })
let open = 0, closing = false
const leave = () => { if (closing && !open && ![...jobs.values()].some(j => j.state === 'running')) process.exit(0) } // 確定過的動作讓它做完（都有時限）
rl.on('line', line => { void reply(line) })
rl.on('close', () => { closing = true; leave() })
async function reply(line) {
  let m
  try { m = JSON.parse(line) } catch { return }
  if (m?.id === undefined || !m.method) return
  open++
  try { send({ id: m.id, result: await handle(m.method, m.params ?? {}) }) } catch (e) {
    if (!Number.isInteger(e?.code)) log('crashed', { method: m.method, tool: m.params?.name, raw: cause(e), at: String(e?.stack ?? '').split('\n')[1]?.trim().slice(0, 160) })
    send({ id: m.id, error: { code: Number.isInteger(e?.code) ? e.code : -32603, message: scrub(String(e?.message ?? 'Internal error')).slice(0, 300) } })
  }
  open--
  leave()
}
