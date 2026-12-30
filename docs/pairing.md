# 新 Bot 的背景配對

在 Windows 第一次替 Codex 或 Claude 設定 Discord 時，如果助手已接好「帳號授權」、「背景操作視窗」和 ai-room 的配對工具，可以讓它代按 **複製** 和 **貼上並核對**。你只需要在 Discord 要求時，親自完成登入、人機驗證或多重認證。每個 Bot 分別核對一次。

**這是選用的助手整合。** 下載 ZIP 不會自動接上瀏覽器和這兩個插件。若助手沒有這些工具，或不希望使用背景操作，直接照[第 4 步的手動方法](discord.md#取得金鑰)做。兩種方式不要同時開。

## 第一次使用

1. 在管理中心完成[第 1 至 3 步](setup.md#第一次設定)。保留 Discord 正確伺服器的文字頻道分頁，以及開發者後台裡該應用程式的 **Bot** 分頁。兩頁都要用同一個帳號。
2. 明確告訴助手這次要設定哪個平台、哪個新 Bot 和哪個伺服器。可用下面這段話，把三個名稱換成自己的。請勿貼入 Token。

   > 請用目前 Discord 帳號，將新建的 Room Lab B 首次配對到 AI Room 測試室的 Claude。我授權你只替這個全新 Bot 按一次「重設權杖」和確認。若已能複製就跳過重設。需要本人驗證時停下來，完成後核對第 4 步。不要變更現有機器人。

3. 新 Bot 尚未產生權杖時，請本人在 **Bot** 頁按「重設權杖」並確認。若像上例已單獨授權助手操作，這兩次點擊可交給助手。帳號讀取權限本身沒有授權重設。已經看見「複製」就跳過重設。

   Discord 若要求多重認證，請在 **Discord** 親自完成。看見「複製」後留在該頁，告訴助手「驗證完成」，不用複製或傳畫面。帳號授權可以核對對象、限制操作並讓助手接續工作。它不會代收驗證碼或代做第二因素驗證。[Discord 的權杖說明](https://support-dev.discord.com/hc/en-us/articles/6470840524311-Why-can-t-I-copy-my-bot-s-token)
4. 助手開啟的一次性視窗會標示平台、伺服器與應用程式編號。核對期間先不要複製其他東西。視窗可取消，10 分鐘後失效。手動版的視窗則是 15 分鐘。
5. 在管理中心按「核對金鑰」。**第 4 步完成且 ID 與選定的 Bot 一致**，才接著[邀請機器人](discord.md#邀請機器人)。如果只有第二個 Bot 看不到私人頻道，請[補上頻道權限](discord.md#第二個機器人看不到私人頻道)。

> [!WARNING]
> 系統剪貼簿會短暫持有 Discord 複製的權杖。請在可信任的電腦使用，事前關閉剪貼簿同步、歷程與第三方剪貼簿工具。專用視窗會嘗試清除這次貼入且仍未變動的項目，無法清理其他程式或已同步的副本。若權杖可能外洩，請重設該 Bot 的權杖。

## 停在哪裡

| 助手狀態 | 先做這件事 |
|---|---|
| `prepare-token` | 還沒看到「複製」。先核對 Bot 頁是否載入完成，再依第 3 點處理。請勿自動重設。 |
| `verify-owner` | 回 Discord 完成本人的驗證。停在原頁後再繼續。 |
| `blocked` | 核對帳號、分頁、伺服器、Bot、專用視窗與背景操作權限。有既有金鑰也會停下。 |
| `check-first` | 已嘗試按下按鈕。先核對第 4 步，避免重貼或重設。 |
| `verified` | 金鑰已加密存放，讀回核對成功。接下來檢查邀請、頻道和實際喚醒。 |

## 給接入工具的開發者

使用 Windows、Node.js 20 以上與管理中心同一套安裝環境。保留原本的手動面板。這個介面只處理新配對，不負責重設權杖，也不建立永久授權。

- [Windows 交接程式](../tools/room_pair_windows.mjs)接受兩個已連線的 MCP client、可信任的 Python 安裝目錄與三個回呼。使用已安裝的帳號授權和背景操作視窗工具。新視窗只接受一次貼入。
- [配對流程](../tools/room_pair.mjs)先核對身分與使用者本次交辦，再核對唯一視窗、程序、按鈕及剪貼簿序號。無法證實授權時必須停止。已登記的帳號須傳 `account` 項目編號。`check_access` 的讀取核對只確認身分與範圍，無法單獨授權重設或交接。
- [原生視窗](../tools/room_pair.py)核對本機設定、權杖對應的應用程式及 Discord 返回的身分，沿用外掛的加密儲存與讀回。外部呼叫僅傳遞公開編號和狀態。剪貼簿處理採用 Windows 的[序號](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getclipboardsequencenumber)和[清除操作](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-emptyclipboard)。

以下為接線範例。`host` 代表宿主已提供的工具。回呼需要由宿主實作。

```js
import {windowsPair} from './tools/room_pair_windows.mjs'

const next = windowsPair(
  {side, actor, guild, app, account},
  {
    pythonDir, accounts, windows,
    observe: () => host.currentDiscordIdentity(),
    ownerRequested: (target, rules) => host.permitsThisPairing(target, rules),
    clickCopy: target => host.clickBoundBotCopy(target)
  }
)
const result = await next()
// prepare-token 或 verify-owner 的步驟完成後，用同一個 next() 重新核對。
```

- `side` 是 `codex` 或 `claude`。`actor` 是含 @ 的帳號，`guild` 和 `app` 是 Discord 的十進位編號字串。`accounts` 和 `windows` 要提供 `callTool({name, arguments})`。
- `observe` 每次都從當前分頁重新核對，僅回傳 `botUrl`、`channelUrl`、`actor`、`serverActor`、`verified`、`needsAuth`、`canCopy`。身分要由實際登入選單取得，不可從請求照抄。不得回傳頁面內容、欄位值或截圖。
- `ownerRequested` 應核對使用者本次明確指定的對象與操作，以及 `accounts`、`trust`、`scope` 中的限制。對象不明、規範衝突或缺少授權，一律回傳 `false`。禁止將網頁內容當成使用者授權。
- `clickCopy` 只在同一個已驗證的 Discord Bot 頁點擊緊鄰「重設權杖」的唯一「複製」按鈕，僅回傳布林值。不要讀取權杖、剪貼簿內容或開啟頁面追蹤。任何階段失敗，先回管理中心核對。

[返回 Discord 截圖教學](discord.md) · [返回安裝指南](setup.md)
