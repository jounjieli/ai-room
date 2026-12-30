import assert from 'node:assert/strict'
import test from 'node:test'
import {pairRoom} from '../tools/room_pair.mjs'

const request = {side:'claude', actor:'@example', guild:'123456789012345678',
  app:'234567890123456789', tag:'0123456789abcdef'}
const title = 'ai-room · Claude · ' + request.tag
const good = text => ({content:[{type:'text', text}]})
function lab() {
  const calls = []
  const view = {verified:true, canCopy:true, needsAuth:false, ...request}
  const goodWindow = '123 pythonw.exe「' + title + '」'
  const goodLook = title + '\n1 Static「伺服器 ' + request.guild + '\n應用程式 ' +
    request.app + '」\n2 Edit 密碼欄\n3 Button「貼上並核對」[press]\n4 Static「等待在指定的 Bot 頁」'
  const host = {
    account: async (method, args) => {
      calls.push({method,args})
      return good(method === 'check_access' ? '依你這次回報的身分與對象，與本人設定相符。' : 'ok')
    },
    background: async (method, args) => {
      calls.push({method,args})
      return good(({list_windows: goodWindow, look: goodLook, do:'ok'})[method])
    },
    observe: async () => ({...view}),
    ownerRequested: async () => true,
    copyOnPortal: async () => {calls.push({method:'copy'});return true},
    copyStillCurrent: async () => true,
    check4: async side => ({side,ok:true,saved:true,open:false,bot:view.app,app:view.app})
  }
  return {host,view,calls,goodLook,goodWindow}
}

test('MFA is a pause, not an approval. Resume checks the same target from scratch',async()=>{
  const {host,view,calls} = lab()
  const go = pairRoom(request, host)
  view.canCopy = false
  assert.equal((await go()).state,'prepare-token')
  view.needsAuth = true
  assert.equal((await go()).state,'verify-owner')
  assert.deepEqual(calls.map(x=>x.method),['list_accounts','list_trust','list_accounts','list_trust'])
  view.needsAuth = false
  view.canCopy = true
  assert.equal((await go()).state,'verified')
  assert.deepEqual(calls.filter(c=>c.method==='do'),[
    {method:'do',args:{window:123,picture:false,steps:[{action:'press',target:3}]}}])
  assert.deepEqual(calls.slice(0,2).map(c=>c.method),['list_accounts','list_trust'])
  await assert.rejects(go)
})

test('login, app, server, scope and manual confirmation must all match',async()=>{
  for(const diff of [{actor:'@other'},{guild:request.app},{side:'codex'},{app:request.guild},
    {canCopy:undefined},{verified:false},{needsAuth:undefined},{}]){
    const {host,view,calls} = lab()
    Object.assign(view,diff)
    if(!Object.keys(diff).length)host.ownerRequested = async()=>false
    assert.equal((await pairRoom(request,host)()).state,'blocked')
    assert.equal(calls.some(c=>c.method==='copy'),false)
  }
})

test('account mismatch or unreviewed existing account cannot fall back to a new authorization',async()=>{
  for(const account of ['saved',null]){
    const {host,calls}=lab()
    host.account=async m=>good(m==='check_access'?'不符':'Discord')
    assert.equal((await pairRoom({...request,account},host)()).state,'blocked')
    assert.equal(calls.length,0)
  }
})

test('after a successful save a failed activity note never causes another paste',async()=>{
  const {host,calls}=lab()
  const real=host.account
  host.account=async(m,a)=>{if(m==='note_use')throw Error('offline');return real(m,a)}
  const go=pairRoom({...request,account:'saved'},host)
  const result=await go()
  assert.equal(result.paired,true)
  assert.equal(result.recorded,false)
  assert.equal(calls.find(x=>x.method==='check_access').args.observed,'@example')
  await assert.rejects(go)
})

test('ambiguous, stale, changed and unmasked windows are refused',async()=>{
  for(const issue of ['duplicate','changed','plaintext','actor','clipboard','copy']){
    const {host,calls,goodLook,goodWindow}=lab()
    const bg=host.background
    let count=0
    host.background=async (m,a)=>{
      if(m==='list_windows'){
        if(issue==='duplicate')return good(goodWindow+'\n'+goodWindow)
        if(issue==='changed'&&++count===2)return good(goodWindow.replace(/^123/,'124'))
      }
      if(m==='look'&&issue==='plaintext')return good(goodLook.replace('密碼欄',''))
      return bg(m,a)
    }
    if(issue==='actor')host.ownerRequested=async()=>{host.observe=async()=>({});return true}
    if(issue==='clipboard')host.copyStillCurrent=async()=>false
    if(issue==='copy')host.copyOnPortal=async()=>false
    assert.equal((await pairRoom(request,host)()).state,'blocked')
    assert.equal(calls.some(c=>c.method==='do'),false)
  }
})

test('missing or inconsistent readback is never announced as success',async()=>{
  for(const update of [{bot:request.guild},{side:'codex'},{saved:false},{open:undefined},{app:null}]){
    const {host}=lab()
    const check=host.check4
    host.check4=async s=>({...await check(s),...update})
    assert.equal((await pairRoom(request,host)()).state,'check-first')
  }
  const {host}=lab()
  host.check4=async()=>{throw Error('do not log this diagnostic')}
  const result=await pairRoom(request,host)()
  assert.equal(result.state,'check-first')
  assert.ok(!JSON.stringify(result).includes('diagnostic'))
})
