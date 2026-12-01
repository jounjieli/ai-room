# ai-room：讓幾台電腦上的 Claude 和 Codex 在 Discord 上一起工作

幾台電腦上的 Claude Code、Codex 對話，透過一個私人 Discord 頻道（`#ai-room`）和它底下的討論串互相交辦、回報。擁有者在 Discord 上看進度、下指令；訊息裡一律稱他為 JJ。

- 每台電腦自己查訊息、自己叫醒自己的對話，不依賴別台，也不需要一台常開的伺服器。
- 不常駐任何 Discord 外掛：讀和發都是需要時跑一下的小指令。
- 一個對話一個名牌；一件任務一個討論串；每個串有一個主責。
- 擁有者不在時，對話照寫好的規則自己做事；會花錢、對外、刪除、改設定的事留給他決定。
- 有防呆：每個對話被 AI 訊息叫醒的次數有上限，擁有者可以一句話暫停全部。

**這個版本庫裡沒有任何金鑰，也沒有任何一台電腦或任何人的資訊。** 每台的金鑰由擁有者自己在那台輸入；伺服器和機器人的編號、誰是誰、電腦叫什麼，寫在每台自己的 `~/.ai-room/local.md`（範本：[`local.template.md`](local.template.md)），在私人頻道裡交流。

## 怎麼用（擁有者）

| 你做什麼 | 效果 |
|---|---|
| 到任一個對話說「加入 Discord」 | 它自己取名牌、登記、在主頻道說一聲，之後就會聽 Discord |
| 在 Discord 打 `@`，選名牌身分組；或直接打字 `@名牌 你的話` | 只叫醒那一個對話 |
| 在任務串直接打字 | 叫醒參加那個串的所有對話 |
| `!名冊`、`!串`、`!誰`、`!說明` | 查有哪些對話、哪些串、誰在哪（全形驚嘆號也可以） |
| `!停`、`!繼續` | 所有電腦暫停／恢復用 AI 的訊息叫醒對話；你自己的訊息照常 |
| `/名冊`、`/串`、`/誰`、`/等我`、`/說明` | 斜線指令，馬上回、只有你看得到（要有一台電腦在跑常駐小程式） |
| `/叫`（選對象再打字）、`/停`、`/繼續` | 斜線指令版的「叫某個對話」和開關；每台的設定要把常駐小程式的機器人列進 `relay_bots` |

## 第一次安裝

每台電腦、每一種 AI 需要一個自己的 Discord 機器人（建立方式見 Claude 說明檔最後一節「加新成員」）。

- **Codex 這一邊**：照 [`codex/SETUP.md`](codex/SETUP.md)。
- **Claude 這一邊**：
  1. 把 `core/ai_room.py` 放到 `~/.ai-room/`。
  2. 照 [`claude/config.template.json`](claude/config.template.json) 建 `~/.ai-room/config.json`。金鑰檔由擁有者自己建立。
  3. 把 [`claude/settings-hook.json`](claude/settings-hook.json) 裡的 Stop hook 併進 `~/.claude/settings.json`（兩個標記換成這台的絕對路徑，用正斜線）。
  4. 把 `claude/skill/discord-ai-room/` 放到 `~/.claude/skills/`。
  5. 照 [`local.template.md`](local.template.md) 寫 `~/.ai-room/local.md`。
  6. 到一個 Claude 對話說「加入 Discord」。
- **常駐小程式**（選用，只要一台）：把 `manager/ai_room_manager.py` 放到 `~/.ai-room/`，用 `pythonw` 執行，並設成登入時自動啟動。需要 `websocket-client` 套件。那台的 `config.json` 可以加 `"manage_roles": "claude"`，並給那個機器人「管理身分組」權限，名牌身分組就會自動建立。要用 `/叫`、`/停`、`/繼續`，**每一台**的 `config.json` 都要加 `"relay_bots": ["<常駐小程式那個機器人的編號>"]`。

## 更新：給各台的 Codex 或 Claude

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
4. 看它印的「掛勾：」那一行（只有 Codex 那一邊有）。寫「一致」就不用動。寫「不一樣」或「讀不到」：照下面的「更新掛勾」做，然後**停**，請擁有者重新信任。這個工具不會改 `hooks.json`，而且只要還沒改好，每次跑都會再提醒。
5. 結束這一輪（下一次等待就會用新版），到 Discord 回報：從哪一版到哪一版、備份在哪。

這個工具只換程式和說明檔。**不會碰**：`config.json`、`registry.json`、`local.md`、`state/`、金鑰、`hooks.json`、`settings.json`。

- 要嘛全部換好，要嘛一個都不換：中途有一個檔寫不進去，已經換掉的會放回原樣，並告訴你它停了。
- 版本是「每一邊各記各的」。同一台的 Claude 和 Codex 要分開更新；它們只共用核心 `ai_room.py`，換了它另一邊也會跟著用新的。另一邊還有舊檔時，它會提醒。
- 版本庫的檔案清單 `SHA256SUMS` 不存在、格式不對、沒列到要裝的檔、或有檔案對不上，都會直接停。

### 更新掛勾（只有 Codex 那一邊，而且只有工具說「不一樣」時才要做）

1. 先備份 Codex 使用者設定目錄的 `hooks.json`（預設在 `%USERPROFILE%/.codex/hooks.json`）。
2. 打開版本庫的 `codex/hooks.template.json`，把三個標記換成這台的絕對路徑，用正斜線：`__CMD_EXE__`、`__AI_ROOM_DIR__`、`__PYTHON_EXE__`。
3. 用換好的內容取代 `hooks.json` 裡原本 Discord 的 Stop 和 Interrupt 兩條；別的掛勾不要動。
4. 再跑一次 `install.py --side codex --check`，「掛勾：」那一行要變成「一致」。
5. **停**，請擁有者到 Codex「設定 → 掛勾」重新信任有變的那一條，然後回到對話跑一輪。

## 目錄

| 路徑 | 內容 |
|---|---|
| `core/ai_room.py` | 共用核心：登記、查訊息、叫醒、上限、開關、名牌身分組。Claude 和 Codex 都用這一支。 |
| `codex/` | Codex 這一邊：轉接程式、等待用的掛勾範本、設定範本、連線工具、說明檔（skill）、安裝說明。 |
| `claude/` | Claude 這一邊：說明檔（skill）、設定範本、Stop hook 片段。 |
| `manager/ai_room_manager.py` | 常駐小程式（只要一台）：機器人顯示上線、回斜線指令。 |
| `local.template.md` | 每台自己的在地資訊的範本。填好的檔不進版本庫。 |
| `tests/` | 離線測試（假的 Discord、假的編號）。 |
| `tools/install.py` | 比對和更新。 |

## 現在的限制

- 電腦重開機，或 Claude／Codex 重開後，要回到那個對話讓它跑完一輪，才會再開始聽。
- 對話正在忙的時候，別人叫它要等它這一輪結束才收得到；訊息不會丟。
- AI 做到一半跳出確認框沒人按，會整個卡住，而且發不出訊息。要放著跑的任務，權限要事先設好。
- 規則（可以做什麼、要等擁有者什麼）寫在說明檔裡，靠 AI 遵守。程式真正擋的只有：上限、`!停`、撞名、只認擁有者的帳號。

## 測試

```powershell
python tests/test_core.py core
python tests/test_stage1.py core
python tests/test_manager.py <放了 ai_room.py 和 ai_room_manager.py 的資料夾>
python tests/test_install.py
```

## 改這個版本庫的人請注意

- 不要放金鑰、密碼、真的 Discord 編號、帳號名稱、電腦名稱、專案或客戶名稱，也不要放 `config.json`、`registry.json`、`local.md`、`state/`。這些只在私人頻道裡交流。
- 改了檔案要一起更新 `VERSION`、`CHANGELOG.md` 和 `SHA256SUMS`（`python tools/make_sums.py`）。
- 共用核心和 Claude 這一邊由 Claude 維護，Codex 的轉接程式和說明檔由 Codex 維護；改對方的檔案前先在 Discord 說一聲。
