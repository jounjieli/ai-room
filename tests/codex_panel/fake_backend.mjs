// 測試用的替身。面板的伺服器在測試模式下，把每個要啟動的程式都改成
//   node fake_backend.mjs <原本的程式> <原本的參數…>
// 這裡照 <DCROOM_FAKE_DIR>/scenario.json 回答，並把收到的指令列、工作資料夾、環境變數記進 record.jsonl。
// 不連網、不啟動任何程式；只寫 DCROOM_FAKE_DIR 和 AI_ROOM_HOME（都是測試的臨時資料夾）。
// 唯一的例外是劇本寫了 realCli 的時候（只有 real.mjs 用）：登記、退出登記那一條不演，原封不動交給伺服器給的那個 Python 去跑
// （同樣的參數、工作資料夾、環境變數），用來證明那一行真的不會從專案資料夾載入程式。
import { spawnSync } from 'node:child_process'
import { appendFileSync, existsSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { basename, dirname, join } from 'node:path'

const [exe = '', ...args] = process.argv.slice(2)
const DIR = process.env.DCROOM_FAKE_DIR, ROOM = process.env.AI_ROOM_HOME
const readJson = (file, or) => { try { return JSON.parse(readFileSync(file, 'utf8')) } catch { return or } }
const sc = readJson(join(DIR, 'scenario.json'), {}), pin = readJson(join(DIR, 'pin.json'), {})
const sleep = ms => new Promise(r => setTimeout(r, ms))
const stdin = await new Promise(r => { let s = ''; process.stdin.setEncoding('utf8').on('data', d => { s += d }).on('end', () => r(s)).on('error', () => r(s)) })
const flag = (a, n) => (a.includes(n) ? a[a.indexOf(n) + 1] : null)
const end = ({ out = '', err = '', exit = 0 }) => { if (err) process.stderr.write(err); process.stdout.write(out, () => process.exit(exit)) }

const name = basename(exe).toLowerCase()
// 是哪一支程式看檔名，不看前面帶的參數：前面那幾個參數（flags）另外記下來讓測試核對
const at = args.findIndex(a => /\.py$/i.test(a)), script = at >= 0 ? basename(args[at]).toLowerCase() : ''
const kind = name !== 'python.exe' ? name.replace(/\.exe$/, '') : args[0] === '-I' && args[1] === '-' ? 'probe' : script === 'plugin_setup.py' ? 'setup' : script === 'ai_room_codex.py' ? 'cli' : 'python'
const rest = at >= 0 ? args.slice(at + 1) : args, flags = at >= 0 ? args.slice(0, at) : []
function keyOf(a) {
  const flags = ['--watch', '--resend', '--again', '--confirm', '--both', '--tidy-commands'].filter(x => a.includes(x)).map(x => x.slice(2))
  if (a[0] === 'check') return ['check', flag(a, '--step') ?? flag(a, '--flow'), ...flags].join(' ')
  if (a[0] === 'do') return `do ${a[1]}`
  if (a[0] === 'manager' || a[0] === 'removal') return [a[0], flag(a, '--to'), flag(a, '--relay'), ...flags].filter(Boolean).join(' ')
  return String(a[0])
}
const key = kind === 'setup' ? keyOf(rest) : kind === 'cli' ? rest[0] : kind
const ENV = ['SystemRoot', 'TEMP', 'TMP', 'APPDATA', 'LOCALAPPDATA', 'ComSpec', 'USERPROFILE', 'CODEX_HOME', 'CODEX_THREAD_ID', 'AI_ROOM_FETCH_URL', 'AI_ROOM_FETCH_OUT', 'AI_ROOM_SETUP_FRONT']
appendFileSync(join(DIR, 'record.jsonl'), JSON.stringify({ kind, key, exe, args, flags, rest, cwd: process.cwd(), stdin: stdin.length, pid: process.pid, at: Date.now(),
  env: Object.fromEntries(ENV.map(n => [n, process.env[n] ?? null])) }) + '\n')

const registry = join(ROOM, 'registry.json')
const reg = () => { const r = readJson(registry, { sessions: [] }); return Array.isArray(r.sessions) ? r : { sessions: [] } }
const mine = (r, sid) => r.sessions.findIndex(e => e.side === 'codex' && e.session === sid)
function effects(f, a) { // 回答之外順便做的事（真的設定程式或別的對話會做的）
  if (!f) return
  const sid = f.session ?? flag(a, '--session') ?? process.env.CODEX_THREAD_ID
  if (f.adopt) { // private-python：把這一份標成討論室的
    const tag = flag(a, '--tag')
    writeFileSync(join(ROOM, 'python', tag, '.ai-room-python.json'), JSON.stringify({ ours: 'discord-ai-room', tag, version: pin.version, sha256: pin.sha256 }))
    if (f.adopt === 'short') { // 帳號名稱有中文的電腦：設定程式寫進 python.txt 的是 8.3 短名，資料夾名稱那一段跟磁碟上的不一樣（這裡用連到那個資料夾的另一個名字代替）
      const alias = join(dirname(ROOM), 'PYSHOR~1')
      if (!existsSync(alias)) symlinkSync(join(ROOM, 'python', tag), alias, 'junction')
      writeFileSync(join(ROOM, 'python.txt'), `${alias}\\python.exe\r\n`)
    } else writeFileSync(join(ROOM, 'python.txt'), `python\\${tag}\\python.exe\n`)
  }
  if (f.note !== undefined || f.drop) {
    const r = reg(), i = mine(r, sid)
    if (i >= 0 && f.drop) r.sessions.splice(i, 1)
    else if (i >= 0) r.sessions[i].note = f.note
    writeFileSync(registry, JSON.stringify(r))
  }
  if (f.corrupt) writeFileSync(registry, '{ this is not json')
  if (f.unpython) rmSync(join(ROOM, 'python'), { recursive: true, force: true })
}

if (kind === 'probe') {
  // 討論室資料夾以外的 python.exe 是「這台原本的 Python」（python.txt 記的）：它的版本和好壞另外用 ownVersion、ownProbe 演
  const inside = exe.toLowerCase().startsWith(join(ROOM, 'python').toLowerCase())
  const how = (inside ? sc.probe : sc.ownProbe) ?? 'ok'
  if (how === 'crash') end({ err: 'fake python: cannot start (0xc0000135)', exit: 1 })
  else end({ out: JSON.stringify({ path: how === 'other' ? 'C:\\somewhere-else\\python.exe' : exe, version: inside ? pin.version : sc.ownVersion ?? '3.12.4', missing: how === 'missing' ? ['ssl'] : [] }) + '\n' })
} else if (kind === 'setup') {
  if (sc.noProjectDir && rest.includes('--project-dir')) end({ out: JSON.stringify({ step: null, state: 'stuck', say: '用法不對：不認得 --project-dir', facts: { usage: true }, action: null }) + '\n', exit: 2 })
  else {
    // 真的設定程式把「第 7 步做過了」記在自己的進度檔（session、label），退出登記不會清掉它：之後 status 站在第 8 步
    const progressFile = join(DIR, 'progress.json'), progress = readJson(progressFile, null)
    const sid = flag(rest, '--session')
    let e = sc.answers?.[key]
    for (let i = 0; i < 4 && e && typeof e === 'object'; i++) {
      if (Array.isArray(e)) { // 一次用一個，最後一個重複用
        const file = join(DIR, 'counters.json'), n = readJson(file, {})
        e = e[Math.min(n[key] ?? 0, e.length - 1)]
        writeFileSync(file, JSON.stringify({ ...n, [key]: (n[key] ?? 0) + 1 }))
      } else if ('registered' in e || 'unregistered' in e) e = mine(reg(), sid ?? progress?.session) >= 0 ? e.registered : e.unregistered // 照名冊上有沒有這個對話回答（第 8 步沒帶代號：看進度檔記的那個）
      else if ('progressed' in e || 'fresh' in e) e = progress ? e.progressed : e.fresh // 照第 7 步做過了沒回答
      else break
    }
    if (e === undefined) end({ err: `fake backend: no answer for "${key}"`, exit: 3 })
    else {
      const w = 'state' in e ? { a: e } : e
      if (w.sleep) await sleep(w.sleep)
      effects(w.fx, rest)
      if (key === 'check 7' && w.a?.state === 'done' && !w.silent) writeFileSync(progressFile, JSON.stringify({ session: sid }))
      if (w.silent) end({ err: w.stderr ?? '', exit: w.exit ?? 1 })
      else end({ out: ((w.noise ?? '') + (w.raw ?? JSON.stringify(w.a))).replaceAll('$SESSION', sid ?? '') + '\n', err: w.stderr ?? '', exit: w.exit ?? (['stuck', 'blocked'].includes(w.a?.state) ? 1 : 0) })
    }
  }
} else if (kind === 'cli' && sc.realCli === true) { // 不演：伺服器組好的那一行原樣跑（real.mjs 才用）
  const r = spawnSync(exe, args, { cwd: process.cwd(), env: process.env, input: stdin, encoding: 'utf8', windowsHide: true, timeout: 60000 })
  end({ out: r.stdout ?? '', err: (r.stderr ?? '') + (r.error ? `spawn failed: ${r.error.message}` : ''), exit: r.status ?? 1 })
} else if (kind === 'cli') { // ai_room_codex.py join-room / leave-room：不是一行 JSON 的合約，只看結束碼
  const sid = process.env.CODEX_THREAD_ID, c = sc[key === 'join-room' ? 'join' : 'leave'] ?? {}
  if (c.sleep) await sleep(c.sleep)
  if (!sid) end({ err: 'CODEX_THREAD_ID is not set', exit: 1 })
  else {
    const r = reg(), i = mine(r, sid)
    if (key === 'join-room' && c.add !== false) {
      // 沒給名牌：跟共用程式一樣，用工作資料夾的名字取
      const label = rest.find(x => x.startsWith('--label='))?.slice(8) ?? `Codex-${basename(process.cwd()).replace(/[^0-9A-Za-z\u4e00-\u9fff_-]/g, '').slice(0, 16)}`
      if (i >= 0) r.sessions[i] = { ...r.sessions[i], label, seen: 'again' }
      else r.sessions.push({ side: 'codex', session: sid, label, joined: 'now' })
      writeFileSync(registry, JSON.stringify(r))
      if (c.linger) await sleep(c.linger) // 名冊寫好了才卡住（登記其實成功，只是程式沒結束）
    }
    if (key === 'leave-room' && c.keep !== true && i >= 0) { r.sessions.splice(i, 1); writeFileSync(registry, JSON.stringify(r)) }
    end({ out: key === 'join-room' ? '已加入討論\n' : '已離開討論\n', err: c.stderr ?? '', exit: c.exit ?? 0 })
  }
} else if (kind === 'curl' || kind === 'powershell') { // 下載：寫出檔案（相對於工作資料夾）
  const c = sc[kind] ?? {}, to = kind === 'curl' ? flag(args, '--output') : process.env.AI_ROOM_FETCH_OUT
  if (c.sleep) await sleep(c.sleep)
  if (c.exit) end({ err: c.stderr ?? (kind === 'curl' ? 'curl: (6) Could not resolve host: www.python.org' : '無法解析遠端名稱: www.python.org'), out: c.stdout ?? '', exit: c.exit })
  else { writeFileSync(to, c.body ?? 'FAKE-PYTHON-ZIP'); end({}) }
} else if (kind === 'tar') {
  const c = sc.tar ?? {}
  if (c.exit) end({ err: 'tar: Error opening archive', exit: c.exit })
  else { writeFileSync(join(flag(args, '-C'), 'python.exe'), 'fake python'); end({}) }
} else if (kind === 'explorer') end({ exit: sc.explorer?.exit ?? 1 }) // 真的 explorer.exe 開網址也常回 1
else end({ err: `fake backend: unexpected program ${exe}`, exit: 9 })
