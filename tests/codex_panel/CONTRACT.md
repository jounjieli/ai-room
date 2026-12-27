# Codex 設定面板：頁面和伺服器的合約

給寫 `codex/panel/page.html` 的人看，不用讀 `server.mjs`。伺服器名稱 `dcroom-setup`，頁面資源 `ui://dcroom-setup/main`（`text/html;profile=mcp-app`，內文的 `__VERSION__` 會換成版本號）。

## 0. 共同規則

- 頁面只用 `tools/call`，參數放 `arguments`。對話代號（`_meta.threadId`）和專案資料夾（`_meta['codex/sandbox-state'].sandboxCwd`）由 Codex 自己帶，頁面不用管、也不能代填。
- 結果在 `result.structuredContent`，三種：
  - 正常結果（各工具見下）。
  - `{ "refused": "原因（繁中白話，直接顯示）" }`：什麼都沒跑。
  - JSON-RPC `error`：只有工具名稱錯、參數型別錯（頁面寫錯）才會出現。
- **頁面永遠不送指令列。** 能送的只有：伺服器發的按鈕代號、連結代號、確認碼、工作編號（和說「這個結果顯示過了」的 `ack`）、步驟編號，和三個文字欄（`text`、`label`、`pick`）。
- **三態** `Tri = { ok: true | false | null, why?: string, raw?: string }`：`true` 是、`false` 不是、`null` 沒查到（`why` 是白話的原因）。`null` 不能畫成「不是」。`raw` 是原始錯誤（英文、程式的話），要顯示就收在小字或「詳細」裡；同一句也寫進紀錄檔。
- 任何文字欄裡有像 Discord 金鑰的字（三段用點隔開的長字串），整個呼叫回 `refused`，不執行、不記錄。頁面沒有金鑰欄位：金鑰只進 Python 開的小視窗。
- `arguments` 整包超過 4000 個字，整個呼叫回 `refused`（不檢查內容、不執行）。頁面送的只有代號和一小段貼上的字，正常用不到這麼長。
- 被拒的呼叫不會建立任何資料夾或檔案（連紀錄檔的資料夾也不為它建）。
- 一次 `dcroom_read`、`dcroom_check` 最久約 285 秒就會回（比 Codex 的 300 秒上限短）：時間快到時不再多跑，回一張「卡住了」的卡，說明停在哪。
- 代號都綁「發出它的對話」和「發出它的那一張卡」：別的對話拿來用、或同一格（`slot`）已經換了新卡，都回 `refused`（請使用者按「重新檢查」）。
- Codex 對只給面板用的工具不會另外跳核准（實測 0 次），面板直接呼叫的工具也不經過 Pre/PostToolUse 掛勾。所以 `kind: "do"` 的按鈕**一定**要先列出 `lines`、使用者按「確定」才送 `dcroom_do`，這是唯一一道關卡。
- 文字全部是伺服器給的繁體中文，頁面用 `textContent` 原樣顯示，不要自己改寫。

## 1. 畫面資料

```jsonc
Screen = {
  "slot": "setup" | "status" | "manager" | "removal",   // 哪一格；同一格只留最新一張
  "finished": true | false | null,   // 只有 setup：設定做完了沒（null：沒查到）
  "flow": "first" | "second" | null, // 只有 setup：從頭建，或沿用這台已有的
  "locked": false,                   // 只有 setup：true = 還沒有 Python，步驟列變灰，只有這張卡能按
  "steps": [ { "n": 1, "title": "裝外掛", "mark": "done" | "now" | "todo" } ],  // 只有 setup，其他格是 []
  "card": Card
}
Card = {
  "rev": "a1b2c3d4",                 // 這張卡的編號
  "step": 4,                         // 1–8 或 null（第 3 步是面板自己的，沒有後端檢查）
  "state": "done" | "todo" | "waiting" | "stuck" | "blocked",
  "stateWord": "好了" | "輪到你" | "等一下" | "卡住了" | "要你決定",
  "title": "第 4 步／共 8 步：輸入機器人金鑰",
  "todo": "要做的事（一兩句，可能是空字串）",
  "say": "設定程式說的話（原文）。第 3 步（面板自己的一步：設定程式那時候說的是第 4 步的話）和面板把按鈕改了名字的卡（第 7 步的「登記並啟動」、移除時選機器人編號），這一句由面板自己寫，叫人按的是卡上真的有的按鈕",
  "raw": "程式的原始訊息" | null,   // 有的話收在「詳細」裡，不要放進主要那一句
  "copy": null | { "label": "給 IT 的話", "text": "…" },   // 一格可以一鍵複製的字（下載被擋時才有）
  "rows": [ ["標籤", "值"] ],
  "groups": [ { "title": "會拿掉", "rows": [ ["標籤", "值"] ] } ],   // 移除、常駐小程式、完成時用
  "notes": [ "面板自己補的提醒，一則一行" ],
  "buttons": [ Button ],
  "links": [ Link ],
  "poll": null | { "tool": "dcroom_check", "args": { "step": 4 }, "everyMs": 5000, "maxMs": 900000 }
}
Button = {
  "id": "a1b2c3d4.begin",            // 不透明，照原樣送回
  "name": "begin",                   // 它是什麼（見 §4），可用來決定版面
  "label": "開始設定",
  "kind": "check" | "view" | "do",
  "primary": true,
  "call": { "tool": "dcroom_check", "args": { "step": 4 } } | null,   // check、view：照原樣呼叫；do：null
  "ask": null | { "field": "text" | "label", "label": "伺服器連結：", "placeholder": "https://discord.com/channels/…", "required": true }
}
Link = { "id": "a1b2c3d4.invite", "which": "invite", "label": "打開邀請連結", "url": "https://discord.com/oauth2/authorize?…" }
```

按鈕怎麼按：

- `check`、`view`：`tools/call(call.tool, call.args)`，回來的 `screen` 換掉同一格。
- `do`：`dcroom_plan({ action: id, [ask.field]: 輸入值 })` → 顯示 `lines` 加「確定／取消」→ `dcroom_do({ code })` → 照 §3 等工作做完。
- `poll` 有值：照它輪詢（頁面自己設上限 `maxMs`，分頁藏起來就停）；回來的卡 `poll` 是 `null` 就停。
- 連結：`dcroom_open_url({ which: id })`，同時把 `url` 顯示成可複製的文字。

## 2. 工具

| 工具 | `arguments` | 正常結果 |
|---|---|---|
| `open_dcroom_setup` | `{}` | `{ "version": "2.0.3" }`（對話分頁的入口；跟其餘六個一樣標 `visibility: ["app"]`，模型的工具清單裡沒有） |
| `dcroom_read` | `{ "view"?: "setup"\|"status"\|"manager"\|"removal", "pick"?: 按鈕代號 }` | 見下 |
| `dcroom_check` | `{ "step": 1\|2\|3\|4\|5\|6\|7\|8\|"second"\|"plugin-out", "withManager"?: boolean }` | `{ "screen": Screen, "hooks": 同 dcroom_read 的 hooks \| null }` |
| `dcroom_plan` | `{ "action": 按鈕代號, "text"?: string, "label"?: string, "withManager"?: boolean }` | `{ "code", "name", "label", "lines": ["會做的事"], "goodForSeconds": 300 }` |
| `dcroom_do` | `{ "code": string }` | `{ "job": Job }` |
| `dcroom_job` | `{ "job": 工作編號, "ack"?: true }` | `{ "job": Job }`（`ack` 見 §3） |
| `dcroom_open_url` | `{ "which": 連結代號 }` | `{ "asked": true, "url", "opened": Tri }` |

### dcroom_read

`view` 省略就是 `setup`。這就是「重新檢查」：每次都重新找 Python、重新問設定程式。它不改設定，但會照順序跑各步的檢查；做到第 8 步而條件到齊時，那一步的檢查會送出那一則叫醒測試（只送一次，設定程式本來的行為）。所以它的標記跟 `dcroom_check` 一樣（不是唯讀、會連到外面），頁面只在第一次打開、使用者按了按鈕之後、和卡上交代的 `poll` 才讀，不要因為分頁重新顯示之類的事自己重讀。沒有對話代號的呼叫只能看：不跑第 8 步的檢查。

```jsonc
// view: "setup"
{
  "view": "setup", "version": "2.0.3", "now": "2026-12-25T04:10:00.000Z",
  "thread": Tri,                     // 有沒有收到這個對話的代號；不是 true 時只能看，do 都會被拒
  "env": {
    "node": { "version": "v24.1.0", "from": "path" | "app" | "unknown" },
    "python": Tri & { "version"?: "3.14.10", "broken"?: true },   // false：這台還沒有討論室的 Python；null：讀不到。null 而且 broken 是 true：有，但跑不起來（「查到了、是壞的」：畫成要處理，不是「沒查到」）
                                     // own 是 true：說的是 python.txt 記的、這台原本的 Python（不是討論室自己下載的那一份），path 是它在哪。ok 是 true 時就是用它在跑（version 是它自己的版本，3.9 以上就可以，不必等於 pin）：頁面寫「用這台原本的 Python（版本）」，不提下載。ok 是 null 而且 broken：它現在不能用，卡上給 get-python，並講明下載後 Claude 和 Codex 兩邊都會改用新的
                                     // noted（{ path, raw? }）只在這一種情況出現：ok 是 true、用的是討論室自己的那一份，但 python.txt（掛勾只讀它）記的是另一份、現在不能用。面板暫時能跑，掛勾不會跑：頁面多一列紅的「掛勾用的 Python」，算進「要處理」。伺服器只讀不寫，python.txt 要到設定程式第 1 步的「修好」才會換
    "pin": { "version": "3.14.10", "size": "12.0 MB", "source": "python.org" } | null,
    "codexHome": Tri,                // 從外掛位置推得出 Codex 的設定資料夾嗎
    "filled": ["TEMP", "LOCALAPPDATA"],   // Codex 沒給、面板替 Python 補上的環境變數
    "log": Tri & { "path": "…\\state\\collector-codex.log" },   // 錯誤有沒有寫進紀錄檔
    "test": false                    // true：測試用的替身在跑，正式環境不會出現（頁面要在摺疊外顯示，見 §5）
  },
  "hooks": {
    "trusted": Tri,                  // 掛勾已信任？（信任紀錄是共用的）
    "enabled": Tri,                  // 這個專案有沒有啟用掛勾？拿不到專案資料夾時是 null、why 開頭「本專案未確認」
    "project": Tri & { "dir": "D:\\work\\proj" | null },   // Codex 有沒有給、是不是本機存在的資料夾
    "events": [ { "name": "Stop", "state": "trusted", "word": "已信任" } ],   // 專案沒確認時是 []
    "note": "掛勾是做什麼用的、外掛更新後要重新信任…",
    "later": null | "掛勾要等第 1 步做完才查得到"   // 有值：還沒到查得到掛勾的時候。頁面把掛勾那兩列收成這一句，小計不算它
  },
  "screen": Screen,                  // slot: "setup"
  "job": Job | null,                 // 這個對話正在跑的工作，或跑完了、頁面還沒說「顯示過了」的那一件（重開分頁時接回去；見 §3 的 ack）
  "paste": "$dcroom-setup 面板卡住了，請在對話裡帶我做"   // 頁尾：面板卡住時，請使用者把這句貼給 Codex。帶著原因：只打 $dcroom-setup，技能會先請人回來開面板
}
// view: "status" → { "view": "status", "screen": Screen, "hooks": 同上 }
// view: "manager"、"removal" → { "view": …, "screen": Screen }
```

`pick`：只給 `manager`、`removal` 兩格裡 `kind: "view"` 的按鈕用（按鈕的 `call.args` 已經帶好，照送就對）。

固定可以叫的（不用按鈕代號）：`dcroom_read({})`、`dcroom_read({view:"status"})`、`dcroom_read({view:"manager"})`、`dcroom_read({view:"removal"})`。「移除…」就是最後一個，只看不做。移除已經按了確定、外掛還在從 Codex 拿掉的那段時間，`dcroom_read({view:"removal"})` 回的是同一張進度卡（等於再問一次進度），不會變回「要不要移除」；要等那一段結束才看得到新的預覽。

移除那張卡是哪個範圍（只刪這邊／兩邊都刪）跟著設定程式那一次的回答走：卡上寫的範圍和「確定移除」帶的範圍一定是同一個。

### dcroom_check

只查一步，不改設定（第 8 步的檢查在條件到齊時會送出那一則叫醒測試，這是設定程式本來的行為）。那一步好了會自動往下走到第一個還沒好的步驟，回那一張卡。

- 回答的 `hooks`：回來的是 setup 那一格的卡時，帶著這時候查到的掛勾（跟 `dcroom_read` 的 `hooks` 同一個形狀），頁面換到最上面「環境和掛勾」那一格；`null` 是這次沒有新的（例如沒有對話代號、還沒問過現況），頁面留著原本那一份。掛勾要等第 1 步做完才查得到，所以不能只靠第一次讀到的那一份。
- `step: 3`：「建好了」（第 3 步沒有後端檢查，伺服器只記在記憶體）。
- `step: "second"`：後設定那一邊的短流程。
- `step: "plugin-out"`：移除按了確定之後，查外掛有沒有從 Codex 拿掉（卡的 `poll` 會帶它）。
- `withManager`：使用者選這台要不要兼跑常駐小程式；給了就記住（只記在這個對話、這次執行），並用在第 5、6、8 步。卡上的按鈕已經帶好：知道現況時是一顆「改成兼跑／改成不兼跑」（`manager-toggle`），還沒選過、也不知道這台上次的設定時是兩顆明講的「兼跑」「不兼跑」（`manager-on`、`manager-off`）。
- 第 8 步說「先做第 7 步」卻沒給按鈕時（登記被收回或退出之後），伺服器會改問第 7 步，回第 7 步那張有「登記並啟動」的卡。
- 第 8 步是對另一個對話做的時候（見 §5「第 8 步」），伺服器留在第 8 步那張卡，只多問一次第 7 步，把「登記並啟動」借到這張卡上。

### dcroom_plan → dcroom_do

`dcroom_plan` 不做事，只回 `lines` 和一次性的 `code`（5 分鐘）。`code` 綁對話、那個按鈕和當下算好的那一條指令；用過、過期、別的對話拿、不認得，`dcroom_do` 都回 `refused`，而且那個 `code` 立刻作廢（要重按按鈕）。

- `text`：`ask.field` 是 `"text"` 的按鈕要帶（貼上的 Discord 連結或編號）。伺服器只取出編號；看不懂就回 `refused`，原因直接顯示。
- `label`：`join-and-start` 的名牌，可不填（文字、數字、底線、連字號、點，最多 40 字）。
- `withManager`：一般不用帶，卡上的按鈕（`manager-toggle`、`manager-on`、`manager-off`）按過就記住了。`join-and-start` 沒選過時，執行當下照設定程式說的「這台上次的設定」，並在進度（`lines`）裡寫出是哪一個；另一邊已經在跑常駐小程式時，這台一律不兼跑。
- 同一個對話一次只跑一件：上一件還在跑，`dcroom_plan`、`dcroom_do` 回 `refused`。
- Codex 先關掉面板時，已經按了確定的那一件會做完（都有時限）；重開頁面用 `dcroom_read({})` 的 `job` 接回來。

## 3. 工作

```jsonc
Job = {
  "id": "…", "name": "get-python", "label": "下載 Python（12.0 MB）",
  "state": "running" | "done",
  "startedAt": "…", "endedAt": "…" | null,
  "lines": [ "正在下載…", "核對檔案…" ],     // 進度，只會變多
  "followMs": 750000,                // 頁面追這件工作最多追這麼久（伺服器整件的時限 12 分鐘，加 30 秒餘裕）
  "result": null | {
    "ok": true | false | null,       // true：跑完、設定程式正常回答；false：沒做成；null：不知道有沒有做成（回答掉了，已改查現況，不會重跑）
    "pending": true,                 // 只有移除、而且外掛還在背景從 Codex 拿掉時才有（這時 ok 是 null）：頁面寫「開始了，還沒做完」，不寫「做好了」。
                                     // 那張卡的 state 是 "waiting"、stateWord 是「正在移除」，提醒第一條叫人先別關閉或重開 Codex；查到拿掉了才變「好了」
                                     // 外掛拿掉之後設定程式跟著不見：伺服器改讀背景那一段留下的紀錄（只認這一次移除的）。讀到拿掉了才是「好了」；它結束了卻沒有結果，state 是 "stuck"、stateWord 是「待確認」；
                                     // 做完之後再讀移除那一格，回的還是同一張結案的卡（不重新預覽，也不叫人重新安裝外掛）
    "say": "一句結論",
    "raw": "原始錯誤（可能沒有）",
    "rollback": null | { "done": true | false | null, "why": "…" },   // 只有 join-and-start：登記有沒有收回
    "screen": Screen | null,         // 做完後那一格的新畫面，換上去
    "hooks": 同 dcroom_read 的 hooks | null   // screen 是 setup 那一格時，做完那時候查到的掛勾：頁面換到最上面那一格（第 1 步做完後才查得到，不用等人按「重新檢查」）；null：留著原本那一份
  }
}
```

`dcroom_do` 最多等幾秒就回；`state` 還是 `running` 就每隔約 2 秒叫 `dcroom_job({ job: id })`（它自己最多等 20 秒才回）。頁面沒收到 `dcroom_do` 的回答時**不要重送**：叫 `dcroom_read({})`，看 `job`。

**時限只有一個，在伺服器。** 一件確定過的工作，整件最多 12 分鐘：每一步有自己的時限（下載 Python 那一段約 5 分鐘、兩種下載方式共用；移除 10 分鐘；啟動收件程式、搬常駐小程式各 4 分鐘；其他每一條 2 分鐘），但每一步只拿得到整件剩下的時間，剩不到 5 秒就不再開始新的一步。時間到的時候正在跑的那一步會被關掉，結果是 `ok: null`（不知道有沒有做成），不會重跑；要收回登記而時間已經到的時候不收回，`rollback.why` 會寫明，卡上留著 `leave-room`。照預設的時限，會改東西的那一步都拿得到自己完整的時限，被縮短的只會是最後那幾次查現況。頁面追一件工作追多久照 `job.followMs`（伺服器的時限加 30 秒），不要自己另外訂一個數字；`followMs` 沒有時才用頁面備用的那個（跟伺服器預設的一樣，750000）。

**做完的結果留到頁面說「顯示過了」為止。** 頁面把一件做完的工作的結果放上畫面之後，叫一次 `dcroom_job({ job: id, ack: true })`（不等、馬上回）。伺服器收到之前，每次 `dcroom_read({})` 的 `job` 都帶著那一件（`state: "done"` 和 `result`）：分頁在結果回來之前關掉、或頁面正在問進度時關掉，重開都看得到結果。對還在跑的工作說 `ack` 不算；別的對話說的回 `refused`；`ack` 不是 `true`／`false` 回 JSON-RPC `error`。同一個對話開始下一件工作時，上一件就不再帶。頁面同一個工作編號只顯示一次（重讀拿到已經顯示過的那一件，只再說一次 `ack`）。

`dcroom_job` 回 `refused`（伺服器不認得這件工作，例如面板的程式重開過）不代表那件事沒做：頁面要寫成「不知道有沒有做完」，並叫 `dcroom_read({})` 換上現況，不能留著舊卡讓人再按一次。

`dcroom_read({})` 的 `job` 帶回一件做完的工作時，`result.screen` 不是 setup 那一格的（移除、常駐小程式），頁面要停在那一格顯示結果，不要跳回設定。

`ok` 只說「這一次有沒有跑完」，現在卡在哪要看 `result.screen.card`。

## 4. 按鈕的 `name`

設定程式給的（名稱照它的，可能再增加；不認得的照 `kind` 處理即可）：`begin`、`handover`、`token-window`、`token-recheck`、`channel`、`channel-look`、`roster-look`、`roster-use`、`confirm-owner`、`check-second`、`check-6`、`check-7`、`start`、`wake-again`、`refresh-again`、`keep`、`repoint`、`switch-bot`、`relay-check`、`relay-ask-drop`、`relay-ask-keep`、`helper-off` 等 `helper-*`、`helper-confirm`、`helper-tidy`、`remove-confirm`、`remove-helper-move`、`remove-helper-stop`。

面板自己的：

| `name` | `kind` | 在哪 | 說明 |
|---|---|---|---|
| `get-python` | do | 第 1 步，沒有 Python | 下載討論室自己的 Python（長工作） |
| `switch-python` | do | 設定完成的卡，設定程式的回答帶 `python_own`（討論室用的是這台原本的 Python）時 | 換成討論室自己的 Python：這台有現成、檢查過的一份就用它，沒有才下載；`python.txt` 讀回來確認之後接著跑 `do repoint`（長工作）。同一張卡的 `notes` 多一則提醒，寫出現在用的是哪一份 |
| `link-guild` | do，`ask.field: "text"` | 第 2 步；第 5 步機器人還不在伺服器裡時（從頭建的那一邊） | 貼伺服器連結。第 5 步那一顆叫「改用這個伺服器」，不是主要按鈕：設定程式說「回第 2 步重貼伺服器的連結」，這一頁回不去，所以在這張卡上就能重貼 |
| `bot-made` | check | 第 3 步 | 「建好了」 |
| `use-channel` | do，`ask.field: "text"` | 第 6 步 | 用自己建的頻道（按鈕上寫「用這個頻道」），或貼上要用的「名冊」討論串（按鈕上寫「用貼上的這一串」：設定程式自己那一顆 `roster-use` 叫「用這個名冊」，同一張卡上不會有兩顆同名的按鈕） |
| `manager-toggle` | check | 第 5、7、8 步 | 兼跑常駐小程式的開關（知道現況時） |
| `manager-on`、`manager-off` | check | 第 5、7、8 步，還不知道現況時（實際上多半是第 7 步） | 明講的「兼跑」「不兼跑」兩顆 |
| `join-and-start` | do，`ask.field: "label"`（可不填） | 第 7 步；第 8 步是對另一個對話做的、而這個對話還沒登記時 | 登記這個對話 → 確認名冊 → 啟動收件程式 → 背景檢查 |
| `aim-here` | check | 第 8 步是對另一個對話做的、而這個對話也登記著 | 「改成測這個對話」：再查一次第 7 步，設定程式就把之後的叫醒測試改成對這個對話做 |
| `leave-room` | do | 第 7、8 步：名冊上有這個對話、卡的狀態不是好了或等一下、收件程式沒確認在跑 | 把這個對話退出登記。每次畫卡都從現況重算，按「重新檢查」之後也還在 |
| `open-status`、`open-manager` | view | 設定完成後 | 看狀態、常駐小程式 |
| `remove-this`、`remove-both`、`relay-keep`、`relay-drop` | view | 移除 | 只是換一種看法，不做事。設定檔裡有要你決定的機器人編號而還沒選時，卡上沒有 `remove-confirm`。已經選了「先搬常駐小程式再刪」時，`relay-*` 兩顆帶著那個選擇，不會悄悄變回「跟著停」 |

移除卡上 `kind: "view"` 的按鈕分三種選擇，頁面一種排一列：刪哪一邊（`remove-this`、`remove-both`）、機器人編號（`relay-*`）、常駐小程式怎麼辦（`remove-helper-*`）。每一種裡 `primary: true` 的是目前選的那一顆。

連結的 `which`：`discord`、`portal`、`invite`、`room`、`python`。網址只會是伺服器驗過固定開頭的 https 網址。`dcroom_open_url` 的 `opened`：請得動 Windows 時是 `ok: null`（`asked: true`；面板看不到瀏覽器有沒有真的開），請不動時是 `ok: false`（`asked: false`）。所以網址要同時顯示出來讓人複製。

## 5. 幾個一定要照做的地方

- **找哪一份 Python**（順序固定，只看這兩個地方，不找 Windows 登記的或 PATH 上的）：① `python.txt` 第一行是完整路徑、指到討論室 `python` 資料夾以外，那是這台原本的 Python（先裝了 Claude 那一邊、或以前用舊裝法設定過的電腦）：不是 Microsoft Store 版、檔案在、試跑回答 3.9 以上、要用的模組都在、回答的是它自己，就用它（`env.python.own`），不提下載、不改 `python.txt`。② 討論室自己下載的那一份（`<討論室>/python/<版本-代號>/`）：標記、版本、SHA-256 都要等於 pin。①不能用而②有：用②，並帶回 `env.python.noted`（掛勾還指著①，沒有因為面板能跑就當成好了）。兩個都沒有才給 `get-python`；①不能用時卡的 `say` 寫是哪一份不能用、下載後兩邊都會換，確認清單（`lines`）也多一行。每次「重新檢查」（`dcroom_read`）都重讀 `python.txt`。
- **沒有 Python**：`env.python.ok` 不是 `true`，`screen.locked` 是 `true`，卡上只有 `get-python`；大小、來源、要不要管理員、移除時會不會刪，在 `rows` 各一列。下載失敗時卡的 `say` 有原因，`notes` 有「把頁尾那一句（`paste`，`$dcroom-setup` 開頭）貼給 Codex」；可能是公司電腦擋住時，給 IT 的那句話在 `copy`（旁邊要有「複製」）。這時 `hooks.later` 有值（掛勾還查不到）。這時看狀態、常駐小程式、移除那三格：卡的 `say` 說設定程式跑不起來、所以看不到什麼、要下載 Python 按「回設定」；那三格沒有下載的按鈕，所以不照搬「要幫你下載嗎？」，也不放「貼給 Codex」那一則。
- **換 Python**（`switch-python`、`repoint`）：`python.txt` 只管掛勾；開機捷徑、排程和正在跑的收件程式各自記著當初那一份，由設定程式的 `do repoint --side codex` 換（兩邊一起；只動設定自己放、還是原樣的，不新建；一邊的收件程式起來了才換下一邊）。面板要守的：① `private-python` 回 `note_busy`（`python.txt` 正被使用）不算換好：`result.ok: null`、`pending: true`，不跑 `do repoint`（第 1 步的 `get-python` 遇到也回 `pending`）。② 設定程式說換好了，面板自己讀回 `python.txt`：第一行不是討論室 `python` 資料夾裡、標記對得上的那一份，就算沒做成，不跑 `do repoint`。③ `do repoint` 回 `waiting`（有幾處還沒換完）是 `ok: null`、`pending: true`；`done` 才是 `ok: true`；其他是 `false`。每一處的結果都在 `say` 那一句裡。④ 設定完成的回答帶 `python_left`（`[[哪一處, 怎麼了], …]`）時，卡的 `groups` 多一組「還沒跟著換到新的 Python 的地方」，按鈕照設定程式給的 `action`：只有 Python 沒跟上時是 `repoint`（面板叫 `how: "repoint"`，不走一般的 `backend`：那條路會把 `waiting` 算成做好了）；這一邊的收件程式同時還是更新前的舊版時，設定程式給的是「再啟動一次」（那一次啟動也會換 Python），面板照給。⑤ 讀回 `python.txt` 是照磁碟上實際的位置認（`realpath`），不照文字認：帳號名稱有中文時設定程式寫的是 8.3 短名。⑥ 這次呼叫剩的時間不到設定程式換完要的時間（`T.helper` 加 `T.spare`）時，不跑 `do repoint`：`ok: null`、`pending: true`，說按「把這幾處也換過去」接著換（做到一半被時限結束掉，收件程式可能停著沒起來）。`do repoint` 的回答帶 `stay: true`：它是給人讀的結果。被設定請去結束、還沒啟動回來的收件程式也列在 `python_left`（「被請去結束之後還沒啟動回來」），按鈕一樣是 `repoint`。
- **掛勾卡**：`trusted` 和 `enabled` 分開畫成兩列，各自三態；`enabled.ok === null` 時照 `why` 顯示（例如「本專案未確認：…」），不要畫成正常。`hooks.note` 要顯示。`enabled.ok === false` 時 `why` 用白話說是哪一種掛勾（例如「回合結束後待命」）和去 Codex 哪裡看；第 8 步在等叫醒而掛勾有問題時，卡的 `notes` 會多一則指回這一格。`trusted` 和 `enabled` 帶 `raw` 時（設定程式看得了專案資料夾，卻問不到 Codex 或讀不懂它的回答：`raw` 是它說的原因），頁面收在那一列的「詳細」裡。伺服器怎麼從設定程式的欄位算出這兩格，見 §6。`dcroom_check` 的回答和工作結果帶的 `hooks` 不是 `null` 時，這一格換成那一份（§2、§3）。
- **第 7 步**：`join-and-start` 失敗時，只有「這一次新加、之後沒被別人改過」的登記才會自動收回；`result.rollback` 說有沒有收回、為什麼。對話本來就登記著的，永遠不會被收回。登記留著而收件程式沒確認在跑時，卡上會多一個 `leave-room` 按鈕和一則提醒（條件見 §4；不是只在失敗的那一張結果上）。沒填名牌時，登記那一條（只有它）在這個對話的專案資料夾跑，名牌照專案資料夾的名字取，跟在對話裡說「加入 Discord」一樣；沒收到專案資料夾就在家目錄跑，確認清單會寫明名牌照家目錄的名字。結果那一句（`result.say`）用設定程式的原話，只把裡面叫人按的啟動按鈕換成做完後那張卡上真的有的那一顆（登記收回、卡回到第 7 步時是「登記並啟動」）。
- **第 8 步**：`todo` 和 `notes` 跟著現況走。還沒啟動：叫人按啟動；收件程式在跑、叫醒測試還沒送出：`notes` 請使用者在對話送一句話（這一輪結束後叫醒測試才會送出）；測試已經送出：只叫人讓對話閒著等，不再叫人送話；卡住了：`todo` 是空的，照 `say`。照樣顯示。
  - **對另一個對話做的**：設定程式的第 8 步對的是第 7 步登記的那個對話（回答的 `facts.session`）。它不是開這一頁的對話、而且還在名冊上時，`todo` 和 `notes` 寫明是哪一個對話（名牌）、話要到那個對話送，不叫人「在這個對話」送話。這個對話還沒登記：卡上多一顆 `join-and-start`；這個對話也登記著：多一顆 `aim-here`。那個對話已經不在名冊上時照設定程式自己的話（它會說「先做第 7 步」）。
- **啟動收件程式（或常駐小程式）的結果**：三件事分開，各有自己的列，不要併成一句（伺服器怎麼從設定程式的欄位寫出這些字，見 §6）：
  - 試過的方式，一步一列：「啟動時試過（收件程式）：工作排程器」→「這一步帶起來了」／「這一步沒有帶起來」／「已經送出，那時候還沒看到它起來（不算失敗）」。最後那一種**不是失敗**，不要畫成紅的。
  - 「收件程式這次的啟動方式（不代表已經起來）」：只是走了哪一條路。有沒有起來看「收件程式」那一列和卡的狀態。值裡有「直接啟動」時，頁面把這一列標成提醒。
  - 「收件程式停了之後：…」幾列（直接啟動時才有）：排程會不會叫它起來、下次登入 Windows 會不會自己啟動、（常駐小程式）Codex 的收件程式會不會叫它起來。都是現在查到的，不是保證。
  - 在 Codex 底下直接啟動、或看不出是誰帶起來的時候，`notes` 有一句設定程式照現況寫的話，照樣顯示；面板自己不保證它會回來，也不叫人去按卡上沒有的按鈕。
  - 啟動還在等或卡住時，沒成的那幾步的原始原因在卡的 `raw`（和工作結果的 `raw`），收在「詳細」裡。
  - 「啟動」回的是「等一下」又帶著啟動的按鈕：這一次什麼都沒啟動（別的安裝、搬移或啟動佔著，或上一個還沒停）。算沒做成（`ok: false`），設定程式說的原因在 `say` 和 `raw`；不等它起來（不跑背景檢查），卡照現況畫。`join-and-start` 遇到時照失敗處理（這一次新加的登記收回）。
  - 這幾列、這一句和原始原因是啟動那一次問到的，伺服器記在這個對話上，第 8 步和「設定完成」的卡每次重畫都帶著，直到設定程式說收件程式停了、再啟動一次、或退出登記；卡的狀態變成「好了」之後，原始原因不再顯示。
- **金鑰視窗開著**（第 4 步、等一下）：卡上沒有按鈕，`notes` 說去工作列找那個視窗、多久會自己關。
- **上一個動作的結果**：結果是跟著某一張卡報的。使用者按「重新檢查」、按別的按鈕，或自動檢查回來的卡步驟或狀態變了，就把結果收掉；卡換了（`rev` 不同）而結果還留著時，不要再把結果裡那句 `say` 接在後面。
- **一開始連不上**（`ui/initialize` 失敗或太久沒回）：頁面照常畫標題列的「重新檢查」和頁尾那句「貼給 Codex」，「重新檢查」先再連一次。
- **出錯時的字**：主要那一句只用白話（「這一次沒有查成」「等太久沒有回答」）；主機或程式給的原始訊息（多半是英文）收在「詳細」裡。
- **右上角的時間**：頁面最後一次收到畫面的時間（哪一格重讀都更新），不是只看 `now`。在「看這台的狀態」按「重新檢查」時，設定那一格也要重讀（環境那一格才不會是舊的）。
- **測試模式**：`env.test` 是 `true` 時，頁面要在摺疊外顯示「測試用的替身在跑」；伺服器也會在每張卡的 `notes` 加同一句。
- **移除**：`remove-confirm` 做完後，卡的 `poll` 是 `{ step: "plugin-out" }`，最多輪詢 3 分鐘。這段時間按「重新檢查」拿到的還是這張進度卡。背景那一段每次問回來，「進度」那幾列和 `say` 裡講同一列的那一段一起換（做完那一句是「進度」每一列串起來的），不會「進度」寫拿掉了、`say` 還寫在背景拿。設定程式又說一次卡上已經列著的「要你做的事」（同一個標籤）時，不重複列，也不把「好了」的卡改成「卡住了」；卡上沒有的才加進去、變成「卡住了」。

## 6. 伺服器怎麼叫設定程式、怎麼讀它的回答

這一節是給改 `server.mjs` 和 `plugin/plugin_setup.py` 的人對的（頁面不用管）。`real.mjs` 拿真的設定程式核對這裡寫的欄位名稱。

**怎麼叫**

- 設定程式：`<討論室的 Python> -I -B <外掛>/lib/plugin_setup.py …`，在家目錄跑。**每一次**都帶環境變數 `AI_ROOM_SETUP_FRONT=panel`（設定程式看到它，Codex 這一邊的話就說「設定面板」，不說「Codex 對話」）；不帶 `CODEX_THREAD_ID`。這個變數只給設定程式：登記、退出登記、下載和開網址的程式都不帶，Codex 那邊剛好有同名的變數也不往下傳。
- 登記、退出登記：`<討論室的 Python> -I -B <討論室>/ai_room_codex.py join-room [--label=…]`／`leave-room`，只有這兩條帶 `CODEX_THREAD_ID`。`join-room` 在這個對話的專案資料夾跑（沒填名牌時，共用程式照工作資料夾的名字取名牌）。`-I` 讓 Python 不從工作資料夾、`PYTHONPATH` 和使用者的 site-packages 載入模組：專案資料夾是別人的內容，裡面放一個 `json.py` 也不會被載入（`real.mjs` 的 B 段用真的 Python 驗）。
- 「啟動收件程式」（`do start`）比以前久：排程那一步最多 8 秒、開捷徑那一步 10 秒、確認 8 秒，加起來約多 26 秒。伺服器給它 4 分鐘，夠用。

**啟動的欄位（`start_facts`）**

| 設定程式的欄位 | 面板怎麼說 |
|---|---|
| `start_tried[]`：`{what: "program"\|"helper", side, by: "task"\|"shell"\|"direct", result, why, pid, up}` | 一步一列。`result: "yes"`（這一步自己的程序握著鎖）→「這一步帶起來了」；`"no"` →「這一步沒有帶起來」，`up` 是 `"yes"` 時寫「不是這一步帶起來的（那時候程式已經在跑）」；`"unknown"` **不是失敗** →「已經送出，那時候還沒看到它起來（不算失敗）」，`up` 是 `"yes"` 時寫「程式在跑，看不出是不是這一步帶起來的（不算失敗）」 |
| `started_by`、`helper_started_by`：`"task"\|"shell"\|"direct"\|"unknown"`，或沒有 | 只是路線：`task`、`direct` 說的可能是還沒起來的程式。列名寫明「不代表已經起來」；有沒有起來看 `start_tried` 的 `"yes"` 和回答的 `state` |
| `started_say` | `direct`、`unknown` 時設定程式照現況寫的那一句，原樣放進 `notes`。沒有這一句而是 `direct` 時，面板只說 Codex 關掉它會跟著停，會不會回來請人看「停了之後」那幾列（沒有那幾列就說不能確定） |
| `comes_back`：`{task: "yes"\|"no"\|"unknown", shortcut: "yes"\|"no"\|"other"\|"unknown", collector?: "yes"\|"no"\|"unknown"}` | 一項一列。`shortcut: "other"`：那個捷徑啟動的是另一個程式，寫「不會啟動這一個」。`collector` 只有 Codex 這一邊的常駐小程式有；有它，這幾列說的就是常駐小程式 |
| `raw` | 回答是卡住或等一下時，沒成的那幾步的原因（最多 600 字）。放在卡和工作結果的 `raw` |

**掛勾的欄位**（`status`、`room-status` 帶 `--project-dir` 才是這個專案的）

| 設定程式的欄位 | 面板怎麼說 |
|---|---|
| `codex_hooks`：每個掛勾一個字 | 「詳細」裡每個掛勾一項（`events`）。`missing` 寫「這個專案沒有載入它」 |
| `codex_hooks_enabled`：`"yes"\|"no"\|"unknown"\|"missing"` | `enabled`。`"no"`：那一個掛勾被關掉了。`"missing"` 要**跟信任一起看**：信任查得到（`trusted`、`untrusted`、`modified`），是這個專案把掛勾（或這個外掛）關掉了；信任也是 `"missing"`，是 Codex 裡根本沒有這些掛勾；信任是 `"unknown"`，寫明分不出是哪一種。三種都是 `ok: false` |
| `codex_hooks_trust`：`"trusted"\|"untrusted"\|"modified"\|"unknown"\|"missing"` | `trusted`。專案沒有列出掛勾時，設定程式改問 Codex 自己的設定資料夾。全部 `"missing"`：`ok: null`（Codex 裡找不到，沒有信任狀態可看） |
| `codex_hooks_project`：`{path, given, found, why}` | `given` 和 `found` 都是 `true` 才算看了這個專案。`why` 在 `found` 是 `true` 時也可能有字（資料夾看得了、Codex 問不到）：放進 `trusted`、`enabled` 的 `raw` |

## 7. 測試用

`node tests/codex_panel/drive.mjs`（不用 Python、不連網）。它在臨時資料夾組一份外掛，`panel/page.html` 用 `codex/panel/page.html`（還沒有就放一個空殼）。環境變數 `DCROOM_PANEL_TEST`（JSON）只給測試用：把伺服器要啟動的每個程式換成替身，`env.test` 會是 `true`，每張卡的 `notes` 和頁面都會寫明這是替身。`node tests/codex_panel/host.mjs` 用不開視窗的 Chrome 測頁面（照 `drive.mjs` 開頭的做法起伺服器）；`--serve` 開著給人看，按 Ctrl+C 結束時會刪掉臨時資料夾。

`node tests/codex_panel/real.mjs [--python=<python.exe>]` 把伺服器接上**真的** `plugin/plugin_setup.py`（要這台有 Python 3.9 以上；找不到就算沒過，並寫明沒有測）。全程不連網、不碰真的討論室和 Codex：家目錄、討論室（`AI_ROOM_HOME`）、`APPDATA`、`LOCALAPPDATA`、`TEMP` 都在臨時資料夾，Codex 的設定資料夾由外掛的位置推出來；討論室的 Python 旁邊有一份守門程式，真的設定程式想啟動別的程式、在臨時資料夾外面寫檔、連網，都會被擋下並記下來。它看：設定那一格、第 1 步的檢查、「開始設定」從列出到做完、有和沒有專案資料夾時的掛勾、狀態那一格；伺服器讀的每個欄位名稱，真的設定程式是不是那樣寫的；每一次有沒有帶 `AI_ROOM_SETUP_FRONT=panel`；登記那一行會不會從專案資料夾載入程式。替身的回答（`fake_backend.mjs` 的劇本）改了形狀時，先跑這一支對一次。
