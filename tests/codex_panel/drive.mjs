// Codex 設定面板的伺服器（codex/panel/server.mjs）的測試：用管線直接跟它講話，像 Codex 桌面版那樣。
// 不用 Python、不連網、不碰真的 ~/.ai-room、~/.codex 和 Discord：家目錄、討論室、外掛資料夾全部在一個臨時資料夾，
// 伺服器要啟動的每個程式都換成 fake_backend.mjs（它記下指令列，照劇本回答）。
//   node tests/codex_panel/drive.mjs          全部
//   node tests/codex_panel/drive.mjs --keep   跑完不刪臨時資料夾（要看紀錄時）
import { spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { appendFileSync, copyFileSync, cpSync, existsSync, linkSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, realpathSync, renameSync, rmSync, rmdirSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { delimiter, dirname, join, relative } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url)), repo = dirname(dirname(here)), src = join(repo, 'codex', 'panel')
const work = mkdtempSync(join(tmpdir(), 'dcroom-panel-test-'))
const home = join(work, 'home 使用者 #1'), room = join(home, '.ai-room'), state = join(room, 'state'), LOG = join(state, 'collector-codex.log')
const codexHome = join(work, 'codexhome'), plugin = join(codexHome, 'plugins', 'cache', 'test-market', 'discord-ai-room', '9.9.9')
const fakeDir = join(work, 'fake'), proj = join(work, 'proj 專案 #1'), registry = join(room, 'registry.json')
const sleep = ms => new Promise(r => setTimeout(r, ms))
const sha = data => createHash('sha256').update(data).digest('hex')
const T = n => `${String(n).padStart(8, '0')}-aaaa-4aaa-8aaa-${String(n).padStart(12, '0')}` // 對話代號要長得像真的
const A = T(1), B = T(2)

// ── 在臨時資料夾組一份外掛，位置跟 Codex 裝的一樣：<CODEX_HOME>/plugins/cache/<來源>/discord-ai-room/<版本> ──
for (const d of [home, fakeDir, proj, join(plugin, 'panel'), join(plugin, 'lib'), join(plugin, '.codex-plugin')]) mkdirSync(d, { recursive: true })
for (const f of ['server.mjs', 'launch.cmd']) copyFileSync(join(src, f), join(plugin, 'panel', f))
copyFileSync(join(src, 'mcp.json'), join(plugin, '.mcp.json'))
if (existsSync(join(src, 'page.html'))) copyFileSync(join(src, 'page.html'), join(plugin, 'panel', 'page.html'))
else writeFileSync(join(plugin, 'panel', 'page.html'), '<!doctype html><main id="app">空殼 __VERSION__</main>')
writeFileSync(join(plugin, 'lib', 'plugin_setup.py'), '# stand-in: these tests never run Python\n')
const pin = { ...JSON.parse(readFileSync(join(repo, 'plugin', 'python_pin.json'), 'utf8')), sha256: sha('FAKE-PYTHON-ZIP') } // 真的那一份，只換成替身下載內容的指紋
writeFileSync(join(plugin, 'lib', 'python_pin.json'), JSON.stringify(pin))
writeFileSync(join(fakeDir, 'pin.json'), JSON.stringify(pin))
writeFileSync(join(plugin, '.codex-plugin', 'plugin.json'), JSON.stringify({ name: 'discord-ai-room', version: '9.9.9' }))
function tree(dir) { // 資料夾裡每個檔的名字和內容的指紋
  const h = createHash('sha256')
  const walk = d => { for (const e of readdirSync(d, { withFileTypes: true }).sort((a, b) => (a.name < b.name ? -1 : 1))) { const p = join(d, e.name); h.update(relative(dir, p)); e.isDirectory() ? walk(p) : h.update(readFileSync(p)) } }
  walk(dir)
  return h.digest('hex')
}

const strip = (env, ...names) => Object.fromEntries(Object.entries(env).filter(([k]) => !names.includes(k.toUpperCase())))
const TIMES = { quick: 300, wait: 4000, step7: 1500, every: 100 }
const NEEDED = ['SystemRoot', 'TEMP', 'TMP', 'APPDATA', 'LOCALAPPDATA', 'ComSpec']
/** Codex 啟動伺服器時的環境：缺 TEMP、LOCALAPPDATA 這些，還帶著不該傳下去的 CODEX_HOME 和 CODEX_THREAD_ID。 */
const envFor = (times = {}) => ({
  ...strip(process.env, 'USERPROFILE', 'HOME', 'HOMEDRIVE', 'HOMEPATH', 'AI_ROOM_HOME', 'CODEX_HOME', 'CODEX_THREAD_ID', 'TEMP', 'TMP', 'APPDATA', 'LOCALAPPDATA', 'COMSPEC', 'SYSTEMROOT', 'WINDIR'),
  USERPROFILE: home, AI_ROOM_HOME: room, CODEX_HOME: 'C:\\not-the-real-codex-home', CODEX_THREAD_ID: 'leaked-from-codex', AI_ROOM_SETUP_FRONT: 'leaked-front', DCROOM_FAKE_DIR: fakeDir,
  DCROOM_PANEL_TEST_STORE: join(work, 'no codex package'), // 小腳本不去問這台 Windows 有沒有裝商店版 Codex：測試結果不看這台裝了什麼
  DCROOM_PANEL_TEST: JSON.stringify({ shim: [process.execPath, join(here, 'fake_backend.mjs')], times: { ...TIMES, ...times } }),
})

let pass = 0, failN = 0
function check(name, ok, detail = '') {
  ok ? pass++ : failN++
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok || detail === '' ? '' : `  → ${typeof detail === 'string' ? detail : JSON.stringify(detail)}`.slice(0, 1500)}`)
}
const texts = new Set() // 給人看的字，最後一起檢查
const quoted = new Set(), q = t => (quoted.add(t), t) // 照抄真的設定程式的原話（裡面有 config.json 這種字）：那是它的字，不是面板自己寫的，最後那一項檢查不算它
function harvest(v, k = '') {
  if (typeof v === 'string') { if (['say', 'title', 'todo', 'label', 'why', 'refused', 'stateWord', 'note', 'word', '#'].includes(k)) texts.add(v) }
  else if (Array.isArray(v)) v.forEach(x => harvest(x, ['notes', 'lines', 'rows'].includes(k) ? '#' : k))
  else if (v && typeof v === 'object') for (const [n, x] of Object.entries(v)) harvest(x, n)
}
class Server {
  constructor(cmd, args, opts = {}) {
    this.p = spawn(cmd, args, { stdio: ['pipe', 'pipe', 'pipe'], ...opts })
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
      const t = setTimeout(() => no(new Error(`timeout: ${method} ${JSON.stringify(params).slice(0, 200)} ${this.err}`)), 40000)
      this.wait.set(id, m => { clearTimeout(t); ok(m) })
      this.p.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n')
    })
  }
  async hello() { return (await this.rpc('initialize', { protocolVersion: '2025-06-18', clientInfo: { name: 'drive', version: '0' }, capabilities: {} })).result }
  /** 像頁面那樣叫一個工具：對話代號和專案資料夾是 Codex 帶的（_meta），不是頁面填的。 */
  async call(name, args = {}, thread = A, meta = {}) {
    const m = await this.rpc('tools/call', { name, arguments: args, _meta: { ...(thread ? { threadId: thread } : {}), ...meta } })
    if (m.error) throw new Error(`${name}: ${m.error.message}`)
    harvest(m.result.structuredContent)
    return m.result.structuredContent
  }
  close() { this.p.stdin.end(); return this.exited }
}
const start = (times, extra = ['--node-from=path']) => new Server(process.execPath, [join(plugin, 'panel', 'server.mjs'), ...extra], { cwd: plugin, env: envFor(times) })

// ── 劇本和紀錄 ──
const setSc = s => { writeFileSync(join(fakeDir, 'scenario.json'), JSON.stringify(s)); for (const f of ['counters.json', 'progress.json']) rmSync(join(fakeDir, f), { force: true }) }
const records = () => { try { return readFileSync(join(fakeDir, 'record.jsonl'), 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)) } catch { return [] } }
const mark = () => records().length, since = n => records().slice(n)
const ans = (state, say, facts = {}, step = null, action = null) => ({ step, state, say, facts, action })
const btn = (id, label, ...args) => ({ id, label, args })
const C = (n, ...more) => ['check', '--step', String(n), '--side', 'codex', ...more]
const ORDER = [1, 2, 4, 5, 6, 7, 8]
const status = (step, checks, more = {}) => ans('todo', `DC 平台還沒設定好：做到第 ${step} 步。`, { side: 'codex', finished: false, step, flow: 'first', checks, ...more })
/** 設定做到第 n 步、那一步的檢查回 answer（真的 status 只列從那一步起的檢查）。 */
const at = (n, answer, extra = {}, statusMore = {}) => ({ answers: { status: status(n, ORDER.filter(s => s >= n).map(s => (s === 7 ? C(7, '--session', '$SESSION') : C(s))), statusMore), [`check ${n}`]: answer, ...extra } })
const card = r => r.screen.card
const button = (r, name) => card(r).buttons.find(b => b.name === name)
const norm = p => { try { return realpathSync.native(p).toLowerCase() } catch { return String(p).replace(/\//g, '\\').toLowerCase() } }
const same = (a, b) => typeof a === 'string' && typeof b === 'string' && norm(a) === norm(b)
const val = (args, name) => args[args.indexOf(name) + 1]
const logText = () => { try { return readFileSync(LOG, 'utf8') } catch { return '' } }
const regHas = t => { try { return JSON.parse(readFileSync(registry, 'utf8')).sessions.some(e => e.side === 'codex' && e.session === t) } catch { return null } }
const alive = pid => { try { process.kill(pid, 0); return true } catch { return false } }
/** 一段新加的測試：中途出錯只算這一段沒過，後面的照跑。 */
async function section(name, fn) { try { await fn() } catch (e) { check(`${name}：這一段跑得完`, false, String(e?.stack ?? e).slice(0, 900)) } }
/** 像頁面那樣追到做完，再說一聲「這個結果顯示過了」（ack）；seenIt = false 是分頁在這之前關掉了。 */
async function waitJob(s, job, thread = A, seenIt = true) {
  for (let i = 0; i < 60 && job.state !== 'done'; i++) job = (await s.call('dcroom_job', { job: job.id }, thread)).job
  if (seenIt && job.state === 'done') await s.call('dcroom_job', { job: job.id, ack: true }, thread)
  return job
}
/** 像頁面按一個「會做事」的按鈕：先列出要做什麼，再確定，等它做完。 */
async function act(s, r, name, extra = {}, thread = A, meta = {}) {
  const b = button(r, name)
  if (!b) throw new Error(`畫面上沒有 ${name}：${JSON.stringify(card(r).buttons.map(x => x.name))}`)
  const plan = await s.call('dcroom_plan', { action: b.id, ...extra }, thread, meta)
  if (!plan.code) return { plan }
  const d = await s.call('dcroom_do', { code: plan.code }, thread, meta)
  return { plan, first: d.job, job: d.job ? await waitJob(s, d.job, thread) : null, refused: d.refused }
}

const servers = []
try {
  const before = tree(plugin)
  const code = readFileSync(join(src, 'server.mjs'), 'utf8'), bare = code.replace(/\/\/.*$/gm, '')
  setSc({})
  let s = start(); servers.push(s)

  // ── A. 握手和工具清單 ──
  const hi = await s.hello()
  check('握手：回 2026-07-28、沒有給模型看的說明', hi.protocolVersion === '2026-07-28' && !('instructions' in hi), hi)
  check('握手：宣告 codex/sandbox-state（Codex 才會帶專案資料夾）', JSON.stringify(hi.capabilities.experimental?.['codex/sandbox-state']) === '{}', hi.capabilities)
  const tools = (await s.rpc('tools/list')).result.tools
  check('工具：就是設計表上那七個', tools.map(t => t.name).join() === 'open_dcroom_setup,dcroom_read,dcroom_check,dcroom_plan,dcroom_do,dcroom_job,dcroom_open_url', tools.map(t => t.name))
  check('入口：帶頁面、是對話旁的分頁；跟其他工具一樣只有面板叫得到，模型看不到', tools[0]._meta.ui.resourceUri === 'ui://dcroom-setup/main' && tools[0]._meta['openai/ui'].entrypoints[0].type === 'thread' && JSON.stringify(tools[0]._meta.ui.visibility) === '["app"]', tools[0]._meta)
  check('其餘六個：只有頁面叫得到，也不是入口', tools.slice(1).every(t => JSON.stringify(t._meta.ui.visibility) === '["app"]' && !t._meta['openai/ui'] && !t._meta.ui.resourceUri))
  const readTool = tools.find(t => t.name === 'dcroom_read'), checkTool = tools.find(t => t.name === 'dcroom_check')
  check('「重新檢查」沒有標成唯讀：它會跑各步的檢查，第 8 步可能送出叫醒測試（標的跟「查一步」一樣，說明也寫了）', readTool.annotations.readOnlyHint === false && readTool.annotations.openWorldHint === true && JSON.stringify(readTool.annotations) === JSON.stringify(checkTool.annotations) && /wake test/.test(readTool.description) && !/Changes nothing/.test(readTool.description), readTool)
  check('沒有任何工具的輸入是指令、參數或路徑', tools.every(t => Object.keys(t.inputSchema.properties).every(k => ['view', 'pick', 'step', 'withManager', 'action', 'text', 'label', 'code', 'job', 'ack', 'which'].includes(k))))
  check('只有「確定」標成會改東西', tools.filter(t => t.annotations.destructiveHint).map(t => t.name).join() === 'dcroom_do')
  const res = (await s.rpc('resources/list')).result.resources
  const page = (await s.rpc('resources/read', { uri: res[0].uri })).result.contents[0]
  check('頁面讀得到、版本號有換上去', res.length === 1 && page.mimeType === 'text/html;profile=mcp-app' && page.text.length > 20 && !page.text.includes('__VERSION__'))
  check('入口工具：只回版本，不做事', (await s.call('open_dcroom_setup')).version === '9.9.9' && records().length === 0)
  check('不認得的方法、工具、頁面：回錯誤', (await s.rpc('nope')).error?.code === -32601 && !!(await s.rpc('tools/call', { name: 'nope', arguments: {} })).error && !!(await s.rpc('resources/read', { uri: 'ui://other/x' })).error)
  check('參數型別不對：回錯誤，不是當成沒事', !!(await s.rpc('tools/call', { name: 'dcroom_read', arguments: { view: 'everything' }, _meta: { threadId: A } })).error && !!(await s.rpc('tools/call', { name: 'dcroom_check', arguments: { step: 9 }, _meta: { threadId: A } })).error)

  // ── B. 這台還沒有 Python ──
  let r = await s.call('dcroom_read')
  check('沒有 Python：三態是「不是」、其他步驟鎖住、只有下載按鈕（要先確認）', r.env.python.ok === false && r.screen.locked === true && card(r).buttons.length === 1 && button(r, 'get-python')?.kind === 'do' && button(r, 'get-python').call === null && card(r).step === 1, card(r))
  const rowOf = (c, label) => c.rows.find(([l]) => l === label)?.[1] ?? ''
  check('沒有 Python：大小、來源、要不要管理員、移除時會不會刪，各自一列（不擠在一段話裡）', rowOf(card(r), '大小').includes(pin.size) && rowOf(card(r), '來源') === 'python.org' && rowOf(card(r), '管理員權限') === '不用' && rowOf(card(r), '移除外掛時').includes('刪') && !card(r).say.includes(pin.size) && button(r, 'get-python').label.includes(pin.size) && card(r).todo.includes('下載'), card(r))
  check('讀取：沒有啟動任何程式，也沒有建任何資料夾', records().length === 0 && !existsSync(room))
  check('讀取：收到對話代號；標出測試替身；紀錄檔寫明還沒有', r.thread.ok === true && r.env.test === true && r.env.log.ok !== true && !!r.env.log.why && same(r.env.log.path, LOG), r.env)
  check('要貼給 Codex 的那一句：帶著原因（只打 $dcroom-setup 的話，技能會先請人回來開面板）；頁面自己備用的那一句跟它一樣', r.paste === '$dcroom-setup 面板卡住了，請在對話裡帶我做' && readFileSync(join(src, 'page.html'), 'utf8').includes(`const PASTE = '${r.paste}'`), r.paste)
  check('環境：列出替 Python 補了哪些變數；CODEX_HOME 推得出來', ['LOCALAPPDATA', 'APPDATA', 'TMP', 'ComSpec'].every(n => r.env.filled.includes(n)) && r.env.codexHome.ok === true && r.env.node.from === 'path', r.env)
  const noThread = await s.call('dcroom_read', {}, null)
  check('沒有對話代號：三態是「不是」，卡上提醒只能看', noThread.thread.ok === false && card(noThread).notes.some(n => n.includes('只能看')))
  check('對話代號樣子不對：三態是「沒查到」', (await s.call('dcroom_read', {}, 'thread-0000-AAAA1111')).thread.ok === null)
  check('沒有對話代號：不發確認碼', !!(await s.call('dcroom_plan', { action: button(r, 'get-python').id }, null)).refused)
  check('被拒的呼叫：不建任何資料夾（紀錄也不為它建）', !!(await s.call('dcroom_do', { code: 'nope' })).refused && !existsSync(room))
  check('還沒有 Python 的第一屏：掛勾那一格只說「要等第 1 步做完才查得到」', typeof r.hooks.later === 'string' && r.hooks.later.includes('第 1 步') && r.hooks.events.length === 0, r.hooks)

  // ── C. 下載討論室自己的 Python（長工作）──
  const beginAns = ans('todo', '還沒把程式放進共用資料夾。', { flow: 'first' }, 1, btn('begin', '開始設定', 'do', 'begin', '--side', 'codex'))
  const adopt = { a: ans('done', 'Python 準備好了。', { private: { ok: true, why: 'adopted' } }, 1), fx: { adopt: true } }
  const fetchSc = (top = {}, more = {}) => ({ ...top, answers: { ...at(1, beginAns).answers, 'private-python': adopt, ...more } })
  setSc(fetchSc({ curl: { body: 'TAMPERED-ZIP' } }))
  let m = mark(), x = await act(s, r, 'get-python'), rec = since(m)
  check('下載：先列出要做什麼（來源、大小、會核對）', x.plan.lines.length >= 3 && x.plan.lines.some(l => l.includes('python.org') && l.includes(pin.size)) && x.plan.lines.some(l => l.includes('官方公布')) && !x.plan.lines.some(l => l.includes('SHA-256')) && x.plan.goodForSeconds === 300, x.plan)
  check('下載失敗後的卡：「要做的事」叫人按「再試一次」，不是再說一次「下載好就接著做」', card(x.job.result).todo.includes('再試一次') && !card(x.job.result).todo.includes('下載好'), card(x.job.result).todo)
  check('下載的檔案和官方的不一樣：明確說沒成功、不用它', x.job.result.ok === false && x.job.result.say.includes('不一樣') && card(x.job.result).state === 'stuck' && button(x.job.result, 'get-python')?.label === '再試一次', x.job.result)
  const curl = rec.find(q => q.kind === 'curl')
  check('下載：用 System32 的 curl，只走 https、有大小上限，網址是外掛裡記的那一個', curl.args[0] === '-q' && /\\System32\\curl\.exe$/i.test(curl.exe) && val(curl.args, '--proto') === '=https' && val(curl.args, '--proto-redir') === '=https' && val(curl.args, '--max-filesize') === String(pin.max_bytes) && val(curl.args, '--max-time') === '280' && val(curl.args, '--retry-max-time') === '270' && curl.args.includes('--fail') && curl.args.at(-1) === pin.url, curl)
  check('下載：從討論室的上一層跑，給的是相對路徑', same(curl.cwd, home) && /^\.ai-room\\python\\\d+\.\d+\.\d+-[0-9a-f]{12}\\python\.zip\.part$/.test(val(curl.args, '--output')), curl)
  check('檔案不對：沒有解壓縮、沒有試跑、沒有交給設定程式', rec.every(q => q.kind === 'curl'), rec.map(q => q.kind))
  check('檔案不對：那一份留著沒刪，裡面有這次下載的認領檔', readdirSync(join(room, 'python')).length === 1 && existsSync(join(room, 'python', readdirSync(join(room, 'python'))[0], '.ai-room-fetch')))
  check('紀錄：寫在討論室的 state 資料夾、每行開頭是時間和 panel、有原始原因', /^\d\d-\d\d \d\d:\d\d:\d\d panel start /.test(logText()) && logText().includes('python-download-failed') && logText().includes('SHA-256') && readdirSync(state).join() === 'collector-codex.log', readdirSync(state))

  setSc(fetchSc({ curl: { exit: 6 }, powershell: { exit: 1 } }))
  r = await s.call('dcroom_read'); x = await act(s, r, 'get-python')
  check('連不上：明確說沒成功，兩種下載方式各自的原因都留著', x.job.result.ok === false && x.job.result.say.includes('連不上') && x.job.result.raw.includes('curl') && x.job.result.raw.includes('PowerShell') && x.job.result.raw.includes('Could not resolve host'), x.job.result)
  check('連不上：給 IT 的話獨立一格（可以一鍵複製）、python.org 的連結、「貼給 Codex」', card(x.job.result).copy?.label.includes('IT') && card(x.job.result).copy.text.includes('www.python.org') && card(x.job.result).copy.text.includes('python.exe') && !card(x.job.result).say.includes('%USERPROFILE%') && card(x.job.result).say.includes('IT') && card(x.job.result).links.some(l => l.which === 'python') && card(x.job.result).notes.some(n => n.includes('$dcroom-setup')), card(x.job.result))
  setSc(fetchSc({ tar: { exit: 1 } })); r = await s.call('dcroom_read'); x = await act(s, r, 'get-python')
  check('解壓縮失敗：明確說沒成功', x.job.result.ok === false && x.job.result.say.includes('解壓縮'), x.job.result)
  setSc(fetchSc({ probe: 'missing' })); r = await s.call('dcroom_read'); m = mark(); x = await act(s, r, 'get-python')
  check('下載的 Python 少了要用的部分：不用它，也不交給設定程式', x.job.result.ok === false && x.job.result.say.includes('少了') && !since(m).some(q => q.key === 'private-python'), x.job.result)
  setSc(fetchSc({}, { 'private-python': { silent: true, exit: 1, stderr: 'Traceback: boom-finish' } })); r = await s.call('dcroom_read'); m = mark(); x = await act(s, r, 'get-python')
  check('收尾的回答掉了：結果是「不知道」，收尾沒有跑第二次', x.job.result.ok === null && x.job.result.raw.includes('boom-finish') && since(m).filter(q => q.key === 'private-python').length === 1, x.job.result)

  setSc(fetchSc({ curl: { exit: 6 }, powershell: { sleep: 2500 } }))
  r = await s.call('dcroom_read'); m = mark()
  const getId = button(r, 'get-python').id
  const d0 = await s.call('dcroom_do', { code: (await s.call('dcroom_plan', { action: getId })).code })
  check('長工作：先回「還在跑」和目前的進度', d0.job.state === 'running' && d0.job.result === null && d0.job.lines.length >= 1 && d0.job.name === 'get-python', d0.job)
  check('還在跑：同一個對話不能再開始別的', !!(await s.call('dcroom_plan', { action: getId })).refused)
  const mid = await s.call('dcroom_read')
  check('還在跑時重開頁面：接得回那個工作', mid.job?.id === d0.job.id && mid.job.state === 'running', mid.job)
  check('別的對話拿這個工作編號來問：擋', !!(await s.call('dcroom_job', { job: d0.job.id }, B)).refused && !!(await s.call('dcroom_job', { job: 'no-such-job' })).refused)
  const fin = await waitJob(s, d0.job)
  rec = since(m)
  check('下載成功（curl 不行，改用 PowerShell）', fin.state === 'done' && fin.result.ok === true && fin.lines.some(l => l.includes('換另一種方式')) && fin.lines.length >= 5, fin)
  const ps = rec.find(q => q.kind === 'powershell'), tar = rec.find(q => q.kind === 'tar'), pr = rec.find(q => q.kind === 'probe'), pp = rec.find(q => q.key === 'private-python')
  check('PowerShell：網址和檔名走環境變數，不拼進指令', ps.env.AI_ROOM_FETCH_URL === pin.url && /python\.zip\.part$/.test(ps.env.AI_ROOM_FETCH_OUT) && ps.args.includes('-NoProfile') && !ps.args.join(' ').includes('python.org'), ps)
  check('解壓縮：System32 的 tar、相對路徑', /\\System32\\tar\.exe$/i.test(tar.exe) && tar.args[0] === '-xf' && same(tar.cwd, home) && !/^[A-Za-z]:/.test(val(tar.args, '-C')), tar)
  const tag = val(pp.rest, '--tag')
  check('試跑和收尾都用新下載的那一份；試跑的程式從標準輸入給', same(pr.exe, join(room, 'python', tag, 'python.exe')) && pr.args.join() === ['-I', '-', ...pin.needs].join() && pr.stdin > 100 && same(pp.exe, pr.exe) && pp.args.slice(0, 2).join() === '-I,-B' && pp.rest.join(' ') === `private-python --tag ${tag} --side codex`, { pr, pp })
  r = await s.call('dcroom_read')
  check('下載後：Python 是「是」、步驟解鎖、輪到第 1 步；工作已經交代完', r.env.python.ok === true && r.env.python.version === pin.version && r.screen.locked === false && button(r, 'begin')?.kind === 'do' && r.job === null && r.env.log.ok === true, r.env)
  setSc({ probe: 'crash', ...at(1, beginAns) }); r = await s.call('dcroom_read')
  check('Python 現在跑不起來：三態是「沒查到」、帶原因，給重新下載', r.env.python.ok === null && !!r.env.python.why && r.env.python.raw.includes('0xc0000135') && button(r, 'get-python')?.label.startsWith('重新下載') && r.screen.locked === true, r.env.python)
  setSc({ probe: 'other', ...at(1, beginAns) })
  check('Python 回答的不是它自己：不算能用', (await s.call('dcroom_read')).env.python.ok === null)

  // ── D. 叫設定程式：環境、工作資料夾、只讀最後一行 ──
  const guildTodo = ans('todo', '還沒告訴面板是哪個 Discord 伺服器。', {}, 2)
  setSc(at(2, { a: guildTodo, noise: 'DeprecationWarning: something old\n{"junk": true}\n' }))
  m = mark(); r = await s.call('dcroom_read'); rec = since(m).filter(q => q.kind === 'setup')
  check('只讀最後一行：前面有別的輸出也讀得對', card(r).step === 2 && card(r).state === 'todo' && card(r).stateWord === '輪到你' && card(r).say.includes('哪個 Discord 伺服器'), card(r))
  check('第 2 步：貼連結要先確認、有開 Discord 的連結、步驟列標對', button(r, 'link-guild')?.kind === 'do' && button(r, 'link-guild').ask.field === 'text' && card(r).links[0].which === 'discord' && r.screen.steps.map(t => t.mark).join() === 'done,now,todo,todo,todo,todo,todo,todo', r.screen.steps)
  check('Python：用 -I -B 跑外掛裡的設定程式，從家目錄跑', rec.length === 2 && rec.every(q => q.args.slice(0, 2).join() === '-I,-B' && same(q.args[2], join(plugin, 'lib', 'plugin_setup.py')) && same(q.cwd, home) && same(dirname(dirname(q.exe)), join(room, 'python'))), rec)
  check('Python 的環境：Codex 沒給的都補上了', rec.every(q => NEEDED.every(n => q.env[n])), rec[0]?.env)
  check('Python 的環境：CODEX_HOME 是從外掛位置推的；平常不帶 CODEX_THREAD_ID', rec.every(q => same(q.env.CODEX_HOME, codexHome) && q.env.CODEX_THREAD_ID === null), rec[0]?.env)
  check('status 帶這個對話的代號；沒拿到專案資料夾就不帶 --project-dir', rec[0].rest.join(' ') === `status --side codex --session ${A}`, rec[0].rest)

  // ── E. 貼連結：只取出編號；像金鑰的字不做、不記 ──
  const G = '123456789012345678', CH = '223456789012345678', linkId = button(r, 'link-guild').id
  const plan = (text, more = {}) => s.call('dcroom_plan', { action: linkId, text, ...more })
  const good = [`https://discord.com/channels/${G}/${CH}`, `<https://discord.com/channels/${G}/${CH}>`, `https://ptb.discord.com/channels/${G}`, `discordapp.com/channels/${G}/${CH}/999`, G, `  ${G}  `]
  const goods = []; for (const t of good) goods.push(await plan(t))
  check('連結：認得的六種寫法，都只取出伺服器編號', goods.every(o => o.code && o.lines[0].includes(G) && !o.lines.join().includes(CH)), goods)
  const bads = { '': '沒有貼到', 'https://discord.gg/abcdef': '邀請別人', [`https://discord.com/channels/@me/${CH}`]: '私人訊息', 'https://discord.com/oauth2/authorize?client_id=1': '邀請機器人', 'https://discord.com/developers/applications/1': 'Developer Portal', 'https://example.com/channels/1': '不是 Discord', 'https://discord.com/channels/abc': '找不到伺服器的編號', '12345': '17 到 20 位', '隨便打的字': '看不懂' }
  const wrong = []; for (const [t, expect] of Object.entries(bads)) { const o = await plan(t); if (!(typeof o.refused === 'string' && o.refused.includes(expect))) wrong.push([t, o]) }
  check('連結：九種貼錯的，各回一句說得出哪裡錯的話，不執行', wrong.length === 0, wrong)
  const TOKEN = `${Buffer.from('123456789012345678').toString('base64')}.GabcDE.${'x'.repeat(38)}` // 長得像，不是真的
  m = mark()
  const tok = [await plan(TOKEN), await s.call('dcroom_read', { view: 'setup', memo: `my token is ${TOKEN}` }), await s.call('dcroom_do', { code: TOKEN }), await s.call('dcroom_plan', { action: linkId, text: G, extra: [{ deep: TOKEN }] })]
  check('像金鑰的字：放在哪個欄位都整個不做', tok.every(o => typeof o.refused === 'string' && o.refused.includes('金鑰')) && since(m).length === 0, tok)
  check('像金鑰的字：沒有進紀錄檔，也沒有傳給任何程式', !logText().includes(TOKEN.slice(0, 24)) && !logText().includes('x'.repeat(30)) && !readFileSync(join(fakeDir, 'record.jsonl'), 'utf8').includes('x'.repeat(30)))
  setSc(at(2, guildTodo, { 'do guild': ans('done', '記下來了。', { guild: G }, 2) }))
  r = await s.call('dcroom_read'); m = mark(); x = await act(s, r, 'link-guild', { text: `https://discord.com/channels/${G}/${CH}` })
  let did = since(m).filter(q => q.key.startsWith('do '))
  check('貼連結：設定程式只收到編號；做成是「是」', x.job.result.ok === true && did.length === 1 && did[0].rest.join(' ') === `do guild --guild-id=${G} --side codex`, did)

  // ── F. 頁面永遠送不了指令；確認碼只能用一次，綁對話和當時那一條 ──
  const beginSc = (more = {}) => at(1, beginAns, { 'do begin': ans('done', '放好了。', {}, 1), ...more })
  setSc(beginSc()); r = await s.call('dcroom_read'); m = mark()
  const beginId = button(r, 'begin').id
  const tries = [await s.call('dcroom_plan', { action: 'do begin --side codex' }), await s.call('dcroom_plan', { action: 'begin' }), await s.call('dcroom_plan', { action: ['do', 'begin'] }),
    await s.call('dcroom_do', { code: 'do begin', args: ['do', 'begin'] }), await s.call('dcroom_do', { args: ['do', 'begin'], argv: ['do', 'begin'] }), await s.call('dcroom_do', { code: 'not-a-code' })]
  check('頁面自己送指令或亂給確認碼：全部擋', tries.every(o => !!o.refused), tries)
  let c1 = (await s.call('dcroom_plan', { action: beginId })).code
  check('別的對話拿確認碼去用：擋', !!(await s.call('dcroom_do', { code: c1 }, B)).refused)
  check('被擋之後原對話再用：也擋（已作廢）', !!(await s.call('dcroom_do', { code: c1 })).refused)
  c1 = (await s.call('dcroom_plan', { action: beginId })).code
  check('呼叫沒帶對話代號：擋，而且作廢', !!(await s.call('dcroom_do', { code: c1 }, null)).refused && !!(await s.call('dcroom_do', { code: c1 })).refused)
  check('擋了這麼多次，一個程式都沒啟動', since(m).length === 0, since(m))
  const p1 = await s.call('dcroom_plan', { action: beginId, args: ['removal', '--confirm'], argv: ['do', 'start'] })
  setSc(beginSc({ 'check 1': ans('todo', '這台有舊裝法。', {}, 1, btn('handover', '交接給外掛', 'do', 'begin', '--side', 'codex', '--handover')) }))
  const r2 = await s.call('dcroom_read')
  check('畫面重讀之後：舊畫面的按鈕不能再用', !!button(r2, 'handover') && !!(await s.call('dcroom_plan', { action: beginId })).refused)
  m = mark()
  const j1 = await waitJob(s, (await s.call('dcroom_do', { code: p1.code, args: ['do', 'begin', '--handover'] })).job)
  did = since(m).filter(q => q.key.startsWith('do '))
  check('確認碼綁的是拿碼當時那一條，之後畫面變了、頁面多送什麼都不算', j1.result.ok === true && did.length === 1 && did[0].rest.join(' ') === 'do begin --side codex', did)
  check('同一個確認碼用第二次：擋', !!(await s.call('dcroom_do', { code: p1.code })).refused)
  setSc(at(1, ans('todo', '測試：設定程式給了怪按鈕。', { also: btn('other-side', '另一邊', 'check', '--step', '1', '--side', 'claude') }, 1, btn('ask-token', '直接問金鑰', 'do', 'token-prompt', '--side', 'codex'))))
  r = await s.call('dcroom_read')
  check('設定程式給了面板不認得的指令（問金鑰、另一邊）：不放上去，卡上說一聲', card(r).buttons.length === 0 && card(r).notes.filter(n => n.includes('不認得')).length === 2, card(r))
  setSc(at(1, ans('todo', '測試：設定程式給了怪按鈕。', { also: btn('finish', '收尾', 'finish', '--side', 'codex') }, 1, btn('pp', '換 Python', 'private-python', '--tag', '3.14.10-abcdef'))))
  check('設定程式自己內部用的指令也不放', card(await s.call('dcroom_read')).buttons.length === 0)

  // ── G. 兩個對話交錯（按鈕、連結、確認碼、工作編號都綁發出它的對話）；開網址 ──
  setSc(at(2, guildTodo))
  const ra = await s.call('dcroom_read', {}, A), rb = await s.call('dcroom_read', {}, B)
  const ida = button(ra, 'link-guild').id, la = card(ra).links[0].id
  check('兩個對話各拿各的代號', ida !== button(rb, 'link-guild').id && la !== card(rb).links[0].id && card(ra).rev !== card(rb).rev)
  m = mark()
  check('B 拿 A 的按鈕：擋', !!(await s.call('dcroom_plan', { action: ida, text: G }, B)).refused)
  check('B 拿 A 的連結：擋', !!(await s.call('dcroom_open_url', { which: la }, B)).refused)
  const pa = await s.call('dcroom_plan', { action: ida, text: G }, A)
  check('B 拿 A 的確認碼：擋', !!pa.code && !!(await s.call('dcroom_do', { code: pa.code }, B)).refused)
  check('頁面自己給網址或別的字：擋', (await Promise.all(['https://evil.example/', 'discord', `${la}x`, ''].map(w => s.call('dcroom_open_url', { which: w })))).every(o => !!o.refused))
  check('以上都沒有啟動任何程式', since(m).length === 0, since(m))
  const opened = await s.call('dcroom_open_url', { which: la })
  const ex = since(m).filter(q => q.kind === 'explorer')
  check('B 讀過之後，A 自己的按鈕和連結照常能用', !!(await s.call('dcroom_plan', { action: ida, text: G })).code && opened.asked === true)
  check('開網址：交給 Windows 的 explorer，只帶那一個網址；有沒有真的開是「沒查到」', opened.url === 'https://discord.com/app' && opened.opened.ok === null && !!opened.opened.why && ex.length === 1 && /\\explorer\.exe$/i.test(ex[0].exe) && ex[0].args.join('|') === 'https://discord.com/app', { opened, ex })
  const INV = 'https://discord.com/oauth2/authorize?client_id=123456789012345678&scope=bot&permissions=8'
  const step5 = url => at(5, ans('todo', '還沒邀請機器人進伺服器。', { invite_url: url, manager_default: false }, 5, btn('check-5', '我授權好了', 'check', '--step', '5', '--side', 'codex')))
  setSc(step5(INV)); r = await s.call('dcroom_read')
  check('邀請連結：固定開頭才放上去；檢查按鈕直接叫 dcroom_check', card(r).links.some(l => l.which === 'invite' && l.url === INV) && button(r, 'check-5').kind === 'check' && JSON.stringify(button(r, 'check-5').call) === '{"tool":"dcroom_check","args":{"step":5}}', card(r))
  const badUrls = []
  for (const u of ['https://discord.com.evil.example/oauth2/authorize?x=1', 'http://discord.com/oauth2/authorize?x=1', `${INV}&x=a b`, `${INV}","evil`]) {
    setSc(step5(u)); r = await s.call('dcroom_read')
    if (card(r).links.some(l => l.which === 'invite') || !card(r).notes.some(n => n.includes('網址樣子不對'))) badUrls.push(u)
  }
  check('邀請連結：開頭不對、不是 https、帶空白或引號的都不放，卡上說一聲', badUrls.length === 0, badUrls)
  // 機器人還不在伺服器裡時，設定程式的原話叫人「回第 2 步重貼伺服器的連結」（plugin_setup.py 的 check_step5）：這一頁回不去，要在這張卡上就能重貼
  const NOT_IN = `機器人還不在這個伺服器裡。打開邀請連結，在 Discord 的頁面上按「授權」（伺服器已經選好了，是 ID ${G} 那個）。機器人會拿到這些權限：看頻道、傳訊息。如果授權頁說找不到伺服器，回第 2 步重貼伺服器的連結。`
  const G2 = '323456789012345678', check5 = btn('check-5', '邀請好了，再檢查', 'check', '--step', '5', '--side', 'codex')
  const notIn = (more = {}) => at(5, ans('todo', NOT_IN, { guild: G, invite_url: INV, in_guild: false, manager_default: false, ...more }, 5, check5), { 'do guild': ans('done', '記下來了。', { guild: G2 }, 2) })
  setSc(notIn()); r = await s.call('dcroom_read')
  check('第 5 步、機器人還不在伺服器裡：卡上有一格可以重貼伺服器連結（要先確認），不用回第 2 步', card(r).step === 5 && card(r).say.includes('回第 2 步重貼') && button(r, 'link-guild')?.kind === 'do' && button(r, 'link-guild').ask.field === 'text' && button(r, 'link-guild').ask.label.includes('重貼伺服器連結') && button(r, 'link-guild').primary === false && button(r, 'check-5').primary === true, card(r))
  m = mark(); x = await act(s, r, 'link-guild', { text: `https://discord.com/channels/${G2}/${CH}` })
  check('第 5 步重貼：說明寫出新的伺服器編號；設定程式只收到編號，接著重新看現況', x.plan.lines[0].includes(G2) && x.job.result.ok === true && since(m).filter(q => q.kind === 'setup').map(q => q.rest.join(' ')).slice(0, 2).join() === `do guild --guild-id=${G2} --side codex,status --side codex --session ${A}` && card(x.job.result).step === 5, { lines: x.plan.lines, sent: since(m).map(q => q.rest) })
  setSc(notIn({ in_guild: true, missing: ['傳訊息'] })); r = await s.call('dcroom_read')
  check('第 5 步、機器人已經在伺服器裡（只是少權限）：不放重貼的那一格', card(r).step === 5 && !button(r, 'link-guild'), card(r).buttons)

  // ── H. 這台兼不兼跑常駐小程式 ──
  setSc(step5(INV)); m = mark(); r = await s.call('dcroom_check', { step: 5, withManager: true })
  check('兼跑：選了就帶 --with-manager，卡上寫「是」、開關按鈕帶好相反的值', since(m).at(-1).rest.join(' ') === 'check --step 5 --side codex --with-manager' && card(r).rows.some(([l, v]) => l.includes('兼跑') && v === '是') && button(r, 'manager-toggle').call.args.withManager === false, card(r))
  await s.call('dcroom_check', { step: 5 })
  check('兼跑：沒再說就照上次選的', since(m).at(-1).rest.includes('--with-manager'))
  await s.call('dcroom_check', { step: 5 }, B)
  check('兼跑：另一個對話不受影響', !since(m).at(-1).rest.includes('--with-manager'))
  await s.call('dcroom_check', { step: 2 })
  check('兼跑：無關的步驟不帶', !since(m).find(q => q.key === 'check 2').rest.includes('--with-manager'))
  await s.call('dcroom_check', { step: 5, withManager: false })
  check('兼跑：改回不兼跑', !since(m).at(-1).rest.includes('--with-manager'))

  // ── I. 第 3 步（面板自己的）和金鑰視窗 ──
  // 第 4 步還沒東西時設定程式說的原話（plugin_setup.py 的 check_step4）：它叫人按「打開金鑰視窗」
  const TOKEN_TODO = '到 Developer Portal 的 Bot 頁按 Reset Token、Copy，再按「打開金鑰視窗」，在跳出來的小視窗貼上（只會顯示 *）。金鑰不會經過這個對話。'
  setSc(at(4, ans('todo', TOKEN_TODO, {}, 4, btn('token-window', '打開金鑰視窗', 'do', 'token-window', '--side', 'codex')), {
    'do token-window': ans('waiting', '金鑰視窗開了，貼好會自己繼續。', { window_open: true }, 4, btn('token-recheck', '我貼好了', 'check', '--step', '4', '--side', 'codex')) }))
  r = await s.call('dcroom_read')
  check('第 3 步：先顯示「建機器人」和三項設定，按鈕是「建好了」，還看不到金鑰視窗', card(r).step === 3 && button(r, 'bot-made')?.call.args.step === 3 && card(r).links.some(l => l.which === 'portal') && card(r).rows.length === 3 && !button(r, 'token-window'), card(r))
  check('第 3 步：「面板說」和「要做的事」叫人按的都是這張卡上有的（開開發者網站、建好了），不是設定程式那一句裡的「打開金鑰視窗」', !card(r).say.includes('打開金鑰視窗') && card(r).say.includes('「建好了」') && !card(r).todo.includes('打開金鑰視窗') && card(r).todo.includes('「開開發者網站」') && card(r).links.some(l => l.label === '開開發者網站'), card(r))
  r = await s.call('dcroom_check', { step: 3 })
  check('按「建好了」：到第 4 步，這時候才是設定程式那一句', card(r).step === 4 && button(r, 'token-window')?.kind === 'do' && card(r).say === TOKEN_TODO, card(r))
  m = mark(); x = await act(s, r, 'token-window'); did = since(m).filter(q => q.key.startsWith('do '))
  check('金鑰：面板只叫設定程式開視窗；說明寫明金鑰不經過這一頁', x.plan.lines.some(l => l.includes('不經過這一頁')) && did.map(q => q.rest.join(' ')).join() === 'do token-window --side codex', did)
  check('金鑰視窗開著：卡在「等一下」，交代頁面自己再查', x.job.result.ok === true && card(x.job.result).state === 'waiting' && card(x.job.result).poll?.tool === 'dcroom_check' && card(x.job.result).poll.args.step === 4 && card(x.job.result).poll.everyMs === 5000, card(x.job.result))

  // ── J. 回答掉了：絕不重跑那一條，改查現況；三種結果分開 ──
  setSc(beginSc({ 'do begin': { silent: true, exit: 3, stderr: 'Traceback (most recent call last):\n  boom-begin' } }))
  r = await s.call('dcroom_read'); m = mark(); x = await act(s, r, 'begin'); rec = since(m)
  check('動作的回答掉了：結果是「不知道」；那一條只跑一次，接著查現況', x.job.result.ok === null && rec.filter(q => q.key === 'do begin').length === 1 && rec.at(-1).key === 'status' && x.job.result.say.includes('沒有再跑一次') && card(x.job.result).state === 'stuck', { result: x.job.result, keys: rec.map(q => q.key) })
  check('動作的回答掉了：原始原因進紀錄檔和結果，卡上請使用者把 $dcroom-setup 貼給 Codex', logText().includes('boom-begin') && x.job.result.raw.includes('boom-begin') && card(x.job.result).notes.some(n => n.includes('$dcroom-setup')))
  setSc(at(1, { raw: 'this is not JSON at all' })); m = mark(); r = await s.call('dcroom_check', { step: 1 })
  check('檢查的回答看不懂：不重跑，卡住並說明', since(m).filter(q => q.key === 'check 1').length === 1 && card(r).state === 'stuck' && card(r).say.includes('沒有好好回答'), card(r))
  setSc({ answers: {} }); r = await s.call('dcroom_read')
  check('連現況都問不到：卡住並帶原因，不當成沒事；程式的原始訊息另外放，不混進主要那一句', card(r).state === 'stuck' && card(r).raw.includes('no answer for') && !card(r).say.includes('no answer for') && !/[A-Za-z]{4,}/.test(card(r).say) && r.env.python.ok === true, card(r))
  setSc(at(6, ans('todo', '還沒有頻道。', {}, 6, btn('channel', '建 #ai-room 頻道', 'do', 'channel', '--side', 'codex')), { 'do channel': ans('stuck', '機器人沒有「管理頻道」的權限，建不了。', {}, 6) }))
  r = await s.call('dcroom_read'); x = await act(s, r, 'channel')
  check('設定程式說沒做成：結果是「沒有」，它的話照樣顯示', x.job.result.ok === false && x.job.result.say.includes('管理頻道') && card(x.job.result).state === 'stuck' && card(x.job.result).stateWord === '卡住了', x.job.result)
  check('第 6 步：另外可以貼自己建的頻道', button(x.job.result, 'use-channel')?.ask.field === 'text' && (await s.call('dcroom_plan', { action: button(x.job.result, 'use-channel').id, text: `https://discord.com/channels/${G}/${CH}` })).lines[0].includes(CH))

  // ── K. 掛勾和專案資料夾：兩個三態分開；拿不到專案就是「沒查到」，不拿家目錄代填 ──
  // 掛勾的回答照真的設定程式的樣子：一個總結的字、啟用和信任分開各一份、它看的是哪個資料夾（沒給專案資料夾時看的是家目錄，given 是 false）
  const HOOKS = (stop = 'trusted', given = true) => {
    const each = f => Object.fromEntries(['PostToolUse', 'Stop', 'Interrupt'].map(e => [e, f(e === 'Stop' ? stop : 'trusted')]))
    return { codex_hooks: each(v => v), codex_hooks_enabled: each(v => (v === 'disabled' ? 'no' : 'yes')), codex_hooks_trust: each(v => (v === 'disabled' ? 'trusted' : v)), codex_hooks_project: { path: given ? proj : home, given, found: true, why: '' } }
  }
  const OLD_HOOKS = (stop = 'trusted') => ({ codex_hooks: { PostToolUse: 'trusted', Stop: stop, Interrupt: 'trusted' } }) // 舊一點的設定程式：每個掛勾只回一個字
  const sb = uri => ({ 'codex/sandbox-state': { sandboxCwd: uri } }), projUri = pathToFileURL(proj).href
  check('測試用的專案網址真的有編碼（空白、中文、#）', projUri.includes('%20') && projUri.includes('%23') && /%E[0-9A-F]%/.test(projUri), projUri)
  setSc(at(2, guildTodo, {}, HOOKS())); m = mark(); r = await s.call('dcroom_read', {}, A, sb(projUri))
  let st = since(m).find(q => q.key === 'status')
  check('專案資料夾：解回本機路徑，用 --project-dir 交給設定程式；工作資料夾仍是家目錄', st.rest.join('|') === ['status', '--side', 'codex', '--session', A, '--project-dir', proj].join('|') && same(st.cwd, home) && r.hooks.project.ok === true && r.hooks.project.dir === proj, { rest: st.rest, hooks: r.hooks })
  check('掛勾都信任、這個專案有啟用：兩個都是「是」，三個事件都列出來', r.hooks.trusted.ok === true && r.hooks.enabled.ok === true && r.hooks.events.length === 3 && r.hooks.events.every(e => e.word === '已信任') && r.hooks.note.includes('重新信任'), r.hooks)
  setSc(at(2, guildTodo, {}, HOOKS('untrusted'))); r = await s.call('dcroom_read', {}, A, sb(projUri))
  check('有掛勾還沒信任：「已信任」是「不是」，「這個專案有啟用」仍是「是」', r.hooks.trusted.ok === false && r.hooks.enabled.ok === true, r.hooks)
  setSc(at(2, guildTodo, {}, HOOKS('disabled'))); r = await s.call('dcroom_read', {}, A, sb(projUri))
  check('有掛勾停用：「這個專案有啟用」是「不是」；「已信任」是另一回事，照它自己的（是）', r.hooks.enabled.ok === false && r.hooks.trusted.ok === true, r.hooks)
  setSc(at(2, guildTodo, {}, OLD_HOOKS('disabled'))); r = await s.call('dcroom_read', {}, A, sb(projUri))
  check('舊一點的設定程式（每個掛勾只回一個字）、有掛勾停用：「這個專案有啟用」是「不是」，「已信任」從那個字看不出來，是「沒查到」', r.hooks.enabled.ok === false && r.hooks.trusted.ok === null && !!r.hooks.trusted.why, r.hooks)
  setSc(at(2, guildTodo, {}, HOOKS('trusted', false))); m = mark(); r = await s.call('dcroom_read')
  check('Codex 沒給專案資料夾：不帶 --project-dir，「這個專案有啟用」是「沒查到：本專案未確認」，不列事件', !since(m).some(q => q.args.includes('--project-dir')) && r.hooks.project.ok === null && r.hooks.enabled.ok === null && r.hooks.enabled.why.startsWith('本專案未確認') && r.hooks.events.length === 0 && r.hooks.trusted.ok === true, r.hooks)
  const apart = (found = true) => ({ codex_hooks: { PostToolUse: 'trusted', Stop: 'disabled', Interrupt: 'trusted' }, codex_hooks_enabled: { PostToolUse: 'yes', Stop: 'no', Interrupt: 'yes' },
    codex_hooks_trust: { PostToolUse: 'trusted', Stop: 'trusted', Interrupt: 'trusted' }, codex_hooks_project: { path: proj, given: true, found, why: found ? '' : 'not a folder' } })
  setSc(at(2, guildTodo, {}, apart())); r = await s.call('dcroom_read', {}, A, sb(projUri))
  check('設定程式把兩件事分開回：停用的掛勾照樣看得到「已信任」是「是」，「這個專案有啟用」是「不是」', r.hooks.trusted.ok === true && r.hooks.enabled.ok === false && r.hooks.events.find(e => e.name === 'Stop').word === '停用中', r.hooks)
  setSc(at(2, guildTodo, {}, apart(false))); r = await s.call('dcroom_read', {}, A, sb(projUri))
  check('設定程式說看不了這個專案資料夾：「這個專案有啟用」是「沒查到」，信任照樣回', r.hooks.enabled.ok === null && r.hooks.enabled.why.startsWith('本專案未確認') && r.hooks.events.length === 0 && r.hooks.trusted.ok === true, r.hooks)
  const aFile = join(proj, 'a file.txt'); writeFileSync(aFile, 'x')
  const odd = []
  for (const [uri, want] of [[pathToFileURL(join(work, 'not there')).href, false], [pathToFileURL(aFile).href, false], ['https://example.com/x', null], ['file://server/share/x', null], ['not a url', null], [proj, null], [42, null]]) {
    m = mark(); r = await s.call('dcroom_read', {}, A, sb(uri))
    if (!(r.hooks.project.ok === want && !!r.hooks.project.why && r.hooks.project.dir === null && r.hooks.enabled.ok === null && !since(m).some(q => q.args.includes('--project-dir')))) odd.push([uri, r.hooks.project])
  }
  check('專案資料夾不在了、是檔案、不是本機路徑、看不懂：都不帶 --project-dir，也不換成家目錄', odd.length === 0, odd)
  setSc({ answers: { 'room-status': ans('done', 'DC 平台在跑。', { rows: [['收件程式', '在跑']], ...HOOKS('untrusted') }) } })
  m = mark(); r = await s.call('dcroom_read', { view: 'status' }, A, sb(projUri))
  check('看狀態：room-status 也帶 --project-dir，兩個三態照樣分開', since(m).find(q => q.key === 'room-status').rest.join('|') === ['room-status', '--side', 'codex', '--project-dir', proj].join('|') && r.screen.slot === 'status' && card(r).rows[0][0] === '收件程式' && r.hooks.trusted.ok === false && r.hooks.enabled.ok === true, r)
  setSc({ answers: { 'room-status': ans('done', 'DC 平台在跑。', { rows: [['收件程式', '在跑'], ['Codex 掛勾 Stop', '停用中']], ...HOOKS('disabled', false) }) } })
  r = await s.call('dcroom_read', { view: 'status' })
  check('看狀態、沒有專案資料夾：設定程式看的是家目錄，那幾列不顯示，換成一列「本專案未確認」', !card(r).rows.some(([, v]) => v === '停用中') && card(r).rows.some(([l, v]) => l.startsWith('Codex 掛勾') && v.startsWith('本專案未確認')) && r.hooks.enabled.ok === null && r.hooks.events.length === 0, card(r).rows)
  setSc({ noProjectDir: true, ...at(2, guildTodo, {}, OLD_HOOKS()) }); m = mark(); r = await s.call('dcroom_read', {}, A, sb(projUri))
  const sts = since(m).filter(q => q.key === 'status')
  check('設定程式還不認得 --project-dir：改問不帶的，專案標成「沒查到」，其他照常', sts.length === 2 && sts[0].rest.includes('--project-dir') && !sts[1].rest.includes('--project-dir') && r.hooks.project.ok === null && r.hooks.enabled.ok === null && card(r).step === 2, r.hooks)

  // 掛勾要等第 1 步做完才查得到。做完那一件事的結果、之後每一次「查一步」，都帶著那時候查到的掛勾：頁面最上面那一格才會跟著換，不用等人按「重新檢查」
  const H1 = T(29)
  setSc({ answers: { status: [status(1, [C(1), C(2)]), status(2, [C(2)], HOOKS('untrusted'))], 'check 1': beginAns, 'do begin': ans('done', '放好了。', {}, 1), 'check 2': guildTodo } })
  r = await s.call('dcroom_read', {}, H1, sb(projUri)); x = await act(s, r, 'begin', {}, H1, sb(projUri))
  check('第 1 步做完的結果帶著掛勾：不再是「要等第 1 步做完」，是這時候查到的（有掛勾還沒信任）', typeof r.hooks.later === 'string' && card(x.job.result).step === 2 && x.job.result.hooks?.later === null && x.job.result.hooks.trusted.ok === false && x.job.result.hooks.enabled.ok === true && x.job.result.hooks.events.length === 3, x.job.result.hooks)
  r = await s.call('dcroom_check', { step: 2 }, H1, sb(projUri))
  check('「查一步」的回答也帶著掛勾', r.hooks?.trusted.ok === false && r.hooks.later === null && card(r).step === 2, r.hooks)
  check('沒有對話代號的「查一步」：沒有問過現況，掛勾是 null（頁面留著原本那一份，不拿「沒回報」蓋掉）', (await s.call('dcroom_check', { step: 2 }, null)).hooks === null)

  // ── L. 登記並啟動：什麼時候收回登記 ──
  const c7 = { registered: ans('done', '這個對話登記好了。', { label: 'Codex-測試' }, 7), unregistered: ans('todo', '這個對話還沒登記進討論室。', {}, 7, btn('join-room', '登記這個對話', 'check', '--step', '7', '--side', 'codex', '--session', '$SESSION')) }
  const startBtn = (label = '啟動收件程式') => btn('start', label, 'do', 'start', '--side', 'codex')
  const c8 = (more = {}) => ans('todo', '按「啟動收件程式」。', { can_manager: true, manager_default: true, collector_running: false, collecting: false, shortcut: false, ...more }, 8, startBtn())
  // 啟動的回答照真的設定程式的樣子（plugin_setup.py 的 start_facts）：what 是 program 或 helper、帶 side 和 up；started_say 是它照現況寫的那一句
  const SAY = 'Codex 的收件程式這次是在 Codex 裡直接啟動的：Codex 關掉時它會跟著停。排程現在沒有開著，停了不會在幾分鐘內自己回來；下次登入 Windows 時會自己啟動。'
  const tried = (by, result, more = {}) => ({ what: 'program', side: 'codex', by, result, why: '', pid: null, ...more })
  const TRIED = [tried('task', 'no', { why: 'the task is disabled', up: 'no' }), tried('shell', 'unknown', { why: 'started as process 4100; its lock is not held yet', pid: 4100, up: 'no' }), tried('direct', 'yes', { pid: 4242, up: 'yes' })]
  const started = (more = {}) => ans('done', '收件程式啟動了。', { started_by: 'direct', comes_back: { task: 'no', shortcut: 'yes' }, ...more, start_tried: TRIED }, 8)
  const ROUTE = '收件程式這次的啟動方式（不代表已經起來）', TRY = by => `啟動時試過（收件程式）：${by}`
  const watching = ans('waiting', '收件程式剛啟動，等它準備好。', { collector_running: false, collecting: false, shortcut: true, watch: 'started' }, 8)
  // 啟動後又停了、這次沒有啟動、第一次還沒啟動：都是真的設定程式的原話（plugin_setup.py 的 check_step8、_do_start）
  const stopped = ans('stuck', `收件程式沒有在跑（啟動後又停了）。按「再啟動一次」；一直不行，看看 ${LOG} 最後幾行。`, { collector_running: false, collecting: false, shortcut: true }, 8, startBtn('再啟動一次'))
  const busy = ans('waiting', '收件程式這次沒有啟動：正在安裝、搬移或啟動（helper-move.lock）。等一下再按「再啟動一次」。', { can_manager: true, manager_default: true, collector_running: false, collecting: false, shortcut: true }, 8, startBtn('再啟動一次'))
  const c8real = ans('todo', '按「啟動收件程式」：會在「啟動」資料夾放一個捷徑（登入 Windows 時自動收件），並在 Windows 的「工作排程器」加一個每 5 分鐘檢查一次的排程（程式停了就叫它起來；移除外掛時一起拿掉），現在也先啟動一次。要不要讓這台兼跑常駐小程式（斜線指令、名牌身分組），在面板上選。', { can_manager: true, manager_default: true, collector_running: false, collecting: false, shortcut: false }, 8, startBtn())
  const noStart = ans('stuck', '啟動不了：收件程式要用的 Python 壞了。', {}, 8)
  // 跟真的設定程式一樣：第 7 步檢查回過「好了」之後，進度檔記著登記過，status 就站在第 8 步；名冊上沒有這個對話時，第 8 步只說「先做第 7 步」，不給按鈕
  const first7 = ans('todo', '先做第 7 步：把這個對話登記進討論室。', { can_manager: true, manager_default: true, collector_running: false, collecting: false, shortcut: false }, 8)
  const byReg = v => (v && !Array.isArray(v) && ('registered' in v || 'unregistered' in v) ? v : { registered: v, unregistered: first7 })
  const joinSc = (more = {}, top = {}) => {
    const answers = { status: { fresh: status(7, [C(7, '--session', '$SESSION'), C(8)]), progressed: status(8, [C(8)]) }, 'check 7': c7, 'check 8': c8(), 'do start': started({ started_say: SAY }), 'check 8 watch': watching, ...more }
    return { ...top, answers: { ...answers, 'check 8': byReg(answers['check 8']) } }
  }
  const joinRun = async (t, sc, extra = { label: 'Codex-測試' }) => {
    setSc(sc)
    const r0 = await s.call('dcroom_read', {}, t), m0 = mark(), x0 = await act(s, r0, 'join-and-start', extra, t), rec0 = since(m0)
    return { r0, x: x0, res: x0.job.result, rec: rec0, keys: rec0.filter(q => q.kind !== 'probe').map(q => q.key) }
  }
  const waitingTurn = ans('waiting', '等 @Codex-測試 這個對話這一輪結束，再送叫醒測試。', { collector_running: true, collecting: true, shortcut: true, wake_sent: false }, 8)
  let J = T(11), j = await joinRun(J, joinSc({ 'check 8': [c8(), waitingTurn] }))
  check('第 7 步：按鈕是「登記並啟動」，可以填名牌，要先確認；兼跑寫明還沒選', button(j.r0, 'join-and-start')?.kind === 'do' && button(j.r0, 'join-and-start').ask.field === 'label' && button(j.r0, 'join-and-start').ask.required === false && card(j.r0).rows.some(([l, v]) => l.includes('兼跑') && v.includes('還沒選')), card(j.r0))
  check('第 7 步、兼跑還沒選：給兩顆明講的「兼跑」「不兼跑」，不放「改成…」的開關', button(j.r0, 'manager-on')?.label === '兼跑' && button(j.r0, 'manager-on').call.args.withManager === true && button(j.r0, 'manager-off')?.label === '不兼跑' && button(j.r0, 'manager-off').call.args.withManager === false && button(j.r0, 'manager-off').call.args.step === 7 && !button(j.r0, 'manager-toggle'), card(j.r0).buttons)
  check('第 7 步：「面板說」叫人按的是這一頁真的有的按鈕（登記並啟動），不是設定程式原話裡的「登記這個對話」', card(j.r0).say.includes('「登記並啟動」') && !card(j.r0).say.includes('登記這個對話') && card(j.r0).todo.includes('「登記並啟動」'), card(j.r0))
  check('沒選過兼不兼跑：進度裡寫出這台上次的設定是哪一個', j.x.job.lines.some(l => l.includes('上次的設定') && l.includes('兼跑') && !l.includes('不兼跑')), j.x.job.lines)
  check('登記並啟動：說明寫了名牌、什麼情況會收回登記、兼跑沒選過照上次', j.x.plan.lines[0].includes('@Codex-測試') && j.x.plan.lines.some(l => l.includes('收回')) && j.x.plan.lines.some(l => l.includes('沒選過')), j.x.plan.lines)
  check('登記並啟動：順序是 登記 → 確認名冊 → 看這台的設定 → 啟動 → 背景檢查', j.keys.join() === 'join-room,check 7,check 8,do start,check 8 watch', j.keys)
  const cli = j.rec.find(q => q.kind === 'cli')
  check('登記：用討論室的 Python 跑共用資料夾裡的 ai_room_codex.py（-I -B：不從工作資料夾找模組），只有它帶 CODEX_THREAD_ID', cli.flags.join() === '-I,-B' && same(cli.args[2], join(room, 'ai_room_codex.py')) && cli.rest.join(' ') === 'join-room --label=Codex-測試' && cli.env.CODEX_THREAD_ID === J && same(cli.cwd, home) && j.rec.filter(q => q.kind !== 'cli').every(q => q.env.CODEX_THREAD_ID === null), cli)
  check('沒選過兼不兼跑：照設定程式說的上次設定（這裡是兼跑）', j.rec.find(q => q.key === 'do start').rest.join(' ') === 'do start --side codex --with-manager' && j.rec.find(q => q.key === 'check 8 watch').rest.join(' ') === 'check --step 8 --side codex --watch')
  check('成功：登記留著、沒有收回；卡在等叫醒測試、請使用者在對話送一句話', j.res.ok === true && j.res.rollback === null && regHas(J) === true && card(j.res).step === 8 && card(j.res).state === 'waiting' && card(j.res).poll?.args.step === 8 && !button(j.res, 'leave-room') && card(j.res).notes.some(n => n.includes('送一句話')) && card(j.res).notes.some(n => n.includes('停止鍵')), j.res)
  check('直接在 Codex 底下啟動：用設定程式照現況寫的話，面板自己不另外保證它會回來；試過的方式一步一列，「這次的啟動方式」另外一列', card(j.res).notes.includes(SAY) && card(j.res).notes.filter(n => n !== SAY).every(n => !n.includes('幾分鐘內') && !n.includes('自己回來')) && rowOf(card(j.res), TRY('工作排程器')) === '這一步沒有帶起來' && rowOf(card(j.res), TRY('在 Codex 底下直接啟動')) === '這一步帶起來了' && rowOf(card(j.res), ROUTE).includes('Codex'), card(j.res))
  check('一步的結果是「不知道」（送出了、那時候還沒看到起來）：寫成還沒看到、不算失敗，不寫成沒起來', /還沒看到/.test(rowOf(card(j.res), TRY('「啟動」資料夾的捷徑'))) && rowOf(card(j.res), TRY('「啟動」資料夾的捷徑')).includes('不算失敗') && !/沒有帶起來|失敗了|沒起來/.test(rowOf(card(j.res), TRY('「啟動」資料夾的捷徑')).replace('不算失敗', '')), rowOf(card(j.res), TRY('「啟動」資料夾的捷徑')))
  // 啟動的回答才有「是誰帶起來的」；之後每一次檢查（含 5 秒後第一次自動檢查）都沒有：那兩列和提醒要留在卡上
  r = await s.call('dcroom_check', { step: 8 }, J)
  check('第一次自動檢查之後：「直接啟動」的提醒和那幾列還在', card(r).step === 8 && card(r).notes.includes(SAY) && rowOf(card(r), ROUTE).includes('Codex') && rowOf(card(r), TRY('在 Codex 底下直接啟動')) === '這一步帶起來了', card(r))
  r = await s.call('dcroom_read', {}, J)
  check('按「重新檢查」之後也還在；別的對話的卡上沒有', card(r).notes.includes(SAY) && !card(await s.call('dcroom_check', { step: 8 }, T(31))).notes.includes(SAY), card(r))

  J = T(12); j = await joinRun(J, joinSc({ 'do start': noStart, 'check 8': [c8(), stopped] }))
  check('啟動沒成功、收件程式確定沒在跑：只收回這一次新加的登記；設定程式這時站在第 8 步、只說「先做第 7 步」，面板改問第 7 步，卡上有「登記並啟動」可以再按', j.res.ok === false && j.res.say.includes('啟動不了') && j.res.rollback.done === true && regHas(J) === false && j.keys.join() === 'join-room,check 7,check 8,do start,check 8,leave-room,status,check 8,check 7' && j.rec.find(q => q.key === 'leave-room').env.CODEX_THREAD_ID === J && card(j.res).step === 7 && !!button(j.res, 'join-and-start') && !button(j.res, 'leave-room'), { res: j.res, keys: j.keys })
  r = await s.call('dcroom_read', {}, J)
  check('收回登記之後按「重新檢查」：還是第 7 步那張有「登記並啟動」的卡，不是沒有按鈕的第 8 步', card(r).step === 7 && !!button(r, 'join-and-start'), card(r))
  r = await s.call('dcroom_check', { step: 8 }, J)
  check('收回登記之後卡片自己查第 8 步：一樣帶回第 7 步', card(r).step === 7 && !!button(r, 'join-and-start'), card(r))

  // 結果那一句叫人按的按鈕，要是做完後那張卡上真的有的。設定程式的原話叫人按「再啟動一次」；登記收回後卡回到第 7 步，那裡的是「登記並啟動」
  const onCard = res => [...res.say.matchAll(/按「([^」]+)」/g)].map(q => q[1]).filter(l => !card(res).buttons.some(b => b.label === l))
  J = T(22); j = await joinRun(J, joinSc({ 'check 8 watch': stopped }))
  check('啟動後又停了、登記收回（卡回到第 7 步）：結果那一句不叫人按卡上沒有的「再啟動一次」，改成卡上的「登記並啟動」；紀錄檔在哪照樣說', j.res.ok === false && j.res.rollback.done === true && card(j.res).step === 7 && !!button(j.res, 'join-and-start') && onCard(j.res).length === 0 && j.res.say.includes('「登記並啟動」') && !j.res.say.includes('再啟動一次') && j.res.say.includes('啟動後又停了') && j.res.say.includes(LOG), { say: j.res.say, off: onCard(j.res), buttons: card(j.res).buttons.map(b => b.label) })

  // 「啟動」回「等一下」又給了啟動的按鈕：這一次什麼都沒啟動（別的安裝、搬移或啟動佔著）。不能當成「正在起來」去等
  J = T(23); let n0 = logText().length; j = await joinRun(J, joinSc({ 'do start': busy, 'check 8': c8real }))
  check('登記並啟動、這次沒有啟動（別的動作佔著）：不去等它起來（沒有背景檢查），只看一次現況；算沒做成，這次新加的登記收回，卡回到第 7 步', j.res.ok === false && j.keys.join() === 'join-room,check 7,check 8,do start,check 8,leave-room,status,check 8,check 7' && !j.keys.includes('check 8 watch') && j.res.rollback.done === true && regHas(J) === false && card(j.res).step === 7 && !!button(j.res, 'join-and-start'), { res: j.res, keys: j.keys })
  check('這次沒有啟動：原因（哪一個鎖佔著）留在結果那一句、結果的「詳細」和紀錄檔；那一句叫人按的是卡上的「登記並啟動」', j.res.say.includes('helper-move.lock') && j.res.say.includes('「登記並啟動」') && onCard(j.res).length === 0 && j.res.raw.includes('helper-move.lock') && /panel did \{[^\n]*helper-move\.lock/.test(logText().slice(n0)), { say: j.res.say, raw: j.res.raw, log: logText().slice(n0).split('\n').filter(l => l.includes(' did ')) })
  for (const [t, now, label, state] of [[T(24), stopped, '再啟動一次', 'stuck'], [T(25), c8real, '啟動收件程式', 'todo']]) {
    writeFileSync(registry, JSON.stringify({ sessions: [{ side: 'codex', session: t, label: 'x' }] }))
    setSc({ answers: { status: status(8, [C(8)]), 'check 8': now, 'do start': busy, 'check 8 watch': watching } })
    r = await s.call('dcroom_read', {}, t); m = mark(); n0 = logText().length; x = await act(s, r, 'start', {}, t)
    check(`只按「${label}」、這次沒有啟動：不等它起來，卡照現況畫（不是「等一下」那張：不自動檢查、不叫人去對話送話）；算沒做成，原因留著，那一句叫人按的是卡上的「${label}」`, x.job.result.ok === false && since(m).filter(q => q.kind === 'setup').map(q => q.key).join() === 'do start,check 8' && card(x.job.result).state === state && card(x.job.result).poll === null && !card(x.job.result).notes.some(n => n.includes('送一句話')) && x.job.result.say.includes('helper-move.lock') && x.job.result.say.includes(`「${label}」`) && onCard(x.job.result).length === 0 && button(x.job.result, 'start')?.label === label && x.job.result.raw.includes('helper-move.lock') && /panel did \{[^\n]*helper-move\.lock/.test(logText().slice(n0)), { result: x.job.result, keys: since(m).map(q => q.key) })
  }

  J = T(13); writeFileSync(registry, JSON.stringify({ sessions: [{ side: 'codex', session: J, label: '舊名牌', joined: 'before' }] }))
  j = await joinRun(J, joinSc({ 'check 7': [c7.unregistered, c7], 'do start': noStart, 'check 8': [c8(), stopped] }))
  check('這個對話本來就登記著：失敗也絕不收回', j.res.ok === false && j.res.rollback.done === false && j.res.rollback.why.includes('本來就登記著') && regHas(J) === true && !j.keys.includes('leave-room'), { res: j.res, keys: j.keys })
  check('登記留著而收件程式沒起來：卡上提醒停止鍵，並給「退出登記」讓使用者自己決定', button(j.res, 'leave-room')?.kind === 'do' && card(j.res).notes.some(n => n.includes('停止鍵')) && !card(j.res).notes.some(n => n.includes('送一句話')), card(j.res))
  // 「退出登記」和提醒看的是現況，不是「剛剛那一次工作」：重新檢查、再啟動一次失敗之後都還在
  r = await s.call('dcroom_read', {}, J)
  check('登記留著而收件程式沒在跑：按「重新檢查」之後，「退出登記」和停止鍵的提醒還在', button(r, 'leave-room')?.kind === 'do' && card(r).notes.some(n => n.includes('停止鍵')) && !card(r).notes.some(n => n.includes('送一句話')) && !!(await s.call('dcroom_plan', { action: button(j.res, 'leave-room').id }, J)).refused, card(r))
  x = await act(s, r, 'start', {}, J)
  check('有「退出登記」的卡按「再啟動一次」又失敗：新的卡上還是有', x.job.result.ok === false && button(x.job.result, 'leave-room')?.kind === 'do' && card(x.job.result).notes.some(n => n.includes('停止鍵')), x.job.result)
  check('收件程式沒在跑的第 8 步：「要做的事」不叫人去對話送一句話', !card(x.job.result).todo.includes('送一句話') && !card(r).todo.includes('送一句話'), [card(r).todo, card(x.job.result).todo])
  m = mark(); x = await act(s, x.job.result, 'leave-room', {}, J)
  check('退出登記：確認後才做，做完名冊上沒有這個對話', x.plan.lines.some(l => l.includes('退出')) && x.job.result.ok === true && regHas(J) === false && since(m).some(q => q.key === 'leave-room' && q.env.CODEX_THREAD_ID === J), x.job.result)
  check('退出登記之後：卡回到第 7 步，有「登記並啟動」可以再登記；沒有「退出登記」', card(x.job.result).step === 7 && !!button(x.job.result, 'join-and-start') && !button(x.job.result, 'leave-room'), card(x.job.result))

  J = T(14); j = await joinRun(J, joinSc({ 'do start': { a: noStart, fx: { note: '別的對話剛改了這一筆', session: J } }, 'check 8': [c8(), stopped] }))
  check('這次新加的登記之後被別人更新過：不收回', j.res.ok === false && j.res.rollback.done === false && j.res.rollback.why.includes('更新過') && regHas(J) === true && !j.keys.includes('leave-room'), { res: j.res.rollback, keys: j.keys })

  J = T(15); j = await joinRun(J, joinSc({ 'do start': { silent: true, exit: 1, stderr: 'boom-start' }, 'check 8': [c8(), { silent: true, exit: 1, stderr: 'boom-8' }] }))
  check('啟動的回答掉了、現況也查不到：結果是「不知道」；先查現況、啟動不重跑、不自動收回，給「退出登記」', j.res.ok === null && j.keys.filter(k => k === 'do start').length === 1 && j.keys[j.keys.indexOf('do start') + 1] === 'status' && !j.keys.includes('leave-room') && regHas(J) === true && j.res.rollback.done === false && j.res.rollback.why.includes('結果不明') && !!button(j.res, 'leave-room'), { res: j.res, keys: j.keys })

  J = T(16); j = await joinRun(J, joinSc({ 'do start': { silent: true, exit: 1 }, 'check 8': [c8(), watching] }))
  check('啟動的回答掉了、但查得到收件程式正在起來：算成功，啟動沒有跑第二次', j.res.ok === true && j.res.rollback === null && j.keys.filter(k => k === 'do start').length === 1 && !j.keys.includes('leave-room') && regHas(J) === true, { res: j.res, keys: j.keys })

  J = T(17); writeFileSync(registry, '{ broken')
  j = await joinRun(J, joinSc({ 'do start': noStart, 'check 8': [c8(), stopped] }))
  check('登記之前名冊讀不到：看不出是不是這次新加的，不收回（寫明「沒查到」）', j.res.rollback.done === null && !!j.res.rollback.why && !j.keys.includes('leave-room'), { res: j.res.rollback, keys: j.keys })

  J = T(18); j = await joinRun(J, joinSc({}, { join: { exit: 1, stderr: 'RuntimeError: Discord 回 403，機器人不能在頻道發言' } }))
  check('登記本身失敗、名冊卻已經多了一筆：收回那一筆，後面都不做', j.res.ok === false && j.res.say.includes('403') && j.res.rollback.done === true && regHas(J) === false && j.keys.join() === 'join-room,leave-room,status,check 7', { res: j.res, keys: j.keys })

  J = T(19); setSc(joinSc()); r = await s.call('dcroom_read', {}, J)
  const jb = button(r, 'join-and-start').id
  check('名牌不合規：擋；不填可以', !!(await s.call('dcroom_plan', { action: jb, label: 'a b' }, J)).refused && !!(await s.call('dcroom_plan', { action: jb, label: '全部' }, J)).refused && !!(await s.call('dcroom_plan', { action: jb }, J)).code)

  J = T(20); writeFileSync(registry, JSON.stringify({ sessions: [{ side: 'codex', session: J, label: 'x' }] }))
  const startSc = more => ({ answers: { status: status(8, [C(8)]), 'check 8': c8(more), 'do start': started(), 'check 8 watch': watching } })
  setSc(startSc({})); r = await s.call('dcroom_read', {}, J); m = mark(); x = await act(s, r, 'start', {}, J)
  check('已經登記、只按「啟動收件程式」：兼跑照卡上寫的預設', card(r).rows.some(([l, v]) => l.includes('兼跑') && v === '是') && x.plan.lines.some(l => l.includes('兼跑') && l.includes('：是')) && since(m).filter(q => q.kind === 'setup').map(q => q.rest.join(' ')).join() === 'do start --side codex --with-manager,check --step 8 --side codex --watch', { lines: x.plan.lines, rec: since(m).map(q => q.rest) })
  check('還沒啟動的第 8 步：「要做的事」是選兼不兼跑、按啟動按鈕；登記著而收件程式沒在跑，所以也有「退出登記」', card(r).todo.includes('啟動按鈕') && card(r).todo.includes('兼跑') && !card(r).todo.includes('送一句話') && !card(r).notes.some(n => n.includes('送一句話')) && !!button(r, 'leave-room'), card(r))
  check('設定程式沒寫那一句、只給了「停了之後」查到的事實：面板不替它保證，請人看那幾列（都是現在查到的）', card(x.job.result).notes.some(n => n.includes('不是保證') && n.includes('停了之後')) && !card(x.job.result).notes.some(n => n.includes('幾分鐘內') || n.includes('會自己啟動')), card(x.job.result).notes)
  J = T(21); setSc(startSc({ can_manager: false, manager_default: false })); r = await s.call('dcroom_read', {}, J); m = mark()
  const p8 = await s.call('dcroom_plan', { action: button(r, 'start').id, withManager: true }, J)
  await waitJob(s, (await s.call('dcroom_do', { code: p8.code }, J)).job, J)
  check('另一邊已經在跑常駐小程式：卡上不給開關，就算頁面說要兼跑也不帶', !button(r, 'manager-toggle') && since(m).some(q => q.key === 'do start') && !since(m).some(q => q.args.includes('--with-manager')), since(m).map(q => q.rest))

  // 第 7 步登記的是另一個對話、在這個對話打開面板：設定程式站在第 8 步，叫醒測試對的是那一個（回答的 facts.session 是它）
  const OTHER = T(26), HERE = T(27), ALSO = T(28)
  writeFileSync(registry, JSON.stringify({ sessions: [{ side: 'codex', session: OTHER, label: 'Codex-原本的' }, { side: 'codex', session: ALSO, label: 'Codex-也登記的' }] }))
  const aimed = (more = {}) => ans('waiting', '等 @Codex-原本的 這個對話這一輪結束、開始等 Discord 的訊息，再送叫醒測試（正在工作的對話是在步驟之間被告知，不算自己醒來）。', { session: OTHER, label: 'Codex-原本的', can_manager: true, manager_default: false, collector_running: true, collecting: true, shortcut: true, wake_sent: false, ...more }, 8)
  const aimedSc = (more = {}) => ({ answers: { status: status(8, [C(8)]), 'check 8': aimed(more), 'check 7': c7, 'do start': started(), 'check 8 watch': watching } })
  const hereTold = c => JSON.stringify([c.todo, c.notes])
  setSc(aimedSc()); m = mark(); r = await s.call('dcroom_read', {}, HERE)
  check('第 8 步是對另一個對話做的：不叫人「在這個對話」送話；寫明是第 7 步登記的那個對話（名牌）、話要到那裡送', card(r).step === 8 && !hereTold(card(r)).includes('在這個對話隨便送一句話') && !hereTold(card(r)).includes('請在這個對話') && card(r).todo.includes('@Codex-原本的') && card(r).todo.includes('不是這個對話') && card(r).notes.some(n => n.includes('@Codex-原本的') && n.includes('到那個對話送')), card(r))
  check('第 8 步是對另一個對話做的、這個對話還沒登記：另外問第 7 步（帶這個對話的代號），把「登記並啟動」借到這張卡上；「面板說」還是第 8 步自己的話', since(m).filter(q => q.kind === 'setup').map(q => q.rest.join(' ')).at(-1) === `check --step 7 --side codex --session ${HERE}` && button(r, 'join-and-start')?.kind === 'do' && card(r).notes.some(n => n.includes('「登記並啟動」')) && card(r).say.includes('@Codex-原本的') && !button(r, 'aim-here'), { card: card(r), sent: since(m).map(q => q.rest) })
  m = mark(); r = await s.call('dcroom_check', { step: 8 }, HERE)
  check('自動檢查第 8 步回來的卡：一樣', card(r).step === 8 && !!button(r, 'join-and-start') && !hereTold(card(r)).includes('在這個對話隨便送一句話') && since(m).some(q => q.key === 'check 7'), card(r))
  setSc(aimedSc({ wake_sent: true })); r = await s.call('dcroom_read', {}, HERE)
  check('測試已經送給另一個對話：叫人讓「那個對話」閒著等，不是這個', card(r).todo.includes('@Codex-原本的') && card(r).todo.includes('那個對話閒著') && !card(r).todo.includes('讓這個對話閒著'), card(r).todo)
  setSc(aimedSc()); m = mark(); r = await s.call('dcroom_read', {}, OTHER)
  check('在登記的那個對話自己打開：照舊叫人在這個對話送一句話，沒有多問第 7 步，也沒有多的按鈕', card(r).todo.includes('在這個對話隨便送一句話') && card(r).notes.some(n => n.includes('請在這個對話')) && !button(r, 'join-and-start') && !button(r, 'aim-here') && !since(m).some(q => q.key === 'check 7'), { card: card(r), keys: since(m).map(q => q.key) })
  m = mark(); r = await s.call('dcroom_read', {}, ALSO)
  check('這個對話自己也登記著：不用再登記，給一顆「改成測這個對話」（再查一次第 7 步）；讀的時候不替人改', button(r, 'aim-here')?.kind === 'check' && JSON.stringify(button(r, 'aim-here').call) === '{"tool":"dcroom_check","args":{"step":7}}' && !button(r, 'join-and-start') && card(r).notes.some(n => n.includes('「改成測這個對話」')) && !hereTold(card(r)).includes('在這個對話隨便送一句話') && !since(m).some(q => q.key === 'check 7'), { card: card(r), keys: since(m).map(q => q.key) })
  setSc(aimedSc()); r = await s.call('dcroom_read', {}, HERE); m = mark(); x = await act(s, r, 'join-and-start', { label: 'Codex-這個' }, HERE)
  check('在第 8 步的卡上按借來的「登記並啟動」：照平常那樣登記這個對話、啟動', x.job.result.ok === true && regHas(HERE) === true && regHas(OTHER) === true && since(m).filter(q => q.kind !== 'probe').map(q => q.key).join() === 'join-room,check 7,check 8,do start,check 8 watch' && since(m).find(q => q.key === 'join-room').env.CODEX_THREAD_ID === HERE, { result: x.job.result, keys: since(m).map(q => q.key) })
  writeFileSync(registry, JSON.stringify({ sessions: [] })); setSc(aimedSc()); m = mark(); r = await s.call('dcroom_read', {}, HERE)
  check('設定進度記的那個對話已經不在名冊上：不當成「對另一個對話做的」（照設定程式自己的話），不多問第 7 步', !button(r, 'join-and-start') && !button(r, 'aim-here') && !card(r).notes.some(n => n.includes('不是開這一頁的這個對話')) && !since(m).some(q => q.key === 'check 7'), { card: card(r), keys: since(m).map(q => q.key) })

  setSc({ answers: { status: ans('done', 'DC 平台設定好了。', { side: 'codex', finished: true, step: null, flow: 'first', checks: [], helper_rows: [['常駐小程式', '在 Claude 那一邊跑']], keep_row: ['自動重新啟動', '已加入'], legacy_left: null }) } })
  r = await s.call('dcroom_read')
  check('設定完成：寫明完成、步驟全部做完、給「看狀態」和「常駐小程式」的入口', r.screen.finished === true && card(r).title === '設定完成' && card(r).state === 'done' && r.screen.steps.every(t => t.mark === 'done') && button(r, 'open-status')?.call.args.view === 'status' && button(r, 'open-manager')?.call.args.view === 'manager' && card(r).groups[0].rows.length === 1 && card(r).rows.some(([l]) => l === '自動重新啟動'), r.screen)

  // ── M. 常駐小程式那一格：選項只看，確定才做 ──
  const choices = [btn('helper-here', '搬到這邊', 'manager', '--to', 'codex', '--side', 'codex'), btn('helper-off', '關掉', 'manager', '--to', 'off', '--side', 'codex')]
  setSc({ answers: { ...at(2, guildTodo).answers,
    manager: ans('todo', '常駐小程式現在在 Claude 那一邊跑。', { rows: [['現在在哪跑', 'Claude']], choices }),
    'manager codex': ans('blocked', '要把常駐小程式搬到 Codex 這邊嗎？', { rows: [['會做的事', '停掉 Claude 那邊的，啟動這邊的']], confirmed: false, choices }, null, btn('helper-confirm', '確定搬到這邊', 'manager', '--to', 'codex', '--side', 'codex', '--confirm', '--mark', 'abc123')),
    'manager codex confirm': ans('done', '常駐小程式搬好了。兩邊照常收件。', { rows: [['現在在哪跑', 'Codex']], confirmed: true, helper_started_by: 'shell', start_tried: [{ what: 'helper', side: 'codex', by: 'shell', result: 'yes', why: '', pid: 77, up: 'yes' }] }) } })
  const setupCard = await s.call('dcroom_read')
  r = await s.call('dcroom_read', { view: 'manager' })
  const pick = button(r, 'helper-here')
  check('常駐小程式：選項是「只看」的按鈕，頁面照它帶好的參數叫 dcroom_read', r.screen.slot === 'manager' && pick.kind === 'view' && JSON.stringify(pick.call) === JSON.stringify({ tool: 'dcroom_read', args: { view: 'manager', pick: pick.id } }) && r.screen.steps.length === 0, r.screen)
  check('只看的按鈕：別的對話、別的格子拿去用都擋', !!(await s.call('dcroom_read', pick.call.args, B)).refused && !!(await s.call('dcroom_read', { view: 'removal', pick: pick.id })).refused && !!(await s.call('dcroom_plan', { action: pick.id })).refused)
  m = mark(); r = await s.call(pick.call.tool, pick.call.args)
  check('選了一個：只是多看一眼（沒有 --confirm）', since(m).filter(q => q.kind === 'setup').map(q => q.rest.join(' ')).join() === 'manager --to codex --side codex' && card(r).state === 'blocked' && button(r, 'helper-confirm')?.kind === 'do', card(r))
  m = mark(); x = await act(s, r, 'helper-confirm')
  check('確定之後才執行，帶設定程式給的記號；結果留在這一格', x.job.result.ok === true && since(m).filter(q => q.kind === 'setup').map(q => q.rest.join(' ')).join() === 'manager --to codex --side codex --confirm --mark abc123' && x.job.result.screen.slot === 'manager' && card(x.job.result).rows.some(([l, v]) => l === '常駐小程式這次的啟動方式（不代表已經起來）' && v.includes('捷徑')) && rowOf(card(x.job.result), '啟動時試過（常駐小程式）：「啟動」資料夾的捷徑') === '這一步帶起來了', x.job.result)
  check('看別的格子，不會讓設定那一格的按鈕失效', !!(await s.call('dcroom_plan', { action: button(setupCard, 'link-guild').id, text: G })).code)

  // ── N. 另一支伺服器：確認碼過期、等太久、移除的記號；Codex 先關掉管線時，做到一半的動作讓它做完 ──
  const s3 = start({ quick: 100 }); servers.push(s3); await s3.hello()
  setSc(beginSc({ 'do begin': { a: ans('done', '放好了。', {}, 1), sleep: 1500 } }))
  r = await s3.call('dcroom_read'); m = mark()
  const half = await s3.call('dcroom_do', { code: (await s3.call('dcroom_plan', { action: button(r, 'begin').id })).code })
  const logAt = logText().length, closedAt = Date.now() // 只看這支伺服器關管線之後才寫的紀錄（前面別的伺服器也做過 begin）
  const exit3 = await s3.close(), waited = Date.now() - closedAt
  check('管線先關了：確定過的動作做完才結束（替身要 1.5 秒，伺服器真的等了），結果在關管線之後才進紀錄檔', half.job.state === 'running' && exit3 === 0 && waited > 1000 && since(m).some(q => q.key === 'do begin') && /panel did \{[^\n]*"name":"begin","ok":true/.test(logText().slice(logAt)), { half: half.job, exit3, waited, log: logText().slice(logAt) })
  const s2 = start({ life: 300, run: 1500 }); servers.push(s2); await s2.hello()
  setSc(beginSc({ 'do begin': { a: ans('done', '放好了。', {}, 1), sleep: 5000 } }))
  r = await s2.call('dcroom_read')
  const old = await s2.call('dcroom_plan', { action: button(r, 'begin').id })
  await sleep(700)
  check('確認碼過期：擋', (await s2.call('dcroom_do', { code: old.code })).refused?.includes('過期'))
  m = mark(); x = await act(s2, r, 'begin'); rec = since(m)
  check('設定程式等太久沒回答：當成回答掉了，結果是「不知道」，不重跑、改查現況', x.first.state === 'running' && x.job.result.ok === null && x.job.result.raw.includes('沒有回答') && rec.filter(q => q.key === 'do begin').length === 1 && rec.at(-1).key === 'status', { result: x.job.result, keys: rec.map(q => q.key) })
  writeFileSync(join(state, 'removed-codex.json'), JSON.stringify({ when: Date.now() / 1000 + 60, restart: true })) // 叫舊的收件程式重啟用的記號，不是移除
  rmSync(LOG, { force: true }); await s2.call('dcroom_do', { code: 'nope' })
  check('收件程式重啟的記號不算移除：紀錄照寫', logText().includes('refused'))
  writeFileSync(join(state, 'removed-codex.json'), JSON.stringify({ when: Date.now() / 1000 + 60 }))
  rmSync(LOG, { force: true }); await s2.call('dcroom_do', { code: 'nope' })
  check('這一邊被移除之後：紀錄檔不見了就不再建', !existsSync(LOG) && (await s2.call('dcroom_read')).env.log.ok === false)
  rmSync(join(state, 'removed-codex.json'))
  check('第二支伺服器正常結束', (await s2.close()) === 0)

  // ── O. 移除：先看、確定才做、做完追外掛有沒有拿掉 ──
  const rm = (both, relay = null) => ans('blocked', both ? '確定要兩邊都移除嗎？' : '確定要移除這一邊嗎？', { confirmed: false, remove: [['收件程式', '停掉並刪除'], ['開機自動啟動', '拿掉']], keep: [['Discord 伺服器和頻道', '不會動']],
    relay_ids: ['111111111111111111'], relay_choice: relay }, null, btn('remove-confirm', '確定移除', 'removal', '--side', 'codex', ...(both ? ['--both'] : []), '--confirm', '--mark', 'mk1'))
  setSc({ answers: { removal: rm(false), 'removal both': rm(true), 'removal keep both': rm(true, 'keep'),
    'removal confirm both': ans('done', '移除好了，正在把外掛從 Codex 拿掉。', { confirmed: true, remove: [['收件程式', '已經停掉']], parts: [['外掛', '正在拿掉']], plugin_later: true, plugin_watch: true, plugin_out_check: ['plugin-out-result', '--side', 'codex', '--id', 'out1'] }),
    'plugin-out-result': [ans('waiting', '還在拿掉。', { parts: [['外掛', '還在拿掉']] }), ans('done', '拿掉了。', { parts: [['外掛', '已經拿掉']] })] } })
  m = mark(); r = await s.call('dcroom_read', { view: 'removal' })
  check('移除：先只看（沒有 --confirm），列出會拿掉和留著的', since(m).filter(q => q.kind === 'setup').map(q => q.rest.join(' ')).join() === 'removal --side codex' && card(r).groups.map(g => g.title).join() === '會拿掉,留著（為什麼）' && button(r, 'remove-confirm')?.kind === 'do' && ['remove-this', 'remove-both', 'relay-keep', 'relay-drop'].every(n => button(r, n)?.kind === 'view'), card(r))
  r = await s.call('dcroom_read', button(r, 'remove-both').call.args)
  m = mark(); r = await s.call('dcroom_read', button(r, 'relay-keep').call.args)
  check('移除：換成兩邊都刪、機器人編號留著，都只是再看一次', since(m).filter(q => q.kind === 'setup').map(q => q.rest.join(' ')).join() === 'removal --side codex --both --relay keep' && card(r).rows[0][1].includes('兩邊'), card(r))
  m = mark(); x = await act(s, r, 'remove-confirm')
  check('移除：確定之後才執行，帶設定程式給的記號；說明列出會拿掉什麼', x.plan.lines.some(l => l.includes('收件程式')) && x.plan.lines.some(l => l.includes('先別關閉或重開 Codex')) && x.job.result.ok === null && x.job.result.pending === true && since(m).filter(q => q.kind === 'setup').map(q => q.rest.join(' ')).join() === 'removal --side codex --both --confirm --mark mk1', { lines: x.plan.lines, rec: since(m).map(q => q.rest) })
  check('移除做完：交代頁面追「外掛拿掉了沒」，最多 3 分鐘', JSON.stringify(card(x.job.result).poll) === JSON.stringify({ tool: 'dcroom_check', args: { step: 'plugin-out' }, everyMs: 5000, maxMs: 180000 }) && card(x.job.result).buttons.length === 0, card(x.job.result))
  check('別的對話沒有在等的移除：擋', !!(await s.call('dcroom_check', { step: 'plugin-out' }, B)).refused)
  m = mark(); r = await s.call('dcroom_check', { step: 'plugin-out' })
  check('追外掛：只用設定程式給的那一條查', since(m).filter(q => q.kind === 'setup').map(q => q.rest.join(' ')).join() === 'plugin-out-result --side codex --id out1' && card(r).poll !== null && card(r).groups.some(g => g.rows.some(([, v]) => v === '還在拿掉')), card(r))
  r = await s.call('dcroom_check', { step: 'plugin-out' })
  check('追外掛：拿掉了就停，進度換成新的說法', card(r).poll === null && card(r).groups.some(g => g.rows.some(([, v]) => v === '已經拿掉')), card(r))
  rmSync(LOG, { force: true }); await s.call('dcroom_do', { code: 'nope' })
  check('按過移除之後：紀錄檔被清掉就不再建', !existsSync(LOG))
  check('主要那支伺服器正常結束', (await s.close()) === 0)

  // ── P. 啟動用的小腳本：找 Node、離開外掛資料夾 ──
  const mcp = JSON.parse(readFileSync(join(plugin, '.mcp.json'), 'utf8')).mcpServers
  check('.mcp.json：只有一個伺服器 dcroom-setup，從外掛資料夾用 cmd 跑小腳本', Object.keys(mcp).join() === 'dcroom-setup' && mcp['dcroom-setup'].command === 'cmd.exe' && mcp['dcroom-setup'].args.join(' ') === '/d /c .\\panel\\launch.cmd' && mcp['dcroom-setup'].cwd === '.', mcp)
  check('小腳本是 CRLF（cmd 讀 LF 的批次檔會找不到標籤）', !/[^\r]\n/.test(readFileSync(join(src, 'launch.cmd'), 'utf8')))
  const viaCmd = env => { const l = new Server(mcp['dcroom-setup'].command, mcp['dcroom-setup'].args, { cwd: plugin, env }); servers.push(l); return l }
  const noNode = String(process.env.PATH ?? process.env.Path).split(delimiter).filter(d => d && !existsSync(join(d, 'node.exe'))).join(delimiter)
  const appBin = join(home, 'AppData', 'Local', 'OpenAI', 'Codex', 'bin')
  setSc(at(2, guildTodo))
  let l = viaCmd(envFor()); await l.hello(); r = await l.call('dcroom_read')
  check('小腳本：Codex 自帶的 Node 沒有，就用 PATH 上的；伺服器照常回答', !existsSync(appBin) && r.env.node.from === 'path' && card(r).step === 2, r.env.node)
  let moved = false
  try { renameSync(plugin, `${plugin}-moved`); renameSync(`${plugin}-moved`, plugin); moved = true } catch (e) { moved = e.message }
  check('伺服器在跑的時候，外掛資料夾沒有被佔住（改得了名）', moved === true, moved)
  check('小腳本：正常結束', (await l.close()) === 0)
  mkdirSync(appBin, { recursive: true })
  try { linkSync(process.execPath, join(appBin, 'node.exe')) } catch { copyFileSync(process.execPath, join(appBin, 'node.exe')) } // 假裝是 Codex 自帶的 Node
  l = viaCmd(envFor()); await l.hello()
  check('小腳本：Codex 自帶的和 PATH 上的都有：用 Codex 自帶的，不用擁有者自己裝的那一個', (await l.call('dcroom_read')).env.node.from === 'app'); await l.close()
  // 擁有者替自己的 Node 程式設的 NODE_OPTIONS：照著讀的話，這裡指的檔不存在，Node 連起都起不來
  l = viaCmd({ ...envFor(), NODE_OPTIONS: `--require=${join(work, 'no-such-preload.js')}` })
  let upOpt = await Promise.race([l.hello().then(() => true, () => false), l.exited.then(() => false)])
  check('小腳本：擁有者設的 NODE_OPTIONS 不帶進來，伺服器照常起來', upOpt === true, { upOpt, err: l.err }); if (upOpt) await l.close()
  l = viaCmd({ ...strip(envFor(), 'PATH'), PATH: noNode, LOCALAPPDATA: join(home, 'AppData', 'Local') }); await l.hello()
  check('小腳本：PATH 上沒有 Node，用 Codex 自帶的', (await l.call('dcroom_read')).env.node.from === 'app'); await l.close()
  l = viaCmd({ ...strip(envFor(), 'PATH'), PATH: noNode }); await l.hello()
  check('小腳本：連 LOCALAPPDATA 都沒有，從 USERPROFILE 找到 Codex 自帶的', (await l.call('dcroom_read')).env.node.from === 'app'); await l.close()
  // Node 啟動程式時會把 SystemRoot、TEMP 從上一層補回來（少了 SystemRoot，Node 自己也起不來），所以用 cmd 先清掉 TEMP、TMP 再起伺服器
  l = new Server('cmd.exe', ['/d', '/c', `set "TEMP="&set "TMP="&"${process.execPath}" "${join(plugin, 'panel', 'server.mjs')}" --node-from=path`], { windowsVerbatimArguments: true, cwd: plugin, env: envFor() }); servers.push(l)
  await l.hello(); m = mark(); r = await l.call('dcroom_read'); rec = since(m).filter(q => q.kind === 'setup')
  check('Codex 連 TEMP 都沒給：面板補上，Python 拿到的是家目錄底下的 Temp', r.env.filled.includes('TEMP') && r.env.filled.includes('TMP') && rec.length > 0 && rec.every(q => same(q.env.TEMP, join(home, 'AppData', 'Local', 'Temp')) && q.env.TMP === q.env.TEMP), { filled: r.env.filled, env: rec[0]?.env }); await l.close()
  mkdirSync(join(work, 'nobody'))
  l = viaCmd({ ...strip(envFor(), 'PATH', 'USERPROFILE'), PATH: noNode, USERPROFILE: join(work, 'nobody') })
  const exit = await l.exited
  check('小腳本：哪裡都沒有 Node，明確失敗（9009，寫出原因）', exit === 9009 && l.err.includes('no Node'), { exit, err: l.err })
  // PATH 上的 node.exe 太舊或跑不起來：跳過它，改用 Codex 自帶的（伺服器要 Node 18 以上）
  const oldBin = join(work, 'old node'); mkdirSync(oldBin)
  copyFileSync(join(process.env.SystemRoot ?? process.env.SYSTEMROOT ?? 'C:\\Windows', 'System32', 'where.exe'), join(oldBin, 'node.exe')) // 不是 Node：問它版本會失敗
  const oldPath = [oldBin, noNode].join(delimiter), came = x => Promise.race([x.hello().then(() => true, () => false), x.exited.then(() => false)])
  l = viaCmd({ ...strip(envFor(), 'PATH'), PATH: oldPath, LOCALAPPDATA: join(home, 'AppData', 'Local') })
  let up = await came(l)
  check('小腳本：PATH 上的 node.exe 太舊或跑不起來也沒關係：用的是 Codex 自帶的', up === true && (await l.call('dcroom_read')).env.node.from === 'app', { up, err: l.err }); if (up) await l.close()
  l = viaCmd({ ...strip(envFor(), 'PATH', 'USERPROFILE'), PATH: oldPath, USERPROFILE: join(work, 'nobody') })
  const exitOld = await l.exited
  check('小腳本：PATH 上的不能用、Codex 自帶的也沒有：明確失敗，寫出是 PATH 上那個太舊', exitOld === 9009 && /older than Node 18/.test(l.err) && l.err.includes('the one on PATH') && !l.err.includes('Codex app folder'), { exitOld, err: l.err })
  // Codex 自帶的 node.exe 太舊或跑不起來：跳過它，改用 PATH 上的
  const badHome = join(work, 'bad app node'), badBin = join(badHome, 'AppData', 'Local', 'OpenAI', 'Codex', 'bin'); mkdirSync(badBin, { recursive: true })
  copyFileSync(join(oldBin, 'node.exe'), join(badBin, 'node.exe'))
  l = viaCmd({ ...strip(envFor(), 'USERPROFILE'), USERPROFILE: badHome })
  up = await came(l)
  check('小腳本：Codex 自帶的 node.exe 太舊或跑不起來，跳過它、改用 PATH 上的', up === true && (await l.call('dcroom_read')).env.node.from === 'path', { up, err: l.err }); if (up) await l.close()
  l = viaCmd({ ...strip(envFor(), 'PATH', 'USERPROFILE'), PATH: oldPath, USERPROFILE: badHome })
  const exitBoth = await l.exited
  check('小腳本：兩邊的都不能用：明確失敗，兩個都寫出來', exitBoth === 9009 && /older than Node 18/.test(l.err) && l.err.includes('the one in the Codex app folder and the one on PATH'), { exitBoth, err: l.err })
  // 商店版 Codex：舊的資料夾裡沒有 Node（只有 codex.exe），Node 在套件裡的 app\resources\cua_node\bin
  const storeHome = join(work, 'store home'), storeOld = join(storeHome, 'AppData', 'Local', 'OpenAI', 'Codex', 'bin'); mkdirSync(join(storeOld, '5b9024f90663758b'), { recursive: true })
  copyFileSync(join(oldBin, 'node.exe'), join(storeOld, 'codex.exe')); copyFileSync(join(oldBin, 'node.exe'), join(storeOld, '5b9024f90663758b', 'codex.exe')) // 有 codex.exe，沒有 node.exe
  const pkg = join(work, 'WindowsApps (x86)', 'OpenAI.Codex_26.1215.9514.0_x64__te!st'), pkgBin = join(pkg, 'app', 'resources', 'cua_node', 'bin'); mkdirSync(pkgBin, { recursive: true })
  copyFileSync(process.execPath, join(pkgBin, 'node.exe')) // 複製一份（不是連結）：讀回來的執行檔路徑就是這一個
  const storeEnv = (path, store = pkg, h = storeHome) => ({ ...strip(envFor(), 'PATH', 'USERPROFILE', 'DCROOM_PANEL_TEST_STORE'), PATH: path, USERPROFILE: h, DCROOM_PANEL_TEST_STORE: store })
  l = viaCmd(storeEnv(noNode)); up = await came(l); r = up ? await l.call('dcroom_read') : null
  check('小腳本：舊資料夾有 codex.exe、沒有 Node，PATH 也沒有：用商店版套件裡的 Node（讀回來的執行檔就是套件裡那一個；套件路徑裡有空白、括號、驚嘆號）', up === true && r.env.node.from === 'store' && same(r.env.node.path, join(pkgBin, 'node.exe')), { up, node: r?.env.node, err: l.err }); if (up) await l.close()
  l = viaCmd(storeEnv(String(process.env.PATH ?? process.env.Path))); up = await came(l); r = up ? await l.call('dcroom_read') : null
  check('小腳本：商店版套件裡的和 PATH 上的都有：用套件裡的，不用擁有者自己裝的', up === true && r.env.node.from === 'store', { up, node: r?.env.node, err: l.err }); if (up) await l.close()
  l = viaCmd({ ...strip(envFor(), 'PATH', 'DCROOM_PANEL_TEST_STORE'), PATH: noNode, LOCALAPPDATA: join(home, 'AppData', 'Local'), DCROOM_PANEL_TEST_STORE: pkg }); up = await came(l); r = up ? await l.call('dcroom_read') : null
  check('小腳本：App 資料夾裡的和商店版套件裡的都有：先用 App 資料夾裡的', up === true && r.env.node.from === 'app' && same(r.env.node.path, join(appBin, 'node.exe')), { up, node: r?.env.node, err: l.err }); if (up) await l.close()
  const badPkg = join(work, 'bad package'); mkdirSync(join(badPkg, 'app', 'resources', 'cua_node', 'bin'), { recursive: true })
  copyFileSync(join(oldBin, 'node.exe'), join(badPkg, 'app', 'resources', 'cua_node', 'bin', 'node.exe'))
  l = viaCmd(storeEnv(String(process.env.PATH ?? process.env.Path), badPkg)); up = await came(l); r = up ? await l.call('dcroom_read') : null
  check('小腳本：商店版套件裡的 node.exe 跑不起來，跳過它、改用 PATH 上的', up === true && r.env.node.from === 'path', { up, node: r?.env.node, err: l.err }); if (up) await l.close()
  l = viaCmd(storeEnv(noNode, badPkg))
  const exitPkg = await l.exited
  check('小腳本：商店版套件裡的不能用、別處也沒有：明確失敗，寫出是套件裡那個', exitPkg === 9009 && /older than Node 18/.test(l.err) && l.err.includes('the one in the Codex app package') && !l.err.includes('PATH'), { exitPkg, err: l.err })
  l = viaCmd(storeEnv(oldPath, badPkg, badHome))
  const exitAll = await l.exited
  check('小腳本：三處的都不能用：明確失敗，三個都寫出來', exitAll === 9009 && l.err.includes('the one in the Codex app folder and the one in the Codex app package and the one on PATH'), { exitAll, err: l.err })
  // cmd 的「延遲展開」被開著（登錄檔可以設）時，路徑裡的驚嘆號不能被吃掉
  const bangPlugin = join(work, 'cx!y', 'plugins', 'cache', 'test-market', 'discord-ai-room', '9.9.9'), bangHome = join(work, 'ho!me'), bangBin = join(bangHome, 'AppData', 'Local', 'OpenAI', 'Codex', 'bin')
  for (const d of [join(bangPlugin, 'panel'), join(bangPlugin, 'lib'), join(bangPlugin, '.codex-plugin'), bangBin]) mkdirSync(d, { recursive: true })
  for (const f of ['panel/server.mjs', 'panel/launch.cmd', 'panel/page.html', 'lib/python_pin.json', '.codex-plugin/plugin.json']) copyFileSync(join(plugin, f), join(bangPlugin, f))
  try { linkSync(process.execPath, join(bangBin, 'node.exe')) } catch { copyFileSync(process.execPath, join(bangBin, 'node.exe')) }
  l = new Server('cmd.exe', ['/v:on', '/d', '/c', '.\\panel\\launch.cmd'], { cwd: bangPlugin, env: { ...strip(envFor(), 'PATH', 'USERPROFILE'), PATH: noNode, USERPROFILE: bangHome } }); servers.push(l)
  up = await came(l)
  let movedBang = false
  if (up) { try { renameSync(bangPlugin, `${bangPlugin}-moved`); renameSync(`${bangPlugin}-moved`, bangPlugin); movedBang = true } catch (e) { movedBang = e.message } }
  check('小腳本：cmd 開著延遲展開、外掛和家目錄的路徑裡有驚嘆號：照樣找得到伺服器和 Codex 自帶的 Node，也離開了外掛資料夾', up === true && movedBang === true && (await l.rpc('tools/list')).result.tools.length === 7, { up, movedBang, err: l.err }); if (up) await l.close()

  // ── R. 太長的輸入、被切開的金鑰、連到別處的 Python、沒有對話代號的讀取 ──
  await section('R', async () => {
    const n = start(); servers.push(n); await n.hello()
    setSc(at(2, guildTodo)); let r = await n.call('dcroom_read'), m = mark()
    const t0 = Date.now(), big = await n.call('dcroom_plan', { action: button(r, 'link-guild').id, text: 'a'.repeat(40000) }), took = Date.now() - t0
    check('送來的字太長：馬上回「沒有處理」，不拿去比對像不像金鑰、不啟動程式', typeof big.refused === 'string' && big.refused.includes('太長') && took < 700 && since(m).length === 0, { took, big })
    // 舊的切法只留最後 300 個字：金鑰的前 10 個字被切掉，剩下的半截認不出來，就原樣進了卡片和紀錄檔
    const cutTok = `${'E'.repeat(50)} ${TOKEN} ${'t'.repeat(239)}`
    setSc(at(1, { silent: true, exit: 1, stderr: cutTok }))
    let n0 = logText().length; r = await n.call('dcroom_check', { step: 1 })
    check('錯誤輸出裡像金鑰的字剛好在切口上：整段遮掉，不進卡片和紀錄檔', !JSON.stringify(r).includes('x'.repeat(30)) && !JSON.stringify(r).includes('GabcDE') && !logText().slice(n0).includes('x'.repeat(30)) && card(r).raw.includes('遮掉'), card(r))
    setSc(at(1, { silent: true, exit: 1, stderr: `Traceback: bad token ${TOKEN}` })); n0 = logText().length; r = await n.call('dcroom_check', { step: 1 })
    check('錯誤輸出裡像金鑰的字：不進卡片和紀錄檔', !JSON.stringify(r).includes('x'.repeat(30)) && !logText().slice(n0).includes('x'.repeat(30)) && card(r).raw.includes('Traceback') && logText().slice(n0).includes('no-answer'), card(r))
    setSc(at(1, { silent: true, exit: 1, stderr: `ImportError: first line says why\n${'~'.repeat(600)}\n+ CategoryInfo: the trailer` })); r = await n.call('dcroom_check', { step: 1 })
    check('很長的錯誤輸出：開頭那一行（原因）和結尾都留著', card(r).raw.includes('first line says why') && card(r).raw.includes('the trailer'), card(r).raw)

    const pyDir = join(room, 'python'), tagNow = readFileSync(join(room, 'python.txt'), 'utf8').trim().split('\\')[1], realDir = join(pyDir, tagNow), away = join(work, 'elsewhere')
    setSc(at(2, guildTodo))
    renameSync(realDir, away); symlinkSync(away, realDir, 'junction')
    try {
      r = await n.call('dcroom_read')
      check('討論室的 Python 資料夾其實是連到別處的：不算討論室自己的，不拿來跑', existsSync(join(realDir, 'python.exe')) && r.env.python.ok !== true && r.screen.locked === true, r.env.python)
    } finally { rmdirSync(realDir); renameSync(away, realDir) }
    const marker = join(realDir, '.ai-room-python.json'), keptMarker = readFileSync(marker, 'utf8')
    writeFileSync(marker, JSON.stringify({ ...JSON.parse(keptMarker), ours: 'someone-else' }))
    try { r = await n.call('dcroom_read') } finally { writeFileSync(marker, keptMarker) }
    check('標記檔寫的不是討論室：不算', r.env.python.ok !== true && r.screen.locked === true, r.env.python)
    r = await n.call('dcroom_read')
    check('放回原樣：又認得了', r.env.python.ok === true && card(r).step === 2, r.env.python)
    check('測試替身在跑：每張卡上都寫明這些結果不是真的', card(r).notes.some(x => x.includes('替身')) && card(await n.call('dcroom_read', { view: 'status' })).notes.some(x => x.includes('替身')), card(r).notes)
    setSc({ probe: 'crash', ...at(1, beginAns) }); r = await n.call('dcroom_read')
    check('Python 壞了：環境那一格標成「壞了」（不是單純沒查到），卡上叫人換一份新的', r.env.python.ok === null && r.env.python.broken === true && card(r).todo.includes('換一份新的'), r.env.python)
    setSc(at(2, guildTodo)); r = await n.call('dcroom_read')
    check('Python 好的：沒有「壞了」的標記', r.env.python.ok === true && !('broken' in r.env.python), r.env.python)

    // 沒有對話代號的呼叫只能看：第 8 步的檢查可能送出叫醒測試，不跑
    setSc({ answers: { status: status(8, [C(8, '--resend'), C(8, '--again'), C(8, '--watch'), C(8)]), 'check 8': waitingTurn, 'check 8 resend': waitingTurn, 'check 8 again': waitingTurn, 'check 8 watch': waitingTurn } }) // 會再送訊息的排在前面：沒被濾掉的話一定會被跑到
    m = mark(); r = await n.call('dcroom_read', {}, null)
    check('沒有對話代號的讀取：不跑第 8 步的檢查（它可能送出叫醒測試）', !since(m).some(q => q.key.startsWith('check 8')) && since(m).some(q => q.key === 'status') && card(r).notes.some(x => x.includes('只能看')), since(m).map(q => q.key))
    m = mark(); r = await n.call('dcroom_read')
    check('有對話代號的讀取：照設定程式列的跑第 8 步的檢查，但不跑帶 --resend、--again、--watch 的（那會再送一則訊息，或是背景檢查用的）', since(m).filter(q => q.key.startsWith('check 8')).map(q => q.key).join() === 'check 8' && card(r).step === 8, since(m).map(q => q.key))
    check('第 8 步、叫醒測試還沒送：請使用者在對話送一句話', card(r).todo.includes('送一句話') && card(r).notes.some(x => x.includes('送一句話')), card(r))
    const sent = ans('waiting', '叫醒測試已經在 @Codex-測試 的收件匣，等它醒來。', { collector_running: true, collecting: true, shortcut: true, wake_sent: true, delivered: true, read: false, woke: false }, 8)
    setSc({ answers: { status: status(8, [C(8)]), 'check 8': sent } }); r = await n.call('dcroom_read')
    check('第 8 步、叫醒測試已經送出：不再叫人去對話送一句話，改成「讓它閒著、等它自己醒來」', !card(r).todo.includes('隨便送一句話') && card(r).todo.includes('不用再送話') && !card(r).notes.some(x => x.includes('隨便送一句話')) && card(r).poll?.args.step === 8, card(r))
    setSc({ answers: { status: status(8, [C(8)]), 'check 8': stopped } }); r = await n.call('dcroom_read')
    check('第 8 步、收件程式停了：「要做的事」跟按鈕對得上（按啟動按鈕），不叫人去對話送一句話', button(r, 'start')?.label === '再啟動一次' && card(r).todo.includes('啟動按鈕') && !card(r).todo.includes('送一句話') && !card(r).notes.some(x => x.includes('隨便送一句話')), card(r))
    // 掛勾：停用時用白話說是哪一個、去哪裡看；第 8 步等叫醒時指回最上面那一格
    const HK = { codex_hooks: { PostToolUse: 'trusted', Stop: 'disabled', Interrupt: 'trusted' }, codex_hooks_enabled: { PostToolUse: 'yes', Stop: 'no', Interrupt: 'yes' }, codex_hooks_trust: { PostToolUse: 'trusted', Stop: 'trusted', Interrupt: 'trusted' }, codex_hooks_project: { path: proj, given: true, found: true, why: '' } }
    setSc({ answers: { status: status(8, [C(8)], HK), 'check 8': waitingTurn } }); r = await n.call('dcroom_read', {}, A, sb(projUri))
    check('有掛勾停用：原因用白話寫出是哪一個、做什麼用、去哪裡看；整格說明掛勾是做什麼的', r.hooks.enabled.ok === false && r.hooks.enabled.why.includes('回合結束後待命') && !/Stop|PostToolUse/.test(r.hooks.enabled.why) && r.hooks.enabled.why.includes('掛勾 → discord-ai-room') && r.hooks.note.includes('叫醒'), r.hooks)
    check('第 8 步在等叫醒、而掛勾有停用：卡上指回最上面那一格', card(r).notes.some(x => x.includes('最上面') && x.includes('掛勾')), card(r).notes)
    setSc({ answers: { status: status(8, [C(8)]), 'check 8': waitingTurn } }); r = await n.call('dcroom_read')
    check('掛勾沒查到（不是停用）：不多那一則提醒', !card(r).notes.some(x => x.includes('最上面')), card(r).notes)
    setSc(at(1, beginAns)); r = await n.call('dcroom_read')
    check('第 1 步還沒做完：掛勾那一格說「要等第 1 步做完才查得到」，不是三行沒查到', typeof r.hooks.later === 'string' && r.hooks.later.includes('第 1 步') && r.hooks.events.length === 0, r.hooks)
    setSc(at(2, guildTodo, {}, HOOKS())); r = await n.call('dcroom_read', {}, A, sb(projUri))
    check('查得到掛勾時：沒有那一句', r.hooks.later === null, r.hooks)
    // 金鑰視窗已經開著
    setSc(at(4, ans('waiting', '金鑰視窗開著：把金鑰貼進去，按確定。', { window_open: true }, 4))); r = await n.call('dcroom_read')
    check('金鑰視窗已經開著：卡上說去工作列找那個視窗；「要做的事」不再叫人按「打開金鑰視窗」', card(r).step === 4 && card(r).notes.some(x => x.includes('工作列') && x.includes('機器人金鑰')) && !card(r).todo.includes('按「打開金鑰視窗」') && card(r).todo.includes('已經開著') && card(r).buttons.length === 0, card(r))
    // 沿用這台已有設定（第二邊）
    const second = ['check', '--flow', 'second', '--side', 'codex']
    setSc({ answers: { status: status(6, [second], { flow: 'second' }), 'check second': ans('todo', '這一邊的機器人還看不到 #ai-room。請 Claude 那一邊幫忙加，或自己到頻道設定加。', { sees_channel: false, added_by: null }, 6, btn('check-second', '再檢查', ...second)) } })
    r = await n.call('dcroom_read')
    check('第二邊的第 6 步：「要做的事」是讓機器人看得到頻道（不是從頭建頻道那一句），標題不寫「共 8 步」，列出「機器人看得到頻道：還沒」', r.screen.flow === 'second' && card(r).step === 6 && card(r).todo.includes('看得到 #ai-room') && !card(r).todo.includes('建 #ai-room 頻道') && !card(r).title.includes('共 8 步') && rowOf(card(r), '機器人看得到頻道') === '還沒' && r.screen.steps.map(x => x.n).join() === '1,2,3,4,5,6,7,8' && button(r, 'check-second')?.call.args.step === 'second', card(r))
    check('第二邊的步驟清單：第 2 步也列出來，寫明沿用、算做完（編號不從 1 跳到 3）', r.screen.steps[1].title.includes('沿用') && r.screen.steps[1].mark === 'done' && r.screen.steps[5].mark === 'now', r.screen.steps)
    // 做完一步：往下走到新的步驟
    setSc({ answers: { status: [status(1, [C(1)]), status(2, [C(2)])], 'check 1': beginAns, 'check 2': guildTodo, 'do begin': ans('done', '放好了。', {}, 1) } })
    r = await n.call('dcroom_read'); let x = await act(n, r, 'begin')
    check('動作做完：接著看現況，卡片走到下一步', x.job.result.ok === true && card(x.job.result).step === 2 && !!button(x.job.result, 'link-guild'), card(x.job.result))
    // 同一格換卡之後，舊的連結代號作廢
    const oldLink = card(x.job.result).links[0].id; r = await n.call('dcroom_read'); m = mark()
    check('重讀之後：舊卡上的連結代號不能再用，新的可以', !!(await n.call('dcroom_open_url', { which: oldLink })).refused && since(m).length === 0 && (await n.call('dcroom_open_url', { which: card(r).links[0].id })).asked === true)
    // 上一件還在跑時，第二個「確定」被擋
    setSc(beginSc({ 'do begin': { a: ans('done', '放好了。', {}, 1), sleep: 1200 } })); r = await n.call('dcroom_read'); m = mark()
    const [k1, k2] = [await n.call('dcroom_plan', { action: button(r, 'begin').id }), await n.call('dcroom_plan', { action: button(r, 'begin').id })]
    const d1 = await n.call('dcroom_do', { code: k1.code }), d2 = await n.call('dcroom_do', { code: k2.code })
    await waitJob(n, d1.job)
    check('上一件還在跑：第二個「確定」被擋，那一條只跑一次', d1.job.state === 'running' && typeof d2.refused === 'string' && d2.refused.includes('還在跑') && since(m).filter(q => q.key === 'do begin').length === 1, { d2, keys: since(m).map(q => q.key) })
    // 紀錄檔太大：換檔
    appendFileSync(LOG, `${'old line '.repeat(25000)}\n`); await n.call('dcroom_do', { code: 'nope' })
    check('紀錄檔超過大小：舊的改名成 .log.1，新的從頭寫', existsSync(`${LOG}.1`) && readFileSync(`${LOG}.1`, 'utf8').includes('old line old line') && logText().length < 5000 && logText().includes('refused'), { size: logText().length })
    check('這支伺服器正常結束', (await n.close()) === 0)
  })

  // ── S. 一次工具呼叫的總時限；時間到的程式真的被關掉 ──
  await section('S', async () => {
    const n = start({ look: 2400, run: 2000, call: 2800, spare: 300 }); servers.push(n); await n.hello()
    const hang = { a: ans('done', '不會回的。', {}), sleep: 30000 }
    setSc({ answers: { status: hang, 'room-status': hang, manager: hang, removal: hang, 'check 5': hang } })
    const took = {}
    for (const [k, call] of [['status', () => n.call('dcroom_read', { view: 'status' })], ['manager', () => n.call('dcroom_read', { view: 'manager' })], ['removal', () => n.call('dcroom_read', { view: 'removal' })], ['setup', () => n.call('dcroom_read')], ['check', () => n.call('dcroom_check', { step: 5 })]]) {
      const m = mark(), t0 = Date.now(), r = await call()
      took[k] = { ms: Date.now() - t0, state: card(r).state, say: card(r).say, pids: since(m).filter(q => q.kind === 'setup').map(q => q.pid) }
    }
    check('設定程式不回答：看狀態、常駐小程式、移除、重新檢查、查一步，都在這次呼叫的時限內回「卡住了」（不會拖過 Codex 的上限）', Object.values(took).every(t => t.ms < 3500 && t.state === 'stuck'), took)
    check('只看不做的指令沒看完：說「什麼都沒有改，再按一次看」，不說「可能已經做完了」', ['status', 'manager', 'removal'].every(k => took[k].say.includes('什麼都沒有改') && !took[k].say.includes('可能已經做完')), took)
    await sleep(400)
    const pids = Object.values(took).flatMap(t => t.pids)
    check('等太久的程式：時間到就被關掉，沒有留在背景（看程序編號）', pids.length >= 5 && pids.every(p => Number.isInteger(p)) && pids.filter(alive).length === 0, { pids, alive: pids.filter(alive) })
    check('這支伺服器正常結束', (await n.close()) === 0)
  })

  // ── T. 登記並啟動：結果不明的四條路都不收回登記；名牌留空時的預設；另一邊已經在跑常駐小程式 ──
  await section('T', async () => {
    const n = start({ run: 1500 }); servers.push(n); await n.hello()
    const run1 = async (t, sc, extra = { label: 'Codex-測試' }, meta = {}) => {
      setSc(sc)
      const r0 = await n.call('dcroom_read', {}, t, meta), m0 = mark(), x0 = await act(n, r0, 'join-and-start', extra, t, meta), rec0 = since(m0)
      return { r0, x: x0, res: x0.job.result, rec: rec0, keys: rec0.filter(q => q.kind !== 'probe').map(q => q.key) }
    }
    const unsure = (j, t) => j.res.ok === null && j.res.rollback?.done === false && j.res.rollback.why.includes('結果不明') && !j.keys.includes('leave-room') && regHas(t) === true && !!button(j.res, 'leave-room') && card(j.res).notes.some(x => x.includes('停止鍵'))
    let J = T(41), j = await run1(J, joinSc({}, { join: { linger: 6000 } }))
    check('登記的程式卡住沒結束（名冊其實已經寫好）：結果是「不知道」，不收回，後面不做，給「退出登記」', unsure(j, J) && !j.keys.includes('do start') && j.keys[0] === 'join-room', { res: j.res, keys: j.keys })
    await sleep(300)
    check('卡住的那支登記程式：時間到就被關掉', j.rec.filter(q => q.key === 'join-room').every(q => !alive(q.pid)), j.rec.filter(q => q.key === 'join-room').map(q => q.pid))
    J = T(42); j = await run1(J, joinSc({ 'check 7': [c7.unregistered, { silent: true, exit: 1, stderr: 'boom-7' }] }))
    check('確認名冊的回答掉了：結果是「不知道」，不收回，沒有啟動', unsure(j, J) && !j.keys.includes('do start') && j.keys.filter(k => k === 'check 7').length === 1, { res: j.res, keys: j.keys })
    J = T(43); j = await run1(J, joinSc({ 'check 8': { silent: true, exit: 1, stderr: 'boom-look' } }))
    check('啟動前看這台設定的回答掉了：結果是「不知道」，不收回，也沒有照樣啟動', unsure(j, J) && !j.keys.includes('do start'), { res: j.res, keys: j.keys })
    J = T(44); j = await run1(J, joinSc({ 'do start': noStart, 'check 8': [c8(), ans('stuck', '看不出收件程式現在的狀況。', { shortcut: true }, 8)] }))
    check('啟動沒成功、查到的現況沒說收件程式有沒有在跑：結果是「不知道」，不收回', unsure(j, J) && j.keys.filter(k => k === 'do start').length === 1, { res: j.res, keys: j.keys })

    J = T(45); j = await run1(J, joinSc(), {}, sb(projUri))
    const cli = j.rec.find(q => q.key === 'join-room'), entry = JSON.parse(readFileSync(registry, 'utf8')).sessions.find(e => e.session === J)
    check('名牌留空、Codex 給了專案資料夾：登記那一條在專案資料夾跑，預設名牌是專案的名字，不是家目錄（帳號）的名字', same(cli.cwd, proj) && cli.rest.join(' ') === 'join-room' && entry?.label === 'Codex-proj專案1' && j.rec.filter(q => q.kind === 'setup').every(q => same(q.cwd, home)), { cwd: cli.cwd, entry })
    check('名牌留空：確認清單寫出預設會叫什麼', j.x.plan.lines[0].includes('@Codex-proj專案1') && j.x.plan.lines[0].includes('專案資料夾'), j.x.plan.lines[0])
    J = T(46); setSc(joinSc()); let r = await n.call('dcroom_read', {}, J)
    const noProj = await n.call('dcroom_plan', { action: button(r, 'join-and-start').id }, J)
    check('名牌留空、沒收到專案資料夾：確認清單寫明會照家目錄的名字取，想用別的自己填', noProj.lines[0].includes('家目錄') && noProj.lines[0].includes('@Codex-home使用者1') && noProj.lines[0].includes('自己填'), noProj.lines[0])

    J = T(47); j = await run1(J, joinSc({ 'check 8': [c8({ can_manager: false, manager_default: true }), waitingTurn] }), { label: 'Codex-測試', withManager: true })
    check('登記並啟動、另一邊已經在跑常駐小程式：就算選了兼跑也不帶 --with-manager', j.res.ok === true && j.rec.find(q => q.key === 'do start').rest.join(' ') === 'do start --side codex', j.rec.find(q => q.key === 'do start')?.rest)
    check('這支伺服器正常結束', (await n.close()) === 0)
  })

  // ── U. 移除：卡上寫的範圍和確定按鈕帶的是同一個；按了確定之後重新讀是接著問進度；面板改了名字的按鈕 ──
  await section('U', async () => {
    const n = start(); servers.push(n); await n.hello()
    const rmv = (both, more = {}) => ans('blocked', both ? '確定要兩邊都移除嗎？' : '確定要移除這一邊嗎？', { both, confirmed: false, remove: [['收件程式', '停掉並刪除']], keep: [['Discord 伺服器和頻道', '不會動']], relay_ids: [], relay_choice: null, ...more }, null,
      btn('remove-confirm', '確定移除', 'removal', '--side', 'codex', ...(both ? ['--both'] : []), '--confirm', '--mark', 'mk2'))
    const out = both => ans('done', '移除好了，正在把外掛從 Codex 拿掉。', { confirmed: true, remove: [['收件程式', '已經停掉']], parts: [['外掛', '正在拿掉']], plugin_later: true, plugin_watch: true, plugin_out_check: ['plugin-out-result', '--side', 'codex', '--id', both ? 'out-both' : 'out-this'] })
    const base = { removal: rmv(false), 'removal both': rmv(true), 'removal confirm': out(false), 'removal confirm both': out(true), 'plugin-out-result': ans('waiting', '還在拿掉。', { parts: [['外掛', '還在拿掉']] }) }
    setSc({ answers: base })
    const first = await n.call('dcroom_read', { view: 'removal' })
    // 兩次「先看一次」交錯：慢的那一次（只刪這邊）比快的那一次（兩邊都刪）晚回來
    setSc({ answers: { ...base, removal: { a: rmv(false), sleep: 900 } } })
    const [slowThis, fastBoth] = await Promise.all([n.call('dcroom_read', { view: 'removal' }), sleep(250).then(() => n.call('dcroom_read', button(first, 'remove-both').call.args))])
    check('兩次移除的「先看一次」交錯：各自的卡寫各自的範圍', card(fastBoth).rows[0][1].includes('兩邊') && card(slowThis).rows[0][1].includes('只刪這邊') && button(slowThis, 'remove-this').primary === true && button(slowThis, 'remove-both').primary === false, [card(slowThis).rows[0], card(fastBoth).rows[0]])
    let m = mark(), x = await act(n, slowThis, 'remove-confirm')
    check('晚回來的那張卡（寫「只刪這邊」）：它的確定按鈕做的也是只刪這邊', since(m).filter(q => q.kind === 'setup').map(q => q.rest.join(' ')).join() === 'removal --side codex --confirm --mark mk2' && card(x.job.result).rows[0][1].includes('只刪這邊'), since(m).map(q => q.rest))
    // 按了確定、背景還在把外掛拿掉：重新讀這一格是接著問進度，不是重新開一張「要不要移除」
    m = mark(); let r = await n.call('dcroom_read', { view: 'removal' })
    check('移除按了確定之後重新讀：接著問進度（不重新預覽、沒有「確定移除」的按鈕、繼續自己查）', since(m).filter(q => q.kind === 'setup').map(q => q.rest[0]).join() === 'plugin-out-result' && card(r).buttons.length === 0 && card(r).poll?.args.step === 'plugin-out' && card(r).groups.some(g => g.rows.some(([, v]) => v === '還在拿掉')) && r.view === 'removal', { keys: since(m).map(q => q.rest), card: card(r) })
    check('這支伺服器正常結束', (await n.close()) === 0)

    // 兩邊都刪的工作在跑時，按「重新檢查」再看了一次只刪這邊：做完的卡還是寫「兩邊都刪」
    const n2 = start(); servers.push(n2); await n2.hello()
    setSc({ answers: { ...base, 'removal confirm both': { a: out(true), sleep: 1200 } } })
    r = await n2.call('dcroom_read', { view: 'removal' }); r = await n2.call('dcroom_read', button(r, 'remove-both').call.args)
    const d = await n2.call('dcroom_do', { code: (await n2.call('dcroom_plan', { action: button(r, 'remove-confirm').id })).code })
    const again = await n2.call('dcroom_read', { view: 'removal' }), fin = await waitJob(n2, d.job)
    check('兩邊都刪在跑的時候又看了一次只刪這邊：做完的卡寫的還是「兩邊都刪」', d.job.state === 'running' && card(again).rows[0][1].includes('只刪這邊') && fin.result.ok === null && fin.result.pending === true && card(fin.result).rows[0][1].includes('兩邊'), [card(again).rows[0], card(fin.result).rows[0]])

    // 設定檔裡有這一邊的機器人編號、還沒選：設定程式的話叫人按的是原本的名字，這一頁的按鈕叫別的
    const askSay = '移除這一邊（Codex）之前先看一下：下面是會拿掉的、留著的、要你自己做的。config.json 的 relay_bots 裡有這一邊的機器人，先選留著還是拿掉，確定的按鈕才會出來。'
    const ask = ans('todo', askSay, { both: false, confirmed: false, remove: [['收件程式', '停掉並刪除']], keep: [], relay_ids: ['111111111111111111'], relay_choice: null,
      by_hand: [['config.json 的 relay_bots：ID 111111111111111111', '這一邊的機器人（現在或以前的），列在那裡就能替你下斜線指令。先選「relay_bots 留著」或「從 config.json 拿掉」，再按確定'], ['Discord 的機器人', '要刪的話自己到 Developer Portal 刪']] })
    const helper = [btn('remove-helper-move', '先把常駐小程式搬到 Claude 再刪', 'removal', '--side', 'codex', '--relay', 'keep', '--manager', 'move'), btn('remove-helper-stop', '常駐小程式跟著停', 'removal', '--side', 'codex', '--relay', 'keep', '--manager', 'stop')]
    setSc({ answers: { removal: ask, 'removal keep': rmv(false, { relay_ids: ['111111111111111111'], relay_choice: 'keep', helper_to: 'claude', helper_choice: 'stop', choices: helper }) } })
    r = await n2.call('dcroom_read', { view: 'removal' }, B)
    const shown = JSON.stringify([card(r).say, card(r).rows, card(r).groups])
    check('機器人編號還沒選：卡上的話用這一頁的按鈕名稱（機器人編號留著／從設定檔拿掉），沒有 config.json、relay_bots', card(r).say.includes('「機器人編號留著」') && card(r).say.includes('「從設定檔拿掉」') && !/relay_bots|config\.json/.test(shown) && rowOf(card(r), '設定檔裡要你決定的機器人編號').includes('還沒選') && !button(r, 'remove-confirm') && card(r).groups.some(g => g.rows.some(([l]) => l === 'Discord 的機器人')), card(r))
    r = await n2.call('dcroom_read', button(r, 'relay-keep').call.args, B)
    check('選了之後：照設定程式的話，確定的按鈕出來', card(r).say.includes('確定要移除') && !!button(r, 'remove-confirm') && rowOf(card(r), '設定檔裡要你決定的機器人編號').includes('選了留著'), card(r))
    check('常駐小程式怎麼辦的兩顆：目前選的那一顆標出來，另外一列寫現在是哪一個', button(r, 'remove-helper-stop')?.primary === true && button(r, 'remove-helper-move')?.primary === false && button(r, 'remove-helper-move').kind === 'view' && rowOf(card(r), '常駐小程式（先搬再刪／跟著停）') === '跟著停', card(r))
    // 選了「先搬常駐小程式再刪」之後才改機器人編號的選擇：搬的那個選擇要跟著走（那兩顆是面板自己組的），不能悄悄變回「跟著停」
    const keptStop = button(r, 'relay-drop')
    const moving = choice => rmv(false, { relay_ids: ['111111111111111111'], relay_choice: choice, helper_to: 'claude', helper_choice: 'move', choices: helper })
    setSc({ answers: { 'removal keep': moving('keep'), 'removal drop': moving('drop') } })
    m = mark(); r = await n2.call('dcroom_read', keptStop.call.args, B)
    const stopSent = since(m).at(-1).rest.join(' ')
    r = await n2.call('dcroom_read', button(r, 'remove-helper-move').call.args, B)
    m = mark(); r = await n2.call('dcroom_read', button(r, 'relay-drop').call.args, B)
    check('選了「先搬…再刪」之後按「從設定檔拿掉」：帶著 --manager move，卡上還是「先搬到另一邊再刪」；原本是「跟著停」時不帶', since(m).at(-1).rest.join(' ') === 'removal --side codex --manager move --relay drop' && rowOf(card(r), '常駐小程式（先搬再刪／跟著停）') === '先搬到另一邊再刪' && button(r, 'remove-helper-move').primary === true && stopSent === 'removal --side codex --relay drop', { sent: since(m).at(-1).rest, stopSent })
    r = await n2.call('dcroom_read', button(r, 'relay-keep').call.args, B)
    // 「確定」的按鈕不能拿去當「只看」的用
    m = mark()
    check('把「確定移除」的代號拿去當只看的選項：擋，沒有叫設定程式', !!(await n2.call('dcroom_read', { view: 'removal', pick: button(r, 'remove-confirm').id }, B)).refused && since(m).length === 0, since(m).map(q => q.rest))
    setSc({ answers: { manager: ans('todo', '常駐小程式現在在 Claude 那一邊跑。', { rows: [['現在在哪跑', 'Claude']], choices }), 'manager codex': ans('blocked', '要把常駐小程式搬到 Codex 這邊嗎？', { rows: [], confirmed: false, choices }, null, btn('helper-confirm', '確定搬到這邊', 'manager', '--to', 'codex', '--side', 'codex', '--confirm', '--mark', 'abc123')) } })
    r = await n2.call('dcroom_read', { view: 'manager' }, B); r = await n2.call('dcroom_read', button(r, 'helper-here').call.args, B); m = mark()
    check('把「確定搬到這邊」的代號拿去當只看的選項：擋，沒有叫設定程式', !!button(r, 'helper-confirm') && !!(await n2.call('dcroom_read', { view: 'manager', pick: button(r, 'helper-confirm').id }, B)).refused && since(m).length === 0, since(m).map(q => q.rest))

    // 移除做完之後追背景那一段。回答照真的設定程式的樣子（plugin_setup.py 的 do_removal、app_part、_plugin_out_result）：
    // 做完那一句是「進度」每一列串起來的；外掛要手動拿掉時，移除當下的卡就列著那一件，背景那一問又說一次（同一個標籤）
    const APP = 'Codex App 裡的外掛', LATER = '幾秒後在背景用 codex plugin remove 拿掉，拿掉後讀回 App 的清單確認。這一段做完之前先別關閉或重開 Codex：現在關掉，背景這一段會跟著停，外掛會留在 Codex 裡。確認拿掉之後再重開 Codex 才生效', GONE = '拿掉了，已讀回 App 的清單確認；重開 Codex 後生效'
    const HAND = '到 Codex 的外掛清單，把 discord-ai-room 移除', TIDY = ['最後整理', 'App 的外掛確認拿掉後自動做']
    const sayOf = parts => parts.map(([l, v]) => `${l}：${v}。`).join('')
    const did = (parts, more = {}, tail = '') => ans('done', sayOf(parts) + tail, { both: false, confirmed: true, remove: [['收件程式', '已經停掉']], keep: [], parts, plugin_later: true, plugin_watch: true, plugin_out_check: ['plugin-out-result', '--side', 'codex', '--id', 'out-x'], ...more })
    const confirmed = async (t, answer, result) => {
      setSc({ answers: { removal: rmv(false), 'removal confirm': answer, 'plugin-out-result': result } })
      const v = await n2.call('dcroom_read', { view: 'removal' }, t), y = await act(n2, v, 'remove-confirm', {}, t)
      return { result: y.job.result, before: card(y.job.result), after: card(await n2.call('dcroom_check', { step: 'plugin-out' }, t)) }
    }
    const partsL = [['這台的檔案', '拿掉了'], [APP, LATER], TIDY]
    let o = await confirmed(T(91), did(partsL), ans('done', 'Codex 外掛拿掉了，讀回 App 的清單確認過；重開 Codex 後就不見了。', { parts: [[APP, GONE], ['最後整理', '做完了']] }))
    const WARN = '先別關閉或重開 Codex', warned = c => c.notes.some(t => t.includes(WARN))
    check('按了確定、外掛還在背景從 Codex 拿掉：結果是「開始了，還沒做完」（不是做好了），卡是「正在移除」不是「好了」，提醒第一條叫人先別關閉或重開 Codex，卡自己接著查',
      o.result.ok === null && o.result.pending === true && o.result.say.includes(WARN) && o.before.state === 'waiting' && o.before.stateWord === '正在移除' && o.before.notes[0].includes(WARN) && o.before.poll?.args.step === 'plugin-out' && o.before.buttons.length === 0,
      { result: [o.result.ok, o.result.pending, o.result.say], before: [o.before.state, o.before.stateWord, o.before.notes, o.before.poll] })
    check('拿掉了、讀回清單確認過：卡才變成「好了」，那一條提醒收掉', o.after.state === 'done' && o.after.stateWord === '好了' && !warned(o.after), [o.after.state, o.after.stateWord, o.after.notes])
    check('背景那一段做完：「進度」換成拿掉了，「面板說」的同一段也跟著換，不再寫「在背景…拿掉」；別的段落照舊', o.before.say.includes('在背景') && o.after.poll === null && o.after.state === 'done' && o.after.groups.find(g => g.title === '進度').rows.some(([l, v]) => l === APP && v === GONE) && !o.after.say.includes('在背景') && o.after.say === sayOf([['這台的檔案', '拿掉了'], [APP, GONE], ['最後整理', '做完了']]), o)
    o = await confirmed(T(92), did(partsL), ans('waiting', 'Codex 外掛正在背景拿掉。', { parts: [[APP, '正在背景拿掉'], TIDY] }))
    check('背景那一段還在做：卡還是「正在移除」，提醒還在', o.after.state === 'waiting' && o.after.stateWord === '正在移除' && warned(o.after), [o.after.state, o.after.stateWord, o.after.notes])
    check('背景那一段還在做：「面板說」的那一段也是現在的說法，卡繼續自己查', o.after.poll !== null && o.after.say === sayOf([['這台的檔案', '拿掉了'], [APP, '正在背景拿掉'], TIDY]), o.after)
    const partsH = [['這台的檔案', '拿掉了'], [APP, `要你動手：${HAND}；拿掉後會自動確認`], TIDY], HAND_TAIL = '還有幾件要你自己做，看「要你做的事」。'
    const manual = ans('stuck', `Codex 外掛要你手動拿掉：${HAND}。拿掉後會自動確認、做最後整理。`, { parts: [[APP, `要你動手：${HAND}；拿掉後會自動確認`], TIDY], by_hand: [['Codex 外掛', `${HAND}；拿掉後會自動確認`]] })
    o = await confirmed(T(93), did(partsH, { plugin_later: false, by_hand: [['Codex 外掛', `${HAND}；拿掉後會自動確認、做最後整理`]] }, HAND_TAIL), manual)
    check('外掛要你自己拿掉（背景沒有東西在拿）：這台的部分做完就是「做好了」，不寫「正在移除」，也沒有「先別關閉」那一條', o.result.ok === true && o.result.pending !== true && o.before.state === 'done' && !warned(o.before), [o.result.ok, o.result.pending, o.before.state, o.before.notes])
    const hand = c => c.groups.find(g => g.title === '要你做的事')?.rows ?? []
    check('外掛要手動拿掉、移除當下的卡已經列著那一件：背景那一問又說一次時，不把「好了」的卡改成「卡住了」，那一件也不列兩次', o.before.state === 'done' && hand(o.before).length === 1 && o.after.state === 'done' && o.after.stateWord === '好了' && hand(o.after).length === 1 && hand(o.after)[0][0] === 'Codex 外掛' && o.after.say === o.before.say && o.after.poll === null, { before: [o.before.state, hand(o.before)], after: [o.after.state, o.after.say, hand(o.after)] })
    const failedSay = `Codex 外掛沒拿掉，要你手動移除：${HAND}。拿掉後會自動確認、做最後整理。`
    o = await confirmed(T(94), did(partsL), ans('stuck', failedSay, { parts: [[APP, `要你動手：${HAND}；拿掉後會自動確認`], TIDY], by_hand: [['Codex 外掛', `背景沒拿掉（PermissionError）：${HAND}；拿掉後會自動確認`]] }))
    check('背景沒拿掉、卡上原本沒有那一件：照舊變成「卡住了」，那一件加進「要你做的事」，話用背景那一問說的', o.after.state === 'stuck' && hand(o.after).length === 1 && hand(o.after)[0][1].includes('PermissionError') && o.after.say === failedSay && o.after.poll === null, o.after)
    check('背景沒拿掉：卡是「卡住了」，不再寫「正在移除」，「先別關閉」那一條收掉', o.after.stateWord === '卡住了' && !warned(o.after), [o.after.stateWord, o.after.notes])
    // 按了確定就馬上把 Codex 關掉重開（背景那一段跟著停了，沒有留下結果）：重開後的面板是一支新的程式，什麼都不記得。
    // 設定程式看得出上次的移除沒做完（status 的 removal_left）：設定卡的提醒第一條就說，不能像一台沒設定過的電腦
    await confirmed(T(95), did(partsL), ans('waiting', 'Codex 外掛正在背景拿掉。', { parts: [[APP, '正在背景拿掉'], TIDY] }))
    check('這支伺服器正常結束', (await n2.close()) === 0)
    const n3 = start(); servers.push(n3); await n3.hello()
    const LEFT = '上次的移除沒做完：這台的檔案拿掉了，可是外掛還在 Codex 裡（多半是 Codex 在背景拿掉外掛之前就關掉或重開了）。要移除完：到 Codex App 的外掛清單移除 discord-ai-room@ai-room。拿掉之後，討論室的程式下次在這台跑到時會自動確認、清掉剩下的幾個小紀錄檔（這台沒有別的討論室程式的話，那幾個小檔會留在 .ai-room 裡，不影響使用）。要繼續用：照下面的步驟重新設定就可以。'
    const leftSc = left => at(1, beginAns, {}, left ? { removal_left: { listed: true, step: '到 Codex App 的外掛清單移除 discord-ai-room@ai-room', say: LEFT } } : {})
    setSc(leftSc(true)); let back = await n3.call('dcroom_read', {}, T(95))
    check('移除按了確定就重開 Codex：重開後的設定卡在第 1 步，提醒第一條說上次的移除沒做完、外掛還在 Codex 裡、兩條路各怎麼做；照樣可以「開始設定」',
      card(back).step === 1 && card(back).notes[0] === LEFT && !!button(back, 'begin'), { step: card(back).step, notes: card(back).notes })
    setSc(leftSc(false)); back = await n3.call('dcroom_read', {}, T(95))
    check('外掛拿掉之後（設定程式不再說）：那一條提醒也跟著不見', card(back).step === 1 && !card(back).notes.some(t => t.includes('上次的移除')), card(back).notes)
    check('這支伺服器正常結束', (await n3.close()) === 0)

    // 外掛真的從 Codex 拿掉之後，外掛資料夾（設定程式、記 Python 版本的檔案）跟著不見，面板問不到設定程式（隔離實測：成功的移除多半走到這裡）。
    // 另外放一份外掛、另開一支伺服器，中途把它的 lib 刪掉，像 Codex 拿掉外掛那樣；別的測試用的那一份不動
    const plugin2 = join(codexHome, 'plugins', 'cache', 'test-market', 'discord-ai-room', '9.9.8'), lib2 = join(plugin2, 'lib')
    cpSync(plugin, plugin2, { recursive: true })
    const n4X = new Server(process.execPath, [join(plugin2, 'panel', 'server.mjs'), '--node-from=path'], { cwd: plugin2, env: envFor() }); servers.push(n4X); await n4X.hello()
    const gone = () => rmSync(lib2, { recursive: true, force: true })
    const here2 = () => { mkdirSync(lib2, { recursive: true }); for (const f of ['plugin_setup.py', 'python_pin.json']) copyFileSync(join(plugin, 'lib', f), join(lib2, f)) }
    const dead = await new Promise(ok => { const c = spawn(process.execPath, ['-e', '0'], { stdio: 'ignore' }); c.once('exit', () => ok(c.pid)) }) // 一支已經結束的程式的編號
    const outArgs = (run, pid) => ['plugin-out-result', '--side', 'codex', '--run', run, '--home', codexHome, '--pid', String(pid)]
    const STILL = ans('waiting', 'Codex 外掛正在背景拿掉。', { parts: [[APP, '正在背景拿掉'], TIDY] })
    /** 按了確定、背景那一段回過一次 result，然後外掛資料夾不見了。 */
    const begun = async (t, run, pid, result = STILL) => {
      here2()
      setSc({ answers: { removal: rmv(false), 'removal confirm': did(partsL, { plugin_out_check: outArgs(run, pid) }), 'plugin-out-result': result } })
      const v = await n4X.call('dcroom_read', { view: 'removal' }, t); await act(n4X, v, 'remove-confirm', {}, t)
      const f4 = card(await n4X.call('dcroom_check', { step: 'plugin-out' }, t))
      gone()
      return f4
    }
    const askedX = n => since(n).filter(q => q.kind === 'setup').map(q => q.rest[0])
    const rowOfX = c => c.groups.find(g => g.title === '進度')?.rows.find(([l]) => l === APP)?.[1]
    const SEEN = '拿掉了，背景那一段留下的紀錄確認過；重開 Codex 後生效', FREE = '現在可以關閉或重開 Codex', REINSTALL = '重新安裝外掛'
    const day = join(room, 'trash', '20261225'), report = join(day, 'finish-codex-101010.json'), endFile = join(state, 'plugin-out-end-codex.json'), madeDay = !existsSync(day)
    const RUN1 = 'ab12cd34ef567890', RUN2 = 'ffeeddccbbaa0099', RUN3 = '0123456789abcdef'
    // 1. 前一次還在等，後來外掛資料夾不見了
    let f4 = await begun(T(96), RUN1, process.pid), m4X = mark(), c4 = card(await n4X.call('dcroom_check', { step: 'plugin-out' }, T(96)))
    check('外掛資料夾不見了、背景那一段還在跑、還沒留下結果：卡照舊「正在移除」，提醒還在，繼續自己查；不寫「好了」，不說 Python 被移除，也沒有去叫已經不在的設定程式',
      f4.state === 'waiting' && c4.state === 'waiting' && c4.stateWord === '正在移除' && warned(c4) && c4.poll?.args.step === 'plugin-out' && !c4.notes.some(t => t.includes('Python')) && askedX(m4X).length === 0,
      { f4: f4.state, card: [c4.state, c4.stateWord, c4.notes, c4.poll], askedX: askedX(m4X) })
    mkdirSync(day, { recursive: true })
    writeFileSync(report, JSON.stringify({ side: 'codex', run: RUN1, python: 'x', app: { side: 'codex', ids: ['discord-ai-room@ai-room'], removed: ['discord-ai-room@ai-room'], failed: [], manual: false, confirm: null }, confirmed: {}, cleared: [], when: 'x' }))
    m4X = mark(); c4 = card(await n4X.call('dcroom_check', { step: 'plugin-out' }, T(96)))
    check('背景那一段留下了這一次的結果（拿掉了）：卡變成「好了」，「進度」和「面板說」的那一段都換成拿掉了、不再寫「正在背景拿掉」，提醒換成現在可以關閉或重開 Codex，不再自己查',
      c4.state === 'done' && c4.stateWord === '好了' && c4.poll === null && !warned(c4) && c4.notes.some(t => t.includes(FREE)) && rowOfX(c4) === SEEN && c4.say === sayOf([['這台的檔案', '拿掉了'], [APP, SEEN], TIDY]) && askedX(m4X).length === 0,
      { card: [c4.state, c4.stateWord, c4.say, c4.notes, c4.poll, rowOfX(c4)], askedX: askedX(m4X) })
    // 2. 完成後按「重新檢查」
    m4X = mark(); let re4 = await n4X.call('dcroom_read', { view: 'removal' }, T(96))
    check('移除做完、外掛資料夾不在了，再按「重新檢查」：還是那張「好了」的卡，說現在可以重開；不變成「卡住了」，不叫人重新安裝外掛，沒有「確定移除」的按鈕，也沒有去叫設定程式',
      re4.view === 'removal' && card(re4).state === 'done' && card(re4).stateWord === '好了' && card(re4).say === c4.say && rowOfX(card(re4)) === SEEN && card(re4).buttons.length === 0 && card(re4).poll === null &&
        card(re4).notes.some(t => t.includes(FREE)) && !JSON.stringify(card(re4)).includes(REINSTALL) && askedX(m4X).length === 0, { card: card(re4), askedX: askedX(m4X) })
    const tab4 = await n4X.call('dcroom_read', {}, T(96))
    check('外掛資料夾不在了，回「設定」那一格：照實說外掛的檔案已經不在 Codex 裡、這一頁不能再用，不說成「檔案讀不到，請重新安裝外掛」', card(tab4).say.includes('已經不在 Codex 裡') && card(tab4).say.includes('這一頁不能再用') && !card(tab4).say.includes('讀不到'), card(tab4).say)
    // 設定程式自己說拿掉了（那時候還問得到），之後外掛資料夾才不見：再按「重新檢查」一樣留著那張卡
    f4 = await begun(T(97), RUN1, process.pid, ans('done', 'Codex 外掛拿掉了，讀回 App 的清單確認過；重開 Codex 後就不見了。', { parts: [[APP, GONE], ['最後整理', '做完了']] }))
    m4X = mark(); re4 = await n4X.call('dcroom_read', { view: 'removal' }, T(97))
    check('設定程式說拿掉了之後外掛資料夾才不見，再按「重新檢查」：留著那張「好了」的卡和它的話，加一條現在可以重開；不叫人重新安裝，沒有去叫設定程式',
      f4.state === 'done' && card(re4).state === 'done' && card(re4).say === f4.say && rowOfX(card(re4)) === GONE && card(re4).notes.some(t => t.includes(FREE)) && !JSON.stringify(card(re4)).includes(REINSTALL) && askedX(m4X).length === 0, { f4: [f4.state, f4.say], card: card(re4), askedX: askedX(m4X) })
    // 3. 背景那一段結束了，沒有這一次的結果（上面那一份是別次移除的，不算）
    f4 = await begun(T(98), RUN2, dead); c4 = card(await n4X.call('dcroom_check', { step: 'plugin-out' }, T(98)))
    check('背景那一段結束了、沒有這一次的結果（別次移除留下的不算）：卡是「待確認」，不寫「好了」也不寫「正在移除」，說到 Codex 的外掛清單看、兩種情況各怎麼做，列進「要你做的事」；不叫人重新安裝，不再自己查',
      c4.state === 'stuck' && c4.stateWord === '待確認' && c4.poll === null && !warned(c4) && c4.say.startsWith('待確認') && c4.say.includes('到 Codex 的外掛清單看') && rowOfX(c4).startsWith('待確認') &&
        hand(c4).length === 1 && hand(c4)[0][0] === 'Codex 外掛' && hand(c4)[0][1].includes('不在就是拿掉了') && !JSON.stringify(c4).includes(REINSTALL), c4)
    re4 = await n4X.call('dcroom_read', { view: 'removal' }, T(98))
    check('「待確認」的卡再按「重新檢查」：還是那一張，不變成叫人重新安裝', card(re4).stateWord === '待確認' && card(re4).say === c4.say && !JSON.stringify(card(re4)).includes(REINSTALL), card(re4))
    // 4. 背景那一段每次都寫的那一張說這一次沒拿掉
    f4 = await begun(T(99), RUN3, dead); writeFileSync(endFile, JSON.stringify({ run: RUN3, state: 'failed', failed: ['x'], ids: ['discord-ai-room@ai-room'], when: 'x' }))
    c4 = card(await n4X.call('dcroom_check', { step: 'plugin-out' }, T(99)))
    check('背景那一段留下的結果說這一次沒拿掉：卡是「卡住了」，說沒有拿掉、到外掛清單怎麼做，列進「要你做的事」；「先別關閉」那一條收掉',
      c4.state === 'stuck' && c4.stateWord === '卡住了' && c4.poll === null && !warned(c4) && c4.say.includes('沒有把外掛從 Codex 拿掉') && rowOfX(c4).startsWith('要你動手') && hand(c4).length === 1 && hand(c4)[0][0] === 'Codex 外掛', c4)
    rmSync(endFile, { force: true }); rmSync(report, { force: true }); if (madeDay) { try { rmdirSync(day); rmdirSync(join(room, 'trash')) } catch {} }
    check('這支伺服器正常結束', (await n4X.close()) === 0)
  })

  // ── V. 討論室的 Python 不見了；下載的時限、收尾出錯、PowerShell 那條路 ──
  await section('V', async () => {
    const FETCH = 6000 // 兩種下載方式共用的時限；電腦忙的時候開一個程式就要半秒到一秒，留寬一點
    const n = start({ fetch: FETCH }); servers.push(n); await n.hello()
    const pyDir = join(room, 'python'), away = join(room, 'python-away')
    const J = T(51); writeFileSync(registry, JSON.stringify({ sessions: [{ side: 'codex', session: J, label: 'x' }] }))
    setSc(beginSc()); const r1 = await n.call('dcroom_read')
    setSc({ answers: { status: status(8, [C(8)]), 'check 8': c8(), 'do start': started(), 'check 8 watch': watching } }); const r8 = await n.call('dcroom_read', {}, J)
    renameSync(pyDir, away)
    try {
      let m = mark(), x = await act(n, r8, 'start', {}, J)
      check('按「啟動收件程式」時討論室的 Python 不見了：結果是「沒有做成」，不是「好了」；什麼都沒啟動', x.job.result.ok === false && since(m).every(q => q.kind === 'probe') && button(x.job.result, 'get-python')?.kind === 'do' && x.job.lines.length === 1, { result: x.job.result, lines: x.job.lines, keys: since(m).map(q => q.key) })
      setSc(beginSc()); m = mark(); x = await act(n, r1, 'begin')
      check('按「開始設定」時討論室的 Python 不見了：結果是「沒有做成」', x.job.result.ok === false && since(m).every(q => q.kind === 'probe') && button(x.job.result, 'get-python')?.kind === 'do', { result: x.job.result, keys: since(m).map(q => q.key) })
      // 移除、常駐小程式、狀態這三格沒有下載的按鈕：不能照搬「要幫你下載嗎？」（沒有地方可以回答），也不叫人去貼給 Codex
      const noPy = []
      for (const view of ['removal', 'manager', 'status']) {
        const c = card(await n.call('dcroom_read', { view }))
        if (!(c.say.includes('沒有能用的討論室 Python') && c.say.includes('「回設定」') && !c.say.includes('要幫你下載嗎') && c.buttons.length === 0 && !c.notes.some(t => t.includes('$dcroom-setup')))) noPy.push([view, c.say, c.notes])
      }
      check('沒有 Python 時看移除、常駐小程式、狀態：說設定程式跑不起來、看不到什麼、要下載按「回設定」；不問一個沒有按鈕可以回答的問題', noPy.length === 0, noPy)

      const get = async sc => { setSc(sc); const r = await n.call('dcroom_read'), m0 = mark(), t0 = Date.now(), x0 = await act(n, r, 'get-python'); return { x: x0, res: x0.job.result, ms: Date.now() - t0, rec: since(m0) } }
      let g = await get(fetchSc({ curl: { sleep: 30000 } }))
      check('下載太慢、時限內沒下完：直接說太慢，不再換另一種方式等一輪（整段不超過一個時限多一點）', g.res.ok === false && g.res.say.includes('太慢') && !g.rec.some(q => q.kind === 'powershell') && g.ms < FETCH + 3000 && card(g.res).say.includes('比較快的網路'), { ms: g.ms, res: g.res, kinds: g.rec.map(q => q.kind) })
      g = await get(fetchSc({ curl: { sleep: 2000, exit: 6 }, powershell: { sleep: 30000 } }))
      check('第一種方式失敗、換另一種：兩種共用一個時限（另一種只拿剩下的時間），不是各等一輪', g.res.ok === false && g.res.say.includes('連不上') && g.rec.some(q => q.kind === 'powershell') && g.ms < FETCH + 3000, { ms: g.ms, res: g.res })
      await sleep(300)
      check('下載等太久的兩支程式：時間到都被關掉', g.rec.filter(q => ['curl', 'powershell'].includes(q.kind)).every(q => !alive(q.pid)))
      const long = `無法解析遠端名稱: www.python.org\n${'~ '.repeat(300)}\n+ CategoryInfo : InvalidOperation\n+ FullyQualifiedErrorId : WebCmdletWebResponseException`
      g = await get(fetchSc({ curl: { exit: 6 }, powershell: { exit: 1, stderr: long } }))
      const psArgs = g.rec.find(q => q.kind === 'powershell').args.at(-1)
      check('PowerShell 那條路失敗、錯誤輸出很長：開頭那一行原因留在給 IT 看的那一段', g.res.raw.includes('PowerShell：') && g.res.raw.includes('無法解析遠端名稱'), g.res.raw)
      g = await get(fetchSc({ curl: { exit: 6 }, powershell: { exit: 1, stderr: '', stdout: '基礎連接已關閉: 無法建立 SSL/TLS 的信任關係\n' } }))
      check('PowerShell 的原因只印得出一般輸出時（受限語言模式）：一樣留得住', g.res.raw.includes('基礎連接已關閉'), g.res.raw)
      check('PowerShell 的指令：設編碼和 TLS 那兩句各自包起來（失敗就略過），下載失敗只印一行原因', /try \{ \[Console\]::OutputEncoding = \[Text\.Encoding\]::UTF8 \} catch \{\}/.test(psArgs) && /try \{ \[Net\.ServicePointManager\]::SecurityProtocol = [^}]+\} catch \{\}/.test(psArgs) && /try \{ Invoke-WebRequest [^}]+\} catch \{[^]*exit 1 \}$/.test(psArgs) && !psArgs.includes('python.org'), psArgs)
      let n0 = logText().length
      g = await get(fetchSc({}, { 'private-python': ans('stuck', '設定程式出錯了：PermissionError: python.txt 被別的程式鎖住。', { error: 'PermissionError' }, 1) }))
      check('收尾時設定程式自己出錯（回答裡沒有 private）：顯示它說的原因，結果是「不知道」，面板沒有當掉', g.res.ok === null && g.res.say.includes('PermissionError') && g.res.screen !== null && g.res.raw.includes('PermissionError') && !logText().slice(n0).includes('do-crashed') && card(g.res).say.includes('PermissionError') && button(g.res, 'get-python')?.label === '再試一次', g.res)
      g = await get(fetchSc({}, { 'private-python': ans('stuck', '這一份 Python 設定程式不收：標記對不上。', { private: { ok: false, why: 'not_ours' } }, 1) }))
      check('收尾時設定程式不收這一份 Python：結果是「沒有做成」，不能報成功', g.res.ok === false && g.res.say.includes('不收') && g.res.raw.includes('not_ours'), g.res)
      g = await get(fetchSc({}, { 'private-python': ans('stuck', '下載的 Python 檢查好了，但 python.txt 正在被別的程式使用，還沒換過去。再按「開始設定」。', { private: { ok: false, why: 'note_busy', tag: 'x' } }, 1, btn('begin', '開始設定', 'do', 'begin', '--side', 'codex')) }))
      check('收尾時 python.txt 正被使用、還沒換過去：結果是「開始了，還沒做完」，不報「做好了」；照設定程式說的接著按什麼', g.res.ok === null && g.res.pending === true && g.res.say.includes('正在被別的程式使用') && g.res.raw.includes('note_busy') && g.res.screen !== null, g.res)
      const folders = readdirSync(pyDir)
      check('每一次下載用自己的資料夾，裡面有認領檔', folders.length >= 5 && folders.every(f => existsSync(join(pyDir, f, '.ai-room-fetch'))), folders)
    } finally { rmSync(pyDir, { recursive: true, force: true }); renameSync(away, pyDir) }
    setSc(at(2, guildTodo))
    check('放回原本的 Python：照常', (await n.call('dcroom_read')).env.python.ok === true)
    check('這支伺服器正常結束', (await n.close()) === 0)
  })

  // ── W. 啟動的結果：照真的設定程式給的樣子。「不知道」不是失敗、「啟動方式」不是起來的證明、停了之後會不會回來、原始原因 ──
  await section('W', async () => {
    const n = start(); servers.push(n); await n.hello()
    const go = async (t, st, c8s = [c8(), watching], w = watching) => {
      writeFileSync(registry, JSON.stringify({ sessions: [{ side: 'codex', session: t, label: 'x' }] }))
      setSc({ answers: { status: status(8, [C(8)]), 'check 8': c8s, 'do start': st, 'check 8 watch': w } })
      const r0 = await n.call('dcroom_read', {}, t), x0 = await act(n, r0, 'start', {}, t)
      return { x: x0, res: x0.job.result, c: card(x0.job.result) }
    }
    const RAW = 'program task unknown: started as process 5100; its lock is not held yet'
    let g = await go(T(61), ans('waiting', '收件程式交給排程去啟動了，還沒看到它起來。', { started_by: 'task', start_tried: [tried('task', 'unknown', { why: 'started as process 5100; its lock is not held yet', pid: 5100, up: 'no' })], raw: RAW }, 8))
    check('交給排程、送出了還沒看到起來：這一步寫「還沒看到、不算失敗」；啟動方式那一列的名字就寫明不代表已經起來；整件不算失敗、卡在「等一下」', rowOf(g.c, TRY('工作排程器')).includes('不算失敗') && rowOf(g.c, ROUTE) === '交給 Windows 的工作排程器' && ROUTE.includes('不代表已經起來') && g.res.ok === true && g.c.state === 'waiting' && !g.c.rows.some(([l]) => l.includes('是誰帶起來的')), g.c)
    check('啟動還在等：沒成的那幾步的原始原因收在卡片的「詳細」，也跟著結果', g.c.raw === RAW && g.res.raw === RAW && !g.c.say.includes('process 5100'), { card: g.c.raw, result: g.res.raw })
    let r = await n.call('dcroom_check', { step: 8 }, T(61))
    check('之後自動檢查（那些回答不再帶原因）：還在等的時候，原始原因還在卡上', card(r).state === 'waiting' && card(r).raw === RAW && rowOf(card(r), ROUTE) === '交給 Windows 的工作排程器', card(r))
    const done8 = ans('done', '叫醒測試過了。', { collector_running: true, collecting: true, shortcut: true, wake_sent: true, delivered: true, read: true, woke: true }, 8)
    setSc({ answers: { status: status(8, [C(8)]), 'check 8': done8 } }); r = await n.call('dcroom_check', { step: 8 }, T(61))
    check('這一步好了之後：先前沒成的原因不再掛在卡上', card(r).raw === null, card(r))
    const RAW3 = 'program task no: the task is disabled; program shell no: explorer.exe is not there; program direct no: PermissionError: [WinError 5]'
    g = await go(T(62), ans('stuck', '收件程式沒有啟動起來。', { start_tried: [tried('task', 'no', { why: 'the task is disabled', up: 'no' }), tried('shell', 'no', { why: 'explorer.exe is not there', up: 'no' }), tried('direct', 'no', { why: 'PermissionError: [WinError 5]', up: 'no' })], raw: RAW3 }, 8, startBtn('再啟動一次')))
    check('三種方式都沒帶起來、卡住：結果是「沒有做成」，三步各一列，原始原因在卡片和結果的「詳細」，沒有「啟動方式」那一列', g.res.ok === false && g.c.state === 'stuck' && [TRY('工作排程器'), TRY('「啟動」資料夾的捷徑'), TRY('在 Codex 底下直接啟動')].every(l => rowOf(g.c, l) === '這一步沒有帶起來') && g.c.raw === RAW3 && g.res.raw === RAW3 && !g.c.rows.some(([l]) => l === ROUTE), g.c)
    const UNK = 'Codex 的收件程式這次是誰帶起來的看不出來（排程、捷徑或別的程式都有可能）：Codex 關掉時它會不會跟著停，這裡不能確定。'
    g = await go(T(63), ans('done', '收件程式啟動了。', { started_by: 'unknown', started_say: UNK, start_tried: [tried('task', 'no', { why: 'its lock is held by process 6200, not the one this step started', up: 'yes' }), tried('shell', 'unknown', { why: 'its lock is held by a process that cannot be told', pid: 6100, up: 'yes' })] }, 8))
    check('程式在跑、看不出是誰帶的：這一步寫「看不出是不是這一步帶起來的（不算失敗）」；握著鎖的是別的程序的那一步寫「不是這一步帶起來的」；啟動方式寫「看不出來」，提醒用設定程式的原話', rowOf(g.c, TRY('「啟動」資料夾的捷徑')).startsWith('程式在跑') && rowOf(g.c, TRY('「啟動」資料夾的捷徑')).includes('不算失敗') && rowOf(g.c, TRY('工作排程器')).startsWith('不是這一步帶起來的') && rowOf(g.c, ROUTE) === '看不出來' && g.c.notes.includes(UNK) && g.res.ok === true, g.c)
    g = await go(T(64), ans('done', '收件程式啟動了。', { started_by: 'direct', start_tried: [tried('direct', 'unknown', { why: 'started as process 7000; its lock is not held yet', pid: 7000, up: 'unknown' })] }, 8))
    const words = JSON.stringify([g.c.notes, g.c.say, g.c.todo])
    check('設定程式沒寫那一句、也沒說停了之後怎樣（舊一點的）：面板只說不能確定，不叫人去按這張卡上沒有的按鈕', g.c.notes.some(x => x.includes('直接啟動') && x.includes('不能確定')) && !words.includes('看這台的狀態') && !button(g.res, 'open-status') && (code.match(/看這台的狀態/g) ?? []).length === 1, g.c.notes)
    check('直接啟動、那時候還沒看到起來：一樣不寫成失敗', rowOf(g.c, TRY('在 Codex 底下直接啟動')).includes('不算失敗') && rowOf(g.c, ROUTE).includes('Codex 關掉它會跟著停'), g.c.rows)
    g = await go(T(65), started({ comes_back: { task: 'unknown', shortcut: 'other' } }))
    check('停了之後會不會回來：捷徑啟動的是另一個程式（other）寫明「不會啟動這一個」，排程查不到就寫查不到', rowOf(g.c, '收件程式停了之後：下次登入 Windows 會不會自己啟動').includes('另一個程式') && rowOf(g.c, '收件程式停了之後：工作排程器會不會叫它起來') === '查不到' && !g.c.rows.some(([l]) => l.includes('Codex 的收件程式會不會')), g.c.rows)
    // 常駐小程式（Codex 這一邊的）：沒有自己的捷徑，多一項「Codex 的收件程式會不會叫它起來」
    const HSAY = '常駐小程式這次是在 Codex 裡直接啟動的：Codex 關掉時它會跟著停。Codex 的收件程式在跑時，約 5 分鐘內會把它叫起來；下次登入 Windows 時會自己啟動。'
    const moved = (state, more = {}) => ans(state, state === 'done' ? '常駐小程式搬好了。' : '常駐小程式還沒起來。', { rows: [['設定在哪一邊', 'Codex']], confirmed: true, start_tried: [{ what: 'helper', side: 'codex', by: 'task', result: 'no', why: 'no task covers the helper', pid: null, up: 'no' }, { what: 'helper', side: 'codex', by: 'direct', result: 'unknown', why: 'started as process 8100; its lock is not held yet', pid: 8100, up: 'no' }], ...more })
    const pickSc = confirmAns => ({ answers: { manager: ans('todo', '常駐小程式現在在 Claude 那一邊跑。', { rows: [['設定在哪一邊', 'Claude']], choices }), 'manager codex': ans('blocked', '要把常駐小程式搬到 Codex 這邊嗎？', { rows: [], confirmed: false, choices }, null, btn('helper-confirm', '確定搬到這邊', 'manager', '--to', 'codex', '--side', 'codex', '--confirm', '--mark', 'abc123')), 'manager codex confirm': confirmAns } })
    const move = async confirmAns => { setSc(pickSc(confirmAns)); let v = await n.call('dcroom_read', { view: 'manager' }); v = await n.call('dcroom_read', button(v, 'helper-here').call.args); return (await act(n, v, 'helper-confirm')).job.result }
    let h = await move(moved('done', { helper_started_by: 'direct', comes_back: { task: 'no', shortcut: 'yes', collector: 'yes' }, started_say: HSAY }))
    check('常駐小程式直接啟動：三項「停了之後」各一列（含 Codex 的收件程式會不會叫它起來），說的是常駐小程式；提醒用設定程式的原話', rowOf(card(h), '常駐小程式停了之後：Codex 的收件程式會不會叫它起來').startsWith('會') && rowOf(card(h), '常駐小程式停了之後：工作排程器會不會叫它起來').startsWith('不會') && rowOf(card(h), '常駐小程式停了之後：下次登入 Windows 會不會自己啟動') === '會' && rowOf(card(h), '常駐小程式這次的啟動方式（不代表已經起來）').includes('直接啟動') && card(h).notes.includes(HSAY) && rowOf(card(h), '啟動時試過（常駐小程式）：在 Codex 底下直接啟動').includes('不算失敗'), card(h))
    const HRAW = 'helper task no: no task covers the helper; helper direct unknown: started as process 8100; its lock is not held yet'
    h = await move(moved('waiting', { helper_started_by: 'direct', comes_back: { task: 'no', shortcut: 'no', collector: 'unknown' }, started_say: HSAY, raw: HRAW }))
    check('常駐小程式那一格、啟動還在等：原始原因收在這一格的「詳細」', h.screen.slot === 'manager' && card(h).state === 'waiting' && card(h).raw === HRAW && rowOf(card(h), '常駐小程式停了之後：Codex 的收件程式會不會叫它起來') === '查不到', card(h))
    check('這支伺服器正常結束', (await n.close()) === 0)
  })

  // ── X. 掛勾：「沒有載入」要跟信任一起看；資料夾看得了、Codex 卻問不到時，原因要看得到 ──
  await section('X', async () => {
    const n = start(); servers.push(n); await n.hello()
    const EV = ['PostToolUse', 'Stop', 'Interrupt'], each = v => Object.fromEntries(EV.map(e => [e, v]))
    const hk = (enabled, trust, why = '', given = true) => ({ codex_hooks: each(enabled === 'missing' ? 'missing' : enabled === 'no' ? 'disabled' : enabled === 'yes' && trust !== 'missing' ? trust : 'unknown'), codex_hooks_enabled: each(enabled), codex_hooks_trust: each(trust), codex_hooks_project: { path: given ? proj : home, given, found: true, why } })
    const look = async (facts, meta = sb(projUri)) => { setSc(at(2, guildTodo, {}, facts)); return (await n.call('dcroom_read', {}, A, meta)).hooks }
    let h = await look(hk('missing', 'trusted'))
    check('這個專案沒有載入掛勾、Codex 裡卻有（信任查得到）：「本專案有啟用」是「不是」，原因寫明是這個專案把掛勾關掉了；「已信任」照樣是「是」', h.enabled.ok === false && h.enabled.why.includes('這個專案把掛勾（或這個外掛）關掉了') && h.enabled.why.includes('回合結束後待命') && !/Stop|PostToolUse/.test(h.enabled.why) && h.trusted.ok === true && h.events.every(e => e.word.includes('沒有載入')), h)
    h = await look(hk('missing', 'missing'))
    check('這個專案和 Codex 裡都沒有這些掛勾：原因寫 Codex 裡找不到（不說成專案關掉的）；「已信任」是「沒查到」', h.enabled.ok === false && h.enabled.why.includes('Codex 裡找不到') && !h.enabled.why.includes('關掉了') && h.trusted.ok === null && h.trusted.why.includes('找不到'), h)
    const W1 = "this folder lists none of the plugin's hooks, and their trust could not be asked: TimeoutExpired"
    h = await look(hk('missing', 'unknown', W1))
    check('這個專案沒有載入、信任那一問沒問到：仍是「不是」，但寫明分不出是哪一種；設定程式說的原因收在「詳細」', h.enabled.ok === false && h.enabled.why.includes('這次沒查到') && !h.enabled.why.includes('TimeoutExpired') && h.enabled.raw === W1 && h.trusted.ok === null && h.trusted.raw === W1, h)
    const W2 = 'no Codex program was found to ask'
    h = await look(hk('unknown', 'unknown', W2))
    check('專案資料夾看得了、Codex 卻問不到：兩格都是「沒查到」，白話說問不到 Codex，設定程式說的原因收在「詳細」（不是什麼都沒寫）', h.enabled.ok === null && h.enabled.why.includes('問不到 Codex') && h.enabled.raw === W2 && h.trusted.ok === null && h.trusted.raw === W2 && h.project.ok === true, h)
    for (const slow of ['finding the Codex program took too long', 'Codex could not be asked: TimeoutError', 'Codex could not be asked: TimeoutExpired: x']) {
      h = await look(hk('unknown', 'unknown', slow))
      check(`等太久沒有回答（${slow}）：說是電腦忙、不代表壞了、等一下重新檢查，不說成問不到 Codex`, h.enabled.ok === null && h.trusted.ok === null && [h.enabled.why, h.trusted.why].every(w => w.includes('不代表掛勾壞了') && w.includes('重新檢查') && !w.includes('問不到 Codex')) && h.trusted.raw === slow, h)
    }
    h = await look(hk('yes', 'trusted'))
    check('都讀到了：兩格都是「是」，沒有多出來的「詳細」', h.enabled.ok === true && h.trusted.ok === true && !('raw' in h.enabled) && !('raw' in h.trusted), h)
    h = await look({ ...hk('yes', 'trusted'), codex_hooks_enabled: { PostToolUse: 'yes', Stop: 'no', Interrupt: 'missing' }, codex_hooks: { PostToolUse: 'trusted', Stop: 'disabled', Interrupt: 'missing' } })
    check('一個掛勾被關掉、另一個沒有載入：兩件事都說，各說各的是哪一個', h.enabled.ok === false && h.enabled.why.includes('停用了：回合結束後待命') && h.enabled.why.includes('處理取消') && h.enabled.why.includes('掛勾 → discord-ai-room'), h)
    h = await look({ ...hk('yes', 'trusted'), codex_hooks_enabled: { PostToolUse: 'yes', Stop: 'yes', Interrupt: 'missing' }, codex_hooks_trust: { PostToolUse: 'trusted', Stop: 'trusted', Interrupt: 'missing' }, codex_hooks: { PostToolUse: 'trusted', Stop: 'trusted', Interrupt: 'missing' } })
    check('其他掛勾已信任、有一個在 Codex 裡找不到：「已信任」是「沒查到」，說的是找不到（不是問不到）；「本專案有啟用」說 Codex 裡找不到那一個', h.trusted.ok === null && h.trusted.why.includes('找不到') && !h.trusted.why.includes('查不到信任狀態') && h.enabled.ok === false && h.enabled.why.includes('Codex 裡找不到') && h.enabled.why.includes('處理取消'), h)
    h = await look(hk('unknown', 'unknown', W2, false), {})
    check('Codex 沒給專案資料夾、設定程式也問不到 Codex：「已信任」的原因一樣收在「詳細」；「本專案有啟用」仍是本專案未確認', h.trusted.ok === null && h.trusted.raw === W2 && h.enabled.ok === null && h.enabled.why.startsWith('本專案未確認'), h)
    check('這支伺服器正常結束', (await n.close()) === 0)
  })

  // ── Y. 之前沒測到的按鈕：加入自動重新啟動、機器人編號留著／拿掉、再查一次、改用新的機器人、清掉舊的斜線指令、再送一次測試、選名冊 ──
  await section('Y', async () => {
    const n = start(); servers.push(n); await n.hello()
    const sent = m0 => since(m0).filter(x => x.kind === 'setup').map(x => x.rest.join(' '))
    const HEX = '0123456789abcdef', RID = '111111111111111111'
    // 加入自動重新啟動（do keep）
    const fin = (action = null, more = {}) => ans('done', 'DC 平台設定好了。', { side: 'codex', finished: true, step: null, flow: 'first', checks: [], token_files: [], helper_rows: [['設定在哪一邊', '沒開']], keep_row: ['自動重新啟動', '開著；上次檢查 1 分鐘前'], legacy_left: null, ...more }, null, action)
    const keepBtn = btn('keep', '加入自動重新啟動', 'do', 'keep', '--side', 'codex')
    setSc({ answers: { status: [fin(keepBtn), fin()], 'do keep': ans('done', '這一邊加入自動重新啟動了：收件程式或常駐小程式停了，通常幾分鐘內會被叫起來（連續失敗時會久一點）。', { side: 'codex', keep: { state: 'ours' }, row: ['自動重新啟動', '開著；還沒檢查過'] }) } })
    let r = await n.call('dcroom_read'), m = mark(), x = await act(n, r, 'keep')
    check('加入自動重新啟動：設定完成的卡上有這顆、要先確認；說明寫明只是加入、不會啟動或重啟任何程式', button(r, 'keep')?.kind === 'do' && button(r, 'keep').call === null && button(r, 'keep').primary === true && x.plan.lines.some(l => l.includes('自動重新啟動')) && x.plan.lines.some(l => l.includes('不會啟動或重啟')), { buttons: card(r).buttons, lines: x.plan.lines })
    check('加入自動重新啟動：確定之後只跑那一條，接著重新看現況；做成了，那顆按鈕不再出現', sent(m).join() === `do keep --side codex,status --side codex --session ${A}` && x.job.result.ok === true && card(x.job.result).title === '設定完成' && !button(x.job.result, 'keep'), { sent: sent(m), card: card(x.job.result) })
    setSc({ answers: { status: fin(keepBtn), 'do keep': ans('stuck', '這台不能建排程（建排程時被拒絕，可能是這台的設定不允許）：只靠登入 Windows 時的捷徑。其他設定照常。', { side: 'codex', keep: { state: 'refused', why: 'create' }, row: ['自動重新啟動', '這台不能建排程'] }, null, keepBtn) } })
    r = await n.call('dcroom_read'); x = await act(n, r, 'keep')
    check('加入自動重新啟動沒做成：結果是「沒有做成」，設定程式的話照樣顯示，按鈕還在', x.job.result.ok === false && card(x.job.result).say.includes('不能建排程') && card(x.job.result).state === 'stuck' && button(x.job.result, 'keep')?.kind === 'do', card(x.job.result))

    // 機器人編號（另一邊的外掛拿掉之後留在設定檔裡的）：留著／拿掉，再查一次。說的話和按鈕名稱照抄真的設定程式
    const askArgs = ['do', 'relay-ask', '--side', 'codex', '--id', RID, '--mark', HEX]
    const askSay = q(`Claude 外掛從 App 拿掉了，config.json 的 relay_bots 還列著 ID ${RID}（Claude 那一邊的機器人）。把本機金鑰移到 trash 不會讓它在 Discord 失效；config.json 還列著它，它回應你的斜線指令（例如同一個機器人還在別台電腦跑）在這台電腦就算你下的。要從 config.json 拿掉，還是留著（改之前會先備份原檔到 trash）？`)
    const asking = ans('todo', askSay, { side: 'codex', finished: false, step: 2, flow: 'first', checks: [C(2)], token_files: [], relay_ask: [RID], also: btn('relay-ask-keep', '留著', ...askArgs, '--keep') }, null, btn('relay-ask-drop', q('從 config.json 拿掉'), ...askArgs, '--drop'))
    setSc({ answers: { status: [asking, status(2, [C(2)])], 'check 2': guildTodo, 'do relay-ask': status(2, [C(2)]) } })
    m = mark(); r = await n.call('dcroom_read')
    check('設定程式先問機器人編號：現況那一次之後不往下檢查；兩顆按鈕都要先確認', sent(m).join() === `status --side codex --session ${A}` && card(r).step === null && card(r).say === askSay && ['relay-ask-drop', 'relay-ask-keep'].every(b => button(r, b)?.kind === 'do' && button(r, b).call === null) && button(r, 'relay-ask-drop').primary === true, card(r))
    m = mark(); x = await act(n, r, 'relay-ask-keep')
    check('機器人編號留著：說明寫出是哪個編號、設定檔不動；確定之後帶著設定程式給的編號和記號，只跑一次', x.plan.lines[0].includes(RID) && x.plan.lines.some(l => l.includes('不動')) && !x.plan.lines.some(l => /config\.json|relay_bots/.test(l)) && sent(m)[0] === `do relay-ask --side codex --id ${RID} --mark ${HEX} --keep` && sent(m).filter(c => c.startsWith('do ')).length === 1, { lines: x.plan.lines, sent: sent(m) })
    check('留著之後設定程式回的是現況：面板照平常那樣從現況往下看，卡是第 2 步自己的卡（不是一句「做到第 2 步」）', x.job.result.ok === true && card(x.job.result).step === 2 && card(x.job.result).say.includes('哪個 Discord 伺服器') && !!button(x.job.result, 'link-guild') && sent(m).slice(1).join() === `status --side codex --session ${A},check --step 2 --side codex`, { card: card(x.job.result), sent: sent(m) })
    const againBtn = btn('relay-check', '再查一次', 'do', 'relay-check', '--side', 'codex')
    const pending = ans('todo', q('已經從 config.json 的 relay_bots 拿掉了。Codex 的收件程式還沒換用新的設定，等一下按「再查一次」。'), { side: 'codex', stay: true, keep: [], collectors_behind: [], collectors_pending: ['codex'], remove: ['設定檔裡的機器人編號', RID] }, null, againBtn)
    setSc({ answers: { status: [asking, status(2, [C(2)])], 'check 2': guildTodo, 'do relay-ask': pending, 'do relay-check': status(2, [C(2)]) } })
    r = await n.call('dcroom_read'); m = mark(); x = await act(n, r, 'relay-ask-drop')
    check('從設定檔拿掉：說明寫出是哪個編號、會先備份；確定之後帶 --drop，只跑一次', x.plan.lines[0].includes(RID) && x.plan.lines.some(l => l.includes('備份')) && sent(m).join() === `do relay-ask --side codex --id ${RID} --mark ${HEX} --drop`, { lines: x.plan.lines, sent: sent(m) })
    check('拿掉了、收件程式還沒換用新的設定：卡留在這一件事上，給「再查一次」（也要先確認）', x.job.result.ok === true && card(x.job.result).state === 'todo' && card(x.job.result).step === null && button(x.job.result, 'relay-check')?.kind === 'do' && !button(x.job.result, 'relay-ask-drop'), card(x.job.result))
    m = mark(); x = await act(n, x.job.result, 'relay-check')
    check('再查一次：只是查；確定之後跑那一條，好了就回到平常的步驟', x.plan.lines.some(l => l.includes('不改')) && sent(m)[0] === 'do relay-check --side codex' && sent(m).filter(c => c.startsWith('do ')).length === 1 && x.job.result.ok === true && card(x.job.result).step === 2, { lines: x.plan.lines, sent: sent(m), card: card(x.job.result) })

    // 改用新的機器人（設定檔裡這一邊寫的是另一個機器人）
    const chanTodo = ans('todo', '還沒有頻道。', {}, 6, btn('channel', '建 #ai-room 頻道', 'do', 'channel', '--side', 'codex'))
    const switchSay = q('共用設定（config.json）裡 Codex 這一邊寫的是機器人 222222222222222222，剛驗證的金鑰卻是機器人 333333333333333333 的。收件程式會照 config.json 用 222222222222222222。要改用 333333333333333333 就按「改用新的機器人」：config.json 和你的金鑰檔都不改，你的選擇記在 sides.json，移除這一邊時就回到 config.json 寫的。要繼續用 222222222222222222，就在金鑰視窗改貼 222222222222222222 的金鑰。')
    setSc(at(6, ans('todo', switchSay, { bot_in_use: '222222222222222222' }, 6, btn('switch-bot', '改用新的機器人', 'do', 'switch-bot', '--side', 'codex', '--from', HEX)), { 'do switch-bot': chanTodo }))
    r = await n.call('dcroom_read'); m = mark(); x = await act(n, r, 'switch-bot')
    check('改用新的機器人：要先確認，說明寫明你的設定檔和金鑰檔都不改；確定之後帶著設定程式給的記號，接著照它回的那一步顯示', button(r, 'switch-bot')?.kind === 'do' && x.plan.lines.some(l => l.includes('都不改')) && !x.plan.lines.some(l => /config\.json|sides\.json/.test(l)) && sent(m).join() === `do switch-bot --side codex --from ${HEX}` && x.job.result.ok === true && card(x.job.result).step === 6 && !!button(x.job.result, 'channel') && !button(x.job.result, 'switch-bot'), { lines: x.plan.lines, sent: sent(m), card: card(x.job.result) })

    // 清掉舊的斜線指令（設定完成的卡、常駐小程式那一格都有）
    const tidy = btn('helper-tidy', '清掉舊的斜線指令', 'manager', '--tidy-commands', '--mark', HEX)
    setSc({ answers: { status: fin(null, { tidy_commands: tidy }), manager: ans('done', '常駐小程式沒開。', { rows: [['設定在哪一邊', '沒開']], choices: [], tidy_commands: tidy }), 'manager tidy-commands': ans('done', '舊的斜線指令清掉了（只刪記下編號的那幾個，機器人別的指令沒動）。', { side: 'codex', rows: [['設定在哪一邊', '沒開']] }) } })
    r = await n.call('dcroom_read'); const inManager = await n.call('dcroom_read', { view: 'manager' })
    m = mark(); x = button(r, 'helper-tidy')?.kind === 'do' ? await act(n, r, 'helper-tidy') : { plan: { lines: [] }, job: { result: null } } // 不是要先確認的按鈕：下面那一項就沒過，不往下按
    check('清掉舊的斜線指令：兩個地方都有這顆、都要先確認；確定之後帶著設定程式給的記號，結果留在常駐小程式那一格', button(r, 'helper-tidy')?.kind === 'do' && button(inManager, 'helper-tidy')?.kind === 'do' && x.plan.lines.some(l => l.includes('已經沒有人回答的斜線指令')) && x.plan.lines.some(l => l.includes('別的都不動')) && sent(m).join() === `manager --tidy-commands --mark ${HEX}` && x.job.result?.ok === true && x.job.result.screen.slot === 'manager' && card(x.job.result).say.includes('清掉了'), { lines: x.plan.lines, sent: sent(m), result: x.job.result, kind: button(r, 'helper-tidy')?.kind })
    check('清掉舊的斜線指令的代號拿去當「只看」的選項：擋', !!(await n.call('dcroom_read', { view: 'manager', pick: button(inManager, 'helper-tidy').id })).refused)

    // 再送一次測試（wake-again 帶 --resend 和那一次的編號；refresh-again 沒有編號時帶 --again）
    const J = T(71); writeFileSync(registry, JSON.stringify({ sessions: [{ side: 'codex', session: J, label: 'x' }] }))
    const wokeNot = (action) => ans('stuck', '叫醒測試送出了，這個對話沒有醒來。', { collector_running: true, collecting: true, shortcut: true, wake_sent: true, delivered: true, read: true, woke: false }, 8, action)
    const again = ans('waiting', '測試又送了一次，等這個對話醒來。', { collector_running: true, collecting: true, shortcut: true, wake_sent: true, delivered: false, read: false, woke: false }, 8)
    for (const [name, label, more, key] of [['wake-again', '再送一次測試', ['--resend', HEX], 'check 8 resend'], ['refresh-again', '再送一次', ['--again'], 'check 8 again']]) {
      setSc({ answers: { status: status(8, [C(8)]), 'check 8': wokeNot(btn(name, label, 'check', '--step', '8', '--side', 'codex', ...more)), [key]: again } })
      m = mark(); r = await n.call('dcroom_read', {}, J)
      const before = sent(m); m = mark(); x = button(r, name)?.kind === 'do' ? await act(n, r, name, {}, J) : { plan: { lines: [] }, job: { result: null } } // 不是要先確認的按鈕：下面那一項就沒過，不往下按
      check(`${label}（${name}）：是會再送一則訊息的按鈕，要先確認（重新檢查時不會自己送）；確定之後照設定程式給的那一條跑一次`, button(r, name)?.kind === 'do' && button(r, name).call === null && !before.some(c => c.includes('--resend') || c.includes('--again')) && x.plan.lines.some(l => l.includes('再送一則測試訊息')) && sent(m)[0] === `check --step 8 --side codex ${more.join(' ')}` && sent(m).filter(c => c.includes(more[0])).length === 1 && x.job.result?.ok === true && card(x.job.result).state === 'waiting', { before, sent: sent(m), kind: button(r, name)?.kind })
    }

    // 選名冊：#ai-room 裡已經有「名冊」討論串
    const TH = '423456789012345678', TH2 = '523456789012345678', link = t => `https://discord.com/channels/${G}/${t}`
    const offer = ans('todo', `#ai-room 裡已經有一串「名冊」（${link(TH)}，機器人 999999999999999999 開的，可能是另一台電腦設定的）。是這個房間的名冊，就按「用這個名冊」，兩台會看同一份名冊；不是的話，貼你要用的那串連結。`, { guild: G, channel: CH, roster_pick: [{ id: TH, by: '999999999999999999', link: link(TH) }] }, 6, btn('roster-use', '用這個名冊', 'do', 'channel', '--side', 'codex', '--channel-id', TH))
    const made = ans('todo', '頻道和名冊都好了。到 #ai-room 打 !我。', { guild: G, channel: CH, roster: TH }, 6, btn('check-6', '再檢查', 'check', '--step', '6', '--side', 'codex'))
    setSc(at(6, offer, { 'do channel': made })); r = await n.call('dcroom_read')
    check('選名冊：設定程式給的「用這個名冊」和貼連結用的那一顆，名字不一樣（不會兩顆都叫「用這個名冊」）；都要先確認', button(r, 'roster-use')?.label === '用這個名冊' && button(r, 'roster-use').kind === 'do' && button(r, 'use-channel')?.kind === 'do' && button(r, 'use-channel').label !== '用這個名冊' && button(r, 'use-channel').ask.field === 'text' && button(r, 'use-channel').ask.label.includes('名冊') && new Set(card(r).buttons.map(b => b.label)).size === card(r).buttons.length, card(r).buttons)
    m = mark(); x = await act(n, r, 'roster-use')
    check('用這個名冊：說明寫出是哪一串、不會再建新的；確定之後帶著設定程式給的那一串的編號', x.plan.lines[0].includes(TH) && x.plan.lines.some(l => l.includes('不會再建')) && sent(m).join() === `do channel --side codex --channel-id ${TH}` && x.job.result.ok === true && rowOf(card(x.job.result), '名冊討論串') === TH, { lines: x.plan.lines, sent: sent(m) })
    setSc(at(6, offer, { 'do channel': made })); r = await n.call('dcroom_read'); m = mark(); x = await act(n, r, 'use-channel', { text: `<${link(TH2)}>` })
    check('貼自己要用的那一串：只取出編號交給設定程式', x.plan.lines[0].includes(TH2) && sent(m).join() === `do channel --channel-id=${TH2} --in-guild=${G} --side codex`, { lines: x.plan.lines, sent: sent(m) })
    check('貼的不是連結：擋，不執行', typeof (await n.call('dcroom_plan', { action: button((await n.call('dcroom_read')), 'use-channel').id, text: '名冊' })).refused === 'string')
    const unsure = ans('stuck', `待確認：#ai-room 裡封存的討論串沒有讀完（HTTP 500），不知道是不是已經有「名冊」，為了不多建一串，這一次什麼都沒建。已經有這個房間的名冊，就在 Discord 打開它，按右鍵「複製連結」貼過來；沒有的話，過一下再按「再查一次」。`, { guild: G, channel: CH, roster_pick: [], pending: { task: 'roster', why: 'incomplete' } }, 6, btn('roster-look', '再查一次', 'do', 'channel', '--side', 'codex'))
    setSc(at(6, unsure, { 'do channel': made })); r = await n.call('dcroom_read'); m = mark(); x = await act(n, r, 'roster-look')
    check('名冊沒讀完：有「再查一次」和貼連結的那一格；再查一次確定之後只跑那一條', button(r, 'roster-look')?.kind === 'do' && !!button(r, 'use-channel') && x.plan.lines.some(l => l.includes('不會多建')) && sent(m).join() === 'do channel --side codex', { buttons: card(r).buttons.map(b => b.name), sent: sent(m) })
    check('這支伺服器正常結束', (await n.close()) === 0)
  })

  // ── Z. 做完的結果留到頁面說「顯示過了」為止；整件工作的總時限，頁面追多久照它 ──
  await section('Z', async () => {
    const n = start({ quick: 5000 }); servers.push(n); await n.hello() // 這支的 quick 很長：工作在「確定」那一次呼叫裡就做完
    setSc(beginSc()); let r = await n.call('dcroom_read')
    const d = await n.call('dcroom_do', { code: (await n.call('dcroom_plan', { action: button(r, 'begin').id })).code })
    check('工作在「確定」的回答裡就做完了', d.job.state === 'done' && d.job.result.ok === true, d.job)
    // 分頁剛好在這時候關掉：頁面沒拿到那個回答。重新打開時要看得到結果
    r = await n.call('dcroom_read')
    check('「確定」的回答頁面沒收到（分頁關了）：重新打開，做完的結果還帶著', r.job?.id === d.job.id && r.job.state === 'done' && r.job.result?.ok === true && r.job.result.screen !== null, r.job)
    const asked = await n.call('dcroom_job', { job: d.job.id })
    r = await n.call('dcroom_read')
    check('只是問進度（頁面還沒說顯示過了）：結果還是帶著', asked.job.state === 'done' && r.job?.id === d.job.id, r.job)
    check('別的對話：看不到這個結果，也不能替它說「顯示過了」', (await n.call('dcroom_read', {}, B)).job === null && !!(await n.call('dcroom_job', { job: d.job.id, ack: true }, B)).refused && (await n.call('dcroom_read')).job?.id === d.job.id)
    check('ack 不是是或否：回錯誤', !!(await n.rpc('tools/call', { name: 'dcroom_job', arguments: { job: d.job.id, ack: 'yes' }, _meta: { threadId: A } })).error)
    const acked = await n.call('dcroom_job', { job: d.job.id, ack: true })
    r = await n.call('dcroom_read')
    check('頁面說這個工作編號的結果顯示過了：之後不再帶', acked.job.id === d.job.id && acked.job.state === 'done' && r.job === null, r.job)
    check('預設的時限：伺服器說追 12 分半（整件 12 分鐘加 30 秒），頁面自己備用的數字跟它一樣', d.job.followMs === 750000 && Number(/const JOB_MAX = (\d+)/.exec(readFileSync(join(src, 'page.html'), 'utf8'))?.[1]) === 750000 && /job: 720000, jobSpare: 30000/.test(code), d.job.followMs)
    check('這支伺服器正常結束', (await n.close()) === 0)

    const n2 = start({ quick: 100 }); servers.push(n2); await n2.hello()
    setSc(beginSc({ 'do begin': { a: ans('done', '放好了。', {}, 1), sleep: 1200 } })); r = await n2.call('dcroom_read')
    const run2 = await n2.call('dcroom_do', { code: (await n2.call('dcroom_plan', { action: button(r, 'begin').id })).code })
    const early = await n2.call('dcroom_job', { job: run2.job.id, ack: true })
    const fin2 = await waitJob(n2, run2.job, A, false)
    r = await n2.call('dcroom_read')
    check('還在跑的時候說「顯示過了」不算：做完之後結果照樣帶著', run2.job.state === 'running' && early.job.state === 'running' && fin2.state === 'done' && r.job?.id === run2.job.id && r.job.result.ok === true, { early: early.job.state, job: r.job })
    check('這支伺服器正常結束', (await n2.close()) === 0)

    // 整件的總時限：每一步各自的時限加起來比它長，所以要另外管。（時間留給每一步的程式最多 0.8 秒啟動：電腦忙的時候開一個 Python 就要 0.3～0.5 秒）
    const LIMIT = 14000, SPARE = 900
    const n3 = start({ job: LIMIT, jobSpare: SPARE, spare: 200, quick: 100, wait: 1000 }); servers.push(n3); await n3.hello()
    const slowly = e => (Array.isArray(e) ? e.map(slowly) : e && typeof e === 'object' && !('state' in e) ? Object.fromEntries(Object.entries(e).map(([k, v]) => [k, slowly(v)])) : { a: e, sleep: 800 })
    const J = T(81), base = joinSc()
    setSc(base); r = await n3.call('dcroom_read', {}, J)
    setSc({ ...base, answers: { ...slowly(base.answers), 'do start': { a: started({ started_say: SAY }), sleep: 30000 } } }) // 前面每一步各 0.8 秒，電腦忙時也在總時限內做完；啟動那一步自己要 30 秒，一定跨過
    const m = mark(), x = await act(n3, r, 'join-and-start', { label: 'Codex-測試' }, J), rec = since(m)
    const t0 = Date.parse(x.job.startedAt), took = Date.parse(x.job.endedAt) - t0, late = rec.filter(c => c.at > t0 + LIMIT + 150)
    await sleep(300)
    check('每一步都慢的「登記並啟動」：整件在總時限加餘裕內結束，時限過了之後沒有再啟動任何程式', took <= LIMIT + SPARE && late.length === 0 && rec.some(c => c.key === 'do start'), { took, late: late.map(c => [c.key, c.at - t0]), keys: rec.map(c => c.key) })
    check('時限到的時候正在跑的那一步：被關掉，算「不知道有沒有做成」，登記不收回，卡上有「退出登記」', x.job.result.ok === null && x.job.result.rollback?.done === false && regHas(J) === true && !!button(x.job.result, 'leave-room') && rec.filter(c => c.kind === 'setup').every(c => !alive(c.pid)), x.job.result)
    check('伺服器告訴頁面追多久：就是總時限加餘裕', x.first.followMs === LIMIT + SPARE && x.job.followMs === LIMIT + SPARE, x.job.followMs)
    check('這支伺服器正常結束', (await n3.close()) === 0)

    // 啟動明確沒成、要收回登記的時候時間已經到上限：不拿剩下的一點點時間去跑「退出登記」，留按鈕給人按
    const n4 = start({ job: 9000, jobSpare: 900, spare: 5000, quick: 100, wait: 1000 }); servers.push(n4); await n4.hello()
    const K = T(82)
    setSc(joinSc()); r = await n4.call('dcroom_read', {}, K)
    setSc(joinSc({ 'do start': { a: ans('stuck', '收件程式沒有啟動起來。', {}, 8), sleep: 600 }, 'check 8': { registered: [c8(), { a: stopped, sleep: 3500 }], unregistered: first7 } }))
    const m4 = mark(), y = await act(n4, r, 'join-and-start', { label: 'Codex-測試' }, K), rec4 = since(m4)
    check('要收回登記時已經到時間上限：沒有再跑「退出登記」，登記留著，結果寫明沒有收回和為什麼，卡上有「退出登記」', y.job.result.ok === false && !rec4.some(c => c.key === 'leave-room') && rec4.some(c => c.key === 'do start') && regHas(K) === true && y.job.result.rollback?.done === false && y.job.result.rollback.why.includes('時間上限') && !!button(y.job.result, 'leave-room'), { result: y.job.result, keys: rec4.map(c => c.key) })
    check('這支伺服器正常結束', (await n4.close()) === 0)
  })

  // ── AA. python.txt 記著這台原本的 Python（已經設定好的電腦：先裝過 Claude 那一邊、或用舊裝法設定過的）──
  let ownFrom = 0, ownTo = 0
  await section('AA', async () => {
    const note = join(room, 'python.txt'), keptNote = readFileSync(note, 'utf8'), pyDir = join(room, 'python'), away = join(work, 'python-away-aa')
    const ownDir = join(work, 'own py 自己的 #1'), own = join(ownDir, 'python.exe'), own2Dir = join(work, 'own2'), own2 = join(own2Dir, 'python.exe')
    const tagNow = keptNote.trim().split('\\')[1]
    for (const d of [ownDir, own2Dir]) mkdirSync(d)
    for (const f of [own, own2]) writeFileSync(f, 'fake own python')
    const outside = q => ['probe', 'setup', 'cli'].includes(q.kind) && !same(dirname(dirname(q.exe)), pyDir)
    ownFrom = mark()
    const n = start(); servers.push(n); await n.hello()
    try {
      renameSync(pyDir, away) // 這台沒有討論室自己下載的那一份
      writeFileSync(note, own + '\r\n')
      setSc({ ownVersion: '3.12.4', ...at(2, guildTodo) })
      let m = mark(), r = await n.call('dcroom_read')
      check('python.txt 記著這台原本的 Python（路徑有空格、中文、#）、沒有討論室自己的那一份：照用它，不提下載，步驟沒鎖', r.env.python.ok === true && r.env.python.own === true && r.env.python.version === '3.12.4' && same(r.env.python.path, own) && r.screen.locked === false && !button(r, 'get-python') && card(r).step === 2, { python: r.env.python, card: card(r) })
      check('用原本的 Python：設定程式就是用它跑的（-I -B、從家目錄），沒有啟動別的 Python', since(m).some(q => q.kind === 'setup') && since(m).filter(q => ['probe', 'setup'].includes(q.kind)).every(q => same(q.exe, own) && same(q.cwd, home)) && since(m).filter(q => q.kind === 'setup').every(q => q.flags.join() === '-I,-B'), since(m).map(q => [q.kind, q.exe, q.flags]))
      check('用原本的 Python：python.txt 一個字都沒變，討論室裡沒有多出 python 資料夾', readFileSync(note, 'utf8') === own + '\r\n' && !existsSync(pyDir))
      check('用原本的 Python：掛勾那幾列照常查（不是「要等第 1 步做完」）', typeof r.hooks.later !== 'string' || r.hooks.later === '', r.hooks)
      m = mark(); r = await n.call('dcroom_read', { view: 'status' })
      check('用原本的 Python：狀態那一格也用它，不叫人去下載', since(m).filter(q => q.kind === 'setup').every(q => same(q.exe, own)) && since(m).some(q => q.kind === 'setup') && !card(r).say.includes('下載'), card(r))

      setSc({ ownVersion: '3.9.0', ...at(2, guildTodo) }); r = await n.call('dcroom_read')
      check('原本的 Python 是 3.9.0：剛好夠新，照用（不用跟下載的那一版一樣）', r.env.python.ok === true && r.env.python.own === true && r.env.python.version === '3.9.0' && pin.version !== '3.9.0', r.env.python)
      setSc({ ownVersion: '3.8.10', ...at(2, guildTodo) }); m = mark(); r = await n.call('dcroom_read')
      check('原本的 Python 太舊（3.8）：不用它；說是原本那一份不能用、是哪一份，提下載', r.env.python.ok === null && r.env.python.own === true && r.env.python.broken === true && r.screen.locked === true && button(r, 'get-python')?.kind === 'do' && card(r).say.includes(own) && card(r).say.includes('原本'), { python: r.env.python, card: card(r) })
      check('原本的 Python 不能用：下載前先講明 Claude 和 Codex 兩邊都會改用新的，原本的不會被動到；沒有拿它跑設定程式', card(r).say.includes('兩邊') && card(r).say.includes('不會被動到') && card(r).todo.includes('取代') && !since(m).some(q => q.kind === 'setup'), card(r))
      const plan = await n.call('dcroom_plan', { action: button(r, 'get-python').id })
      check('原本的 Python 不能用：按下載前列出的說明也多一行「兩邊都會改用新的這一份」', plan.lines.some(l => l.includes('兩邊都會改用')), plan.lines)
      check('原本的 Python 不能用：python.txt 還是沒動（只有按了下載、下載好才會換）', readFileSync(note, 'utf8') === own + '\r\n')
      setSc({ ownProbe: 'missing', ...at(2, guildTodo) }); r = await n.call('dcroom_read')
      check('原本的 Python 少了討論室要用的部分：不用它，提下載', r.env.python.ok === null && r.env.python.own === true && r.env.python.raw.includes('ssl') && !!button(r, 'get-python'), r.env.python)
      setSc({ ownProbe: 'other', ...at(2, guildTodo) }); r = await n.call('dcroom_read')
      check('原本的 Python 回答的不是它自己：不用它', r.env.python.ok === null && r.env.python.own === true, r.env.python)
      setSc({ ownProbe: 'crash', ...at(2, guildTodo) }); r = await n.call('dcroom_read')
      check('原本的 Python 跑不起來：不用它，帶原因', r.env.python.ok === null && r.env.python.own === true && r.env.python.raw.includes('0xc0000135'), r.env.python)

      setSc(at(2, guildTodo)); renameSync(own, own + '.gone'); m = mark(); r = await n.call('dcroom_read')
      check('python.txt 記的那個檔不在了：說它不在了、提下載；沒有啟動任何程式', r.env.python.ok === null && r.env.python.own === true && r.env.python.raw.includes('不在了') && !!button(r, 'get-python') && since(m).length === 0, { python: r.env.python, ran: since(m).map(q => q.kind) })
      renameSync(own + '.gone', own); r = await n.call('dcroom_read')
      check('那個檔回來了：「重新檢查」就又用它', r.env.python.ok === true && r.env.python.own === true, r.env.python)

      // 「重新檢查」每次都重讀 python.txt，不沿用上一次記的那一份
      writeFileSync(note, own2 + '\n'); setSc({ ownVersion: '3.11.9', ...at(2, guildTodo) }); m = mark(); r = await n.call('dcroom_read')
      check('python.txt 改記另一個 Python：「重新檢查」重讀，改用新記的那一個', r.env.python.ok === true && same(r.env.python.path, own2) && r.env.python.version === '3.11.9' && since(m).filter(q => ['probe', 'setup'].includes(q.kind)).every(q => same(q.exe, own2)), r.env.python)
      writeFileSync(note, `${own}\r\n${own2}\r\n`); r = await n.call('dcroom_read')
      check('python.txt 有兩行：只認第一行（掛勾也只讀第一行）', r.env.python.ok === true && same(r.env.python.path, own), r.env.python)

      // 不試跑的：Microsoft Store 版、不是完整路徑的
      writeFileSync(note, 'C:\\Users\\someone\\AppData\\Local\\Microsoft\\WindowsApps\\python.exe\n'); m = mark(); r = await n.call('dcroom_read')
      check('python.txt 記的是 Microsoft Store 版的 Python：不試跑、不用它，提下載', r.env.python.ok === null && r.env.python.own === true && r.env.python.raw.includes('Microsoft Store') && since(m).length === 0 && !!button(r, 'get-python'), r.env.python)
      for (const [line, what] of [['python.exe', '只有檔名'], ['..\\own2\\python.exe', '相對路徑'], ['', '空的']]) {
        writeFileSync(note, line + '\n'); m = mark(); r = await n.call('dcroom_read')
        check(`python.txt 是${what}：不當成這台原本的 Python，不啟動任何程式（也不去找 PATH 上的）`, r.env.python.ok === false && !('own' in r.env.python) && since(m).length === 0 && button(r, 'get-python')?.label.startsWith('下載'), { python: r.env.python, ran: since(m).map(q => q.exe) })
      }
      rmSync(note); m = mark(); r = await n.call('dcroom_read')
      check('沒有 python.txt、也沒有討論室自己的那一份（全新的電腦）：跟以前一樣，問要不要下載；不去找 PATH 上的 Python', r.env.python.ok === false && card(r).say.includes('要幫你下載嗎') && since(m).length === 0, card(r))

      // 兩份都在：python.txt 記的那一份優先；它壞了才退到討論室自己的那一份
      renameSync(away, pyDir)
      writeFileSync(note, own + '\r\n'); setSc(at(2, guildTodo)); m = mark(); r = await n.call('dcroom_read')
      check('兩份都在、python.txt 記的是原本的：用原本的（掛勾用哪一份，面板就用哪一份）', r.env.python.ok === true && r.env.python.own === true && same(r.env.python.path, own) && since(m).filter(q => ['probe', 'setup'].includes(q.kind)).every(q => same(q.exe, own)), r.env.python)
      setSc({ ownProbe: 'crash', ...at(2, guildTodo) }); m = mark(); r = await n.call('dcroom_read')
      check('兩份都在、原本的壞了：退到討論室自己的那一份（照舊核對版本和標記），不提下載', r.env.python.ok === true && !('own' in r.env.python) && r.env.python.version === pin.version && !button(r, 'get-python') && since(m).filter(q => q.kind === 'setup').every(q => same(dirname(dirname(q.exe)), pyDir)) && readFileSync(note, 'utf8') === own + '\r\n', r.env.python)
      check('…而且照實說：面板暫用討論室自己的那一份，python.txt（掛勾讀的）還指著不能用的那一份（env.python.noted 是它的路徑）', same(r.env.python.noted?.path, own) && typeof r.env.python.noted.raw === 'string', r.env.python)
      m = mark(); r = await n.call('dcroom_read')
      check('…再按一次「重新檢查」：還是這樣說；只讀不寫（python.txt 一個字都沒變，沒有跑任何「做」的指令）', r.env.python.ok === true && same(r.env.python.noted?.path, own) && readFileSync(note, 'utf8') === own + '\r\n' && since(m).filter(q => q.kind === 'setup').every(q => q.rest[0] !== 'do'), { py: r.env.python, did: since(m).filter(q => q.kind === 'setup').map(q => q.rest.join(' ')) })
      setSc(at(2, guildTodo)); r = await n.call('dcroom_read')
      check('…原本那一份又能用了：回去用它，不再說掛勾指著不能用的', r.env.python.ok === true && r.env.python.own === true && !('noted' in r.env.python), r.env.python)
      // python.txt 用完整路徑記著討論室裡的那一份：它是討論室自己的，照舊要標記和版本都對，不當成「原本的」放寬
      writeFileSync(note, join(pyDir, tagNow, 'python.exe') + '\n'); setSc({ ownVersion: '3.12.4', ...at(2, guildTodo) }); r = await n.call('dcroom_read')
      check('python.txt 用完整路徑記著討論室裡的那一份：當成討論室自己的，不是「原本的」', r.env.python.ok === true && !('own' in r.env.python) && !('noted' in r.env.python) && r.env.python.version === pin.version, r.env.python)
      const marker = join(pyDir, tagNow, '.ai-room-python.json'), keptMarker = readFileSync(marker, 'utf8')
      writeFileSync(marker, JSON.stringify({ ...JSON.parse(keptMarker), ours: 'someone-else' }))
      try { r = await n.call('dcroom_read') } finally { writeFileSync(marker, keptMarker) }
      check('…它的標記不對：不因為 python.txt 用完整路徑記著就放行', r.env.python.ok !== true, r.env.python)
      check('這一段啟動過的討論室以外的 Python：只有 python.txt 記過的那兩個', since(ownFrom).filter(outside).length > 5 && since(ownFrom).filter(outside).every(q => same(q.exe, own) || same(q.exe, own2)), [...new Set(since(ownFrom).filter(outside).map(q => q.exe))])
    } finally {
      if (existsSync(away) && !existsSync(pyDir)) renameSync(away, pyDir)
      if (existsSync(own + '.gone')) renameSync(own + '.gone', own)
      writeFileSync(note, keptNote)
    }
    setSc(at(2, guildTodo)); const back = await n.call('dcroom_read')
    check('放回原樣：又是討論室自己的那一份', back.env.python.ok === true && !('own' in back.env.python) && back.env.python.version === pin.version, back.env.python)
    check('這支伺服器正常結束', (await n.close()) === 0)
    ownTo = mark()
  })

  // ── AB. 設定完成、討論室用的是這台原本的 Python：照常顯示，多一句提醒和一顆按鈕；按了才換，掛勾、開機捷徑、排程、收件程式一起 ──
  await section('AB', async () => {
    const note = join(room, 'python.txt'), keptNote = readFileSync(note, 'utf8'), pyDir = join(room, 'python'), away = join(work, 'python-away-ab'), tagNow = keptNote.trim().split('\\')[1]
    const ownDir = join(work, 'own-ab'), own = join(ownDir, 'python.exe')
    mkdirSync(ownDir); writeFileSync(own, 'fake own python')
    const sent = m0 => since(m0).filter(x => x.kind === 'setup').map(x => x.rest.join(' '))
    const fin = (more = {}, action = null) => ans('done', 'DC 平台設定好了。', { side: 'codex', finished: true, step: null, flow: 'first', checks: [], token_files: [], helper_rows: [['設定在哪一邊', '沒開']], keep_row: ['自動重新啟動', '開著；上次檢查 1 分鐘前'], legacy_left: null, ...more }, null, action)
    const ownFact = { python_own: { path: own, pin: pin.version } }
    const repointBtn = btn('repoint', '把這幾處也換過去', 'do', 'repoint', '--side', 'codex')
    const left = [['Codex 的開機捷徑', `還指著原本的 Python（${own}）`], ['Codex 的收件程式', `還在用原本的 Python（${own}），要再啟動一次才會改用討論室現在用的那一份`]]
    const moved = ans('done', '開機捷徑、排程和收件程式都看過了。Codex 的開機捷徑：換好了；自動重新啟動的排程：換好了；Codex 的收件程式：重新啟動好了，用新的這一份。', { side: 'codex', rows: [], left: [] })
    const partly = ans('waiting', '有幾處還沒換完，等一下再按一次。Codex 的開機捷徑：換好了；自動重新啟動的排程：換好了；Codex 的收件程式：已經請它結束，它還沒停下來；再按一次會把它啟動回來。', { side: 'codex', rows: [], left: left.slice(1) }, null, repointBtn)
    const adopt = { a: ans('done', 'Python 準備好了。', { private: { ok: true, why: 'adopted' } }, 1), fx: { adopt: true } }
    const busy = ans('stuck', 'python.txt 正在被別的程式使用，還沒換過去。再按「開始設定」。', { private: { ok: false, why: 'note_busy', tag: tagNow } }, 1, btn('begin', '開始設定', 'do', 'begin', '--side', 'codex'))
    const inRoom = q => same(dirname(dirname(q.exe)), pyDir)
    const from = mark()
    const n = start(); servers.push(n); await n.hello()
    try {
      // 1. 提醒和按鈕；按之前先列出會做什麼
      writeFileSync(note, own + '\r\n')
      setSc({ ownVersion: '3.12.4', answers: { status: [fin(ownFact), fin()], 'private-python': adopt, 'do repoint': moved } })
      let r = await n.call('dcroom_read')
      check('設定完成、用的是這台原本的 Python：照常是「設定完成」，多一句提醒（哪一份、換了不會動到它）和一顆「改用討論室自己的 Python」（要先確認）；不鎖步驟、不是下載那張卡', card(r).title === '設定完成' && r.screen.locked === false && card(r).notes.some(t => t.includes(own) && t.includes('不會被動到')) && button(r, 'switch-python')?.kind === 'do' && button(r, 'switch-python').call === null && !button(r, 'get-python'), card(r))
      let m = mark(), plan = await n.call('dcroom_plan', { action: button(r, 'switch-python').id })
      check('…按之前列出會做什麼：有現成的就用、沒有才下載；只改 python.txt；捷徑和排程只動設定自己放的、不新建；收件程式兩邊各重啟一次', plan.lines.some(l => l.includes(pin.version) && l.includes('直接用')) && plan.lines.some(l => l.includes('python.txt')) && plan.lines.some(l => l.includes('不會新建')) && plan.lines.some(l => l.includes('重新啟動一次') && l.includes('兩邊')), plan.lines)
      check('…只是列出來：python.txt 一個字都沒變，沒有啟動任何程式', readFileSync(note, 'utf8') === own + '\r\n' && since(m).length === 0, since(m).map(q => q.key))

      // 2. 這台已經有下載好、檢查過的一份：直接用它，不重新下載；python.txt 讀回來是它，才去換其餘幾處
      m = mark(); let x = await act(n, r, 'switch-python'), rec = since(m)
      check('按了、這台已經有討論室自己的那一份：不下載（沒有 curl、PowerShell、tar），用那一份自己跑收尾', !rec.some(q => ['curl', 'powershell', 'tar'].includes(q.kind)) && rec.filter(q => q.key === 'private-python').length === 1 && rec.find(q => q.key === 'private-python').rest.join(' ') === `private-python --tag ${tagNow} --side codex` && same(rec.find(q => q.key === 'private-python').exe, join(pyDir, tagNow, 'python.exe')), rec.map(q => [q.kind, q.key, q.exe]))
      check('…python.txt 換成討論室自己的那一份之後，才跑「把其餘幾處換過去」，而且是用新的那一份跑的；最後重新看現況', sent(m).join('|') === `private-python --tag ${tagNow} --side codex|do repoint --side codex|status --side codex --session ${A}` && inRoom(rec.find(q => q.key === 'do repoint')) && readFileSync(note, 'utf8') === `python\\${tagNow}\\python.exe\n`, { sent: sent(m), note: readFileSync(note, 'utf8') })
      check('…結果是「做好了」，一句話裡逐項列出每一處；卡回到「設定完成」，提醒和那顆按鈕都不見了', x.job.result.ok === true && !x.job.result.pending && x.job.result.say.includes('掛勾已經改用討論室自己的 Python') && x.job.result.say.includes('Codex 的收件程式：重新啟動好了') && card(x.job.result).title === '設定完成' && !button(x.job.result, 'switch-python') && !card(x.job.result).notes.some(t => t.includes('原本的 Python')), x.job.result)

      // 2b. 帳號名稱有中文的電腦：python.txt 裡的路徑文字跟磁碟上的不一樣（8.3 短名）。照磁碟上實際的位置認，不照文字認
      const alias = join(dirname(room), 'PYSHOR~1')
      try {
        writeFileSync(note, own + '\r\n')
        setSc({ ownVersion: '3.12.4', answers: { status: [fin(ownFact), fin()], 'private-python': { ...adopt, fx: { adopt: 'short' } }, 'do repoint': moved } })
        r = await n.call('dcroom_read'); m = mark(); x = await act(n, r, 'switch-python')
        check('python.txt 寫的是另一種寫法的路徑（文字上看不出在討論室的資料夾裡）：讀回來還是認得是那一份，接著換其餘幾處，結果是「做好了」', readFileSync(note, 'utf8') === `${alias}\\python.exe\r\n` && sent(m).some(t => t === 'do repoint --side codex') && x.job.result.ok === true && !x.job.result.say.includes('讀回'), { note: readFileSync(note, 'utf8'), sent: sent(m), result: x.job.result })
        r = await n.call('dcroom_read')
        check('…之後看現況：不當成這台原本的 Python，沒有那句提醒，也不再給「改用討論室自己的 Python」', r.env.python.ok === true && r.env.python.own !== true && !button(r, 'switch-python'), r.env.python)
      } finally { try { rmdirSync(alias) } catch {} }

      // 3. python.txt 正被使用、沒換成：不算做好了，其餘幾處都不動
      writeFileSync(note, own + '\r\n')
      setSc({ ownVersion: '3.12.4', answers: { status: fin(ownFact), 'private-python': busy, 'do repoint': moved } })
      r = await n.call('dcroom_read'); m = mark(); x = await act(n, r, 'switch-python')
      check('python.txt 正被使用、沒換成：結果是「開始了，還沒做完」，不是「做好了」；說再按一次、不會重新下載', x.job.result.ok === null && x.job.result.pending === true && x.job.result.say.includes('正在被使用') && x.job.result.say.includes('不會重新下載') && !x.job.result.say.includes('開始設定'), x.job.result)
      check('…開機捷徑、排程和收件程式都沒動（沒有跑「把其餘幾處換過去」）；python.txt 還是原本那一份；那顆按鈕還在', !sent(m).some(t => t.startsWith('do ')) && readFileSync(note, 'utf8') === own + '\r\n' && button(x.job.result, 'switch-python')?.kind === 'do', { sent: sent(m), card: card(x.job.result) })
      // 設定程式說換好了，讀回來卻不是：照讀到的算
      setSc({ ownVersion: '3.12.4', answers: { status: fin(ownFact), 'private-python': ans('done', 'Python 準備好了。', { private: { ok: true, why: 'adopted' } }, 1), 'do repoint': moved } })
      r = await n.call('dcroom_read'); m = mark(); x = await act(n, r, 'switch-python')
      check('設定程式說換好了、讀回 python.txt 卻還是原本那一份：結果是「沒有做成」，其餘幾處不動', x.job.result.ok === false && x.job.result.say.includes('讀回') && !sent(m).some(t => t.startsWith('do ')), { result: x.job.result, sent: sent(m) })
      setSc({ ownVersion: '3.12.4', answers: { status: fin(ownFact), 'private-python': ans('stuck', '這一份 Python 設定程式不收：標記對不上。', { private: { ok: false, why: 'not_ours' } }, 1), 'do repoint': moved } })
      r = await n.call('dcroom_read'); m = mark(); x = await act(n, r, 'switch-python')
      check('設定程式不收那一份：結果是「沒有做成」，帶它說的原因；其餘幾處不動', x.job.result.ok === false && x.job.result.say.includes('標記對不上') && !sent(m).some(t => t.startsWith('do ')) && readFileSync(note, 'utf8') === own + '\r\n', { result: x.job.result, sent: sent(m) })

      // 4. 有幾處還沒換完：不算做好了；現況列出是哪幾處，給「把這幾處也換過去」，再按一次只跑那一條
      setSc({ ownVersion: '3.12.4', answers: { status: [fin(ownFact), fin({ python_left: left.slice(1) }, repointBtn), fin()], 'private-python': adopt, 'do repoint': [partly, moved] } })
      r = await n.call('dcroom_read'); m = mark(); x = await act(n, r, 'switch-python')
      check('有一處還沒換完：結果是「開始了，還沒做完」，那一句話逐項列出每一處', x.job.result.ok === null && x.job.result.pending === true && x.job.result.say.includes('還沒換完') && x.job.result.say.includes('它還沒停下來') && x.job.result.say.includes('Codex 的開機捷徑：換好了'), x.job.result)
      const g = card(x.job.result).groups.find(t => t.title.includes('還沒跟著換'))
      check('…現況另外列出還沒跟著換的那幾處，按鈕是「把這幾處也換過去」（要先確認）', g?.rows.length === 1 && g.rows[0][0] === 'Codex 的收件程式' && button(x.job.result, 'repoint')?.kind === 'do' && button(x.job.result, 'repoint').call === null && button(x.job.result, 'repoint').primary === true && !button(x.job.result, 'switch-python'), card(x.job.result))
      plan = await n.call('dcroom_plan', { action: button(x.job.result, 'repoint').id })
      check('…那顆按鈕按之前也列出會做什麼，寫明 python.txt 不會改', plan.lines.some(l => l.includes('python.txt') && l.includes('不會改')) && plan.lines.some(l => l.includes('不會新建')), plan.lines)
      const noteNow = readFileSync(note, 'utf8')
      m = mark(); x = await act(n, x.job.result, 'repoint')
      check('…再按一次：只跑那一條和重新看現況；python.txt 沒有再動；這次都換好了，按鈕和那一組都不見了', sent(m).join('|') === `do repoint --side codex|status --side codex --session ${A}` && readFileSync(note, 'utf8') === noteNow && x.job.result.ok === true && !button(x.job.result, 'repoint') && !card(x.job.result).groups.some(t => t.title.includes('還沒跟著換')), { sent: sent(m), result: x.job.result })
      // 設定程式回「卡住」（掛勾用的 Python 不能用）：沒有做成
      setSc({ ownVersion: '3.12.4', answers: { status: [fin({ python_left: left }, repointBtn), fin({ python_left: left }, repointBtn)], 'do repoint': ans('stuck', '掛勾要用的 Python 現在不能用，捷徑、排程和收件程式都沒有動。先到第 1 步把它修好。', { side: 'codex', rows: [] }) } })
      r = await n.call('dcroom_read'); x = await act(n, r, 'repoint')
      check('「把這幾處也換過去」被設定程式擋下：結果是「沒有做成」，帶它說的原因', x.job.result.ok === false && x.job.result.say.includes('都沒有動'), x.job.result)

      // 4b. 這次呼叫剩的時間不夠設定程式把兩邊換完：不開始換（做到一半被時限結束掉，收件程式可能停著沒起來）
      const short = start({ job: 200000 }); servers.push(short); await short.hello()
      writeFileSync(note, own + '\r\n')
      setSc({ ownVersion: '3.12.4', answers: { status: [fin(ownFact), fin({ python_left: left }, repointBtn)], 'private-python': adopt, 'do repoint': moved } })
      r = await short.call('dcroom_read'); m = mark(); x = await act(short, r, 'switch-python')
      check('剩的時間不夠把其餘幾處換完：掛勾換了，其餘幾處這一次不動（沒有跑「把這幾處也換過去」）；結果是「開始了，還沒做完」，說按哪一顆接著換，那顆按鈕在', x.job.result.ok === null && x.job.result.pending === true && x.job.result.say.includes('時間不夠') && x.job.result.say.includes('把這幾處也換過去') && !sent(m).some(t => t.startsWith('do repoint')) && sent(m).some(t => t.startsWith('private-python')) && button(x.job.result, 'repoint')?.kind === 'do', { result: x.job.result, sent: sent(m) })
      await short.close?.()

      // 5. 這台還沒有討論室自己的那一份：下載、核對、解壓縮、試跑、收尾，再換其餘幾處
      renameSync(pyDir, away)
      writeFileSync(note, own + '\r\n')
      setSc({ ownVersion: '3.12.4', curl: { exit: 6 }, powershell: { exit: 1 }, answers: { status: fin(ownFact), 'private-python': adopt, 'do repoint': moved } })
      r = await n.call('dcroom_read'); m = mark(); x = await act(n, r, 'switch-python')
      check('沒有現成的、下載也沒成功：結果是「沒有做成」；python.txt 沒變，其餘幾處不動；卡還是「設定完成」，討論室照原本那一份繼續用', x.job.result.ok === false && x.job.result.say.includes('下載 Python 沒有成功') && readFileSync(note, 'utf8') === own + '\r\n' && !sent(m).some(t => t.startsWith('do ') || t.startsWith('private-python')) && card(x.job.result).title === '設定完成' && x.job.result.screen.locked === false && button(x.job.result, 'switch-python')?.kind === 'do', { result: x.job.result, sent: sent(m) })
      setSc({ ownVersion: '3.12.4', answers: { status: [fin(ownFact), fin()], 'private-python': adopt, 'do repoint': moved } })
      r = await n.call('dcroom_read'); m = mark(); x = await act(n, r, 'switch-python'); rec = since(m)
      const newTag = readFileSync(note, 'utf8').trim().split('\\')[1], pp = rec.find(q => q.key === 'private-python')
      check('沒有現成的：下載、解壓縮、試跑，用新下載的那一份自己跑收尾', rec.some(q => q.kind === 'curl') && rec.some(q => q.kind === 'tar') && rec.some(q => q.kind === 'probe' && inRoom(q)) && !!pp && inRoom(pp) && pp.rest[2] === newTag && newTag !== tagNow, rec.map(q => [q.kind, q.key]))
      check('…python.txt 換成新下載的那一份，接著換其餘幾處（用新的那一份跑）；結果是「做好了」', readFileSync(note, 'utf8') === `python\\${newTag}\\python.exe\n` && inRoom(rec.find(q => q.key === 'do repoint')) && rec.findIndex(q => q.key === 'do repoint') > rec.findIndex(q => q.key === 'private-python') && x.job.result.ok === true && x.job.result.say.includes('掛勾已經改用討論室自己的 Python'), { note: readFileSync(note, 'utf8'), result: x.job.result })
      check('這一段啟動過的討論室以外的 Python：只有 python.txt 記過的那一個', since(from).filter(q => ['probe', 'setup', 'cli'].includes(q.kind) && !inRoom(q)).every(q => same(q.exe, own)) && since(from).some(q => same(q.exe, own)), [...new Set(since(from).filter(q => !inRoom(q)).map(q => q.exe))])
    } finally {
      if (existsSync(away)) { rmSync(pyDir, { recursive: true, force: true }); renameSync(away, pyDir) }
      writeFileSync(note, keptNote)
    }
    setSc(at(2, guildTodo)); const back = await n.call('dcroom_read')
    check('放回原樣：又是討論室自己的那一份', back.env.python.ok === true && !('own' in back.env.python) && back.env.python.version === pin.version, back.env.python)
    check('這支伺服器正常結束', (await n.close()) === 0)
    ownTo = mark()
  })

  // ── Q. 整輪下來 ──
  const all = records(), py = [...all.slice(0, ownFrom), ...all.slice(ownTo)].filter(q => ['probe', 'setup', 'cli'].includes(q.kind)) // AA 那一段故意用討論室以外的 Python，它自己查過了
  check('啟動過的程式只有這幾種：討論室的 Python、curl、PowerShell、tar、explorer', all.every(q => ['probe', 'setup', 'cli', 'curl', 'powershell', 'tar', 'explorer'].includes(q.kind)), [...new Set(all.map(q => q.kind))])
  check('Python 一律是討論室自己的那一份（python.txt 記著這台原本的那一段另外查）、從家目錄跑；只有登記那一條（join-room）可以在專案資料夾跑', py.length > 100 && py.every(q => (same(q.cwd, home) || same(q.cwd, badHome) || same(q.cwd, storeHome) || (q.key === 'join-room' && same(q.cwd, proj))) && same(dirname(dirname(q.exe)), join(room, 'python'))) && py.some(q => q.key === 'join-room' && same(q.cwd, proj)), py.filter(q => !same(q.cwd, home) && !same(q.cwd, badHome) && !same(q.cwd, storeHome)).map(q => [q.key, q.cwd])) // P 段有兩台的家目錄不是 home：badHome（它的 Codex 自帶 Node 是壞的）、storeHome（只裝商店版 Codex）：各從自己的家目錄跑
  check('CODEX_THREAD_ID 只給登記和退出登記', all.every(q => (q.kind === 'cli') === (q.env.CODEX_THREAD_ID !== null)) && all.every(q => q.env.CODEX_THREAD_ID !== 'leaked-from-codex'))
  const setups = all.filter(q => q.kind === 'setup')
  check('AI_ROOM_SETUP_FRONT=panel：每一次跑設定程式都帶（它的話才會說「設定面板」）；登記、退出登記和其他程式都不帶，Codex 那邊剛好有的同名變數也不往下傳', setups.length > 100 && setups.every(q => q.env.AI_ROOM_SETUP_FRONT === 'panel') && all.filter(q => q.kind !== 'setup').every(q => q.env.AI_ROOM_SETUP_FRONT === null) && all.some(q => q.kind === 'cli') && ['status', 'room-status', 'check', 'do', 'manager', 'removal', 'private-python', 'plugin-out-result'].every(c => setups.some(q => q.rest[0] === c)),
    { bad: all.filter(q => (q.kind === 'setup') !== (q.env.AI_ROOM_SETUP_FRONT === 'panel')).slice(0, 3).map(q => [q.kind, q.key, q.env.AI_ROOM_SETUP_FRONT]) })
  const clis = all.filter(q => q.kind === 'cli')
  check('登記和退出登記那兩條：每一次都帶 -I -B', clis.length > 10 && clis.every(q => q.flags.join() === '-I,-B') && clis.some(q => q.key === 'leave-room') && clis.some(q => q.key === 'join-room'), clis.filter(q => q.flags.join() !== '-I,-B').slice(0, 3))
  check('--project-dir 只給 status 和 room-status', all.filter(q => q.args.includes('--project-dir')).every(q => ['status', 'room-status'].includes(q.key)) && all.some(q => q.args.includes('--project-dir')))
  check('設定程式收到的指令只有合約裡那幾種，從來沒有問金鑰的', all.filter(q => q.kind === 'setup').every(q => ['status', 'room-status', 'check', 'do', 'manager', 'removal', 'private-python', 'plugin-out-result'].includes(q.rest[0]) && !q.rest.includes('token-prompt')))
  check('外掛資料夾：從頭到尾一個位元組都沒變', tree(plugin) === before)
  check('討論室和家目錄：只多了預期的東西', readdirSync(home).sort().join() === '.ai-room,AppData' && readdirSync(room).sort().join() === 'python,python.txt,registry.json,state' && readdirSync(state).every(f => /^collector-codex\.log(\.1)?$/.test(f)), { home: readdirSync(home), room: readdirSync(room), state: readdirSync(state) })
  check('原始碼：只從一個地方啟動程式，正式和測試走同一行（測試只是在前面多放替身）；沒有 detached、unref、shell；只引入 spawn，沒有別的啟動方式', (bare.match(/\bspawn\(/g) ?? []).length === 1 && !/detached|unref|shell\s*:\s*true|setInterval/.test(bare)
    && bare.includes("const full = [...(TEST?.shim ?? []), exe, ...args]") && bare.includes("spawn(full[0], full.slice(1), { cwd, env, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] })")
    && code.includes("import { spawn } from 'node:child_process'") && (code.match(/child_process/g) ?? []).length === 1 && !/\bexecFile|(?<![.\w])exec\(|\bexecSync|\bspawnSync|\bfork\(|worker_threads|node:cluster|\bimport\s*\(|\brequire\s*\(|process\.binding|createRequire/.test(bare))
  check('原始碼：不連網，不碰金鑰檔和 Codex 的設定檔', !/node:(https?|net|tls|dgram|dns)|\bfetch\(|\.dpapi|auth\.json|config\.toml|token-prompt/.test(bare))
  const SIMPLIFIED = /[们这为来对时说没还请录发问题检应该机钥闭启动记显连络设备确认码运档载资夹击钮尝试获续办号页标签态场维护换进讨论负责权让错误写读删绝]/
  const JARGON = /\b(argv|stdout|stderr|json|mcp|thread|session|uuid|exit code)\b/i
  const off = [...texts].filter(t => !quoted.has(t) && (SIMPLIFIED.test(t) || JARGON.test(t)))
  check(`給人看的字（這一輪看到 ${texts.size} 句）：繁體、沒有內部用語`, texts.size > 150 && off.length === 0, off.slice(0, 5))
} catch (e) {
  failN++
  console.log(`FAIL  測試自己出錯：${e.stack}`)
} finally {
  for (const x of servers) { try { x.p.kill() } catch {} }
  await sleep(300)
  if (!process.argv.includes('--keep')) { try { rmSync(work, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }) } catch (e) { console.log(`臨時資料夾沒刪掉：${work}（${e.message}）`) } } else console.log(`臨時資料夾留著：${work}`)
  console.log(`\n${pass} 過，${failN} 沒過`)
  process.exit(failN ? 1 : 0)
}
