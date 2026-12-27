import { expect, mock, test } from 'claude-code/testing'

// Tests for the setup panel's 「移除…」 (claude/panel/register.tsx): first a look as three cards,
// then the confirm button runs exactly what the look offered, once. Run by tests/test_panel.py with
// `claude plugin test` on a copy of plugins/claude: process.run is answered by the fixtures below,
// so no program runs, nothing is removed and nothing goes to Discord.

const SID = '0f6b7a52-1d2c-4e8f-9a3b-5c6d7e8f9a0b'
const PY = 'C:\\Python312\\python.exe'

const PANE = {
  plugin: 'discord-ai-room',
  component: 'Pane',
  requestId: 'ai-room-setup',
  surface: 'desktop',
  props: { title: 'DC 平台設定', isFocused: false, bodyColumns: 70, placement: 'dock', scroll: { offset: 0, bodyRows: 30 }, view: {} },
} as const
const OPEN = [{ id: 'ai-room-setup', title: 'DC 平台設定', isShown: true, isFocused: false, isPlaced: true }]

type Answer = { step: number | null; state: string; say: string; facts: Record<string, unknown>; action: unknown }
const said = (state: string, say: string, facts: Record<string, unknown> = {}, action: unknown = null): Answer =>
  ({ step: null, state, say, facts, action })
const DONE = said('done', 'DC 平台設定好了。', { finished: true, step: null, flow: 'first', checks: [], token_files: [] })
const DISCORD_STAYS = ['Discord 伺服器、頻道、機器人', '不動，它們是你的。不要了，自己到 Discord 和 Developer Portal 刪。']
const THIS = ['removal', '--side', 'claude']
const BOTH = [...THIS, '--both']

function look(both: boolean): Answer {
  const args = [...(both ? BOTH : THIS), '--confirm']
  return said('todo', '移除之前先看一下：下面是會拿掉的、留著的、要你自己做的。', {
    side: 'claude', both, confirmed: false,
    remove: [['開機自動啟動', 'AI Room Claude (plugin).lnk'], ['Claude 外掛', '最後在背景用 claude plugin uninstall 拿掉']],
    keep: [['你的檔（設定、筆記、附件；不刪）', 'C:\\Users\\me\\.ai-room\\config.json'], DISCORD_STAYS],
    by_hand: both ? [['Codex 外掛', '到 Codex App 的外掛清單手動移除 discord-ai-room@ai-room']] : [],
  }, { id: 'remove-confirm', label: both ? '確定兩邊都刪' : '確定只刪這邊', args })
}

const DONE_REMOVAL = said('done', '拿掉了。Claude 外掛幾秒後在背景拿掉，這個面板也會跟著不見；重開 Claude 後生效。', {
  side: 'claude', both: true, confirmed: true, plugin_later: true,
  remove: [['開機自動啟動', 'AI Room Claude (plugin).lnk']], keep: [DISCORD_STAYS], by_hand: [],
})

type World = { runs: string[][]; timeouts: number[]; answers: Record<string, Answer> }

function ok(stdout: string, exitCode = 0) {
  return { value: { exitCode, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
}

function engine(on: any, answers: Record<string, Answer>, status: Answer = DONE): World {
  const w: World = { runs: [], timeouts: [], answers }
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('command.register', (_: unknown, e: any) => ({ value: { command: e.command ?? e.name ?? 'dcroom-setup' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.panes', () => ({ value: OPEN }))
  on('session.id', () => ({ value: SID }))
  on('session.info', () => ({ value: { transcriptPath: '', platform: 'windows', isHosted: false } }))
  on('fs.stat', (_: unknown, e: any) => ({ value: { kind: 'file', size: 103192, mtimeMs: 0, isLink: false, ...(e.resolve ? { realPath: e.path } : {}) } }))
  on('process.run', (_: unknown, e: any) => {
    const argv: string[] = [...e.argv]
    if (argv[0] === 'C:\\Windows\\System32\\where.exe') return ok(argv[1] === 'python' ? `${PY}\r\n` : '', argv[1] === 'python' ? 0 : 1)
    if (argv[0]?.endsWith('powershell.exe')) return ok('', 1) // no Python recorded by an installer
    if (argv.includes('-c')) return ok(JSON.stringify({ path: PY, version: '3.12.1', missing: [] }))
    w.runs.push(argv.slice(4))
    w.timeouts.push(e.init?.timeoutMs)
    const args = argv.slice(4).join(' ')
    const got = args.startsWith('status') ? status : w.answers[args]
    return got === undefined ? ok('', 2) : ok(JSON.stringify(got) + '\n')
  })
  return w
}

async function open($: any) {
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run({ command: 'dcroom-setup', args: '', origin: { kind: 'composer' },
    presentation: { isFullscreen: true, columns: 120, isColorless: false } } as any)
}

const texts = async (pane: any) => (await pane.findAll({ type: 'Text' })).map((t: any) => t.text)
const buttons = async (pane: any) => (await pane.findAll({ type: 'Button' })).map((b: any) => b.key)
const removals = (w: World) => w.runs.filter(r => r[0] === 'removal')

test('移除… first shows a look as three cards; the confirm button runs exactly what it offered, once', async ($, on) => {
  const w = engine(on, {
    [THIS.join(' ')]: look(false),
    [BOTH.join(' ')]: look(true),
    [[...BOTH, '--confirm'].join(' ')]: DONE_REMOVAL,
  })
  await open($)
  const pane = await $.ui.mount(PANE)
  expect(await buttons(pane)).toContain('remove')
  await pane.press({ key: 'remove' })
  expect(removals(w)).toEqual([THIS])
  let shown = await texts(pane)
  expect(shown).toContain('移除 Discord 討論室')
  expect(shown).toContain('要移除：只刪這邊（Claude）')
  expect(shown).toContain('會拿掉')
  expect(shown).toContain('開機自動啟動：AI Room Claude (plugin).lnk')
  expect(shown).toContain('留著（為什麼）')
  expect(shown).toContain(DISCORD_STAYS.join('：'))
  expect(shown).not.toContain('要你做的事') // nothing by hand: that card is not drawn
  expect((await pane.find({ key: 'remove-confirm' })).props.label).toBe('確定只刪這邊')
  expect(w.timeouts[w.timeouts.length - 1]).toBe(5 * 60_000)

  // 「兩邊都刪」 is only another look; the confirm button follows it.
  await pane.press({ key: 'remove-both' })
  expect(removals(w)).toEqual([THIS, BOTH])
  shown = await texts(pane)
  expect(shown).toContain('要移除：兩邊都刪（Claude 和 Codex）')
  expect(shown).toContain('要你做的事')
  expect(shown).toContain('Codex 外掛：到 Codex App 的外掛清單手動移除 discord-ai-room@ai-room')
  expect((await pane.find({ key: 'remove-confirm' })).props.label).toBe('確定兩邊都刪')

  await pane.press({ key: 'remove-confirm' })
  expect(removals(w)).toEqual([THIS, BOTH, [...BOTH, '--confirm']])
  expect(w.timeouts[w.timeouts.length - 1]).toBe(600_000)
  shown = await texts(pane)
  expect(shown).toContain(`面板說：${DONE_REMOVAL.say}`)
  // Done: no choice and no confirm any more, only the way back.
  expect(await buttons(pane)).toEqual(['remove-back'])

  await pane.press({ key: 'remove-back' })
  expect(w.runs[w.runs.length - 1]).toEqual(['status', '--session', SID])
  expect(await texts(pane)).toContain('設定完成')
  await pane.unmount()
})

test('the open removal screen keeps asking how the background step went, and shows a failure', { timeoutMs: 30_000 }, async ($, on) => {
  const clock = mock.clock(on)
  const check = ['plugin-out-result', '--side', 'claude', '--pid', '4242', '--since', '1765000000.000']
  const done = { ...DONE_REMOVAL, facts: { ...DONE_REMOVAL.facts, plugin_out_check: check } }
  const w = engine(on, {
    [BOTH.join(' ')]: look(true),
    [[...BOTH, '--confirm'].join(' ')]: done,
    [check.join(' ')]: said('waiting', 'Claude 外掛正在背景拿掉。'),
  })
  await open($)
  const pane = await $.ui.mount(PANE)
  await pane.press({ key: 'remove' })
  await pane.press({ key: 'remove-both' })
  await pane.press({ key: 'remove-confirm' })
  expect(await texts(pane)).toContain('拿掉了') // what was done, under its own title
  await clock.advance(5_000)
  expect(w.runs.filter(r => r[0] === 'plugin-out-result')).toEqual([check])
  expect(await texts(pane)).toContain(`面板說：${DONE_REMOVAL.say}`)
  w.answers[check.join(' ')] = said('stuck', 'Claude 外掛沒拿掉，要你手動移除：到 Claude App 的外掛清單移除它。',
    { by_hand: [['Claude 外掛', '背景沒拿掉（結束碼 1）：到 Claude App 的外掛清單手動移除']] })
  await clock.advance(5_000)
  const shown = await texts(pane)
  expect(shown).toContain('面板說：Claude 外掛沒拿掉，要你手動移除：到 Claude App 的外掛清單移除它。')
  expect(shown).toContain('要你做的事')
  expect(shown).toContain('Claude 外掛：背景沒拿掉（結束碼 1）：到 Claude App 的外掛清單手動移除')
  const asked = w.runs.length
  await clock.advance(60_000)
  expect(w.runs.length).toBe(asked) // a failure shown: no more asking
  await pane.unmount()
})

test('the removal screen shows its three parts, and the background step answer brings each one up to date', async ($, on) => {
  const clock = mock.clock(on)
  const check = ['plugin-out-result', '--side', 'claude', '--run', 'abcdabcdabcdabcd', '--home', 'C:\\h', '--pid', '4242']
  const parts = [['這台的檔案', '拿掉了'], ['Claude App 裡的外掛', '幾秒後在背景用 claude plugin uninstall 拿掉'],
    ['最後整理', 'App 的外掛確認拿掉後自動做']]
  const done = { ...DONE_REMOVAL, facts: { ...DONE_REMOVAL.facts, plugin_out_check: check, parts } }
  const w = engine(on, {
    [THIS.join(' ')]: look(false),
    [[...THIS, '--confirm'].join(' ')]: done,
    [check.join(' ')]: said('waiting', 'Claude 外掛正在背景拿掉。', { parts: [['Claude App 裡的外掛', '背景正在拿掉']] }),
  })
  await open($)
  const pane = await $.ui.mount(PANE)
  await pane.press({ key: 'remove' })
  await pane.press({ key: 'remove-confirm' })
  let shown = await texts(pane)
  expect(shown).toContain('進度')
  expect(shown).toContain('這台的檔案：拿掉了')
  expect(shown).toContain('最後整理：App 的外掛確認拿掉後自動做')
  await clock.advance(5_000)
  shown = await texts(pane)
  expect(shown).toContain('Claude App 裡的外掛：背景正在拿掉') // waiting: its part, newer
  expect(shown).toContain('這台的檔案：拿掉了') // the others as they were
  w.answers[check.join(' ')] = said('done', 'Claude 外掛拿掉了。', { parts: [['Claude App 裡的外掛', '拿掉了，已讀回 App 的清單確認'],
    ['最後整理', '做完了：程式的小檔都清掉了，沒有留下要你處理的東西']] })
  await clock.advance(5_000)
  shown = await texts(pane)
  expect(shown).toContain('Claude App 裡的外掛：拿掉了，已讀回 App 的清單確認')
  expect(shown).toContain('最後整理：做完了：程式的小檔都清掉了，沒有留下要你處理的東西')
  const asked = w.runs.length
  await clock.advance(60_000)
  expect(w.runs.length).toBe(asked) // done: no more asking
  await pane.unmount()
})

test('the background step is asked after only a few minutes at most, and never once the screen is left', { timeoutMs: 30_000 }, async ($, on) => {
  const clock = mock.clock(on)
  const check = ['plugin-out-result', '--side', 'claude', '--pid', '4242', '--since', '1765000000.000']
  const done = { ...DONE_REMOVAL, facts: { ...DONE_REMOVAL.facts, plugin_out_check: check } }
  const w = engine(on, {
    [THIS.join(' ')]: look(false),
    [[...THIS, '--confirm'].join(' ')]: done,
    [check.join(' ')]: said('waiting', 'Claude 外掛正在背景拿掉。'),
  })
  await open($)
  const pane = await $.ui.mount(PANE)
  await pane.press({ key: 'remove' })
  await pane.press({ key: 'remove-confirm' })
  await clock.advance(10 * 60_000)
  const n = w.runs.filter(r => r[0] === 'plugin-out-result').length
  expect(n).toBeGreaterThan(0)
  expect(n).toBeLessThanOrEqual(36) // 3 minutes of 5 seconds
  await pane.press({ key: 'remove-back' })
  await pane.press({ key: 'remove' })
  await pane.press({ key: 'remove-confirm' })
  await pane.press({ key: 'remove-back' })
  const before = w.runs.length
  await clock.advance(60_000)
  expect(w.runs.slice(before).filter(r => r[0] === 'plugin-out-result')).toEqual([])
  await pane.unmount()
})

test('a confirm button that would run anything but the removal is never shown or run', async ($, on) => {
  const odd = { ...look(false), action: { id: 'remove-confirm', label: '確定只刪這邊', args: ['do', 'start', '--side', 'claude'] } }
  const w = engine(on, { [THIS.join(' ')]: odd })
  await open($)
  const pane = await $.ui.mount(PANE)
  await pane.press({ key: 'remove' })
  expect(await buttons(pane)).not.toContain('remove-confirm')
  expect(removals(w)).toEqual([THIS])
  expect(w.runs.some(r => r[0] === 'do')).toBe(false)
  await pane.unmount()
})

test('this side\'s Bot in relay_bots: no confirm until the owner chose; the choice is another look', async ($, on) => {
  const BOT = '100000000000000050'
  const ask = said('todo', '移除之前先看一下。先選留著還是拿掉。', {
    side: 'claude', both: false, confirmed: false, relay_ids: [BOT], relay_choice: null, remove: [], keep: [DISCORD_STAYS],
    by_hand: [[`config.json 的 relay_bots：ID ${BOT}`, '先選「relay_bots 留著」或「從 config.json 拿掉」，再按確定']],
  })
  const DROP = [...THIS, '--relay', 'drop']
  const chosen = said('todo', '移除之前先看一下。', {
    side: 'claude', both: false, confirmed: false, relay_ids: [BOT], relay_choice: 'drop', keep: [DISCORD_STAYS], by_hand: [],
    remove: [[`config.json 的 relay_bots：ID ${BOT}`, '從 config.json 拿掉（改之前會先備份原檔到 trash）']],
  }, { id: 'remove-confirm', label: '確定只刪這邊', args: [...DROP, '--confirm', '--mark', 'abcdef0123456789'] })
  const w = engine(on, {
    [THIS.join(' ')]: ask,
    [DROP.join(' ')]: chosen,
    [[...DROP, '--confirm', '--mark', 'abcdef0123456789'].join(' ')]: DONE_REMOVAL,
  })
  await open($)
  const pane = await $.ui.mount(PANE)
  await pane.press({ key: 'remove' })
  let shown = await buttons(pane)
  expect(shown).not.toContain('remove-confirm')
  expect(shown).toContain('relay-keep')
  expect(await texts(pane)).toContain(`relay_bots 裡的 ${BOT}：`)
  await pane.press({ key: 'relay-drop' })
  expect(removals(w)).toEqual([THIS, DROP])
  expect((await pane.find({ key: 'relay-drop' })).props.variant).toBe('primary')
  await pane.press({ key: 'remove-confirm' })
  expect(removals(w)).toEqual([THIS, DROP, [...DROP, '--confirm', '--mark', 'abcdef0123456789']])
  shown = await buttons(pane)
  expect(shown).toEqual(['remove-back'])
  await pane.unmount()
})

test('a removal stops the asking again of a waiting step', async ($, on) => {
  const clock = mock.clock(on)
  const step4 = ['check', '--step', '4', '--side', 'claude']
  const status = said('todo', 'DC 平台還沒設定好：做到第 4 步。', { finished: false, step: 4, flow: 'first', checks: [step4], token_files: [] })
  const waiting = { ...said('waiting', '金鑰視窗開著。', { window_open: true }), step: 4 }
  const w = engine(on, { [step4.join(' ')]: waiting, [THIS.join(' ')]: look(false) }, { ...status, step: 4 })
  await open($)
  const pane = await $.ui.mount(PANE)
  await clock.advance(6_000)
  expect(w.runs.filter(r => r[0] === 'check').length).toBeGreaterThan(1) // it was asking again
  await pane.press({ key: 'remove' })
  const pressed = w.runs.length
  await clock.advance(60_000)
  expect(w.runs.slice(pressed)).toEqual([])
  await pane.unmount()
})
