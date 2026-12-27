import { expect, mock, test } from 'claude-code/testing'

// Tests for the room's own Python in the setup panel (claude/panel/register.tsx): the offer when no
// Python is found, the download with Windows' own tools, its failures, and the finished copy found
// again. Run by tests/test_panel.py with `claude plugin test` on a copy of plugins/claude. Every
// program, file and variable is answered by the hooks below: nothing is downloaded, run or written.

const PLUGIN = 'discord-ai-room'
const HOME = 'C:\\Users\\王小明'
const ROOM = `${HOME}\\.ai-room`
const SYS = 'C:\\Windows\\System32'
const SHA = 'ab'.repeat(32)
const PIN = { version: '3.14.10', url: 'https://www.python.org/ftp/python/3.14.10/python-3.14.10-embed-amd64.zip',
  sha256: SHA, size: '12.0 MB', max_bytes: 41943040, needs: ['ssl', 'ctypes', '_socket', 'json', 'hashlib', 'sqlite3'] }
const OTHER = '3.14.10-zzzzzz9'
const PANE = {
  plugin: PLUGIN, component: 'Pane', requestId: 'ai-room-setup', surface: 'desktop',
  props: { title: 'DC 平台設定', isFocused: false, bodyColumns: 70, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
} as const

type World = {
  runs: { argv: string[]; cwd?: string; env?: Record<string, string> }[]
  removed: string[]
  files: Record<string, string>
  dirs: Record<string, string[]>
  fail: Set<string> // curl, powershell, certutil, tar, probe; 'curl-throws' rejects the call
  hash: string
  adopt: Record<string, unknown>
  taken?: (path: string) => boolean // fs.exists beyond the home folder
  writes: { path: string; text: string; ifVersion?: number }[]
  versions: Record<string, number>
  real?: (path: string) => string | undefined // where a folder lands (fs.stat resolve); default: itself
  answer?: (exe: string) => { path: string; version: string; missing?: string[] } // what a python.exe says it is
  made: Set<string> // folders cmd's mkdir made
  raced?: (path: string) => boolean // another made this folder just before mkdir (after fs.exists)
  long?: Record<string, string> // PowerShell's Get-Item: the long form of a short (8.3) path
  env?: Record<string, string> // more of the environment (AI_ROOM_HOME)
  lose?: (exe: string, args: string[]) => boolean // plugin_setup.py's answer lost (no JSON, exit 1)
  onTool?: (exe: string) => void // called before each tool runs
  beaten?: (path: string) => boolean // another panel wrote this claim just before
  begin?: boolean // status offers 開始設定
  listed: string[] // folders fs.list was asked for
  pep514?: string // what PowerShell reads of the PEP 514 keys (one python.exe a line)
  where?: string // where.exe python
  exes?: Record<string, string | undefined> // the owner's python.exe files: where each really lands (undefined: unreadable)
  project?: string // the session's folder
  step1?: (exe: string) => unknown // what check --step 1 answers when run by exe (default STEP1)
  finish?: (answer: any, tag: string) => any // private-python's answer as printed, from the one setup would give
  refuse?: (exe: string) => boolean // Windows will not start this python.exe (AppLocker): its probes' start rejects
  start?: (exe: string, argv: string[]) => Start | undefined // how this Python's start goes (default: it runs)
  record?: (record: any) => string | undefined // the finish's choice record as written (undefined: not written)
  status?: (exe: string) => unknown // what status answers when run by exe (default: step 1 to do)
  repoint?: unknown // what `do repoint` answers (default: REPOINTED)
}

// How a Python's start goes when a test says so. At the start call itself: refused (the system will
// not start it: the call rejects as Node's spawn would, or as libuv's words put it), or failed with
// no refusal code. Started, then: a nonzero exit, broken output, a timeout (the call rejects), a
// timeout whose kill was refused, reading its output refused (EACCES after the start). Where is not
// said: a refusal code alone, Windows' words alone, another file's start refused.
type Start = 'refused' | 'uv-refused' | 'unknown' | 'exit' | 'broken' | 'timeout' | 'kill-refused' | 'pipe' |
  'bare' | 'os-words' | 'other-file'

const DENIED: Record<string, (exe: string) => string> = { // a hook's deny: the call rejects with its words
  'refused': exe => `spawn ${exe} EACCES`,
  'uv-refused': exe => `EPERM: operation not permitted, uv_spawn '${exe}'`,
  'unknown': exe => `spawn ${exe} UNKNOWN`,
  'timeout': () => 'the command timed out after 20000 ms',
  'kill-refused': () => 'the command timed out after 20000 ms; ending it failed: EPERM',
  'pipe': () => 'failed to read subprocess output pipe: EACCES',
  'bare': () => 'EACCES',
  'os-words': () => 'Access is denied. (os error 5)',
  'other-file': () => `spawn ${SYS}\\cmd.exe EACCES`,
}

function startAs(how: Start, exe: string) {
  const denied = DENIED[how]
  if (denied) return { deny: denied(exe) }
  return how === 'exit' ? ok('', 1) : ok('{"path": "C:\\\\', 0)
}

function ok(stdout: string, exitCode = 0) {
  return { value: { exitCode, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
}

const said = (step: number | null, state: string, say: string, facts: Record<string, unknown> = {}, action: unknown = null) =>
  ({ step, state, say, facts, action })
const REPOINTED = said(null, 'done', 'Claude 的開機捷徑：換好了；自動重新啟動的排程：換好了；Claude 的收件程式：重新啟動好了，用新的這一份。',
  { stay: true, rows: [['Claude 的開機捷徑', '換好了'], ['自動重新啟動的排程', '換好了'], ['Claude 的收件程式', '重新啟動好了，用新的這一份']] })
const STEP1 = said(1, 'todo', '找到 Python 3.14.10。按「開始設定」。', { python: { version: '3.14.10', private: true } },
  { id: 'begin', label: '開始設定', args: ['do', 'begin', '--side', 'claude'] })

function engine(on: any, more: Partial<World> = {}): World {
  const w: World = { runs: [], removed: [], files: {}, dirs: {}, fail: new Set(), hash: SHA,
    adopt: { ok: true, why: 'adopted', tag: '', used: null }, writes: [], versions: {}, listed: [], made: new Set(), ...more }
  mock.env(on, { USERPROFILE: HOME, SystemRoot: 'C:\\Windows', ...(more.env ?? {}) })
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  if (more.project) on('session.cwd', () => ({ value: more.project }))
  on('command.register', (_: unknown, e: any) => ({ value: { command: e.command ?? e.name ?? 'dcroom-setup' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.panes', () => ({ value: [] }))
  on('session.id', () => ({ value: '0f6b7a52-1d2c-4e8f-9a3b-5c6d7e8f9a0b' }))
  on('session.info', () => ({ value: { transcriptPath: '', platform: 'windows', isHosted: false } }))
  on('fs.read', (_: unknown, e: any) => {
    if (String(e.path).endsWith('\\lib\\python_pin.json')) return { value: JSON.stringify(PIN) }
    const got = w.files[e.path]
    return got === undefined ? { deny: 'ENOENT' } : { value: got }
  })
  on('fs.list', (_: unknown, e: any) => {
    w.listed.push(e.path)
    const got = w.dirs[e.path]
    if (got !== undefined) return { value: got.map(name => ({ name, kind: 'dir', size: 0, mtimeMs: 0, isLink: false })) }
    const inside = Object.keys(w.files).filter(p => p.startsWith(`${e.path}\\`) && !p.slice(e.path.length + 1).includes('\\'))
    return inside.length === 0 ? { deny: 'ENOENT' }
      : { value: inside.map(p => ({ name: p.slice(e.path.length + 1), kind: 'file', size: 1, mtimeMs: 0, isLink: false })) }
  })
  on('fs.write', (_: unknown, e: any) => { // the try's claim: written only while absent
    w.writes.push({ path: e.path, text: e.text, ifVersion: e.ifVersion })
    if (w.beaten?.(e.path)) [w.files[e.path], w.versions[e.path]] = ['another panel', 1]
    if (e.ifVersion === 0 && w.files[e.path] !== undefined) return { value: { isSet: false, version: w.versions[e.path] ?? 1 } }
    w.files[e.path] = e.text
    w.versions[e.path] = (w.versions[e.path] ?? 0) + 1
    return { value: { isSet: true, version: w.versions[e.path] } }
  })
  on('fs.exists', (_: unknown, e: any) => ({ value: e.path === HOME || (w.taken?.(e.path) ?? false) }))
  on('fs.stat', (_: unknown, e: any) => {
    const path = String(e.path)
    if (w.exes && path in w.exes) {
      return { value: { kind: 'file', size: 103192, mtimeMs: 0, isLink: false, version: 1, ...(e.resolve && w.exes[path] ? { realPath: w.exes[path] } : {}) } }
    }
    if (w.files[path] !== undefined) return { value: { kind: 'file', size: w.files[path]!.length, mtimeMs: 0, isLink: false, version: w.versions[path] ?? 1 } }
    if (path.endsWith('.zip.part')) return { value: { kind: 'file', size: 12_500_000, mtimeMs: 0, isLink: false, version: 1 } }
    const real = w.real ? w.real(path) : path
    if (/\\python\\[^\\]+\\python\.exe$/.test(path)) { // a copy's python.exe: where it lands, unreadable when real says nothing
      return { value: { kind: 'file', size: 103192, mtimeMs: 0, isLink: false, version: 1, ...(e.resolve && real ? { realPath: real } : {}) } }
    }
    if (real === undefined) return { deny: 'ENOENT' }
    return { value: { kind: 'dir', size: 0, mtimeMs: 0, isLink: false, version: 0, ...(e.resolve ? { realPath: real } : {}) } }
  })
  on('fs.remove', (_: unknown, e: any) => {
    w.removed.push(e.path)
    return { value: undefined }
  })
  on('process.run', (_: unknown, e: any) => {
    const argv: string[] = [...e.argv]
    w.runs.push({ argv, cwd: e.cwd ?? e.init?.cwd, env: e.env ?? e.init?.env })
    const exe = argv[0] ?? ''
    w.onTool?.(exe)
    if (exe === `${SYS}\\where.exe`) return w.where ? ok(w.where) : ok('', 1)
    if (exe.endsWith('powershell.exe') && String(argv[4]).includes('PSChildName')) return ok(w.pep514 ?? '')
    if (exe === `${SYS}\\curl.exe`) {
      if (w.fail.has('curl-throws')) throw new Error('timed out')
      return ok('', w.fail.has('curl') ? 7 : 0)
    }
    if (exe.endsWith('powershell.exe') && String(argv[4]).includes('Get-Item')) {
      const long = w.long?.[String((e.env ?? e.init?.env)?.AI_ROOM_PATH)]
      return long ? ok(`${long}\r\n`) : ok('', 1)
    }
    if (exe.endsWith('powershell.exe') && String(argv[4]).includes('mkdir')) { // made only when absent
      const dir = String((e.env ?? e.init?.env)?.AI_ROOM_NEW_DIR)
      if (w.made.has(dir) || w.raced?.(dir)) return ok('', 1)
      w.made.add(dir)
      return ok('', 0)
    }
    if (exe.endsWith('powershell.exe')) return ok('', w.fail.has('powershell') ? 1 : 0)
    if (exe === `${SYS}\\certutil.exe`) {
      return ok(`SHA256 的 ${argv[2]} 雜湊:\r\n${w.hash}\r\nCertUtil: -hashfile 命令已成功完成。\r\n`, w.fail.has('certutil') ? 1 : 0)
    }
    if (exe === `${SYS}\\tar.exe`) return ok('', w.fail.has('tar') ? 1 : 0)
    const probing = argv[1] === '-I' && argv[2] === '-c'
    const how = w.start?.(exe, argv) ?? (probing && (w.fail.has('probe') || w.refuse?.(exe)) ? 'refused' : undefined)
    if (how !== undefined) return startAs(how, exe)
    if (probing) {
      const said = w.answer?.(exe) ?? { path: exe, version: '3.14.10' } // missing: of the modules it was asked
      return ok(JSON.stringify({ ...said, missing: (said.missing ?? []).filter(n => argv.slice(4).includes(n)) }))
    }
    const args = argv.slice(4)
    if (w.lose?.(exe, args)) return ok('Traceback (most recent call last):', 1)
    if (args[0] === 'private-python') {
      const busy = w.adopt.why === 'note_busy' // finished and marked; python.txt held open, not switched
      // As plugin_setup.py answers: used is the copy chosen (this try's unless adopt names another),
      // null when not finished; under note_busy the pending switch names it.
      const used = w.adopt.ok || busy ? String(w.adopt.used ?? args[2]) : null
      if (used !== null) { // the chosen copy is marked, and the choice written down for this download
        w.files[`${ROOM}\\python\\${used}\\.ai-room-python.json`] = JSON.stringify({ ours: PLUGIN, tag: used, version: '3.14.10', sha256: SHA })
        w.dirs[`${ROOM}\\python`] = [...new Set([...(w.dirs[`${ROOM}\\python`] ?? []), used])]
        const record = { ours: PLUGIN, tag: args[2], claim: w.files[`${ROOM}\\python\\${args[2]}\\.ai-room-fetch`] ?? null,
          used, why: w.adopt.why, by: 'claude', at: '2026-12-09 05:00:00' }
        const text = w.record ? w.record(record) : JSON.stringify(record, null, 1)
        if (text !== undefined) w.files[`${ROOM}\\state\\python-finish-${args[2]}.json`] = text
      }
      const pending = busy ? { pending: w.adopt.pending ?? { to: `python\\${used}\\python.exe`, zips: [], why: 'busy', left: ['switch'] } } : {}
      const facts = { private: { ...w.adopt, tag: args[2], used, ...pending }, python: { version: '3.14.10', private: true } }
      const given = w.adopt.ok ? { ...STEP1, facts: { ...STEP1.facts, ...facts } }
        : busy ? said(1, 'stuck', 'python.txt 被占用（有程式開著它），釋放後再按「開始設定」。', facts, STEP1.action)
        : said(1, 'stuck', '下載的檔案和官方的不一樣，沒有用它。按「再試一次」。', facts)
      const shown = w.finish ? w.finish(JSON.parse(JSON.stringify(given)), args[2]!) : given
      return ok(JSON.stringify(shown) + '\n')
    }
    if (args[0] === 'status') {
      return ok(JSON.stringify(w.status?.(exe) ?? said(1, 'todo', '做到第 1 步。', { finished: false, step: 1, checks: [], token_files: [] },
        w.begin ? STEP1.action : null)) + '\n')
    }
    if (args.join(' ') === 'do repoint --side claude') return ok(JSON.stringify(w.repoint ?? REPOINTED) + '\n')
    if (args[0] === 'removal') return ok(JSON.stringify(said(null, 'todo', '要移除：只刪這邊（Claude）。', { confirmed: false })) + '\n')
    if (args.join(' ') === 'check --step 1 --side claude') return ok(JSON.stringify(w.step1?.(exe) ?? STEP1) + '\n')
    return ok('', 2)
  })
  return w
}

async function open($: any) {
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run({ command: 'dcroom-setup', args: '', origin: { kind: 'composer' },
    presentation: { isFullscreen: true, columns: 120, isColorless: false } } as any)
}

const texts = async (pane: any) => (await pane.findAll({ type: 'Text' })).map((t: any) => t.text)
const tool = (w: World, name: string) => w.runs.filter(r => r.argv[0] === `${SYS}\\${name}`)
const setupRuns = (w: World) => w.runs.filter(r => r.argv[3]?.endsWith('plugin_setup.py'))

async function press(pane: any) {
  await pane.press({ key: 'act-get-python' })
}

test('with no Python the panel offers the room its own, and runs no setup', async ($, on) => {
  mock.clock(on)
  const w = engine(on)
  await open($)
  const pane = await $.ui.mount(PANE)
  const shown = await texts(pane)
  expect(shown.some((t: string) => t.includes('每台電腦都用一份自己的 Python') && t.includes('12.0 MB'))).toBe(true)
  expect((await pane.find({ type: 'Button', key: 'act-get-python' }))?.props.label).toBe('下載 Python（12.0 MB）')
  expect(setupRuns(w)).toEqual([])
  expect(tool(w, 'curl.exe')).toEqual([]) // nothing is downloaded until the owner presses
})

// ---------------------------------------------------------------- THE MISSING-PYTHON NOTICE (B4)

const BAND = { plugin: PLUGIN, component: 'AbovePrompt', surface: 'desktop', props: { hasSurvey: false, bodyColumns: 80 } } as const
const GONE_EXE = 'D:\\gone\\python.exe'

function goneWorld(on: any, more: Partial<World> = {}): World {
  const w = engine(on, { real: (p: string) => (p === GONE_EXE ? undefined : p), ...more })
  w.files[`${ROOM}\\state\\python-missing.txt`] = 'claude\r\n'
  w.files[`${ROOM}\\plugins.json`] = JSON.stringify({ sides: { claude: { root: 'C:\\plugin' } } })
  w.files[`${ROOM}\\python.txt`] = GONE_EXE
  return w
}

test('the hooks\' Python gone: the band says so even after setup was finished, and step 1 offers 修好', async ($, on) => {
  mock.clock(on)
  goneWorld(on)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const band = await $.ui.mount(BAND)
  const said = (await band.findAll({ type: 'Text' })).map((t: any) => t.text).join('')
  expect(said).toContain('討論室用的 Python 不見了，訊息不會叫醒對話。打開設定面板按「修好」重新下載。')
  expect(await band.find({ type: 'Button', key: 'open' })).toBeDefined()
  await band.unmount()
  await open($)
  const pane = await $.ui.mount(PANE)
  expect((await pane.find({ type: 'Button', key: 'act-get-python' }))?.props.label).toBe('修好')
  expect((await texts(pane)).some((t: string) => t.includes('Python 不見了'))).toBe(true)
})

for (const [what, change] of [
  ['the note is not there', (w: World) => { delete w.files[`${ROOM}\\state\\python-missing.txt`] }],
  ['this side is not installed', (w: World) => { w.files[`${ROOM}\\plugins.json`] = JSON.stringify({ sides: { codex: {} } }) }],
  ['python.txt\'s Python is there again', (w: World) => { w.real = (p: string) => p }],
] as const) {
  test(`no notice when ${what}`, async ($, on) => {
    mock.clock(on)
    const w = goneWorld(on)
    change(w)
    await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
    const band = await $.ui.mount(BAND)
    const said = (await band.findAll({ type: 'Text' })).map((t: any) => t.text).join('')
    expect(said).not.toContain('Python 不見了')
    await band.unmount()
    await open($)
    const pane = await $.ui.mount(PANE)
    expect((await pane.find({ type: 'Button', key: 'act-get-python' }))?.props.label).toBe('下載 Python（12.0 MB）')
  })
}

// ---------------------------------------------------------------- the owner's own Python, only when the download is blocked

const MINE = 'C:\\Python312\\python.exe'
const owners = (w: World) => w.runs.filter(r => r.argv[2] === '-c' && !r.argv[0]!.startsWith(`${ROOM}\\`))

test('a Python of the owner\'s is there: the room\'s own is still offered first, his is not even looked at', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { pep514: `${MINE}\r\n`, where: `${MINE}\r\n`, exes: { [MINE]: MINE } })
  await open($)
  const pane = await $.ui.mount(PANE)
  expect((await pane.find({ type: 'Button', key: 'act-get-python' }))?.props.label).toBe('下載 Python（12.0 MB）')
  expect(owners(w)).toEqual([])
  expect(w.runs.some(r => r.argv[0] === `${SYS}\\where.exe` || String(r.argv[4]).includes('PSChildName'))).toBe(false)
  expect(setupRuns(w)).toEqual([])
})

test('the download blocked: the owner\'s own Python (as Windows records it) runs setup, and the panel says why', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { fail: new Set(['curl', 'powershell']), pep514: `${MINE}\r\n`, exes: { [MINE]: MINE },
    answer: (exe: string) => ({ path: exe, version: exe === MINE ? '3.12.1' : '3.14.10' }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  const curl = w.runs.findIndex(r => r.argv[0] === `${SYS}\\curl.exe`)
  expect(w.runs.findIndex(r => r.argv[0] === MINE)).toBeGreaterThan(curl) // only after the download failed
  expect(setupRuns(w).map(r => [r.argv[0], ...r.argv.slice(4)])).toEqual([[MINE, 'check', '--step', '1', '--side', 'claude']])
  const say = (await texts(pane)).find((t: string) => t.startsWith('面板說：'))
  expect(say).toContain('下載討論室自己的 Python 沒有成功（連不上 python.org），改用這台已經裝好的 Python 3.12.1（C:\\Python312\\python.exe）')
  await pane.press({ key: 'recheck' })
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(MINE) // kept for the session
})

test('a hash that is not the pinned one stops: no other Python is looked for or run', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { hash: 'cd'.repeat(32), pep514: `${MINE}\r\n`, where: `${MINE}\r\n`, exes: { [MINE]: MINE } })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(owners(w)).toEqual([])
  expect(w.runs.some(r => r.argv[0] === `${SYS}\\where.exe` || String(r.argv[4]).includes('PSChildName'))).toBe(false)
  const say = (await texts(pane)).find((t: string) => t.startsWith('面板說：'))
  expect(say).toContain('下載的檔案和官方的不一樣，沒有用它')
  expect(say).toContain('不改用這台別的 Python')
  expect(say).not.toContain('自己裝 Python')
  await pane.press({ key: 'recheck' }) // and later in the session, the download is offered again, nothing else
  expect(owners(w)).toEqual([])
})

test('the new Python refuses its copy as not the official file: stops the same way', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { adopt: { ok: false, why: 'hash', used: null }, pep514: `${MINE}\r\n`, exes: { [MINE]: MINE } })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(owners(w)).toEqual([])
  expect((await texts(pane)).find((t: string) => t.startsWith('面板說：'))).toContain('不改用這台別的 Python')
})

test('fallback: the Store\'s, a path that cannot be resolved and one inside the project are never run', async ($, on) => {
  mock.clock(on)
  const PROJECT = 'D:\\work\\專案'
  const ALIAS = `${HOME}\\AppData\\Local\\Microsoft\\WindowsApps\\python.exe`
  const STORE = 'C:\\Program Files\\WindowsApps\\PythonSoftwareFoundation.Python.3.12_3.12.2032.0_x64__qbz5n2kfra8p0\\python.exe'
  const ODD = 'E:\\tools\\python.exe'
  const VENV = `${PROJECT}\\.venv\\Scripts\\python.exe`
  const LINKED = 'C:\\bin\\python.exe' // a link on the PATH that lands inside the project
  const w = engine(on, { fail: new Set(['tar']), project: PROJECT, pep514: `${STORE}\r\n${ODD}\r\n`,
    where: `${VENV}\r\n${ALIAS}\r\n${LINKED}\r\n`,
    exes: { [STORE]: STORE, [ODD]: undefined, [VENV]: VENV, [ALIAS]: ALIAS, [LINKED]: `${PROJECT}\\python.exe` } })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(owners(w)).toEqual([])
  const say = (await texts(pane)).find((t: string) => t.startsWith('面板說：'))
  expect(say).toContain('解壓縮失敗')
  expect(say).toContain('Microsoft Store 版的 Python 不能用（開機自動啟動會失效）')
  expect(say).toContain(`看不出實際位置的 Python 沒有試：${ODD}`)
  expect(say).toContain(`在這個專案資料夾裡的 Python 沒有試：${VENV}、${LINKED}`)
  expect(where(w)?.cwd).toBe(SYS) // where.exe does not look in the project folder first
})

const where = (w: World) => w.runs.find(r => r.argv[0] === `${SYS}\\where.exe`)

test('fallback: an install manager runtime, newest first; one too old or answering from the Store is passed over', async ($, on) => {
  mock.clock(on)
  const LOCAL = `${HOME}\\AppData\\Local`
  const [m12, m13] = [`${LOCAL}\\Python\\pythoncore-3.12-64\\python.exe`, `${LOCAL}\\Python\\pythoncore-3.13-64\\python.exe`]
  const OLD = 'C:\\Python38\\python.exe'
  const w = engine(on, { fail: new Set(['tar']), env: { LOCALAPPDATA: LOCAL }, pep514: `${OLD}\r\n`,
    dirs: { [`${LOCAL}\\Python`]: ['pythoncore-3.12-64', 'bin', 'pythoncore-3.13-64'] },
    exes: { [OLD]: OLD, [m12]: m12, [m13]: m13 },
    answer: (exe: string) => exe === OLD ? { path: OLD, version: '3.8.10' }
      : exe === m13 ? { path: 'C:\\Program Files\\WindowsApps\\PythonSoftwareFoundation.Python.3.13_x\\python.exe', version: '3.13.1' }
      : { path: exe, version: '3.12.9' } })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(owners(w).map(r => r.argv[0])).toEqual([OLD, m13, m12])
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(m12)
  expect((await texts(pane)).find((t: string) => t.startsWith('面板說：'))).toContain('改用這台已經裝好的 Python 3.12.9')
})

test('the download: curl, certutil, tar and a try, each by its full path; then the new Python finishes it', async ($, on) => {
  mock.clock(on)
  const w = engine(on)
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  const [curl] = tool(w, 'curl.exe')
  const zip = curl!.argv[curl!.argv.indexOf('--output') + 1]!
  const tag = /^\.ai-room\\python\\(3\.14\.10-[0-9a-z]{6,20})\\python\.zip\.part$/.exec(zip)?.[1]
  expect(tag).toBeDefined() // below the home folder, from there: plain letters whatever the user name
  expect(curl!.cwd).toBe(HOME)
  expect(curl!.argv.slice(-1)).toEqual([PIN.url])
  for (const flag of ['--fail', '--proto', '=https', '--tlsv1.2', '--max-filesize', '--retry-max-time']) expect(curl!.argv).toContain(flag)
  expect(curl!.argv[1]).toBe('-q') // first: the owner's own curl settings are not read
  expect(curl!.argv).not.toContain('--create-dirs') // it writes into the try's own folder, made before
  expect(w.writes).toEqual([{ path: `${ROOM}\\python\\${tag}\\.ai-room-fetch`, text: w.writes[0]!.text, ifVersion: 0 }])
  expect(tool(w, 'certutil.exe')[0]!.argv).toEqual([`${SYS}\\certutil.exe`, '-hashfile', zip, 'SHA256'])
  expect(tool(w, 'tar.exe')[0]!.argv).toEqual([`${SYS}\\tar.exe`, '-xf', zip, '-C', `.ai-room\\python\\${tag}`])
  const exe = `${ROOM}\\python\\${tag}\\python.exe`
  const [adopt] = setupRuns(w).filter(r => r.argv[4] === 'private-python')
  expect(adopt!.argv[0]).toBe(exe)
  expect(adopt!.argv.slice(1, 3)).toEqual(['-I', '-B'])
  expect(adopt!.argv.slice(4)).toEqual(['private-python', '--tag', tag!, '--side', 'claude'])
  expect(tool(w, 'powershell.exe')).toEqual([])
  expect(w.removed).toEqual([])
  const shown = await texts(pane)
  expect(shown).toContain(`面板說：${STEP1.say}`)
  expect(shown).toContain('討論室自己的 Python：是')
  await pane.press({ key: 'recheck' })
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(exe) // setup now runs with the room's own Python
})

test('python.txt held open when the download is finished: the finished copy kept, no new download offered', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { adopt: { ok: false, why: 'note_busy', used: null } })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  const [adopt] = setupRuns(w).filter(r => r.argv[4] === 'private-python')
  const shown = await texts(pane)
  expect(shown.some((t: string) => t.includes('python.txt 被占用'))).toBe(true)
  expect(shown.some((t: string) => t.includes('下載 Python 沒有成功'))).toBe(false)
  await pane.press({ key: 'recheck' })
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(adopt!.argv[0]) // the finished copy runs setup now
})

test('curl cannot connect: PowerShell tries once, with fixed words and the paths in its environment', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { fail: new Set(['curl']) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  const [ps] = w.runs.filter(r => r.argv[0] === `${SYS}\\WindowsPowerShell\\v1.0\\powershell.exe` && r.argv[4]?.includes('Invoke-WebRequest'))
  expect(ps!.argv.slice(1, 4)).toEqual(['-NoProfile', '-NonInteractive', '-Command'])
  expect(ps!.argv[4]).toContain('Invoke-WebRequest -UseBasicParsing -Uri $env:AI_ROOM_FETCH_URL -OutFile $env:AI_ROOM_FETCH_OUT')
  expect(ps!.argv[4]).not.toContain('python.org')
  expect(ps!.argv[4]).not.toContain('New-Item') // no folder made there: the try's own is used
  expect(ps!.env?.AI_ROOM_FETCH_DIR).toBeUndefined()
  expect(ps!.env?.AI_ROOM_FETCH_URL).toBe(PIN.url)
  expect(ps!.env?.AI_ROOM_FETCH_OUT).toMatch(/^\.ai-room\\python\\3\.14\.10-[0-9a-z]+\\python\.zip\.part$/)
  expect(setupRuns(w).some(r => r.argv[4] === 'private-python')).toBe(true)
})

test('neither can connect (curl timed out): the owner gets the guided step, python.org and 再試一次', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { fail: new Set(['curl-throws', 'powershell']) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  const say = (await texts(pane)).find((t: string) => t.startsWith('面板說：'))
  expect(say).toContain('下載 Python 沒有成功：連不上 python.org')
  expect(say).toContain('Python 3.14（64 位元）')
  expect(say).toContain('傳給 IT')
  const links = await pane.findAll({ type: 'Link' })
  expect(links.map((l: any) => [l.props.label, l.props.href])).toEqual([['打開 python.org', 'https://www.python.org/downloads/windows/']])
  expect((await pane.find({ type: 'Button', key: 'act-get-python' }))?.props.label).toBe('再試一次')
  expect(tool(w, 'certutil.exe')).toEqual([])
  expect(setupRuns(w)).toEqual([])
  await press(pane) // 再試一次 downloads again, into a folder of its own
  const outs = tool(w, 'curl.exe').map(r => r.argv[r.argv.indexOf('--output') + 1])
  expect(outs.length).toBe(2)
  expect(outs[0]).not.toBe(outs[1])
})

test('a hash that is not the pinned one: nothing unpacked or run, and nothing removed (no record of it)', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { hash: 'cd'.repeat(32) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(w.removed).toEqual([])
  expect(tool(w, 'tar.exe')).toEqual([])
  expect(setupRuns(w)).toEqual([])
  expect((await texts(pane)).find((t: string) => t.startsWith('面板說：'))).toContain('下載的檔案和官方的不一樣，沒有用它')
})

test('a try never downloads into a folder that is already there', async ($, on) => {
  mock.clock(on)
  const asked: string[] = []
  const w = engine(on, { taken: (path: string) => asked.push(path) === 1 }) // the first name is taken
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  const [curl] = tool(w, 'curl.exe')
  const zip = curl!.argv[curl!.argv.indexOf('--output') + 1]!
  expect(asked.length).toBe(2)
  expect(asked[0]!.startsWith(`${ROOM}\\python\\3.14.10-`)).toBe(true)
  expect(`${HOME}\\${zip}`).toBe(`${asked[1]}\\python.zip.part`)
  expect(w.removed).toEqual([])
})

async function failsWith($: any, on: any, fail: string, words: string) {
  mock.clock(on)
  const w = engine(on, { fail: new Set([fail]) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect((await texts(pane)).find((t: string) => t.startsWith('面板說：'))).toContain(words)
  expect(setupRuns(w)).toEqual([])
}

test('tar fails: it says so, and nothing runs', async ($, on) => failsWith($, on, 'tar', '解壓縮失敗'))

test('this computer will not run the new Python (AppLocker): it says so', async ($, on) =>
  failsWith($, on, 'probe', '這台電腦不讓這個 Python 執行'))

test('the new Python refuses its copy (the zip is not the pinned one): stuck, 再試一次', async ($, on) => {
  mock.clock(on)
  engine(on, { adopt: { ok: false, why: 'hash', used: null } })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  const say = (await texts(pane)).find((t: string) => t.startsWith('面板說：'))
  expect(say).toContain('下載 Python 沒有成功：下載的檔案和官方的不一樣，沒有用它')
  expect((await pane.find({ type: 'Button', key: 'act-get-python' }))?.props.label).toBe('再試一次')
})

test('two sides at once: the copy python.txt already names is the one used', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { adopt: { ok: true, why: 'other_copy', used: OTHER } })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  await pane.press({ key: 'recheck' })
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(`${ROOM}\\python\\${OTHER}\\python.exe`)
})

test('a finished copy is found again (python.txt, its marker); an unfinished one is not', async ($, on) => {
  mock.clock(on)
  const mark = (tag: string) => JSON.stringify({ ours: PLUGIN, tag, version: '3.14.10', sha256: SHA })
  const w = engine(on, {
    files: {
      [`${ROOM}\\python.txt`]: `python\\${OTHER}\\python.exe\r\n`,
      [`${ROOM}\\python\\${OTHER}\\.ai-room-python.json`]: mark(OTHER),
    },
    dirs: { [`${ROOM}\\python`]: ['3.14.10-unfinish1', OTHER] },
  })
  await open($)
  await $.ui.mount(PANE)
  expect(where(w)).toBeUndefined()
  expect(w.runs.some(r => r.argv[0] === `${ROOM}\\python\\3.14.10-unfinish1\\python.exe`)).toBe(false)
  expect(setupRuns(w).length > 0 && setupRuns(w).every(r => r.argv[0] === `${ROOM}\\python\\${OTHER}\\python.exe`)).toBe(true)
})

test('a leftover download with no marker is not used: the offer again', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { dirs: { [`${ROOM}\\python`]: ['3.14.10-unfinish1'] } })
  await open($)
  const pane = await $.ui.mount(PANE)
  expect((await pane.find({ type: 'Button', key: 'act-get-python' }))?.props.label).toBe('下載 Python（12.0 MB）')
  expect(setupRuns(w)).toEqual([])
})

// -------------------------------------------------------------- a try's own folder (Codex's B1F P1 3)

const claims = (w: World) => w.writes.filter(x => x.path.endsWith('\\.ai-room-fetch'))
const folderOf = (claim: string) => claim.replace(/\\\.ai-room-fetch$/, '')
const relative = (path: string) => path.slice(HOME.length + 1)

test('two panels at once: a claim the other panel holds misses, and this try downloads into a folder of its own', async ($, on) => {
  mock.clock(on)
  let first = true
  const w = engine(on, { beaten: () => (first ? !(first = false) : false) }) // the other panel's claim landed first
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  const tries = claims(w)
  expect(tries.length).toBe(2)
  expect(tries.every(x => x.ifVersion === 0)).toBe(true) // written only while absent
  const [theirs, mine] = tries.map(x => folderOf(x.path))
  expect(theirs).not.toBe(mine)
  expect(w.files[tries[0]!.path]).toBe('another panel') // theirs is left as it was
  expect(w.listed).not.toContain(theirs) // a claim that missed is given up at once, its folder not looked into
  expect(w.listed).toContain(mine)
  const used = w.runs.filter(r => r.argv[0]?.startsWith(SYS)).flatMap(r => r.argv)
  expect(used.some(a => a.includes(relative(theirs!)))).toBe(false)
  const [curl] = tool(w, 'curl.exe')
  expect(curl!.argv[curl!.argv.indexOf('--output') + 1]).toBe(`${relative(mine!)}\\python.zip.part`)
})

test('the folder gone before PowerShell runs: a new try in a new folder, nothing written into the old', async ($, on) => {
  mock.clock(on)
  let gone = ''
  const w: World = engine(on, {
    fail: new Set(['curl']),
    onTool: (exe: string) => {
      if (exe === `${SYS}\\curl.exe` && !gone) gone = folderOf(claims(w)[0]!.path)
    },
    real: (path: string) => (gone && path === gone ? undefined : path),
  })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  const [one, two] = claims(w).map(x => folderOf(x.path))
  expect(claims(w).length).toBe(2)
  expect(one).toBe(gone)
  const ps = w.runs.filter(r => r.argv[0]?.endsWith('powershell.exe') && r.argv[4]?.includes('Invoke-WebRequest'))
  expect(ps.length).toBe(1) // not run for the folder that went away
  expect(ps[0]!.env?.AI_ROOM_FETCH_OUT).toBe(`${relative(two!)}\\python.zip.part`)
  expect(tool(w, 'tar.exe')[0]!.argv.slice(-1)).toEqual([relative(two!)])
  expect(w.removed).toEqual([])
})

test('a folder that lands elsewhere (a link put there) is not this try\'s: nothing runs into it', async ($, on) => {
  mock.clock(on)
  const w: World = engine(on, { real: (path: string) => (path.includes('\\python\\3.14.10-') ? 'D:\\elsewhere' : path) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(tool(w, 'curl.exe')).toEqual([])
  expect(w.removed).toEqual([])
  expect((await texts(pane)).find((t: string) => t.startsWith('面板說：'))).toContain('下載 Python 沒有成功')
})

// -------------------------------------------------------------- the bundled copy answers as itself (Codex's B1F added 2)

const FOUND = {
  [`${ROOM}\\python.txt`]: `python\\${OTHER}\\python.exe\r\n`,
  [`${ROOM}\\python\\${OTHER}\\.ai-room-python.json`]: JSON.stringify({ ours: PLUGIN, tag: OTHER, version: '3.14.10', sha256: SHA }),
}
const OTHER_EXE = `${ROOM}\\python\\${OTHER}\\python.exe`

for (const [what, answer] of [
  ['another version (3.13.5)', (exe: string) => ({ path: exe, version: '3.13.5' })],
  ['another python.exe', () => ({ path: 'C:\\Python314\\python.exe', version: '3.14.10' })],
] as const) {
  test(`a marked copy whose python.exe answers ${what} is not taken for the room's own`, async ($, on) => {
    mock.clock(on)
    const w = engine(on, { files: { ...FOUND }, dirs: { [`${ROOM}\\python`]: [OTHER] }, answer })
    await open($)
    const pane = await $.ui.mount(PANE)
    expect(setupRuns(w).some(r => r.argv[0] === OTHER_EXE)).toBe(false)
    expect((await pane.find({ type: 'Button', key: 'act-get-python' }))?.props.label).toBe('下載 Python（12.0 MB）')
  })
}

test('the copy kept for the session is asked again before 開始設定', async ($, on) => {
  mock.clock(on)
  let version = '3.14.10'
  const w = engine(on, { files: { ...FOUND }, dirs: { [`${ROOM}\\python`]: [OTHER] }, begin: true,
    answer: (exe: string) => ({ path: exe, version }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  expect(setupRuns(w).some(r => r.argv[0] === OTHER_EXE)).toBe(true)
  version = '3.13.5' // the copy changed since it was found
  await pane.press({ key: 'act-begin' })
  expect(setupRuns(w).some(r => r.argv.slice(4, 6).join(' ') === 'do begin')).toBe(false)
  expect(w.runs.filter(r => r.argv[0] === OTHER_EXE && r.argv.includes('sqlite3')).length).toBeGreaterThan(1)
})

test('a copy that still answers as itself: 開始設定 runs with it', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { files: { ...FOUND }, dirs: { [`${ROOM}\\python`]: [OTHER] }, begin: true })
  await open($)
  const pane = await $.ui.mount(PANE)
  await pane.press({ key: 'act-begin' })
  const begun = setupRuns(w).filter(r => r.argv.slice(4, 6).join(' ') === 'do begin')
  expect(begun.length).toBe(1)
  expect(begun[0]!.argv[0]).toBe(OTHER_EXE)
})

// -------------------------------------------------------------- the present check; the folder made first (Codex's B1F2 P1-P3)

const mkdirs = (w: World) => w.runs.filter(r => r.argv[0]?.endsWith('powershell.exe') && r.argv[4]?.includes('mkdir'))
const probes = (w: World, exe: string) => w.runs.filter(r => r.argv[0] === exe && r.argv[2] === '-c')

test('the folder is made first, alone: cmd mkdir by fixed arguments, the path and cmd in the environment', async ($, on) => {
  mock.clock(on)
  const w = engine(on)
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  const [mk] = mkdirs(w)
  expect(mk!.argv[0]).toBe(`${SYS}\\WindowsPowerShell\\v1.0\\powershell.exe`)
  expect(mk!.argv.slice(1, 4)).toEqual(['-NoProfile', '-NonInteractive', '-Command'])
  expect(mk!.argv[4]).toContain("$ErrorActionPreference = 'Stop'")
  expect(mk!.argv[4]).toContain(`$i.Arguments = '/d /e:on /v:off /c mkdir "%AI_ROOM_NEW_DIR%"'`)
  expect(mk!.argv[4]).not.toContain('New-Item')
  expect(mk!.argv[4]).not.toContain(ROOM) // the path never in the command
  expect(mk!.env?.AI_ROOM_CMD).toBe(`${SYS}\\cmd.exe`)
  expect(mk!.env?.AI_ROOM_NEW_DIR).toBe(folderOf(claims(w)[0]!.path))
  expect(w.runs.indexOf(mk!)).toBeLessThan(w.runs.findIndex(r => r.argv[0] === `${SYS}\\curl.exe`))
})

test('an empty folder of that name made in the gap: mkdir fails, a new name, nothing written into the other', async ($, on) => {
  mock.clock(on)
  let first = ''
  const w = engine(on, { raced: (path: string) => (first ? false : !!(first = path)) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(mkdirs(w).length).toBe(2)
  expect(claims(w).length).toBe(1)
  const mine = folderOf(claims(w)[0]!.path)
  expect(mine).not.toBe(first)
  expect(w.writes.some(x => x.path.startsWith(`${first}\\`))).toBe(false)
  const [curl] = tool(w, 'curl.exe')
  expect(curl!.argv[curl!.argv.indexOf('--output') + 1]).toBe(`${relative(mine)}\\python.zip.part`)
  expect(setupRuns(w).some(r => r.argv[4] === 'private-python')).toBe(true)
})

test('the folder moved away after tar: a new try, its Python never asked, never said to be blocked', async ($, on) => {
  mock.clock(on)
  let gone = ''
  const w: World = engine(on, {
    onTool: (exe: string) => {
      if (exe === `${SYS}\\tar.exe` && !gone) gone = folderOf(claims(w)[0]!.path)
    },
    real: (path: string) => (gone && path === gone ? undefined : path),
  })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(claims(w).length).toBe(2)
  expect(probes(w, `${gone}\\python.exe`)).toEqual([])
  const two = folderOf(claims(w)[1]!.path)
  const [adopt] = setupRuns(w).filter(r => r.argv[4] === 'private-python')
  expect(adopt!.argv[0]).toBe(`${two}\\python.exe`)
  const say = (await texts(pane)).find((t: string) => t.startsWith('面板說：'))
  expect(say).not.toContain('不讓這個 Python 執行')
  expect(w.removed).toEqual([])
})

test('a copy missing _sqlite3: the bundled one is not taken, and a fresh one is not handed over', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { files: { ...FOUND }, dirs: { [`${ROOM}\\python`]: [OTHER] }, begin: true,
    answer: (exe: string) => ({ path: exe, version: '3.14.10', missing: ['sqlite3'] }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  expect(setupRuns(w).some(r => r.argv[0] === OTHER_EXE)).toBe(false)
  expect(probes(w, OTHER_EXE)[0]!.argv.slice(-6)).toEqual(PIN.needs) // the pin's one list
  await press(pane)
  expect(setupRuns(w).some(r => r.argv[4] === 'private-python')).toBe(false)
  const say = (await texts(pane)).find((t: string) => t.startsWith('面板說：'))
  expect(say).toContain('少了討論室要用的部分')
  expect(say).not.toContain('不讓這個 Python 執行')
})

// -------------------------------------------------------------- one rule for paths, lost answers, lost tries (Codex's B1F3 P1-P2)

const SECOND = '3.14.10-aaaaaa1'
const SECOND_EXE = `${ROOM}\\python\\${SECOND}\\python.exe`
const markOf = (tag: string) => JSON.stringify({ ours: PLUGIN, tag, version: '3.14.10', sha256: SHA })
const getItems = (w: World) => w.runs.filter(r => r.argv[0]?.endsWith('powershell.exe') && r.argv[4]?.includes('Get-Item'))

test('python.txt naming a copy by its 8.3 short name: read as its long one with no Python, that copy used', async ($, on) => {
  mock.clock(on)
  const short = 'C:\\Users\\5B8F~1\\.ai-room\\python\\314~1.10-\\python.exe'
  const w = engine(on, {
    files: { [`${ROOM}\\python.txt`]: `${short}\r\n`, [`${ROOM}\\python\\${SECOND}\\.ai-room-python.json`]: markOf(SECOND),
      [`${ROOM}\\python\\${OTHER}\\.ai-room-python.json`]: markOf(OTHER) },
    dirs: { [`${ROOM}\\python`]: [SECOND, OTHER] }, // listed first, but python.txt names the other
    long: { [short]: OTHER_EXE },
  })
  await open($)
  await $.ui.mount(PANE)
  expect(where(w)).toBeUndefined() // no Python of the owner's was needed
  const [get] = getItems(w)
  expect(get!.env?.AI_ROOM_PATH).toBe(short)
  expect(get!.argv[4]).not.toContain(short) // the path never in the command
  expect(w.runs.indexOf(get!)).toBeLessThan(w.runs.findIndex(r => r.argv[2] === '-c'))
  expect(setupRuns(w).length > 0 && setupRuns(w).every(r => r.argv[0] === OTHER_EXE)).toBe(true)
})

test('python.txt naming a copy by its 8.3 short name through a folder with İ: that copy, cut from its own letters', async ($, on) => {
  mock.clock(on)
  const room = 'D:\\İİ Lab\\Straße\\.ai-room' // İ is two letters once lower-cased: no length is taken from that form
  const short = 'D:\\II~1\\STRAE~1\\AI-ROOM\\python\\314~1.10-\\python.exe'
  const exe = (tag: string) => `${room}\\python\\${tag}\\python.exe`
  const w = engine(on, {
    env: { AI_ROOM_HOME: room },
    files: { [`${room}\\python.txt`]: `${short}\r\n`, [`${room}\\python\\${SECOND}\\.ai-room-python.json`]: markOf(SECOND),
      [`${room}\\python\\${OTHER}\\.ai-room-python.json`]: markOf(OTHER) },
    dirs: { [`${room}\\python`]: [SECOND, OTHER] }, // listed first, but python.txt names the other
    long: { [short]: exe(OTHER).replace('İİ Lab', 'İİ LAB') }, // as Windows gives it back, case aside
  })
  await open($)
  await $.ui.mount(PANE)
  expect(getItems(w).every(r => r.env?.AI_ROOM_PATH === short)).toBe(true)
  expect(setupRuns(w).length > 0 && setupRuns(w).every(r => r.argv[0] === exe(OTHER))).toBe(true)
})

test('a lost answer while 「重新檢查」: the kept Python is dropped, a healthy one found, only status asked', async ($, on) => {
  mock.clock(on)
  let broken = false
  const w = engine(on, {
    files: { ...FOUND, [`${ROOM}\\python\\${SECOND}\\.ai-room-python.json`]: markOf(SECOND) },
    dirs: { [`${ROOM}\\python`]: [OTHER, SECOND] },
    answer: (exe: string) => ({ path: exe, version: '3.14.10', missing: broken && exe === OTHER_EXE ? ['sqlite3'] : [] }),
    lose: (exe: string) => broken && exe === OTHER_EXE,
  })
  await open($)
  const pane = await $.ui.mount(PANE)
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(OTHER_EXE)
  broken = true // its python314.zip taken away: it runs no setup any more
  const before = setupRuns(w).length
  await pane.press({ key: 'recheck' })
  const after = setupRuns(w).slice(before)
  expect(after.some(r => r.argv[0] === SECOND_EXE && r.argv[4] === 'status')).toBe(true)
  expect(after.slice(-1)[0]!.argv[0]).toBe(SECOND_EXE)
  await pane.press({ key: 'recheck' })
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(SECOND_EXE)
})

test('「重新檢查」 asks the kept Python again even when it still answers: one that fails its check is not used', async ($, on) => {
  mock.clock(on)
  let broken = false
  const w = engine(on, {
    files: { ...FOUND, [`${ROOM}\\python\\${SECOND}\\.ai-room-python.json`]: markOf(SECOND) },
    dirs: { [`${ROOM}\\python`]: [OTHER, SECOND] },
    answer: (exe: string) => ({ path: exe, version: '3.14.10', missing: broken && exe === OTHER_EXE ? ['sqlite3'] : [] }),
  })
  await open($)
  const pane = await $.ui.mount(PANE)
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(OTHER_EXE)
  broken = true // lost a module; plugin_setup.py itself still runs
  await pane.press({ key: 'recheck' })
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(SECOND_EXE)
})

test('an action done, its answer lost, the panel switching Python: only status is asked again, never the action', async ($, on) => {
  mock.clock(on)
  let lost = false
  const w = engine(on, {
    files: { ...FOUND, [`${ROOM}\\python\\${SECOND}\\.ai-room-python.json`]: markOf(SECOND) },
    dirs: { [`${ROOM}\\python`]: [OTHER, SECOND] }, begin: true,
    answer: (exe: string) => ({ path: exe, version: '3.14.10', missing: lost && exe === OTHER_EXE ? ['sqlite3'] : [] }),
    lose: (exe: string, args: string[]) => {
      if (args[0] !== 'do') return lost && exe === OTHER_EXE
      lost = true // the action was done; then its Python lost a file and its JSON never came
      return true
    },
  })
  await open($)
  const pane = await $.ui.mount(PANE)
  const before = setupRuns(w).length
  await pane.press({ key: 'act-begin' })
  const after = setupRuns(w).slice(before)
  expect(after.filter(r => r.argv[4] === 'do').length).toBe(1) // never repeated
  expect(after.slice(1).map(r => [r.argv[0], r.argv[4]])).toEqual([[SECOND_EXE, 'status']])
  const say = (await texts(pane)).find((t: string) => t.startsWith('面板說：'))
  expect(say).toContain('沒有再跑一次')
  expect(say).toContain('沒有好好回答')
})

test('the folder gone while tar runs and tar fails: a new try in a new folder, not reported as an unpack error', async ($, on) => {
  mock.clock(on)
  let gone = ''
  const w: World = engine(on, {
    fail: new Set(['tar']),
    onTool: (exe: string) => {
      if (exe !== `${SYS}\\tar.exe`) return
      if (!gone) gone = folderOf(claims(w)[0]!.path)
      else w.fail.delete('tar')
    },
    real: (path: string) => (gone && path === gone ? undefined : path),
  })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(claims(w).length).toBe(2)
  const two = folderOf(claims(w)[1]!.path)
  const [adopt] = setupRuns(w).filter(r => r.argv[4] === 'private-python')
  expect(adopt!.argv[0]).toBe(`${two}\\python.exe`)
  const say = (await texts(pane)).find((t: string) => t.startsWith('面板說：'))
  expect(say).not.toContain('解壓縮失敗')
})

// ---------------------------------------------------------------- B3F: THE STOP, THE GATE, the pointer check

// The owner's Python's step 1 offers the download again, so the owner can press it once more.
const RETRY = said(1, 'todo', '用這台的 Python。', { python: { version: '3.12.1', private: false } },
  { id: 'get-python', label: '下載 Python（12.0 MB）', args: [] })
const sayOf = async (pane: any) => (await texts(pane)).find((t: string) => t.startsWith('面板說：')) ?? ''

const REFUSALS: [string, (w: World) => void][] = [
  ['mismatch', (w: World) => { w.hash = 'cd'.repeat(32) }],
  ['hash', (w: World) => { w.adopt = { ok: false, why: 'hash', used: null } }],
]

for (const [name, refuse] of REFUSALS) {
  test(`one session: no connection, then not the official file (${name}), 「重新檢查」, no connection again, 「重新檢查」: the stop holds`, async ($, on) => {
    mock.clock(on)
    const w = engine(on, { fail: new Set(['curl', 'powershell']), pep514: `${MINE}\r\n`, exes: { [MINE]: MINE },
      answer: (exe: string) => ({ path: exe, version: exe === MINE ? '3.12.1' : '3.14.10' }), step1: () => RETRY })
    await open($)
    const pane = await $.ui.mount(PANE)
    await press(pane) // the download blocked: the owner's Python is used and kept for the session
    expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(MINE)
    w.fail.clear()
    refuse(w)
    const mark = w.runs.length
    await press(pane) // 「再試一次」: the file is not the official one
    expect(await sayOf(pane)).toContain('下載的檔案和官方的不一樣')
    await pane.press({ key: 'recheck' })
    expect(await sayOf(pane)).toContain('下載的檔案和官方的不一樣')
    expect(await sayOf(pane)).toContain('不改用這台別的 Python')
    w.fail = new Set(['curl', 'powershell'])
    await press(pane) // a later try fails on the network: it does not lift the stop
    expect(await sayOf(pane)).toContain('連不上 python.org')
    expect(await sayOf(pane)).toContain('不改用這台別的 Python')
    await pane.press({ key: 'recheck' })
    expect(await sayOf(pane)).toContain('不改用這台別的 Python')
    expect(w.runs.slice(mark).some(r => r.argv[0] === MINE)).toBe(false) // not run, not even the one kept before
  })
}

test('not the official file, then a download whose SHA-256 is verified: the stop lifts and the room\'s own Python runs setup', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { hash: 'cd'.repeat(32), pep514: `${MINE}\r\n`, exes: { [MINE]: MINE } })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
  w.hash = SHA
  await press(pane)
  expect(await sayOf(pane)).toBe(`面板說：${STEP1.say}`)
  const [adopt] = setupRuns(w).filter(r => r.argv[4] === 'private-python')
  await pane.press({ key: 'recheck' })
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(adopt!.argv[0])
  expect(owners(w)).toEqual([])
})

test('not the official file, then a verified download that cannot unpack: the stop is lifted, the owner\'s Python may be used', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { hash: 'cd'.repeat(32), pep514: `${MINE}\r\n`, exes: { [MINE]: MINE },
    answer: (exe: string) => ({ path: exe, version: exe === MINE ? '3.12.1' : '3.14.10' }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(owners(w)).toEqual([])
  w.hash = SHA
  w.fail.add('tar')
  await press(pane)
  expect(await sayOf(pane)).toContain('改用這台已經裝好的 Python 3.12.1')
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(MINE)
})

test('THE GATE for every source: registered and install manager Pythons inside the project are not run; a probe answering from there or the Store is refused', async ($, on) => {
  mock.clock(on)
  const PROJECT = 'D:\\work\\專案'
  const LOCAL = `${HOME}\\AppData\\Local`
  const REG_IN = `${PROJECT}\\py\\python.exe`
  const MANAGED = `${LOCAL}\\Python\\pythoncore-3.13-64\\python.exe` // lands inside the project
  const [SAYS_PROJECT, SAYS_STORE] = ['C:\\A\\python.exe', 'C:\\B\\python.exe']
  const THERE = `${PROJECT}\\x\\python.exe`
  const STORE = 'C:\\Program Files\\WindowsApps\\PythonSoftwareFoundation.Python.3.12_x\\python.exe'
  const w = engine(on, { fail: new Set(['tar']), project: PROJECT, env: { LOCALAPPDATA: LOCAL },
    pep514: `${REG_IN}\r\n${SAYS_PROJECT}\r\n${SAYS_STORE}\r\n`,
    dirs: { [`${LOCAL}\\Python`]: ['pythoncore-3.13-64'] },
    exes: { [REG_IN]: REG_IN, [MANAGED]: `${PROJECT}\\rt\\python.exe`, [SAYS_PROJECT]: SAYS_PROJECT, [SAYS_STORE]: SAYS_STORE, [THERE]: THERE },
    answer: (exe: string) => ({ path: exe === SAYS_PROJECT ? THERE : exe === SAYS_STORE ? STORE : exe, version: '3.12.1' }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(owners(w).map(r => r.argv[0])).toEqual([SAYS_PROJECT, SAYS_STORE])
  expect(setupRuns(w)).toEqual([])
  const say = await sayOf(pane)
  expect(say).toContain(`在這個專案資料夾裡的 Python 沒有試：${REG_IN}、${THERE}、${MANAGED}`)
  expect(say).toContain('Microsoft Store 版的 Python 不能用')
})

test('THE GATE: setup is given the checked real file; a probe naming another file is refused, its 8.3 name of the same file passes', async ($, on) => {
  mock.clock(on)
  const [LINK, REAL] = ['C:\\bin\\python.exe', 'C:\\Python312\\python.exe']
  const [ODD, ELSE] = ['C:\\A\\python.exe', 'C:\\Other\\python.exe']
  const [LONG, SHORT] = ['C:\\Program Files\\Python\\python.exe', 'C:\\PROGRA~1\\Python\\python.exe']
  const w = engine(on, { fail: new Set(['tar']), pep514: `${ODD}\r\n${LONG}\r\n`, where: `${LINK}\r\n`,
    exes: { [ODD]: ODD, [ELSE]: ELSE, [LONG]: LONG, [SHORT]: LONG, [LINK]: REAL, [REAL]: REAL },
    answer: (exe: string) => ({ path: exe === ODD ? ELSE : exe === LONG ? SHORT : exe, version: '3.12.1' }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(setupRuns(w).map(r => r.argv[0])).toEqual([LONG]) // the 8.3 answer is the same file
  expect(await sayOf(pane)).toContain(`改用這台已經裝好的 Python 3.12.1（${LONG}）`)
})

test('THE GATE: a link on the PATH runs, and runs setup, as the real file it lands on', async ($, on) => {
  mock.clock(on)
  const [LINK, REAL] = ['C:\\bin\\python.exe', 'C:\\Python312\\python.exe']
  const w = engine(on, { fail: new Set(['tar']), where: `${LINK}\r\n`, exes: { [LINK]: REAL, [REAL]: REAL },
    answer: (exe: string) => ({ path: exe, version: '3.12.1' }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(owners(w).map(r => r.argv[0])).toEqual([REAL])
  expect(setupRuns(w).map(r => r.argv[0])).toEqual([REAL])
})

test('a fallback Python python.txt cannot name (no ASCII short path): no 「開始設定」 with it, and the panel says why', async ($, on) => {
  mock.clock(on)
  const CN = 'D:\\王小明的\\python.exe'
  const NOTE = `Python 的位置有英文以外的字，而且這台沒有它的短名稱：${CN}。請把 Python 裝在只有英文的路徑（例如 C:\\Python312），或讓設定面板下載討論室自己的 Python。`
  const w = engine(on, { fail: new Set(['curl', 'powershell']), pep514: `${CN}\r\n`, exes: { [CN]: CN },
    answer: (exe: string) => ({ path: exe, version: '3.12.1', ...(exe === CN ? { note: NOTE } : {}) }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(setupRuns(w)).toEqual([]) // the pointer check came with the probe: no setup ran with it
  expect(owners(w)[0]!.argv[4]).toMatch(/[\\/]lib$/) // asked with this plugin's own plugin_life
  const say = await sayOf(pane)
  expect(say).toContain(`沒有用的 Python：${NOTE}`)
  expect(say).not.toContain('改用這台已經裝好的')
  expect((await pane.find({ type: 'Button', key: 'act-get-python' }))?.props.label).toBe('再試一次')
  await pane.press({ key: 'recheck' })
  expect(setupRuns(w).some(r => r.argv[0] === CN)).toBe(false)
})

// ---------------------------------------------------------------- B3F2: the stop lifted last; THE PARSER; the kept Python asked again

// After a refusal, a retry whose SHA-256 matches but whose folder goes (right after certutil, or
// while tar runs), every try: the attempt ends lost; then no connection. The stop holds throughout.
for (const lose of ['certutil', 'tar']) {
  test(`not the official file, then a verified download whose folder goes (${lose}), then no connection: the stop holds`, async ($, on) => {
    mock.clock(on)
    const gone = new Set<string>()
    const w: World = engine(on, { hash: 'cd'.repeat(32), pep514: `${MINE}\r\n`, exes: { [MINE]: MINE },
      answer: (exe: string) => ({ path: exe, version: exe === MINE ? '3.12.1' : '3.14.10' }), step1: () => RETRY,
      real: (path: string) => (gone.has(path) ? undefined : path) })
    await open($)
    const pane = await $.ui.mount(PANE)
    await press(pane)
    expect(await sayOf(pane)).toContain('不改用這台別的 Python')
    w.hash = SHA
    if (lose === 'tar') w.fail.add('tar')
    w.onTool = (exe: string) => { if (exe === `${SYS}\\${lose}.exe`) gone.add(folderOf(claims(w).slice(-1)[0]!.path)) }
    await press(pane)
    expect(gone.size).toBeGreaterThan(1)
    expect(await sayOf(pane)).toContain('不改用這台別的 Python')
    w.onTool = undefined
    w.fail = new Set(['curl', 'powershell'])
    await press(pane)
    expect(await sayOf(pane)).toContain('不改用這台別的 Python')
    expect(owners(w)).toEqual([]) // no probe of the owner's Python
    expect(setupRuns(w)).toEqual([]) // and no setup request
  })
}

// THE PARSER: the project folder however written; a real place behind \\?\ is read as itself.
for (const PROJECT of ['D:/work/專案', 'D:\\work\\專案', 'd:\\work\\專案\\']) {
  test(`THE PARSER: the project folder given as ${PROJECT}: a Python inside it is not run, one outside runs setup`, async ($, on) => {
    mock.clock(on)
    const IN = 'D:\\work\\專案\\py\\python.exe'
    const VIA = 'C:\\tools\\python.exe' // lands inside the project, named with the extended prefix
    const w = engine(on, { fail: new Set(['tar']), project: PROJECT, pep514: `${IN}\r\n${VIA}\r\n${MINE}\r\n`,
      exes: { [IN]: IN, [VIA]: '\\\\?\\D:\\work\\專案\\x\\python.exe', [MINE]: MINE },
      answer: (exe: string) => ({ path: exe, version: '3.12.1' }) })
    await open($)
    const pane = await $.ui.mount(PANE)
    await press(pane)
    expect(owners(w).map(r => r.argv[0])).toEqual([MINE])
    expect(setupRuns(w).map(r => r.argv[0])).toEqual([MINE])
  })
}

test('THE PARSER: a share named with \\\\?\\UNC\\ is still a share: never run, and the panel says it could not confirm it', async ($, on) => {
  mock.clock(on)
  const UNC = 'C:\\net\\python.exe'
  const w = engine(on, { fail: new Set(['tar']), pep514: `${UNC}\r\n`, exes: { [UNC]: '\\\\?\\UNC\\srv\\share\\python.exe' },
    answer: (exe: string) => ({ path: exe, version: '3.12.1' }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(owners(w)).toEqual([])
  expect(await sayOf(pane)).toContain(`看不出實際位置的 Python 沒有試：${UNC}`)
})

test('python.txt naming a copy relatively, under a shared folder with Chinese letters: that very copy runs setup', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { files: { [`${ROOM}\\python.txt`]: `python\\${SECOND}\\python.exe\r\n`,
    [`${ROOM}\\python\\${OTHER}\\.ai-room-python.json`]: markOf(OTHER), [`${ROOM}\\python\\${SECOND}\\.ai-room-python.json`]: markOf(SECOND) },
    dirs: { [`${ROOM}\\python`]: [OTHER, SECOND] } })
  await open($)
  await $.ui.mount(PANE)
  expect(setupRuns(w)[0]!.argv[0]).toBe(SECOND_EXE)
})

test('the owner\'s Python kept for the session no longer resolves before 開始設定: do begin is not sent, the panel says why and looks again', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { fail: new Set(['curl', 'powershell']), pep514: `${MINE}\r\n`, exes: { [MINE]: MINE },
    answer: (exe: string) => ({ path: exe, version: '3.12.1' }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane) // the download blocked: the owner's Python picked, its step 1 offers 開始設定
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(MINE)
  w.exes![MINE] = undefined // its real place can no longer be read
  const mark = w.runs.length
  await pane.press({ key: 'act-begin' })
  expect(setupRuns(w).some(r => r.argv.slice(4, 6).join(' ') === 'do begin')).toBe(false)
  expect(w.runs.slice(mark).some(r => r.argv[0] === MINE)).toBe(false)
  expect(await sayOf(pane)).toContain(`這個對話先前選用的 Python（${MINE}）現在看不出實際位置，沒有用它`)
  expect(w.runs.slice(mark).some(r => r.argv[0]?.endsWith('powershell.exe') && String(r.argv[4]).includes('PSChildName'))).toBe(true)
})

test('the owner\'s Python kept for the session still passes: 開始設定 runs with it, asked once more with the pointer check', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { fail: new Set(['curl', 'powershell']), pep514: `${MINE}\r\n`, exes: { [MINE]: MINE },
    answer: (exe: string) => ({ path: exe, version: '3.12.1' }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  await pane.press({ key: 'act-begin' })
  const begun = setupRuns(w).filter(r => r.argv.slice(4, 6).join(' ') === 'do begin')
  expect(begun.map(r => r.argv[0])).toEqual([MINE])
  const before = w.runs[w.runs.indexOf(begun[0]!) - 1]! // right before it: the probe with the pointer check
  expect([before.argv[0], before.argv[2]]).toEqual([MINE, '-c'])
  expect(before.argv[4]).toMatch(/[\\/]lib$/)
})

// ---------------------------------------------------------------- B3F3: the stop lifts after the finish; THE ENTRY checks the kept Python

const LOST_FINISH = '新下載的 Python 收尾時沒有回答'
const adopts = (w: World) => setupRuns(w).filter(r => r.argv[4] === 'private-python')
const statusBy = (w: World, from: number) => w.runs.slice(from).filter(r => r.argv[3]?.endsWith('plugin_setup.py') && r.argv[4] === 'status')

// No connection (the owner's Python kept), then not the official file, then a verified download in
// a folder that stays valid, whose private-python answer is lost. found: what the lost run left.
async function lostAfterStop($: any, on: any, found: 'none' | 'ours' | 'older', ready?: (w: World) => void) {
  mock.clock(on)
  const w: World = engine(on, { fail: new Set(['curl', 'powershell']), pep514: `${MINE}\r\n`, exes: { [MINE]: MINE },
    answer: (exe: string) => ({ path: exe, version: exe === MINE ? '3.12.1' : '3.14.10' }), step1: () => RETRY })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane) // net: the owner's Python used and kept
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(MINE)
  w.fail.clear()
  w.hash = 'cd'.repeat(32)
  await press(pane)
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
  w.hash = SHA
  if (found === 'older') {
    w.files[`${ROOM}\\python\\${OTHER}\\.ai-room-python.json`] = markOf(OTHER)
    w.dirs[`${ROOM}\\python`] = [OTHER]
  }
  w.lose = (_exe: string, args: string[]) => {
    if (args[0] !== 'private-python') return false
    if (found === 'ours') { // it finished, then its answer was lost
      w.files[`${ROOM}\\python\\${args[2]}\\.ai-room-python.json`] = markOf(args[2]!)
      w.dirs[`${ROOM}\\python`] = [...(w.dirs[`${ROOM}\\python`] ?? []), args[2]!]
    }
    return true
  }
  ready?.(w)
  const mark = w.runs.length
  await press(pane)
  return { w, pane, mark }
}

test('a verified download whose private-python answer is lost, no finish record: the stop holds, no Python of the owner\'s, no status', async ($, on) => {
  const { w, pane, mark } = await lostAfterStop($, on, 'none')
  expect(adopts(w).length).toBe(1)
  expect(await sayOf(pane)).toContain(LOST_FINISH)
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
  expect(statusBy(w, mark)).toEqual([])
  w.lose = undefined
  w.fail = new Set(['curl', 'powershell'])
  await press(pane) // then no connection: no fallback
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
  await pane.press({ key: 'recheck' })
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
  expect(w.runs.slice(mark).some(r => r.argv[0] === MINE)).toBe(false)
  expect(w.runs.slice(mark).some(r => String(r.argv[4]).includes('PSChildName'))).toBe(false)
})

test('the lost answer, its finish record and real path confirming this try\'s copy: status read-only with it, the stop still holds', async ($, on) => {
  const { w, pane, mark } = await lostAfterStop($, on, 'ours')
  const ours = adopts(w)[0]!.argv[0]
  const asked = statusBy(w, mark)
  expect(asked.map(r => r.argv[0])).toEqual([ours])
  expect(setupRuns({ ...w, runs: w.runs.slice(mark) }).map(r => r.argv[4])).toEqual(['private-python', 'status'])
  expect(await sayOf(pane)).toContain('沒有再跑一次')
  // the stop: with that copy gone, no Python of the owner's is used
  for (const k of Object.keys(w.files)) if (k.endsWith('.ai-room-python.json')) delete w.files[k]
  await pane.press({ key: 'recheck' })
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
  expect(w.runs.slice(mark).some(r => r.argv[0] === MINE)).toBe(false)
})

test('the lost answer with only an older finished copy: status read-only with that one, this attempt still lost, the stop holds', async ($, on) => {
  const { w, pane, mark } = await lostAfterStop($, on, 'older')
  expect(statusBy(w, mark).map(r => r.argv[0])).toEqual([`${ROOM}\\python\\${OTHER}\\python.exe`])
  delete w.files[`${ROOM}\\python\\${OTHER}\\.ai-room-python.json`]
  await pane.press({ key: 'recheck' })
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
  expect(w.runs.slice(mark).some(r => r.argv[0] === MINE)).toBe(false)
})

test('other_copy: the copy its used names is the one checked; one that does not answer as itself is not kept, nor this try\'s', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { adopt: { ok: true, why: 'other_copy', used: OTHER },
    answer: (exe: string) => ({ path: exe, version: exe.includes(OTHER) ? '3.13.0' : '3.14.10' }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(await sayOf(pane)).toContain('查不到它的完成記錄')
  expect(w.runs.some(r => r.argv[0] === `${ROOM}\\python\\${OTHER}\\python.exe` && r.argv[2] === '-c')).toBe(true)
  expect(setupRuns(w).map(r => r.argv[4])).toEqual(['private-python'])
})

// The owner's Python picked (the download blocked), then its real place can no longer be read.
async function pickedThenUnsure($: any, on: any) {
  mock.clock(on)
  const w = engine(on, { fail: new Set(['curl', 'powershell']), pep514: `${MINE}\r\n`, exes: { [MINE]: MINE },
    answer: (exe: string) => ({ path: exe, version: '3.12.1' }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(MINE)
  return { w, pane }
}
const WHY_UNSURE = `這個對話先前選用的 Python（${MINE}）現在看不出實際位置，沒有用它`

test('THE ENTRY: 「移除…」 with the kept Python no longer resolving: no removal runs with it, and the answer says why', async ($, on) => {
  const { w, pane } = await pickedThenUnsure($, on)
  w.exes![MINE] = undefined
  const mark = w.runs.length
  await pane.press({ key: 'remove' })
  expect(w.runs.slice(mark).some(r => r.argv[0] === MINE)).toBe(false)
  expect(setupRuns(w).slice(-0).some(r => r.argv[4] === 'removal')).toBe(false)
  expect((await texts(pane)).some((t: string) => t.includes(WHY_UNSURE))).toBe(true)
})

test('THE ENTRY: status with the kept Python no longer resolving: not run with it, and the answer says why', async ($, on) => {
  const { w, pane } = await pickedThenUnsure($, on)
  await pane.press({ key: 'remove' }) // the look runs with it while it still resolves
  expect(setupRuns(w).slice(-1)[0]!.argv.slice(0, 5)).toEqual([MINE, '-I', '-B', setupRuns(w)[0]!.argv[3], 'removal'])
  w.exes![MINE] = undefined
  const mark = w.runs.length
  await pane.press({ key: 'remove-back' }) // back to setup: status
  expect(w.runs.slice(mark).some(r => r.argv[0] === MINE)).toBe(false)
  expect(await sayOf(pane)).toContain(WHY_UNSURE)
})

test('an ordinary step\'s answer lost: the Python found again is checked, status asked once, the step sent once', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { fail: new Set(['curl', 'powershell']), pep514: `${MINE}\r\n`, exes: { [MINE]: MINE },
    answer: (exe: string) => ({ path: exe, version: '3.12.1' }), lose: (_e: string, args: string[]) => args[0] === 'do' })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  const mark = w.runs.length
  await pane.press({ key: 'act-begin' })
  const after = w.runs.slice(mark)
  const sent = after.filter(r => r.argv[4] === 'do')
  expect(sent.length).toBe(1)
  const rest = after.slice(after.indexOf(sent[0]!) + 1)
  const probe = rest.findIndex(r => r.argv[0] === MINE && r.argv[2] === '-c') // found again, checked
  const status = rest.findIndex(r => r.argv[4] === 'status')
  expect(probe).toBeGreaterThanOrEqual(0)
  expect(status).toBeGreaterThan(probe)
  expect(rest.filter(r => r.argv[4] === 'status').length).toBe(1)
})

// ---------------------------------------------------------------- B3F4: THE READER, THE FINISH, THE LAUNCH's disk check

const UNCONFIRMED = '查不到它的完成記錄'
const TRY_EXE = /^C:\\Users\\王小明\\\.ai-room\\python\\3\.14\.10-[0-9a-z]{12}\\python\.exe$/ // a try's own copy

// No connection (the owner's Python used and kept), then not the official file: THE STOP is set,
// and the next download's SHA-256 will match.
async function stopped($: any, on: any, more: Partial<World> = {}) {
  mock.clock(on)
  const w: World = engine(on, { fail: new Set(['curl', 'powershell']), pep514: `${MINE}\r\n`, exes: { [MINE]: MINE },
    answer: (exe: string) => ({ path: exe, version: exe === MINE ? '3.12.1' : '3.14.10' }), step1: () => RETRY, ...more })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane)
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(MINE)
  w.fail.clear()
  w.hash = 'cd'.repeat(32)
  await press(pane)
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
  w.hash = SHA
  return { w, pane }
}

// THE STOP still holds: with no finished copy of ours left, a download that cannot connect, and
// 「重新檢查」 after it, use no Python of the owner's.
async function stopHolds(w: World, pane: any, mark: number) {
  for (const k of Object.keys(w.files)) if (k.endsWith('.ai-room-python.json')) delete w.files[k]
  w.finish = undefined
  w.lose = undefined
  w.fail = new Set(['curl', 'powershell'])
  await pane.press({ key: 'recheck' }) // what the pane offers now (after a read-only status, too)
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
  await press(pane)
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
  await pane.press({ key: 'recheck' })
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
  expect(w.runs.slice(mark).some(r => r.argv[0] === MINE)).toBe(false)
}

test('B3F4: an older copy whose python.exe lands elsewhere, the finish answer lost: never started, no probe, no status', async ($, on) => {
  const { w, pane, mark } = await lostAfterStop($, on, 'older', (w: World) => { w.exes![OTHER_EXE] = 'D:\\elsewhere\\python.exe' })
  expect(w.runs.slice(mark).filter(r => r.argv[0] === OTHER_EXE)).toEqual([])
  expect(statusBy(w, mark)).toEqual([])
  expect(await sayOf(pane)).toContain(LOST_FINISH)
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
})

test('B3F4: the kept copy\'s real place can no longer be read: 「移除…」 starts nothing with it, no probe, no removal', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { files: { ...FOUND }, dirs: { [`${ROOM}\\python`]: [OTHER] } })
  await open($)
  const pane = await $.ui.mount(PANE)
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(OTHER_EXE)
  w.exes = { [OTHER_EXE]: undefined }
  const mark = w.runs.length
  await pane.press({ key: 'remove' })
  expect(w.runs.slice(mark).filter(r => r.argv[0] === OTHER_EXE)).toEqual([])
  expect(setupRuns(w).some(r => r.argv[4] === 'removal')).toBe(false)
})

test('B3F4: a finish answer with this try\'s finish record but used malformed: unconfirmed, the stop stays, no fallback after', async ($, on) => {
  const { w, pane } = await stopped($, on)
  w.finish = (a: any) => { a.facts.private.used = '3.14.10'; return a }
  const mark = w.runs.length
  await press(pane)
  expect(adopts(w).length).toBe(1)
  expect(await sayOf(pane)).toContain(UNCONFIRMED)
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
  await stopHolds(w, pane, mark)
})

test('B3F4: a finish answer whose facts are null: lost, no crash, and 「重新檢查」 does not reuse the earlier no-connection', async ($, on) => {
  mock.clock(on)
  const w = engine(on, { fail: new Set(['curl', 'powershell']), pep514: `${MINE}\r\n`, exes: { [MINE]: MINE },
    answer: (exe: string) => ({ path: exe, version: exe === MINE ? '3.12.1' : '3.14.10' }), step1: () => RETRY,
    adopt: { ok: false, why: 'hash', used: null }, finish: (a: any) => ({ ...a, facts: null }) })
  await open($)
  const pane = await $.ui.mount(PANE)
  await press(pane) // no connection: the owner's Python used and kept
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(MINE)
  w.fail.clear()
  const mark = w.runs.length
  await press(pane) // a verified download; its finish answer's facts are null (no finish record left)
  expect(adopts(w).length).toBe(1)
  expect(await sayOf(pane)).toContain(LOST_FINISH)
  expect(await sayOf(pane)).not.toContain('面板出錯了')
  await pane.press({ key: 'recheck' })
  expect(w.runs.slice(mark).some(r => r.argv[0] === MINE)).toBe(false)
  expect((await pane.find({ type: 'Button', key: 'act-get-python' }))?.props.label).toBe('下載 Python（12.0 MB）')
})

test('B3F4: python.txt held open, an older finished copy chosen: note_busy names it, the stop lifts, the hint stays, 開始設定 runs with it', async ($, on) => {
  const { w, pane } = await stopped($, on, { adopt: { ok: false, why: 'note_busy', used: OTHER } })
  await press(pane)
  const say = await sayOf(pane)
  expect(say).toContain('python.txt 被占用')
  expect(say).not.toContain('下載 Python 沒有成功')
  expect((await pane.find({ type: 'Button', key: 'act-begin' }))?.props.label).toBe('開始設定')
  await pane.press({ key: 'act-begin' })
  const begun = setupRuns(w).filter(r => r.argv.slice(4, 6).join(' ') === 'do begin')
  expect(begun.map(r => r.argv[0])).toEqual([OTHER_EXE])
})

// B3F5: the pending switch (python-switch.json, in the answer's pending) is for the hint only; the
// copy chosen is what this download's choice record says, and the answer agrees with it.
for (const [name, pending] of [['names this try', (tag: string) => ({ to: `python\\${tag}\\python.exe`, left: ['switch'] })],
  ['names no copy', () => ({ to: null, left: ['switch'] })], ['is missing', () => undefined]] as const) {
  test(`B3F5: note_busy whose pending switch ${name}, its record and used naming the older copy: that copy is kept, the hint stays`, async ($, on) => {
    const { w, pane } = await stopped($, on, { adopt: { ok: false, why: 'note_busy', used: OTHER } })
    w.finish = (a: any, tag: string) => {
      const p = pending(tag)
      if (p === undefined) delete a.facts.private.pending
      else a.facts.private.pending = p
      return a
    }
    await press(pane)
    expect(await sayOf(pane)).toContain('python.txt 被占用')
    expect(await sayOf(pane)).not.toContain('下載 Python 沒有成功')
    await pane.press({ key: 'act-begin' })
    const begun = setupRuns(w).filter(r => r.argv.slice(4, 6).join(' ') === 'do begin')
    expect(begun.map(r => r.argv[0])).toEqual([OTHER_EXE])
  })
}

test('B3F4: other_copy naming a finished older copy, the answer\'s tag another download\'s: unconfirmed, the stop stays', async ($, on) => {
  const { w, pane } = await stopped($, on, { adopt: { ok: true, why: 'other_copy', used: OTHER } })
  w.finish = (a: any) => { a.facts.private.tag = SECOND; return a }
  const mark = w.runs.length
  await press(pane)
  expect(await sayOf(pane)).toContain(UNCONFIRMED)
  await stopHolds(w, pane, mark)
})

test('B3F4: after the stop, other_copy naming the older copy actually chosen: the stop lifts and that copy runs setup', async ($, on) => {
  const { w, pane } = await stopped($, on, { adopt: { ok: true, why: 'other_copy', used: OTHER } })
  await press(pane)
  expect(await sayOf(pane)).toBe(`面板說：${STEP1.say}`)
  await pane.press({ key: 'recheck' })
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(OTHER_EXE)
  for (const k of Object.keys(w.files)) if (k.endsWith('.ai-room-python.json')) delete w.files[k]
  w.fail = new Set(['curl', 'powershell'])
  await pane.press({ key: 'recheck' })
  await press(pane) // lifted: a download that cannot connect may use the owner's Python again
  expect(await sayOf(pane)).toContain('改用這台已經裝好的 Python 3.12.1')
})

test('B3F4: after the stop, a verified download whose python.exe has no readable real place: no probe, no private-python, the stop stays', async ($, on) => {
  const { w, pane } = await stopped($, on)
  w.real = (path: string) => (TRY_EXE.test(path) ? undefined : path)
  const mark = w.runs.length
  await press(pane)
  expect(tool(w, 'tar.exe').length).toBeGreaterThan(0) // verified and unpacked in a folder still its own
  expect(w.runs.slice(mark).filter(r => TRY_EXE.test(r.argv[0] ?? ''))).toEqual([])
  expect(await sayOf(pane)).toContain('看不出它在磁碟上的實際位置')
  expect(await sayOf(pane)).toContain('不改用這台別的 Python')
  expect(await sayOf(pane)).not.toContain('不讓這個 Python 執行')
  w.real = undefined
  await stopHolds(w, pane, mark)
})

test('B3F4: after the stop, a verified download Windows will not run, its python.exe confirmed in place: blocked, the owner\'s Python may be used', async ($, on) => {
  const { w, pane } = await stopped($, on)
  w.refuse = (exe: string) => TRY_EXE.test(exe)
  await press(pane)
  expect(adopts(w)).toEqual([])
  expect(await sayOf(pane)).toContain('改用這台已經裝好的 Python 3.12.1')
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(MINE)
})

test('B3F4: a copy in a shared folder named by its 8.3 short name, really under Chinese letters: in its place, it runs setup', async ($, on) => {
  mock.clock(on)
  const [SHORT, LONG] = ['D:\\5B8F~1\\.ai-room', 'D:\\資料 王小明\\.ai-room']
  const w = engine(on, { env: { AI_ROOM_HOME: SHORT },
    files: { [`${SHORT}\\python\\${OTHER}\\.ai-room-python.json`]: markOf(OTHER) },
    dirs: { [`${SHORT}\\python`]: [OTHER] },
    real: (path: string) => (path.startsWith(SHORT) ? LONG + path.slice(SHORT.length) : path) })
  await open($)
  await $.ui.mount(PANE)
  const exe = `${SHORT}\\python\\${OTHER}\\python.exe`
  expect(setupRuns(w).length > 0 && setupRuns(w).every(r => r.argv[0] === exe)).toBe(true)
})

test('B3F4: a normal finish after the stop lifts it as before', async ($, on) => {
  const { w, pane } = await stopped($, on)
  await press(pane)
  expect(await sayOf(pane)).toBe(`面板說：${STEP1.say}`)
  const [adopt] = adopts(w)
  expect(adopt!.argv[0]).toMatch(TRY_EXE)
  await pane.press({ key: 'recheck' })
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(adopt!.argv[0])
})

// THE READER and THE FINISH, field by field: each fact that decides the stop, the copy or the
// fallback, of a wrong type or missing, ends the try lost or unconfirmed, and THE STOP holds.
const BUSY = { ok: false, why: 'note_busy', used: null }
const BAD_FINISH: [string, 'lost' | 'unconfirmed', (a: any) => any, Record<string, unknown>?][] = [
  ['facts null', 'lost', a => ({ ...a, facts: null })],
  ['facts missing', 'lost', a => { delete a.facts; return a }],
  ['facts a list', 'lost', a => ({ ...a, facts: [a.facts] })],
  ['lost as text', 'lost', a => { a.facts.lost = 'no'; return a }],
  ['private null', 'lost', a => { a.facts.private = null; return a }],
  ['private as text', 'lost', a => { a.facts.private = 'adopted'; return a }],
  ['private missing', 'unconfirmed', a => { delete a.facts.private; return a }],
  ['ok as text', 'lost', a => { a.facts.private.ok = 'true'; return a }],
  ['ok missing', 'unconfirmed', a => { delete a.facts.private.ok; return a }],
  ['why a number', 'lost', a => { a.facts.private.why = 1; return a }],
  ['why missing', 'unconfirmed', a => { delete a.facts.private.why; return a }],
  ['why a download\'s own (net)', 'unconfirmed', a => { a.facts.private.ok = false; a.facts.private.why = 'net'; return a }],
  ['tag a number', 'lost', a => { a.facts.private.tag = 3; return a }],
  ['tag missing', 'unconfirmed', a => { delete a.facts.private.tag; return a }],
  ['used a number', 'lost', a => { a.facts.private.used = 3; return a }],
  ['used missing', 'unconfirmed', a => { delete a.facts.private.used; return a }],
  ['used null', 'unconfirmed', a => { a.facts.private.used = null; return a }],
  ['pending as text', 'lost', a => { a.facts.private.pending = 'python.txt'; return a }, BUSY],
  // B3F5: a pending switch missing or naming no copy decides nothing (the choice record does): above.
  ['used another copy than the record\'s', 'unconfirmed', a => { a.facts.private.used = OTHER; return a }, BUSY],
]

for (const [name, ends, finish, adopt] of BAD_FINISH) {
  test(`B3F4 table: a finish answer with ${name}: ${ends}, the stop holds`, async ($, on) => {
    const { w, pane } = await stopped($, on, adopt ? { adopt } : {})
    w.finish = finish
    const mark = w.runs.length
    await press(pane)
    expect(adopts(w).length).toBe(1)
    const say = await sayOf(pane)
    expect(say).not.toContain('面板出錯了')
    expect(say).toContain(ends === 'lost' ? '沒有好好回答' : UNCONFIRMED)
    await stopHolds(w, pane, mark)
  })
}

// ---------------------------------------------------------------- B3F5: THE CHOICE RECORD; THE LAUNCH carries why it did not start

const tagOfTry = (w: World) => adopts(w)[0]!.argv[6]! // private-python --tag <tag>
const recordOf = (w: World, tag: string) => w.files[`${ROOM}\\state\\python-finish-${tag}.json`]

// Two finished older copies of the pin on disk (A = OTHER, B = SECOND), put there after the stop.
function twoOlder(w: World) {
  for (const tag of [OTHER, SECOND]) w.files[`${ROOM}\\python\\${tag}\\.ai-room-python.json`] = markOf(tag)
  w.dirs[`${ROOM}\\python`] = [OTHER, SECOND]
}

test('B3F5 (a): two finished older copies, A chosen as its record says, other_copy\'s used naming B: unconfirmed, B never runs, the stop stays', async ($, on) => {
  const { w, pane } = await stopped($, on, { adopt: { ok: true, why: 'other_copy', used: OTHER } })
  twoOlder(w)
  w.finish = (a: any) => { a.facts.private.used = SECOND; return a }
  const mark = w.runs.length
  await press(pane)
  expect(adopts(w).length).toBe(1)
  expect(JSON.parse(recordOf(w, tagOfTry(w))!).used).toBe(OTHER)
  expect(await sayOf(pane)).toContain(UNCONFIRMED)
  expect(w.runs.slice(mark).filter(r => r.argv[0] === SECOND_EXE)).toEqual([])
  await stopHolds(w, pane, mark)
  expect(w.runs.slice(mark).filter(r => r.argv[0] === SECOND_EXE)).toEqual([])
})

test('B3F5 (b): note_busy, python-switch.json naming A as the record does, used and pending.to naming B: unconfirmed, B never runs, the stop stays', async ($, on) => {
  const { w, pane } = await stopped($, on, { adopt: { ok: false, why: 'note_busy', used: OTHER } })
  twoOlder(w)
  w.files[`${ROOM}\\state\\python-switch.json`] = JSON.stringify({ to: `python\\${OTHER}\\python.exe`, zips: [], why: 'busy', left: ['switch'] })
  w.finish = (a: any) => {
    a.facts.private.used = SECOND
    a.facts.private.pending.to = `python\\${SECOND}\\python.exe`
    return a
  }
  const mark = w.runs.length
  await press(pane)
  expect(JSON.parse(recordOf(w, tagOfTry(w))!).used).toBe(OTHER)
  expect(await sayOf(pane)).toContain(UNCONFIRMED)
  expect(w.runs.slice(mark).filter(r => r.argv[0] === SECOND_EXE)).toEqual([])
  expect((await pane.find({ type: 'Button', key: 'act-begin' }))).toBeFalsy()
  await stopHolds(w, pane, mark)
  expect(w.runs.slice(mark).filter(r => r.argv[0] === SECOND_EXE)).toEqual([])
})

test('B3F5 (c): a first setup with no python.txt, a normal finish whose choice record is missing: unconfirmed, the stop stays', async ($, on) => {
  const { w, pane } = await stopped($, on)
  expect(w.files[`${ROOM}\\python.txt`]).toBeUndefined()
  w.record = () => undefined // its write failed
  const mark = w.runs.length
  await press(pane)
  expect(adopts(w).length).toBe(1)
  expect(await sayOf(pane)).toContain(UNCONFIRMED)
  await stopHolds(w, pane, mark)
})

test('B3F5 (c): a first setup with no python.txt, other_copy with its choice record: accepted, the stop lifts, that copy runs setup', async ($, on) => {
  const { w, pane } = await stopped($, on, { adopt: { ok: true, why: 'other_copy', used: OTHER } })
  expect(w.files[`${ROOM}\\python.txt`]).toBeUndefined()
  await press(pane)
  expect(await sayOf(pane)).toBe(`面板說：${STEP1.say}`)
  await pane.press({ key: 'recheck' })
  expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(OTHER_EXE)
})

test('B3F5 (d): the try\'s python.exe unreadable on disk twice (never started), readable at a later look: unconfirmed, the stop stays', async ($, on) => {
  const { w, pane } = await stopped($, on)
  let looks = 0
  w.real = (path: string) => (TRY_EXE.test(path) && ++looks <= 2 ? undefined : path)
  const mark = w.runs.length
  await press(pane)
  expect(tool(w, 'tar.exe').length).toBeGreaterThan(0) // verified and unpacked in a folder still its own
  expect(w.runs.slice(mark).filter(r => TRY_EXE.test(r.argv[0] ?? ''))).toEqual([]) // no launch at all
  const say = await sayOf(pane)
  expect(say).toContain('看不出它在磁碟上的實際位置')
  expect(say).toContain('不改用這台別的 Python')
  expect(say).not.toContain('不讓這個 Python 執行')
  expect(w.runs.slice(mark).some(r => r.argv[0] === MINE)).toBe(false)
  w.real = undefined
  await stopHolds(w, pane, mark)
})

// THE LAUNCH's outcome, row by row (B3F6: the stage is its own column): where the error came from
// (ran: no error, it ran to its end; start: the start call itself; after: the process existed, then
// something failed; unknown: the error does not say), how it went, how many starts of the try's own
// python.exe there were, and whether its place could be read at a later look. Only a refusal at the
// start stage is blocked; a refusal code from any other stage, or with none, never is, and a later
// look changes nothing.
type Stage = 'ran' | 'start' | 'after' | 'unknown'
const LAUNCHES: [string, Stage, Start, number, 'blocked' | 'unconfirmed', boolean][] = [
  ['a nonzero exit', 'ran', 'exit', 2, 'unconfirmed', false],
  ['broken output', 'ran', 'broken', 2, 'unconfirmed', false],
  ['a timeout', 'after', 'timeout', 2, 'unconfirmed', false],
  ['a timeout whose end was refused (EPERM)', 'after', 'kill-refused', 2, 'unconfirmed', false],
  ['reading its output refused (EACCES)', 'after', 'pipe', 2, 'unconfirmed', false],
  ['a refusal code alone (EACCES)', 'unknown', 'bare', 2, 'unconfirmed', false],
  ['Windows\' refusal words alone (os error 5)', 'unknown', 'os-words', 2, 'unconfirmed', false],
  ['another file\'s start refused (EACCES)', 'unknown', 'other-file', 2, 'unconfirmed', false],
  ['the start failed with no refusal code', 'start', 'unknown', 2, 'unconfirmed', false],
  ['the start refused (EACCES)', 'start', 'refused', 1, 'blocked', false],
  ['the start refused, in libuv\'s words (EPERM)', 'start', 'uv-refused', 1, 'blocked', false],
  ['the start refused, its place unreadable at any later look', 'start', 'refused', 1, 'blocked', true],
]

for (const [name, stage, how, starts, verdict, unreadableLater] of LAUNCHES) {
  test(`B3F6 launch table: the try's Python, stage ${stage}, ${name}: ${verdict}`, async ($, on) => {
    expect(verdict === 'blocked').toBe(stage === 'start' && (how === 'refused' || how === 'uv-refused')) // the table's own rule
    const { w, pane } = await stopped($, on)
    let looks = 0
    if (unreadableLater) w.real = (path: string) => (TRY_EXE.test(path) && ++looks > 1 ? undefined : path)
    w.start = (exe: string, argv: string[]) => (TRY_EXE.test(exe) && argv[2] === '-c' ? how : undefined)
    const mark = w.runs.length
    await press(pane)
    expect(w.runs.slice(mark).filter(r => TRY_EXE.test(r.argv[0] ?? '')).length).toBe(starts)
    expect(adopts(w)).toEqual([])
    const say = await sayOf(pane)
    if (verdict === 'blocked') {
      expect(say).toContain('改用這台已經裝好的 Python 3.12.1')
      expect(setupRuns(w).slice(-1)[0]!.argv[0]).toBe(MINE)
      return
    }
    expect(say).toContain(UNCONFIRMED)
    expect(say).toContain('不改用這台別的 Python')
    expect(say).not.toContain('不讓這個 Python 執行')
    expect(w.runs.slice(mark).some(r => r.argv[0] === MINE)).toBe(false)
    w.start = undefined
    await stopHolds(w, pane, mark)
  })
}

// B3F6: setup stopped its finish at THE GATE (its choice record not confirmed on disk): nothing was
// switched; the panel keeps the stop, keeps no copy and never runs the owner's Python.
test('B3F6: the finish answers unconfirmed (its choice record not confirmed): the stop holds, no copy kept, the owner\'s Python never runs', async ($, on) => {
  const { w, pane } = await stopped($, on, { adopt: { ok: false, why: 'unconfirmed', reason: 'write', used: null } })
  w.finish = (a: any) => ({ ...a, say: '下載的 Python 檢查好了，但記下「這次用哪一份」的紀錄寫不進去（可能有程式開著它），' +
    '所以沒有切換：python.txt 和下載的檔案都照原樣，掛勾照常用原本的 Python。按「再試一次」。' })
  const mark = w.runs.length
  await press(pane)
  expect(adopts(w).length).toBe(1)
  const say = await sayOf(pane)
  expect(say).toContain('沒有切換')
  expect(say).toContain('不改用這台別的 Python')
  expect(w.runs.slice(mark).some(r => r.argv[0] === MINE)).toBe(false)
  expect(w.runs.slice(mark).filter(r => TRY_EXE.test(r.argv[0] ?? '') && r.argv[3]?.endsWith('plugin_setup.py') &&
    r.argv[4] !== 'private-python')).toEqual([]) // the copy is not kept: nothing else runs with it
  await stopHolds(w, pane, mark)
  expect(adopts(w).length).toBe(1)
})

// The choice record itself, each way it can fail to be this download's: the stop holds.
const BAD_RECORDS: [string, (record: any) => string | undefined][] = [
  ['missing (its write failed)', () => undefined],
  ['broken (not whole JSON)', r => JSON.stringify(r).slice(0, 30)],
  ['not an object', r => JSON.stringify([r])],
  ['of another round (another claim)', r => JSON.stringify({ ...r, claim: '0'.repeat(32) })],
  ['with no claim', r => JSON.stringify({ ...r, claim: null })],
  ['of another download (another tag)', r => JSON.stringify({ ...r, tag: SECOND })],
  ['not ours', r => JSON.stringify({ ...r, ours: 'someone-else' })],
  ['naming no copy', r => JSON.stringify({ ...r, used: null })],
  ['naming a malformed copy', r => JSON.stringify({ ...r, used: '3.14.10' })],
  ['naming another copy than the answer', r => JSON.stringify({ ...r, used: OTHER })],
]

for (const [name, record] of BAD_RECORDS) {
  test(`B3F5 record table: a normal finish whose choice record is ${name}: unconfirmed, the stop holds`, async ($, on) => {
    const { w, pane } = await stopped($, on)
    w.record = record
    const mark = w.runs.length
    await press(pane)
    expect(adopts(w).length).toBe(1)
    const say = await sayOf(pane)
    expect(say).not.toContain('面板出錯了')
    expect(say).toContain(UNCONFIRMED)
    await stopHolds(w, pane, mark)
  })
}

test('B3F5: the finish\'s answer lost after its choice record was written: one read-only status at most, the finish never again, the stop holds', async ($, on) => {
  const { w, pane, mark } = await lostAfterStop($, on, 'ours', (w: World) => {
    const lose = w.lose!
    w.lose = (exe: string, args: string[]) => {
      if (args[0] === 'private-python') {
        w.files[`${ROOM}\\state\\python-finish-${args[2]}.json`] = JSON.stringify({ ours: PLUGIN, tag: args[2],
          claim: w.files[`${ROOM}\\python\\${args[2]}\\.ai-room-fetch`], used: args[2], why: 'adopted' })
      }
      return lose(exe, args)
    }
  })
  expect(adopts(w).length).toBe(1)
  expect(statusBy(w, mark).length).toBeLessThanOrEqual(1)
  expect(await sayOf(pane)).toContain('沒有再跑一次')
  await stopHolds(w, pane, mark)
  expect(adopts(w).length).toBe(1)
})

// ---------------------------------------------------------------- THE NOTED PYTHON and THE SWITCH's button (build 93)

// A computer set up before with the owner's own Python: python.txt names it, setup is finished.
const DONE_OWN = said(null, 'done', 'DC 平台設定好了。', { finished: true, step: null, checks: [], token_files: [], flow: 'first',
  python_own: { path: MINE, pin: '3.14.10' } })
const DONE_OURS = said(null, 'done', 'DC 平台設定好了。', { finished: true, step: null, checks: [], token_files: [], flow: 'first' })
const NOTE = `${ROOM}\\python.txt`
const searched = (w: World) => w.runs.filter(r => r.argv[0] === `${SYS}\\where.exe` || String(r.argv[4]).includes('PSChildName'))
const repoints = (w: World) => setupRuns(w).filter(r => r.argv.slice(4).join(' ') === 'do repoint --side claude')

// The world of such a computer; `switched`: private-python points python.txt at the copy it chose, as setup does.
function ownWorld(on: any, more: Partial<World> = {}, switched = true): World {
  const w: World = engine(on, { exes: { [MINE]: MINE },
    answer: (exe: string) => ({ path: exe, version: exe === MINE ? '3.12.1' : '3.14.10' }),
    // python.txt names his until it is switched; then the room's own copy answers, and nothing is left on his
    status: () => (String(w.files[NOTE]).startsWith(`${ROOM}\\`) ? DONE_OURS : DONE_OWN),
    finish: (answer: any, tag: string) => {
      const used = answer?.facts?.private?.used
      if (switched && answer?.facts?.private?.ok === true) w.files[NOTE] = `${ROOM}\\python\\${used ?? tag}\\python.exe`
      return answer
    }, ...more })
  w.files[NOTE] = `${MINE}\r\n`
  return w
}

async function openOwn($: any, on: any, more: Partial<World> = {}, switched = true) {
  mock.clock(on)
  const w = ownWorld(on, more, switched)
  await open($)
  const pane = await $.ui.mount(PANE)
  return { w, pane }
}

test('set up before with the owner\'s own Python: the panel goes on with the one python.txt names, no download is offered, nothing is searched for', async ($, on) => {
  const { w, pane } = await openOwn($, on)
  expect(await pane.find({ type: 'Button', key: 'act-get-python' })).toBeUndefined()
  expect(setupRuns(w).length).toBeGreaterThan(0)
  expect(setupRuns(w).every(r => r.argv[0] === MINE && r.argv[4] === 'status')).toBe(true) // his, as python.txt names it; read-only
  expect(searched(w)).toEqual([]) // only python.txt's line: no registry, no PATH
  expect(tool(w, 'curl.exe')).toEqual([])
  const shown = await texts(pane)
  expect(shown).toContain('設定完成')
  expect(shown.some((t: string) => t.includes(`討論室現在用的是這台原本的 Python（${MINE}）`) && t.includes('你原本的 Python 不會被動到'))).toBe(true)
  expect((await pane.find({ type: 'Button', key: 'switch-python' }))?.props.label).toBe('改用討論室自己的 Python')
  expect(w.files[NOTE]).toBe(`${MINE}\r\n`) // not a letter of it changed
})

for (const [what, more, said] of [
  ['is too old', { answer: (exe: string) => ({ path: exe, version: '3.8.10' }) }, `這台原本用的 Python（${MINE}）現在不能用`],
  ['answers as another file', { answer: () => ({ path: 'C:\\Other\\python.exe', version: '3.12.1' }), exes: { [MINE]: MINE, 'C:\\Other\\python.exe': 'C:\\Other\\python.exe' } },
    `這台原本用的 Python（${MINE}）現在不能用`],
  ['is inside this session\'s project folder', { project: 'C:\\Python312' }, `這台原本用的 Python（${MINE}）現在不能用`],
] as const) {
  test(`python.txt's Python ${what}: it runs no setup, and the offer says which one cannot be used`, async ($, on) => {
    const { w, pane } = await openOwn($, on, more as Partial<World>)
    expect(setupRuns(w)).toEqual([])
    expect(searched(w)).toEqual([]) // no other Python of his is looked for: the offer first, as on any computer
    expect((await pane.find({ type: 'Button', key: 'act-get-python' }))?.props.label).toBe('下載 Python（12.0 MB）')
    const say = await sayOf(pane)
    expect(say).toContain(said)
    expect(say).toContain('Claude 和 Codex 兩邊的掛勾都會改用新的這一份')
    expect(await pane.find({ type: 'Button', key: 'switch-python' })).toBeUndefined()
  })
}

test('python.txt naming a copy of the room\'s own by its full path is not taken for the owner\'s: the copy is asked as a copy', async ($, on) => {
  mock.clock(on)
  const w = engine(on)
  w.files[NOTE] = `${ROOM}\\python\\${OTHER}\\python.exe`
  await open($)
  const pane = await $.ui.mount(PANE)
  expect(owners(w)).toEqual([]) // no Python outside the room ran; the copy has no marker, so it is not used either
  expect((await pane.find({ type: 'Button', key: 'act-get-python' }))?.props.label).toBe('下載 Python（12.0 MB）')
  expect(await sayOf(pane)).not.toContain('這台原本用的 Python')
})

test('the switch asks first: nothing is downloaded or run for the asking, and 「取消」 puts the card back', async ($, on) => {
  const { w, pane } = await openOwn($, on)
  const before = w.runs.length
  await pane.press({ key: 'switch-python' })
  expect(w.runs.slice(before).filter(r => r.argv[0] === `${SYS}\\curl.exe` || r.argv[3]?.endsWith('plugin_setup.py'))).toEqual([])
  const say = await sayOf(pane)
  for (const part of ['按「確定」會做這些事', 'python.org 下載 Python 3.14.10（約 12.0 MB）', `${ROOM}\\python`, '只改 python.txt 這一個檔',
    '你改過、關掉或刪掉的不會動', '收件程式會重新啟動一次', '哪一處沒換成會逐項列出來']) expect(say).toContain(part)
  expect((await pane.find({ type: 'Button', key: 'act-switch-go' }))?.props.label).toBe('確定')
  expect((await pane.find({ type: 'Button', key: 'act-switch-cancel' }))?.props.label).toBe('取消')
  expect(await texts(pane)).toContain('改用討論室自己的 Python') // the card's title; the step list stays all done
  await pane.press({ key: 'act-switch-cancel' })
  expect(await sayOf(pane)).toBe('面板說：DC 平台設定好了。')
  expect(tool(w, 'curl.exe')).toEqual([])
  expect(adopts(w)).toEqual([])
  expect(repoints(w)).toEqual([])
  expect(w.files[NOTE]).toBe(`${MINE}\r\n`)
})

async function switchNow($: any, on: any, more: Partial<World> = {}, switched = true) {
  const { w, pane } = await openOwn($, on, more, switched)
  await pane.press({ key: 'switch-python' })
  await pane.press({ key: 'act-switch-go' })
  return { w, pane }
}

test('the switch: downloaded and finished like any, python.txt read back, then the other places moved by the new Python; its answer stays', async ($, on) => {
  const { w, pane } = await switchNow($, on)
  const copy = claims(w).map(c => folderOf(c.path))[0]!
  expect(tool(w, 'curl.exe').length).toBe(1)
  expect(adopts(w).map(r => r.argv[0])).toEqual([`${copy}\\python.exe`])
  expect(w.files[NOTE]).toBe(`${copy}\\python.exe`)
  expect(repoints(w).map(r => r.argv[0])).toEqual([`${copy}\\python.exe`]) // once, and not by his Python
  const order = w.runs.map(r => (r.argv[0] === `${SYS}\\curl.exe` ? 'curl' : r.argv[4] === 'private-python' ? 'finish' : r.argv.slice(4, 6).join(' ') === 'do repoint' ? 'repoint' : ''))
    .filter(Boolean)
  expect(order).toEqual(['curl', 'finish', 'repoint'])
  const say = await sayOf(pane)
  expect(say).toContain('掛勾已經改用討論室自己的 Python。Claude 的開機捷徑：換好了')
  expect(say).toContain('Claude 的收件程式：重新啟動好了，用新的這一份')
  expect(await pane.find({ type: 'Button', key: 'switch-python' })).toBeUndefined() // nothing left to offer
  await pane.press({ key: 'recheck' })
  expect(await sayOf(pane)).toBe('面板說：DC 平台設定好了。')
  expect(await pane.find({ type: 'Button', key: 'switch-python' })).toBeUndefined()
  expect((await texts(pane)).some((t: string) => t.includes('這台原本的 Python'))).toBe(false)
})

test('the switch with a finished copy already here: no download, that copy handed to private-python as it is', async ($, on) => {
  mock.clock(on)
  const w = ownWorld(on)
  w.files[`${ROOM}\\python\\${OTHER}\\.ai-room-python.json`] = markOf(OTHER)
  w.dirs[`${ROOM}\\python`] = [OTHER]
  await open($)
  const pane = await $.ui.mount(PANE)
  await pane.press({ key: 'switch-python' })
  await pane.press({ key: 'act-switch-go' })
  const exe = `${ROOM}\\python\\${OTHER}\\python.exe`
  expect(tool(w, 'curl.exe')).toEqual([])
  expect(adopts(w).map(r => [r.argv[0], ...r.argv.slice(4)])).toEqual([[exe, 'private-python', '--tag', OTHER, '--side', 'claude']])
  expect(w.files[NOTE]).toBe(exe)
  expect(repoints(w).map(r => r.argv[0])).toEqual([exe])
  expect(await sayOf(pane)).toContain('掛勾已經改用討論室自己的 Python。')
})

test('the switch, python.txt held open: the copy is ready, nothing else is moved, and it says to press again', async ($, on) => {
  const { w, pane } = await switchNow($, on, { adopt: { ok: false, why: 'note_busy', tag: '', used: null } })
  expect(adopts(w).length).toBe(1)
  expect(repoints(w)).toEqual([])
  expect(w.files[NOTE]).toBe(`${MINE}\r\n`)
  const say = await sayOf(pane)
  expect(say).toContain('python.txt 正在被使用，掛勾還沒換過去；開機捷徑、排程和收件程式都沒有動')
  expect((await pane.find({ type: 'Button', key: 'act-switch-go' }))?.props.label).toBe('再試一次')
  expect(await texts(pane)).toContain('狀態：等一下') // not 做好了
})

test('the switch, no connection: nothing is moved, and python.txt read back says the hooks did not move either', async ($, on) => {
  const { w, pane } = await switchNow($, on, { fail: new Set(['curl', 'powershell']) })
  expect(adopts(w)).toEqual([])
  expect(repoints(w)).toEqual([])
  expect(w.files[NOTE]).toBe(`${MINE}\r\n`)
  expect(await sayOf(pane)).toBe('面板說：沒有換成討論室自己的 Python：連不上 python.org。掛勾、開機捷徑、排程和收件程式都沒有動。')
  expect((await pane.find({ type: 'Button', key: 'act-switch-go' }))?.props.label).toBe('再試一次')
  expect(setupRuns(w).every(r => r.argv[0] === MINE)).toBe(true) // the fallback's own look found python.txt's first: no other Python ran setup
  await pane.press({ key: 'recheck' })
  expect(await sayOf(pane)).toBe('面板說：DC 平台設定好了。') // the finished setup is still there, on his Python
  expect((await pane.find({ type: 'Button', key: 'switch-python' }))?.props.label).toBe('改用討論室自己的 Python')
})

test('the switch, the file is not the official one: nothing is moved, and no finish is run', async ($, on) => {
  const { w, pane } = await switchNow($, on, { hash: 'cd'.repeat(32) })
  expect(tool(w, 'tar.exe')).toEqual([])
  expect(adopts(w)).toEqual([])
  expect(repoints(w)).toEqual([])
  expect(w.files[NOTE]).toBe(`${MINE}\r\n`)
  const say = await sayOf(pane)
  expect(say).toContain('沒有換成討論室自己的 Python：下載的檔案和官方的不一樣，沒有用它；檔案可能在網路上被換過')
  expect(say).toContain('掛勾、開機捷徑、排程和收件程式都沒有動')
  // THE STOP is set for the session, and the finished setup is still shown: python.txt's own Python
  // (the hooks run it) is asked afresh; no other Python of his is looked for, nothing is offered as step 1
  const mark = w.runs.length
  await pane.press({ key: 'recheck' })
  expect(await sayOf(pane)).toBe('面板說：DC 平台設定好了。')
  expect(await texts(pane)).toContain('設定完成')
  expect(await pane.find({ type: 'Button', key: 'act-get-python' })).toBeUndefined()
  expect(searched(w)).toEqual([])
  expect(w.runs.slice(mark).filter(r => r.argv[3]?.endsWith('plugin_setup.py')).every(r => r.argv[0] === MINE && r.argv[4] === 'status')).toBe(true)
  expect((await pane.find({ type: 'Button', key: 'switch-python' }))?.props.label).toBe('改用討論室自己的 Python')
  // the look again takes nothing of the refused download, asks for no other, changes no letter of
  // python.txt and switches nothing
  expect(w.runs.slice(mark).filter(r => r.argv[0].startsWith(`${SYS}\\`))).toEqual([]) // no curl, no tar, no search
  expect(w.runs.slice(mark).some(r => r.argv[0].startsWith(`${ROOM}\\`))).toBe(false) // nothing below the room's folder is run
  expect(adopts(w)).toEqual([])
  expect(repoints(w)).toEqual([])
  expect(w.files[NOTE]).toBe(`${MINE}\r\n`)
})

test('the switch, the finish says done but python.txt still names his: nothing else is moved', async ($, on) => {
  const { w, pane } = await switchNow($, on, {}, false)
  expect(adopts(w).length).toBe(1)
  expect(repoints(w)).toEqual([])
  expect(await sayOf(pane)).toContain('讀回 python.txt，掛勾還不是用它；開機捷徑、排程和收件程式都沒有動')
  expect((await pane.find({ type: 'Button', key: 'act-switch-go' }))?.props.label).toBe('再試一次')
})

test('the switch, the finish\'s answer lost: nothing is said of the hooks, nothing is run again, no other place is moved', async ($, on) => {
  const { w, pane } = await switchNow($, on, { lose: (_exe: string, args: string[]) => args[0] === 'private-python' })
  expect(adopts(w).length).toBe(1)
  expect(repoints(w)).toEqual([])
  const say = await sayOf(pane)
  expect(say).toContain('不知道掛勾換過去了沒有，所以沒有再跑一次；開機捷徑、排程和收件程式都沒有動')
  expect(say).not.toContain('掛勾、開機捷徑')
  expect(await pane.find({ type: 'Button', key: 'act-switch-go' })).toBeUndefined()
})

test('the switch, some places not moved yet: the answer is 等一下 with every place, and the card keeps the finished look', async ($, on) => {
  const waiting = said(null, 'waiting', 'Claude 的開機捷徑：換好了；Claude 的收件程式：還沒換成，再按一次。', { stay: true, rows: [] },
    { id: 'repoint', label: '把這幾處也換過去', args: ['do', 'repoint', '--side', 'claude'] })
  const { pane } = await switchNow($, on, { repoint: waiting })
  const shown = await texts(pane)
  expect(shown).toContain('狀態：等一下')
  expect(shown).toContain('改用討論室自己的 Python')
  expect(await sayOf(pane)).toContain('掛勾已經改用討論室自己的 Python。Claude 的開機捷徑：換好了；Claude 的收件程式：還沒換成')
  expect((await pane.find({ type: 'Button', key: 'act-repoint' }))?.props.label).toBe('把這幾處也換過去')
})
