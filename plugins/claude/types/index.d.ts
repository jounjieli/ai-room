// The setup panel's state contract: what the panel keeps in $.state for this session only.
// Nothing here outlives the session (no $.store, no plugin data folder): setup's own progress is
// kept by plugin_setup.py in ~/.ai-room/state/setup-claude.json.
// Shipped in the plugin as types/index.d.ts; the panel (hooks/register.tsx) imports from it.

// One button: run plugin_setup.py with `args` when pressed.
export type SetupAction = { id: string; label: string; args: string[] }

// What every plugin_setup.py command prints: one JSON object.
export type SetupAnswer = {
  step: number | null
  state: 'done' | 'todo' | 'waiting' | 'stuck' | 'blocked'
  say: string
  facts: Record<string, unknown>
  action: SetupAction | null
}

// The Python found for this session: the real python.exe (never the Store's stand-in).
export type SetupPython = { path: string; version: string }

// Whether setup is finished on this computer: unknown until `status` has answered once.
export type SetupFinished = 'unknown' | 'yes' | 'no'

// first: this side builds the room (eight steps). second: the room was set up already (three steps).
export type SetupFlow = 'first' | 'second'

declare module 'claude-code' {
  interface PluginState {
    'discord-ai-room': {
      python: Shaped<SetupPython | null>
      answer: Shaped<SetupAnswer | null>
      finished: Shaped<SetupFinished>
      isBusy: boolean
      // Why the panel cannot be used in this session (a hosted session, a surface with no panes).
      away: string | null
      // The token files of this side, as status named them: the guard refuses tools that name them.
      tokenFiles: Shaped<string[]>
      // Which view the pane draws, and the step setup stands at, as status last said.
      flow: SetupFlow | null
      standing: number | null
      // The owner said the Bot is made (step 3 has no check of its own; step 4 checks it).
      botMade: boolean
      // This computer runs the manager: the owner's choice, or null for what setup's answers say.
      manager: boolean | null
      // When the panel sent 「加入 Discord」 into this chat (clock milliseconds), or null.
      joinSent: number | null
      // A step answered "waiting" and the panel asks again by itself.
      polling: boolean
      // 「移除…」: the last removal answer (a look, or what was done), or null for the setup steps.
      removal: Shaped<SetupAnswer | null>
      // The look is for both sides (「兩邊都刪」), not only this one.
      removalBoth: boolean
      // 「下載 Python」 runs: the room's own Python is being downloaded and checked (minutes at most).
      fetching: boolean
      // How this session's last download of the room's own Python ended: why it could not work (no
      // connection, unzip failed, the PC clearly refused to start it, not the official file, its
      // finish answer lost or unconfirmed (setup's own choice record not confirmed on disk among
      // them), its python.exe not confirmed on disk before its start or not answering), or null (it
      // worked or none yet). 'blocked' comes only from a start the system clearly refused, as the
      // launch said at that moment: the error came from the start call itself (its stage) with a
      // refusal code; a refusal code from any later stage, or from an error that does not say
      // where, is 'unconfirmed'. The owner's own Python is looked for only after a net/unpack/
      // blocked end, and only while fetchStop is null.
      blockedFetch: string | null
      // The integrity stop: a download was refused as not the official file ('mismatch' by certutil,
      // 'hash' by the new Python), or null. Set, it holds for the rest of the session: no owner's
      // Python, not even one kept before; only a later download whose SHA-256 is verified lifts it,
      // and only once private-python answered that the copy is finished, that answer agrees with this
      // download's own choice record (state/python-finish-<tag>.json: its tag, its claim id, the copy
      // chosen), and that copy's finish marker and real path confirm it. A lost or unknown answer
      // ends that attempt as 'lost' and keeps it.
      fetchStop: string | null
      // The hooks found python.txt's Python gone (state/python-missing.txt), this side is installed
      // and that Python is still not there, as last looked: the band and step 1 offer 「修好」.
      pythonGone: boolean
      // /dcroom-status or /dcroom-manager: the part the pane shows over the steps, and its last
      // answer (the status, the helper's look, a change's preview or what the change did), or null.
      extraKind: 'status' | 'manager' | null
      extra: Shaped<SetupAnswer | null>
    }
  }
}
