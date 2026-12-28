import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

import type { SetupAction, SetupAnswer, SetupFinished, SetupFlow, SetupPython } from '../types'

// The Discord AI room setup panel (the Claude side). It shows where setup stands and runs this
// plugin's own lib/plugin_setup.py for each step; every answer is one JSON object.
// Kept for the session only ($.state). It writes no file, calls no $.store and never asks for the
// plugin data folder: setup's progress lives in ~/.ai-room/state/setup-claude.json.
// The Bot's token never comes here: the owner pastes it into the token window plugin_setup.py opens.

const PANE = 'ai-room-setup'
// The four commands, the same four on both sides (Codex: skills of these names). Typing /dcroom lists
// them; none is a name anything else of these plugins, the old 1.9.x install or the apps use.
const COMMAND = 'dcroom-setup'
const COMMANDS: Record<string, string> = {
  'dcroom-setup': 'DC 平台（Discord AI 討論室）：打開設定面板，一步一步設定這台的 Claude 這一邊',
  'dcroom-status': 'DC 平台：看這台現在的狀態（兩邊設定、收件、常駐小程式、App 外掛），只看不改',
  'dcroom-manager': 'DC 平台：常駐小程式在哪一邊跑、有沒有連上；開、關、在 Claude 和 Codex 之間搬（先看再確定）',
  'dcroom-remove': 'DC 平台：移除（先看會拿掉什麼、留什麼，確定了才做）',
}
const HELPER_MS = 240_000 // a move waits for the old helper to end and the new one to connect (setup: about 90 s)
const TITLE = 'DC 平台設定'
const RUN_MS = 120_000 // the longest check (Discord, a lock) answers well within this
const [MIN_MAJOR, MIN_MINOR] = [3, 9]
const STATE_WORDS: Record<SetupAnswer['state'], string> = {
  done: '好了', todo: '輪到你', waiting: '等一下', stuck: '卡住了', blocked: '要你決定',
}

const python = atom({ plugin: 'discord-ai-room', key: 'python' } as const, null, { shape: 'python-1' })
const answer = atom({ plugin: 'discord-ai-room', key: 'answer' } as const, null, { shape: 'answer-1' })
const finished = atom({ plugin: 'discord-ai-room', key: 'finished' } as const, 'unknown', { shape: 'finished-1' })
const isBusy = atom({ plugin: 'discord-ai-room', key: 'isBusy' } as const, false)
const away = atom({ plugin: 'discord-ai-room', key: 'away' } as const, null)
const tokenFiles = atom({ plugin: 'discord-ai-room', key: 'tokenFiles' } as const, [], { shape: 'files-1' })
const flow = atom({ plugin: 'discord-ai-room', key: 'flow' } as const, null)
const standing = atom({ plugin: 'discord-ai-room', key: 'standing' } as const, null)
const botMade = atom({ plugin: 'discord-ai-room', key: 'botMade' } as const, false)
const manager = atom({ plugin: 'discord-ai-room', key: 'manager' } as const, null)
const joinSent = atom({ plugin: 'discord-ai-room', key: 'joinSent' } as const, null)
const polling = atom({ plugin: 'discord-ai-room', key: 'polling' } as const, false)
const removal = atom({ plugin: 'discord-ai-room', key: 'removal' } as const, null, { shape: 'removal-1' })
const removalBoth = atom({ plugin: 'discord-ai-room', key: 'removalBoth' } as const, false)
const fetching = atom({ plugin: 'discord-ai-room', key: 'fetching' } as const, false)
const blockedFetch = atom({ plugin: 'discord-ai-room', key: 'blockedFetch' } as const, null) // how this session's last download ended
const fetchStop = atom({ plugin: 'discord-ai-room', key: 'fetchStop' } as const, null) // a download was not the official file
const pythonGone = atom({ plugin: 'discord-ai-room', key: 'pythonGone' } as const, false) // THE MISSING-PYTHON NOTICE
const extra = atom({ plugin: 'discord-ai-room', key: 'extra' } as const, null, { shape: 'extra-1' }) // /dcroom-status, /dcroom-manager
const extraKind = atom({ plugin: 'discord-ai-room', key: 'extraKind' } as const, null)

const HOSTED = '這個對話不在你的電腦上跑，設定面板只能在你電腦上的終端機或 Claude 桌面版的 Code 分頁用。'
const NO_PANE = '這裡放不下設定面板：請在終端機或 Claude 桌面版的 Code 分頁打 /dcroom-setup。'
const NO_PYTHON = '找不到 Python 3.9 以上（看過 Windows 登記的、Python 安裝管理員的和 PATH 上的 python）。' +
  '請先裝 Python（python.org），裝好後按「重新檢查」。'
const STORE_PYTHON = 'Microsoft Store 版的 Python 不能用（開機自動啟動會失效），沒有用它。'
const PROMPT_DROP = '這段文字看起來像 Discord 機器人的金鑰，所以沒有送出。金鑰不要貼進對話：' +
  '請到 Developer Portal 的 Bot 頁按 Reset Token（貼過的那個就作廢了），再用設定面板的「打開金鑰視窗」貼進小視窗。'
const PROMPT_GUARD_FAILED = '金鑰檢查出錯，這段文字先沒有送出；再送一次試試。'
const TOOL_DENY = '這個工具要碰 Discord 機器人的金鑰檔，設定面板擋下了。金鑰只給收件程式用：不要讀、印或搜尋它。'
const HELPER_ACT = '子代理不能替主對話在討論室做這件事：它用的是主對話的名牌。把結果交回主對話，由主對話在 Discord 發。'
const HELPER_READ = '子代理讀討論室，要在 read 後面加上 --peek 再跑一次：只看，不算主對話讀過。沒加的話，主對話會漏掉這些訊息。'
const HELPER_UNCLEAR = '看不出這個指令要在討論室做什麼，先不讓它跑。子代理只能看：把動作直接寫在指令裡，例如 list、who、threads，或 read --thread <編號> --peek。'
const TOOL_GUARD_FAILED = '金鑰檔的檢查出錯，這次先不讓這個工具跑。'
const JOIN_FAILED = '沒能在這個對話送出「加入 Discord」。你也可以自己在這個對話打「加入 Discord」，再按「重新檢查」。'
const LINK_IS_TOKEN = '這看起來像機器人的金鑰，不是連結，面板沒有用它。金鑰只貼進金鑰視窗；' +
  '貼錯地方的金鑰，請到 Developer Portal 的 Bot 頁按 Reset Token 作廢。'

const SIDE = 'claude'
const POLL_MS = 5_000 // how often a waiting step is asked again
const POLL_LIMIT_MS = 15 * 60_000 // asking again stops by itself after this (the token window's life)
const JOIN_PROMPT = '加入 Discord' // the one text the panel ever sends into this chat
const JOIN_PATIENCE_MS = 5 * 60_000 // how long step 7 waits for the conversation to register itself

// ------------------------------------------------------------------ the two guards

// A Discord bot token: the Bot's ID in base64, a time part, an HMAC part, joined by dots.
const TOKEN_SHAPE = /^[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{20,}$/
const B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'

function fromBase64(text: string): string {
  let bits = 0
  let held = 0
  let out = ''
  for (const c of text) {
    const v = B64.indexOf(c)
    if (v < 0) return ''
    bits = ((bits << 6) | v) & 0xffff
    held += 6
    if (held >= 8) {
      held -= 8
      out += String.fromCharCode((bits >> held) & 0xff)
    }
  }
  return out
}

// True when some word of the text is shaped like a bot token whose first part is a Discord ID.
export function looksLikeBotToken(text: string): boolean {
  for (const word of text.split(/[^A-Za-z0-9_.-]+/)) {
    const bare = word.replace(/^\.+|\.+$/g, '')
    if (TOKEN_SHAPE.test(bare) && /^\d{17,20}$/.test(fromBase64(bare.split('.')[0] ?? ''))) return true
  }
  return false
}

const GUARDED_TOOLS = new Set(['Read', 'Grep', 'Bash', 'PowerShell'])
const ALWAYS_GUARDED = ['claude-bot.dpapi', 'codex-bot.dpapi'] // setup's own token files, by name

function plain(path: string): string {
  return path.replace(/\\/g, '/').replace(/\/+/g, '/').toLowerCase()
}

// What the tool call names: Read's file, Grep's folder and file pattern, the shell's command.
function namedIn(e: Record<string, unknown>): string {
  const fields = String(e.tool) === 'Read' ? ['file_path'] : String(e.tool) === 'Grep' ? ['path', 'glob'] : ['command']
  return plain(fields.map(f => (typeof e[f] === 'string' ? (e[f] as string) : '')).join('\n'))
}

// A token file is named by its whole path, by setup's own file names, or by its name beside its folder's.
export function namesTokenFile(text: string, files: readonly string[]): boolean {
  if (ALWAYS_GUARDED.some(name => text.includes(name))) return true
  return files.some(file => {
    const parts = plain(file).split('/').filter(Boolean)
    const name = parts[parts.length - 1] ?? ''
    const folder = parts[parts.length - 2] ?? ''
    return text.includes(plain(file)) || (name !== '' && text.includes(name) && (folder === '' || text.includes(folder)))
  })
}

// WHAT A HELPER MAY DO. A helper's step (the App names its agentId) runs with the main conversation's
// id: what it reads counts as read by the main conversation, which then never sees it, and what it
// sends, joins or leaves is signed with the main conversation's tag. So a helper may look (--peek) and
// look things up; the rest is the main conversation's. The command is taken apart as the shell would,
// so both ways the guide shows count and a text that only names one (a search, a file written) does not.
// It keeps a helper from slipping, it is no lock: a program started some other way is not seen.
const HELPER_MAY = new Set(['list', 'who', 'threads', 'download']) // and `read --peek`
const HELPER_MAY_NOT = new Set(['send', 'react', 'register', 'join', 'join-room', 'part', 'leave', 'leave-room',
  'new-thread', 'sync', 'roles', 'wait', 'serve', 'check'])
const PYTHON = /^(?:(?:.*\/)?(?:python[\w.]*|pyw?(?:\.exe)?)|\$\{?\w*py\w*\}?)$/ // a program, or a variable named for one
const SHELL = /^(?:.*\/)?(?:(?:ba|z|da)?sh|cmd|eval|(powershell|pwsh|iex|invoke-expression))(?:\.exe)?$/

// The words of each statement, their quotes taken off; what $(…), (…) and {…} run are statements too.
function statements(text: string, ps: boolean): string[][] {
  const out: string[][] = []
  const escape = ps ? '`' : '\\'
  let words: string[] = []
  let word: string | null = null
  let heredoc = ''
  const put = (s: string) => { word = (word ?? '') + s }
  const endWord = () => {
    if (word !== null) words.push(word)
    word = null
  }
  const endStatement = () => {
    endWord()
    if (words.length) out.push(words)
    words = []
  }
  const group = (at: number): [string, number] => { // what is in the bracket at `at`, and where that ends
    let depth = 0
    let quote = ''
    for (let i = at; i < text.length; i++) {
      const c = text[i] ?? ''
      if (c === escape && quote !== "'") i++
      else if (quote) quote = c === quote ? '' : quote
      else if (c === '"' || c === "'") quote = c
      else if (c === '(') depth++
      else if (c === ')' && --depth === 0) return [text.slice(at + 1, i), i]
    }
    return [text.slice(at + 1), text.length]
  }
  for (let i = 0; i < text.length; i++) {
    const c = text[i] ?? ''
    const next = text[i + 1] ?? ''
    if (c === escape) {
      if (next === '\r' || next === '\n') i += next === '\r' && text[i + 2] === '\n' ? 2 : 1 // goes on on the next line
      else if (!ps && /[\w.]/.test(next)) put('/') // a Windows path written bare
      else {
        put(next)
        i++
      }
    } else if (ps && word === '@' && (c === '"' || c === "'")) { // a here-string
      const stop = text.indexOf(`\n${c}@`, i)
      word = text.slice(i + 1, stop < 0 ? text.length : stop)
      i = stop < 0 ? text.length : stop + 2
    } else if (c === '"' || c === "'") {
      put('')
      for (i++; i < text.length && (text[i] !== c || (ps && text[i + 1] === c)); i++) {
        if (c === '"' && text[i] === '$' && text[i + 1] === '(') {
          const [inside, stop] = group(i + 1)
          out.push(...statements(inside, ps))
          put('$()')
          i = stop
          continue
        }
        if (ps ? text[i] === c || (c === '"' && text[i] === escape) : c === '"' && text[i] === escape && '"$`\\\n'.includes(text[i + 1] ?? ' ')) i++
        put(text[i] ?? '')
      }
    } else if (c === '(' || (c === '$' && next === '(')) {
      const [inside, stop] = group(c === '(' ? i : i + 1)
      out.push(...statements(inside, ps))
      if (ps) put(inside) // (Join-Path $room 'ai_room.py') is a word as well
      else if (c === '$') put('$()')
      else endStatement()
      i = stop
    } else if (c === '$' && next === '{') {
      const stop = text.indexOf('}', i)
      put(text.slice(i, stop < 0 ? text.length : stop + 1))
      i = stop < 0 ? text.length : stop
    } else if (!ps && c === '<' && next === '<' && text[i + 2] !== '<' && text[i - 1] !== '<') {
      const mark = /^<<-?[ \t]*(['"]?)([\w.-]+)\1/.exec(text.slice(i, i + 80))
      endWord()
      heredoc = mark?.[2] ?? ''
      i += (mark?.[0].length ?? 2) - 1
    } else if (c === '\n' && heredoc) { // its text is a file's, unless a shell is what reads it
      endStatement()
      const body = text.slice(i + 1).split('\n')
      const last = body.findIndex(line => line.trim() === heredoc)
      const lines = last < 0 ? body : body.slice(0, last)
      if (out[out.length - 1]?.some(w => SHELL.test(w))) out.push(...statements(lines.join('\n'), ps))
      i += lines.join('\n').length + (lines.length ? 1 : 0) + (last < 0 ? 0 : (body[last] ?? '').length)
      heredoc = ''
    } else if (c === '#' && word === null) {
      const stop = text.indexOf('\n', i)
      i = (stop < 0 ? text.length : stop) - 1
    } else if (';|\r\n)'.includes(c) || (c === '&' && text[i - 1] !== '>' && next !== '>') || (ps && (c === '{' || c === '}'))) endStatement()
    else if (/\s/.test(c)) endWord()
    else put(c)
  }
  endStatement()
  return out
}

// A word that is this computer's room program: not one of the same name in another folder (a test's copy).
function isRoomProgram(word: string): boolean {
  const path = word.replace(/['"()\s]+$/, '').replace(/^\.\//, '')
  if (!/(?:^|[\s/'"])ai_room\.py$/.test(path)) return false
  return !path.includes('/') || /\$|join-path|(?:^|\/)\.ai-room\/(?:\.\/)?ai_room\.py$/.test(path)
}

function deniedIn(text: string, ps: boolean): string | null {
  const all = statements(text, ps).map(words => words.map(plain))
  const held = new Map<string, string[]>() // variables that hold the program's path, or python and the path
  for (const words of all) {
    const sets = words.map(w => /^\$?(\w+)=([^]+)$/.exec(w)).map(m => [m?.[1], m?.[2]])
    if (words[1] === '=') sets.push([/^\$(\w+)$/.exec(words[0] ?? '')?.[1], words.slice(2).join(' ')])
    for (const [name, value] of sets) {
      if (!name || !value?.includes('ai_room.py')) continue
      const parts = value.split(/\s+/)
      held.set(name, PYTHON.test(parts[0] ?? '') ? parts : [value])
    }
  }
  for (const written of all) {
    const words = written.flatMap(w => held.get(/^\$\{?(\w+)\}?$/.exec(w)?.[1] ?? '') ?? [w])
    const shell = words.findIndex(w => SHELL.test(w))
    for (const w of shell < 0 ? [] : words.slice(shell + 1)) { // bash -c "…"
      const why = /\s/.test(w) && w.includes('ai_room.py') ? deniedIn(w, !!SHELL.exec(words[shell] ?? '')?.[1]) : null
      if (why) return why
    }
    for (const [k, w] of words.entries()) {
      if (!isRoomProgram(w)) continue
      let by = k - 1 // what runs it: the word before it and before Python's own options
      while (by >= 0 && ((words[by] ?? '').startsWith('-') || /^-[xw]$/.test(words[by - 1] ?? ''))) by--
      const runs = by < 0 || PYTHON.test(words[by] ?? '')
      if (!runs && !(words[by] ?? '').startsWith('$')) continue // grep … ai_room.py
      const [action = '', ...rest] = words.slice(k + 1)
      const options = rest.includes('--') ? rest.slice(0, rest.indexOf('--')) : rest
      if (options.includes('--help') || options.includes('-h')) continue
      if (HELPER_MAY_NOT.has(action)) return HELPER_ACT
      if (action === 'read' && !options.includes('--peek')) return HELPER_READ
      if (runs && action.startsWith('$')) return HELPER_UNCLEAR
    }
  }
  return null
}

export function helperDenied(command: string, powershell: boolean): string | null {
  return /\.ai-room/i.test(command) ? deniedIn(command, powershell) : null
}

// The session's first status, which names the token files; a guard waits for it a little.
let booting: Promise<void> | null = null
const BOOT_WAIT_MS = 5_000

async function knownTokenFiles($: any): Promise<string[]> {
  try {
    if (booting) await Promise.race([booting, $.clock.sleep(BOOT_WAIT_MS)])
    return await read($, tokenFiles)
  } catch {
    return []
  }
}

// ------------------------------------------------------------------ Python and the bridge

// The present check, as plugin_life.py's PROBE: the Python run as itself says its own path, its
// version, and which of the modules named after the code (python_pin.json's needs, the one list) it
// cannot import. Fixed text; the names come as arguments.
const PROBE = 'import sys, json\ndef gone(name):\n    try:\n        __import__(name)\n    except BaseException:\n' +
  '        return True\n    return False\nprint(json.dumps({"path": sys.executable, "version": "%d.%d.%d" % sys.version_info[:3],\n' +
  '                  "missing": [n for n in sys.argv[1:] if gone(n)]}))\n'
const PROBE_MS = 20_000 // a Python that hangs longer is not usable
// The owner's Python is asked one thing more: THE POINTER CHECK, setup's own function
// (plugin_life.note_problem, loaded from this plugin's lib, the first argument): why python.txt
// cannot name it in a form both sides' hooks read, "" when it can. Fixed text.
const NOTED_PROBE = 'import sys, json\nlib = sys.argv[1]\ndef gone(name):\n    try:\n        __import__(name)\n' +
  '    except BaseException:\n        return True\n    return False\nmissing = [n for n in sys.argv[2:] if gone(n)]\n' +
  'try:\n    sys.path.insert(0, lib)\n    import plugin_life\n    note = plugin_life.note_problem(sys.executable)\n' +
  'except BaseException as exc:\n    note = "setup could not check it here (%s)" % type(exc).__name__\n' +
  'print(json.dumps({"path": sys.executable, "version": "%d.%d.%d" % sys.version_info[:3],\n' +
  '                  "missing": missing, "note": note}))\n'

// One Python asked now (started by THE LAUNCH, its disk check first): got, what it says of itself
// when it ran and imports every module in needs, else null; launched, how THE LAUNCH went, as it
// came back. With lib, the pointer check too: its answer's note ("" or why), as it said.
type Asked = { launched: Launched['is']; got: (SetupPython & { note?: string }) | null }

async function askNow($: any, exe: string, needs: readonly string[], lib?: string): Promise<Asked> {
  const code = lib === undefined ? [PROBE, ...needs] : [NOTED_PROBE, lib, ...needs]
  const ran = await launch($, exe, ['-I', '-c', ...code], { timeoutMs: PROBE_MS })
  return { launched: ran.is, got: ran.is === 'started' ? probeSaid(ran.ran) : null }
}

function probeSaid(ran: any): (SetupPython & { note?: string }) | null {
  try {
    const got = ran?.exitCode === 0 ? JSON.parse(String(ran.stdout).trim().split(/\r?\n/).pop() ?? '') : null
    if (got && typeof got.path === 'string' && typeof got.version === 'string' &&
      Array.isArray(got.missing) && got.missing.length === 0) {
      return { path: got.path, version: got.version, ...(typeof got.note === 'string' ? { note: got.note } : {}) }
    }
  } catch {
    // it ran but did not answer
  }
  return null
}

// THE LAUNCH: the one place the panel starts a Python (askNow's probes, runWith's plugin_setup.py),
// and every start passes its disk check first (startable), where it really is read from disk right
// before: a copy of the room's own (named under <room>\python) must be in THE PLACE (inPlace); any
// other Python (the owner's, handed over as THE GATE's real path) passes THE GATE again as that very
// file. Windows' own tools start in runTool, and only those. Not on Windows (setup does not support
// it yet: no copy of the room's own, no GATE), the Python the system names starts as before.
// Its outcome is carried from that moment to whatever decides on it; nothing looks at the place
// again later to fill one in (Launched):
//   started: it ran (ran: its exit code and output, whatever they say);
//   unconfirmed: not started, its place was not confirmed on disk right before;
//   refused: tried, and the start call itself was refused by the system: the error came from the
//     start (stage 'start', FAILED AT) with a refusal code (REFUSAL);
//   failed: tried, and anything else: the start failed for another reason, or the process started
//     and then something failed (reading its output, its exit, a timeout), or where it failed is
//     not known: never taken for a refusal, whatever words its error has.
type Launched = { is: 'started'; ran: any } | { is: 'unconfirmed' } | { is: 'refused' | 'failed'; stage: Stage; why: string }

async function launch($: any, exe: string, rest: string[], init: Record<string, unknown>): Promise<Launched> {
  let placed = false
  try {
    placed = await startable($, exe)
  } catch {
    placed = false // its place could not be read: not confirmed
  }
  if (!placed) return { is: 'unconfirmed' }
  try {
    return { is: 'started', ran: await $.process.run([exe, ...rest], init) }
  } catch (err) {
    const at = failedAt(err, exe)
    return { is: at.stage === 'start' && REFUSAL.has(at.code) ? 'refused' : 'failed', stage: at.stage, why: String(err) }
  }
}

// FAILED AT: where a launch's error came from, as the error itself states it (process.run gives no
// field for it), recorded by THE LAUNCH at that moment:
//   start: the start call itself failed, before any process existed: the error states the start
//     call (spawn, uv_spawn, posix_spawn, CreateProcess) of this very file and its code, in its own
//     fields (syscall, path, code) or as the whole of its message, as Node (`spawn <file> <CODE>`)
//     and libuv (`<CODE>: <words>, uv_spawn '<file>'`) put it;
//   after: the process existed and something later failed (a timeout, reading its output, its
//     exit, ending it);
//   unknown: anything else.
// code: the start call's own code, with 'start' only. A refusal code anywhere else (a later step's
// error, a word somewhere in the text, another file's start) is never the start's. GUESS on the
// engine's shapes; part 5's real-PC run checks them: a shape not known here stays unknown, so the
// STOP holds (never blocked by mistake).
type Stage = 'start' | 'after' | 'unknown'
const START_CALL = /^(?:spawn|uv_spawn|posix_spawn|CreateProcess[AW]?)$/
const NODE_START = /^spawn (.+) ([A-Z][A-Z0-9_]*)$/
const UV_START = /^([A-Z][A-Z0-9_]*): [^\r\n]*, (?:spawn|uv_spawn|posix_spawn) '(.+)'$/
const LATER = /time[ds]?[ -]?out|ETIMEDOUT|\b(?:pipe|output|stdout|stderr|stdin|read|exit(?:ed)?|kill(?:ed)?|signal|wait)\b/i
// What the engine puts in front of the error it passes on ("HooksError: <plugin>: $.process.run: "):
// the error's own words follow it.
const PASSED_ON = /^(?:[A-Za-z]*Error: )?(?:[\w.-]+: \$\.process\.run: )?/
// A start the system clearly refused: errno EACCES or EPERM, or Windows' own names for it (access
// denied; blocked by policy, as AppLocker answers; Smart App Control or WDAC).
const REFUSAL = new Set(['EACCES', 'EPERM', 'ERROR_ACCESS_DENIED', 'ERROR_ACCESS_DISABLED_BY_POLICY',
  'ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION'])

function failedAt(err: unknown, exe: string): { stage: Stage; code: string } {
  const own: Record<string, unknown> = isObject(err) ? err : {}
  const text = (typeof own.message === 'string' ? own.message : String(err)).trim().replace(PASSED_ON, '')
  const start = startStated(own, text)
  if (start !== null && (start.file === null || samePlace(start.file, exe))) return { stage: 'start', code: start.code }
  return { stage: LATER.test(text) ? 'after' : 'unknown', code: '' }
}

// The start call an error states, from its own fields first, else from the whole of its message:
// the file it names (null: none) and its code; null when it states no start call.
function startStated(own: Record<string, unknown>, text: string): { file: string | null; code: string } | null {
  if (typeof own.syscall === 'string' && typeof own.code === 'string') {
    const [call = '', ...file] = own.syscall.split(' ')
    if (!START_CALL.test(call)) return null
    return { file: file.length ? file.join(' ') : typeof own.path === 'string' ? own.path : null, code: own.code }
  }
  const node = NODE_START.exec(text)
  if (node) return { file: node[1]!, code: node[2]! }
  const uv = UV_START.exec(text)
  return uv ? { file: uv[2]!, code: uv[1]! } : null
}

async function startable($: any, exe: string): Promise<boolean> {
  if ((await $.session.info()).platform !== 'windows') return true
  const room = await roomDir($)
  const rest = room ? below(exe, `${room}\\python`) : null
  if (room && rest !== null) {
    const tag = /^([^\\]+)\\python\.exe$/i.exec(rest)?.[1]
    return tag !== undefined && TAG.test(tag) && (await inPlace($, room, tag))
  }
  const seen: Search = { found: null, store: false, refused: [], unsure: [], unfit: [] }
  const real = await gate($, exe, await projectPlaces($), seen)
  return real !== null && samePlace(real, exe)
}

function newEnough(version: string): boolean {
  const [major = 0, minor = 0] = version.split('.').map(Number)
  return major > MIN_MAJOR || (major === MIN_MAJOR && minor >= MIN_MINOR)
}

// THE ORDER of finding a Python (the owner's choice: the room's own copy on every computer, his own
// Python only when that cannot be had): the one kept for the session; the room's own finished copy
// (python.txt's first, then any other), asked as it is now; else the download is offered
// (pythonOffer). The owner's own Python is looked for only when no download can be had here (not
// Windows, no pin, no shared folder) or when this session's download was blocked (FALLBACK_WHY: it
// could not be fetched, unpacked or run here). A download that came but did not match the pin's
// SHA-256, or a copy that failed its check, stops there: never a reason to run another Python.
// While the integrity stop is set (THE STOP, below) the Python kept for the session is not trusted
// (it may be an owner's Python kept before the stop) and no owner's Python is looked for: only the
// room's own finished copy is used, and the one python.txt names (THE NOTED PYTHON), asked afresh.
//
// THE NOTED PYTHON (build 93): a computer that was set up before with the owner's own Python
// (python.txt, the one line the hooks read, names it: notedOwn) goes on with that one, before any
// offer: the panel shows where setup stands as the hooks run it. Offering the download first there
// hid the finished setup behind step 1, and pressing it moved the hooks alone (the shortcut, the
// task and the running programs stayed on his: THE SWITCH). It is asked like any Python of his
// (ownersPython: THE GATE, the present check, THE POINTER CHECK), under THE STOP too, afresh each
// time: the stop keeps a refused download from becoming a reason to look for another Python, and
// this one is not another (the hooks run it every turn, stop or no stop). Without it a refused
// download during THE SWITCH left the finished setup shown as step 1 for the rest of the session.
// One that does not pass is not used: the offer, saying which one cannot be used (pythonOffer's
// `broken`), or under the stop the stop's own words.
export async function findPython($: any): Promise<SetupPython | null> {
  const stop = await read($, fetchStop)
  const known = await read($, python)
  if (known && !stop) return known
  const isWindows = (await $.session.info()).platform === 'windows'
  const own = isWindows ? await bundledPython($) : null
  if (own) {
    await update($, python, () => own)
    return own
  }
  const noted = isWindows ? await notedOwn($) : null
  const his = noted === null ? null : (await ownersPython($, isWindows, [noted])).found
  if (his) {
    await update($, python, () => his)
    return his
  }
  if (stop) return null
  if (await canFetch($) && !(await fallbackAllowed($))) return null // the offer first
  const found = (await ownersPython($, isWindows)).found
  if (found) await update($, python, () => found)
  return found
}

// THE STOP (the download's two states, kept apart): blockedFetch is how the session's last download
// ended, written as each attempt ends; fetchStop is the integrity stop. A refusal of the file as not
// the official one (STOP_WHY: certutil's mismatch, the new Python's hash) sets the stop for the rest
// of the session, whatever came before; later attempts that fail on the network, unpacking or running
// do not lift it; only a later download whose SHA-256 is verified, finished by private-python's
// answer, that answer agreeing with this download's own CHOICE RECORD, and the copy chosen confirmed
// by its finish marker at its real path does (getPrivatePython, THE FINISH). A lost answer
// is that attempt's 'lost', one short of a confirmed finish (THE FINISH) its 'unconfirmed', and the
// stop stays either way. The owner's own
// Python is allowed only while no stop is set and the last attempt ended in FALLBACK_WHY. Every
// entry (findPython, 「重新檢查」, the download's answer) reads these two, nothing else.
async function fallbackAllowed($: any): Promise<boolean> {
  return !(await read($, fetchStop)) && FALLBACK_WHY.has(String(await read($, blockedFetch)))
}

// One attempt ended: its outcome recorded; an integrity refusal sets the stop and drops the Python
// kept for the session.
async function attemptEnded($: any, why: string | null): Promise<void> {
  await update($, blockedFetch, () => why)
  if (why !== null && STOP_WHY.has(why)) {
    await update($, fetchStop, () => why)
    await update($, python, () => null)
  }
}

// The download can be offered here: Windows, a readable pin, a shared folder to put it in.
async function canFetch($: any): Promise<boolean> {
  return (await $.session.info()).platform === 'windows' && !!(await readPin($)) && !!(await roomDir($))
}

// Why a download did not work that lets the owner's own Python be used instead: it could not be
// fetched, unpacked, or started on this computer ('blocked': only when the system clearly refused
// the start, THE LAUNCH's 'refused'). Anything else (the file not the official one, a copy that
// failed its check, a start not tried or one that failed otherwise: 'unconfirmed') stops.
const FALLBACK_WHY = new Set(['net', 'unpack', 'blocked'])
const STOP_WHY = new Set(['mismatch', 'hash']) // not the official file: setup stops, whatever else is here

// What the search for the owner's own Python saw: the one found (run and checked), whether a
// Store Python was passed over, those refused without running (inside this session's project
// folder), and those it could not confirm (where they really land could not be read): never run.
// unfit: those that ran but cannot be written down for the hooks, or answered as another file, each
// with why in plain words.
type Search = { found: SetupPython | null; store: boolean; refused: string[]; unsure: string[]; unfit: string[] }

// The owner's own Python, from where installers record it, never by running a launcher that picks
// one itself (py, the install manager's aliases): the PEP 514 keys (HKCU, then HKLM:
// ExecutablePath, else InstallPath\python.exe), the install manager's folders
// (%LOCALAPPDATA%\Python\pythoncore-3.*-64), then python on the PATH. Every one, whatever its source,
// passes THE GATE (gate, below) before it runs; then askNow, the present check; then the path it
// gives of itself passes the gate too and must be the same file; then THE POINTER CHECK, asked in
// the same run (NOTED_PROBE: plugin_life.note_problem, python.txt can name it in a form both sides'
// hooks read). Only then is it found, as the checked real path, never the name it was listed by.
// The one python.txt names (notedOwn) is looked at first: the hooks run with it already. `only`:
// these and no others (THE NOTED PYTHON asks that one alone, nothing is searched for).
async function ownersPython($: any, isWindows: boolean, only?: string[]): Promise<Search> {
  const seen: Search = { found: null, store: false, refused: [], unsure: [], unfit: [] }
  const needs = (await readPin($))?.needs ?? []
  const lib = `${bare($.plugin.root)}${isWindows ? '\\' : '/'}lib`
  if (!isWindows) {
    for (const name of ['python3', 'python']) {
      const { got } = await askNow($, name, needs, lib)
      if (got && newEnough(got.version) && notable(got, seen)) return { ...seen, found: { path: got.path, version: got.version } }
    }
    return seen
  }
  const project = await projectPlaces($)
  const tried: string[] = []
  const noted = only ? null : await notedOwn($)
  for (const exe of only ?? [...(noted === null ? [] : [noted]), ...await registered($), ...await managed($), ...await onPath($)]) {
    const real = await gate($, exe, project, seen)
    if (!real || tried.some(t => samePlace(t, real))) continue
    tried.push(real)
    const { got } = await askNow($, real, needs, lib)
    if (!got || !newEnough(got.version)) continue
    const itself = await gate($, got.path, project, seen) // the path it gives of itself
    if (!itself) continue
    if (!samePlace(itself, real)) {
      seen.unfit.push(`${exe}（它回報自己是 ${got.path}，和檢查過的不是同一個檔案）`)
      continue
    }
    if (notable({ ...got, path: real }, seen)) return { ...seen, found: { path: real, version: got.version } }
  }
  return seen
}

function isStore(path: string): boolean {
  return segments(path).some(s => sameName(s, 'WindowsApps') || /^PythonSoftwareFoundation\.Python/i.test(s))
}

// The Python this computer was set up with before, when it is the owner's own: python.txt's first
// line (hook.cmd reads no other) as a full path on a local drive that is no copy of the room's own.
// null: no python.txt, a line inside the shared folder (python\<tag>\python.exe), or a path into
// the room's python folder, short 8.3 names read as long ones (those are bundledPython's). Read
// only: nothing is run here, and nothing but this line is looked at (no registry, no PATH).
async function notedOwn($: any): Promise<string | null> {
  const room = await roomDir($)
  if (!room) return null
  let line = ''
  try {
    line = String(await $.fs.read(`${room}\\python.txt`)).split(/\r?\n/)[0]!.trim()
  } catch {
    return null
  }
  if (!isLocal(line) || below(line, `${room}\\python`) !== null) return null
  if (!line.includes('~')) return line
  const long = await longPath($, line) // an 8.3 short name may hide the room's python folder
  return long !== null && below(long, `${room}\\python`) !== null ? null : line
}

// The session's project folder, as named and where it really lands; empty when not a local folder.
async function projectPlaces($: any): Promise<string[]> {
  const project = await envOf(() => $.session.cwd())
  if (!isFull(project)) return [] // / or \, any prefix: THE PARSER
  return [project, ...[await realOf($, project)].filter((p): p is string => !!p)]
}

async function realOf($: any, path: string): Promise<string | null> {
  try {
    const got = await $.fs.stat(path, { resolve: true })
    return typeof got.realPath === 'string' ? got.realPath : null
  } catch {
    return null
  }
}

// THE GATE: every Python of the owner's passes it before it runs, whatever its source (PEP 514, the
// install manager, the PATH) and again for the path it gives of itself. The rules, each one:
//   1. where it really lands is read from disk (a file, not empty); unreadable: never run (unsure);
//   2. that real place is local (a drive letter), not a share;
//   3. neither the name nor the real place is under WindowsApps / the Store's Python (store);
//   4. neither is inside this session's project folder, compared by real places too (refused).
// Its answer is the real path: what runs and what setup is given afterwards.
async function gate($: any, exe: string, project: string[], seen: Search): Promise<string | null> {
  if (isStore(exe)) {
    seen.store = true
    return null
  }
  let real: string | undefined
  try {
    const got = await $.fs.stat(exe, { resolve: true })
    real = got.kind === 'file' && got.size > 0 ? got.realPath : undefined
  } catch {
    return null // not there
  }
  if (!real || !isLocal(real)) {
    seen.unsure.push(exe)
    return null
  }
  if (isStore(real)) {
    seen.store = true
    return null
  }
  const inside = (p: string) => project.some(f => samePlace(p, f) || below(p, f) !== null)
  if (inside(exe) || inside(real)) {
    seen.refused.push(exe)
    return null
  }
  return real
}

// THE POINTER CHECK's answer for one Python that ran: python.txt can name it (no note), else it is
// listed with why, in plain words, and not used.
function notable(got: SetupPython & { note?: string }, seen: Search): boolean {
  if (!got.note) return true
  seen.unfit.push(/[。）]$/.test(got.note) ? got.note : `${got.path}（${got.note}）`)
  return false
}

// PEP 514: every InstallPath key under HKCU\Software\Python, then HKLM's, read by PowerShell
// (fixed text; its output in UTF-8, so a path with any letters comes through whole).
const PS_PEP514 = "$ErrorActionPreference = 'SilentlyContinue'; [Console]::OutputEncoding = [Text.Encoding]::UTF8; " +
  "foreach ($h in 'HKCU:\\Software\\Python', 'HKLM:\\Software\\Python') { " +
  "Get-ChildItem -LiteralPath $h -Recurse | Where-Object { $_.PSChildName -eq 'InstallPath' } | ForEach-Object { " +
  "$e = $_.GetValue('ExecutablePath'); $d = $_.GetValue(''); " +
  "if ($e) { $e } elseif ($d) { Join-Path $d 'python.exe' } } }"

async function registered($: any): Promise<string[]> {
  const ps = [`${await system32($)}\\WindowsPowerShell\\v1.0\\powershell.exe`, '-NoProfile', '-NonInteractive', '-Command', PS_PEP514]
  const got = await runTool($, ps, { timeoutMs: MKDIR_MS })
  if (got?.exitCode !== 0) return []
  return String(got.stdout).replace(/^﻿/, '').split(/\r?\n/).map(l => l.trim()).filter(l => isLocal(l) && /\.exe$/i.test(l))
}

// The Python install manager's runtimes, newest first: %LOCALAPPDATA%\Python\pythoncore-3.<minor>-64.
// GUESS on the folder name (from its documentation); B5's real-PC list checks it.
async function managed($: any): Promise<string[]> {
  const local = await envOf(() => $.env.get('LOCALAPPDATA'))
  if (!local) return []
  try {
    const listed = await $.fs.list(`${bare(local)}\\Python`)
    const minor = (n: string) => Number(/^pythoncore-3\.(\d+)-64$/i.exec(n)?.[1] ?? -1)
    return listed.filter((e: any) => e.kind === 'dir' && minor(e.name) >= 0)
      .sort((a: any, b: any) => minor(b.name) - minor(a.name)).map((e: any) => `${bare(local)}\\Python\\${e.name}\\python.exe`)
  } catch {
    return []
  }
}

// python on the PATH, without running it (where.exe only lists), by its full System32 path and from
// there, so the session's own folder is not looked in first.
async function onPath($: any): Promise<string[]> {
  const sys32 = await system32($)
  const listed = await runTool($, [`${sys32}\\where.exe`, 'python'], { timeoutMs: 10_000, cwd: sys32 })
  return listed?.exitCode === 0 ? String(listed.stdout).split(/\r?\n/).map(l => l.trim()).filter(Boolean) : []
}

function said(state: SetupAnswer['state'], say: string, facts: Record<string, unknown> = {}): SetupAnswer {
  return { step: null, state, say, facts, action: null }
}

// ------------------------------------------------------------------ the room's own Python (lib/python_pin.json)

// Python's official embeddable package, downloaded into ~/.ai-room/python/<version>-<letters>/ (or under
// AI_ROOM_HOME) with Windows' own tools, each by its full path under %SystemRoot%\System32. Nothing a
// person typed goes into a command. The try's folder is made first, alone (a name with a random
// part, cmd's mkdir started by PowerShell); the one file the panel writes is then its claim
// (written only while absent), and every tool that writes, and the new Python's first run, go on
// only while the folder still holds that claim where it should be; else the try starts again in a
// new folder. The new Python finishes the copy (plugin_setup.py
// private-python: under the install lock, the copy both sides use is chosen, marked and written
// down, python.txt pointed at it; the same step Codex's guide runs). The panel removes nothing:
// no copy and no failed try is taken away here.
type Pin = { version: string; url: string; sha256: string; size: string; max_bytes: number; needs: string[] }
type Fetch = {
  room: string; tag: string; folder: string; zip: string; claim: string; id: string; version: number; python: string
  arg: (path: string) => string; cwd?: string
  verified?: boolean // its download's SHA-256 matched the pin's (tryInto); the stop is lifted later, if at all
}

const PLUGIN_NAME = 'discord-ai-room'
const MARK = '.ai-room-python.json' // written last by plugin_setup.py: the copy is finished and ours
const CLAIM = '.ai-room-fetch' // written first, by the panel, only while absent: this try made the folder
const TRIES = 3 // new folders a download starts again in, when its folder is gone or not its own
const TAG = /^\d+\.\d+\.\d+-[0-9a-z]{6,20}$/
const PYTHON_ORG = 'https://www.python.org/downloads/windows/'
const FETCH_MS = 300_000 // curl gives up after 280 s
const UNPACK_MS = 60_000
const HASH_MS = 30_000
// The try's folder made by cmd's mkdir, which fails on anything by that name: of two made at once
// only one gets 0 (PowerShell's New-Item lets both succeed). PowerShell starts cmd (its full path in
// AI_ROOM_CMD) with ProcessStartInfo.Arguments set to fixed text; the folder comes in the
// environment (AI_ROOM_NEW_DIR), never in a command, so Chinese letters, spaces, &, ! and % stay as
// they are (/v:off: no ! expansion; what %...% expands to is not read again). Missing parent
// folders are made too. Exit 0: this try made it; anything else: another name.
const PS_MKDIR = "$ErrorActionPreference = 'Stop'; $i = New-Object System.Diagnostics.ProcessStartInfo; " +
  `$i.FileName = $env:AI_ROOM_CMD; $i.Arguments = '/d /e:on /v:off /c mkdir "%AI_ROOM_NEW_DIR%"'; ` +
  '$i.UseShellExecute = $false; $i.CreateNoWindow = $true; ' +
  '$p = [System.Diagnostics.Process]::Start($i); $p.WaitForExit(); exit $p.ExitCode'
const MKDIR_MS = 30_000
// A path's long form (an 8.3 short name read as its long one), with no Python: PowerShell's
// Get-Item gives the long full name. Fixed text; the path comes in the environment.
const PS_LONG = "$ErrorActionPreference = 'Stop'; [Console]::OutputEncoding = [Text.Encoding]::UTF8; " +
  '(Get-Item -LiteralPath $env:AI_ROOM_PATH).FullName'
// PowerShell's try, when curl could not: fixed text; the address and the file come in the environment.
const PS_FETCH = "$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'; " +
  '[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; ' +
  'Invoke-WebRequest -UseBasicParsing -Uri $env:AI_ROOM_FETCH_URL -OutFile $env:AI_ROOM_FETCH_OUT'
const FETCH_FAILED: Record<string, string> = {
  net: '連不上 python.org',
  mismatch: '下載的檔案和官方的不一樣，沒有用它',
  hash: '下載的檔案和官方的不一樣，沒有用它',
  unpack: '解壓縮失敗',
  blocked: '這台電腦不讓這個 Python 執行（可能是 AppLocker 或智慧型應用程式控制）',
  modules: '下載的 Python 少了討論室要用的部分，或回答的不是它自己，沒有用它',
  finish: '新下載的 Python 收尾時沒有回答，不知道有沒有裝好',
  unconfirmed: '沒能確認新下載的 Python 裝好了：查不到它的完成記錄、看不出它在磁碟上的實際位置，或它沒有好好回答',
}

// broken: the Python this computer was set up with (python.txt's, the owner's own) is there but did
// not pass now, so it runs nothing here; the download is the way on, and it says what follows it.
function pythonOffer(pin: Pin, gone = false, broken: string | null = null): SetupAnswer {
  const what = gone ? '討論室用的 Python 不見了，訊息不會叫醒對話。按「修好」重新下載：'
    : broken !== null ? `這台原本用的 Python（${broken}）現在不能用，或不能用它跑設定。要下載一份討論室自己的 Python 嗎？` +
      '下載好之後，Claude 和 Codex 兩邊的掛勾都會改用新的這一份。'
    : '討論室在每台電腦都用一份自己的 Python，這台還沒有。要幫你下載嗎？'
  return {
    step: 1, state: 'todo',
    say: `${what}約 ${pin.size}，來自 python.org，` +
      '不用管理員權限，不會動到其他程式（你自己裝的 Python 也不會）；移除外掛時會一起刪掉。',
    facts: { python: null, private: { offer: true, version: pin.version, gone } },
    action: { id: 'get-python', label: gone ? '修好' : `下載 Python（${pin.size}）`, args: [] },
  }
}

// THE MISSING-PYTHON NOTICE (B4): hook.cmd writes state\python-missing.txt when python.txt names a
// Python that is not there (never once the last removal has taken plugins.json). The band says so,
// even after setup is finished, and step 1's offer is 「修好」, only while all of this holds as read
// now: the note is there, plugins.json lists this side, and python.txt's Python is not there (its
// stat says ENOENT; anything that cannot be read now says nothing). Looked at when the session
// starts, whenever no Python is found, at 「重新檢查」 and after a download.
const PYTHON_GONE = '討論室用的 Python 不見了，訊息不會叫醒對話。打開設定面板按「修好」重新下載。'

export async function pythonMissing($: any): Promise<boolean> {
  const room = await roomDir($)
  if (!room) return false
  try {
    await $.fs.read(`${room}\\state\\python-missing.txt`)
    const sides = JSON.parse(String(await $.fs.read(`${room}\\plugins.json`)))?.sides
    if (!sides || typeof sides !== 'object' || !sides.claude) return false
    const line = String(await $.fs.read(`${room}\\python.txt`)).split(/\r?\n/)[0]!.trim()
    if (!line) return false
    const exe = /^python\\/i.test(line) ? `${room}\\${line}` : line
    try {
      await $.fs.stat(exe)
      return false
    } catch (err) {
      return /ENOENT/.test(String(err))
    }
  } catch {
    return false
  }
}

async function lookForGone($: any): Promise<void> {
  const gone = await pythonMissing($)
  await update($, pythonGone, () => gone)
}

// A download that did not work. Only a blocked one (FALLBACK_WHY) points to installing Python
// oneself: one that came but is not the official file, or a copy that failed its check, stops
// here (no other Python is used for it); a retry, on another network, is the way on.
function fetchFailed(pin: Pin, why: string, say?: string, seen?: Search): SetupAnswer {
  const series = pin.version.split('.').slice(0, 2).join('.')
  const head = `下載 Python 沒有成功：${say ?? FETCH_FAILED[why] ?? why}。`
  const more = !seen ? '' : (seen.store ? STORE_PYTHON : '') +
    (seen.refused.length ? `在這個專案資料夾裡的 Python 沒有試：${seen.refused.join('、')}。` : '') +
    (seen.unsure.length ? `看不出實際位置的 Python 沒有試：${seen.unsure.join('、')}。` : '') +
    (seen.unfit.length ? `沒有用的 Python：${seen.unfit.join('、')}${/[。）]$/.test(seen.unfit.join('')) ? '' : '。'}` : '')
  const tail = FALLBACK_WHY.has(why)
    ? '可能是公司網路或電腦的管理設定擋住了，這台也沒找到已經裝好、能用的 Python 3.9 以上。' +
      `你可以按「再試一次」；或按「打開 python.org」自己裝 Python ${series}（64 位元），裝好後按「重新檢查」。` +
      `公司電腦可以把這句話傳給 IT：「請幫我的帳號安裝 Python ${series} 64 位元，` +
      '或允許執行 %USERPROFILE%\\.ai-room\\python 裡的 python.exe。」'
    : STOP_WHY.has(why)
      ? '為了安全，設定停在這裡，也不改用這台別的 Python。檔案可能在網路上被換過：換個網路（例如手機熱點）再按「再試一次」；' +
        '一直這樣，請把這段話給 IT 看。'
      : '按「再試一次」。'
  return {
    step: 1, state: 'stuck', say: head + more + tail,
    facts: { python: null, private: { failed: why, version: pin.version, stop: STOP_WHY.has(why) } },
    action: { id: 'get-python', label: '再試一次', args: [] },
  }
}

// A failed attempt's answer while THE STOP is set: the stop's message, saying how this one ended too.
async function stopOr($: any, pin: Pin, why: string, say?: string): Promise<SetupAnswer> {
  const stop = await read($, fetchStop)
  if (!stop || STOP_WHY.has(why)) return fetchFailed(pin, why, say)
  return fetchFailed(pin, stop, `${say ?? FETCH_FAILED[why] ?? why}；這個對話稍早${FETCH_FAILED[stop] ?? stop}`)
}

// The download could not work here: the owner's own Python is looked for now, and kept for the
// session when one passes; then step 1 as it sees it, saying why. None: the failure as it was.
async function useOwnersPython($: any, pin: Pin, why: string, say?: string): Promise<SetupAnswer> {
  const seen = await ownersPython($, true)
  if (!seen.found) return fetchFailed(pin, why, say, seen)
  const found = seen.found
  await update($, python, () => found)
  const step = await runFound($, found, ['check', '--step', '1', '--side', SIDE], RUN_MS) // just found and checked
  const before = `下載討論室自己的 Python 沒有成功（${say ?? FETCH_FAILED[why] ?? why}），改用這台已經裝好的 ` +
    `Python ${found.version}（${found.path}）。${seen.store ? STORE_PYTHON : ''}`
  return { ...step, say: before + step.say, facts: { ...step.facts, fallback: { why, path: found.path, version: found.version } } }
}

// Each name spelled out at its call: the engine lists the variables a module reads.
async function envOf(get: () => Promise<unknown>): Promise<string> {
  try {
    const value = await get()
    return typeof value === 'string' ? value.trim() : ''
  } catch {
    return ''
  }
}

function bare(path: string): string {
  return path.replace(/[\\/]+$/, '')
}

// The shared folder, as plugin_life.py has it: AI_ROOM_HOME, else ~/.ai-room.
async function roomDir($: any): Promise<string | null> {
  const set = await envOf(() => $.env.get('AI_ROOM_HOME'))
  if (set) return bare(set)
  const home = await envOf(() => $.env.get('USERPROFILE'))
  return home ? `${bare(home)}\\.ai-room` : null
}

async function system32($: any): Promise<string> {
  return `${bare((await envOf(() => $.env.get('SystemRoot'))) || 'C:\\Windows')}\\System32`
}

export async function readPin($: any): Promise<Pin | null> {
  try {
    const pin = JSON.parse(await $.fs.read([bare($.plugin.root), 'lib', 'python_pin.json'].join('\\')))
    const ok = /^\d+\.\d+\.\d+$/.test(pin?.version) && typeof pin.url === 'string' &&
      pin.url.startsWith('https://www.python.org/ftp/python/') && /^[0-9a-f]{64}$/.test(pin.sha256) &&
      typeof pin.size === 'string' && Number.isInteger(pin.max_bytes) && pin.max_bytes > 0 &&
      Array.isArray(pin.needs) && pin.needs.length > 0 &&
      pin.needs.every((n: unknown) => typeof n === 'string' && /^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$/.test(n))
    return ok ? pin : null
  } catch {
    return null
  }
}

// A copy under python/ counts once plugin_setup.py marked it ours, finished, of the pinned version.
async function isFinished($: any, folder: string, tag: string, pin: Pin): Promise<boolean> {
  try {
    const mark = JSON.parse(await $.fs.read(`${folder}\\${MARK}`))
    return mark?.ours === PLUGIN_NAME && mark.tag === tag && tag.startsWith(`${pin.version}-`) &&
      mark.version === pin.version && mark.sha256 === pin.sha256
  } catch {
    return false
  }
}

// THE RULE for paths here, as in plugin_life.py: two paths are never compared as whole texts, and
// no length or index taken from a changed form (lower case, upper case) is used on the original.
// Paths are compared segment by segment (/ and \ and a trailing separator alike), each segment as
// Windows compares names: letter by letter, each letter upper-cased only when that keeps it one
// letter (so Straße is not Strasse, İ is not i, Python.EXE is python.exe). samePlace alone says two
// paths are one place, and below() alone says where a path sits inside a folder, its rest cut
// from the original segments; a path that may be an 8.3 short name (python.txt's line) is first
// read as its long one (longPath). A python.exe is one runtime by its folder and name.
//
// THE PARSER: segments() is the one reading of a path every comparison and every "is it a full
// path / a local one" here goes through: / and \ alike, doubled and trailing separators dropped, the
// \\?\ and \\.\ prefixes taken off (\\?\C:\x is C:\x; \\?\UNC\server\share is the share
// \\server\share, a network place still). A full path's first segment says what it is: the drive
// ("C:", either case) or "\\" (a share); a path from the root alone starts with "\".
function segments(path: string): string[] {
  let p = path.replace(/\//g, '\\')
  if (/^\\\\[?.]\\/.test(p)) p = /^\\\\[?.]\\UNC\\/i.test(p) ? `\\\\${p.slice(8)}` : p.slice(4)
  const rest = (s: string) => s.split(/\\+/).filter(x => x !== '')
  if (/^[A-Za-z]:(\\|$)/.test(p)) return [p.slice(0, 2), ...rest(p.slice(2))]
  if (/^\\\\[^\\]/.test(p)) return ['\\\\', ...rest(p)]
  return p.startsWith('\\') ? ['\\', ...rest(p)] : rest(p)
}

// On a local drive (C:\...), by THE PARSER.
function isLocal(path: string): boolean {
  return /^[A-Za-z]:$/.test(segments(path)[0] ?? '')
}

// A full path: a local drive's or a share's, by THE PARSER.
function isFull(path: string): boolean {
  return isLocal(path) || segments(path)[0] === '\\\\'
}

function sameName(a: string, b: string): boolean {
  if (a.length !== b.length) return false
  for (let i = 0; i < a.length; i++) {
    const [x, y] = [a[i]!, b[i]!]
    const [ux, uy] = [x.toUpperCase(), y.toUpperCase()]
    if ((ux.length === 1 ? ux : x) !== (uy.length === 1 ? uy : y)) return false
  }
  return true
}

function samePlace(a: string, b: string): boolean {
  const [pa, pb] = [segments(a), segments(b)]
  return pa.length === pb.length && pa.every((s, i) => sameName(s, pb[i]!))
}

// What follows `folder` in `path` (no separator in front, its own letters), or null when path is
// not inside it.
function below(path: string, folder: string): string | null {
  const [p, f] = [segments(path), segments(folder)]
  if (p.length <= f.length || !f.every((s, i) => sameName(s, p[i]!))) return null
  return p.slice(f.length).join('\\')
}

// The long form of a path that is there, read by PowerShell's Get-Item (no Python needed); null
// when it cannot be read.
async function longPath($: any, path: string): Promise<string | null> {
  const ps = [`${await system32($)}\\WindowsPowerShell\\v1.0\\powershell.exe`, '-NoProfile', '-NonInteractive', '-Command', PS_LONG]
  const got = await runTool($, ps, { timeoutMs: MKDIR_MS, env: { AI_ROOM_PATH: path } })
  const line = got?.exitCode === 0 ? String(got.stdout).replace(/^\uFEFF/, '').trim().split(/\r?\n/).pop() ?? '' : ''
  return isFull(line) ? line : null
}

// THE PLACE of a copy of the room's own, read from disk (THE GATE's reading: fs.stat's real place)
// before it starts: its folder and its python.exe really are <room>\python\<tag> and
// <room>\python\<tag>\python.exe below where the shared folder really is, so no link on the way
// leads elsewhere; python.exe a file, not empty. Both sides are real places, so a shared folder named
// by its 8.3 short name or with any letters (Chinese, İ, ß) compares as itself (no longPath needed).
// Anything that cannot be read: not in its place, never started.
async function inPlace($: any, room: string, tag: string): Promise<boolean> {
  const folder = `${room}\\python\\${tag}`
  try {
    const [top, dir, exe] = await Promise.all([$.fs.stat(room, { resolve: true }),
      $.fs.stat(folder, { resolve: true }), $.fs.stat(`${folder}\\python.exe`, { resolve: true })])
    if (top.kind !== 'dir' || dir.kind !== 'dir' || exe.kind !== 'file' || !(exe.size > 0)) return false
    if (typeof top.realPath !== 'string' || typeof dir.realPath !== 'string' || typeof exe.realPath !== 'string') return false
    const real = `${bare(top.realPath)}\\python\\${tag}`
    return samePlace(dir.realPath, real) && samePlace(exe.realPath, `${real}\\python.exe`)
  } catch {
    return false
  }
}

// One copy of the room's own, asked itself: finished by its marker, and its python.exe (started only
// in THE PLACE) answers that it is that very python.exe, of the pinned version, with what the programs
// import. Anything else (another version, another program answering) is not taken for it.
async function ownCopy($: any, room: string, tag: string, pin: Pin): Promise<SetupPython | null> {
  const folder = `${room}\\python\\${tag}`
  if (!TAG.test(tag) || !(await isFinished($, folder, tag, pin))) return null
  return answersAsItself($, `${folder}\\python.exe`, pin)
}

// The present check of a copy of the pin: run now, it is that very python.exe, of the pinned
// version, and imports every module of the pin's needs. Nothing recorded stands in for it.
async function answersAsItself($: any, exe: string, pin: Pin): Promise<SetupPython | null> {
  return asItself((await askNow($, exe, pin.needs)).got, exe, pin)
}

function asItself(got: SetupPython | null, exe: string, pin: Pin): SetupPython | null {
  return got && got.version === pin.version && samePlace(got.path, exe) ? { path: exe, version: got.version } : null
}

// Right before each run with it (runSetup, THE ENTRY), the Python
// kept for the session passes again what it passed when it was found, each kind by its own checks.
// The room's own copy (under python/): its marker, the pinned version, its python.exe answering as
// itself with the pin's modules (ownCopy). The owner's: THE GATE (its real place read from disk,
// local, not the Store, not in the project folder) as the same file, then askNow with THE POINTER
// CHECK, answering as that same file. One that fails is forgotten, before anything runs with it:
// the answer is why, in plain words, and the next run looks for Python afresh. null: it passed.
async function recheckPython($: any): Promise<string | null> {
  const known = await read($, python)
  if (!known || (await read($, fetchStop))) return null // under THE STOP findPython does not use it
  const failed = await whyNotNow($, known)
  if (failed === null) return null
  await update($, python, () => null)
  return `這個對話先前選用的 Python（${known.path}）${failed}，沒有用它；已重新找一次 Python。`
}

async function whyNotNow($: any, known: SetupPython): Promise<string | null> {
  const [room, pin] = [await roomDir($), await readPin($)]
  const rest = room ? below(known.path, `${room}\\python`) : null
  if (room && rest !== null) {
    const tag = /^([^\\]+)\\python\.exe$/i.exec(rest)?.[1]
    return pin && tag && (await ownCopy($, room, tag, pin)) ? null : '現在檢查沒有通過'
  }
  const isWindows = (await $.session.info()).platform === 'windows'
  const seen: Search = { found: null, store: false, refused: [], unsure: [], unfit: [] }
  const project = isWindows ? await projectPlaces($) : []
  const real = isWindows ? await gate($, known.path, project, seen) : known.path
  if (!real || !samePlace(real, known.path)) return gateSaid(seen)
  const lib = `${bare($.plugin.root)}${isWindows ? '\\' : '/'}lib`
  const { got } = await askNow($, real, pin?.needs ?? [], lib)
  if (!got || !newEnough(got.version)) return '現在跑不起來，或少了需要的模組'
  if (got.note) return `不能寫進 python.txt（${got.note}）`
  const itself = isWindows ? await gate($, got.path, project, seen) : got.path
  return itself && samePlace(itself, real) ? null : gateSaid(seen, got.path)
}

// Why THE GATE did not pass a kept Python again, in plain words.
function gateSaid(seen: Search, said?: string): string {
  if (seen.store) return '現在是 Microsoft Store 版的位置'
  if (seen.refused.length) return '現在在這個專案資料夾裡'
  if (seen.unsure.length) return '現在看不出實際位置'
  return said ? `回報自己是 ${said}，和先前檢查的不是同一個檔案` : '現在找不到，或已經換到別的位置'
}

// The copy python.txt names first (python\<tag>\python.exe, or its full path), then any other.
async function ownTags($: any, room: string): Promise<string[]> {
  const tags: string[] = []
  try {
    const tag = await tagNamed($, room, String(await $.fs.read(`${room}\\python.txt`)).trim())
    if (tag !== null) tags.push(tag)
  } catch {
    // none yet
  }
  try {
    const listed = await $.fs.list(`${room}\\python`)
    for (const e of listed) if (e.kind === 'dir' && !tags.includes(e.name)) tags.push(e.name)
  } catch {
    // no folder
  }
  return tags.filter(t => TAG.test(t))
}

// The tag of the copy a python.txt line names (python\<tag>\python.exe by THE PARSER, or a full
// path: notedTag), as plugin_life writes it; null: not ours. Which copy to look at first, never which
// copy a finish chose (THE FINISH reads its own CHOICE RECORD).
async function tagNamed($: any, room: string, line: string): Promise<string | null> {
  const parts = segments(line)
  const inside = parts.length === 3 && sameName(parts[0]!, 'python') && sameName(parts[2]!, 'python.exe')
  const tag = inside ? parts[1]! : await notedTag($, room, line)
  return tag !== null && TAG.test(tag) ? tag : null
}

// The tag of the copy a full path in python.txt names: as written, else (an 8.3 short name, as
// plugin_life.py writes a path with other letters) read as its long form first. null: not ours.
async function notedTag($: any, room: string, noted: string): Promise<string | null> {
  const tagOf = (path: string) => {
    const rest = below(path, `${room}\\python`)
    const tag = rest === null ? undefined : /^([^\\]+)\\python\.exe$/i.exec(rest)?.[1]
    return tag && TAG.test(tag) ? tag : null
  }
  if (!isFull(noted)) return null
  const tag = tagOf(noted)
  if (tag || !noted.includes('~')) return tag // an 8.3 short name always has a ~; only then is it asked
  const long = await longPath($, noted)
  return long ? tagOf(long) : null
}

export async function bundledPython($: any): Promise<SetupPython | null> {
  const [pin, room] = [await readPin($), await roomDir($)]
  if (!pin || !room) return null
  for (const tag of await ownTags($, room)) {
    const found = await ownCopy($, room, tag, pin)
    if (found) return found
  }
  return null
}

// Where one try puts its files: a folder of its own, made here. curl and tar get paths below the
// shared folder's parent, from there (plain letters on a usual account, whatever the user name),
// when that folder is there.
async function fetchPlace($: any, sys32: string, room: string, pin: Pin): Promise<Fetch | null> {
  const cut = room.lastIndexOf('\\')
  const top = cut > 0 ? room.slice(0, cut) : ''
  let near = false
  try {
    near = top !== '' && (await $.fs.exists(top))
  } catch {
    near = false
  }
  const arg = (path: string) => (near ? path.slice(top.length + 1) : path)
  for (let n = 0; n < 20; n++) { // a random name; taken (by anyone, another panel too): another
    const id = crypto.randomUUID().replace(/-/g, '').toLowerCase()
    const tag = `${pin.version}-${id.slice(0, 12)}`
    const folder = `${room}\\python\\${tag}`
    const at: Fetch = { room, tag, folder, zip: `${folder}\\python.zip.part`, claim: `${folder}\\${CLAIM}`, id,
      version: 0, python: `${room}\\python`, arg, cwd: near ? top : undefined }
    if (await claim($, sys32, at)) return at
  }
  return null
}

// Makes the try's folder first, alone (cmd's mkdir fails on anything by that name, an empty folder
// another made a moment ago too: then another name), and only then writes the claim,
// only while absent: right after, the folder holds that claim and nothing else.
async function claim($: any, sys32: string, at: Fetch): Promise<boolean> {
  try {
    if (await $.fs.exists(at.folder)) return false
    const ps = [`${sys32}\\WindowsPowerShell\\v1.0\\powershell.exe`, '-NoProfile', '-NonInteractive', '-Command', PS_MKDIR]
    const made = await runTool($, ps, { timeoutMs: MKDIR_MS, env: { AI_ROOM_NEW_DIR: at.folder, AI_ROOM_CMD: `${sys32}\\cmd.exe` } })
    if (made?.exitCode !== 0) return false
    const got = await $.fs.write(at.claim, at.id, { ifVersion: 0 })
    if (!got?.isSet) return false
    at.version = got.version
    const listed = await $.fs.list(at.folder)
    return listed.length === 1 && listed[0].name === CLAIM && (await stillOurs($, at))
  } catch {
    return false
  }
}

// Before each tool that writes there: the folder is still this try's, where it should be on disk
// (no link on the way), its claim the one written, unchanged since.
async function stillOurs($: any, at: Fetch): Promise<boolean> {
  try {
    const [dir, parent, mine] = await Promise.all([$.fs.stat(at.folder, { resolve: true }),
      $.fs.stat(at.python, { resolve: true }), $.fs.stat(at.claim)])
    if (dir.kind !== 'dir' || dir.isLink || !dir.realPath || !parent.realPath) return false
    if (!samePlace(dir.realPath, `${bare(parent.realPath)}\\${at.tag}`)) return false
    if (mine.kind !== 'file' || mine.isLink || mine.version !== at.version) return false
    return String(await $.fs.read(at.claim)).trim() === at.id
  } catch {
    return false
  }
}

// Windows' own tools (curl, tar, certutil, PowerShell, where), each by its full path under System32,
// and nothing else: a Python is started only by THE LAUNCH.
async function runTool($: any, argv: string[], init: Record<string, unknown>): Promise<any | null> {
  try {
    if (below(argv[0] ?? '', await system32($)) === null) return null
    return await $.process.run(argv, init)
  } catch {
    return null
  }
}

// 'ok', 'net' (neither could fetch it) or 'lost' (the folder was gone or not this try's before a
// tool ran: nothing was written there). Neither tool makes a folder: they write into the try's own.
async function download($: any, sys32: string, pin: Pin, at: Fetch): Promise<'ok' | 'net' | 'lost'> {
  // -q first: the owner's own curl settings (.curlrc, _curlrc: a proxy, an output place, no certificate
  // check) are not read. --retry-max-time: the retries end inside FETCH_MS, as in the Codex panel.
  const curl = [`${sys32}\\curl.exe`, '-q', '--fail', '--location', '--proto', '=https', '--proto-redir', '=https',
    '--tlsv1.2', '--ssl-revoke-best-effort', '--retry', '3', '--retry-delay', '2', '--retry-max-time', '270',
    '--connect-timeout', '20',
    '--max-time', '280', '--max-filesize', String(pin.max_bytes), '--silent', '--show-error',
    '--output', at.arg(at.zip), pin.url]
  if (!(await stillOurs($, at))) return 'lost'
  if ((await runTool($, curl, { cwd: at.cwd, timeoutMs: FETCH_MS }))?.exitCode === 0) return 'ok'
  const ps = [`${sys32}\\WindowsPowerShell\\v1.0\\powershell.exe`, '-NoProfile', '-NonInteractive', '-Command', PS_FETCH]
  const env = { AI_ROOM_FETCH_URL: pin.url, AI_ROOM_FETCH_OUT: at.arg(at.zip) }
  if (!(await stillOurs($, at))) return 'lost'
  return (await runTool($, ps, { cwd: at.cwd, timeoutMs: FETCH_MS, env }))?.exitCode === 0 ? 'ok' : 'net'
}

// A folder of its own, the download in it, checked and unpacked there: a why of FETCH_FAILED, or
// the try. When its folder was gone or not its own before a step, it starts again in a new folder.
// verified: this try's SHA-256 matched and its folder was still its own at the last check made.
type Ended = { got: Fetch | string; verified: boolean }
const LOST: Ended = { got: 'lost', verified: false }

async function fetchInto($: any, sys32: string, room: string, pin: Pin): Promise<Ended> {
  for (let n = 0; n < TRIES; n++) {
    const at = await fetchPlace($, sys32, room, pin)
    if (!at) return { got: 'place', verified: false }
    const got = await tryInto($, sys32, pin, at)
    if (typeof got !== 'string') return { got, verified: at.verified === true } // its folder checked last in tryInto
    // Any failure counts only while the folder is still this try's: one that went away (or was
    // swapped) while a tool ran is a lost try, started again in a new folder, never reported.
    if (got === 'lost' || !(await stillOurs($, at))) continue
    return { got, verified: at.verified === true }
  }
  return LOST
}

// One try in its own folder: the try when its Python answers as itself, else a why ('lost' when the
// folder was gone or not its own before a step).
async function tryInto($: any, sys32: string, pin: Pin, at: Fetch): Promise<Fetch | string> {
  const got = await download($, sys32, pin, at)
  if (got !== 'ok') return got
  // A failed try's folder stays: with no Python here, nothing can write it down under the install
  // lock, and python/ loses nothing that is not written down (plugin_life.py, THE RULE for python/).
  if (!(await matchesPin($, sys32, pin, at))) return 'mismatch'
  at.verified = true // only noted: THE STOP is lifted by getPrivatePython, after this try's last check
  if (!(await stillOurs($, at))) return 'lost'
  const tar = [`${sys32}\\tar.exe`, '-xf', at.arg(at.zip), '-C', at.arg(at.folder)]
  if ((await runTool($, tar, { cwd: at.cwd, timeoutMs: UNPACK_MS }))?.exitCode !== 0) return 'unpack'
  // Unpacked: the folder is asked again before its Python is (a folder moved away is a lost try,
  // never "blocked"), and again after, before the answer counts.
  if (!(await stillOurs($, at))) return 'lost'
  const exe = `${at.folder}\\python.exe`
  const full = await askNow($, exe, pin.needs) // started only in THE PLACE (THE LAUNCH)
  if (!(await stillOurs($, at))) return 'lost'
  if (asItself(full.got, exe, pin)) return at
  // It did not answer as itself. Why comes from THE LAUNCH's outcome as it came back at the start,
  // and from nothing looked at later: never started (its place not confirmed then) is unconfirmed,
  // whatever a later look at its place would say; blocked (another Python may then be used) only
  // when the system clearly refused to start it. It ran: asked again with no modules, an answer is
  // 'modules'; no answer (a nonzero exit, broken output) is unconfirmed, as a timeout or an unknown
  // error is.
  if (full.launched === 'unconfirmed') return 'unconfirmed'
  if (full.launched === 'refused') return 'blocked'
  return (await askNow($, exe, [])).got ? 'modules' : 'unconfirmed'
}

// certutil's SHA-256 line: 64 hex digits (older Windows puts spaces between the bytes); the other
// lines are in the computer's own language.
export function certutilHash(stdout: string): string | null {
  for (const line of stdout.split(/\r?\n/)) {
    const hex = line.replace(/\s+/g, '').toLowerCase()
    if (/^[0-9a-f]{64}$/.test(hex)) return hex
  }
  return null
}

async function matchesPin($: any, sys32: string, pin: Pin, at: Fetch): Promise<boolean> {
  try {
    const { size } = await $.fs.stat(at.zip)
    if (!(size > 0 && size <= pin.max_bytes)) return false
  } catch {
    return false
  }
  const got = await runTool($, [`${sys32}\\certutil.exe`, '-hashfile', at.arg(at.zip), 'SHA256'], { cwd: at.cwd, timeoutMs: HASH_MS })
  return got?.exitCode === 0 && certutilHash(String(got.stdout)) === pin.sha256
}

// 「下載 Python」: download, check, unpack, try it, then the new Python finishes its own copy.
export async function getPrivatePython($: any): Promise<SetupAnswer> {
  const [pin, room, sys32] = [await readPin($), await roomDir($), await system32($)]
  if (!pin || !room) return said('stuck', NO_PYTHON, { python: null })
  let ended = LOST
  for (let n = 0; n < TRIES && ended.got === 'lost'; n++) {
    ended = await fetchInto($, sys32, room, pin)
    if (typeof ended.got !== 'string' && !(await stillOurs($, ended.got))) ended = LOST // just before the finish: a new try
  }
  // THE STOP is not lifted here: only this attempt's confirmed finish, below, lifts it.
  const at = ended.got
  // One exception, kept from before: a verified download in a folder still its own that could not be
  // unpacked, or whose start the system clearly refused (FALLBACK_WHY), lifts it; the owner's Python
  // may then be used. A start that was not tried, or that failed for any other reason, never does.
  if (typeof at === 'string' && ended.verified && FALLBACK_WHY.has(at)) await update($, fetchStop, () => null)
  if (typeof at === 'string') await attemptEnded($, at)
  if (at === 'place') return stopOr($, pin, 'place', '共用資料夾的 python 資料夾裡沒辦法建這次下載自己的資料夾')
  if (at === 'lost') return stopOr($, pin, 'lost', '這次下載的資料夾一再不見或被換掉')
  if (typeof at === 'string') return (await fallbackAllowed($)) ? useOwnersPython($, pin, at) : stopOr($, pin, at)
  const exe = `${at.folder}\\python.exe`
  // The first run of a copy just verified and found in THE PLACE (tryInto); THE LAUNCH reads its place again.
  const got = await runWith($, { path: exe, version: pin.version }, ['private-python', '--tag', at.tag, '--side', SIDE], RUN_MS)
  const end = await finishOf($, room, at, got)
  if (end.is === 'lost') return lostFinish($, pin, room, at, got) // never finished twice
  if (end.is === 'refused') {
    await attemptEnded($, end.why)
    return stopOr($, pin, end.why, got.say.replace(/按「再試一次」。$/, '').replace(/[。，]+$/, ''))
  }
  // The finish confirmed: the copy it names as used, by its finish record and its python.exe, in
  // THE PLACE, answering as itself. Only then does THE STOP lift, and the copy is kept for the
  // session. Anything short of that: unconfirmed, the stop as it was, no fallback.
  const own = end.is === 'finished' ? await ownCopy($, room, end.used, pin) : null
  if (!own) {
    await attemptEnded($, 'unconfirmed')
    return stopOr($, pin, 'unconfirmed')
  }
  if (ended.verified) await update($, fetchStop, () => null)
  await attemptEnded($, null)
  await update($, python, () => own)
  return got // note_busy: its 「開始設定」 switches python.txt once it is free
}

// private-python's answer lost: this attempt ended lost, THE STOP stays as it was, nothing is run
// again, and no owner's Python is looked for. Only the read-only status may run, with a copy of
// ours whose finish record and real path confirm it now: this try's, else an older finished one.
async function lostFinish($: any, pin: Pin, room: string, at: Fetch, lost: SetupAnswer): Promise<SetupAnswer> {
  await attemptEnded($, 'lost')
  await update($, python, () => null)
  const own = (await ownCopy($, room, at.tag, pin)) ?? (await bundledPython($))
  const status = own ? await runWith($, own, ['status', '--session', await $.session.id()], RUN_MS) : null
  if (!status || status.facts.lost === true) return stopOr($, pin, 'lost', FETCH_FAILED.finish)
  return { ...status, state: 'stuck', say: `${lost.say.trim()} ${LOST_ACTION}${status.say}`,
    facts: { ...status.facts, stay: true, lost_action: ['private-python'] } }
}

// THE FINISH: what private-python's answer (read by THE READER) says of this try, nothing filled in.
// lost: no answer. refused: not finished, why in its own word (never a download's own why, which
// would let another Python be used). finished: the copy this download's finish chose, as its own
// CHOICE RECORD says (choiceOf: written under the install lock, bound to this try), and the answer
// agrees with that record: its tag is this try's, its used is the record's copy, and its why fits
// it (adopted: this try's own; other_copy: another; note_busy: either, finished and only
// python.txt's switch left). python.txt and the pending switch (python-switch.json) are for the
// hint only, never for this: they may name another copy by now, and a first setup has no python.txt.
// Anything else (no record, one that is not this try's, an answer that does not agree): unconfirmed.
// The copy's finish marker and place are checked after (ownCopy).
type Finish = { is: 'lost' } | { is: 'refused'; why: string } | { is: 'finished'; used: string } | { is: 'unconfirmed' }

async function finishOf($: any, room: string, at: Fetch, got: SetupAnswer): Promise<Finish> {
  if (got.facts.lost === true) return { is: 'lost' }
  const done = got.facts.private as Record<string, unknown> | undefined
  if (done === undefined || typeof done.ok !== 'boolean' || typeof done.why !== 'string') return { is: 'unconfirmed' }
  const busy = done.ok === false && done.why === 'note_busy' // finished and written down; only python.txt's switch is left
  if (!done.ok && !busy) return FALLBACK_WHY.has(done.why) ? { is: 'unconfirmed' } : { is: 'refused', why: done.why }
  const chose = await choiceOf($, room, at)
  if (chose === null || done.tag !== at.tag || done.used !== chose) return { is: 'unconfirmed' }
  const fits = busy || (done.why === 'adopted' ? chose === at.tag : done.why === 'other_copy' && chose !== at.tag)
  return fits ? { is: 'finished', used: chose } : { is: 'unconfirmed' }
}

// THE CHOICE RECORD of this try (plugin_life.note_choice, state\python-finish-<tag>.json), read from
// disk: the copy it names, when it is ours (PLUGIN_NAME), its tag this try's and its claim this
// try's claim id (the one the panel wrote first in the try's folder); else null (not there,
// unreadable, broken, another round's).
async function choiceOf($: any, room: string, at: Fetch): Promise<string | null> {
  try {
    const record: unknown = JSON.parse(await $.fs.read(`${room}\\state\\python-finish-${at.tag}.json`))
    if (!isObject(record) || record.ours !== PLUGIN_NAME || record.tag !== at.tag || record.claim !== at.id) return null
    return typeof record.used === 'string' && TAG.test(record.used) ? record.used : null
  } catch {
    return null
  }
}

// THE READER: the one reading of plugin_setup.py's answers (runWith), one shape check. One JSON
// object of the contract's shape (SetupAnswer), its facts an object, and every fact that decides
// the stop, the copy kept or the fallback of its type when present: lost (true/false); private (an
// object) with ok (true/false), why and tag (text), used (text or null) and pending (an object).
// Anything else is no answer (null): the run is lost. Nothing fills a missing one in afterwards.
const STATES = ['done', 'todo', 'waiting', 'stuck', 'blocked']
const PRIVATE_FACTS: Record<string, (v: unknown) => boolean> = {
  ok: v => typeof v === 'boolean', why: v => typeof v === 'string', tag: v => typeof v === 'string',
  used: v => v === null || typeof v === 'string', pending: v => isObject(v),
}

function isObject(v: unknown): v is Record<string, unknown> {
  return v !== null && typeof v === 'object' && !Array.isArray(v)
}

function readAnswer(line: string): SetupAnswer | null {
  let got: unknown
  try {
    got = JSON.parse(line)
  } catch {
    return null
  }
  if (!isObject(got) || typeof got.say !== 'string' || !STATES.includes(got.state as string) || !isObject(got.facts)) return null
  if (!(got.action === null || (isObject(got.action) && Array.isArray(got.action.args)))) return null
  const f = got.facts
  if ('lost' in f && typeof f.lost !== 'boolean') return null
  if ('private' in f) {
    const done = f.private
    if (!isObject(done) || Object.entries(PRIVATE_FACTS).some(([k, fits]) => k in done && !fits(done[k]))) return null
  }
  return got as SetupAnswer
}

function setupScript(root: string): string {
  const bare = root.replace(/[\\/]+$/, '')
  const sep = bare.includes('\\') ? '\\' : '/'
  return [bare, 'lib', 'plugin_setup.py'].join(sep)
}

// Runs this plugin's own plugin_setup.py with `args` and reads its one JSON answer. When no answer
// came (the run failed, or it printed no answer: its exit code alone says nothing, a stuck answer
// ends with 1), the Python kept for the session is not trusted any more: it is dropped and found
// afresh, and only the read-only `status` is asked again with it. A step that does something (the
// room made, the send test, the shortcut, the copy finished) is never run again for a lost answer:
// setup saved its intent or result (plugin_setup.py writes the intent first), and status, then the
// owner's next press, go on from there with only the part not done yet.
//
// THE ENTRY: every run of plugin_setup.py with the Python kept for the session goes through here
// (status, each step, 「開始設定」, the removal look and its confirm, the out-check), and that Python
// is checked here, right before it runs (recheckPython). One that fails is dropped and nothing runs
// with it: status, with a Python found afresh, says why and stays. The only runs that skip it use a
// Python checked a moment before: useOwnersPython's (just found), afterLost's (found afresh after
// the kept one was dropped) and getPrivatePython's (a copy just verified, and its lost answer's
// status with a copy confirmed then). Every one of them, these too, starts through THE LAUNCH.
export async function runSetup($: any, args: readonly string[], timeoutMs = RUN_MS): Promise<SetupAnswer> {
  const why = await recheckPython($)
  const py = await findPython($)
  if (!py) return withWhy(why, await noPython($))
  if (why === null) return runFound($, py, args, timeoutMs)
  return withWhy(why, await runFound($, py, ['status', '--session', await $.session.id()], RUN_MS))
}

function withWhy(why: string | null, got: SetupAnswer): SetupAnswer {
  return why === null ? got : { ...got, state: 'stuck', say: `${why}${got.say}`, facts: { ...got.facts, stay: true } }
}

// Runs a Python checked just now; a lost answer goes to afterLost.
async function runFound($: any, py: SetupPython, args: readonly string[], timeoutMs: number): Promise<SetupAnswer> {
  const got = await runWith($, py, args, timeoutMs)
  return got.facts.lost === true ? afterLost($, args, got) : got
}

async function noPython($: any): Promise<SetupAnswer> {
  const pin = (await canFetch($)) ? await readPin($) : null
  const stop = await read($, fetchStop)
  if (pin && stop) return fetchFailed(pin, stop) // THE STOP holds for every entry, 「重新檢查」 too
  const gone = await pythonMissing($)
  await update($, pythonGone, () => gone)
  return pin ? pythonOffer(pin, gone, gone ? null : await notedOwn($)) : said('stuck', NO_PYTHON, { python: null })
}

const LOST_ACTION = '這一步可能已經做完了，所以沒有再跑一次；下面是重新查到的現況：'

// The kept Python dropped, the one findPython finds afresh is checked by that finding (THE GATE and
// the probe, or ownCopy): it answers one read-only status; the original run is never sent again.
async function afterLost($: any, args: readonly string[], lost: SetupAnswer): Promise<SetupAnswer> {
  await update($, python, () => null)
  const py = await findPython($)
  if (!py) return noPython($)
  const status = await runWith($, py, ['status', '--session', await $.session.id()], RUN_MS)
  if (status.facts.lost === true) return lost
  if (args[0] === 'status') return status
  // Shown as stuck, a result to read (stay): the walk does not go on from it by itself; its button
  // (status's) goes on with only what is not done yet.
  return { ...status, state: 'stuck', say: `${lost.say.trim()} ${LOST_ACTION}${status.say}`,
    facts: { ...status.facts, stay: true, lost_action: args.slice(0, 2) } }
}

// Asks one Python (THE LAUNCH, its disk check first) and reads its answer (THE READER); a Python not
// started, or an answer that is not one, is marked lost (facts.lost).
async function runWith($: any, py: SetupPython, args: readonly string[], timeoutMs: number): Promise<SetupAnswer> {
  const ran = await launch($, py.path, ['-I', '-B', setupScript($.plugin.root), ...args], { cwd: $.plugin.root, timeoutMs })
  if (ran.is === 'unconfirmed') return said('stuck', `沒有啟動 ${py.path}：啟動前看不出它在磁碟上的實際位置。`, { lost: true })
  if (ran.is !== 'started') return said('stuck', `設定程式沒有跑完：${ran.why.slice(0, 300)}`, { lost: true })
  const lines = String(ran.ran.stdout).trim().split(/\r?\n/)
  const got = readAnswer(lines[lines.length - 1] ?? '')
  if (got !== null) return got
  return said('stuck', `設定程式沒有好好回答（結束碼 ${ran.ran.exitCode}）。${String(ran.ran.stderr).trim().slice(-300)}`,
    { exitCode: ran.ran.exitCode, lost: true })
}

// ------------------------------------------------------------------ where setup stands

function checksOf(status: SetupAnswer): string[][] {
  const checks = status.facts.checks
  return Array.isArray(checks) ? checks.filter(c => Array.isArray(c) && c.every(a => typeof a === 'string')) : []
}

async function keepStatus($: any, status: SetupAnswer): Promise<void> {
  if (status.facts.finished === true || status.facts.finished === false) {
    await update($, finished, (): SetupFinished => (status.facts.finished ? 'yes' : 'no'))
  }
  const files = status.facts.token_files
  if (Array.isArray(files)) await update($, tokenFiles, () => files.filter(f => typeof f === 'string'))
  const way = status.facts.flow
  if (way === 'first' || way === 'second') await update($, flow, (): SetupFlow => way)
  const at = status.facts.step
  if (typeof at === 'number' || at === null) await update($, standing, () => at)
}

// ------------------------------------------------------------------ this computer runs the manager

// The commands whose answer depends on it: Manage Roles in the invite, the manager in config.json
// and at start. They get --with-manager exactly when the manager runs here.
const MANAGER_COMMANDS = [['check', '--step', '5'], ['check', '--flow', 'second'], ['invite-url'],
  ['do', 'confirm-owner'], ['do', 'start']]

export function withManager(args: readonly string[], on: boolean): string[] {
  const bare = args.filter(a => a !== '--with-manager')
  if (!MANAGER_COMMANDS.some(c => c.every((word, i) => bare[i] === word))) return [...args]
  return on ? [...bare, '--with-manager'] : bare
}

// What setup's answers say when the owner has not chosen: step 8's default (as last started, else
// config.json), or step 5's (config.json, or asked for).
function managerSaid(shown: SetupAnswer | null): boolean {
  const f = shown?.facts ?? {}
  return typeof f.manager_default === 'boolean' ? f.manager_default : f.manager === true
}

async function runsManager($: any): Promise<boolean> {
  const chosen = await read($, manager)
  return chosen ?? managerSaid(await read($, answer))
}

// Every step command goes through here, so the manager choice reaches each one that needs it. The
// kept Python is checked in runSetup (THE ENTRY), as for every run.
async function runStep($: any, args: readonly string[], timeoutMs = RUN_MS): Promise<SetupAnswer> {
  return runSetup($, withManager(args, await runsManager($)), timeoutMs)
}

async function askStatus($: any): Promise<SetupAnswer> {
  const status = await runSetup($, ['status', '--session', await $.session.id()])
  await keepStatus($, status)
  return status
}

// One run at a time: a press while a step runs is ignored.
async function whileBusy($: any, work: () => Promise<SetupAnswer | null>): Promise<void> {
  if (await read($, isBusy)) return
  await update($, isBusy, () => true)
  let shown: SetupAnswer | null
  try {
    shown = await work()
  } catch (err) {
    shown = said('stuck', `面板出錯了：${String(err).slice(0, 300)}`)
  }
  if (shown) await update($, answer, () => shown)
  await update($, isBusy, () => false)
  await syncPolling($)
}

// Status, then each step's check from where setup stands, until one is not done.
async function walk($: any): Promise<SetupAnswer> {
  const status = await askStatus($)
  if (status.state === 'stuck' || status.facts.finished === true || asksOf(status) || offersPython(status)) return status
  let shown = status
  for (const args of checksOf(status)) {
    shown = await runStep($, args)
    if (shown.state !== 'done') return shown
  }
  return (await askStatus($)).facts.finished === true ? status : shown
}

export function refresh($: any): Promise<void> {
  return whileBusy($, () => walk($))
}

// 「重新檢查」: everything is looked at again, the Python too: the one kept for the session is
// dropped and found afresh (it may have lost a file since).
export async function recheck($: any): Promise<void> {
  if (await read($, isBusy)) return
  await update($, python, () => null)
  await lookForGone($)
  return refresh($)
}

// Runs one step command; when its step is done, walks on to the next one (not past an answer that
// is only a result to read, `stay`: what 「從 config.json 拿掉」 did).
async function runThenWalk($: any, args: readonly string[], timeoutMs = RUN_MS): Promise<void> {
  let isDone = false
  await whileBusy($, async () => {
    const got = await runStep($, args, timeoutMs)
    isDone = got.state === 'done' && got.facts.stay !== true
    return got
  })
  if (isDone) await refresh($)
}

// A relay_bots id of a side whose plugin left its app: status asks the owner about it before any
// step (plugin_setup.py ask_answer).
function asksOf(status: SetupAnswer): boolean {
  const asks = status.facts.relay_ask
  return Array.isArray(asks) && asks.length > 0
}

// An answer's second button (「留著」 beside 「從 config.json 拿掉」), when it has one.
function alsoOf(shown: SetupAnswer | null): SetupAction | null {
  const also: any = shown?.facts.also
  return also && typeof also.id === 'string' && typeof also.label === 'string' && Array.isArray(also.args) &&
    also.args.every((a: unknown) => typeof a === 'string') ? also : null
}

async function pressAction($: any, id: string): Promise<void> {
  const shown = await read($, answer)
  const action: SetupAction | null | undefined = [shown?.action, alsoOf(shown)].find(a => a && a.id === id)
  if (!action) return
  if (id === 'join-room') return join($, shown as SetupAnswer, action)
  if (id === 'get-python') return fetchPython($) // do begin's kept Python is asked again in runStep
  if (id === 'switch-go') return switchPython($)
  if (id === 'switch-cancel') return refresh($)
  // THE SWITCH of Python (do repoint): both sides, one after the other, each waited for to end and to come up again
  await runThenWalk($, action.args, id === 'repoint' ? HELPER_MS : RUN_MS)
}

// The answer is the panel's own offer of the room's Python (there is none to run setup with).
function offersPython(shown: SetupAnswer | null): boolean {
  return shown?.action?.id === 'get-python'
}

// 「下載 Python」 / 「再試一次」: minutes at most; then where setup stands, as the new Python sees it.
async function fetchPython($: any): Promise<void> {
  await update($, fetching, () => true)
  try {
    await whileBusy($, async () => {
      await update($, python, () => null)
      const got = await getPrivatePython($)
      if (got.facts.private && (got.facts.private as any).ok === true) await askStatus($)
      await lookForGone($) // 修好: the band goes once python.txt names a Python that is there
      return got
    })
  } finally {
    await update($, fetching, () => false)
  }
}

// THE SWITCH's button (build 93), as the Codex panel has it. Once setup is finished and python.txt
// names the owner's own Python (status's python_own), the finished card says so and offers
// 「改用討論室自己的 Python」. It asks first (askSwitch: what it will do, 「確定」 and 「取消」; nothing
// runs for the asking), then (switchPython):
//   1. a finished copy of the room's own already here (bundledPython: its marker, answering as
//      itself) is handed to private-python as it is; with none, one is downloaded and finished like
//      any (getPrivatePython). private-python, under the install lock, chooses the copy both sides
//      use and points python.txt at it.
//   2. python.txt is read back (notedCopy): only when its line names a finished copy of the room's
//      own that answers as itself now are the other places moved. Held open (note_busy), not
//      switched, the download failed, an answer lost: nothing else is touched, and it says so.
//   3. `do repoint` moves both sides' shortcuts, the task and the running programs (THE SWITCH in
//      plugin_setup.py); its answer, every place by itself, stays on the card.
const SWITCH_LABEL = '改用討論室自己的 Python'
const SWITCH_UNTOUCHED = '開機捷徑、排程和收件程式都沒有動'
const ownNote = (path: string) => `討論室現在用的是這台原本的 Python（${path}）。那一份被更新、搬走或移除時，掛勾和收件程式會跟著不能用。` +
  `按「${SWITCH_LABEL}」，掛勾、開機捷徑、排程和兩邊的收件程式會一起換過去；你原本的 Python 不會被動到。`
const switchLines = (pin: Pin, room: string) => [
  `這台已經有下載好、檢查過的討論室 Python 就直接用；沒有才從 python.org 下載 Python ${pin.version}（約 ${pin.size}），放進 ${room}\\python`,
  '不用管理員權限，不動你自己裝的 Python',
  '掛勾改用這一份（只改 python.txt 這一個檔；Claude 和 Codex 兩邊的掛勾都讀它）',
  '設定自己放的開機捷徑和自動重新啟動的排程，改指到這一份；你改過、關掉或刪掉的不會動，也不會新建',
  '正在跑、還在用原本那一份 Python 的收件程式會重新啟動一次（Claude 和 Codex 兩邊，一邊起來了才換下一邊），每一邊中間大約十幾秒收不到訊息',
  '哪一處沒換成會逐項列出來，可以再按一次',
]
const SWITCH_BUSY = `討論室自己的 Python 已經準備好了，但 python.txt 正在被使用，掛勾還沒換過去；${SWITCH_UNTOUCHED}。等一下再按一次「${SWITCH_LABEL}」。`
const SWITCH_UNREAD = `討論室自己的 Python 準備好了，但讀回 python.txt，掛勾還不是用它；${SWITCH_UNTOUCHED}。再按一次「${SWITCH_LABEL}」。` +
  '還是一樣的話，可能是另一邊的外掛版本太舊、讀不懂新的寫法：先把那一邊更新，再按。'
const SWITCH_LOST = `討論室自己的 Python 收尾時沒有回答，或沒能確認它裝好了：不知道掛勾換過去了沒有，所以沒有再跑一次；${SWITCH_UNTOUCHED}。按「重新檢查」看現況：` +
  '掛勾已經換了的話，卡上會列出還沒跟著換的地方和「把這幾處也換過去」。'

// The owner's own Python the finished setup runs on, as status says it (python_own.path); else null.
function ownOf(shown: SetupAnswer | null): string | null {
  const own = shown?.facts.python_own
  return isObject(own) && typeof own.path === 'string' && own.path ? own.path.slice(0, 300) : null
}

// One of the switch's own answers: the card keeps the finished setup's look around it.
function switchSaid(state: SetupAnswer['state'], say: string, action: SetupAction | null = null, more: Record<string, unknown> = {}): SetupAnswer {
  return { step: null, state, say, facts: { ...more, stay: true, switch: true }, action }
}

const SWITCH_AGAIN: SetupAction = { id: 'switch-go', label: '再試一次', args: [] }

async function askSwitch($: any): Promise<void> {
  await whileBusy($, async () => {
    const [pin, room] = [await readPin($), await roomDir($)]
    if (!pin || !room || ownOf(await read($, answer)) === null) return null // nothing to offer: the card as it was
    return switchSaid('todo', `按「確定」會做這些事：${switchLines(pin, room).map((l, i) => `（${i + 1}）${l}`).join('；')}。`,
      { id: 'switch-go', label: '確定', args: [] }, { also: { id: 'switch-cancel', label: '取消', args: [] } })
  })
}

// python.txt's line names a finished copy of the room's own that answers as itself now.
async function notedCopy($: any, room: string, pin: Pin): Promise<boolean> {
  let line = ''
  try {
    line = String(await $.fs.read(`${room}\\python.txt`)).split(/\r?\n/)[0]!.trim()
  } catch {
    return false
  }
  const tag = await tagNamed($, room, line)
  return tag !== null && (await ownCopy($, room, tag, pin)) !== null
}

// Why the room's own Python was not put in place, in the download's or the finish's own words.
function switchWhy(got: SetupAnswer): string {
  const [done, fell]: any[] = [got.facts.private, got.facts.fallback]
  const why = isObject(fell) && typeof fell.why === 'string' ? fell.why : isObject(done) && typeof done.failed === 'string' ? done.failed : null
  const stop = why !== null && STOP_WHY.has(why) ? '；檔案可能在網路上被換過，換個網路（例如手機熱點）再試' : ''
  const head = /^下載 Python 沒有成功：([^。]+)。/.exec(got.say) // fetchFailed's own first sentence: this attempt's words
  if (head) return head[1]! + stop
  if (why !== null && FETCH_FAILED[why]) return FETCH_FAILED[why] + stop
  return got.say.trim().replace(/按「再試一次」。$/, '').replace(/[。，]+$/, '')
}

// The finish may have switched python.txt and its answer did not say so for certain: lost (no
// answer, here or in getPrivatePython's lostFinish) or one short of a confirmed finish.
function switchUnsure(got: SetupAnswer): boolean {
  const done = got.facts.private
  return got.facts.lost === true || Array.isArray(got.facts.lost_action) ||
    (isObject(done) && done.failed === 'unconfirmed') || got.say.includes(FETCH_FAILED.finish!)
}

async function switchPython($: any): Promise<void> {
  await update($, fetching, () => true)
  try {
    await whileBusy($, async () => {
      const [pin, room] = [await readPin($), await roomDir($)]
      if (!pin || !room) return switchSaid('stuck', `沒有換成討論室自己的 Python：${NO_PYTHON}`)
      const have = await bundledPython($)
      const tag = have ? /^([^\\]+)\\python\.exe$/i.exec(below(have.path, `${room}\\python`) ?? '')?.[1] : undefined
      const got = have && tag ? await runWith($, have, ['private-python', '--tag', tag, '--side', SIDE], RUN_MS) : await getPrivatePython($)
      await lookForGone($)
      const done = isObject(got.facts.private) ? got.facts.private : null
      if (done?.why === 'note_busy') return switchSaid('waiting', SWITCH_BUSY, SWITCH_AGAIN)
      // An answer that was lost may have switched python.txt before it went: nothing is said of the
      // hooks, nothing is run again, and 「重新檢查」 shows what is true now (status lists what is left).
      if (switchUnsure(got)) return switchSaid('stuck', SWITCH_LOST)
      if (done?.ok !== true) {
        // python.txt read back: still the owner's own, so the hooks did not move either
        const rest = (await notedOwn($)) !== null ? `掛勾、${SWITCH_UNTOUCHED}` : `${SWITCH_UNTOUCHED}；掛勾現在用哪一份，按「重新檢查」看`
        return switchSaid('stuck', `沒有換成討論室自己的 Python：${switchWhy(got)}。${rest}。`, SWITCH_AGAIN)
      }
      if (!(await notedCopy($, room, pin))) return switchSaid('stuck', SWITCH_UNREAD, SWITCH_AGAIN)
      await update($, python, () => null) // found afresh: the copy python.txt names now
      await update($, fetching, () => false) // the download is over: what follows is setup's own step
      const moved = await runStep($, ['do', 'repoint', '--side', SIDE], HELPER_MS) // a result to read: it stays on the card
      return { ...moved, say: `掛勾已經改用討論室自己的 Python。${moved.say}`, facts: { ...moved.facts, switch: true } }
    })
  } finally {
    await update($, fetching, () => false)
  }
}

// 「登記這個對話」: the one place the panel speaks to the model. It sends 「加入 Discord」 into this
// chat as the owner's own words (the plugin's skill then registers the conversation), and step 7
// is watched until the roster shows it.
async function join($: any, shown: SetupAnswer, action: SetupAction): Promise<void> {
  if (await read($, isBusy)) return
  try {
    await $.prompt.submit({ text: JOIN_PROMPT, asUser: true })
  } catch {
    await whileBusy($, async () => ({ ...shown, state: 'stuck', say: JOIN_FAILED }))
    return
  }
  const now = await $.clock.now()
  await update($, joinSent, () => now)
  await runThenWalk($, action.args)
}

// ------------------------------------------------------------------ the two link fields

// The link forms plugin_setup.py's parse_guild_link reads, the same way (tests/test_setup.py feeds
// both the same samples). Only the form is checked here; the program checks the IDs again.
const DISCORD_HOST = '(?:https?://)?(?:(?:www|ptb|canary)\\.)?discord(?:app)?\\.com'
const CHANNEL_LINK = new RegExp(`^${DISCORD_HOST}/channels/([^/?#\\s]+)(?:/([^/?#\\s]+))?(?:/([^/?#\\s]+))?/?(?:[?#]\\S*)?$`, 'i')
const INVITE_LINK = new RegExp(`^(?:https?://)?(?:(?:www\\.)?discord\\.gg/|${DISCORD_HOST}/invite/)\\S+$`, 'i')
const DISCORD_ID = /^[0-9]{17,20}$/

// What a server link that cannot be used gets: plugin_setup.py's GUILD_PROBLEMS, word for word (a test
// compares them). Never the pasted text.
const LINK_PROBLEMS: { [problem: string]: string; junk: string } = {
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

type ReadLink = { guild: string | null; channel: string | null; problem: string | null; bare: boolean }

// (server, channel, problem) from what was pasted, as parse_guild_link reads it; bare: it was an ID alone.
export function parseLink(pasted: string): ReadLink {
  const text = pasted.trim().replace(/^[<>"']+|[<>"']+$/g, '').trim()
  const no = (problem: string): ReadLink => ({ guild: null, channel: null, problem, bare: false })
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

// The arguments for what was pasted (IDs only), or the fixed words to show instead and nothing run.
function linkArgs(what: 'guild' | 'channel', pasted: string): string[] | string {
  const got = parseLink(pasted)
  if (what === 'guild') {
    return got.guild ? ['do', 'guild', `--guild-id=${got.guild}`, '--side', SIDE] : LINK_PROBLEMS[got.problem ?? 'junk'] ?? LINK_PROBLEMS.junk
  }
  if (got.channel) return ['do', 'channel', `--channel-id=${got.channel}`, `--in-guild=${got.guild}`, '--side', SIDE]
  if (got.guild && got.bare) return ['do', 'channel', `--channel-id=${got.guild}`, '--side', SIDE]
  return CHANNEL_PROBLEM
}

// What the owner pasted into the server or channel field: only the IDs read from it reach the program;
// a bot token is never used, whatever the field.
async function submitLink($: any, what: 'guild' | 'channel', value: string): Promise<void> {
  const text = value.trim()
  if (!text) return
  const args = looksLikeBotToken(text) ? LINK_IS_TOKEN : linkArgs(what, text)
  if (typeof args === 'string') {
    const shown = (await read($, answer)) ?? said('stuck', args)
    await whileBusy($, async () => ({ ...shown, state: 'stuck', say: args, action: null }))
    return
  }
  await runThenWalk($, args)
}

async function chooseManager($: any, on: boolean): Promise<void> {
  await update($, manager, () => on)
  await refresh($) // the invite link (step 5) follows the choice
}

// ------------------------------------------------------------------ asking again while a step waits

// The module's one timer; a hot reload stops it along with the module.
let poller: { step: number; until: number; timer: { cancel: () => void } } | null = null

function canPoll(step: number | null): step is number {
  return step !== null && [1, 2, 4, 5, 6, 7, 8].includes(step)
}

// What to ask again for the step shown. Never step 8's --again: the wake test is sent once.
function pollArgs(step: number, way: SetupFlow | null, sid: string): string[] {
  if (step === 7) return ['check', '--step', '7', '--side', SIDE, '--session', sid]
  if (step === 6 && way === 'second') return ['check', '--flow', 'second', '--side', SIDE]
  return ['check', '--step', String(step), '--side', SIDE]
}

// Step 7 right after 「加入 Discord」 went out: setup says todo until the conversation registered itself.
function joinPending(shown: SetupAnswer, sent: number | null, now: number): boolean {
  return shown.step === 7 && shown.state === 'todo' && shown.action?.id === 'join-room' &&
    sent !== null && now - sent < JOIN_PATIENCE_MS
}

async function isWaiting($: any, shown: SetupAnswer): Promise<boolean> {
  return shown.state === 'waiting' || (await isJoinPending($, shown))
}

async function isJoinPending($: any, shown: SetupAnswer): Promise<boolean> {
  const sent = await read($, joinSent)
  return sent !== null && joinPending(shown, sent, await $.clock.now()) // the clock only once it was sent
}

async function paneOpen($: any): Promise<boolean> {
  try {
    return (await $.ui.panes()).some((p: { id: string; isPlaced: boolean }) => p.id === PANE && p.isPlaced)
  } catch {
    return false
  }
}

async function stopPolling($: any): Promise<void> {
  poller?.timer.cancel()
  poller = null
  if (await read($, polling)) await update($, polling, () => false)
}

// Asks again by itself only while the step shown is waiting; any other answer stops it.
async function syncPolling($: any): Promise<void> {
  const shown = await read($, answer)
  const step = shown && canPoll(shown.step) && (await isWaiting($, shown)) ? shown.step : null
  if (step === null) return stopPolling($)
  if (poller?.step === step) return
  await stopPolling($)
  const until = (await $.clock.now()) + POLL_LIMIT_MS
  poller = { step, until, timer: $.clock.every(POLL_MS, () => void tick($).catch(() => undefined)) }
  await update($, polling, () => true)
}

// One period: stops when the pane is gone, the time is up, or the step shown changed or stopped waiting.
async function tick($: any): Promise<void> {
  const mine = poller
  if (!mine || (await read($, isBusy))) return
  const shown = await read($, answer)
  const keepOn = (await paneOpen($)) && (await $.clock.now()) < mine.until &&
    !!shown && shown.step === mine.step && (await isWaiting($, shown))
  if (mine !== poller) return
  if (!keepOn) return stopPolling($)
  await runThenWalk($, pollArgs(mine.step, await read($, flow), await $.session.id()))
}

// ------------------------------------------------------------------ 「移除…」

// First a look (plugin_life.py's own dry run, nothing changes), shown as three cards; then the
// confirm button runs the removal. plugin_setup.py takes this plugin out of Claude last, from a
// program of its own, after the answer came back: this panel may then unload with the plugin.
// The owner's Discord server, channels and Bots are never touched.
const REMOVE_LOOK_MS = 5 * 60_000 // a look at both sides runs the other side's own dry run
const REMOVE_MS = 600_000 // the engine's longest; plugin_setup.py keeps the removal within it

async function runRemoval($: any, args: readonly string[], timeoutMs: number): Promise<void> {
  if (await read($, isBusy)) return
  await stopPolling($)
  stopOutWatch()
  await update($, isBusy, () => true)
  let got: SetupAnswer
  try {
    got = await runSetup($, args, timeoutMs)
  } catch (err) {
    got = said('stuck', `面板出錯了：${String(err).slice(0, 300)}`)
  }
  await update($, removal, () => got)
  await update($, isBusy, () => false)
}

// 「只刪這邊」 or 「兩邊都刪」: only a look. `relay`: the owner's choice for this side's Bot in
// config.json's relay_bots (keep or drop), when the look asked; it is part of what the look shows.
export async function lookRemoval($: any, both: boolean, relay?: 'keep' | 'drop'): Promise<void> {
  await update($, removalBoth, () => both)
  await runRemoval($, ['removal', '--side', SIDE, ...(both ? ['--both'] : []), ...(relay ? ['--relay', relay] : [])],
    REMOVE_LOOK_MS)
}

// The relay_bots ids a look asks about (only strings of digits are shown as such).
function relayIdsOf(shown: SetupAnswer): string[] {
  const ids = shown.facts.relay_ids
  return Array.isArray(ids) ? ids.filter((x: unknown) => typeof x === 'string' && /^\d+$/.test(x)) : []
}

// The confirm button: exactly what the look offered, and only once.
function confirmOf(shown: SetupAnswer | null): SetupAction | null {
  const action = shown?.action
  return shown && shown.facts.confirmed === false && action && action.id === 'remove-confirm' &&
    action.args[0] === 'removal' && action.args.includes('--confirm') ? action : null
}

async function confirmRemoval($: any): Promise<void> {
  const action = confirmOf(await read($, removal))
  if (!action) return
  await runRemoval($, action.args, REMOVE_MS)
  await watchPluginOut($)
}

async function leaveRemoval($: any): Promise<void> {
  stopOutWatch()
  await update($, removal, () => null)
  await refresh($)
}

// This plugin is taken out of Claude in the background after the removal answered. While the
// removal screen stays open (a few minutes at most), it asks how that went and shows the answer's
// parts (the App's plugin, the last tidy) in place of the ones it showed; a failure turns the screen
// into 「沒拿掉，要你手動移除」 with the exact step. Gone with its folder (it worked), the asking stops.
const OUT_WATCH_MS = 5_000
const OUT_WATCH_LIMIT_MS = 3 * 60_000
type OutWatch = { until: number; timer: { cancel: () => void } | null }
let outWatch: OutWatch | null = null

function outCheckOf(shown: SetupAnswer | null): string[] | null {
  const args = shown?.facts.plugin_out_check
  return shown && shown.facts.confirmed === true && ['done', 'todo'].includes(shown.state) && Array.isArray(args) &&
    args.every(a => typeof a === 'string') && args[0] === 'plugin-out-result' ? args as string[] : null
}

function stopOutWatch(): void {
  outWatch?.timer?.cancel()
  outWatch = null
}

async function watchPluginOut($: any): Promise<void> {
  stopOutWatch()
  if (!outCheckOf(await read($, removal))) return
  const mine: OutWatch = { until: (await $.clock.now()) + OUT_WATCH_LIMIT_MS, timer: null }
  outWatch = mine
  mine.timer = $.clock.every(OUT_WATCH_MS, () => void outTick($, mine).catch(() => undefined))
}

async function outTick($: any, mine: OutWatch): Promise<void> {
  if (mine !== outWatch || (await read($, isBusy))) return
  const shown = await read($, removal)
  const args = outCheckOf(shown)
  if (!args || !(await paneOpen($)) || (await $.clock.now()) >= mine.until) return stopOutWatch()
  const got = await runSetup($, args)
  if (mine !== outWatch) return
  const parts = withParts(rowsOf(shown?.facts.parts), rowsOf(got.facts.parts))
  if (got.state === 'waiting') {
    if (shown && parts.length) await update($, removal, () => ({ ...shown, facts: { ...shown.facts, parts } }))
    return
  }
  stopOutWatch()
  if (!shown) return
  const more = rowsOf(got.facts.by_hand)
  if (got.state !== 'stuck' || !more.length) { // ended well: its parts say so
    if (parts.length) await update($, removal, () => ({ ...shown, facts: { ...shown.facts, parts, plugin_out_check: null } }))
    return
  }
  const failed: SetupAnswer = { ...shown, state: 'stuck', say: got.say,
    facts: { ...shown.facts, parts, plugin_out_check: null, by_hand: [...rowsOf(shown.facts.by_hand), ...more] } }
  await update($, removal, () => failed)
}

// The parts shown, each row with the same label replaced by the out-check's newer word.
function withParts(shown: [string, string][], newer: [string, string][]): [string, string][] {
  const out = shown.map(([label, value]) => [label, newer.find(([l]) => l === label)?.[1] ?? value] as [string, string])
  return [...out, ...newer.filter(([l]) => !shown.some(([s]) => s === l))]
}

function rowsOf(v: unknown): [string, string][] {
  return Array.isArray(v)
    ? v.filter(r => Array.isArray(r) && r.length === 2 && r.every(x => typeof x === 'string')) as [string, string][]
    : []
}

async function openPanel($: any, focus: boolean, walkToo = true): Promise<boolean> {
  const opened = await $.ui.open(focus ? { id: PANE, title: TITLE, focus: true } : { id: PANE, title: TITLE })
  if (!opened.isPlaced) {
    await update($, away, () => NO_PANE)
    return false
  }
  await update($, away, () => null)
  if (walkToo) void refresh($).catch(() => undefined)
  return true
}

// ------------------------------------------------------------------ /dcroom-status and /dcroom-manager

// A part of its own over the steps: the status (read only), or the always-on helper (a look, a
// change's preview, then its confirm: plugin_setup.py changes nothing without the confirm's mark).
async function runExtra($: any, kind: 'status' | 'manager', args: readonly string[], timeoutMs = RUN_MS): Promise<void> {
  if (await read($, isBusy)) return
  await stopPolling($)
  await update($, removal, () => null)
  await update($, extraKind, () => kind)
  await update($, isBusy, () => true)
  let got: SetupAnswer
  try {
    got = await runSetup($, args, timeoutMs)
  } catch (err) {
    got = said('stuck', `面板出錯了：${String(err).slice(0, 300)}`)
  }
  await update($, extra, () => got)
  await update($, isBusy, () => false)
}

export function lookStatus($: any): Promise<void> {
  return runExtra($, 'status', ['room-status', '--side', SIDE])
}

export function lookHelper($: any): Promise<void> {
  return runExtra($, 'manager', ['manager', '--side', SIDE])
}

function actionsOf(v: unknown): SetupAction[] {
  return Array.isArray(v)
    ? v.filter(a => a && typeof a === 'object' && typeof a.id === 'string' && typeof a.label === 'string' &&
      Array.isArray(a.args) && a.args.every((x: unknown) => typeof x === 'string')) as SetupAction[]
    : []
}

// A helper change's confirm: exactly what its preview offered, once.
function helperConfirmOf(shown: SetupAnswer | null): SetupAction | null {
  const action = shown?.action
  return shown && shown.facts.confirmed === false && action && action.id === 'helper-confirm' &&
    action.args[0] === 'manager' && action.args.includes('--confirm') ? action : null
}

async function confirmHelper($: any): Promise<void> {
  const action = helperConfirmOf(await read($, extra))
  if (action) await runExtra($, 'manager', action.args, HELPER_MS)
}

// 「清掉舊的斜線指令」: the helper's commands still written down for a side that does not run it.
// One button, offered by the helper's look (and setup's helper block); it carries the look's mark,
// and plugin_setup.py does nothing when a look now differs (the confirm buttons' stale-screen check).
function tidyOf(shown: SetupAnswer | null): SetupAction | null {
  const [action] = actionsOf(shown?.facts.tidy_commands ? [shown.facts.tidy_commands] : [])
  return action && action.id === 'helper-tidy' && action.args[0] === 'manager' &&
    action.args.includes('--tidy-commands') && action.args.includes('--mark') && !action.args.includes('--to') ? action : null
}

async function tidyCommands($: any, fromSetup: boolean): Promise<void> {
  const action = tidyOf(fromSetup ? await read($, answer) : await read($, extra))
  if (action) await runExtra($, 'manager', action.args)
}

async function leaveExtra($: any): Promise<void> {
  await update($, extraKind, () => null)
  await update($, extra, () => null)
  await refresh($)
}

function extraView($: any, ui: any, kind: 'status' | 'manager', shown: SetupAnswer | null, busy: boolean) {
  const { Box, Button, Text } = ui
  const f = shown?.facts ?? {}
  const rows = busy ? [] : rowsOf(f.rows)
  const choices = busy ? [] : actionsOf(f.choices).filter(a => a.args[0] === 'manager' && !a.args.includes('--confirm'))
  const confirm = busy ? null : helperConfirmOf(shown)
  const tidy = busy || kind !== 'manager' ? null : tidyOf(shown)
  return (
    <Box flexDirection="column" gap={1}>
      <Text bold>{kind === 'status' ? 'DC 平台的狀態' : '常駐小程式'}</Text>
      {busy ? <Text>{kind === 'manager' ? '正在處理（搬的時候最多一兩分鐘）…' : '正在讀…'}</Text>
        : shown && <Text>{`面板說：${shown.say}`}</Text>}
      {rows.length > 0 && (
        <Box flexDirection="column" borderStyle="round" paddingX={1}>
          {rows.map(([label, value]) => <Text>{`${label}：${value}`}</Text>)}
        </Box>
      )}
      <Box flexDirection="row" gap={1}>
        {choices.map(a => <Button key={a.id} label={a.label} onPress={() => runExtra($, 'manager', a.args)} />)}
        {confirm && <Button key="helper-confirm" label={confirm.label} variant="primary" onPress={() => confirmHelper($)} />}
        {tidy && <Button key="helper-tidy" label={tidy.label} onPress={() => tidyCommands($, false)} />}
        {!busy && kind === 'status' && <Button key="to-helper" label="常駐小程式…" onPress={() => lookHelper($)} />}
        {!busy && <Button key="extra-back" label="回設定" onPress={() => leaveExtra($)} />}
      </Box>
    </Box>
  )
}

// Each of the four commands opens the panel at its own part.
async function openAt($: any, command: string): Promise<{ text: string; isTextDisplayOnly: true }> {
  if (await isHosted($)) return { text: HOSTED, isTextDisplayOnly: true }
  const isSetup = command === COMMAND
  if (command !== 'dcroom-status' && command !== 'dcroom-manager') {
    await update($, extraKind, () => null)
    await update($, extra, () => null)
  }
  const isPlaced = await openPanel($, false, isSetup)
  if (!isPlaced) return { text: NO_PANE, isTextDisplayOnly: true }
  if (command === 'dcroom-status') void lookStatus($).catch(() => undefined)
  if (command === 'dcroom-manager') void lookHelper($).catch(() => undefined)
  if (command === 'dcroom-remove') void lookRemoval($, false).catch(() => undefined)
  return { text: isSetup ? '設定面板打開了。' : `設定面板打開了（${COMMANDS[command]?.split('：')[1] ?? ''}）。`,
    isTextDisplayOnly: true }
}

async function isHosted($: any): Promise<boolean> {
  return (await $.session.info()).isHosted === true
}

// At the session's start: only whether setup is finished (no Discord, nothing written).
async function boot($: any): Promise<void> {
  try {
    if (await isHosted($)) await update($, away, () => HOSTED)
    else {
      await lookForGone($)
      await askStatus($)
    }
  } catch {
    // the band stays quiet; the command still opens the panel
  }
}

// ------------------------------------------------------------------ hooks

// ------------------------------------------------------------------ what the pane shows

const STEP_TITLES = ['裝外掛', '建 Discord 伺服器', '建機器人', '輸入機器人金鑰', '邀機器人進伺服器',
  '建頻道和名冊、認你本人', '登記這個對話', '啟動和驗收']
const SECOND_STEP6 = '讓機器人看得到 #ai-room'
// What the owner does at each step, in a line or two (the approved plan's words, as setup works now).
const TO_DO: Record<number, string> = {
  1: '按「開始設定」，把程式放進共用資料夾。',
  2: '按「開 Discord」建一個自己的伺服器（已經有就跳過），在伺服器的頻道上按右鍵「複製連結」，貼到下面。',
  3: '按「開開發者網站」→ New Application 建一個應用程式（真人驗證要你自己點），照下面三項設好，再按「建好了」。',
  4: '在 Bot 頁按 Reset Token、Copy，再按「打開金鑰視窗」，貼進跳出來的小視窗（只顯示 *）。金鑰不經過這個對話。',
  5: '按「打開邀請連結」，在 Discord 的頁面按「授權」，再按「邀請好了，再檢查」。',
  6: '按「建 #ai-room 頻道」，到那個頻道打 !我 送出；面板問你時按「是我」。',
  7: '按「登記這個對話」：面板會在這個對話送出「加入 Discord」，它會自己登記。',
  8: '選這台要不要兼跑常駐小程式，按「啟動收件程式」；面板會送一則測試訊息，確認這個對話被叫醒。',
}
const PYTHON_TO_DO = '按下面的按鈕下載討論室自己的 Python：設定程式要用 Python，這台還沒有能用的。下載好就接著做第 1 步。'
const FETCHING = '正在下載和檢查 Python（最多約 5 分鐘）…'
const SECOND_TO_DO6 ='讓這一邊的機器人看得到 #ai-room：照下面說的做，好了按「再檢查」。'
const SECOND_PARTS = [
  { mark: 'A', name: '機器人和金鑰' },
  { mark: 'B', name: '信任（Claude 這一邊不用）' },
  { mark: 'C', name: '登記和驗收' },
]
const DISCORD_APP = 'https://discord.com/app'
const PORTAL = 'https://discord.com/developers/applications'
const INVITE_START = 'https://discord.com/oauth2/authorize?'
const CHANNEL_START = 'https://discord.com/channels/'

// The step the pane shows for an answer. Step 3 (making the Bot) has no check of its own: while
// step 4 has nothing yet, the pane shows step 3 until the owner says the Bot is made. On the second
// side, step 5's answer comes inside the second flow's check.
function shownStep(shown: SetupAnswer | null, made: boolean, way: SetupFlow | null): number | null {
  if (!shown || shown.step === null) return null
  const f = shown.facts
  const problems = Array.isArray(f.problems) ? f.problems.length : 0
  if (shown.step === 4 && shown.state === 'todo' && !made && f.ok !== true && f.window_open !== true && !problems) return 3
  if (shown.step === 6 && way === 'second' && typeof f.invite_url === 'string') return 5
  return shown.step
}

function word(v: unknown): string {
  return typeof v === 'string' ? v : typeof v === 'number' ? String(v) : ''
}

function yesNo(v: unknown, yes: string, no: string): string {
  return v === true ? yes : v === false ? no : ''
}

function words(v: unknown): string {
  return Array.isArray(v) ? v.filter(x => typeof x === 'string').join('、') : ''
}

function inviteOf(f: Record<string, unknown>): string | null {
  const url = f.invite_url
  return typeof url === 'string' && url.startsWith(INVITE_START) ? url : null
}

function roomOf(f: Record<string, unknown>): string | null {
  const link = f.channel_link
  if (typeof link === 'string' && link.startsWith(CHANNEL_START)) return link
  const [guild, channel] = [word(f.guild), word(f.channel)]
  return DISCORD_ID.test(guild) && DISCORD_ID.test(channel) ? `${CHANNEL_START}${guild}/${channel}` : null
}

// The latest check, as 「標籤：值」 rows: only what the answer says.
function factRows(step: number | null, shown: SetupAnswer): [string, string][] {
  const f = shown.facts
  const rows: [string, string][] = []
  const add = (label: string, value: string) => { if (value) rows.push([label, value]) }
  const obj = (v: unknown): Record<string, unknown> => (v && typeof v === 'object' ? v as Record<string, unknown> : {})
  if (step === 1) {
    const ids = obj(f.legacy).ids
    add('Python', word(obj(f.python).version))
    add('討論室自己的 Python', yesNo(obj(f.python).private, '是', ''))
    add('共用資料夾', word(obj(f.shared).room))
    add('舊裝法', Array.isArray(ids) ? (ids.length ? '有' : '沒有') : '')
    add('做法', f.flow === 'first' ? '從頭建 Discord 討論室' : f.flow === 'second' ? '沿用這台已經設定好的' : '')
  } else if (step === 2) {
    add('伺服器 ID', word(f.guild))
  } else if (step === 3) {
    add('安裝連結（Installation → Install Link）', 'None')
    add('公開機器人（Bot → Public Bot）', '關')
    add('讀訊息內容（Bot → Message Content Intent）', '開')
  } else if (step === 4) {
    add('金鑰視窗', yesNo(f.window_open, '開著', '關著'))
    add('機器人 ID', word(f.bot_id))
    add('金鑰', f.ok === true && f.token_saved === true ? '檢查過、加密存好了' : '')
  } else if (step === 5) {
    add('伺服器', word(f.guild_name) || word(f.guild))
    add('機器人在伺服器裡', yesNo(f.in_guild, '是', '還沒'))
    add('要給的權限', words(f.needs))
    add('還少', words(f.missing))
  } else if (step === 6) {
    add('頻道', roomOf(f) ?? word(f.channel))
    add('名冊討論串', word(f.roster))
    add('打 !我 的人', word(obj(f.claim).name))
    add('擁有者', word(f.owner))
    add('機器人看得到頻道', f.sees_channel === true ? '是' : shown.action?.id === 'check-second' ? '還沒' : '')
    add('幫忙加的', f.added_by === 'codex' ? 'Codex 那一邊的機器人' : '')
  } else if (step === 7) {
    add('名牌', word(f.label) && `@${word(f.label)}`)
  } else if (step === 8) {
    add('開機自動啟動', yesNo(f.shortcut, '已設', '還沒'))
    add('收件程式', yesNo(f.collecting, '在跑', '沒在跑'))
    // Separate facts: arriving in the inbox, being read, the wake asked for with the test, and the
    // conversation active after it (a turn the owner started counts too: never said to be the wake's;
    // with none in the files, the owner looks on the desktop).
    if (f.wake_sent === true) {
      add('送達收件匣', yesNo(f.delivered, '是', '還沒'))
      add('被讀到', yesNo(f.read, '是', '還沒'))
      add('已要求喚醒', yesNo(f.woke, '是（叫醒紀錄寫著這則測試）', '還沒看到'))
      add('喚醒後看到對話活動', f.active_after_wake === true ? '是（不一定是喚醒開的那一輪）'
        : f.woke === true ? '要在桌面上看' : '還沒')
    }
    add('自己再試（可不做）', word(f.extra) && `在 #ai-room 打「${word(f.extra)}」`)
  }
  return rows
}

// The link buttons of a step: Discord, the Developer Portal, the invite, the private channel.
function linksOf(step: number | null, f: Record<string, unknown>): [string, string][] {
  const out: [string, string][] = []
  const own = f.private && typeof f.private === 'object' ? f.private as Record<string, unknown> : {}
  if (step === 1 && typeof own.failed === 'string') out.push(['打開 python.org', PYTHON_ORG])
  if (step === 2) out.push(['開 Discord', DISCORD_APP])
  if (step === 3 || step === 4) out.push(['開開發者網站', PORTAL])
  const invite = inviteOf(f)
  if (step === 5 && invite) out.push(['打開邀請連結', invite])
  const room = roomOf(f)
  if ((step === 6 || step === 8) && room) out.push(['開 #ai-room', room])
  return out
}

function stepMark(n: number, current: number, isAllDone: boolean): string {
  return isAllDone || n < current ? '✓' : n === current ? '▶' : '·'
}

function partOf(step: number): number {
  return step >= 7 ? 2 : 0
}

function stepList(way: SetupFlow | null, current: number, isAllDone: boolean): string[] {
  if (way === 'second') {
    const at = partOf(current)
    return SECOND_PARTS.map((p, i) => `${i === 1 ? '－' : stepMark(i, at, isAllDone)} ${p.mark}. ${p.name}`)
  }
  return STEP_TITLES.map((t, i) => `${stepMark(i + 1, current, isAllDone)} ${i + 1} ${t}`)
}

function cardTitle(way: SetupFlow | null, step: number | null): string {
  if (step === null) return TITLE
  const title = way === 'second' && step === 6 ? SECOND_STEP6 : STEP_TITLES[step - 1] ?? ''
  if (way !== 'second') return `第 ${step} 步／共 8 步：${title}`
  const part = SECOND_PARTS[partOf(step)] ?? { mark: 'A', name: '' }
  return `${part.mark}. ${part.name}：${title}`
}

function toDo(way: SetupFlow | null, step: number | null): string {
  if (step === null) return ''
  return way === 'second' && step === 6 ? SECOND_TO_DO6 : TO_DO[step] ?? ''
}

function heading(shown: SetupAnswer | null): string {
  if (!shown) return TITLE
  return shown.step ? `${TITLE}：第 ${shown.step} 步（${STATE_WORDS[shown.state]}）` : `${TITLE}（${STATE_WORDS[shown.state]}）`
}

const REMOVAL_CARDS: [string, string][] = [['parts', '進度'], ['remove', '會拿掉'], ['keep', '留著（為什麼）'], ['by_hand', '要你做的事']]

// The removal: which sides, the look's three cards of 「標籤：值」 rows, then the confirm button.
// After the removal ran, the same cards say what was done; only 「回設定」 is left.
function removalView($: any, ui: any, shown: SetupAnswer, busy: boolean, both: boolean) {
  const { Box, Button, Text } = ui
  const f = shown.facts
  const isDone = f.confirmed === true
  const action = busy ? null : confirmOf(shown)
  const relay = isDone || busy ? [] : relayIdsOf(shown)
  const chose = f.relay_choice
  const helperChoices = isDone || busy ? [] : actionsOf(f.choices).filter(a => a.args[0] === 'removal' && !a.args.includes('--confirm'))
  return (
    <Box flexDirection="column" gap={1}>
      <Text bold>移除 Discord 討論室</Text>
      <Text>{`要移除：${both ? '兩邊都刪（Claude 和 Codex）' : '只刪這邊（Claude）'}`}</Text>
      {!isDone && !busy && (
        <Box flexDirection="row" gap={1}>
          <Button key="remove-this" label="只刪這邊" variant={both ? 'secondary' : 'primary'} onPress={() => lookRemoval($, false)} />
          <Button key="remove-both" label="兩邊都刪" variant={both ? 'primary' : 'secondary'} onPress={() => lookRemoval($, true)} />
        </Box>
      )}
      {busy ? <Text>正在處理…</Text> : <Text>{`面板說：${shown.say}`}</Text>}
      {!busy && REMOVAL_CARDS.map(([key, title]) => {
        const rows = rowsOf(f[key])
        if (!rows.length) return null
        return (
          <Box key={`card-${key}`} flexDirection="column" borderStyle="round" paddingX={1}>
            <Text bold>{isDone && key === 'remove' ? '拿掉了' : title}</Text>
            {rows.map(([label, value]) => <Text>{`${label}：${value}`}</Text>)}
          </Box>
        )
      })}
      {relay.length > 0 && (
        <Box flexDirection="row" gap={1}>
          <Text>{`relay_bots 裡的 ${relay.join('、')}：`}</Text>
          <Button key="relay-keep" label="relay_bots 留著" variant={chose === 'keep' ? 'primary' : 'secondary'}
            onPress={() => lookRemoval($, both, 'keep')} />
          <Button key="relay-drop" label="從 config.json 拿掉" variant={chose === 'drop' ? 'primary' : 'secondary'}
            onPress={() => lookRemoval($, both, 'drop')} />
        </Box>
      )}
      {helperChoices.length > 0 && (
        <Box flexDirection="row" gap={1}>
          <Text>{`常駐小程式（${f.helper_choice === 'move' ? '先搬再刪' : '跟著停'}）：`}</Text>
          {helperChoices.map(a => (
            <Button key={a.id} label={a.label} variant={a.args.includes(String(f.helper_choice)) ? 'primary' : 'secondary'}
              onPress={() => runRemoval($, a.args, REMOVE_LOOK_MS)} />
          ))}
        </Box>
      )}
      <Box flexDirection="row" gap={1}>
        {action && (
          <Button key="remove-confirm" label={action.label} variant="primary" onPress={() => confirmRemoval($)} />
        )}
        {!busy && <Button key="remove-back" label="回設定" onPress={() => leaveRemoval($)} />}
      </Box>
    </Box>
  )
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    for (const [name, description] of Object.entries(COMMANDS)) await $.command.register({ name, description })
    booting = boot($)
    return next(e)
  })

  // The four commands: each opens the panel at its part (setup, status, the helper, the removal's look).
  on('command.run', { command: 'dcroom-setup' }, async $ => openAt($, 'dcroom-setup'))
    .catch(() => ({ text: '設定面板打不開，再打一次 /dcroom-setup 試試。', isTextDisplayOnly: true as const }))
  on('command.run', { command: 'dcroom-status' }, async $ => openAt($, 'dcroom-status'))
    .catch(() => ({ text: '設定面板打不開，再打一次 /dcroom-status 試試。', isTextDisplayOnly: true as const }))
  on('command.run', { command: 'dcroom-manager' }, async $ => openAt($, 'dcroom-manager'))
    .catch(() => ({ text: '設定面板打不開，再打一次 /dcroom-manager 試試。', isTextDisplayOnly: true as const }))
  on('command.run', { command: 'dcroom-remove' }, async $ => openAt($, 'dcroom-remove'))
    .catch(() => ({ text: '設定面板打不開，再打一次 /dcroom-remove 試試。', isTextDisplayOnly: true as const }))

  // The band row above the prompt, while setup is unfinished or the hooks' Python is gone (THE
  // MISSING-PYTHON NOTICE, even after setup is finished); nothing otherwise.
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey) return next(e)
    const why = await read($, away)
    const gone = why !== HOSTED && (await read($, pythonGone))
    if (!gone && (why === HOSTED || (await read($, finished)) !== 'no')) return next(e)
    const { Box, Button, Text } = $.ui.resolve(e)
    return (
      <Box>
        <Text>{gone ? `${PYTHON_GONE} ` : why ?? 'DC 平台還沒設定 '}</Text>
        <Button key="open" label="打開" onPress={() => openPanel($, true)} />
      </Box>
    )
  })

  // The pane: the steps with their marks, then the step shown as a card. Drawn only from
  // plugin_setup.py's answers; the token never has a field here (step 4 opens the token window).
  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Button, Input, Link, Text } = $.ui.resolve(e)
    const raw = await read($, answer)
    const busy = await read($, isBusy)
    const way = await read($, flow)
    const isPending = !!raw && (await isJoinPending($, raw))
    const shown: SetupAnswer | null = raw && isPending
      ? { ...raw, state: 'waiting', say: `已經在這個對話送出「${JOIN_PROMPT}」，等它自己登記（「名冊」出現它的名牌）。`, action: null }
      : raw
    if (e.props.placement === 'widget') {
      return (
        <Box flexDirection="column">
          <Text>{heading(shown)}</Text>
          {shown && <Text maxLines={3}>{shown.say}</Text>}
        </Box>
      )
    }
    const leaving = await read($, removal)
    if (leaving) {
      return removalView($, $.ui.resolve(e), leaving, busy, await read($, removalBoth))
    }
    const kind = await read($, extraKind)
    if (kind === 'status' || kind === 'manager') {
      return extraView($, $.ui.resolve(e), kind, await read($, extra), busy)
    }
    const step = shownStep(shown, await read($, botMade), way)
    const isFinished = (await read($, finished)) === 'yes'
    const isAllDone = isFinished && shown?.step === null && shown.state === 'done'
    const current = step ?? (await read($, standing)) ?? 1
    const facts = shown?.facts ?? {}
    const action = step === 3 ? null : shown?.action
    const also = step === 3 ? null : alsoOf(shown)
    const asksManager = step === 5 || (step === 8 && facts.can_manager === true)
    const managerOn = asksManager ? ((await read($, manager)) ?? managerSaid(shown)) : false
    const doing = offersPython(shown) ? PYTHON_TO_DO : toDo(way, step)
    const tidySetup = isAllDone && !busy ? tidyOf(shown) : null
    // THE SWITCH's button: the finished setup runs on the owner's own Python, and a download can be had here
    const ownPython = isAllDone && shown?.facts.switch !== true ? ownOf(shown) : null
    const canSwitch = ownPython !== null && !busy && (await canFetch($))
    const switching = isFinished && shown?.facts.switch === true // its own answers: asked, held, failed
    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          <Text bold>{way === 'second' ? `${TITLE}（這台已經設定過，這一邊只要三步）` : TITLE}</Text>
          {stepList(way, current, isAllDone || switching).map(line => <Text>{line}</Text>)}
        </Box>
        <Box flexDirection="column" borderStyle="round" paddingX={1}>
          <Text bold>{isAllDone ? '設定完成' : switching ? SWITCH_LABEL : cardTitle(way, step)}</Text>
          {doing && !isAllDone && <Text>{`要做的事：${doing}`}</Text>}
          {step === 2 && !busy && (
            <Input key="guild-link" label="伺服器連結：" placeholder="https://discord.com/channels/…" submitLabel="送出"
              onSubmit={value => submitLink($, 'guild', value)} />
          )}
          {step === 6 && way !== 'second' && !facts.channel && !busy && (
            <Input key="channel-link" label="或用自己建好的私人頻道，貼它的連結：" placeholder="https://discord.com/channels/…"
              submitLabel="送出" onSubmit={value => submitLink($, 'channel', value)} />
          )}
          {step === 6 && way !== 'second' && !!facts.channel && Array.isArray(facts.roster_pick) && !busy && (
            // 名冊 threads already under the channel: the owner pastes the one the room uses (never guessed).
            <Input key="roster-link" label="貼這個房間要用的「名冊」討論串的連結：" placeholder="https://discord.com/channels/…"
              submitLabel="送出" onSubmit={value => submitLink($, 'channel', value)} />
          )}
          {asksManager && <Text>{`這台兼跑常駐小程式（斜線指令、名牌身分組）：${managerOn ? '是' : '否'}`}</Text>}
          <Box flexDirection="row" gap={1}>
            {linksOf(step, facts).map(([label, href]) => <Link href={href} label={label} />)}
            {step === 3 && !busy && (
              <Button key="bot-made" label="建好了" variant="primary" onPress={() => update($, botMade, () => true)} />
            )}
            {action && !busy && (
              <Button key={`act-${action.id}`} label={action.label} variant="primary" onPress={() => pressAction($, action.id)} />
            )}
            {also && !busy && (
              <Button key={`act-${also.id}`} label={also.label} onPress={() => pressAction($, also.id)} />
            )}
            {asksManager && !busy && (
              <Button key="manager" label={managerOn ? '改成不兼跑' : '改成兼跑'} onPress={() => chooseManager($, !managerOn)} />
            )}
            {canSwitch && <Button key="switch-python" label={SWITCH_LABEL} onPress={() => askSwitch($)} />}
            <Button key="recheck" label="重新檢查" onPress={() => recheck($)} />
          </Box>
          {ownPython !== null && !busy && <Text>{ownNote(ownPython)}</Text>}
          {busy && <Text>{(await read($, fetching)) ? FETCHING : '正在檢查…'}</Text>}
          {shown && !busy && <Text>{`狀態：${STATE_WORDS[shown.state]}`}</Text>}
          {shown && !busy && <Text>{`面板說：${shown.say}`}</Text>}
          {!shown && !busy && <Text>按「重新檢查」看設定做到哪一步。</Text>}
          {shown && !busy && factRows(step, shown).map(([label, value]) => <Text>{`${label}：${value}`}</Text>)}
          {(await read($, polling)) && <Text dimColor>{`自動檢查：每 ${POLL_MS / 1000} 秒一次`}</Text>}
        </Box>
        {isAllDone && !busy && (
          <Box flexDirection="column" borderStyle="round" paddingX={1}>
            <Text bold>常駐小程式（斜線指令、名牌身分組）</Text>
            {rowsOf(facts.helper_rows).map(([label, value]) => <Text>{`${label}：${value}`}</Text>)}
            <Box flexDirection="row" gap={1}>
              <Button key="helper" label="常駐小程式：開、關、搬…" onPress={() => lookHelper($)} />
              {tidySetup && <Button key="helper-tidy" label={tidySetup.label} onPress={() => tidyCommands($, true)} />}
              <Button key="status" label="看這台的狀態" onPress={() => lookStatus($)} />
            </Box>
          </Box>
        )}
        {!busy && <Button key="remove" label="移除…" onPress={() => lookRemoval($, false)} />}
      </Box>
    )
  })

  // Guard: a prompt holding what looks like a bot token never reaches the model.
  on('prompt.submit', ($, e, next) => (looksLikeBotToken(e.text) ? { drop: PROMPT_DROP } : next(e)))
    .catch(($, e, next) => (next.called ? next(e) : { drop: PROMPT_GUARD_FAILED }))

  // Guard: Read, Grep and the shell may not name this side's token file; a helper does not speak or
  // read for the main conversation in the room.
  on('tool.call', async ($, e, next) => {
    if (!GUARDED_TOOLS.has(String(e.tool))) return next(e)
    const named = namedIn(e as unknown as Record<string, unknown>)
    const helper = e.agentId && (e.tool === 'Bash' || e.tool === 'PowerShell') ? helperDenied(String(e.command ?? ''), e.tool === 'PowerShell') : null
    if (helper) return { deny: helper }
    return namesTokenFile(named, await knownTokenFiles($)) ? { deny: TOOL_DENY } : next(e)
  }).catch(($, e, next) => (next.called ? next(e) : { deny: TOOL_GUARD_FAILED }))
}
