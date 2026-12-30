// Node host for the Windows pairing dialog. Does not read the clipboard or DOM.
import {execFile, spawn} from 'node:child_process'
import {randomBytes} from 'node:crypto'
import {isAbsolute, join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {promisify} from 'node:util'
import {setTimeout as delay} from 'node:timers/promises'
import {pairRoom} from './room_pair.mjs'

const file = fileURLToPath(new URL('./room_pair.py',import.meta.url))
const run = promisify(execFile)

// The caller supplies the approved Python directory, two existing MCP clients,
// a live identity check, a per-operation consent check and the portal button.
// Invoke the returned function again after interactive MFA on the SAME target.
export function windowsPair(request, {pythonDir, accounts, windows, observe, ownerRequested, clickCopy}) {
  if (process.platform !== 'win32' || !isAbsolute(pythonDir)) throw Error('需要 Windows 和本機 Python 路徑')
  const {side, actor, guild, app, account} = request
  const tag = randomBytes(8).toString('hex')
  const args = ['-I','-B','-X','utf8',file]
  const query = async (...fields) => {
    const {stdout} = await run(join(pythonDir,'python.exe'),[...args,...fields],
      {windowsHide:true,timeout:15000,maxBuffer:4096})
    return JSON.parse(stdout)
  }
  let proc, seq
  return pairRoom({side,actor,guild,app,account,tag},{
    account:(name, fields)=>accounts.callTool({name,arguments:fields}),
    background:(name, fields)=>windows.callTool({name,arguments:fields}),
    observe:async()=>{
      const live = await observe()
      const portal = new URL(live.botUrl)
      const server = new URL(live.channelUrl)
      if (portal.origin !== 'https://discord.com' || server.origin !== portal.origin ||
          portal.pathname !== '/developers/applications/'+app+'/bot' ||
          !/^\/channels\/[1-9]\d{16,19}\/[1-9]\d{16,19}$/.test(server.pathname) ||
          server.pathname.split('/')[2] !== guild || live.actor !== live.serverActor)
        throw Error('來源或身分不符')
      return {actor:live.actor, side, guild, app, verified:live.verified,
        needsAuth:live.needsAuth, canCopy:live.canCopy}
    },
    ownerRequested,
    prepare:async()=>{
      const before = await query('--probe',side,guild,app)
      if (before.side !== side || before.saved !== false || before.open !== false) return false
      proc = spawn(join(pythonDir,'pythonw.exe'),[...args,side,guild,app,tag],
        {windowsHide:true,stdio:'ignore'})
      let failed = false
      proc.on('error',()=>{failed = true})
      proc.unref()
      for (let i=0;i<20;i++){
        await delay(300)
        if (failed || proc.exitCode !== null || !proc.pid) return false
        const ready = await query('--probe',side,guild,app)
        if (ready.open && !ready.saved) return true
      }
      return false
    },
    bound:window=>proc.exitCode === null && query('--bound',String(window),String(proc.pid)),
    copyOnPortal:async target=>{
      const prev = await query('--sequence')
      if (!prev || await clickCopy(target) !== true) return false
      seq = await query('--sequence')
      return !!seq && seq !== prev
    },
    copyStillCurrent:async()=>seq === await query('--sequence'),
    check4:()=>query('--probe',side,guild,app)
  })
}
