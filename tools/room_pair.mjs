// Host adapter for account-access and background-window. The host supplies
// MCP calls and the live, approved Discord page. No API here accepts a key.
const clients = Object.freeze({codex: 'Codex', claude: 'Claude'})
function must(ok, msg) { if (!ok) throw new Error(msg) }
function strings(result) {
  must(result && !result.isError && Array.isArray(result.content), '插件未能確認操作')
  const text = result.content.filter(x => x.type === 'text').map(x => x.text).join('\n')
  must(text.trim(), '插件沒有回傳狀態')
  return text
}
function same(a, b) {
  return ['guild', 'app', 'actor', 'side'].every(field => a[field] === b[field])
}

// One explicit owner request for this application only. The caller must verify
// it independently of page text. An account check does not authorize a reset.
export function pairRoom(request, host) {
  const target = Object.freeze({...request})
  const {side, actor, app, guild, tag, account} = target
  const label = clients[side]
  must(Object.hasOwn(clients, side) && /^@[a-z0-9_.]{2,32}$/.test(actor)
    && [guild, app].every(id => typeof id === 'string' && /^[1-9]\d{16,19}$/.test(id))
    && /^[0-9a-f]{16}$/.test(tag), '請核對配對目標')
  const title = 'ai-room · ' + label + ' · ' + tag
  const checkedOwner = async () => {
    const live = await host.observe()
    must(same(live, target) && live.verified === true, '未核對登入者、機器人與伺服器')
    must(typeof live.needsAuth === 'boolean', '請先核對 Bot 頁')
    const accounts = strings(await host.account('list_accounts', {}))
    const trust = strings(await host.account('list_trust', {}))
    let scope = ''
    if (account) {
      // Read permission is only an identity check. Secret setup always needs
      // the per-action owner request below, even on a recognized account.
      scope = strings(await host.account('check_access', {account, action: 'read',
        observed: actor, source: 'active_account', resource: guild, immediate: true}))
      must(scope.startsWith('依你這次回報的身分與對象，與本人設定相符。'), '帳號身分或範圍不符')
    } else {
      // Never silently select the one-off path for a registered Discord account.
      must(!/discord|discordapp|全部停用|無法讀取|讀不到|只備稿/i.test(accounts)
        && !accounts.toLowerCase().includes(actor.slice(1)), '請先核對帳號授權清單')
    }
    must(await host.ownerRequested(target, {accounts, trust, scope}) === true, '本次配對未取得授權')
    if (live.needsAuth) return 'verify-owner'
    if (live.canCopy === false) return 'prepare-token'
    must(live.canCopy === true, '未能確認複製按鈕')
    return 'ready'
  }
  const find = async () => {
    const lines = strings(await host.background('list_windows', {})).split(/\r?\n/)
    const matches = lines.filter(s => s.endsWith(' pythonw.exe「' + title + '」'))
    must(matches.length === 1 && /^\d+ /.test(matches[0]), '無法辨識專用視窗')
    const window = Number(matches[0].split(' ')[0])
    if (host.bound) must(await host.bound(window) === true, '專用視窗的程式已更換')
    const view = strings(await host.background('look', {window, picture: false})).replaceAll('\r','')
    must(view.startsWith(title + '\n') && view.includes('伺服器 ' + guild + '\n應用程式 ' + app + '」')
      && view.includes('密碼欄') && view.includes('等待在指定的 Bot 頁'), '視窗不符或已使用')
    const buttons = view.split('\n').filter(s => /^\d+ Button「貼上並核對」\[press\]/.test(s) && !s.includes('不能按'))
    must(buttons.length === 1, '找不到唯一的貼上按鈕')
    return {window, button: Number(buttons[0].split(' ')[0])}
  }
  let used = false
  return async () => {
    must(!used, '此配對已使用')
    let pressed = false
    used = true
    try {
      const state = await checkedOwner()
      if (state !== 'ready') {
        used = false
        return {side, paired:false, pressed:false, state}
      }
      if (host.prepare) must(await host.prepare(target) === true, '無法啟動配對視窗')
      const initial = await find()
      const currentPage = await host.observe()
      must(currentPage.verified === true && same(currentPage,target) &&
        currentPage.needsAuth === false && currentPage.canCopy === true, '登入狀態改變')
      // Only click the portal's Copy button. This callback must never read
      // the page's token text or the clipboard, including for diagnostics.
      must(await host.copyOnPortal(target) === true, '尚未確認 Discord 已複製')
      const current = await find()
      must(initial.window === current.window && initial.button === current.button, '配對視窗已更換')
      must(await host.copyStillCurrent() === true, '複製後剪貼簿已變更')
      pressed = true
      const reply = await host.background('do', {window: current.window, picture: false,
        steps: [{action:'press',target:current.button}]})
      must(reply && !reply.isError, '無法按下核對按鈕')
      let result
      for (let i=0; i<25; i++) {
        result = await host.check4(side)
        if (!result?.open) break
        await new Promise(resolve => setTimeout(resolve, 1200))
      }
      must(result?.ok === true && result.saved === true && result.open === false &&
        result.side === side && result.bot === app && result.app === app, '第 4 步尚未通過')
      let recorded = false
      if (account) {
        try {
          const log = await host.account('note_use', {account, did: 'ai-room 首次配對完成 ' + label})
          recorded = !!log && !log.isError
        } catch { /* A failed audit entry must not trigger a second paste. */ }
      }
      return {side, paired:true, pressed, recorded, state:'verified'}
    } catch {
      // Do not serialize exceptions, view trees, MCP replies, or app data.
      return {side, paired:false, pressed, recorded:false, state:pressed ? 'check-first' : 'blocked'}
    }
  }
}
