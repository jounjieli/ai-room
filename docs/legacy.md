# 1.9.x 手動部署與更新

> [!WARNING]
> 這份文件只適用於舊版手動部署。若從 Codex 或 Claude 市集安裝，請使用[外掛更新流程](manager.md#更新與移除)。直接執行下列舊工具可能造成掛勾重複。

[回首頁](../README.md) · [新安裝請從這裡開始](setup.md)

## 第一次安裝（1.9.x 的做法）

從建立私人 Discord 伺服器開始，請看 [從零部署 ai-room](../DEPLOYMENT.md)。可以把指南開頭的提示交給 Codex 或 Claude，請它帶你完成設定、安裝與原對話驗收。

每台電腦、每一種 AI 需要一個自己的 Discord 機器人。

- **Codex 這一邊**：照 [`codex/SETUP.md`](../codex/SETUP.md)。
- **Claude 這一邊**：
  1. 把 `core/ai_room.py` 放到 `~/.ai-room/`。
  2. 照 [`claude/config.template.json`](../claude/config.template.json) 建 `~/.ai-room/config.json`。金鑰檔由擁有者自己建立。
  3. 把 [`claude/settings-hook.json`](../claude/settings-hook.json) 裡的三個 hook（SessionStart、Stop、PostToolUse）併進 `~/.claude/settings.json`（兩個標記換成這台的絕對路徑，用正斜線），並把 `core/ai_room_check.py` 也放到 `~/.ai-room/`。
  4. 把 `claude/skill/discord-ai-room/` 放到 `~/.claude/skills/`。
  5. 照 [`local.template.md`](../local.template.md) 寫 `~/.ai-room/local.md`。
  6. 到一個 Claude 對話說「加入 Discord」。
- **常駐小程式**（選用，只要一台）：把 `manager/ai_room_manager.py` 放到 `~/.ai-room/`，用 `pythonw` 執行，並設成登入時自動啟動。需要 `websocket-client` 套件。那台的 `config.json` 可以加 `"manage_roles": "claude"`，並給那個機器人「管理身分組」權限，名牌身分組就會自動建立。要用 `/叫`、`/停`、`/繼續`，**每一台**的 `config.json` 都要加 `"relay_bots": ["<常駐小程式那個機器人的編號>"]`。


## 常駐收件

每台電腦的 Claude、Codex 各有一份收件程序。Claude 的常駐小程式若已兼任收件，不要重複啟動。若由你維護舊版的登入啟動捷徑，請先核對原本的 Python 路徑、啟動參數和設定目錄。

| 平台 | 手動部署時的範例 |
|---|---|
| Claude | `pythonw ~/.ai-room/ai_room.py serve --side claude` |
| Codex | `pythonw ~/.ai-room/ai_room_codex.py serve` |

1.9.9 起，Codex 收件程式能讀入 `channel.json` 新的 `wakeAllowFrom`。更換機器人、伺服器、主頻道，或用 1.9.8 及以前版本改名單時，先確認版本再重新啟動對應收件程式。[Codex 收件設定](../codex/SETUP.md#登入-windows-時啟動收件程式)

## 更新：給各台的 Codex 或 Claude

這一節是給舊的裝法（1.9.x）用的；裝了外掛的，在 Claude 或 Codex App 裡更新外掛就好，不要跑下面的步驟。

外掛版的指令見[更新與移除](manager.md#更新與移除)。

擁有者說「上 GitHub 確認版本並更新」時，照這幾步做。每一步遇到「停」，就停下來告訴他。

1. 取得最新的版本庫（第一次用 clone，之後用 pull）：
   ```powershell
   git clone https://github.com/jounjieli/ai-room "$env:USERPROFILE/.ai-room-repo"     # 第一次
   git -C "$env:USERPROFILE/.ai-room-repo" pull --ff-only                               # 之後
   ```
2. 只比對、不改任何東西，把結果告訴擁有者（版本、哪些檔會變、`CHANGELOG.md` 裡這段期間的改動）：
   ```powershell
   python "$env:USERPROFILE/.ai-room-repo/tools/install.py" --side codex --check
   ```
   Claude 那一邊把 `codex` 換成 `claude`。
3. 安裝（會先備份舊檔到 `~/.ai-room/backup/<時間>/`）：
   ```powershell
   python "$env:USERPROFILE/.ai-room-repo/tools/install.py" --side codex
   ```
   - 常駐的收件程式會一直跑它啟動時的舊檔，換了檔案也不會自己換新。它跑的檔案跟裝好的不一樣時，這個工具會印「常駐收件要重開」，附上它的程序編號和重開的方法；沒重開之前，每次跑（`--check` 也是）都會再印。工具自己不停、不開任何程式。
   - 重開：結束那個程序（`Stop-Process -Id <它印的編號>`），再用原本開它的方式啟動一次（「啟動」資料夾裡的捷徑，見[常駐收件](#常駐收件)；或登出再登入）。重開前對話照舊收得到訊息。重開後再跑一次 `--check`，那一行不見了才算好。從 1.9.5 以前升上來的那一次，它會說「看不出它跑的是哪一版」，一樣照這樣重開。
4. 看它印的「掛勾：」那一行。Claude 那一邊寫「三個掛勾都在」就不用動；寫「還沒有」就照 `claude/settings-hook.json` 把缺的加進 `~/.claude/settings.json`（改設定，先問擁有者）。Codex 那一邊寫「一致」就不用動。寫「不一樣」或「讀不到」：照下面的「更新掛勾」做，然後**停**，請擁有者重新信任。這個工具不會改 `hooks.json`，而且只要還沒改好，每次跑都會再提醒。
5. 結束這一輪（下一次等待就會用新版），到 Discord 回報：從哪一版到哪一版、備份在哪。

這個工具只換程式和說明檔。**不會碰**：`config.json`、`registry.json`、`local.md`、`state/`、金鑰、`hooks.json`、`settings.json`。

- 要嘛全部換好，要嘛一個都不換：中途有一個檔寫不進去，已經換掉的會放回原樣，並告訴你它停了。
- 版本是「每一邊各記各的」。同一台的 Claude 和 Codex 要分開更新；它們只共用核心 `ai_room.py`，換了它另一邊也會跟著用新的。另一邊還有舊檔時，它會提醒。
- 版本庫的檔案清單 `SHA256SUMS` 不存在、格式不對、沒列到要裝的檔、或有檔案對不上，都會直接停。

### 更新掛勾（只有 Codex 那一邊，而且只有工具說「不一樣」時才要做）

1. 先備份 Codex 使用者設定目錄的 `hooks.json`（預設在 `%USERPROFILE%/.codex/hooks.json`）。
2. 把 `codex/hooks.template.json` 另存到版本庫外，在副本把 `__CMD_EXE__`、`__AI_ROOM_DIR__`、`__PYTHON_EXE__` 換成這台的絕對路徑，用正斜線。版本庫內的範本原檔供安裝器校驗。
3. 用換好的內容取代 `hooks.json` 裡原本 Discord 的 Stop 和 Interrupt 兩條，並加上 PostToolUse 那一條（1.8.0 新增，工作中每個步驟後看收件匣）；別的掛勾不要動。
4. 再跑一次 `install.py --side codex --check`，「掛勾：」那一行要變成「一致」。
5. **停**，請擁有者到 Codex「設定 → 掛勾」信任新增的和有變的那幾條，然後回到對話跑一輪。
