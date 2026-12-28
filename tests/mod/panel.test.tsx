import { expect, mock, test } from 'claude-code/testing'

// Tests for the setup panel (claude/panel/register.tsx), run by tests/test_panel.py with
// `claude plugin test` on a copy of plugins/claude. Nothing sits beneath the plugin: the hooks a
// test adds stand for the engine, and process.run is answered by the fixtures below, so no program
// runs, nothing is written and nothing goes to Discord.

const PLUGIN = 'discord-ai-room'
const SID = '0f6b7a52-1d2c-4e8f-9a3b-5c6d7e8f9a0b'
const PY = 'C:\\Python312\\python.exe'
const STUB = 'C:\\Users\\u\\AppData\\Local\\Microsoft\\WindowsApps\\python.exe'
// Shaped like a real bot token (the Bot's ID in base64, a time part, an HMAC part).
const FAKE_TOKEN = 'MTQwMDAwMDAwMDAwMDAwMDAx' + '.GhT3xQ.' + 'q8Vd0bLmZr4TnWy7KpXe2sJcAo9uHf1iNg6DvBtE'
const PLAIN_TOKEN_FILE = 'D:\\Keys\\discord\\bot.txt'

const PANE = {
  plugin: PLUGIN,
  component: 'Pane',
  requestId: 'ai-room-setup',
  props: { title: 'DC 平台設定', isFocused: false, bodyColumns: 60, placement: 'dock', scroll: { offset: 0, bodyRows: 20 }, view: {} },
} as const
const BAND = { plugin: PLUGIN, component: 'AbovePrompt', props: { hasSurvey: false, bodyColumns: 80 } } as const

type Answer = { step: number | null; state: string; say: string; facts: Record<string, unknown>; action: unknown }
const said = (step: number | null, state: string, say: string, facts: Record<string, unknown> = {}, action: unknown = null): Answer =>
  ({ step, state, say, facts, action })

const UNFINISHED = said(1, 'todo', 'DC 平台還沒設定好：做到第 1 步。', {
  finished: false, step: 1, checks: [['check', '--step', '1', '--side', 'claude'], ['check', '--step', '2', '--side', 'claude']],
  token_files: [PLAIN_TOKEN_FILE],
})
const FINISHED = said(null, 'done', 'DC 平台設定好了。', { finished: true, step: null, checks: [], token_files: [] })
const STEP1 = said(1, 'todo', '找到 Python 3.12.1。按「開始設定」。', {}, { id: 'begin', label: '開始設定', args: ['do', 'begin', '--side', 'claude'] })

type World = {
  runs: string[][]
  status: Answer
  answers: Record<string, Answer | string>
  where: Record<string, string>
  hosted?: boolean
  after?: Record<string, () => void> // what a command changes for the next ones
  registered?: string[] // the commands the panel put in the / menu
}

function ok(stdout: string, exitCode = 0) {
  return { value: { exitCode, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
}

// The engine beneath the plugin: Python on the PATH, and plugin_setup.py's answers by command.
function engine(on: any, world: World) {
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('command.register', (_: unknown, e: any) => { world.registered?.push(e.name); return { value: { command: e.name ?? 'dcroom-setup' } } })
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('session.id', () => ({ value: SID }))
  on('session.info', () => ({ value: { transcriptPath: '', platform: 'windows', isHosted: world.hosted === true } }))
  on('fs.stat', (_: unknown, e: any) => ({ value: { kind: 'file', size: e.path === STUB ? 0 : 103192, mtimeMs: 0, isLink: false,
    ...(e.resolve ? { realPath: e.path } : {}) } }))
  on('process.run', (_: unknown, e: any) => {
    const argv: string[] = [...e.argv]
    world.runs.push(argv)
    if (argv[0] === 'C:\\Windows\\System32\\where.exe') return ok(world.where[argv[1] ?? ''] ?? '', world.where[argv[1] ?? ''] ? 0 : 1)
    if (argv[0]?.endsWith('powershell.exe')) return ok('', 1) // no Python recorded by an installer
    if (argv.includes('-c')) return ok(JSON.stringify({ path: PY, version: '3.12.1', missing: [] }))
    const args = argv.slice(4).join(' ')
    const got = args.startsWith('status') ? world.status : world.answers[args]
    world.after?.[args]?.()
    if (got === undefined) return ok('', 2)
    return ok(typeof got === 'string' ? got : JSON.stringify(got) + '\n')
  })
}

function world(more: Partial<World> = {}): World {
  return {
    runs: [], status: UNFINISHED, answers: { 'check --step 1 --side claude': STEP1 },
    where: { py: 'C:\\Windows\\py.exe\r\n', python: `${STUB}\r\n${PY}\r\n` }, ...more,
  }
}

const setupRuns = (w: World) => w.runs.filter(r => r[0] === PY && r[3]?.endsWith('plugin_setup.py'))

test('while setup is unfinished the band offers the panel, which shows the step and its button', async ($, on) => {
  const w = world()
  engine(on, w)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  for (const surface of ['terminal', 'desktop', 'vscode'] as const) {
    const band = await $.ui.mount({ ...BAND, surface })
    expect((await band.find({ type: 'Text', text: /DC 平台還沒設定/ }))?.text).toBeDefined()
    await band.press({ key: 'open' })
    await band.unmount()

    const pane = await $.ui.mount({ ...PANE, surface })
    expect((await pane.find({ type: 'Text', text: /面板說/ }))?.text).toBe(`面板說：${STEP1.say}`)
    expect((await pane.find({ type: 'Text', text: /第 1 步/ }))?.text).toBeDefined()
    expect(await pane.find({ type: 'Button', key: 'act-begin' })).toBeDefined()
    expect(await pane.find({ type: 'Button', key: 'recheck' })).toBeDefined()
    await pane.unmount()
  }
  const status = setupRuns(w).find(r => r[4] === 'status')
  expect(status?.slice(1, 3)).toEqual(['-I', '-B'])
  expect(status?.slice(4)).toEqual(['status', '--session', SID])
})

test('once setup is finished the band shows nothing', async ($, on) => {
  engine(on, world({ status: FINISHED }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  for (const surface of ['terminal', 'desktop'] as const) {
    const band = await $.ui.mount({ ...BAND, surface })
    expect(await band.find({ type: 'Button', key: 'open' })).toBeUndefined()
    await band.unmount()
  }
})

test('the command opens the panel and its answer is for the person alone', async ($, on) => {
  const w = world()
  engine(on, w)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const ran = await $.command.run({ command: 'dcroom-setup', args: '', origin: { kind: 'composer' },
    presentation: { isFullscreen: true, columns: 120, isColorless: false } } as any)
  expect(ran.text).toBe('設定面板打開了。')
  expect(ran.isTextDisplayOnly).toBe(true)
})

test('a hosted session gets no band, and the command says why without running anything', async ($, on) => {
  const w = world({ hosted: true })
  engine(on, w)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Button', key: 'open' })).toBeUndefined()
  await band.unmount()
  const ran = await $.command.run({ command: 'dcroom-setup', args: '', origin: { kind: 'composer' },
    presentation: { isFullscreen: true, columns: 120, isColorless: false } } as any)
  expect(ran.text).toMatch(/不在你的電腦上/)
  expect(w.runs).toEqual([])
})

test('pressing the step button runs plugin_setup.py with its arguments, then walks on', async ($, on) => {
  const w = world()
  w.answers['do begin --side claude'] = said(1, 'done', '第 1 步好了。')
  w.answers['check --step 2 --side claude'] = said(2, 'todo', '貼上伺服器的連結。')
  w.after = { 'do begin --side claude': () => { w.answers['check --step 1 --side claude'] = said(1, 'done', '好了。') } }
  engine(on, w)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'open' })
  await band.unmount()

  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await pane.press({ key: 'act-begin' })
  const begin = setupRuns(w).find(r => r[4] === 'do')
  expect(begin?.slice(4)).toEqual(['do', 'begin', '--side', 'claude'])
  expect(begin?.[3]).toMatch(/[\\/]lib[\\/]plugin_setup\.py$/)
  expect((await pane.find({ type: 'Text', text: /面板說/ }))?.text).toBe('面板說：貼上伺服器的連結。')
  await pane.unmount()
})

test('Python with no download to offer: installers\' records, then python on the PATH; py and the Store are never run; kept', async ($, on) => {
  const w = world()
  engine(on, w)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'open' })
  await band.unmount()

  expect(w.runs[0]![0]).toMatch(/powershell\.exe$/) // PEP 514 first
  expect(w.runs.some(r => r[0] === STUB || r[0]?.endsWith('py.exe') || r[0] === 'py')).toBe(false)
  // Only PY is asked: when found, and again right before step 1's check runs with it (recheckPython).
  expect([...new Set(w.runs.filter(r => r.includes('-c')).map(r => r[0]))]).toEqual([PY])
  expect(setupRuns(w).length).toBeGreaterThan(1)
  const WHERE = 'C:\\Windows\\System32\\where.exe' // by its full path, never a where.exe found elsewhere
  expect(w.runs.filter(r => r[0]!.endsWith('where.exe'))).toEqual([[WHERE, 'python']])
})

test('with no Python the panel says so', async ($, on) => {
  engine(on, world({ where: { python: `${STUB}\r\n` } }))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await band.find({ type: 'Button', key: 'open' })).toBeUndefined() // not known to be unfinished
  await band.unmount()
  await $.command.run({ command: 'dcroom-setup', args: '', origin: { kind: 'composer' },
    presentation: { isFullscreen: true, columns: 120, isColorless: false } } as any)
  const pane = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect((await pane.find({ type: 'Text', text: /找不到 Python/ }))?.text).toMatch(/PATH/)
  await pane.unmount()
})

test('an answer that is not one JSON object is shown as stuck', async ($, on) => {
  const w = world()
  w.answers['check --step 1 --side claude'] = 'Traceback (most recent call last):\n'
  engine(on, w)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const band = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await band.press({ key: 'open' })
  await band.unmount()
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await pane.find({ type: 'Text', text: /沒有好好回答/ }))?.text).toBeDefined()
  expect((await pane.find({ type: 'Text', text: /卡住了/ }))?.text).toBeDefined()
  for (const junk of ['{"error": "no"}', '[]', '{"state": "fine", "say": "x", "facts": {}, "action": null}']) {
    w.answers['check --step 1 --side claude'] = junk
    await pane.press({ key: 'recheck' })
    expect((await pane.find({ type: 'Text', text: /沒有好好回答/ }))?.text).toBeDefined()
  }
  await pane.unmount()
})

test('a prompt holding a bot token is not sent; other prompts are', async ($, on) => {
  engine(on, world())
  const sent: string[] = []
  on('prompt.submit', (_: unknown, e: any) => {
    sent.push(e.text)
    return { text: e.text }
  })
  const base = { wait: false, origin: { kind: 'composer' } } as const
  for (const text of [FAKE_TOKEN, `我的金鑰是 ${FAKE_TOKEN}。`, `token="${FAKE_TOKEN}"`, `It is ${FAKE_TOKEN}.`]) {
    const got: any = await $.prompt.submit({ ...base, text } as any)
    expect(got.drop).toMatch(/Reset Token/)
    expect(got.drop).not.toContain(FAKE_TOKEN.slice(0, 12))
  }
  // Three dotted parts that are no bot token: a JSON Web Token, a version, a file name.
  const jwt = 'eyJhbGciOiJIUzI1NiJ9xxxx.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c'
  for (const text of ['幫我看 build.gradle.kts', jwt, 'v2.0.0']) {
    const got: any = await $.prompt.submit({ ...base, text } as any)
    expect(got.drop).toBeUndefined()
  }
  expect(sent).toEqual(['幫我看 build.gradle.kts', jwt, 'v2.0.0'])
})

test('Read, Grep and the shell may not name the token file', async ($, on) => {
  const w = world()
  engine(on, w)
  mock.clock(on) // the guard's wait for the first status runs out only when the test says so
  const ran: string[] = []
  on('tool.call', (_: unknown, e: any) => {
    ran.push(String(e.tool))
    return { result: {} }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true }) // status names PLAIN_TOKEN_FILE

  const refused = [
    { tool: 'Read', file_path: 'C:\\Users\\u\\.ai-room\\claude-bot.dpapi' },
    { tool: 'Read', file_path: PLAIN_TOKEN_FILE },
    { tool: 'Grep', pattern: 'MT', path: 'D:/keys/discord/bot.txt' },
    { tool: 'Bash', command: 'type "%USERPROFILE%\\.ai-room\\Claude-Bot.dpapi"' },
    { tool: 'Bash', command: 'cat /d/Keys/discord/bot.txt' },
  ]
  for (const call of refused) {
    const got: any = await $.tool.call(call as any)
    expect(JSON.stringify([call, got])).toMatch(/金鑰檔/)
  }
  expect(ran).toEqual([])

  const allowed = [
    { tool: 'Read', file_path: 'D:\\work\\bot.txt' },
    { tool: 'Grep', pattern: 'token', path: 'D:/work' },
    { tool: 'Bash', command: 'git status' },
    { tool: 'Edit', file_path: 'C:\\Users\\u\\.ai-room\\claude-bot.dpapi', old_string: 'a', new_string: 'b' },
  ]
  for (const call of allowed) {
    const got: any = await $.tool.call(call as any)
    expect(got.deny).toBeUndefined()
  }
  expect(ran).toEqual(['Read', 'Grep', 'Bash', 'Edit'])
})

test('a helper does not read or speak for the main conversation in the room', async ($, on) => {
  engine(on, world())
  mock.clock(on)
  const ran: string[] = []
  on('tool.call', (_: unknown, e: any) => {
    ran.push(String(e.command))
    return { result: {} }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const ROOM = 'python ~/.ai-room/ai_room.py'
  // THE GUIDE'S TWO WAYS (test_panel.py holds them to claude/skill/discord-ai-room/SKILL.md)
  const BASH_WAY = String.raw`py=$(head -n 1 ~/.ai-room/python.txt | tr -d '\r' | tr '\\' '/'); case "$py" in python/*) py=~/.ai-room/$py;; esac
"$py" ~/.ai-room/ai_room.py `
  const POWERSHELL_WAY = String.raw`$room = Join-Path $env:USERPROFILE '.ai-room'
$noted = Get-Content -LiteralPath (Join-Path $room 'python.txt') -TotalCount 1
$py = if ($noted -like 'python\*') { Join-Path $room $noted } else { $noted }
& $py (Join-Path $room 'ai_room.py') `
  const asks = async (tool: string, command: string) => {
    const before = ran.length
    const got: any = await $.tool.call({ tool, command, agentId: 'a1' } as any)
    expect(ran.length - before).toBe(got.deny ? 0 : 1)
    return got.deny ? (/--peek 再跑/.test(got.deny) ? 'read' : /看不出/.test(got.deny) ? 'unclear' : 'act') : 'ran'
  }
  for (const [tool, way] of [['Bash', BASH_WAY], ['PowerShell', POWERSHELL_WAY]] as const) {
    for (const [rest, want] of [
      ['send "好" --to JJ', 'act'], ['join-room --label Claude-x', 'act'], ['leave-room', 'act'], ['react --message 1', 'act'],
      ['read --thread 1 --limit 5', 'read'], ['read --thread 1 --peek', 'ran'], ['read --thread 1 --peek 2>&1 | head -5', 'ran'],
      ['list', 'ran'], ['who', 'ran'], ['threads', 'ran'], ['download --thread 1 --message 2', 'ran'],
      ['read --help', 'ran'], ['send -h', 'ran'], ['--help', 'ran'],
    ] as const) expect([tool, rest, await asks(tool, way + rest)]).toEqual([tool, rest, want])
  }
  const more: [string, string, string][] = [
    ['Bash', `python "C:\\Users\\u\\.ai-room\\ai_room.py" read --thread 1`, 'read'],
    ['Bash', `cd ~/.ai-room && python ./ai_room.py read --thread 1`, 'read'],
    ['Bash', `S=~/.ai-room/ai_room.py; timeout 60 python "$S" read --thread 1`, 'read'],
    ['Bash', `R="${ROOM}"; $R send hi`, 'act'],
    ['Bash', `out="$(${ROOM} read --thread 1 --limit "5")"; echo "$out"`, 'read'],
    ['Bash', `bash -c "${ROOM} read --thread 1"`, 'read'],
    ['Bash', `for t in 1 2; do ${ROOM} read --thread $t; done`, 'read'],
    ['Bash', `${ROOM} read --thread 1 # --peek`, 'read'],
    ['Bash', `ai() { ${ROOM} "$@"; }; ai read`, 'unclear'],
    ['PowerShell', `$s = Join-Path $room 'ai_room.py' # .ai-room\n& $py $s read --thread 1`, 'read'],
    ['PowerShell', `$out = (& ${ROOM} read --thread 1); $out`, 'read'],
    ['PowerShell', `if ($true) { ${ROOM} send @'\n他說 "好"，it's --peek\n'@ --to JJ }`, 'act'],
    // these only name one
    ['Bash', `grep -rn "${ROOM} send" docs`, 'ran'],
    ['Bash', `git commit -m 'say ${ROOM} read --thread 1'`, 'ran'],
    ['Bash', `cat > note.md <<'EOF'\nit's ${ROOM} send x\nEOF\nls`, 'ran'],
    ['Bash', `# ${ROOM} send x\nls ~/.ai-room`, 'ran'],
    ['Bash', `grep "$pat" ~/.ai-room/ai_room.py core/ai_room.py`, 'ran'],
    ['PowerShell', `Select-String -Path a.md -Pattern "${ROOM} send"`, 'ran'],
    ['PowerShell', `Set-Content x.md @"\n${ROOM} send "x"\n"@`, 'ran'],
    ['PowerShell', `Get-Content (Join-Path $room 'ai_room.py') -TotalCount 5; ls ~/.ai-room`, 'ran'],
    // and after such a text, what does run still counts
    ['Bash', `cat > note.md <<EOF\nit's a note\nEOF\n${ROOM} read --thread 1`, 'read'],
  ]
  for (const [tool, command, want] of more) expect([command, await asks(tool, command)]).toEqual([command, want])
  ran.length = 0
  const speaks = [
    `${ROOM} send "好" --to JJ --thread 1`,
    `cd /tmp && PYTHONIOENCODING=utf-8 "/c/Program Files/Python/python.exe" -I -B "C:/Users/a b/.ai-room/ai_room.py" leave-room`,
    `${ROOM} list; ${ROOM} react --message 1`,
    `${ROOM} read --thread 1 --peek\n${ROOM} register --label x`,
  ]
  for (const command of speaks) {
    const got: any = await $.tool.call({ tool: 'Bash', command, agentId: 'a1' } as any)
    expect(JSON.stringify([command, got])).toMatch(/交回主對話/)
  }
  for (const command of [`${ROOM} read --thread 1 --limit 5`, `${ROOM} read --thread 1 --peeked`]) {
    const got: any = await $.tool.call({ tool: 'PowerShell', command, agentId: 'a1' } as any)
    expect(JSON.stringify([command, got])).toMatch(/--peek/)
  }
  expect(ran).toEqual([])

  const fine = [
    `${ROOM} read --thread 1 --peek`,
    `${ROOM} read --peek --thread 1 | head -5`,
    `${ROOM} who; ${ROOM} threads; ${ROOM} list`,
    `${ROOM} download --thread 1 --message 2`,
    `${ROOM} --help`,
    'grep -n "ai_room.py send" ~/.ai-room/ai_room.py',
    'python -m py_compile ~/.ai-room/ai_room.py && echo ok',
    'python core/ai_room.py send "x" --to y', // a copy elsewhere, a test's
  ]
  for (const command of fine) {
    const got: any = await $.tool.call({ tool: 'Bash', command, agentId: 'a1' } as any)
    expect(got.deny).toBeUndefined()
  }
  expect(ran).toEqual(fine)
  const main: any = await $.tool.call({ tool: 'Bash', command: speaks[0] } as any) // the main conversation's own
  expect(main.deny).toBeUndefined()
})

test('the four dcroom commands are in the / menu; status and the helper open their own part', async ($, on) => {
  const registered: string[] = []
  const w = world({ status: FINISHED, registered })
  engine(on, w)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  expect([...registered].sort()).toEqual(['dcroom-manager', 'dcroom-remove', 'dcroom-setup', 'dcroom-status'])

  w.answers['room-status --side claude'] = said(null, 'done', '這台 DC 平台的狀態。',
    { rows: [['常駐小程式：實際在跑', 'Codex 那一邊'], ['Claude 收件', '在收']] })
  const shown = await $.command.run({ command: 'dcroom-status', args: '', origin: { kind: 'composer' },
    presentation: { isFullscreen: true, columns: 120, isColorless: false } } as any)
  expect(shown.text).toMatch(/^設定面板打開了（/)
  expect(shown.isTextDisplayOnly).toBe(true)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await pane.find({ type: 'Text', text: /常駐小程式：實際在跑/ }))?.text).toBe('常駐小程式：實際在跑：Codex 那一邊')
  expect(setupRuns(w).some(r => r.slice(4).join(' ') === 'room-status --side claude')).toBe(true)

  // The helper: a look first, a change's preview, then its confirm (with the preview's mark).
  w.answers['manager --side claude'] = said(null, 'todo', '常駐小程式現在在 Codex 那一邊跑。', {
    rows: [['設定在哪一邊', 'Codex']],
    choices: [{ id: 'helper-to-claude', label: '搬到 Claude', args: ['manager', '--to', 'claude'] },
      { id: 'helper-to-off', label: '關掉', args: ['manager', '--to', 'off'] }] })
  w.answers['manager --to off'] = said(null, 'todo', '關掉常駐小程式：', { confirmed: false, rows: [['config.json', '拿掉 manage_roles']] },
    { id: 'helper-confirm', label: '確定關掉', args: ['manager', '--to', 'off', '--confirm', '--mark', '0123456789abcdef'] })
  w.answers['manager --to off --confirm --mark 0123456789abcdef'] = said(null, 'done', '關掉了，兩邊都照常收信。', { confirmed: true })
  await pane.press({ key: 'to-helper' })
  expect(await pane.find({ type: 'Button', key: 'helper-to-claude' })).toBeDefined()
  expect(await pane.find({ type: 'Button', key: 'helper-confirm' })).toBeUndefined()
  await pane.press({ key: 'helper-to-off' })
  expect(await pane.find({ type: 'Button', key: 'helper-confirm' })).toBeDefined()
  await pane.press({ key: 'helper-confirm' })
  expect((await pane.find({ type: 'Text', text: /面板說/ }))?.text).toBe('面板說：關掉了，兩邊都照常收信。')
  expect(setupRuns(w).map(r => r.slice(4).join(' '))).toContain('manager --to off --confirm --mark 0123456789abcdef')
  await pane.unmount()
})

test('commands left on a side that does not run the helper: setup and the helper offer one button that runs only its tidy', async ($, on) => {
  const TIDY = { id: 'helper-tidy', label: '清掉舊的斜線指令', args: ['manager', '--tidy-commands', '--mark', '89abcdef01234567'] }
  const LEFT: [string, string] = ['Claude 機器人留下的斜線指令', '/名冊（常駐小程式不在這一邊跑，沒人回答）']
  const w = world({ status: said(null, 'done', 'DC 平台設定好了。', { finished: true, step: null, checks: [], token_files: [],
    helper_rows: [['設定在哪一邊', 'Codex'], LEFT], tidy_commands: TIDY }) })
  engine(on, w)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  w.answers['manager --side claude'] = said(null, 'done', '常駐小程式在 Codex 那一邊跑。Claude 機器人還留著 /名冊（沒人回答）。', {
    rows: [LEFT], choices: [{ id: 'helper-off', label: '關掉常駐小程式', args: ['manager', '--to', 'off'] }], tidy_commands: TIDY })
  w.answers[TIDY.args.join(' ')] = said(null, 'done', '舊的斜線指令清掉了。', { confirmed: true, rows: [['Claude 機器人留下的斜線指令', '刪了：/名冊']] })
  const tidies = () => setupRuns(w).map(r => r.slice(4).join(' ')).filter(a => a.includes('--tidy-commands'))

  await $.command.run({ command: 'dcroom-setup', args: '', origin: { kind: 'composer' },
    presentation: { isFullscreen: true, columns: 120, isColorless: false } } as any)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await pane.find({ type: 'Text', text: /設定完成/ }))?.text).toBe('設定完成')
  expect((await pane.find({ type: 'Text', text: /留下的斜線指令/ }))?.text).toBe(`${LEFT[0]}：${LEFT[1]}`)
  expect((await pane.find({ type: 'Button', key: 'helper-tidy' }))?.props.label).toBe('清掉舊的斜線指令')
  await pane.press({ key: 'helper' })
  expect(await pane.find({ type: 'Button', key: 'helper-off' })).toBeDefined()
  expect(await pane.find({ type: 'Button', key: 'helper-tidy' })).toBeDefined()
  expect(tidies()).toEqual([]) // a look runs nothing
  await pane.press({ key: 'helper-tidy' })
  expect(tidies()).toEqual([TIDY.args.join(' ')]) // exactly what it offered, with the look's mark
  expect((await pane.find({ type: 'Text', text: /面板說/ }))?.text).toBe('面板說：舊的斜線指令清掉了。')
  expect(await pane.find({ type: 'Button', key: 'helper-tidy' })).toBeUndefined()
  await pane.unmount()
})
