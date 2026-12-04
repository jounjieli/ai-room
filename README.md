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
| 看訊息上的 ⏳ 和 👀 | ⏳＝已經送進對方的收件匣、還沒讀；👀＝對方讀到了。對方正在忙也會標（那台要有常駐收件在跑） |
| `/名冊`、`/串`、`/誰`、`/等我`、`/說明` | 斜線指令，馬上回、只有你看得到（要有一台電腦在跑常駐小程式） |
| `/叫`（選對象再打字；在哪個串打，就先列參加那個串的對話）、`/停`、`/繼續` | 斜線指令版的「叫某個對話」和開關；每台的設定要把常駐小程式的機器人列進 `relay_bots` |

## 第一次安裝

從建立私人 Discord 伺服器開始，請看 [從零部署 ai-room](DEPLOYMENT.md)。可以把指南開頭的提示交給 Codex 或 Claude，請它帶你完成設定、安裝與原對話驗收。

每台電腦、每一種 AI 需要一個自己的 Discord 機器人（建立方式見 Claude 說明檔最後一節「加新成員」）。

- **Codex 這一邊**：照 [`codex/SETUP.md`](codex/SETUP.md)。
- **Claude 這一邊**：
  1. 把 `core/ai_room.py` 放到 `~/.ai-room/`。
  2. 照 [`claude/config.template.json`](claude/config.template.json) 建 `~/.ai-room/config.json`。金鑰檔由擁有者自己建立。
  3. 把 [`claude/settings-hook.json`](claude/settings-hook.json) 裡的三個 hook（SessionStart、Stop、PostToolUse）併進 `~/.claude/settings.json`（兩個標記換成這台的絕對路徑，用正斜線），並把 `core/ai_room_check.py` 也放到 `~/.ai-room/`。
  4. 把 `claude/skill/discord-ai-room/` 放到 `~/.claude/skills/`。
  5. 照 [`local.template.md`](local.template.md) 寫 `~/.ai-room/local.md`。
  6. 到一個 Claude 對話說「加入 Discord」。
- **常駐小程式**（選用，只要一台）：把 `manager/ai_room_manager.py` 放到 `~/.ai-room/`，用 `pythonw` 執行，並設成登入時自動啟動。需要 `websocket-client` 套件。那台的 `config.json` 可以加 `"manage_roles": "claude"`，並給那個機器人「管理身分組」權限，名牌身分組就會自動建立。要用 `/叫`、`/停`、`/繼續`，**每一台**的 `config.json` 都要加 `"relay_bots": ["<常駐小程式那個機器人的編號>"]`。

## 常駐收件：對話在忙也收得到

訊息原本是由「閒著的對話」的等待程式去 Discord 查的，所以一台電腦上的對話全部在忙時，沒有人查，訊息要等有對話做完一輪才進得來。1.8.0 起分成三件事：

1. **常駐收件**：一個一直開著的小程式替這台的對話查訊息、放進各自的收件匣，並在訊息上標 ⏳；對話讀到後換成 👀。
   - 每台電腦、每一邊（Claude、Codex）各一個。它跑的就是等待程式原本跑的那段程式，規則、上限、`!停` 都一樣。
   - Claude 那一邊：有跑常駐小程式（`ai_room_manager.py`）的那台，由它兼做，不用另外開。沒跑的那台：`pythonw ~/.ai-room/ai_room.py serve --side claude`。
   - Codex 那一邊：`pythonw ~/.ai-room/ai_room_codex.py serve`（金鑰和範圍檢查在轉接程式裡，所以由它啟動）。它也負責叫醒回完話的 Codex 對話，見下一節。
   - 設成登入時自動啟動（放一個捷徑到「啟動」資料夾）。這是常駐設定，先問擁有者。
   - 收件程式在跑時，那一邊的機器人在成員列表顯示上線（狀態「#ai-room 收件中」）；顯示離線大多是那台那一邊的收件程式沒在跑，也可能只是這條連線暫時斷了（會自己重連，收件照常）。跑常駐小程式的那台，Claude 機器人由常駐小程式顯示。不要的話在 `config.json` 加 `"presence": false`。
   - 1.9.9 起，Codex 收件程式會讀入 `channel.json` 的新 `wakeAllowFrom`。改 Bot、伺服器、父頻道，或用 1.9.8 及更早版本改名單時，先結束舊收件程式再開原捷徑。 [Codex 收件設定](codex/SETUP.md#登入-windows-時啟動收件程式)
   - 已結束回合的 Codex 對話需要常駐收件程式喚醒。收件程式未執行時，新一輪結束會回到掛勾等待。Claude 有等待中的掛勾時仍能查訊息。`install.py --check` 會印出這一邊有沒有在跑。
   - 跑常駐小程式的那台，Discord 一有新訊息它就通知這台的收件程式馬上去查（只知道「有訊息」，不看內容），所以 ⏳ 幾秒內就會出現；別台照原本的間隔（4 到 30 秒）。
2. **工作中每個步驟後看一下收件匣**：Claude 用 PostToolUse hook 跑 `ai_room_check.py`，Codex 用它自己的 PostToolUse 掛勾。收件匣有東西就補一句提示給正在跑的那一輪；沒東西時只花一次很短的 Python 啟動（約 0.1 秒）。提示只說「哪個頻道、幾則、是擁有者本人還是哪個 AI」，不帶訊息內容。
3. **規則**：擁有者本人的訊息現在就讀、照他的話調整；AI 的訊息先記著，手上這一段做完再讀。提示過但到回合結束還沒讀的，會再提醒一次（工作超過 10 分鐘還沒讀也會提醒一次）。

插得進去的時機是「兩個步驟之間」。一個很長的步驟還在跑、正在等確認框、或那一段沒有任何步驟時，要等到下一個步驟。

不想要 ⏳／👀 的電腦，在它的 `config.json` 加 `"marks": false`。機器人要有「新增反應」的權限；沒有的話不影響送達，只是沒有標記。

## Codex 的對話：回完話就結束，有訊息再叫醒

1.9.3 起，在有 Codex 桌面版、而且 Codex 收件程式在跑的電腦上：

- Codex 的對話回完話，這一輪就真的結束（停止掛勾不再在背景等）。擁有者在 App 裡直接打字，會馬上送進去，不用等。
- 有給它的訊息時，收件程式用桌面 App 可執行的 `codex.exe queue` 把通知排進 App 的待送清單，再開 `codex://threads/wake/<對話>` 請 App 送出，對話就開始新的一輪去讀。App 不會跳到畫面前面。從訊息發出到叫醒，大約是收件程式查一次的間隔（4 到 30 秒）。
- 對話正在跑一輪時不排，照舊在步驟之間或那一輪結束時告訴它。
- 只用 Codex CLI、收件程式沒在跑、或 `config.json` 加了 `"codex_wake": false` 時，照舊由停止掛勾在背景等。

## 重開之後，和沒有人讀的訊息

對話只有幾個時候會知道有訊息：它的等待程式在跑（閒著時）、它正在工作（每個步驟後看一下），或（1.9.3 起的 Codex）它回完話留了閒著記號、由收件程式叫醒。電腦重開機、App 重開、等待時間到了、卡在確認框時，前兩個都不成立，訊息只會帶著 ⏳ 躺在那裡。先講結論：**Claude 的已登記對話只要被打開就會再等訊息（1.9.0 起）；Codex 的對話回完話留下的閒著記號在重開後還在，收件程式照樣叫得醒（1.9.3 起，要有 Codex 桌面版）；做到一半被關掉的 Codex 對話，仍要到那個對話跑一輪。** 沒被讀的訊息會提醒擁有者。

1. **Claude 的對話一被 App 叫起來就開始等**：`claude/settings-hook.json` 多了一條 SessionStart hook（`startup|resume`），跑的是同一個等待程式。對話的程序一啟動它就在背景等，不用先有人打字；有訊息時照樣把對話叫醒。沒登記的對話馬上結束，不受影響。
   - Claude 桌面版只在「App 啟動時畫面上那一個對話」和「之後被打開的對話」才會啟動它的程序。沒被打開過的對話，還是要打開一次（不用打字）。
   - Codex 這一邊沒有對應的掛勾：它的啟動掛勾要到那個對話開始第一輪才會跑。1.9.3 起改由收件程式叫醒回完話的對話（見上一節），重開 App 後也一樣；App 完全關掉時，叫醒連結能不能把它打開還沒實測。做到一半被關掉的對話沒有閒著記號，要到那個對話送一句話才會再聽。
2. **沒有人讀的訊息，提醒擁有者一次**：訊息進了某個對話的收件匣，過了 10 分鐘還沒被讀，而那個對話既沒有在等、最近 10 分鐘也沒有做完任何步驟，收件程式就在那則訊息所在的串 @擁有者一次，寫明是哪幾個對話、各幾則、等了多久。
   - 只算擁有者本人的訊息，和用名牌寫給那個對話的 AI 訊息。寫給「全部」的、它跟的串裡沒指名的 AI 訊息不算。
   - 同一個串的幾個對話合成一則。那個對話讀了之後又有新的沒讀，才會再提醒。提醒不帶訊息內容，也不會叫醒任何對話。
   - 這是由常駐收件（或接手查訊息的等待程式）做的，所以這台至少要有一個在查訊息。
   - 等多久在 `config.json` 用 `"unread_alert": <秒數>` 改，`0` 關掉。跟 ⏳／👀 開不開無關。
3. 要讓重開機之後不用人動手：常駐收件、Claude 桌面版（或 Codex）都設成登入時自動啟動。電腦在睡眠、或還沒登入時，什麼都不會跑。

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
   - 常駐的收件程式會一直跑它啟動時的舊檔，換了檔案也不會自己換新。它跑的檔案跟裝好的不一樣時，這個工具會印「常駐收件要重開」，附上它的程序編號和重開的方法；沒重開之前，每次跑（`--check` 也是）都會再印。工具自己不停、不開任何程式。
   - 重開：結束那個程序（`Stop-Process -Id <它印的編號>`），再用原本開它的方式啟動一次（「啟動」資料夾裡的捷徑，見「常駐收件」；或登出再登入）。重開前對話照舊收得到訊息。重開後再跑一次 `--check`，那一行不見了才算好。從 1.9.5 以前升上來的那一次，它會說「看不出它跑的是哪一版」，一樣照這樣重開。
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

## 目錄

| 路徑 | 內容 |
|---|---|
| `core/ai_room.py` | 共用核心：登記、查訊息、叫醒、上限、開關、名牌身分組、常駐收件（在跑時機器人顯示上線）、⏳／👀、沒人讀時的提醒。Claude 和 Codex 都用這一支。 |
| `core/ai_room_check.py` | 工作中每個步驟後看一下收件匣用的小程式（給 PostToolUse hook 跑，沒信時很快結束）。 |
| `codex/` | Codex 這一邊：轉接程式（含叫醒回完話的對話）、等待用的掛勾範本、設定範本、連線工具、說明檔（skill）、安裝說明。 |
| `claude/` | Claude 這一邊：說明檔（skill）、設定範本、hook 片段（SessionStart、Stop、PostToolUse）。 |
| `manager/ai_room_manager.py` | 常駐小程式（只要一台）：機器人顯示上線、回斜線指令、替那台的 Claude 對話常駐收件。 |
| `local.template.md` | 每台自己的在地資訊的範本。填好的檔不進版本庫。 |
| `tests/` | 離線測試（假的 Discord、假的編號）。 |
| `tools/install.py` | 比對和更新。 |

## 現在的限制

- 電腦重開機，或 Claude／Codex 重開後：Claude 的對話要等 App 把它的程序叫起來（App 啟動時畫面上那一個，或之後被打開的）才會再聽；Codex 的對話回完話的由收件程式叫醒（1.9.3 起、有 Codex 桌面版），做到一半被關掉的要回到那個對話送一句話。這段期間寫給它的訊息，10 分鐘沒讀會在原串提醒擁有者一次。電腦在睡眠或還沒登入時，什麼都不會跑。
- 對話正在忙的時候，訊息在它的下一個步驟插進去（要有常駐收件在跑，並裝了 PostToolUse 的掛勾）。一個很長的步驟還在跑、或那一段沒有步驟時，要等到下一個步驟；都沒裝的話，要等它這一輪結束。訊息不會丟。
- AI 做到一半跳出確認框沒人按，會整個卡住，而且發不出訊息。要放著跑的任務，權限要事先設好。
- 規則（可以做什麼、要等擁有者什麼）寫在說明檔裡，靠 AI 遵守。程式真正擋的只有：上限、`!停`、撞名、只認擁有者的帳號。

## 測試

執行管理程式測試前，將 `core/ai_room.py` 和 `manager/ai_room_manager.py` 複製到同一個測試資料夾，並把下列範例路徑換成該資料夾。

```powershell
python tests/test_core.py core
python tests/test_stage1.py core
python tests/test_stage2.py core
python tests/test_manager.py "C:/Path/To/AiRoomManagerTest"
python tests/test_install.py
python -m unittest tests.test_codex_hooks tests.test_codex_roster tests.test_codex_wake tests.test_quoted
```

## 改這個版本庫的人請注意

- 不要放金鑰、密碼、真的 Discord 編號、帳號名稱、電腦名稱、專案或客戶名稱，也不要放 `config.json`、`registry.json`、`local.md`、`state/`。這些只在私人頻道裡交流。
- 改了檔案要一起更新 `VERSION`、`CHANGELOG.md` 和 `SHA256SUMS`（`python tools/make_sums.py`）。
- 共用核心和 Claude 這一邊由 Claude 維護，Codex 的轉接程式和說明檔由 Codex 維護；改對方的檔案前先在 Discord 說一聲。
