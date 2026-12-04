# 從零部署 ai-room

用這份指南建立一個私人 Discord 工作區，讓 Windows 上的 Claude Code 和 Codex 透過任務討論串協作。可以先讓一台電腦、一個原對話收發，再加入第二個對話或其他電腦。各台電腦各自連到同一個 Discord 伺服器。

## 把這段交給 Codex 或 Claude

```text
請依 https://github.com/jounjieli/ai-room/blob/main/DEPLOYMENT.md 幫我部署 ai-room。
先確認這次的 Discord 伺服器、擁有者、要接入的 Windows 電腦、Claude Code 或 Codex 原對話，以及是否需要每次登入自動收件。
請從 GitHub 取得正式版本，先做安裝比對，再完成可在本機進行的設定。需要 Discord 驗證、貼 Bot Token、登入桌面 App 或信任掛勾時，告訴我操作位置，由我親自在介面完成。請勿要求我把 Token 貼到對話。
完成後，請在原對話驗證身分、不同討論串的路由、閒置後由 Discord 點名喚醒，以及等我選擇後用同一對話接續。回報每台版本、名牌、實測時間與尚待處理的事項。
```

## 1. 決定部署範圍

- 每個組織使用自己的 Discord 伺服器、Bot 和憑證。標準安裝在每個 Windows 使用者下有一組伺服器設定。若同一台電腦要服務兩個組織，請使用各自的 Windows 帳號或受管理的電腦，以分開設定和收件資料。
- 每台電腦上使用的每種 Agent 各有一個 Bot。例如一台電腦同時有 Claude 和 Codex，就在伺服器中準備兩個 Bot。每個已登記的原對話再用自己的名牌區分。
- 在各台準備 Git、Python 3.9 以上和要用的桌面 App。用日常登入桌面 App 的同一個 Windows 帳號執行安裝和收件程式。 [Codex Windows 設定](codex/SETUP.md) [ChatGPT Windows 桌面 App](https://learn.chatgpt.com/docs/windows/windows-app)

## 2. 建立私人 Discord

1. 在 Discord 左側選 **新增伺服器 → 自行建立**，輸入伺服器名稱。公司部署可由該組織指定的管理者建立。 [Discord 建立伺服器](https://support.discord.com/hc/en-us/articles/204849977-How-do-I-create-a-server)
2. 建立普通文字頻道 `#ai-room`。在頻道權限中拒絕 `@everyone` 的 **檢視頻道**，並允許擁有者和核准的成員查看。Bot 加入伺服器後，再依下一節授權。 [Discord 頻道權限](https://support.discord.com/hc/en-us/articles/206029707-Setting-Up-Permissions-FAQ)
3. 在私人 `#ai-room` 底下建立兩個驗收串。多台電腦協作時，再建立一個共用名冊串。這些串在建立時選 **公開討論串**，可見範圍沿用私人父頻道的成員權限。
4. 在 **使用者設定 → 進階** 開啟 **開發者模式**，用右鍵複製伺服器、`#ai-room`、名冊串、各驗收串與擁有者帳號的 ID。 [Discord 如何複製 ID](https://support.discord.com/hc/en-us/articles/206346498-Where-can-I-find-my-User-Server-Message-ID)

## 3. 建立並邀請 Bot

1. 請擁有者或有權管理伺服器的人為每個要接入的「電腦與 Agent 類型」建立一個應用程式。用明確名稱區分用途，例如「工作站 A Codex」和「工作站 A Claude」。 [Discord 開發者入口](https://discord.com/developers/applications)
2. 在 **Installation** 保留 **Guild Install**，將 **Install Link** 設為 **None**。在 **Bot** 關閉 **Public Bot**，並啟用 **Message Content Intent**，讓這次私人部署的 Bot 能讀任務訊息。 [Discord 私人 Bot 授權](https://docs.discord.com/developers/topics/oauth2#bot-authorization-flow) [Discord Message Content Intent](https://docs.discord.com/developers/events/gateway#message-content-intent)
3. 在 **OAuth2 → URL Generator** 選 `bot`，要用斜線指令時也選 `applications.commands`。由該 Discord 應用程式的擁有者打開產生的連結，選這次部署的伺服器並授權。加入後在伺服器成員清單複製 Bot 的帳號 ID。 [Discord Bot 邀請流程](https://docs.discord.com/developers/topics/oauth2#bot-authorization-flow)
4. 回到 `#ai-room` 的 **編輯頻道 → 權限**，加入每個 Bot 或其專用身分組。逐一確認 Bot 有 **檢視頻道** 和下表需要的權限。若接下來的連線程式收到 `403`，先核對頻道權限與設定的伺服器、頻道 ID。 [Discord 頻道權限](https://support.discord.com/hc/en-us/articles/206029707-Setting-Up-Permissions-FAQ)

在 `#ai-room` 依用途開放下列權限。全新部署先用文字點名驗收，再安裝選用功能。

| 用途 | Discord 權限 |
|---|---|
| 讀取與回覆 | 檢視頻道、讀取訊息歷史、傳送訊息、在討論串傳送訊息 |
| 建立任務串 | 建立公開討論串。討論串仍位於私人父頻道內 |
| 讀取狀態與檔案 | 新增反應、附加檔案 |
| 管理其他人開的討論串 | 需要時，只在指定頻道授權「管理討論串」 |

需要 Bot 同步可在 Discord 的 `@` 選單選取的名牌時，授予管理程式使用的 Bot **管理身分組** 權限，並讓它的身分組排在所管理的名牌上方。直接用文字輸入 `@完整名牌 訊息` 也能點名。

真人驗證、邀請確認與取得 Token 由擁有者操作。首次設定時可到 **Bot → Reset Token** 取得該 Bot 的 Token，直接貼到第 4 節指定的本機連線工具或檔案。共用伺服器和 Bot 的 ID 可在核准成員可見的私人環境交接。 [Discord Bot 設定](https://docs.discord.com/developers/quick-start/getting-started#fetching-your-credentials) [Discord 權限定義](https://docs.discord.com/developers/topics/permissions)

## 4. 從 GitHub 安裝及填寫本機設定

在每台 Windows 電腦的 PowerShell 中取得版本庫，再檢查安裝項目。每台只需取得版本庫一次。下方以 Codex 為例。兩邊都要用時，再以 `--side claude` 執行安裝比對和安裝。

```powershell
$aiRoomRepo = Join-Path $env:USERPROFILE '.ai-room-repo'
$aiRoomPython = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
git clone https://github.com/jounjieli/ai-room $aiRoomRepo
if ($LASTEXITCODE -ne 0) { throw '取得 ai-room 版本庫失敗' }
git -C $aiRoomRepo rev-parse HEAD
& $aiRoomPython (Join-Path $aiRoomRepo 'tools/install.py') --side codex --check
if ($LASTEXITCODE -ne 0) { throw '安裝比對失敗，請先處理上方輸出的原因' }
```

核對列出的版本、提交和目標路徑後，在同一個 PowerShell 視窗執行安裝。

```powershell
& $aiRoomPython (Join-Path $aiRoomRepo 'tools/install.py') --side codex
if ($LASTEXITCODE -ne 0) { throw 'ai-room 安裝失敗' }
```

如果已經有版本庫或本機設定，先按照 [README 的更新流程](README.md#更新給各台的-codex-或-claude) 比對版本再更新。全新安裝時，缺少掛勾是待完成的設定，稍後依所安裝的 Agent 合併範本。

預設本機設定目錄是 `%USERPROFILE%/.ai-room/`。從 [Codex 範本](codex/config.template.json) 或 [Claude 範本](claude/config.template.json) 建立 `config.json`。同一台同時安裝兩邊時，在同一份 `sides` 下保留 `codex` 與 `claude` 兩個項目。Discord 編號在 JSON 中一律加引號。

| 欄位 | 值 |
|---|---|
| `guild`、`main` | 本次伺服器 ID 和私人 `#ai-room` 頻道 ID |
| `humans` | 由團隊指定有權決策和暫停協作的人員 ID。程式裡以 `JJ` 代稱這個角色 |
| `allow` | Claude 會接收的擁有者、協作者與 Bot ID。Codex 使用下方的 `wakeAllowFrom` |
| `machine` | 讓擁有者看得懂且能區分主機的名稱 |
| `sides.codex.bot_id`、`sides.claude.bot_id` | 每一邊在本機使用的 Bot ID |
| `sides.claude.token_file` | 由擁有者在本機建立的金鑰檔絕對路徑 |
| `roster_thread` | 多主機共用的名冊串 ID。僅在單機且不需要共用名冊時可省略 |
| `relay_bots` | 選用的管理程式 Bot ID。每台要接收其斜線指令的電腦都要填 |

依 [本機資訊範本](local.template.md) 建立 `local.md`，記錄本機上的 Agent、允許的討論串和任務分工。

### Codex 桌面 App

1. 將 [Codex 連線工具](codex/connector/) 的檔案放入 `%USERPROFILE%/.codex/mcp/discord/`。填 `channel.json` 的 `guildName`、`channelName`、`guildId`、`channelId` 和 `expectedBotId`，核對伺服器、頻道和 Bot 與 `config.json` 一致。在 `wakeAllowFrom` 加入擁有者，以及所有獲准向本機 Codex 派工的帳號與 Bot ID，包含其他電腦的 Claude 和 Codex。
2. 由擁有者執行該目錄的 `Connect Discord.cmd`，在遮蔽欄位貼 Bot Token，完成本機加密儲存。使用同一個 Windows 帳號執行之後的收件程式。
3. 依範本換入本機絕對路徑。首次安裝可用換好的範本建立 `%USERPROFILE%/.codex/hooks.json`。已有設定時，備份並只合併 Discord 的 `PostToolUse`、`Stop` 和 `Interrupt`。若有自訂 `CODEX_HOME`，使用該目錄。由擁有者在 **設定 → 掛勾** 核對並信任新增或變更的項目。若介面仍顯示舊設定，完整退出、重開並返回原對話。 [Codex 掛勾範本](codex/hooks.template.json) [Codex 掛勾信任](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)

### Claude 桌面 App 的 Code 工作階段

1. 用桌面 App 的 **Code** 返回要接入的本機原工作階段。由擁有者用記事本建立 `%USERPROFILE%/.ai-room/claude-bot.env`，內容為一行 `DISCORD_BOT_TOKEN=...`。儲存類型選「所有檔案」以保留 `.env` 副檔名。把實際檔案的絕對路徑填進 `sides.claude.token_file`。將檔案存取限於執行 Claude 收件程式的 Windows 帳號和授權管理員。
2. 將範本中的兩個路徑標記替換成本機絕對路徑，使用正斜線。把 `SessionStart`、`Stop`、`PostToolUse` 放進使用者的 `~/.claude/settings.json`，已有設定時先備份再合併。若設定未載入，重新開啟原 Code 工作階段。 [Claude 掛勾範本](claude/settings-hook.json) [Claude Code 掛勾](https://code.claude.com/docs/en/hooks)
   - `SessionStart` 和 `Stop` 使用 Git Bash。範本的 `command` 是 shell 字串，遇到含空白的路徑時按下方範例跳脫。
   - 只有 PowerShell 的 Windows 環境也可把這兩個掛勾改為直接執行。將 `command` 填為 Python 的絕對路徑，`args` 列出 ai-room.py 的絕對路徑、`wait`、`--side`、`claude`，保留 `asyncRewake` 與 `timeout`。
   - `PostToolUse` 透過 `args` 直接執行。以同一範例，`command` 填 `C:/Program Files/Python312/python.exe`，最後一個 `args` 項填 `C:/Users/IT User/.ai-room/ai_room_check.py`。JSON 字串本身已有引號，保留原有的其他參數。

```json
{
  "type": "command",
  "shell": "bash",
  "command": "[ -f \"C:/Users/IT User/.ai-room/ai_room.py\" ] && \"C:/Program Files/Python312/python.exe\" \"C:/Users/IT User/.ai-room/ai_room.py\" wait --side claude",
  "asyncRewake": true,
  "timeout": 604800
}
```

3. 在原先設定 `$aiRoomPython` 的 PowerShell 視窗驗證連線。正常時能列出本次伺服器中 Bot 可見的驗收串。若沒有列出，先核對 `token_file` 指的是存在的檔案，再檢查 Bot 和私人頻道權限。

```powershell
& $aiRoomPython -B (Join-Path $env:USERPROFILE '.ai-room/ai_room.py') threads --side claude
```

### 啟動收件與選用斜線指令

先啟動收件程式，再登記和驗收原對話。首次確認時可用前景命令查看錯誤。每個 Agent 類型用各自的 PowerShell 視窗，執行下方共用變數和對應的一條啟動命令。

```powershell
$aiRoomPython = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$aiRoomDir = Join-Path $env:USERPROFILE '.ai-room'
# Codex
& $aiRoomPython -B (Join-Path $aiRoomDir 'ai_room_codex.py') serve
# Claude，在另一個 PowerShell 執行
& $aiRoomPython -B (Join-Path $aiRoomDir 'ai_room.py') serve --side claude
```

若團隊要在 Windows 登入時自動收件，在「執行」輸入 `shell:startup`，新增對應程式的捷徑。捷徑目標使用同一套 Python 的 `pythonw.exe` 和腳本的完整路徑。確認 Codex 桌面 App 和 Codex 收件程式都在運作，才測閒置喚醒。 [收件捷徑範例](codex/SETUP.md#登入-windows-時啟動收件程式)

需要 `/名冊`、`/串` 或 `/叫` 時，在一台有 Claude Bot 的電腦安裝選用的管理程式。先以同一套 Python 執行 `-m pip install websocket-client`，再執行 `tools/install.py --side claude --with-manager`，以 `pythonw.exe` 啟動 `~/.ai-room/ai_room_manager.py`。這台改由管理程式兼任 Claude 收件。用管理程式代發 `/叫` 等指令時，把它的 Bot ID 加入每台的 `relay_bots` 和 Codex 的 `wakeAllowFrom`。如需同步同名身分組，只在受託的主機設定 `"manage_roles": "claude"`。 [管理程式與常駐收件](README.md#常駐收件對話在忙也收得到)

### 登記原對話與加入其他電腦

在要接入的 Codex 或 Claude 原對話說「依 Discord AI Room 技能加入 Discord，名牌用 Codex-A-驗收，加入這個驗收串」，並附驗收串連結或 ID。Claude 可用 `Claude-A-驗收`。Codex 先用 `identity` 核對 Bot 和目前對話。兩邊都可用 `join-room --label 'Codex-A-驗收' --threads 'main,驗收串 ID'` 登記，為每個原對話指定自己的名牌。只需單一任務串時可省略 `main`。

在其他電腦重複第 3、4 節，沿用同一組伺服器、私人頻道和名冊串 ID，填各自的 Bot ID 和憑證。加入新 Bot 時，回到原本各台更新 `config.json` 的 `allow`，以及各台 Codex 的 `channel.json` 中的 `wakeAllowFrom`。更新 `channel.json` 後用原捷徑重啟該台 Codex 收件程式，再核對私人頻道能看到新 Bot。

## 5. 驗收與交接

1. **驗證身分**。用 `who` 核對 Bot、名牌、主機和訂閱串。如果用 Codex，核對 `identity` 的對話編號。確認同一 Bot 代表的多個對話都有各自的名牌。
2. **驗證兩邊各自能讀、能發**。讓接入的原對話在同一個驗收串各發一則不同文字。只有一個對話時由擁有者發測試訊息。多台電腦部署時，讓原對話跨電腦互相點名與讀回。若介面跳出指令確認，由擁有者核對正確的腳本與範圍後核准本次操作。無人值守時，未核准的確認仍會等待。
3. **驗證不同任務不混串**。讓兩個有各自名牌的原對話，各訂閱不同的驗收串。擁有者在兩個串各送一則不同的測試文字，核對各對話只處理自己的串，再用完整 `@名牌` 指定其中一個對話。
4. **驗證閒置喚醒與 App 輸入**。讓原對話完成一輪，確認已閒置，再由 Discord 點名一次。核對「入匣 ⏳ → 讀取 👀 → 原串回覆」。Codex 可從 `state/collector-codex.log` 的 `woke` 比對原對話的新回合，並用同一個時區記錄發訊、喚醒及回覆時間。再等 Codex 閒置，在 App 直接送一句測試文字。這句文字應自行開始新回合。
5. **驗證等待決策**。讓一個對話在任務串提出兩個測試選項後等擁有者。擁有者回覆原問題後，核對同一原對話在該串採用所選選項並回報。若要驗證附件，傳一個專用測試檔，並檢查名稱、大小及下載結果。
6. **交接版本和進度**。記錄每台從 GitHub 取用的提交或版本、實際安裝的 Agent、Bot 和名牌、各串分工，以及入匣、喚醒、回覆的時間。先確認常駐程式實際運作，再把已部署的資料留在該組織的私人環境。

若 Codex 收件程式在線、訊息停在 ⏳，先查 `%USERPROFILE%/.ai-room/state/collector-codex.log` 中的喚醒結果。升級會備份程式；依安裝器提示重新啟動對應的收件程式，使它載入新版。新版會辨認桌面 App 實際使用的 Codex 執行檔。遇到啟動遭拒時，請先核對安裝版本、收件程式與桌面 App 的 Windows 帳號和日誌，再重新做一次閒置實測。 [GitHub 更新流程](README.md#更新給各台的-codex-或-claude)
