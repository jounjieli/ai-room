// Codex 設定面板的頁面（codex/panel/page.html）的測試：假的「Codex 外殼」加不開視窗的 Chrome。
// 頁面放在框裡，按鈕的呼叫由外殼轉給真的 server.mjs（對話代號和專案資料夾由外殼帶，像 Codex 那樣），
// server.mjs 要啟動的每個程式都換成 fake_backend.mjs。這裡像使用者一樣按按鈕、看畫面上的字。
// 不用 Python、不連網、不碰真的 ~/.ai-room、~/.codex、Discord 和 Codex App；Chrome 用臨時的設定資料夾。
//   node tests/codex_panel/host.mjs                  全部測一遍（這台要有 Chrome 或 Edge；沒有就明講沒測，不算過）
//   node tests/codex_panel/host.mjs --shots <資料夾>  順便把幾個畫面存成圖
//   node tests/codex_panel/host.mjs --keep           跑完不刪臨時資料夾
//   node tests/codex_panel/host.mjs --serve [--port 8766]   開著給人用瀏覽器看：網址加 ?scene=step2（有哪些會印出來）、&theme=dark
import { spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url)), repo = dirname(dirname(here)), src = join(repo, 'codex', 'panel')
const flagAt = n => (process.argv.includes(n) ? process.argv[process.argv.indexOf(n) + 1] : null)
const SERVE = process.argv.includes('--serve'), KEEP = process.argv.includes('--keep'), SHOTS = flagAt('--shots')
const work = mkdtempSync(join(tmpdir(), 'dcroom-panel-host-'))
const home = join(work, 'home 使用者 #1'), room = join(home, '.ai-room'), registry = join(room, 'registry.json')
const codexHome = join(work, 'codexhome'), plugin = join(codexHome, 'plugins', 'cache', 'test-market', 'discord-ai-room', '9.9.9')
const fakeDir = join(work, 'fake'), proj = join(work, 'proj 專案 #1')
const sleep = ms => new Promise(r => setTimeout(r, ms))
const sha = data => createHash('sha256').update(data).digest('hex')
const T = n => `${String(n).padStart(8, '0')}-aaaa-4aaa-8aaa-${String(n).padStart(12, '0')}` // 對話代號要長得像真的

// ── 在臨時資料夾組一份外掛（跟 drive.mjs 同一個做法）──
for (const d of [home, fakeDir, proj, join(plugin, 'panel'), join(plugin, 'lib'), join(plugin, '.codex-plugin')]) mkdirSync(d, { recursive: true })
for (const f of ['server.mjs', 'launch.cmd', 'page.html']) copyFileSync(join(src, f), join(plugin, 'panel', f))
copyFileSync(join(src, 'mcp.json'), join(plugin, '.mcp.json'))
writeFileSync(join(plugin, 'lib', 'plugin_setup.py'), '# stand-in: these tests never run Python\n')
const pin = { ...JSON.parse(readFileSync(join(repo, 'plugin', 'python_pin.json'), 'utf8')), sha256: sha('FAKE-PYTHON-ZIP') }
writeFileSync(join(plugin, 'lib', 'python_pin.json'), JSON.stringify(pin))
writeFileSync(join(fakeDir, 'pin.json'), JSON.stringify(pin))
writeFileSync(join(plugin, '.codex-plugin', 'plugin.json'), JSON.stringify({ name: 'discord-ai-room', version: '9.9.9' }))
function makePython() { // 直接放一份「討論室的 Python」（替身）：給 --serve 用；測試本身是按「下載 Python」走出來的
  const tag = `${pin.version}-abcdef123456`, dir = join(room, 'python', tag)
  mkdirSync(dir, { recursive: true })
  writeFileSync(join(dir, 'python.exe'), 'fake python')
  writeFileSync(join(dir, '.ai-room-python.json'), JSON.stringify({ ours: 'discord-ai-room', tag, version: pin.version, sha256: pin.sha256 }))
  writeFileSync(join(room, 'python.txt'), `python\\${tag}\\python.exe\n`)
}

const strip = (env, ...names) => Object.fromEntries(Object.entries(env).filter(([k]) => !names.includes(k.toUpperCase())))
const TIMES = { quick: 300, wait: 4000, step7: 1500, every: 100 }
const envFor = (times = {}) => ({
  ...strip(process.env, 'USERPROFILE', 'HOME', 'HOMEDRIVE', 'HOMEPATH', 'AI_ROOM_HOME', 'CODEX_HOME', 'CODEX_THREAD_ID', 'TEMP', 'TMP', 'APPDATA', 'LOCALAPPDATA', 'COMSPEC', 'SYSTEMROOT', 'WINDIR'),
  USERPROFILE: home, AI_ROOM_HOME: room, CODEX_HOME: 'C:\\not-the-real-codex-home', CODEX_THREAD_ID: 'leaked-from-codex', DCROOM_FAKE_DIR: fakeDir,
  DCROOM_PANEL_TEST: JSON.stringify({ shim: [process.execPath, join(here, 'fake_backend.mjs')], times: { ...TIMES, ...times } }),
})

// ── 真的 server.mjs，用管線講話 ──
class Server {
  constructor(times) {
    this.p = spawn(process.execPath, [join(plugin, 'panel', 'server.mjs'), '--node-from=app'], { stdio: ['pipe', 'pipe', 'pipe'], cwd: plugin, env: envFor(times) })
    this.buf = ''; this.err = ''; this.wait = new Map(); this.id = 1
    this.p.stdout.on('data', d => {
      this.buf += d
      for (let i; (i = this.buf.indexOf('\n')) >= 0;) {
        const line = this.buf.slice(0, i); this.buf = this.buf.slice(i + 1)
        try { const m = JSON.parse(line); this.wait.get(m.id)?.(m); this.wait.delete(m.id) } catch {}
      }
    })
    this.p.stderr.on('data', d => { this.err += d })
    this.exited = new Promise(r => this.p.once('exit', r))
    this.p.once('error', () => {})
  }
  rpc(method, params = {}) {
    const id = this.id++
    return new Promise((ok, no) => {
      const t = setTimeout(() => no(new Error(`timeout: ${method} ${this.err}`)), 60000)
      this.wait.set(id, m => { clearTimeout(t); ok(m) })
      this.p.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n')
    })
  }
  close() { this.p.stdin.end(); return this.exited }
}
let mcp = null
async function boot(times) { // 起一支新的伺服器（像 Codex 重開）
  if (mcp) await mcp.close()
  mcp = new Server(times)
  await mcp.rpc('initialize', { protocolVersion: '2025-06-18', clientInfo: { name: 'host.mjs', version: '0' }, capabilities: {} })
}

// ── 劇本和紀錄（替身照劇本回答）──
const setSc = s => { writeFileSync(join(fakeDir, 'scenario.json'), JSON.stringify(s)); for (const f of ['counters.json', 'progress.json']) rmSync(join(fakeDir, f), { force: true }) }
const records = () => { try { return readFileSync(join(fakeDir, 'record.jsonl'), 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)) } catch { return [] } }
const mark = () => records().length, since = n => records().slice(n)
const did = n => since(n).filter(q => q.kind === 'setup' || q.kind === 'cli').map(q => q.rest.join(' ')) // 設定程式收到的指令
const ans = (state, say, facts = {}, step = null, action = null) => ({ step, state, say, facts, action })
const btn = (id, label, ...args) => ({ id, label, args })
const C = (n, ...more) => ['check', '--step', String(n), '--side', 'codex', ...more]
const ORDER = [1, 2, 4, 5, 6, 7, 8]
const status = (step, checks, more = {}) => ans('todo', `DC 平台還沒設定好：做到第 ${step} 步。`, { side: 'codex', finished: false, step, flow: 'first', checks, ...more })
/** 設定做到第 n 步、那一步的檢查回 answer。 */
const at = (n, answer, extra = {}, statusMore = {}) => ({ answers: { status: status(n, ORDER.filter(s => s >= n).map(s => (s === 7 ? C(7, '--session', '$SESSION') : C(s))), statusMore), [`check ${n}`]: answer, ...extra } })
const regHas = t => { try { return JSON.parse(readFileSync(registry, 'utf8')).sessions.some(e => e.side === 'codex' && e.session === t) } catch { return null } }

const G = '123456789012345678', CH = '223456789012345678', ME = '323456789012345678'
const INV = 'https://discord.com/oauth2/authorize?client_id=423456789012345678&scope=bot&permissions=8'
const TOKEN = `${Buffer.from('123456789012345678').toString('base64')}.GabcDE.${'x'.repeat(38)}` // 長得像金鑰，不是真的
const TOKEN_LIKE = /[\w-]{20,}\.[\w-]{4,}\.[\w-]{20,}/
const SAY = 'Codex 的收件程式這次是在 Codex 裡直接啟動的：Codex 關掉時它會跟著停。排程現在沒有開著，停了不會在幾分鐘內自己回來；下次登入 Windows 時會自己啟動。' // 真的設定程式照現況寫的那一句
const A1 = ans('todo', '還沒把程式放進共用資料夾。', { flow: 'first' }, 1, btn('begin', '開始設定', 'do', 'begin', '--side', 'codex'))
const D1 = ans('done', '放好了。', {}, 1)
const A2 = ans('todo', '還沒告訴面板是哪個 Discord 伺服器。', {}, 2)
// 下面幾句是真的設定程式的原話（plugin_setup.py）：它叫人按的按鈕、叫人回哪一步，面板都要接得上
const A4 = ans('todo', '到 Developer Portal 的 Bot 頁按 Reset Token、Copy，再按「打開金鑰視窗」，在跳出來的小視窗貼上（只會顯示 *）。金鑰不會經過這個對話。', {}, 4, btn('token-window', '打開金鑰視窗', 'do', 'token-window', '--side', 'codex'))
const A4open = ans('waiting', '金鑰視窗開著：在 Bot 頁按 Reset Token、Copy，貼進那個視窗的輸入框（只會顯示 *），按「確定」。', { window_open: true }, 4) // 跟真的一樣：視窗開著時沒有按鈕
const D4 = ans('done', '金鑰檢查過了，加密存好了。', { ok: true, token_saved: true, bot_id: '423456789012345678' }, 4)
const A5 = ans('todo', `機器人還不在這個伺服器裡。打開邀請連結，在 Discord 的頁面上按「授權」（伺服器已經選好了，是 ID ${G} 那個）。機器人會拿到這些權限：管理頻道、傳送訊息。如果授權頁說找不到伺服器，回第 2 步重貼伺服器的連結。`, { invite_url: INV, manager_default: false, in_guild: false, needs: ['管理頻道', '傳送訊息'] }, 5, btn('check-5', '邀請好了，再檢查', 'check', '--step', '5', '--side', 'codex'))
const D5 = ans('done', '機器人在伺服器裡了。', { in_guild: true }, 5)
const A6 = ans('todo', '還沒有頻道。', { guild: G }, 6, btn('channel', '建 #ai-room 頻道', 'do', 'channel', '--side', 'codex'))
const A6who = ans('blocked', '有人在 #ai-room 打了 !我，是你嗎？', { guild: G, channel: CH, roster: '名冊', claim: { name: 'jj_test', id: ME } }, 6, btn('confirm-owner', '是我', 'do', 'confirm-owner', '--user', ME, '--side', 'codex'))
const C7 = { registered: ans('done', '這個對話登記好了。', { label: 'Codex-測試' }, 7), unregistered: ans('todo', '這個對話還沒登記進討論室。', {}, 7, btn('join-room', '登記這個對話', 'check', '--step', '7', '--side', 'codex', '--session', '$SESSION')) }
const startBtn = (label = '啟動收件程式') => btn('start', label, 'do', 'start', '--side', 'codex')
const A8 = ans('todo', '按「啟動收件程式」。', { can_manager: true, manager_default: true, collector_running: false, collecting: false, shortcut: false }, 8, startBtn())
// 啟動的回答照真的設定程式的樣子：一步一筆（what、side、by、result、why、pid、up）；result 的「unknown」是送出了還沒看到起來，不是失敗
const tried = (by, result, more = {}) => ({ what: 'program', side: 'codex', by, result, why: '', pid: null, up: 'no', ...more })
const STARTED = ans('done', '收件程式啟動了。', { started_by: 'direct', started_say: SAY, comes_back: { task: 'no', shortcut: 'yes' },
  start_tried: [tried('task', 'no', { why: 'the task is disabled' }), tried('shell', 'unknown', { why: 'started as process 4100; its lock is not held yet', pid: 4100 }), tried('direct', 'yes', { pid: 4242, up: 'yes' })] }, 8)
const ROUTE = '收件程式這次的啟動方式（不代表已經起來）'
const WATCHING = ans('waiting', '收件程式剛啟動，等它準備好。', { collector_running: false, collecting: false, shortcut: true, watch: 'started' }, 8)
const STOPPED = ans('stuck', `收件程式沒有在跑（啟動後又停了）。按「再啟動一次」；一直不行，看看 ${join(room, 'state', 'collector-codex.log')} 最後幾行。`, { collector_running: false, collecting: false, shortcut: true }, 8, startBtn('再啟動一次'))
const NO_START = ans('stuck', '啟動不了：收件程式要用的 Python 壞了。', {}, 8)
const WAKE = ans('waiting', '測試訊息送出了，等這個對話被叫醒。', { collector_running: true, shortcut: true, wake_sent: true, delivered: true, read: false, woke: false, guild: G, channel: CH }, 8)
const D8 = ans('done', '這個對話被叫醒了。', { collector_running: true, shortcut: true, wake_sent: true, delivered: true, read: true, woke: true, active_after_wake: true }, 8)
const FINISHED = ans('done', 'DC 平台設定好了。', { side: 'codex', finished: true, step: null, flow: 'first', checks: [], helper_rows: [['常駐小程式', '在這一邊跑']], keep_row: ['自動重新啟動', '已加入'], legacy_left: null })
// 跟真的設定程式一樣：第 7 步檢查回過「好了」之後，status 就站在第 8 步；名冊上沒有這個對話時，第 8 步只說「先做第 7 步」，不給按鈕
const FIRST7 = ans('todo', '先做第 7 步：把這個對話登記進討論室。', { can_manager: true, manager_default: true, collector_running: false, collecting: false, shortcut: false }, 8)
const byReg = v => (v && !Array.isArray(v) && ('registered' in v || 'unregistered' in v) ? v : { registered: v, unregistered: FIRST7 })
const joinSc = (more = {}) => {
  const answers = { status: { fresh: status(7, [C(7, '--session', '$SESSION'), C(8)]), progressed: status(8, [C(8)]) }, 'check 7': C7, 'check 8': A8, 'do start': STARTED, 'check 8 watch': WATCHING, ...more }
  return { answers: { ...answers, 'check 8': byReg(answers['check 8']) } }
}
// 移除做完那一句是「進度」每一列串起來的（do_removal）；外掛在背景拿掉的那一列照 app_part、_plugin_out_result 的原話
const OUT = 'Codex App 裡的外掛', OUT_LATER = '幾秒後在背景用 codex plugin remove 拿掉，拿掉後讀回 App 的清單確認。這一段做完之前先別關閉或重開 Codex：現在關掉，背景這一段會跟著停，外掛會留在 Codex 裡。確認拿掉之後再重開 Codex 才生效', OUT_GONE = '拿掉了，已讀回 App 的清單確認；重開 Codex 後生效'
const CHOICES = [btn('helper-here', '搬到這邊', 'manager', '--to', 'codex', '--side', 'codex'), btn('helper-off', '關掉', 'manager', '--to', 'off', '--side', 'codex')]
// 移除：跟真的一樣，設定檔裡的機器人編號還沒選之前沒有「確定」；選了之後才有，另外給常駐小程式怎麼辦的兩顆
const RM = { remove: [['收件程式', '停掉並刪除'], ['開機自動啟動', '拿掉']], keep: [['Discord 伺服器和頻道', '不會動']], relay_ids: ['111111111111111111'] }
const rmArgs = both => ['removal', '--side', 'codex', ...(both ? ['--both'] : []), '--relay', 'keep']
const rmAsk = both => ans('todo', '移除之前先看一下。config.json 的 relay_bots 裡有這一邊的機器人，先選「relay_bots 留著」或「從 config.json 拿掉」，確定的按鈕才會出來。', { ...RM, both, confirmed: false, relay_choice: null,
  by_hand: [['config.json 的 relay_bots：ID 111111111111111111', '先選「relay_bots 留著」或「從 config.json 拿掉」，再按確定'], ['Discord 的機器人', '要刪的話自己到 Developer Portal 刪']] })
const rm = both => ans('blocked', both ? '確定要兩邊都移除嗎？' : '確定要移除這一邊嗎？', { ...RM, both, confirmed: false, relay_choice: 'keep', helper_to: 'claude', helper_choice: 'stop',
  choices: [btn('remove-helper-move', '先把常駐小程式搬到 Claude 再刪', ...rmArgs(both), '--manager', 'move'), btn('remove-helper-stop', '常駐小程式跟著停', ...rmArgs(both), '--manager', 'stop')] },
  null, btn('remove-confirm', '確定移除', ...rmArgs(both), '--confirm', '--mark', 'mk1'))
const AFTER = { // 設定完成之後用得到的回答
  status: FINISHED,
  'room-status': ans('done', 'DC 平台在跑。', { rows: [['收件程式', '在跑'], ['Codex 掛勾 Stop', '已信任']], codex_hooks: { Stop: 'trusted' }, codex_hooks_project: { path: home, given: false, found: true, why: '' } }),
  manager: ans('todo', '常駐小程式現在在 Claude 那一邊跑。', { rows: [['現在在哪跑', 'Claude']], choices: CHOICES }),
  'manager codex': ans('blocked', '要把常駐小程式搬到 Codex 這邊嗎？', { rows: [['會做的事', '停掉 Claude 那邊的，啟動這邊的']], confirmed: false, choices: CHOICES }, null, btn('helper-confirm', '確定搬到這邊', 'manager', '--to', 'codex', '--side', 'codex', '--confirm', '--mark', 'abc123')),
  'manager codex confirm': ans('done', '常駐小程式搬好了。兩邊照常收件。', { rows: [['現在在哪跑', 'Codex']], confirmed: true, helper_started_by: 'shell', comes_back: { task: 'no', shortcut: 'other', collector: 'yes' }, start_tried: [{ what: 'helper', side: 'codex', by: 'shell', result: 'yes', why: '', pid: 77, up: 'yes' }] }),
  removal: rmAsk(false), 'removal both': rmAsk(true), 'removal keep': rm(false), 'removal keep both': rm(true),
  'removal keep confirm both': ans('done', `這台的檔案：拿掉了。${OUT}：${OUT_LATER}。`, { both: true, confirmed: true, remove: [['收件程式', '已經停掉']], parts: [['這台的檔案', '拿掉了'], [OUT, OUT_LATER]], plugin_later: true, plugin_watch: true, plugin_out_check: ['plugin-out-result', '--side', 'codex', '--id', 'out1'] }),
  'removal keep confirm': { a: ans('stuck', '停了：收件程式關不掉，什麼都沒刪。', { both: false, confirmed: false, relay_ids: [], by_hand: [['收件程式', '到工作管理員把它結束，再回來按一次移除']] }), sleep: 1000 },
  'plugin-out-result': [ans('waiting', 'Codex 外掛正在背景拿掉。', { parts: [[OUT, '正在背景拿掉']] }), ans('waiting', 'Codex 外掛正在背景拿掉。', { parts: [[OUT, '正在背景拿掉']] }), ans('done', 'Codex 外掛拿掉了，讀回 App 的清單確認過；重開 Codex 後就不見了。', { parts: [[OUT, OUT_GONE]] })],
}
// 掛勾的回答照真的設定程式的樣子：一個總結的字、啟用和信任分開各一份、它看的是哪個資料夾（Codex 沒給專案資料夾時看的是家目錄，given 是 false）
const HOOKS = (stop = 'trusted', more = {}) => {
  const each = f => Object.fromEntries(['PostToolUse', 'Stop', 'Interrupt'].map(e => [e, f(e === 'Stop' ? stop : 'trusted')]))
  return { codex_hooks: each(v => v), codex_hooks_enabled: each(v => (v === 'disabled' ? 'no' : v === 'missing' ? 'missing' : v === 'unknown' ? 'unknown' : 'yes')), codex_hooks_trust: each(v => (v === 'disabled' || v === 'missing' ? 'trusted' : v)),
    codex_hooks_project: { path: shell.sandbox ? proj : home, given: !!shell.sandbox, found: true, why: '' }, ...more }
}
const fetchSc = (top = {}) => ({ ...top, answers: { ...at(1, A1).answers, 'private-python': { a: ans('done', 'Python 準備好了。', { private: { ok: true, why: 'adopted' } }, 1), fx: { adopt: true } } } })

// ── 假的 Codex 外殼：一個網頁，把面板放進框裡；工具呼叫轉給 server.mjs，對話代號和專案資料夾在這裡加（頁面加不了）──
const shell = { thread: T(1), sandbox: null, fault: null, tweak: null, refuse: null }
const calls = [] // 頁面叫過的每個工具
const HOST = `<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><title>假的 Codex 外殼</title>
<style>html,body{margin:0;height:100%}iframe{border:0;width:100%;height:100%;display:block}</style>
<iframe id="f" src="/page"></iframe>
<script>
const q0 = new URLSearchParams(location.search), frame = document.getElementById('f')
let initFails = Number(q0.get('initfail') || 0) // 前幾次 ui/initialize 回錯誤（像 Codex 還沒準備好）
const OLD = new WeakSet() // 重新載入之前的那一頁
addEventListener('message', async e => {
  if (e.source !== frame.contentWindow) return
  const m = e.data, from = frame.contentWindow
  if (!m || m.jsonrpc !== '2.0' || !m.method) return
  const back = x => from.postMessage({ jsonrpc: '2.0', id: m.id, ...x }, '*')
  if (m.method === 'ui/initialize') return initFails-- > 0 ? back({ error: { code: -32000, message: 'host not ready' } }) : back({ result: { hostContext: { theme: q0.get('theme') || 'light' } } })
  if (m.id === undefined) return
  if (m.method !== 'tools/call') return back({ error: { code: -32601, message: 'Method not found' } })
  const r = await (await fetch('/rpc', { method: 'POST', body: JSON.stringify({ name: m.params.name, arguments: m.params.arguments }) })).json()
  back(r.error ? { error: r.error } : { result: r.result })
})
// ── 給測試用：看畫面上的字、按按鈕、打字 ──
const doc = () => frame.contentDocument
const T = n => (n ? n.textContent.replace(/\\s+/g, ' ').trim() : '')
window.snap = () => {
  const d = doc(), app = d && d.getElementById('app')
  if (!app || OLD.has(d)) return { ready: false }
  const q = (s, r = app) => [...r.querySelectorAll(s)], one = (s, r = app) => r.querySelector(s)
  const rowsOf = r => (r ? q('dl.rows > dt', r).map(dt => [T(dt), T(dt.nextElementSibling)]) : [])
  const card = one('[data-k=card]'), cf = one('[data-k=confirm]'), job = one('[data-k=job]'), res = one('[data-k=result]'), poll = one('[data-k=poll]'), cp = one('[data-k=copy]')
  const open = app.cloneNode(true); open.querySelectorAll('details > :not(summary)').forEach(n => n.remove()) // 不用點開就看得到的字
  return {
    n: q0.get('n'), ready: !!one('h1') && app.hasAttribute('aria-busy'), busy: app.getAttribute('aria-busy'), h1: T(one('h1')), warn: q('[data-k=warn]').map(n => T(n.querySelector(':scope > p') || n)), warnRaw: q('[data-k=warn] .raw').map(T),
    checked: one('[data-k=checked]')?.dataset.at ?? '', test: T(one('[data-k=test]')), seen: T(open),
    copy: cp ? { label: T(one('span', cp)), text: T(one('code', cp)), button: !!one('button', cp) } : null,
    env: Object.fromEntries(q('[data-k=env] [data-row]').map(n => [n.dataset.row, { tri: n.dataset.tri, text: T(n) }])), tally: T(one('[data-k=tally]')), hooknote: T(one('[data-k=hooknote]')),
    steps: q('[data-k=steps] li').map(n => ({ text: T(n), mark: n.dataset.mark })), locked: !!one('[data-k=steps].locked'),
    card: card ? { slot: card.dataset.slot, state: card.dataset.state, step: card.dataset.step, title: T(one('h2', card)?.firstChild), chip: T(one('[data-k=chip]', card)), todo: T(one('[data-k=todo]', card)), say: T(one('[data-k=say]', card)),
      rows: q(':scope > dl.rows > dt', card).map(dt => [T(dt), T(dt.nextElementSibling)]), direct: q('[data-direct]', card).map(T), raw: q(':scope > details .raw', card).map(T) } : null,
    groups: q('[data-k=group]').map(g => ({ title: T(one('h3', g)), rows: rowsOf(g), buttons: q('button', g).map(T) })),
    notes: q('[data-k=notes] li').map(T), pickRows: q('[data-k=picks]').length, pickGroups: q('[data-k=picks]').map(g => q('button', g).map(T)), picks: q('[data-k=picks] button').map(b => ({ text: T(b), on: b.classList.contains('on') })),
    buttons: q('button').map(b => ({ text: T(b), off: b.disabled, cls: b.className, key: b.dataset.key || '' })),
    inputs: q('input, textarea, select').map(i => ({ type: i.type, value: i.value, label: T(d.querySelector('label[for="' + i.id + '"]')), readOnly: i.readOnly })),
    links: q('[data-k=link]').map(n => ({ label: T(one('button', n)), url: T(one('code', n)), note: T(one('p', n)) })),
    confirm: cf ? { title: T(one('b', cf)), lines: q('li', cf).map(T) } : null,
    job: job ? { title: T(one('b', job)), lines: q('li', job).map(T), stop: job.dataset.stop } : null,
    result: res ? { ok: res.dataset.ok, text: T(res), rows: rowsOf(res), raw: q('.raw', res).map(T) } : null,
    poll: poll ? { text: T(poll), stop: poll.dataset.stop } : null,
    nav: q('[data-k=nav] button').map(T), foot: T(one('[data-k=foot]')), text: T(app),
    odd: q('img, a, iframe, script, object, embed, form, link, style, [onclick], [onerror], [href], [src]').length, focus: d.activeElement?.dataset?.key || '', scheme: d.documentElement.style.colorScheme,
  }
}
window.clickOn = (label, nth = 0) => { const b = [...doc().querySelectorAll('button')].filter(b => T(b) === label && !b.disabled)[nth]; if (!b) return false; b.focus(); b.click(); return true }
window.typeIn = (value, nth = 0) => { const i = doc().querySelectorAll('input[type=text]')[nth]; if (!i) return false; i.focus(); i.value = value; i.dispatchEvent(new Event('input', { bubbles: true })); return true }
window.pressEnter = (nth = 0) => { const i = doc().querySelectorAll('input[type=text]')[nth]; if (!i) return false; i.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); return true }
window.vis = state => { const d = doc(); Object.defineProperty(d, 'visibilityState', { configurable: true, get: () => state }); Object.defineProperty(d, 'hidden', { configurable: true, get: () => state === 'hidden' }); d.dispatchEvent(new Event('visibilitychange')); return d.visibilityState }
window.again = () => { OLD.add(doc()); frame.src = '/page?n=' + Date.now(); return true }
window.away = () => { OLD.add(doc()); frame.src = 'about:blank'; return true }
</script></html>`

const SCENES = { // 給 --serve 看畫面用（按鈕按得下去，但替身的回答是固定的，不會真的往下走）
  nopython: () => fetchSc(), step1: () => at(1, A1, { 'do begin': D1 }), step2: () => at(2, A2), step3: () => at(4, A4), step4: () => at(4, A4open),
  step5: () => at(5, A5), step6: () => at(6, A6who), step7: () => joinSc(), step8: () => ({ answers: { status: status(8, [C(8)]), 'check 8': WAKE } }), done: () => ({ answers: AFTER }),
}
const web = createServer(async (req, res) => {
  const url = new URL(req.url, 'http://x'), send = (code, type, body) => { res.writeHead(code, { 'content-type': type, 'cache-control': 'no-store' }); res.end(body) }
  try {
    if (url.pathname === '/') {
      const scene = url.searchParams.get('scene')
      if (SERVE && scene && Object.hasOwn(SCENES, scene)) { if (scene === 'nopython') rmSync(join(room, 'python'), { recursive: true, force: true }); else makePython(); setSc(SCENES[scene]()) }
      return send(200, 'text/html; charset=utf-8', HOST)
    }
    if (url.pathname === '/page') return send(200, 'text/html; charset=utf-8', (await mcp.rpc('resources/read', { uri: 'ui://dcroom-setup/main' })).result.contents[0].text)
    if (url.pathname === '/rpc' && req.method === 'POST') {
      let body = ''
      for await (const chunk of req) body += chunk
      const m = JSON.parse(body), entry = { name: m.name, args: m.arguments, out: null }
      calls.push(entry)
      const meta = { ...(shell.thread ? { threadId: shell.thread } : {}), ...(shell.sandbox ? { 'codex/sandbox-state': { sandboxCwd: shell.sandbox } } : {}) }
      const r = await mcp.rpc('tools/call', { name: m.name, arguments: m.arguments, _meta: meta })
      entry.out = r.error ? 'error' : r.result.structuredContent?.refused ? 'refused' : 'ok'
      if (shell.fault === m.name) { shell.fault = null; return send(200, 'application/json', JSON.stringify({ error: { code: -32000, message: 'request timed out' } })) } // 伺服器做了，但回答沒到頁面
      if (shell.refuse === m.name) { shell.refuse = null; return send(200, 'application/json', JSON.stringify({ result: { structuredContent: { refused: '這個對話沒有這個工作（可能是別的對話的，或面板重開過）。按「重新檢查」看現況。' } } })) } // 像面板的程式重開過：它不認得這件工作了
      if (shell.tweak && r.result?.structuredContent) shell.tweak(r.result.structuredContent)
      return send(200, 'application/json', JSON.stringify(r))
    }
    send(404, 'text/plain', 'not found')
  } catch (e) { send(500, 'text/plain; charset=utf-8', String(e?.stack ?? e)) }
})
const port = await new Promise(ok => web.listen(SERVE ? Number(flagAt('--port')) || 8766 : 0, '127.0.0.1', () => ok(web.address().port)))
const base = `http://127.0.0.1:${port}`

// ── 不開視窗的 Chrome（或 Edge），用它自己的遠端控制介面按按鈕 ──
async function startChrome() {
  const L = process.env.LOCALAPPDATA ?? '', exe = [process.env.CHROME_PATH, 'C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe', join(L, 'Google/Chrome/Application/chrome.exe'),
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', 'C:/Program Files/Microsoft/Edge/Application/msedge.exe'].find(p => p && existsSync(p))
  if (!exe) return null
  const p = spawn(exe, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${join(work, 'browser')}`, '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-background-networking',
    '--disable-component-update', '--disable-sync', '--disable-default-apps', '--metrics-recording-only', '--no-pings', '--mute-audio', '--disable-gpu', 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] })
  const exited = new Promise(r => p.once('exit', r))
  const wsUrl = await new Promise((ok, no) => {
    let err = ''
    const t = setTimeout(() => no(new Error(`瀏覽器 20 秒內沒有準備好：${err.slice(-300)}`)), 20000)
    p.stderr.on('data', d => { err += d; const m = /DevTools listening on (ws:\/\/\S+)/.exec(err); if (m) { clearTimeout(t); ok(m[1]) } })
    p.once('error', e => { clearTimeout(t); no(e) })
    p.once('exit', c => { clearTimeout(t); no(new Error(`瀏覽器自己結束了（${c}）：${err.slice(-300)}`)) })
  })
  const ws = new WebSocket(wsUrl)
  await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = () => no(new Error('連不上瀏覽器的控制介面')) })
  let id = 1
  const wait = new Map(), errors = []
  ws.onmessage = e => {
    const m = JSON.parse(e.data)
    if (m.id) { const w = wait.get(m.id); wait.delete(m.id); if (w) m.error ? w.no(new Error(m.error.message)) : w.ok(m.result); return }
    if (m.method === 'Runtime.exceptionThrown') errors.push(String(m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text).slice(0, 400))
    if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push(`console.error: ${m.params.args.map(a => a.value ?? a.description).join(' ')}`.slice(0, 400))
  }
  const cdp = (method, params = {}, sessionId) => new Promise((ok, no) => { const i = id++; wait.set(i, { ok, no }); ws.send(JSON.stringify({ id: i, method, params, ...(sessionId ? { sessionId } : {}) })) })
  const { targetId } = await cdp('Target.createTarget', { url: 'about:blank' })
  const { sessionId } = await cdp('Target.attachToTarget', { targetId, flatten: true })
  await cdp('Runtime.enable', {}, sessionId); await cdp('Page.enable', {}, sessionId)
  await cdp('Emulation.setDeviceMetricsOverride', { width: 560, height: 1700, deviceScaleFactor: 1, mobile: false }, sessionId)
  return {
    exe, errors,
    go: url => cdp('Page.navigate', { url }, sessionId),
    async ev(expression) {
      const r = await cdp('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }, sessionId)
      if (r.exceptionDetails) throw new Error(String(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text))
      return r.result.value
    },
    async shot(file) { writeFileSync(file, Buffer.from((await cdp('Page.captureScreenshot', { format: 'png' }, sessionId)).data, 'base64')) },
    async close() { try { await Promise.race([cdp('Browser.close'), sleep(3000)]) } catch {} ; await Promise.race([exited, sleep(5000)]); try { p.kill() } catch {} },
  }
}

if (SERVE) {
  await boot()
  makePython(); setSc(SCENES.step2())
  console.log(`給人看的假外殼開著：${base}/?scene=step2\n畫面：${Object.keys(SCENES).join('、')}（網址的 scene=…；加 &theme=dark 看深色）\n臨時資料夾：${work}（按 Ctrl+C 結束時刪掉；加 --keep 就留著）`)
  process.once('SIGINT', async () => { // 說了會刪就真的刪
    web.close(); web.closeAllConnections?.()
    try { mcp?.p.kill() } catch {}
    await sleep(400)
    if (KEEP) console.log(`臨時資料夾留著：${work}`)
    else { try { rmSync(work, { recursive: true, force: true, maxRetries: 8, retryDelay: 300 }); console.log('臨時資料夾刪掉了。') } catch (e) { console.log(`臨時資料夾沒刪掉：${work}（${e.message}）`) } }
    process.exit(0)
  })
} else {
  let pass = 0, failN = 0, browser = null, yesN = 0
  function check(name, ok, detail = '') {
    ok ? pass++ : failN++
    console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok || detail === '' ? '' : `  → ${typeof detail === 'string' ? detail : JSON.stringify(detail)}`.slice(0, 1800)}`)
  }
  const texts = new Set()
  const snap = async () => { try { const s = await browser.ev('snap()'); if (s?.seen) texts.add(s.seen); return s ?? { ready: false } } catch { return { ready: false } } }
  async function until(what, test, ms = 20000) {
    const end = Date.now() + ms
    for (;;) {
      const s = await snap()
      let ok = false
      try { ok = !!test(s) } catch {}
      if (ok) return s
      if (Date.now() > end) throw new Error(`等不到：${what}\n${JSON.stringify(s).slice(0, 2500)}`)
      await sleep(70)
    }
  }
  const settled = (ms = 30000) => until('畫面靜下來', s => s.ready && s.busy === 'false' && !s.job, ms)
  const has = (s, label) => s.buttons.some(b => b.text === label && !b.off)
  async function click(label) { await until(`可以按的「${label}」`, s => s.ready && has(s, label)); if (!(await browser.ev(`clickOn(${JSON.stringify(label)})`))) throw new Error(`按不到「${label}」`) }
  const type = (value, nth = 0) => browser.ev(`typeIn(${JSON.stringify(value)}, ${nth})`)
  /** 按一個會改東西的按鈕，等「會做這些事」出現（還沒按確定）。 */
  async function plan(label) { await click(label); return until(`「${label}」的確認框`, s => s.confirm && s.busy === 'false') }
  /** 按「確定」，等它做完。 */
  async function yes(ms) { yesN++; await click('確定'); return settled(ms) }
  let opened = 0
  async function openPanel(more = '') { await browser.go(`${base}/?n=${++opened}${more}`); return until('面板打開', s => s.n === String(opened) && s.ready && s.busy === 'false' && !s.job, 30000) }
  const shot = async name => { if (SHOTS) { mkdirSync(SHOTS, { recursive: true }); await browser.shot(join(SHOTS, `${name}.png`)) } }
  const row = (s, label) => s.card?.rows.find(([l]) => l === label)?.[1]
  const MANAGER_ROW = '這台兼跑常駐小程式（斜線指令、名牌身分組）'
  const callsOf = (name, from = 0) => calls.slice(from).filter(c => c.name === name)
  const fast = (every = 2000, max) => sc => { for (const c of [sc.screen?.card, sc.job?.result?.screen?.card]) if (c?.poll) { c.poll.everyMs = every; if (max) c.poll.maxMs = max } } // 外殼把伺服器交代的自動檢查間隔改短（只為了測試不用等太久）

  try {
    browser = await startChrome()
    if (!browser) {
      console.log('這台找不到 Chrome 或 Edge（也沒有設 CHROME_PATH），頁面沒有測。這不算通過。')
      failN++
    } else {
      console.log(`瀏覽器：${browser.exe}`)
      await boot()
      const source = readFileSync(join(src, 'page.html'), 'utf8'), script = source.slice(source.indexOf('<script>')), bare = script.replace(/\/\/.*$/gm, '')

      // ── A. 這台還沒有 Python；下載失敗、下載成功（長工作）──
      setSc(fetchSc({ curl: { body: 'TAMPERED-ZIP' } }))
      let s = await openPanel(), m = mark(), c0 = calls.length
      await shot('01-no-python')
      check('沒有 Python：環境那一格寫「還沒有」（不是綠的），步驟列變灰', s.env.python.tri === 'no' && s.env.python.text.includes('還沒有') && s.locked && s.steps.length === 8 && s.steps[0].mark === 'now', { env: s.env.python, steps: s.steps })
      check('沒有 Python：卡上只有下載這一個按鈕，寫了大小；大小、來源、要不要管理員各一列', s.card.step === '1' && s.buttons.filter(b => b.key.startsWith('setup|')).map(b => b.text).join() === `下載 Python（${pin.size}）` && row(s, '來源') === 'python.org' && row(s, '大小')?.includes(pin.size) && row(s, '管理員權限') === '不用' && s.card.todo.includes('開始設定'), { buttons: s.buttons, rows: s.card.rows })
      check('沒有 Python 的第一屏：掛勾收成一句「要等第 1 步做完」，小計不算它；版本號不在外面', s.env['hooks-later']?.text.includes('第 1 步') && !s.env.trusted && !s.env.enabled && s.tally === '要處理 1 項' && s.hooknote === '' && !s.seen.includes(pin.version), { env: s.env, tally: s.tally })
      check('測試用的替身在跑：不用點開就看得到這一句', s.test.includes('測試用的替身') && s.seen.includes('測試用的替身') && s.notes.some(n => n.includes('測試用的替身')), { test: s.test, notes: s.notes })
      check('一開始讀取：沒有啟動下載、沒有建討論室的資料夾', records().length === 0 && !existsSync(room) && calls.every(c => c.name === 'dcroom_read'), calls.map(c => c.name))
      check('頁尾：有要貼給 Codex 的那一句，和「重新檢查」「移除…」', s.foot.includes('$dcroom-setup 面板卡住了，請在對話裡帶我做') && s.foot.includes('貼給 Codex') && has(s, '重新檢查') && s.nav.join() === '移除…', { foot: s.foot, nav: s.nav })
      // 沒有 Python 時按「移除…」：那一格沒有下載的按鈕，不能問「要幫你下載嗎？」，也不叫人去貼給 Codex（回設定就有下載的按鈕）
      await click('移除…'); s = await settled()
      check('沒有 Python 時按「移除…」：說設定程式跑不起來、要下載按「回設定」；不問一個沒有按鈕可以回答的問題，也不叫人貼給 Codex', s.card.slot === 'removal' && s.card.say.includes('沒有能用的討論室 Python') && s.card.say.includes('「回設定」') && !s.text.includes('要幫你下載嗎') && !s.notes.some(n => n.includes('$dcroom-setup')) && s.nav.includes('回設定') && !s.buttons.some(b => b.key.startsWith('removal|')), { card: s.card, notes: s.notes, nav: s.nav })
      await click('回設定'); s = await settled()
      check('按「回設定」：回到有下載按鈕的那一格；這一來一回沒有啟動任何程式', s.card.slot === 'setup' && has(s, `下載 Python（${pin.size}）`) && records().length === 0 && !existsSync(room), { card: s.card, records: records().length })
      m = mark(); c0 = calls.length
      s = await plan(`下載 Python（${pin.size}）`)
      check('按下載：先列出要做什麼（來源、大小、會核對），還沒有做任何事', s.confirm.lines.length >= 3 && s.confirm.lines.some(l => l.includes('python.org') && l.includes(pin.size)) && s.confirm.lines.some(l => l.includes('官方公布')) && !s.confirm.lines.join().includes('SHA-256') && since(m).length === 0 && callsOf('dcroom_do', c0).length === 0, s.confirm)
      check('確認框開著：其他按鈕都不能按，只剩「確定」「取消」和「重新檢查」', s.buttons.filter(b => !b.off && !b.key.startsWith('copy:')).map(b => b.text).sort().join() === ['取消', '確定', '重新檢查'].sort().join(), s.buttons.filter(b => !b.off))
      await click('取消'); s = await until('確認框收起來', x => !x.confirm)
      check('按取消：什麼都沒做，按鈕回來', since(m).length === 0 && callsOf('dcroom_do', c0).length === 0 && has(s, `下載 Python（${pin.size}）`))
      await plan(`下載 Python（${pin.size}）`); s = await yes()
      check('工作失敗（下載的檔案和官方的不一樣）：寫明「沒有做成」和原因，不是綠的；「要做的事」叫人按「再試一次」', s.result?.ok === 'false' && s.result.text.includes('沒有做成') && s.result.text.includes('不一樣') && s.card.state === 'stuck' && s.card.chip === '卡住了' && s.card.todo.includes('「再試一次」'), { result: s.result, todo: s.card.todo })
      check('工作失敗：卡上給「再試一次」，Python 仍然是「還沒有」，步驟還是鎖著', has(s, '再試一次') && s.env.python.tri === 'no' && s.locked && since(m).every(q => q.kind === 'curl'), { buttons: s.buttons, kinds: since(m).map(q => q.kind) })
      setSc(fetchSc({ curl: { exit: 6 }, powershell: { exit: 1 } }))
      await plan('再試一次'); s = await yes()
      check('連不上（公司網路擋住）：卡上有原因、給 IT 的一句話、python.org 的連結、「貼給 Codex」', s.result?.ok === 'false' && s.card.say.includes('IT') && s.links.some(l => l.label === '打開 python.org' && l.url.startsWith('https://www.python.org/')) && s.notes.some(n => n.includes('$dcroom-setup')), { say: s.card.say, links: s.links, notes: s.notes })
      check('給 IT 的話自己一格，旁邊有「複製」；程式的原始訊息收在「詳細」裡，不在主要那一句', s.copy?.label.includes('給 IT 的話') && s.copy.text.includes('www.python.org') && s.copy.button && !s.card.say.includes('curl') && s.card.raw.some(t => t.includes('curl')), { copy: s.copy, say: s.card.say, raw: s.card.raw })
      setSc(fetchSc({ curl: { sleep: 1500 } }))
      await plan('再試一次'); yesN++; await click('確定')
      s = await until('工作的進度', x => x.job && x.job.lines.length > 0)
      check('長工作：顯示正在做什麼和進度，其他按鈕先不能按', s.job.title === '正在做：再試一次' && s.job.lines[0].includes('python.org') && s.buttons.filter(b => b.key.startsWith('setup|')).every(b => b.off), s.job)
      s = await settled()
      await shot('02-step1')
      check('下載成功：寫「做好了」，Python 變成「有」，步驟解鎖，輪到第 1 步', s.result?.ok === 'true' && s.result.text.includes('做好了') && s.env.python.tri === 'yes' && s.env.python.text === '有' && s.env['python-version']?.text === pin.version && !s.locked && has(s, '開始設定') && s.card.title.startsWith('第 1 步／共 8 步'), { result: s.result, env: s.env.python, card: s.card })
      check('長工作：頁面用工作編號追到做完', callsOf('dcroom_job', c0).length >= 1 && callsOf('dcroom_do', c0).length === 3, calls.slice(c0).map(c => c.name))

      // ── B. 第 1 步 ──
      m = mark(); s = await plan('開始設定')
      check('第 1 步：按「開始設定」只列出要做什麼', s.confirm.title.includes('開始設定') && s.confirm.lines.some(l => l.includes('共用資料夾')) && did(m).length === 0, s.confirm)
      const hooks0 = s.env, r0 = calls.length
      setSc({ answers: { ...at(2, A2, {}, HOOKS('untrusted')).answers, 'do begin': D1 } })
      s = await yes()
      check('第 1 步做完：最上面「環境和掛勾」那一格跟著換成這時候查到的掛勾（有掛勾還沒信任），不再寫「要等第 1 步做完」；沒有按「重新檢查」，也沒有另外再讀一次', !!hooks0['hooks-later'] && !s.env['hooks-later'] && s.env.trusted?.tri === 'no' && s.env.trusted.text.includes('還沒信任') && s.tally.startsWith('要處理 1 項') && s.hooknote.includes('重新信任') && callsOf('dcroom_read', r0).length === 0, { before: hooks0, env: s.env, tally: s.tally })
      check('第 1 步：按了確定才做，做完走到第 2 步', did(m).filter(x => x.startsWith('do ')).join() === 'do begin --side codex' && s.card.step === '2' && s.steps.map(x => x.mark).join() === 'done,now,todo,todo,todo,todo,todo,todo' && s.result?.ok === 'true', { did: did(m), card: s.card })

      // ── C. 第 2 步：貼連結；計畫被拒；像金鑰的字 ──
      await shot('03-step2')
      check('第 2 步：有貼連結的欄位（不是密碼欄）、「送出」和「開 Discord」', s.inputs.length === 1 && s.inputs[0].type === 'text' && s.inputs[0].label === '伺服器連結：' && has(s, '送出') && s.links[0]?.label === '開 Discord' && s.links[0].url === 'https://discord.com/app', { inputs: s.inputs, links: s.links })
      m = mark(); c0 = calls.length
      await type('隨便打的字'); await click('送出'); s = await settled()
      check('計畫被拒（貼的東西看不懂）：原因照樣顯示，沒有確認框，什麼都沒做', s.result?.ok === 'refused' && s.result.text.includes('看不懂') && !s.confirm && did(m).length === 0 && callsOf('dcroom_do', c0).length === 0 && s.inputs[0].value === '隨便打的字', s.result)
      const before = calls.length
      await type(TOKEN); s = await until('金鑰被清掉', x => x.inputs[0]?.value === '' && x.result)
      await click('送出'); s = await settled()
      check('像金鑰的字：一貼上就清掉、說明原因，沒有送給伺服器', s.inputs[0].value === '' && !s.text.includes(TOKEN.slice(0, 24)) && calls.slice(before).every(c => !TOKEN_LIKE.test(JSON.stringify(c.args))) && !calls.slice(before).some(c => c.name === 'dcroom_do'), { result: s.result, calls: calls.slice(before) })
      m = mark(); await click('開 Discord'); s = await settled()
      const ex = since(m).filter(q => q.kind === 'explorer')
      check('開連結：由伺服器請 Windows 打開；網址同時顯示出來可以複製；不說成「已經開了」', ex.length === 1 && ex[0].args.join() === 'https://discord.com/app' && s.links[0].note.includes('看不到瀏覽器有沒有真的開') && s.buttons.some(b => b.text === '複製'), { ex, link: s.links[0] })
      await type(`https://discord.com/channels/${G}/${CH}`); m = mark()
      await browser.ev('pressEnter()'); s = await until('確認框', x => x.confirm && x.busy === 'false')
      check('貼對的連結（按 Enter 也可以）：說明裡只有伺服器編號', s.confirm.lines[0].includes(G) && !s.confirm.lines.join().includes(CH) && did(m).length === 0, s.confirm)
      setSc(at(4, A4, { 'do guild': ans('done', '記下來了。', { guild: G }, 2) }))
      s = await yes()
      check('第 2 步做完：設定程式只收到編號；走到第 3 步（建機器人）', did(m).filter(x => x.startsWith('do ')).join() === `do guild --guild-id=${G} --side codex` && s.card.step === '3' && s.card.title.includes('建機器人'), { did: did(m), card: s.card })

      // ── D. 第 3 步、第 4 步：金鑰只進小視窗；自動檢查；分頁藏起來就停 ──
      check('第 3 步：三項設定各一列、「建好了」、開發者網站的連結', s.card.rows.length === 3 && has(s, '建好了') && s.links.some(l => l.label === '開開發者網站') && !has(s, '打開金鑰視窗'), s.card)
      check('第 3 步：「面板說」和「要做的事」叫人按的是這張卡上有的（開開發者網站、建好了），不是設定程式那一句裡的「打開金鑰視窗」', !s.card.say.includes('打開金鑰視窗') && s.card.say.includes('「建好了」') && !s.card.todo.includes('打開金鑰視窗') && s.card.todo.includes('「開開發者網站」'), { say: s.card.say, todo: s.card.todo })
      const trusted3 = s.env.trusted?.tri
      setSc(at(4, A4, {}, HOOKS())); c0 = calls.length
      await click('建好了'); s = await settled()
      check('按「建好了」（只是查一步）：查回來的掛勾也放上最上面那一格（剛才是沒回報，現在是已信任），沒有另外再讀一次', trusted3 === 'none' && s.env.trusted?.tri === 'yes' && callsOf('dcroom_check', c0).length === 1 && callsOf('dcroom_read', c0).length === 0, { trusted3, env: s.env })
      await shot('04-step4')
      check('第 4 步：只有「打開金鑰視窗」，整頁沒有任何輸入欄位', s.card.step === '4' && has(s, '打開金鑰視窗') && s.inputs.length === 0 && s.card.todo.includes('金鑰不經過這一頁'), { card: s.card, inputs: s.inputs })
      m = mark(); s = await plan('打開金鑰視窗')
      check('金鑰視窗：說明寫明金鑰不經過這一頁', s.confirm.lines.some(l => l.includes('不經過這一頁')) && did(m).length === 0, s.confirm)
      setSc({ answers: { ...at(4, [A4open, D4]).answers, 'check 5': A5, 'do token-window': A4open } })
      s = await yes(); c0 = calls.length
      check('金鑰視窗開了：頁面只請設定程式開視窗；卡在「等一下」，寫明會自動檢查和上限', did(m).filter(x => x.startsWith('do ')).join() === 'do token-window --side codex' && s.card.state === 'waiting' && s.poll?.stop === '' && s.poll.text.includes('每 5 秒') && s.poll.text.includes('15 分鐘') && s.inputs.length === 0, { card: s.card, poll: s.poll })
      check('金鑰視窗開著：提醒去工作列找那個視窗；「要做的事」不再叫人按「打開金鑰視窗」', s.notes.some(n => n.includes('工作列') && n.includes('機器人金鑰')) && s.card.todo.includes('已經開著') && !s.card.todo.includes('按「打開金鑰視窗」') && !s.buttons.some(b => b.key.startsWith('setup|')), { notes: s.notes, todo: s.card.todo })
      await browser.ev('vis("hidden")'); s = await snap()
      await sleep(6500)
      const whileHidden = callsOf('dcroom_check', c0).length
      check('這一頁沒在顯示：自動檢查停下來（6.5 秒內一次都沒查），畫面寫「暫停」', whileHidden === 0 && s.poll?.stop === 'hidden' && s.poll.text.includes('暫停'), { whileHidden, poll: s.poll })
      await browser.ev('vis("visible")')
      s = await until('回到這一頁後馬上查一次', () => callsOf('dcroom_check', c0).length === 1, 3000)
      s = await until('自動檢查看到金鑰存好了', x => x.card?.step === '5' && x.busy === 'false', 12000)
      await shot('05-step5')
      check('自動檢查：金鑰存好後自己走到第 5 步，然後停（這一步沒交代要查）', callsOf('dcroom_check', c0).length === 2 && !s.poll && s.card.title.includes('邀機器人進伺服器'), { n: callsOf('dcroom_check', c0).length, poll: s.poll })

      // ── E. 第 5 步：邀請連結、兼不兼跑常駐小程式 ──
      check('第 5 步：邀請連結整條顯示出來；兼跑那一列寫「否」', s.links.some(l => l.label === '打開邀請連結' && l.url === INV) && row(s, '這台兼跑常駐小程式（斜線指令、名牌身分組）') === '否' && has(s, '改成兼跑'), { links: s.links, rows: s.card.rows })
      check('第 5 步、機器人還不在伺服器裡：設定程式說「回第 2 步重貼伺服器的連結」，這張卡上就有一格可以重貼（不用回第 2 步）', s.card.say.includes('回第 2 步重貼伺服器的連結') && s.inputs.length === 1 && s.inputs[0].type === 'text' && s.inputs[0].label.includes('重貼伺服器連結') && has(s, '改用這個伺服器'), { say: s.card.say, inputs: s.inputs, buttons: s.buttons.map(b => b.text) })
      const G2 = '523456789012345678'
      await type(`https://discord.com/channels/${G2}/${CH}`); m = mark(); s = await plan('改用這個伺服器')
      check('第 5 步重貼：說明裡是新貼的伺服器編號；還沒按確定，什麼都沒做', s.confirm.lines[0].includes(G2) && !s.confirm.lines.join().includes(CH) && did(m).length === 0, s.confirm)
      await click('取消'); s = await until('確認框收起來', x => !x.confirm && x.busy === 'false')
      const t5 = Number(s.checked); await sleep(30)
      await click('邀請好了，再檢查'); s = await until('再檢查完', x => x.busy === 'false' && Number(x.checked) > t5, 8000).catch(() => snap())
      check('再檢查的結果沒變：右上角「檢查的」時間還是更新了（看得出有重查）', s.card.step === '5' && Number(s.checked) > t5, { t5, now: s.checked })
      m = mark(); await click('改成兼跑'); s = await settled()
      check('改成兼跑：只是再查一次（帶上選擇），那一列變「是」', did(m).join() === 'check --step 5 --side codex --with-manager' && row(s, '這台兼跑常駐小程式（斜線指令、名牌身分組）') === '是' && has(s, '改成不兼跑'), { did: did(m), rows: s.card.rows })
      setSc(at(6, A6, { 'check 5': D5 }))
      await click('邀請好了，再檢查'); s = await settled()
      check('第 5 步好了：走到第 6 步', s.card.step === '6' && has(s, '建 #ai-room 頻道') && s.inputs[0]?.label.includes('自己建好的私人頻道') && has(s, '用這個頻道'), s.card)

      // ── F. 第 6 步：建頻道、認本人 ──
      m = mark(); s = await plan('建 #ai-room 頻道')
      setSc(at(6, A6who, { 'do channel': ans('done', '頻道建好了。', { guild: G, channel: CH }, 6) }))
      s = await yes()
      await shot('06-step6')
      check('建頻道：確定後才做；接著問「是你嗎」（要你決定）', did(m).filter(x => x.startsWith('do ')).join() === 'do channel --side codex' && s.card.state === 'blocked' && s.card.chip === '要你決定' && has(s, '是我') && row(s, '打 !我 的人') === 'jj_test' && s.links.some(l => l.label === '開 #ai-room'), s.card)
      m = mark(); s = await plan('是我')
      check('認本人：說明寫了是哪個帳號、兼跑照剛才選的', s.confirm.lines[0].includes('jj_test') && s.confirm.lines[0].includes(ME) && s.confirm.lines.some(l => l.includes('兼跑') && l.endsWith('是')), s.confirm)
      setSc(joinSc({ 'do confirm-owner': ans('done', '記下來了。', { owner: 'jj_test' }, 6), 'do start': NO_START, 'check 8': [A8, STOPPED] }))
      s = await yes()
      check('第 6 步做完：走到第 7 步，有名牌欄位（可不填）和「登記並啟動」', did(m).filter(x => x.startsWith('do ')).join() === `do confirm-owner --user ${ME} --side codex --with-manager` && s.card.step === '7' && s.inputs[0]?.label.includes('名牌') && has(s, '登記並啟動'), { did: did(m), card: s.card, inputs: s.inputs })

      // ── G. 第 7 步：啟動失敗會收回登記；成功後到第 8 步；在 Codex 底下直接啟動要提醒 ──
      await type('Codex-測試'); m = mark(); s = await plan('登記並啟動')
      check('登記並啟動：說明寫了名牌和什麼情況會收回登記', s.confirm.lines[0].includes('@Codex-測試') && s.confirm.lines.some(l => l.includes('收回')), s.confirm)
      s = await yes()
      check('工作失敗（收件程式啟動不了）：寫「沒有做成」、原因、登記已收回；卡回到第 7 步', s.result?.ok === 'false' && s.result.text.includes('啟動不了') && s.result.rows.some(([l, v]) => l === '登記有沒有收回' && v.startsWith('已收回')) && s.card.step === '7' && regHas(shell.thread) === false && did(m).includes('leave-room'), { result: s.result, did: did(m) })
      // 啟動了又停、登記收回：設定程式那一句叫人按「再啟動一次」，可是卡已經回到第 7 步，那裡的按鈕是「登記並啟動」
      const named = t => [...t.matchAll(/按「([^」]+)」/g)].map(x => x[1])
      setSc(joinSc({ 'check 8 watch': STOPPED }))
      m = mark(); await type('Codex-測試'); await plan('登記並啟動'); s = await yes()
      check('工作失敗（啟動後又停了、登記收回）：結果那一格叫人按的按鈕，卡上都有（「登記並啟動」，不是卡上沒有的「再啟動一次」）；紀錄檔在哪照樣說', s.result?.ok === 'false' && s.result.text.includes('啟動後又停了') && named(s.result.text).length >= 1 && named(s.result.text).every(l => has(s, l)) && s.result.text.includes('「登記並啟動」') && !s.result.text.includes('再啟動一次') && s.result.text.includes('collector-codex.log') && s.card.step === '7' && regHas(shell.thread) === false, { result: s.result, named: named(s.result?.text ?? ''), buttons: s.buttons.map(b => b.text) })
      setSc(joinSc()); shell.tweak = fast()
      m = mark(); await type('Codex-測試'); await plan('登記並啟動'); s = await yes()
      setSc({ answers: { ...AFTER, status: [status(8, [C(8)]), FINISHED], 'check 8': [WAKE, D8] } })
      await shot('07-step8')
      check('登記並啟動成功：順序對、登記留著、到第 8 步等叫醒測試', did(m).join('|') === ['join-room --label=Codex-測試', `check --step 7 --side codex --session ${shell.thread}`, 'check --step 8 --side codex', 'do start --side codex --with-manager', 'check --step 8 --side codex --watch'].join('|') && s.result?.ok === 'true' && s.card.step === '8' && s.card.state === 'waiting' && regHas(shell.thread) === true, { did: did(m), result: s.result, card: s.card })
      check('在 Codex 底下直接啟動：提醒那一格有設定程式照現況寫的那句話', s.notes.includes(SAY) && s.notes.some(n => n.includes('送一句話')) && s.notes.some(n => n.includes('停止鍵')), s.notes)
      check('試過的方式一步一列，「這次的啟動方式」另外一列（列名寫明不代表已經起來）；直接啟動那一列標成提醒', row(s, '啟動時試過（收件程式）：工作排程器') === '這一步沒有帶起來' && row(s, '啟動時試過（收件程式）：在 Codex 底下直接啟動') === '這一步帶起來了' && !!row(s, ROUTE)?.includes('直接啟動') && s.card.direct.length === 1 && s.card.direct[0].startsWith('！'), { rows: s.card.rows, direct: s.card.direct })
      check('送出了、那時候還沒看到起來的那一步：畫面寫「不算失敗」，不寫成沒起來', !!row(s, '啟動時試過（收件程式）：「啟動」資料夾的捷徑')?.includes('不算失敗') && !s.card.rows.some(([, v]) => v === '沒起來'), s.card.rows)
      check('停了之後會不會回來：一項一列', row(s, '收件程式停了之後：工作排程器會不會叫它起來')?.startsWith('不會') && row(s, '收件程式停了之後：下次登入 Windows 會不會自己啟動') === '會', s.card.rows)

      // ── H. 第 8 步：自動檢查到設定完成 ──
      c0 = calls.length
      s = await until('叫醒測試的進度', x => row(x, '送達收件匣') === '是', 8000)
      check('第 8 步：叫醒測試的每一項各一列', row(s, '被讀到') === '還沒' && row(s, '已要求喚醒') === '還沒看到' && s.poll?.stop === '', s.card.rows)
      check('自動檢查之後：「直接啟動」那一列和提醒還在（不會 5 秒後就不見）', s.card.direct.length === 1 && s.notes.includes(SAY) && !!row(s, ROUTE), { rows: s.card.rows, notes: s.notes })
      check('測試已經送出：不再叫人去對話送一句話，「要做的事」是讓它閒著等', !s.notes.some(n => n.includes('送一句話')) && s.card.todo.includes('不用再送話'), { notes: s.notes, todo: s.card.todo })
      s = await until('設定完成', x => x.card?.title === '設定完成' && x.busy === 'false', 12000)
      await shot('08-done')
      check('設定完成：步驟全部打勾、不再自動檢查、上一個動作的結果收掉', s.steps.every(x => x.mark === 'done') && !s.poll && !s.result && s.card.state === 'done' && callsOf('dcroom_check', c0).length === 2, { steps: s.steps, poll: s.poll, result: s.result })
      check('設定完成：常駐小程式自己一格（帶它的按鈕），另有「看這台的狀態」', s.groups[0]?.title.startsWith('常駐小程式') && s.groups[0].rows.length === 1 && s.groups[0].buttons.join() === '常駐小程式：開、關、搬…' && has(s, '看這台的狀態') && row(s, '自動重新啟動') === '已加入', s.groups)

      // ── I. 看狀態、常駐小程式（選項只看，確定才做）──
      m = mark(); await click('看這台的狀態'); s = await settled()
      check('看狀態：換成狀態那一格；沒有專案資料夾時不顯示別的資料夾的掛勾，寫「本專案未確認」', s.card.slot === 'status' && s.card.title === 'DC 平台的狀態' && row(s, '收件程式') === '在跑' && !s.card.rows.some(([, v]) => v === '已信任') && s.card.rows.some(([l, v]) => l.startsWith('Codex 掛勾') && v.startsWith('本專案未確認')) && s.nav.join() === '常駐小程式…,回設定' && s.steps.length === 0, { card: s.card, nav: s.nav })
      const at0 = Number(s.checked); await sleep(30)
      renameSync(join(room, 'python'), join(room, 'python.off')) // 討論室的 Python 不見了
      await click('重新檢查'); s = await settled()
      check('看狀態時按「重新檢查」：環境那一格也跟著重讀（Python 不見了就不再寫「有」），右上角的時間也更新', s.card.slot === 'status' && s.env.python.tri === 'no' && Number(s.checked) > at0, { env: s.env.python, at0, at: s.checked })
      renameSync(join(room, 'python.off'), join(room, 'python'))
      await click('重新檢查'); s = await settled()
      check('Python 回來了再按一次：環境那一格跟著變回「有」', s.card.slot === 'status' && s.env.python.tri === 'yes' && row(s, '收件程式') === '在跑', { env: s.env.python, card: s.card })
      await click('常駐小程式…'); s = await settled()
      check('常駐小程式：選項是「只看」的按鈕', s.card.slot === 'manager' && s.picks.map(p => p.text).join() === '搬到這邊,關掉' && row(s, '現在在哪跑') === 'Claude', { picks: s.picks, card: s.card })
      m = mark(); await click('搬到這邊'); s = await settled()
      check('選了一個：只是多看一眼，還沒搬', did(m).join() === 'manager --to codex --side codex' && s.card.state === 'blocked' && has(s, '確定搬到這邊'), { did: did(m), card: s.card })
      m = mark(); s = await plan('確定搬到這邊')
      check('搬之前：列出會做的事', s.confirm.lines.some(l => l.includes('停掉 Claude 那邊的')) && did(m).length === 0, s.confirm)
      s = await yes()
      check('確定之後才搬；結果留在這一格，寫明這次的啟動方式，和停了之後會不會回來（捷徑啟動的是另一個程式、Codex 的收件程式會叫它起來）', did(m).join() === 'manager --to codex --side codex --confirm --mark abc123' && s.result?.ok === 'true' && s.card.slot === 'manager' && row(s, '現在在哪跑') === 'Codex' && !!row(s, '常駐小程式這次的啟動方式（不代表已經起來）')?.includes('捷徑') && s.card.direct.length === 0
        && !!row(s, '常駐小程式停了之後：下次登入 Windows 會不會自己啟動')?.includes('另一個程式') && !!row(s, '常駐小程式停了之後：Codex 的收件程式會不會叫它起來')?.startsWith('會'), { did: did(m), card: s.card })
      await click('回設定'); s = await settled()
      check('回設定：回到設定那一格', s.card.slot === 'setup' && s.card.title === '設定完成', s.card)

      // ── J. 移除：先看、確定才做、做完追外掛有沒有拿掉 ──
      m = mark(); await click('移除…'); s = await settled()
      await shot('09-removal')
      check('移除：先只看，「會拿掉」「留著」各一格；設定檔裡的機器人編號還沒選：沒有確定鈕', did(m).join() === 'removal --side codex' && s.card.slot === 'removal' && s.groups.map(g => g.title).join() === '會拿掉,留著（為什麼）,要你做的事' && !s.buttons.some(b => b.text === '確定移除') && s.picks.find(p => p.text === '只刪這邊')?.on === true && s.pickRows === 2 && row(s, '設定檔裡要你決定的機器人編號')?.includes('還沒選'), { did: did(m), groups: s.groups, picks: s.picks, pickRows: s.pickRows })
      check('機器人編號還沒選：卡上的話叫人按的是這一頁真的有的按鈕，沒有設定檔裡的內部名稱', s.card.say.includes('「機器人編號留著」') && s.card.say.includes('「從設定檔拿掉」') && !/relay_bots|config\.json/.test(s.seen), s.card.say)
      m = mark(); await click('機器人編號留著'); s = await settled()
      check('選了機器人編號留著：確定鈕出來（紅的）；常駐小程式怎麼辦的兩顆自己一列，現在選的那一顆標出來', did(m).join() === 'removal --side codex --relay keep' && s.buttons.some(b => b.text === '確定移除' && b.cls === 'danger') && s.pickGroups.map(g => g.join('／')).join('|') === '只刪這邊／兩邊都刪|機器人編號留著／從設定檔拿掉|先把常駐小程式搬到 Claude 再刪／常駐小程式跟著停' &&
        s.picks.find(p => p.text === '常駐小程式跟著停')?.on === true && s.picks.find(p => p.text === '先把常駐小程式搬到 Claude 再刪')?.on === false && row(s, '常駐小程式（先搬再刪／跟著停）') === '跟著停', { did: did(m), groups: s.pickGroups, picks: s.picks, rows: s.card.rows })
      m = mark(); await click('兩邊都刪'); s = await settled()
      check('換成兩邊都刪：只是再看一次', did(m).join() === 'removal --side codex --both' && row(s, '要移除')?.includes('兩邊') && s.picks.find(p => p.text === '兩邊都刪')?.on === true, { did: did(m), rows: s.card.rows })
      await click('機器人編號留著'); s = await settled()
      m = mark(); s = await plan('確定移除')
      check('移除之前：列出會拿掉什麼，還沒做', s.confirm.lines.some(l => l.includes('收件程式')) && did(m).length === 0, s.confirm)
      s = await yes(); c0 = calls.length
      check('確定之後才移除；接著自動追「外掛拿掉了沒」（最多 3 分鐘）', did(m).join() === 'removal --side codex --both --relay keep --confirm --mark mk1' && s.result?.ok === 'pending' && s.poll?.stop === '' && s.poll.text.includes('3 分鐘') && s.groups.some(g => g.title === '進度' && g.rows.some(([l, v]) => l === OUT && v === OUT_LATER)) && s.card.say.includes('在背景') && !s.buttons.some(b => b.key.startsWith('removal|')), { did: did(m), poll: s.poll, groups: s.groups, say: s.card.say })
      check('外掛還在從 Codex 拿掉：結果寫「開始了，還沒做完」（不是「做好了」），卡上的標籤是「正在移除」，提醒叫人先別關閉或重開 Codex',
        s.result.text.includes('開始了，還沒做完') && !s.result.text.includes('做好了') && s.card.state === 'waiting' && s.card.chip === '正在移除' && s.text.includes('先別關閉或重開 Codex'), { result: s.result, card: [s.card.state, s.card.chip] })
      m = mark(); await click('重新檢查'); s = await settled()
      check('外掛還在拿掉時按「重新檢查」：接著問進度，不會變回「要不要移除」；上一個動作的結果收掉', did(m).join() === 'plugin-out-result --side codex --id out1' && s.card.slot === 'removal' && s.groups.some(g => g.title === '進度') && !s.buttons.some(b => b.text === '確定移除') && s.poll?.stop === '' && !s.result, { did: did(m), groups: s.groups, buttons: s.buttons.map(b => b.text), result: s.result })
      s = await until('外掛拿掉了', x => x.groups.some(g => g.title === '進度' && g.rows.some(([l, v]) => l === OUT && v === OUT_GONE)) && !x.poll, 12000)
      check('外掛拿掉了：「面板說」那一句也跟著換，不再寫「幾秒後在背景…拿掉」；別的段落照舊', !s.card.say.includes('在背景') && s.card.say.endsWith(`這台的檔案：拿掉了。${OUT}：${OUT_GONE}。`), s.card.say)
      check('外掛拿掉了：標籤才變成「好了」', s.card.state === 'done' && s.card.chip === '好了', [s.card.state, s.card.chip])
      check('追到外掛拿掉了就停', callsOf('dcroom_check', c0).length === 2 && callsOf('dcroom_check', c0).every(c => c.args.step === 'plugin-out'), callsOf('dcroom_check', c0))
      shell.tweak = null

      // ── K. 掛勾：已信任、本專案有沒有啟用，各自三種結果 ──
      shell.thread = T(3)
      setSc(at(2, A2, {}, HOOKS()))
      s = await openPanel()
      check('Codex 沒給專案資料夾：「本專案有啟用掛勾」寫「本專案未確認」（灰的，不是「是」也不是「不是」），「掛勾已信任」照常是「是」', s.env.enabled.tri === 'none' && s.env.enabled.text.startsWith('本專案未確認') && s.env.trusted.tri === 'yes' && s.env.project.tri === 'none' && s.tally === '沒查到 1 項' && s.env.events.text.includes('本專案未確認'), s.env)
      check('掛勾的提醒（更新後要重新信任）有顯示', s.hooknote.includes('重新信任'), s.hooknote)
      shell.sandbox = pathToFileURL(proj).href; m = mark()
      setSc(at(2, A2, {}, HOOKS())); await click('重新檢查'); s = await settled()
      await shot('10-hooks-ok')
      check('有專案資料夾、掛勾都好：兩列都是「是」，寫出是哪個資料夾', s.env.enabled.tri === 'yes' && s.env.trusted.tri === 'yes' && s.env.project.text === proj && s.tally === '都準備好了' && s.env.events.text.includes('Stop：已信任') && since(m).some(q => q.key === 'status' && q.rest.includes('--project-dir')), s.env)
      setSc(at(2, A2, {}, HOOKS('untrusted'))); await click('重新檢查'); s = await settled()
      check('有掛勾還沒信任：「掛勾已信任」是「不是」（紅的、有原因），「本專案有啟用掛勾」仍是「是」', s.env.trusted.tri === 'no' && s.env.trusted.text.includes('還沒信任') && s.env.enabled.tri === 'yes' && s.tally === '要處理 1 項', s.env)
      setSc(at(2, A2, {}, HOOKS('disabled'))); await click('重新檢查'); s = await settled()
      check('有掛勾停用：「本專案有啟用掛勾」是「不是」；「掛勾已信任」是另一回事，照它自己的（是）', s.env.enabled.tri === 'no' && s.env.trusted.tri === 'yes' && s.tally === '要處理 1 項', s.env)
      check('有掛勾停用：原因用白話說是哪一個（回合結束後待命）和去哪裡看，不用程式裡的名字', s.env.enabled.text.includes('回合結束後待命') && s.env.enabled.text.includes('Codex 的設定') && !s.env.enabled.text.includes('Stop') && s.hooknote.includes('叫醒'), { enabled: s.env.enabled, note: s.hooknote })
      setSc(at(2, A2, {}, HOOKS('missing'))); await click('重新檢查'); s = await settled()
      check('這個專案沒有載入掛勾、Codex 裡卻有：「本專案有啟用掛勾」是「不是」，寫明是這個專案把它關掉了；「掛勾已信任」照樣是「是」', s.env.enabled.tri === 'no' && s.env.enabled.text.includes('這個專案把掛勾（或這個外掛）關掉了') && s.env.trusted.tri === 'yes' && s.env.events.text.includes('沒有載入'), s.env)
      const ASKED = 'no Codex program was found to ask'
      setSc(at(2, A2, {}, { ...HOOKS('unknown'), codex_hooks: { PostToolUse: 'unknown', Stop: 'unknown', Interrupt: 'unknown' }, codex_hooks_enabled: { PostToolUse: 'unknown', Stop: 'unknown', Interrupt: 'unknown' }, codex_hooks_trust: { PostToolUse: 'unknown', Stop: 'unknown', Interrupt: 'unknown' }, codex_hooks_project: { path: proj, given: true, found: true, why: ASKED } }))
      await click('重新檢查'); s = await settled()
      check('專案資料夾看得了、Codex 卻問不到：兩格都是「沒查到」，設定程式說的原因在那一格的「詳細」裡（不用點開的地方看不到英文）', s.env.enabled.tri === 'none' && s.env.trusted.tri === 'none' && s.env.enabled.text.includes('問不到 Codex') && s.env.enabled.text.includes(ASKED) && s.env.trusted.text.includes(ASKED) && !s.seen.includes(ASKED) && s.tally === '沒查到 2 項', s.env)
      shell.sandbox = null

      // ── L. 沒有對話代號：只能看 ──
      shell.thread = null; setSc(at(2, A2)); c0 = calls.length
      s = await openPanel()
      check('沒有對話代號：最上面明講只能看；會改東西的按鈕按不下去', s.warn.some(w => w.includes('只能看')) && s.env.thread.tri === 'no' && s.buttons.find(b => b.text === '送出')?.off === true && has(s, '重新檢查'), { warn: s.warn, buttons: s.buttons })
      shell.thread = 'thread-0000-AAAA1111'; await click('重新檢查'); s = await settled()
      check('對話代號樣子不對：寫「沒查到」，一樣只能看；整段沒有送出任何計畫', s.env.thread.tri === 'none' && s.env.thread.text.startsWith('沒查到') && s.warn.some(w => w.includes('只能看')) && callsOf('dcroom_plan', c0).length === 0, s.env.thread)

      // ── M. 確認碼過期 ──
      await boot({ life: 300 })
      shell.thread = T(4); setSc(at(1, A1, { 'do begin': D1 }))
      s = await openPanel(); m = mark()
      await plan('開始設定'); await sleep(700); s = await yes()
      check('確認碼過期：按了確定也不做，原因照樣顯示，按鈕回來可以重按', s.result?.ok === 'refused' && s.result.text.includes('過期') && !did(m).some(x => x.startsWith('do ')) && has(s, '開始設定') && !s.job, { result: s.result, did: did(m) })
      await boot()

      // ── N.「確定」的回答沒收到：不重送，改查現況接回那件工作 ──
      shell.thread = T(5); setSc(at(1, A1))
      s = await openPanel(); m = mark(); c0 = calls.length
      await plan('開始設定')
      setSc({ answers: { ...at(2, A2).answers, 'do begin': { a: D1, sleep: 1800 } } })
      shell.fault = 'dcroom_do'; yesN++; await click('確定')
      s = await until('接回那件工作', x => x.job && x.result?.ok === 'error', 8000)
      check('回答沒收到：明講沒有重送，並從現況接回正在跑的那件工作', s.result.text.includes('沒有重送') && s.job.title.includes('開始設定'), { result: s.result, job: s.job })
      s = await settled()
      check('回答沒收到：那件事只做了一次，做完照常顯示結果', callsOf('dcroom_do', c0).length === 1 && did(m).filter(x => x.startsWith('do begin')).length === 1 && s.result?.ok === 'true' && s.card.step === '2', { n: callsOf('dcroom_do', c0).length, did: did(m), result: s.result })

      // ── O. 工作在跑的時候分頁重新載入、或關掉再開 ──
      shell.thread = T(6); setSc(at(1, A1))
      s = await openPanel(); m = mark()
      await plan('開始設定')
      setSc({ answers: { ...at(2, A2).answers, 'do begin': { a: D1, sleep: 2500 } } })
      yesN++; await click('確定'); await until('工作開始', x => x.job)
      await browser.ev('again()'); await sleep(200)
      s = await until('重新載入後接回工作', x => x.ready && x.job, 10000)
      check('工作在跑時重新載入分頁：接回同一件工作', s.job.title.includes('開始設定'), s.job)
      s = await settled()
      check('重新載入後：做完照常顯示結果，那件事只做了一次', s.result?.ok === 'true' && s.card.step === '2' && did(m).filter(x => x.startsWith('do begin')).length === 1, { result: s.result, did: did(m) })
      shell.thread = T(7); setSc(at(1, A1))
      s = await openPanel(); m = mark(); c0 = calls.length
      await plan('開始設定')
      setSc({ answers: { ...at(2, A2).answers, 'do begin': { a: D1, sleep: 1000 } } })
      yesN++; await click('確定')
      for (let i = 0; i < 100 && callsOf('dcroom_do', c0).length === 0; i++) await sleep(10)
      await browser.ev('away()'); await sleep(2500) // 「確定」的回答還沒回來，分頁就關了
      await browser.ev('again()'); await sleep(200); s = await settled()
      check('分頁關掉時工作做完了：再打開看得到那件事的結果', callsOf('dcroom_job', c0).length === 1 && s.result?.ok === 'true' && s.result.text.includes('開始設定') && s.card.step === '2' && did(m).filter(x => x.startsWith('do begin')).length === 1, { result: s.result, did: did(m), jobCalls: callsOf('dcroom_job', c0).length })
      await sleep(400); await browser.ev('again()'); await sleep(200); s = await settled()
      check('結果交代過一次就不再重複顯示', !s.result && s.card.step === '2', s.result)
      shell.thread = T(10); setSc(at(1, A1))
      s = await openPanel(); m = mark()
      await plan('開始設定')
      setSc({ answers: { ...at(2, A2).answers, 'do begin': { a: D1, sleep: 1000 } } })
      yesN++; await click('確定'); await until('工作開始', x => x.job)
      await browser.ev('away()'); await sleep(2500) // 這次是「問進度」問到一半分頁關了：伺服器把結果回給了已經不在的那一頁
      await browser.ev('again()'); await sleep(200); s = await settled()
      check('問進度問到一半分頁關了（伺服器把結果回給了已經不在的那一頁）：再打開看得到那件事的結果，現況也是對的，那件事只做了一次', !s.job && s.result?.ok === 'true' && s.result.text.includes('開始設定') && s.card.step === '2' && has(s, '重新檢查') && did(m).filter(x => x.startsWith('do begin')).length === 1, { result: s.result, card: s.card })
      check('頁面把結果放上畫面之後，跟伺服器說了一聲「顯示過了」（帶那件工作的編號）', calls.some(c => c.name === 'dcroom_job' && c.args?.ack === true && c.out === 'ok'), calls.filter(c => c.name === 'dcroom_job').slice(-3))
      await sleep(400); await browser.ev('again()'); await sleep(200); s = await settled()
      check('說過「顯示過了」之後再打開：不再重複顯示', !s.result && s.card.step === '2', s.result)
      shell.thread = T(11); setSc(at(1, A1))
      s = await openPanel(); m = mark(); c0 = calls.length
      await plan('開始設定')
      setSc({ answers: { ...at(2, A2).answers, 'do begin': { a: D1, sleep: 6000 } } })
      yesN++; await click('確定'); await until('工作開始', x => x.job)
      await browser.ev('vis("hidden")')
      s = await until('這一頁沒在顯示就不追進度', x => x.job?.stop === 'hidden', 8000)
      const j1 = callsOf('dcroom_job', c0).length
      await sleep(3000)
      s = await snap()
      check('工作在跑、這一頁沒在顯示：不再問進度（3 秒內一次都沒問），畫面寫明這件事還在做', callsOf('dcroom_job', c0).length === j1 && j1 >= 1 && s.job?.stop === 'hidden' && s.text.includes('這件事還在做'), { j1, after: callsOf('dcroom_job', c0).length, job: s.job })
      await browser.ev('vis("visible")'); s = await settled()
      check('回到這一頁：接著追到做完', s.result?.ok === 'true' && s.card.step === '2' && did(m).filter(x => x.startsWith('do begin')).length === 1, { result: s.result, card: s.card })

      // ── P. 自動檢查有上限 ──
      shell.thread = T(8); shell.tweak = fast(2000, 5000)
      setSc(at(4, A4open)); c0 = calls.length
      s = await openPanel()
      check('自動檢查：照卡上交代的間隔和上限（這裡由外殼改短成 2 秒、5 秒）', s.card.state === 'waiting' && s.poll?.stop === '' && s.poll.text.includes('每 2 秒') && s.poll.text.includes('5 秒'), s.poll)
      s = await until('自動檢查到上限', x => x.poll?.stop === 'time', 12000)
      const n1 = callsOf('dcroom_check', c0).length
      await sleep(4500)
      check('到了上限就停：之後 4.5 秒沒有再查，畫面寫明停了、請按「重新檢查」', n1 >= 1 && n1 <= 3 && callsOf('dcroom_check', c0).length === n1 && s.poll.text.includes('停了') && s.poll.text.includes('重新檢查'), { n1, after: callsOf('dcroom_check', c0).length, poll: s.poll })
      const r1 = callsOf('dcroom_read', c0).length
      await click('重新檢查'); s = await settled()
      check('停了之後按「重新檢查」：照常能查，自動檢查重新開始算', callsOf('dcroom_read', c0).length === r1 + 1 && s.poll?.stop === '' && has(s, '重新檢查'), s.poll)
      shell.tweak = null

      // ── Q. 伺服器給的字一律當文字顯示 ──
      shell.thread = T(9)
      setSc(at(2, ans('todo', '<img src=x onerror="parent.__xss=1"><b>粗體</b>', { guild: '<script>parent.__xss=2</script>' }, 2)))
      s = await openPanel('&theme=dark')
      await shot('11-dark')
      check('設定程式的話裡有 HTML：原樣當文字顯示，沒有變成圖片、連結或程式', s.card.say.includes('<img src=x onerror=') && row(s, '伺服器 ID') === '<script>parent.__xss=2</script>' && s.odd === 0 && (await browser.ev('window.__xss')) === undefined, { say: s.card.say, odd: s.odd })
      check('外殼說是深色：頁面跟著換', s.scheme === 'dark', s.scheme)

      // ── R. 一開始連不上 Codex App；讀取時主機回錯誤 ──
      shell.thread = T(12); setSc(at(2, A2)); c0 = calls.length
      s = await openPanel('&initfail=1')
      check('一開始連不上 Codex App：照常有「重新檢查」和要貼給 Codex 的那一句；英文的原始訊息收在「詳細」裡；還沒叫任何工具', s.warn[0]?.startsWith('連不上 Codex App：這一次沒有查成。') && s.warn[0].includes('再連一次') && s.warnRaw.join() === 'host not ready' && has(s, '重新檢查') && s.foot.includes('$dcroom-setup 面板卡住了，請在對話裡帶我做') && !s.card && calls.length === c0, { warn: s.warn, raw: s.warnRaw, foot: s.foot })
      await click('重新檢查'); s = await until('連上了', x => x.card?.step === '2' && x.busy === 'false')
      check('按「重新檢查」：再連一次，連上就照常讀設定，剛才的說明收掉', s.warn.length === 0 && has(s, '送出') && callsOf('dcroom_read', c0).length === 1, { warn: s.warn })
      shell.fault = 'dcroom_read'; await click('重新檢查'); s = await until('讀取失敗的說明', x => x.warn.length > 0 && x.busy === 'false')
      check('讀取時主機回錯誤：主要那一句是白話，英文的原始訊息收在「詳細」裡；畫面留著上一次的', s.warn[0].startsWith('這一次沒有查成。畫面上可能還是上一次的') && !s.warn[0].includes('request') && s.warnRaw.join() === 'request timed out' && s.card?.step === '2', { warn: s.warn, raw: s.warnRaw })
      await click('重新檢查'); s = await settled()
      check('再按一次「重新檢查」：查到了，說明收掉', s.warn.length === 0 && s.card.step === '2', s.warn)

      // ── S. 討論室的 Python 在、但跑不起來：是「查到了、壞的」，不是「沒查到」 ──
      setSc({ ...at(2, A2), probe: 'crash' }); await boot()
      shell.thread = T(13); s = await openPanel()
      check('Python 在但跑不起來：環境那一格是紅的、算進「要處理」，不寫成「沒查到」；卡上給「重新下載 Python」', s.env.python.tri === 'no' && s.env.python.text.includes('跑不起來') && !s.env.python.text.startsWith('沒查到') && s.tally === '要處理 1 項' && s.card.state === 'stuck' && has(s, `重新下載 Python（${pin.size}）`) && s.card.todo.includes('換一份新的'), { env: s.env.python, tally: s.tally, card: s.card })
      setSc(at(2, A2)); await boot()

      // ── S2. python.txt 記著這台原本的 Python（已經設定好、用自己 Python 的電腦）：寫明用的是哪一份，不叫人下載 ──
      {
        const note = join(room, 'python.txt'), keptNote = readFileSync(note, 'utf8'), ownDir = join(work, 'own py 自己的 #1'), own = join(ownDir, 'python.exe')
        mkdirSync(ownDir, { recursive: true }); writeFileSync(own, 'fake own python'); writeFileSync(note, own + '\r\n')
        try {
          setSc({ ...at(2, A2), ownVersion: '3.13.5' }); await boot()
          shell.thread = T(13); s = await openPanel()
          check('用這台原本的 Python：環境那一格是綠的、寫明「用這台原本的 Python（版本）」，步驟不鎖、沒有下載的按鈕，照常走到第 2 步；「詳細」裡有它在哪', s.env.python.tri === 'yes' && s.env.python.text === '用這台原本的 Python（3.13.5）' && !s.tally.includes('要處理') && !s.locked && !s.buttons.some(b => b.text.includes('下載')) && s.card.step === '2' && s.env['python-path']?.text === own, { env: s.env, tally: s.tally, locked: s.locked, buttons: s.buttons.map(b => b.text) })
          setSc({ ...at(2, A2), ownProbe: 'crash' }); await boot()
          s = await openPanel()
          check('原本的 Python 壞了、討論室自己的那一份可用：Python 那一列寫面板先用自己的這一份；多一列紅的「掛勾用的 Python」寫是哪一份不能用、按重新檢查不會改，算進「要處理」；不叫人下載', s.env.python.tri === 'yes' && s.env.python.text.includes('面板先用討論室自己的這一份') && s.env['python-noted']?.tri === 'no' && s.env['python-noted'].text.includes('現在不能用') && s.env['python-noted'].text.includes(own) && s.env['python-noted'].text.includes('重新檢查') && s.tally.includes('要處理 1 項') && !s.buttons.some(b => b.text.includes('下載')), { env: s.env, tally: s.tally })
          renameSync(join(room, 'python'), join(room, 'python.off')) // 討論室自己的那一份也不在：沒有別的可以頂
          setSc({ ...at(2, A2), ownProbe: 'crash' }); await boot()
          s = await openPanel()
          check('原本的 Python 壞了：環境那一格是紅的、算進「要處理」；卡上說是原本那一份不能用，下載後 Claude 和 Codex 兩邊都會改用新的', s.env.python.tri === 'no' && s.env.python.text.includes('原本') && s.tally === '要處理 1 項' && s.locked && s.card.say.includes('兩邊') && s.card.say.includes(own) && has(s, `下載 Python（${pin.size}）`) && s.card.todo.includes('取代'), { env: s.env.python, tally: s.tally, card: s.card })
        } finally { writeFileSync(note, keptNote); if (existsSync(join(room, 'python.off'))) renameSync(join(room, 'python.off'), join(room, 'python')) }
        setSc(at(2, A2)); await boot()
      }

      // ── S3. 設定完成、用這台原本的 Python，按「改用討論室自己的 Python」：做完之後最上面那一格就是新的那一份，不用再按「重新檢查」（建置 101；Codex 複核 9da87fe 時在真的 Chrome 上看到還寫著原本那一份）──
      {
        const note = join(room, 'python.txt'), keptNote = readFileSync(note, 'utf8'), ownDir = join(work, 'own py 要換的 #2'), own = join(ownDir, 'python.exe')
        mkdirSync(ownDir, { recursive: true }); writeFileSync(own, 'fake own python'); writeFileSync(note, own + '\r\n')
        const fin = (more = {}, action = null) => ans('done', 'DC 平台設定好了。', { side: 'codex', finished: true, step: null, flow: 'first', checks: [], token_files: [], helper_rows: [['設定在哪一邊', '沒開']], keep_row: ['自動重新啟動', '開著；上次檢查 1 分鐘前'], legacy_left: null, ...more }, null, action)
        const ownFact = { python_own: { path: own, pin: pin.version } }, repointBtn = btn('repoint', '把這幾處也換過去', 'do', 'repoint', '--side', 'codex')
        const left = [['Codex 的收件程式', '換 Python 時重新啟動過，還沒看到它收到信']]
        const moved = ans('done', '開機捷徑、排程和收件程式都看過了。Codex 的開機捷徑：換好了；自動重新啟動的排程：換好了；Codex 的收件程式：重新啟動好了，用新的這一份。', { side: 'codex', rows: [], left: [] })
        const partly = ans('waiting', '有幾處還沒換完，等一下再按一次。Codex 的開機捷徑：換好了；自動重新啟動的排程：換好了；Codex 的收件程式：已經用新的這一份在跑，還沒看到它收完一輪信；等一下再按一次。', { side: 'codex', rows: [], left }, null, repointBtn)
        const adopt = { a: ans('done', 'Python 準備好了。', { private: { ok: true, why: 'adopted' } }, 1), fx: { adopt: true } }
        try {
          setSc({ ownVersion: '3.12.4', answers: { status: [fin(ownFact), fin()], 'private-python': adopt, 'do repoint': moved } }); await boot()
          shell.thread = T(13); s = await openPanel()
          const was = s.env.python.text, c1 = calls.length
          await plan('改用討論室自己的 Python'); s = await yes()
          check('換成討論室自己的 Python 做完：最上面 Python 那一格不再寫「這台原本的」（沒有按「重新檢查」），結果照樣是綠的「做好了」，那顆按鈕收掉', was === '用這台原本的 Python（3.12.4）' && s.env.python.tri === 'yes' && !s.env.python.text.includes('原本') && s.result?.ok === 'true' && s.result.text.includes('做好了') && !has(s, '改用討論室自己的 Python') && callsOf('dcroom_read', c1).length === 1, { was, env: s.env.python, result: s.result, reads: callsOf('dcroom_read', c1).length })
          writeFileSync(note, own + '\r\n')
          setSc({ ownVersion: '3.12.4', answers: { status: [fin(ownFact), fin({ python_left: left }, repointBtn)], 'private-python': adopt, 'do repoint': partly } }); await boot()
          s = await openPanel()
          await plan('改用討論室自己的 Python'); s = await yes()
          check('…換了、還有一處沒確認：最上面一樣已經是新的那一份；結果寫明還沒換完（不是綠的「做好了」），卡上留著「把這幾處也換過去」可以再按', !s.env.python.text.includes('原本') && s.result?.ok === 'pending' && s.result.text.includes('還沒換完') && has(s, '把這幾處也換過去'), { env: s.env.python, result: s.result, buttons: s.buttons.map(b => b.text) })
        } finally { writeFileSync(note, keptNote) }
        setSc(at(2, A2)); await boot()
      }

      // ── T. 第 7 步兼跑還沒選；結果框什麼時候收掉；退出登記；第 8 步和第二邊的「要做的事」 ──
      shell.thread = T(14); setSc(joinSc())
      s = await openPanel(); m = mark()
      check('第 7 步、兼跑還沒選：給兩顆明講的「兼跑」「不兼跑」，沒有「改成…」的開關；「面板說」叫人按的是「登記並啟動」', row(s, MANAGER_ROW)?.startsWith('你還沒選') && has(s, '兼跑') && has(s, '不兼跑') && !s.buttons.some(b => b.text.startsWith('改成')) && s.card.say.includes('「登記並啟動」') && !s.card.say.includes('登記這個對話'), { rows: s.card.rows, say: s.card.say, buttons: s.buttons.map(b => b.text) })
      await click('不兼跑'); s = await settled()
      check('按「不兼跑」：只是再查一次，那一列變「否」，之後才是「改成兼跑」', did(m).join() === `check --step 7 --side codex --session ${shell.thread}` && row(s, MANAGER_ROW) === '否' && has(s, '改成兼跑') && !has(s, '不兼跑'), { did: did(m), rows: s.card.rows })
      setSc(joinSc({ 'check 8': STOPPED })); shell.tweak = fast()
      await plan('登記並啟動'); s = await yes()
      check('登記並啟動成功（沒填名牌）：結果是綠的「做好了」', s.result?.ok === 'true' && s.card.step === '8' && s.card.state === 'waiting' && s.card.direct.length === 1 && regHas(shell.thread) === true, { result: s.result, card: s.card })
      s = await until('自動檢查發現收件程式停了', x => x.card?.state === 'stuck' && x.busy === 'false', 12000)
      check('狀態變了（收件程式停了）：上一個動作的綠色結果收掉，不跟紅色的卡互相矛盾', !s.result && s.card.chip === '卡住了' && has(s, '再啟動一次'), { result: s.result, card: s.card })
      check('登記留著、收件程式沒在跑：卡上有「退出登記」和為什麼；「直接啟動」那一列不再留著', has(s, '退出登記') && s.notes.some(n => n.includes('停止鍵')) && s.card.direct.length === 0, { notes: s.notes, rows: s.card.rows })
      setSc(joinSc({ 'check 8': STOPPED, 'do start': NO_START }))
      await plan('再啟動一次'); s = await yes()
      check('再啟動一次沒做成：紅色的「沒有做成」；「退出登記」還在', s.result?.ok === 'false' && s.result.text.includes('沒有做成') && has(s, '退出登記'), { result: s.result, buttons: s.buttons.map(b => b.text) })
      await click('重新檢查'); s = await settled()
      check('按「重新檢查」：上一個動作的結果收掉；登記還留著，「退出登記」也還在', !s.result && s.card.step === '8' && has(s, '退出登記') && has(s, '再啟動一次') && regHas(shell.thread) === true, { result: s.result, card: s.card, buttons: s.buttons.map(b => b.text) })
      m = mark(); await plan('退出登記'); s = await yes()
      check('退出登記：做完卡回到第 7 步，有「登記並啟動」可以按（不是「先做第 7 步」卻沒有按鈕）', s.result?.ok === 'true' && s.card.step === '7' && has(s, '登記並啟動') && regHas(shell.thread) === false && did(m).includes('leave-room'), { result: s.result, card: s.card, did: did(m) })
      shell.tweak = null
      shell.thread = T(15); setSc({ answers: { status: status(8, [C(8)]), 'check 8': A8 } })
      s = await openPanel()
      check('第 8 步、還沒啟動：「要做的事」叫人按啟動，不叫人去對話送一句話', s.card.step === '8' && s.card.todo.includes('啟動按鈕') && !s.card.todo.includes('送一句話') && !s.notes.some(n => n.includes('送一句話')) && has(s, '啟動收件程式'), { todo: s.card.todo, notes: s.notes })
      const SECOND = ['check', '--flow', 'second', '--side', 'codex']
      shell.thread = T(16); setSc({ answers: { status: status(6, [SECOND], { flow: 'second' }), 'check second': ans('todo', '這一邊的機器人還看不到 #ai-room。請 Claude 那一邊幫忙加，或自己到頻道設定加。', { sees_channel: false, added_by: null }, 6, btn('check-second', '再檢查', ...SECOND)) } })
      s = await openPanel()
      check('沿用這台已有設定（第二邊）的第 6 步：標題不寫「共 8 步」，「要做的事」是讓機器人看得到頻道，步驟列的第 2 步寫明沿用、算做完', s.h1.includes('沿用這台已經設定好的') && s.card.title === '第 6 步：讓機器人看得到 #ai-room' && s.card.todo.includes('看得到 #ai-room') && !s.card.todo.includes('建 #ai-room 頻道') && row(s, '機器人看得到頻道') === '還沒' && s.steps.length === 8 && s.steps[1].text.includes('沿用') && s.steps[1].mark === 'done' && s.steps[5].mark === 'now' && has(s, '再檢查'), { h1: s.h1, card: s.card, steps: s.steps })

      // ── U. 工作在跑時按「重新檢查」；問不到進度；工作做完時分頁關著（移除那一格）──
      shell.thread = T(17); setSc(at(1, A1))
      s = await openPanel(); m = mark()
      await plan('開始設定')
      setSc({ answers: { status: { a: at(1, A1).answers.status, sleep: 3500 }, 'check 1': A1, 'do begin': { a: ans('stuck', '放不進去：共用資料夾被別的程式占著。', {}, 1), sleep: 2000 } } })
      yesN++; await click('確定'); await until('工作開始', x => x.job)
      await click('重新檢查'); s = await settled()
      check('工作在跑時按「重新檢查」、工作在重讀回來之前做完：結果照樣顯示（沒有做成和原因），沒有被重讀蓋掉', s.result?.ok === 'false' && s.result.text.includes('沒有做成') && s.result.text.includes('放不進去') && s.card.step === '1' && did(m).filter(x => x.startsWith('do begin')).length === 1, { result: s.result, card: s.card })
      shell.thread = T(18); setSc(at(1, A1))
      s = await openPanel(); m = mark()
      await plan('開始設定')
      const st2 = at(2, A2).answers.status
      setSc({ answers: { status: [{ a: st2, sleep: 6500 }, st2], 'check 2': A2, 'do begin': { a: D1, sleep: 5500 } } })
      yesN++; await click('確定'); await until('工作開始', x => x.job)
      await click('重新檢查')
      let sawTime = false
      for (const end = Date.now() + 25000; Date.now() < end;) { s = await snap(); if (s.job?.stop === 'time') sawTime = true; if (s.ready && s.busy === 'false' && !s.job) break; await sleep(100) }
      check('工作在跑時按「重新檢查」：追進度的上限從這時重新算，不會幾秒後就寫「等了很久還沒做完」；做完照常顯示結果', !sawTime && s.result?.ok === 'true' && s.card?.step === '2' && did(m).filter(x => x.startsWith('do begin')).length === 1, { sawTime, result: s.result, card: s.card })
      shell.thread = T(19); setSc(at(1, A1))
      s = await openPanel(); m = mark()
      await plan('開始設定')
      setSc({ answers: { ...at(2, A2).answers, 'do begin': { a: D1, sleep: 1500 } } })
      shell.refuse = 'dcroom_job'; shell.tweak = sc => { if ('screen' in sc && 'job' in sc) sc.job = null } // 像面板的程式重開過：問進度它不認得，重新查現況時也不會帶著那件工作
      yesN++; await click('確定'); s = await settled()
      check('問進度時面板的程式不認得這件工作（像它重開過）：寫「不知道有沒有做完」並重新查現況；不寫成「沒有做」，也不留著舊卡讓人再按一次', s.result?.ok === 'error' && s.result.text.includes('不知道有沒有做完') && s.result.raw.some(t => t.includes('沒有這個工作')) && !s.text.includes('沒有做：') && s.card.step === '2' && !has(s, '開始設定') && did(m).filter(x => x.startsWith('do begin')).length === 1, { result: s.result, card: s.card })
      shell.refuse = null; shell.tweak = null
      // 追一件工作追多久：照伺服器說的（job.followMs）。這裡由外殼把它改短成 3 秒，工作自己要 8 秒
      shell.thread = T(21); setSc(at(1, A1))
      s = await openPanel(); m = mark()
      await plan('開始設定')
      setSc({ answers: { ...at(2, A2).answers, 'do begin': { a: D1, sleep: 8000 } } })
      shell.tweak = sc => { if (sc.job && typeof sc.job === 'object') sc.job.followMs = 3000 }
      const f0 = Date.now(); yesN++; await click('確定')
      let stopAt = null
      for (const end = Date.now() + 7500; Date.now() < end && stopAt === null;) { s = await snap(); if (s.job?.stop === 'time') stopAt = Date.now() - f0; else await sleep(100) }
      check('追一件工作追多久照伺服器說的：它說 3 秒，頁面 3 秒多就停、寫明先不追了（不是照頁面自己那個 12 分多鐘的數字）', stopAt !== null && stopAt >= 2800 && stopAt < 7000 && s.text.includes('等了很久還沒做完') && s.text.includes('重新檢查'), { stopAt, job: s.job })
      shell.tweak = null; await sleep(Math.max(0, 8600 - (Date.now() - f0)))
      await click('重新檢查'); s = await settled()
      check('停追之後工作做完了：按「重新檢查」看得到那件事的結果，那件事只做了一次', s.result?.ok === 'true' && s.result.text.includes('開始設定') && s.card.step === '2' && did(m).filter(x => x.startsWith('do begin')).length === 1, { result: s.result, card: s.card })
      shell.thread = T(20); setSc({ answers: AFTER })
      s = await openPanel(); m = mark(); c0 = calls.length
      await click('移除…'); await settled(); await click('機器人編號留著'); await settled()
      await plan('確定移除'); yesN++; await click('確定')
      for (let i = 0; i < 100 && callsOf('dcroom_do', c0).length === 0; i++) await sleep(10)
      await browser.ev('away()'); await sleep(2500) // 移除做完（沒做成）的時候，分頁已經關了
      await browser.ev('again()'); await sleep(200); s = await settled()
      check('移除做完時分頁關著：再打開停在移除那一格，看得到「沒有做成」和原因（不是跳回設定、什麼都沒說）', s.card?.slot === 'removal' && s.result?.ok === 'false' && s.result.text.includes('確定移除') && s.text.includes('收件程式關不掉') && did(m).filter(x => x.includes('--confirm')).length === 1, { card: s.card, result: s.result })

      // ── Z. 整輪下來 ──
      const all = records()
      check('「確定」按幾次，就只叫幾次執行；沒按確定的一次都沒有', callsOf('dcroom_do').length === yesN && yesN >= 17, { did: callsOf('dcroom_do').length, yesN })
      check('頁面只叫合約裡那六個工具', calls.every(c => ['dcroom_read', 'dcroom_check', 'dcroom_plan', 'dcroom_do', 'dcroom_job', 'dcroom_open_url'].includes(c.name)), [...new Set(calls.map(c => c.name))])
      check('頁面送出去的只有代號、確認碼、工作編號（和「這個結果顯示過了」）、步驟和三個文字欄；從來沒有像金鑰的字', calls.every(c => Object.keys(c.args ?? {}).every(k => ['view', 'pick', 'step', 'withManager', 'action', 'text', 'label', 'code', 'job', 'ack', 'which'].includes(k)) && !TOKEN_LIKE.test(JSON.stringify(c.args))))
      check('設定程式從來沒有被叫去問金鑰；金鑰只走「開金鑰視窗」', all.filter(q => q.kind === 'setup').every(q => !q.rest.includes('token-prompt')) && all.some(q => q.key === 'do token-window'))
      check('頁面沒有出錯（沒有沒接住的例外、沒有 console.error）', browser.errors.length === 0, browser.errors.slice(0, 3))
      // --serve 說按 Ctrl+C 結束時會刪臨時資料夾：另起一支來驗（Windows 沒辦法從外面送 Ctrl+C，所以在那支程式裡自己送出同一個訊號）
      const servePort = 20000 + (process.pid % 20000)
      const serveCode = `process.argv.push('--serve', '--port', '${servePort}'); await import(${JSON.stringify(import.meta.url)}); setTimeout(() => process.emit('SIGINT'), 300)`
      const sv = spawn(process.execPath, ['--input-type=module', '-e', serveCode], { stdio: ['ignore', 'pipe', 'pipe'] })
      let svOut = ''; sv.stdout.on('data', d => { svOut += d }); sv.stderr.on('data', d => { svOut += d })
      const svExit = await Promise.race([new Promise(r => sv.once('exit', r)), sleep(20000).then(() => { try { sv.kill() } catch {} ; return 'timeout' })])
      const svDir = /臨時資料夾：(.+?)（/.exec(svOut)?.[1]
      check('--serve：按 Ctrl+C 結束時真的把臨時資料夾刪掉', svExit === 0 && !!svDir && !existsSync(svDir) && svOut.includes('刪掉了'), { svExit, svDir, out: svOut.slice(-300) })
      if (svDir && existsSync(svDir)) { await sleep(500); try { rmSync(svDir, { recursive: true, force: true, maxRetries: 8, retryDelay: 300 }) } catch {} }
      check('原始碼：單一檔、不放外部資源、不連網', !/<(link|img|iframe|script\s+src|object|embed)\b/i.test(source) && !/\b(fetch|XMLHttpRequest|WebSocket|EventSource|importScripts)\s*\(|\bimport\s*\(|@import|url\(/.test(source) && !/(src|href)\s*=/.test(source) && !/https?:/.test(source))
      check('原始碼：只用文字放資料（沒有 innerHTML 這一類）', !/innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|srcdoc|setAttribute\('on/.test(source))
      check('原始碼：沒有密碼欄，也沒有金鑰欄', !/type:\s*'password'|type="password"/.test(source) && (source.match(/el\('input'/g) ?? []).length === 1)
      check('原始碼：計時只有三處（工具逾時、自動檢查、追工作），沒有 setInterval', !/setInterval/.test(bare) && (bare.match(/setTimeout\(/g) ?? []).length === 3, (bare.match(/setTimeout\(/g) ?? []).length)
      const SIMPLIFIED = /[们这为来对时说没还请录发问题检应该机钥闭启动记显连络设备确认码运档载资夹击钮尝试获续办号页标签态场维护换进讨论负责权让错误写读删绝]/
      const JARGON = /\b(argv|stdout|stderr|json|mcp|thread|session|uuid|exit code|relay_bots|SHA-256|PostToolUse)\b/i
      const pageWords = [...bare.matchAll(/'([^'\n]*[\u4e00-\u9fff][^'\n]*)'|`([^`\n]*[\u4e00-\u9fff][^`\n]*)`/g)].map(x => x[1] ?? x[2])
      const off = [...texts, ...pageWords].filter(t => SIMPLIFIED.test(t) || JARGON.test(t.replace(/thread-0000-AAAA1111/g, '')))
      check(`給人看的字（不用點開就看得到的畫面 ${texts.size} 個、頁面自己的 ${pageWords.length} 句）：繁體、沒有內部用語`, texts.size > 40 && pageWords.length > 40 && off.length === 0, off.slice(0, 3).map(t => t.slice(0, 200)))
    }
  } catch (e) {
    failN++
    console.log(`FAIL  測試自己出錯：${e.stack}`)
  } finally {
    if (browser) await browser.close()
    if (mcp) { try { mcp.p.kill() } catch {} }
    web.close()
    await sleep(400)
    if (!KEEP) { try { rmSync(work, { recursive: true, force: true, maxRetries: 8, retryDelay: 300 }) } catch (e) { console.log(`臨時資料夾沒刪掉：${work}（${e.message}）`) } } else console.log(`臨時資料夾留著：${work}`)
    console.log(`\n${pass} 過，${failN} 沒過`)
    process.exit(failN ? 1 : 0)
  }
}
