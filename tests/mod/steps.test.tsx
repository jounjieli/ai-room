import { expect, mock, test } from 'claude-code/testing'

// Tests for the setup panel's full pane (claude/panel/register.tsx): the eight steps, the second
// side's three parts, each button's exact arguments, the two link fields, polling, and the one
// prompt the pane sends into the chat. Run by tests/test_panel.py with `claude plugin test` on a
// copy of plugins/claude: process.run is answered by the fixtures below, so no program runs,
// nothing is written and nothing goes to Discord.

const PLUGIN = 'discord-ai-room'
const SID = '0f6b7a52-1d2c-4e8f-9a3b-5c6d7e8f9a0b'
const PY = 'C:\\Python312\\python.exe'
const GUILD = '1400000000000000001'
const CHANNEL = '1400000000000000002'
const OWNER = '1400000000000000050'
// Shaped like a real bot token (the Bot's ID in base64, a time part, an HMAC part).
const FAKE_TOKEN = 'MTQwMDAwMDAwMDAwMDAwMDAx' + '.GhT3xQ.' + 'q8Vd0bLmZr4TnWy7KpXe2sJcAo9uHf1iNg6DvBtE'
const INVITE = `https://discord.com/oauth2/authorize?client_id=1400000000000000060&scope=bot&permissions=309237746768&guild_id=${GUILD}&disable_guild_select=true`
const INVITE_MANAGER = INVITE.replace('309237746768', '309506182224')
const SURFACES = ['terminal', 'desktop', 'vscode'] as const

// What may be pasted into the two link fields: [pasted, server, channel, problem], as plugin_setup.py's
// parse_guild_link reads it. tests/test_setup.py feeds these same lines (the JSON between the two
// marks) to it, so the panel and the program read links alike.
const LINK_SAMPLES: [string, string | null, string | null, string | null][] = [ // samples-begin
  ["https://discord.com/channels/1400000000000000001", "1400000000000000001", null, null],
  ["https://discord.com/channels/1400000000000000001/1400000000000000002", "1400000000000000001", "1400000000000000002", null],
  ["https://ptb.discord.com/channels/1400000000000000001/1400000000000000002/1400000000000000003", "1400000000000000001", "1400000000000000002", null],
  ["https://canary.discordapp.com/channels/1400000000000000001/", "1400000000000000001", null, null],
  [" <https://discord.com/channels/1400000000000000001/1400000000000000002?x=1> \n", "1400000000000000001", "1400000000000000002", null],
  ["discord.com/channels/1400000000000000001", "1400000000000000001", null, null],
  ["www.discord.com/channels/1400000000000000001/1400000000000000002", "1400000000000000001", "1400000000000000002", null],
  ["HTTPS://Discord.com/channels/1400000000000000001/1400000000000000002", "1400000000000000001", "1400000000000000002", null],
  ["https://discord.com/channels/1400000000000000001/abc", "1400000000000000001", null, null],
  ["  1400000000000000001\n", "1400000000000000001", null, null],
  ["https://discord.gg/abcDEF12", null, null, "invite"],
  ["discord.com/invite/abcDEF12", null, null, "invite"],
  ["https://discord.com/channels/@me/1400000000000000002", null, null, "dm"],
  ["https://discord.com/oauth2/authorize?client_id=1400000000000000060&scope=bot", null, null, "bot_invite"],
  ["https://discord.com/developers/applications/1400000000000000060/bot", null, null, "portal"],
  ["https://example.com/channels/1400000000000000001", null, null, "other_site"],
  ["example.com/x", null, null, "other_site"],
  ["https://discord.com/channels/abc", null, null, "bad_link"],
  ["https://discord.com/app", null, null, "bad_link"],
  ["https://discord.com/channels/1400000000000000001/1400000000000000002 --side=codex", null, null, "bad_link"],
  ["https://discord.com/channels/１４００００００００００００００００１", null, null, "bad_link"],
  ["12345", null, null, "bad_id"],
  ["１４００００００００００００００００１", null, null, "junk"],
  ["1400000000000000001 --side codex", null, null, "junk"],
  ["--side=codex", null, null, "junk"],
  ["我的伺服器", null, null, "junk"]
] // samples-end

const PANE = {
  plugin: PLUGIN,
  component: 'Pane',
  requestId: 'ai-room-setup',
  props: { title: 'DC 平台設定', isFocused: false, bodyColumns: 70, placement: 'dock', scroll: { offset: 0, bodyRows: 30 }, view: {} },
} as const
const OPEN = [{ id: 'ai-room-setup', title: 'DC 平台設定', isShown: true, isFocused: false, isPlaced: true }]

type Answer = { step: number | null; state: string; say: string; facts: Record<string, unknown>; action: unknown }
const said = (step: number | null, state: string, say: string, facts: Record<string, unknown> = {}, action: unknown = null): Answer =>
  ({ step, state, say, facts, action })
const act = (id: string, label: string, ...args: string[]) => ({ id, label, args })
const check = (step: number) => ['check', '--step', String(step), '--side', 'claude']

function standing(step: number, flow = 'first', checks: string[][] = [check(step)]): Answer {
  return said(step, 'todo', `DC 平台還沒設定好：做到第 ${step} 步。`, { finished: false, step, flow, checks, token_files: [] })
}

type World = {
  runs: string[][]
  status: Answer
  answers: Record<string, Answer>
  panes: unknown[]
  sent: any[]
}

function ok(stdout: string, exitCode = 0) {
  return { value: { exitCode, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
}

// The engine beneath the plugin: Python, plugin_setup.py's answers by arguments, the open pane,
// and the chat (what the plugin submits is recorded, never sent anywhere).
function engine(on: any, status: Answer, answers: Record<string, Answer>): World {
  const w: World = { runs: [], status, answers, panes: OPEN, sent: [] }
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('command.register', (_: unknown, e: any) => ({ value: { command: e.command ?? e.name ?? 'dcroom-setup' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.panes', () => ({ value: w.panes }))
  on('session.id', () => ({ value: SID }))
  on('session.info', () => ({ value: { transcriptPath: '', platform: 'windows', isHosted: false } }))
  on('fs.stat', (_: unknown, e: any) => ({ value: { kind: 'file', size: 103192, mtimeMs: 0, isLink: false, ...(e.resolve ? { realPath: e.path } : {}) } }))
  on('prompt.submit', (_: unknown, e: any) => {
    w.sent.push(e)
    return { text: e.text }
  })
  on('process.run', (_: unknown, e: any) => {
    const argv: string[] = [...e.argv]
    if (argv[0] === 'C:\\Windows\\System32\\where.exe') return ok(argv[1] === 'python' ? `${PY}\r\n` : '', argv[1] === 'python' ? 0 : 1)
    if (argv[0]?.endsWith('powershell.exe')) return ok('', 1) // no Python recorded by an installer
    if (argv.includes('-c')) return ok(JSON.stringify({ path: PY, version: '3.12.1', missing: [] }))
    w.runs.push(argv.slice(4))
    const args = argv.slice(4).join(' ')
    const got = args.startsWith('status') ? w.status : w.answers[args]
    return got === undefined ? ok('', 2) : ok(JSON.stringify(got) + '\n')
  })
  return w
}

async function open($: any) {
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run({ command: 'dcroom-setup', args: '', origin: { kind: 'composer' },
    presentation: { isFullscreen: true, columns: 120, isColorless: false } } as any)
}

const steps = (w: World) => w.runs.filter(r => r[0] !== 'status')
const texts = async (pane: any) => (await pane.findAll({ type: 'Text' })).map((t: any) => t.text)

test('each surface draws the eight steps with their marks, and the current step as a card', async ($, on) => {
  const clock = mock.clock(on)
  const w = engine(on, standing(2, 'first', [check(1), check(2)]), {
    [check(1).join(' ')]: said(1, 'done', '第 1 步好了。'),
    [check(2).join(' ')]: said(2, 'todo', '在 Discord 建一個自己的伺服器，貼上連結。', { side: 'claude', flow: 'first', guild: null }),
  })
  await open($)
  for (const surface of SURFACES) {
    const pane = await $.ui.mount({ ...PANE, surface })
    const shown = await texts(pane)
    expect(shown).toContain('✓ 1 裝外掛')
    expect(shown).toContain('▶ 2 建 Discord 伺服器')
    expect(shown).toContain('· 3 建機器人')
    expect(shown).toContain('· 8 啟動和驗收')
    expect(shown).toContain('第 2 步／共 8 步：建 Discord 伺服器')
    expect(shown).toContain('狀態：輪到你')
    expect(shown).toContain('面板說：在 Discord 建一個自己的伺服器，貼上連結。')
    expect(shown.some((t: string) => t.startsWith('要做的事：') && t.includes('複製連結'))).toBe(true)
    const links = await pane.findAll({ type: 'Link' })
    expect(links.map((l: any) => [l.props.label, l.props.href])).toEqual([['開 Discord', 'https://discord.com/app']])
    expect((await pane.findAll({ type: 'Input' })).map((i: any) => i.key)).toEqual(['guild-link'])
    await pane.unmount()
  }
  // Nothing waits, so nothing is asked again however long the pane stays open.
  const before = w.runs.length
  await clock.advance(120_000)
  expect(w.runs.length).toBe(before)
})

test('the server link goes to do guild as its ID only; a token pasted into the field is never used', async ($, on) => {
  const w = engine(on, standing(2), {
    [check(2).join(' ')]: said(2, 'todo', '貼上伺服器的連結。', { guild: null }),
    [`do guild --guild-id=${GUILD} --side claude`]: said(2, 'done', `第 2 步好了：伺服器 ID ${GUILD}。`, { guild: GUILD }),
  })
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  const before = w.runs.length
  await pane.input({ key: 'guild-link', text: ` ${FAKE_TOKEN} ` })
  expect(w.runs.length).toBe(before)
  const shown = await texts(pane)
  expect(shown.find((t: string) => t.startsWith('面板說：'))).toMatch(/Reset Token/)
  expect(JSON.stringify(shown)).not.toContain(FAKE_TOKEN.slice(0, 12))
  expect(JSON.stringify(w.runs)).not.toContain(FAKE_TOKEN.slice(0, 12))

  await pane.input({ key: 'guild-link', text: `  https://discord.com/channels/${GUILD}/${CHANNEL}  ` })
  // Done: on to the next step (status, then the checks it names).
  expect(w.runs.slice(before)).toEqual([['do', 'guild', `--guild-id=${GUILD}`, '--side', 'claude'],
    ['status', '--session', SID], check(2)])
  await pane.unmount()
})

test('each sample in the server field: only a checked ID reaches the program; anything else runs nothing and is not echoed', async ($, on) => {
  const answers: Record<string, Answer> = { [check(2).join(' ')]: said(2, 'todo', '貼上伺服器的連結。', { guild: null }) }
  for (const [, guild] of LINK_SAMPLES) {
    if (guild) answers[`do guild --guild-id=${guild} --side claude`] = said(2, 'todo', '再看一次。', { guild: null })
  }
  const w = engine(on, standing(2), answers)
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  for (const [text, guild] of LINK_SAMPLES) {
    const before = w.runs.length
    await pane.input({ key: 'guild-link', text })
    if (guild) {
      expect(w.runs.slice(before)).toEqual([['do', 'guild', `--guild-id=${guild}`, '--side', 'claude']])
      continue
    }
    expect([text, w.runs.length]).toEqual([text, before])
    const say = (await texts(pane)).find((t: string) => t.startsWith('面板說：')) ?? ''
    expect([text, say.length > 10, say.includes(text.trim())]).toEqual([text, true, false])
  }
  expect(JSON.stringify(w.runs)).not.toContain('codex')
  await pane.unmount()
})

test('step 3 runs nothing; step 4 opens the token window and is asked again only while it waits', async ($, on) => {
  const clock = mock.clock(on)
  const w = engine(on, standing(4, 'first', [check(4), check(5)]), {
    [check(4).join(' ')]: said(4, 'todo', '按「打開金鑰視窗」。', { ok: false, problems: [], window_open: false },
      act('token-window', '打開金鑰視窗', 'do', 'token-window', '--side', 'claude')),
    'do token-window --side claude': said(4, 'waiting', '金鑰視窗開著。', { ok: false, problems: [], window_open: true }),
  })
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await texts(pane)).toContain('第 3 步／共 8 步：建機器人')
  expect(await texts(pane)).toContain('讀訊息內容（Bot → Message Content Intent）：開')
  expect((await pane.find({ type: 'Link' }))?.props.href).toBe('https://discord.com/developers/applications')
  expect(await pane.find({ type: 'Button', key: 'act-token-window' })).toBeUndefined()
  expect(await pane.findAll({ type: 'Input' })).toEqual([])
  const before = w.runs.length
  await pane.press({ key: 'bot-made' })
  expect(w.runs.length).toBe(before)

  expect(await texts(pane)).toContain('第 4 步／共 8 步：輸入機器人金鑰')
  expect(await pane.findAll({ type: 'Input' })).toEqual([]) // no field ever takes the token
  await pane.press({ key: 'act-token-window' })
  expect(steps(w).slice(-1)[0]).toEqual(['do', 'token-window', '--side', 'claude'])
  expect(await texts(pane)).toContain('自動檢查：每 5 秒一次')

  w.answers[check(4).join(' ')] = said(4, 'waiting', '金鑰視窗開著。', { window_open: true })
  const pressed = w.runs.length
  await clock.advance(4_999)
  expect(w.runs.length).toBe(pressed)
  await clock.advance(1)
  expect(w.runs.slice(pressed)).toEqual([check(4)])
  await clock.advance(5_000)
  expect(w.runs.slice(pressed)).toEqual([check(4), check(4)])

  w.answers[check(4).join(' ')] = said(4, 'done', '第 4 步好了。', { ok: true, token_saved: true, bot_id: '1400000000000000052' })
  w.answers[check(5).join(' ')] = said(5, 'todo', '打開邀請連結。', { manager: false, invite_url: INVITE, needs: ['檢視頻道'] },
    act('check-5', '邀請好了，再檢查', ...check(5)))
  await clock.advance(5_000)
  expect(w.runs.slice(pressed + 2)).toEqual([check(4), ['status', '--session', SID], check(4), check(5)])
  expect(await texts(pane)).toContain('第 5 步／共 8 步：邀機器人進伺服器')
  expect(await texts(pane)).not.toContain('自動檢查：每 5 秒一次')
  const walked = w.runs.length
  await clock.advance(60_000)
  expect(w.runs.length).toBe(walked)
  await pane.unmount()
})

test('asking again stops once the pane is closed', async ($, on) => {
  const clock = mock.clock(on)
  const w = engine(on, standing(6), {
    [check(6).join(' ')]: said(6, 'waiting', `到 #ai-room 打 !我。`, { guild: GUILD, channel: CHANNEL, channel_link: `https://discord.com/channels/${GUILD}/${CHANNEL}` },
      act('check-6', '再檢查', ...check(6))),
  })
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await pane.find({ type: 'Link' }))?.props).toEqual({ href: `https://discord.com/channels/${GUILD}/${CHANNEL}`, label: '開 #ai-room' })
  const opened = w.runs.length
  await clock.advance(5_000)
  expect(w.runs.slice(opened)).toEqual([check(6)])
  await pane.unmount()
  w.panes = []
  await clock.advance(5_000)
  await clock.advance(60_000)
  expect(w.runs.slice(opened)).toEqual([check(6)])
})

// 179 asks in a row: how long it takes follows how busy the computer is (3.8 s on a quiet one, over
// the 5 s a test gets by default on a busy one), so it is given more time; what it checks is counts.
test('asking again stops by itself after 15 minutes', { timeoutMs: 30_000 }, async ($, on) => {
  const clock = mock.clock(on)
  const w = engine(on, standing(6), {
    [check(6).join(' ')]: said(6, 'waiting', '到 #ai-room 打 !我。', {}, act('check-6', '再檢查', ...check(6))),
  })
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'terminal' })
  const opened = w.runs.length
  await clock.advance(15 * 60_000)
  expect(w.runs.length - opened).toBe(179) // every 5 s until the 15 minutes are up
  expect(await texts(pane)).not.toContain('自動檢查：每 5 秒一次')
  await clock.advance(60_000)
  expect(w.runs.length - opened).toBe(179)
  await pane.press({ key: 'recheck' }) // the owner's own check starts it again
  expect(await texts(pane)).toContain('自動檢查：每 5 秒一次')
  await pane.unmount()
})

test('step 5: the invite link, and the manager choice reaches the check as --with-manager', async ($, on) => {
  const w = engine(on, standing(5), {
    [check(5).join(' ')]: said(5, 'todo', '打開邀請連結，按「授權」。', { manager: false, invite_url: INVITE, needs: ['檢視頻道', '管理頻道'] },
      act('check-5', '邀請好了，再檢查', ...check(5))),
    [[...check(5), '--with-manager'].join(' ')]: said(5, 'todo', '打開邀請連結，按「授權」。',
      { manager: true, invite_url: INVITE_MANAGER, needs: ['檢視頻道', '管理頻道', '管理身分組'] },
      act('check-5', '邀請好了，再檢查', ...check(5), '--with-manager')),
  })
  await open($)
  for (const surface of SURFACES) {
    const pane = await $.ui.mount({ ...PANE, surface })
    expect((await pane.find({ type: 'Link' }))?.props).toEqual({ href: INVITE, label: '打開邀請連結' })
    expect(await texts(pane)).toContain('要給的權限：檢視頻道、管理頻道')
    expect(await texts(pane)).toContain('這台兼跑常駐小程式（斜線指令、名牌身分組）：否')
    await pane.unmount()
  }
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await pane.press({ key: 'manager' })
  expect(steps(w).slice(-1)[0]).toEqual([...check(5), '--with-manager'])
  expect((await pane.find({ type: 'Link' }))?.props.href).toBe(INVITE_MANAGER)
  expect(await texts(pane)).toContain('這台兼跑常駐小程式（斜線指令、名牌身分組）：是')
  await pane.press({ key: 'act-check-5' })
  expect(steps(w).slice(-1)[0]).toEqual([...check(5), '--with-manager'])
  await pane.press({ key: 'manager' })
  expect(steps(w).slice(-1)[0]).toEqual(check(5))
  // A button made while the choice was yes loses the flag once the owner said no.
  w.answers[check(5).join(' ')] = said(5, 'todo', '打開邀請連結。', { manager: true, invite_url: INVITE_MANAGER },
    act('check-5', '邀請好了，再檢查', ...check(5), '--with-manager'))
  await pane.press({ key: 'recheck' })
  await pane.press({ key: 'act-check-5' })
  expect(steps(w).slice(-1)[0]).toEqual(check(5))
  // A link that is not Discord's invite page gets no button.
  w.answers[check(5).join(' ')] = said(5, 'todo', '打開邀請連結。', { invite_url: 'https://example.com/oauth2/authorize?x=1' })
  await pane.press({ key: 'recheck' })
  expect(await pane.findAll({ type: 'Link' })).toEqual([])
  await pane.unmount()
})

test('step 6: a channel of his own goes to do channel; 是我 confirms the account that typed !我', async ($, on) => {
  const w = engine(on, standing(6), {
    [check(6).join(' ')]: said(6, 'todo', '按「建 #ai-room 頻道」。', { guild: GUILD, channel: null },
      act('channel', '建 #ai-room 頻道', 'do', 'channel', '--side', 'claude')),
    [`do channel --channel-id=${CHANNEL} --in-guild=${GUILD} --side claude`]: said(6, 'todo',
      '第一個在 #ai-room 打 !我 的是「JJ」。是你嗎？', { guild: GUILD, channel: CHANNEL, claim: { id: OWNER, name: 'JJ' } },
      act('confirm-owner', '是我', 'do', 'confirm-owner', '--side', 'claude', '--user', OWNER)),
    [`do confirm-owner --side claude --user ${OWNER}`]: said(6, 'done', '第 6 步好了。', { owner: OWNER }),
  })
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await pane.findAll({ type: 'Input' })).map((i: any) => i.key)).toEqual(['channel-link'])
  await pane.input({ key: 'channel-link', text: `https://discord.com/channels/${GUILD}/${CHANNEL}` })
  expect(steps(w).slice(-1)[0]).toEqual(['do', 'channel', `--channel-id=${CHANNEL}`, `--in-guild=${GUILD}`, '--side', 'claude'])
  expect(await texts(pane)).toContain('打 !我 的人：JJ')
  expect(await pane.findAll({ type: 'Input' })).toEqual([]) // the channel is there now
  await pane.press({ key: 'act-confirm-owner' })
  expect(steps(w)).toContainEqual(['do', 'confirm-owner', '--side', 'claude', '--user', OWNER])
  await pane.unmount()
})

test('step 6: several 名冊 under the channel: the owner pastes the one the room uses', async ($, on) => {
  const ROSTER = '1000000000000000037'
  const pick = { guild: GUILD, channel: CHANNEL, roster: null, roster_pick: [{ id: '1000000000000000036' }, { id: ROSTER }] }
  const w = engine(on, standing(6), {
    [check(6).join(' ')]: said(6, 'todo', '#ai-room 裡已經有 2 串「名冊」。', pick),
    [`do channel --channel-id=${ROSTER} --in-guild=${GUILD} --side claude`]: said(6, 'todo', '打 !我。',
      { guild: GUILD, channel: CHANNEL, roster: ROSTER }),
  })
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await pane.findAll({ type: 'Input' })).map((i: any) => i.key)).toEqual(['roster-link'])
  await pane.input({ key: 'roster-link', text: `https://discord.com/channels/${GUILD}/${ROSTER}` })
  expect(steps(w).slice(-1)[0]).toEqual(['do', 'channel', `--channel-id=${ROSTER}`, `--in-guild=${GUILD}`, '--side', 'claude'])
  expect(await pane.findAll({ type: 'Input' })).toEqual([]) // chosen: no field any more
  await pane.unmount()
})

test('step 6: archived threads not all listed: 待確認 keeps the field for the 名冊 link', async ($, on) => {
  const ROSTER = '1000000000000000037'
  const unsure = { guild: GUILD, channel: CHANNEL, roster: null, roster_pick: [], pending: { task: 'roster', why: 'incomplete' } }
  const w = engine(on, standing(6), {
    [check(6).join(' ')]: said(6, 'stuck', '待確認：#ai-room 裡封存的討論串沒有讀完（翻頁停住了）。', unsure,
      act('roster-look', '再查一次', 'do', 'channel', '--side', 'claude')),
    [`do channel --channel-id=${ROSTER} --in-guild=${GUILD} --side claude`]: said(6, 'todo', '打 !我。',
      { guild: GUILD, channel: CHANNEL, roster: ROSTER }),
  })
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await pane.findAll({ type: 'Input' })).map((i: any) => i.key)).toEqual(['roster-link'])
  expect((await pane.findAll({ type: 'Button' })).map((b: any) => b.key)).toContain('act-roster-look')
  await pane.input({ key: 'roster-link', text: `https://discord.com/channels/${GUILD}/${ROSTER}` })
  expect(steps(w).slice(-1)[0]).toEqual(['do', 'channel', `--channel-id=${ROSTER}`, `--in-guild=${GUILD}`, '--side', 'claude'])
  await pane.unmount()
})

const ASKED = '1400000000000000061'
const askArgs = (how: string) => ['do', 'relay-ask', '--side', 'claude', '--id', ASKED, '--mark', 'a1b2c3d4e5f60718', how]
const asked = () => said(null, 'todo', `Claude 外掛從 App 拿掉了，config.json 的 relay_bots 還列著 ID ${ASKED}。`,
  { finished: false, step: 6, flow: 'first', checks: [check(6)], token_files: [], relay_ask: [ASKED],
    also: act('relay-ask-keep', '留著', ...askArgs('--keep')) },
  act('relay-ask-drop', '從 config.json 拿掉', ...askArgs('--drop')))

test('a relay_bots id of a side gone from its app is asked before any step: 留著 walks on', async ($, on) => {
  const w = engine(on, asked(), { [askArgs('--keep').join(' ')]: standing(6) })
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(steps(w)).toEqual([]) // no step's check before he decides
  expect(await pane.find({ type: 'Button', key: 'act-relay-ask-drop' })).toBeDefined()
  w.status = standing(6)
  await pane.press({ key: 'act-relay-ask-keep' })
  expect(steps(w)[0]).toEqual(askArgs('--keep'))
  await pane.unmount()
})

test('從 config.json 拿掉: its result stays on screen (no walk past it)', async ($, on) => {
  const result = said(null, 'done', `轉送已撤回：ID ${ASKED} 回應你的斜線指令不再算你下的。`, { stay: true })
  const w = engine(on, asked(), { [askArgs('--drop').join(' ')]: result })
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  w.status = standing(6)
  await pane.press({ key: 'act-relay-ask-drop' })
  expect(steps(w)).toEqual([askArgs('--drop')])
  expect((await pane.find({ type: 'Text', text: /轉送已撤回/ }))?.text).toBeDefined()
  await pane.unmount()
})

test('each sample in the channel field: a channel ID (with its server when it came in a link) or nothing run', async ($, on) => {
  const todo = said(6, 'todo', '按「建 #ai-room 頻道」。', { guild: GUILD, channel: null })
  const answers: Record<string, Answer> = { [check(6).join(' ')]: todo }
  const wanted = (text: string, guild: string | null, channel: string | null): string[] | null =>
    channel ? [`--channel-id=${channel}`, `--in-guild=${guild}`] : guild && /^\s*\d+\s*$/.test(text) ? [`--channel-id=${guild}`] : null
  for (const [text, guild, channel] of LINK_SAMPLES) {
    const ids = wanted(text, guild, channel)
    if (ids) answers[['do', 'channel', ...ids, '--side', 'claude'].join(' ')] = todo
  }
  const w = engine(on, standing(6), answers)
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  for (const [text, guild, channel] of LINK_SAMPLES) {
    const before = w.runs.length
    await pane.input({ key: 'channel-link', text })
    const ids = wanted(text, guild, channel)
    if (ids) {
      expect(w.runs.slice(before)).toEqual([['do', 'channel', ...ids, '--side', 'claude']])
      continue
    }
    expect([text, w.runs.length]).toEqual([text, before])
    const say = (await texts(pane)).find((t: string) => t.startsWith('面板說：')) ?? ''
    expect([text, say.includes('頻道'), say.includes(text.trim())]).toEqual([text, true, false])
  }
  await pane.unmount()
})

test('step 7: only 登記這個對話 reaches the model, with 加入 Discord, then step 7 is watched', async ($, on) => {
  const clock = mock.clock(on)
  const rows = mock.session(on)
  const join = ['check', '--step', '7', '--side', 'claude', '--session', SID]
  const w = engine(on, standing(7, 'first', [join]), {
    [join.join(' ')]: said(7, 'todo', '按「登記這個對話」。', { prompt: '加入 Discord', label: null },
      act('join-room', '登記這個對話', ...join)),
  })
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'terminal' })
  await pane.press({ key: 'recheck' })
  await clock.advance(30_000)
  expect(w.sent).toEqual([])
  const before = w.runs.length

  await pane.press({ key: 'act-join-room' })
  expect(w.sent.map(e => [e.text, e.origin?.asUser])).toEqual([['加入 Discord', true]])
  expect(w.runs.slice(before)).toEqual([join])
  expect((await texts(pane)).find((t: string) => t.startsWith('面板說：'))).toMatch(/已經在這個對話送出「加入 Discord」/)
  expect(await pane.find({ type: 'Button', key: 'act-join-room' })).toBeUndefined() // not sent twice
  await clock.advance(5_000)
  expect(w.runs.slice(before)).toEqual([join, join])

  w.answers[join.join(' ')] = said(7, 'done', '第 7 步好了：這個對話登記成 @Claude-助理。', { label: 'Claude-助理' })
  w.status = standing(7, 'first', [join, check(8)])
  w.answers[check(8).join(' ')] = said(8, 'todo', '按「啟動收件程式」。', { can_manager: true, manager_default: false },
    act('start', '啟動收件程式', 'do', 'start', '--side', 'claude'))
  await clock.advance(5_000)
  expect(await texts(pane)).toContain('第 8 步／共 8 步：啟動和驗收')
  await clock.advance(60_000)
  expect(w.sent).toHaveLength(1)
  expect(rows.appended()).toEqual([]) // nothing appended to the conversation
  await pane.unmount()
})

// Many asks on the mocked clock here too: over the default 5 s on a busy computer (6 s measured), so it is
// given more time; what it checks is that the button comes back and nothing is sent again.
test('step 7 gives up waiting after a while and offers the button again', { timeoutMs: 60_000 }, async ($, on) => {
  const clock = mock.clock(on)
  const join = ['check', '--step', '7', '--side', 'claude', '--session', SID]
  const w = engine(on, standing(7, 'first', [join]), {
    [join.join(' ')]: said(7, 'todo', '按「登記這個對話」。', {}, act('join-room', '登記這個對話', ...join)),
  })
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await pane.press({ key: 'act-join-room' })
  await clock.advance(5 * 60_000 + 5_000)
  const after = w.runs.length
  await clock.advance(60_000)
  expect(w.runs.length).toBe(after)
  expect(await pane.find({ type: 'Button', key: 'act-join-room' })).toBeDefined()
  expect(w.sent).toHaveLength(1)
  await pane.unmount()
})

test('step 8: the manager default, the start, and polling that never resends the test', async ($, on) => {
  const clock = mock.clock(on)
  const w = engine(on, standing(8), {
    [check(8).join(' ')]: said(8, 'todo', '按「啟動收件程式」。', { can_manager: true, manager_default: true, manager: false, guild: GUILD, channel: CHANNEL },
      act('start', '啟動收件程式', 'do', 'start', '--side', 'claude')),
    'do start --side claude --with-manager': said(8, 'waiting', '收件程式剛啟動，等它準備好。', { can_manager: true, manager_default: true, manager: true }),
  })
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await texts(pane)).toContain('這台兼跑常駐小程式（斜線指令、名牌身分組）：是')
  await pane.press({ key: 'act-start' })
  expect(steps(w).slice(-1)[0]).toEqual(['do', 'start', '--side', 'claude', '--with-manager'])
  w.answers[check(8).join(' ')] = said(8, 'waiting', '叫醒測試被讀到了，等 @Claude-助理 這一輪跑完。', { can_manager: true, manager_default: true,
    wake: 'read', wake_sent: true, delivered: true, read: true, woke: false })
  const started = w.runs.length
  await clock.advance(15_000)
  expect(w.runs.slice(started)).toEqual([check(8), check(8), check(8)])
  const reading = await texts(pane)
  expect(reading).toContain('被讀到：是')
  expect(reading).toContain('已要求喚醒：還沒看到')
  expect(reading).toContain('喚醒後看到對話活動：還沒')
  expect(reading.some(t => t.includes('叫醒測試：'))).toBe(false)
  w.answers[check(8).join(' ')] = said(8, 'done', '設定完成。', { can_manager: true, manager_default: true, shortcut: true, collecting: true,
    wake: 'woke', wake_sent: true, delivered: true, read: false, woke: true, extra: '@Claude-助理 測試', guild: GUILD, channel: CHANNEL })
  await clock.advance(5_000)
  const shown = await texts(pane)
  expect(shown).toContain('送達收件匣：是')
  expect(shown).toContain('被讀到：還沒')
  expect(shown).toContain('已要求喚醒：是（叫醒紀錄寫著這則測試）')
  expect(shown).toContain('喚醒後看到對話活動：要在桌面上看')
  expect(shown.some(t => t.includes('自己跑了一輪'))).toBe(false)
  w.answers[check(8).join(' ')] = said(8, 'done', '設定完成。', { can_manager: true, manager_default: true, shortcut: true, collecting: true,
    wake: 'woke', wake_sent: true, delivered: true, read: true, woke: true, active_after_wake: true, extra: '@Claude-助理 測試', guild: GUILD, channel: CHANNEL })
  await pane.press({ key: 'recheck' })
  const active = await texts(pane)
  expect(active).toContain('喚醒後看到對話活動：是（不一定是喚醒開的那一輪）')
  // What the files show is activity after the wake, not that the wake started a turn.
  expect(active.some(t => t.includes('桌面已接續') || t.includes('叫醒之後跑了新的一輪'))).toBe(false)
  expect(shown).toContain('自己再試（可不做）：在 #ai-room 打「@Claude-助理 測試」')
  expect((await pane.find({ type: 'Link' }))?.props.href).toBe(`https://discord.com/channels/${GUILD}/${CHANNEL}`)
  expect(w.runs.some(r => r.includes('--again'))).toBe(false)
  const done = w.runs.length
  await clock.advance(60_000)
  expect(w.runs.length).toBe(done)
  await pane.unmount()
})

test('the second side: three parts, trust not needed, the invite inside the second check', async ($, on) => {
  const clock = mock.clock(on)
  const second = ['check', '--flow', 'second', '--side', 'claude']
  const w = engine(on, standing(6, 'second', [second]), {
    [second.join(' ')]: said(6, 'todo', '先做好第 5 步：打開邀請連結。', { manager: false, invite_url: INVITE, needs: ['檢視頻道'] },
      act('check-5', '邀請好了，再檢查', ...check(5))),
    [[...second, '--with-manager'].join(' ')]: said(6, 'todo', '先做好第 5 步：打開邀請連結。', { manager: true, invite_url: INVITE_MANAGER },
      act('check-5', '邀請好了，再檢查', ...check(5), '--with-manager')),
  })
  await open($)
  for (const surface of SURFACES) {
    const pane = await $.ui.mount({ ...PANE, surface })
    const shown = await texts(pane)
    expect(shown).toContain('▶ A. 機器人和金鑰')
    expect(shown).toContain('－ B. 信任（Claude 這一邊不用）')
    expect(shown).toContain('· C. 登記和驗收')
    expect(shown).toContain('A. 機器人和金鑰：邀機器人進伺服器')
    expect((await pane.find({ type: 'Link' }))?.props.href).toBe(INVITE)
    await pane.unmount()
  }
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await pane.press({ key: 'manager' })
  expect(steps(w).slice(-1)[0]).toEqual([...second, '--with-manager'])
  expect((await pane.find({ type: 'Link' }))?.props.href).toBe(INVITE_MANAGER)
  await pane.press({ key: 'manager' })

  w.answers[second.join(' ')] = said(6, 'todo', '這一邊的機器人還看不到 #ai-room。在頻道設定 → 權限加上它。', { sees_channel: false, guild: GUILD, channel: CHANNEL },
    act('check-second', '再檢查', ...second))
  await pane.press({ key: 'recheck' })
  expect(await texts(pane)).toContain('A. 機器人和金鑰：讓機器人看得到 #ai-room')
  expect(await texts(pane)).toContain('機器人看得到頻道：還沒')
  await pane.press({ key: 'act-check-second' })
  expect(steps(w).slice(-1)[0]).toEqual(second)
  // Discord said "too fast": the second flow's own check is asked again, never step 6's.
  w.answers[second.join(' ')] = said(6, 'waiting', 'Discord 說太快了，等一下再檢查。', {}, act('check-second', '再檢查', ...second))
  await pane.press({ key: 'recheck' })
  const slowed = w.runs.length
  await clock.advance(5_000)
  expect(w.runs.slice(slowed)).toEqual([second])

  const join = ['check', '--step', '7', '--side', 'claude', '--session', SID]
  w.status = standing(7, 'second', [join])
  w.answers[join.join(' ')] = said(7, 'todo', '按「登記這個對話」。', {}, act('join-room', '登記這個對話', ...join))
  await pane.press({ key: 'recheck' })
  const shown = await texts(pane)
  expect(shown).toContain('✓ A. 機器人和金鑰')
  expect(shown).toContain('▶ C. 登記和驗收')
  expect(shown).toContain('C. 登記和驗收：登記這個對話')
  expect(w.sent).toEqual([])
  await pane.unmount()
})

test('a minimized pane shows only where setup stands', async ($, on) => {
  engine(on, standing(2), { [check(2).join(' ')]: said(2, 'todo', '貼上伺服器的連結。') })
  await open($)
  const pane = await $.ui.mount({ ...PANE, surface: 'desktop', props: { ...PANE.props, placement: 'widget' } })
  expect(await texts(pane)).toEqual(['DC 平台設定：第 2 步（輪到你）', '貼上伺服器的連結。'])
  expect(await pane.findAll({ type: 'Button' })).toEqual([])
  await pane.unmount()
})
