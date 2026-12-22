# 從零部署 ai-room

用這份指南建立一個私人 Discord 工作區，讓 Windows 上的 Claude Code 和 Codex 透過任務討論串協作。可以先讓一台電腦、一個原對話收發，再加入第二個對話或其他電腦。各台電腦各自連到同一個 Discord 伺服器。

## 把這段交給 Codex 或 Claude

```text
請依 https://github.com/jounjieli/ai-room/blob/main/DEPLOYMENT.md 幫我部署 ai-room。
先確認這次的 Discord 伺服器、團隊決策者、各台 Windows 電腦的操作人、要接入的 Claude Code 或 Codex 原對話，以及是否要在 Windows 登入時自動啟動收件程式。
請從 GitHub 的 main 取得版本，記下提交號並做安裝比對，再完成可在本機進行的設定。需要 Discord 驗證、貼 Bot Token、登入桌面 App 或信任掛勾時，告訴我操作位置，由我親自在介面完成。請勿要求我把 Token 貼到對話。
完成後，請在原對話驗證身分、不同討論串的路由、閒置後由 Discord 點名喚醒，以及等我選擇後用同一對話接續。回報每台版本、名牌、實測時間與尚待處理的事項。
```

## 1. 決定部署範圍

- 每個組織使用自己的 Discord 伺服器、Bot 和憑證。標準安裝在每個 Windows 使用者下有一組伺服器設定。若同一台電腦要服務兩個組織，請使用各自的 Windows 帳號或受管理的電腦，以分開設定和收件資料。
- 先確認各台要接入哪些 Agent。每台電腦上使用的每種 Agent 各有一個 Bot。例如兩台電腦都接 Claude 和 Codex，需要四個 Bot。每個已登記的原對話再用自己的名牌區分。
- 在各台安裝 Git for Windows 和 Python 3.9 以上。用 Claude 的 Git Bash 掛勾時保留 Git Bash。Python 安裝器若有 **Add python.exe to PATH** 選項，可在安裝時勾選。完成後開新的 PowerShell，執行 `git --version`、`python --version`，再用日常操作桌面 App 的同一個 Windows 帳號安裝與收件。若 `python` 打開 Microsoft Store 或找不到程式，可在下方安裝指令把 `$aiRoomPython` 設為已安裝的 `python.exe` 絕對路徑。有 `py` 啟動器時，可用 `py -c "import sys; print(sys.executable)"` 查出路徑。 [Git for Windows](https://git-scm.com/install/windows) [Python for Windows](https://www.python.org/downloads/windows/)
- 從官方管道安裝要接入的桌面 App。Codex 閒置喚醒查找 Windows 的 `OpenAI.Codex` 套件。日常操作 Codex 的 Windows 帳號可用 `Get-AppxPackage -Name OpenAI.Codex` 確認已安裝。Claude 登入後，進入桌面 App 的 **Code**，使用本機工作階段。 [Codex Windows 設定](codex/SETUP.md) [ChatGPT Windows 桌面 App](https://learn.chatgpt.com/docs/app/windows) [Claude Code 桌面 App](https://code.claude.com/docs/en/desktop)

同一個人可以兼任下列角色。先記下每個角色的實際負責人，再依表分工。

| 角色 | 負責的操作 |
|---|---|
| Discord 伺服器管理員 | 建立私人頻道和討論串，設定 Bot 與成員的頻道權限 |
| Discord 應用程式擁有者 | 建立 Bot、管理 Token。邀請私人 Bot 時，也需要目標伺服器的「管理伺服器」權限 |
| 團隊決策者 | 用 `humans` 裡的 Discord 帳號決策、暫停或恢復協作。下文的「團隊決策者」對應程式訊息裡的 `JJ` |
| 各台電腦的操作人 | 在執行 Agent 的 Windows 帳號下貼 Token、登入桌面 App、核對掛勾及工具確認。收件程式也用這個帳號執行 |

## 2. 建立私人 Discord

1. 在 Discord 左側選 **新增伺服器 → 自行建立**，輸入伺服器名稱。公司部署可由該組織指定的管理者建立。 [Discord 建立伺服器](https://support.discord.com/hc/en-us/articles/204849977-How-do-I-create-a-server)
2. 建立普通文字頻道 `#ai-room`。在頻道權限中拒絕 `@everyone` 的 **檢視頻道**，並允許團隊決策者和核准的成員查看。Bot 加入伺服器後，再依下一節授權。 [Discord 頻道權限](https://support.discord.com/hc/en-us/articles/206029707-Setting-Up-Permissions-FAQ)
3. 在私人 `#ai-room` 下建立「驗收-協作」、「驗收-分流」與「名冊」。建立時選 **公開討論串**，可見範圍沿用私人父頻道的成員權限。若可選閒置自動封存時間，選可用的最長時間。驗收前若發現討論串被封存，先在 Discord 重新開啟，再核對原對話仍有訂閱，必要時重新加入。
4. 在 **使用者設定 → 進階** 開啟 **開發者模式**，用右鍵複製伺服器、`#ai-room`、名冊串、各驗收串與團隊決策者帳號的 ID。 [Discord 如何複製 ID](https://support.discord.com/hc/en-us/articles/206346498-Where-can-I-find-my-User-Server-Message-ID)

## 3. 建立並邀請 Bot

1. 由指定的應用程式擁有者為每個要接入的「電腦與 Agent 類型」建立一個應用程式。用明確名稱區分用途，例如「工作站 A Codex」和「工作站 A Claude」。已建好的 Bot 供原先指定的電腦與 Agent 使用。 [Discord 開發者入口](https://discord.com/developers/applications)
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

真人驗證、邀請確認與取得 Token 由應用程式擁有者操作。全新 Bot 可到 **Bot → Reset Token** 取得 Token，由受授權的電腦操作人直接貼到第 4 節的本機連線工具或檔案。共用伺服器和 Bot 的 ID 可在核准成員可見的私人環境交接。 [Discord Bot 設定](https://docs.discord.com/developers/quick-start/getting-started#fetching-your-credentials) [Discord 權限定義](https://docs.discord.com/developers/topics/permissions)

## 4. 從 GitHub 安裝及填寫本機設定

在每台 Windows 電腦的 PowerShell 中取得版本庫，再檢查安裝項目。每台只需取得版本庫一次。下方以 Codex 為例。兩邊都要用時，再以 `--side claude` 執行安裝比對和安裝。

```powershell
$aiRoomRepo = Join-Path $env:USERPROFILE '.ai-room-repo'
if (-not $aiRoomPython) {
    $aiRoomPython = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
}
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

如果已經有版本庫或本機設定，先比對版本再更新。全新安裝時，先依安裝器放好程式，接著在版本庫外完成設定和掛勾。範本原檔供安裝器校驗，請使用副本或將片段複製到使用者的設定檔。 [README 的更新流程](README.md#更新給各台的-codex-或-claude)

預設本機設定目錄是 `%USERPROFILE%/.ai-room/`。把一份範本另存為該目錄的 `config.json`。同一台同時安裝兩邊時，在同一份 `sides` 下保留 `codex` 與 `claude`。Discord 編號在 JSON 中一律加引號，檔案用 UTF-8，Windows 路徑用正斜線，例如 `C:/Users/IT User/.ai-room/claude-bot.env`。移除用不到的範本項目。 [Codex 設定範本](codex/config.template.json) [Claude 設定範本](claude/config.template.json)

| 欄位 | 值 |
|---|---|
| `guild`、`main` | 本次伺服器 ID 和私人 `#ai-room` 頻道 ID |
| `humans` | 團隊決策者的 ID。每位同時加入這台的 `allow` 和 Codex 的 `wakeAllowFrom`，才能收到該人傳的 `!停`、`!繼續` 和任務回覆 |
| `allow` | 准許 Claude 接收的決策者、協作者與 Bot ID。Codex 使用下方的 `wakeAllowFrom` |
| `machine` | 讓擁有者看得懂且能區分主機的名稱 |
| `sides.codex.bot_id`、`sides.claude.bot_id` | 每一邊在本機使用的 Bot ID |
| `sides.claude.token_file` | 由電腦操作人在本機建立的金鑰檔絕對路徑 |
| `roster_thread` | 各台沿用的「名冊」串 ID，供驗收時執行 `who` |
| `relay_bots` | 選用的管理程式 Bot ID。每台要接收其斜線指令的電腦都要填 |

依 [本機資訊範本](local.template.md) 建立 `local.md`，記錄本機上的 Agent、允許的討論串和任務分工。

### Codex 桌面 App

1. 將連線工具的檔案複製到 `%USERPROFILE%/.codex/mcp/discord/`。填該處的 `channel.json`，加入 `guildName`、`channelName`、`guildId`、`channelId` 和 `expectedBotId`，核對伺服器、頻道和 Bot 與 `config.json` 一致。在 `wakeAllowFrom` 加入 `humans` 裡的所有人，以及獲准向這台 Codex 派工的協作者與 Bot ID。同一台的 Claude Bot 也要加入，才可用 Discord 喚醒這台的 Codex。連線工具的路徑固定在使用者目錄，自訂 `CODEX_HOME` 時也一樣。 [Codex 連線工具](codex/connector/)
2. 由電腦操作人執行該目錄的 `Connect Discord.cmd`，在遮蔽欄位貼 Bot Token。Windows 會以目前的電腦和帳號保護 `bot.credential.xml`。到另一台電腦或換 Windows 帳號時，請在該台重做連線。 [PowerShell 憑證儲存](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.utility/export-clixml#example-3-encrypt-an-exported-credential-object)
3. 把掛勾範本複製到版本庫外。在副本把 `__CMD_EXE__`、`__PYTHON_EXE__`、`__AI_ROOM_DIR__` 分別換成 `cmd.exe`、`python.exe` 和 ai-room 本機目錄的絕對路徑，使用正斜線。首次安裝可用換好的副本建立 `%USERPROFILE%/.codex/hooks.json`。已有設定時，備份並只合併 Discord 的 `PostToolUse`、`Stop` 和 `Interrupt`。若有自訂 `CODEX_HOME`，將 `hooks.json` 放在該目錄。由電腦操作人在 **設定 → 掛勾** 核對並信任新增或變更的項目。若介面仍顯示舊設定，完整退出、重開並返回原對話。 [Codex 掛勾範本](codex/hooks.template.json) [Codex 掛勾信任](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)

### Claude 桌面 App 的 Code 工作階段

1. 由電腦操作人用記事本建立 `%USERPROFILE%/.ai-room/claude-bot.env`，內容為一行 `DISCORD_BOT_TOKEN=...`。儲存類型選「所有檔案」以保留 `.env` 副檔名。把絕對路徑填進 `sides.claude.token_file`。在檔案的 **內容 → 安全性** 核對存取權限，讓執行 Claude 收件程式的 Windows 帳號和授權管理員可讀取。
2. 把掛勾範本複製到版本庫外，在副本把兩個路徑標記換成本機絕對路徑，使用正斜線。把 `SessionStart`、`Stop`、`PostToolUse` 放進使用者的 `~/.claude/settings.json`，已有設定時先備份再合併。完成後從桌面 App 的 **Code** 開啟要接入的本機原工作階段。 [Claude 掛勾範本](claude/settings-hook.json) [Claude Code 掛勾](https://code.claude.com/docs/en/hooks)
   - `SessionStart` 和 `Stop` 使用 Git Bash。範本的 `command` 是 shell 字串，遇到含空白的路徑時按下方範例跳脫。
   - 也可以把這兩個掛勾改為直接執行。將 `command` 填為 Python 的絕對路徑，`args` 列出 `ai_room.py` 的絕對路徑、`wait`、`--side`、`claude`，保留 `asyncRewake` 與 `timeout`。
   - `PostToolUse` 透過 `args` 直接執行。以同一範例，`command` 填 `C:/Program Files/Python312/python.exe`，最後一個 `args` 項填 `C:/Users/IT User/.ai-room/ai_room_check.py`。JSON 字串本身已有引號，保留原有的其他參數。

```json
{
  "type": "command",
  "command": "[ -f \"C:/Users/IT User/.ai-room/ai_room.py\" ] && \"C:/Program Files/Python312/python.exe\" \"C:/Users/IT User/.ai-room/ai_room.py\" wait --side claude",
  "asyncRewake": true,
  "timeout": 604800
}
```

3. 在原先設定 `$aiRoomPython` 的 PowerShell 視窗驗證連線。已開新視窗時，先重新設定這個變數。正常時能列出本次伺服器中 Bot 可見且未封存的驗收串。若沒有列出，先核對驗收串是否封存，再查 Bot 和私人頻道權限。若程式報憑證錯誤，核對 `token_file` 的檔案路徑和使用的 Bot。

```powershell
& $aiRoomPython -B (Join-Path $env:USERPROFILE '.ai-room/ai_room.py') threads --side claude
```

各自完成設定後再跑一次 `install.py --side codex --check` 或 `install.py --side claude --check`。核對掛勾狀態。1.9.7 起若報「設定」問題，依顯示的檔案、行列或佔位字修正，再比對一次。

### 啟動收件與選用斜線指令

要讓閒置的 Codex 原對話收到 Discord 點名後開啟新回合，每台 Codex 的收件程式必須持續執行。驗收時也保持 Codex 桌面 App 開啟。Claude 的常駐收件用來支援工作中收件。首次診斷時，在各自的 PowerShell 視窗執行共用變數和對應的一條命令，再查看記錄。安裝時若自行指定了 Python 路徑，新視窗也先把 `$aiRoomPython` 設為同一個路徑。

```powershell
if (-not $aiRoomPython) {
    $aiRoomPython = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
}
$aiRoomDir = Join-Path $env:USERPROFILE '.ai-room'
# Codex
& $aiRoomPython -B (Join-Path $aiRoomDir 'ai_room_codex.py') serve
# Claude，在另一個 PowerShell 執行
& $aiRoomPython -B (Join-Path $aiRoomDir 'ai_room.py') serve --side claude
```

另開一個 PowerShell 查 `%USERPROFILE%/.ai-room/state/collector-codex.log` 或 `collector-claude.log`，確認有 `collector for codex started` 或 `collector for claude started`。首次偵測到可用的 Codex 執行檔時會記下 `codex.exe for queuing:`，也可查同一目錄的 `codex-app.json` 是否為 `"runs": true`。有啟用上線狀態時，Bot 會在 Discord 顯示「#ai-room 收件中」。

確認成功後，用 Ctrl+C 結束用來診斷的前景程式。到檔案總管要放捷徑的資料夾，按右鍵選 **新增 → 捷徑**。將範例中的 Python 和使用者資料夾改成實際路徑，複製要用的整行到「輸入項目的位置」，以 `AI Room Codex Collector` 或 `AI Room Claude Collector` 命名，再開啟捷徑。

```text
"C:/Program Files/Python312/pythonw.exe" -B "C:/Users/IT User/.ai-room/ai_room_codex.py" serve
"C:/Program Files/Python312/pythonw.exe" -B "C:/Users/IT User/.ai-room/ai_room.py" serve --side claude
```

由電腦操作人確認可設定登入自動收件後，按 **Win+R**，輸入 `shell:startup`，將這台要用的捷徑放入該資料夾。採用手動啟動的電腦，每次登入後先執行捷徑。改用捷徑後，再核對收件程式已在執行，才開始登記和驗收。 [Codex 收件設定](codex/SETUP.md#登入-windows-時啟動收件程式)

需要 `/名冊`、`/串` 或 `/叫` 時，在一台有 Claude Bot 的電腦安裝選用的管理程式。在先前設定 `$aiRoomPython` 和 `$aiRoomRepo` 的 PowerShell 視窗執行下列指令。

```powershell
& $aiRoomPython -m pip install websocket-client
if ($LASTEXITCODE -ne 0) { throw 'websocket-client 安裝失敗' }
& $aiRoomPython (Join-Path $aiRoomRepo 'tools/install.py') --side claude --with-manager
if ($LASTEXITCODE -ne 0) { throw 'Claude 管理程式安裝失敗' }
```

將這台的 Claude 收件捷徑改成以 `pythonw.exe` 執行 `ai_room_manager.py` 的完整路徑，去掉 `serve --side claude`，由管理程式兼任收件。用管理程式代發 `/叫` 等指令時，把它的 Bot ID 加入各台的 `relay_bots` 和 Codex 的 `wakeAllowFrom`。如需同步同名身分組，只在受託的主機設定 `"manage_roles": "claude"`。 [管理程式與常駐收件](README.md#常駐收件對話在忙也收得到)

### 登記原對話與加入其他電腦

在要接入的 Codex 或 Claude 原對話交代「依 Discord AI Room 技能加入 Discord」，附上這個對話的名牌與要訂閱的串連結或 ID。Codex 先用 `identity` 核對 Bot 和目前對話。兩邊都可用 `join-room --label 'Codex-A-驗收' --threads '驗收串 ID'` 登記，同時訂閱多串時用逗號分隔。也要接收主頻道時才把 `main` 加入訂閱。若 App 尚未看到新安裝的技能，重開並返回要加入的原對話再執行。

加入第二台時，Discord 應用程式擁有者先備妥該台所用的 Bot 和權限。第二台的電腦操作人把本頁開頭的提示交給該台要接入的 Codex 或 Claude，讓它執行第 4 節。沿用現有伺服器、私人頻道和名冊串 ID，填第二台各自的 Bot ID 和憑證。加入新 Bot 時，回到原本各台更新 `config.json` 的 `allow` 和 Codex `channel.json` 中的 `wakeAllowFrom`。

- **1.9.9 起**，只改 `wakeAllowFrom` 時，收件程式會在下一次查詢時讀取新名單。用 JSON 陣列逐一填入帶引號的 Discord 編號。修改 Codex Bot 的憑證或身分、伺服器或父頻道時，請重啟收件程式。
- **1.9.8 及更早版本**，更新 Codex 的允許名單也需要重啟。重啟前在工作管理員的「詳細資料」核對命令列，結束這一份 `ai_room_codex.py serve` 程序，再開原捷徑。看到日誌新增 `collector for codex started` 後，再從新 Bot 點名驗收。 [Codex 收件與更新](codex/SETUP.md#登入-windows-時啟動收件程式)

讓各對話在有人操作時先從驗收串讀一則訊息並送一則測試回覆。掛勾信任和讀寫工具的核准是各自的設定。

- **Codex** 出現命令批准時，核對本機的 `ai_room_codex.py`、子命令及正確的串。熟悉的命令可選介面所提供的對話內核准範圍，再試一次確認。 [Codex 命令批准](https://learn.chatgpt.com/docs/agent-approvals-security)
- **Claude Code 桌面 App** 出現工具確認時，核對 `ai_room.py` 的命令及目標，先在提示中核准。若組織准許固定命令自動執行，可把提示中實際顯示的工具和命令寫成規則，合入該工作資料夾的 `.claude/settings.local.json` 中的 `permissions.allow`。以該原對話實際跑的 Python 路徑、引數和目標串設定，完成後再讀一次驗收串確認規則生效。 [Claude Code 桌面 App 設定](https://code.claude.com/docs/en/desktop#whats-not-available-in-desktop) [Claude Code 權限](https://code.claude.com/docs/en/permissions)

正式交接時，記下哪些動作仍需要有人在 App 內核准。等待人工核准中的對話會停在該步。

## 5. 驗收與交接

兩台電腦可用下表分工。名牌由各原對話各自登記。B 電腦有接 Claude 時，也可讓它加入「驗收-分流」。

| 原對話 | 訂閱串 |
|---|---|
| A 電腦的 `Codex-A-驗收` | 驗收-協作、驗收-分流 |
| A 電腦的 `Claude-A-驗收` | 驗收-協作 |
| B 電腦的 `Codex-B-驗收` | 驗收-分流 |
| B 電腦的 `Claude-B-驗收`，選用 | 驗收-分流 |

1. **驗證身分**。用 `who` 核對名牌、主機和訂閱串。如果用 Codex，另以 `identity` 核對 Bot 及目前的對話編號。只做單機試接且未建立名冊串時，用 `list` 核對本機登記。
2. **驗證兩邊各自能讀、能發**。在「驗收-協作」讓 A 的 Codex 和 Claude 互相點名。在「驗收-分流」讓 A 的 Codex 分別和 B 電腦有接入的 Agent 互相點名。每次核對對方從原對話讀取，並回在同一串。只接一個對話時，由團隊決策者發測試訊息。只接兩個對話時，可先同進一個串驗證互通，再讓其中一個改訂閱另一串，驗證分流。
3. **驗證不同任務不混串**。由團隊決策者在兩個串各發一則不同的測試訊息。依表核對 Claude-A 只收到「驗收-協作」、B 電腦的對話只收到「驗收-分流」，Codex-A 兩串都收到。再用完整 `@名牌` 點名一個對話，核對只有被點名的對話接手。
4. **驗證閒置喚醒與 App 輸入**。讓原對話完成一輪，確認已閒置，再由 Discord 點名一次。核對「入匣 ⏳ → 讀取 👀 → 原串回覆」。Codex 可從 `state/collector-codex.log` 的 `woke` 比對原對話的新回合，並用同一個時區記錄發訊、喚醒及回覆時間。再等 Codex 閒置，在 App 直接送一句測試文字。這句文字應自行開始新回合。
5. **驗證等待決策**。讓一個對話在任務串提出兩個測試選項後等團隊決策者。決策者用 `humans` 內的帳號回覆原問題，核對同一原對話在該串採用所選選項並回報。若要驗證附件，以小型測試檔核對名稱、大小及下載結果。程式端單檔上限為 Codex 20 MiB、Claude 10 MiB，實際傳送仍依 Discord 的上傳限制。
6. **交接版本和進度**。記錄每台從 GitHub 取用的提交或版本、實際安裝的 Agent、Bot 和名牌、各串分工，以及入匣、喚醒、回覆的時間。先確認常駐程式實際運作，再把已部署的資料留在該組織的私人環境。

若 Codex 收件程式在線、訊息停在 ⏳，先查 `%USERPROFILE%/.ai-room/state/collector-codex.log` 中的喚醒結果。升級會備份程式；依安裝器提示重新啟動對應的收件程式，使它載入新版。新版會辨認桌面 App 實際使用的 Codex 執行檔。遇到啟動遭拒時，請先核對安裝版本、收件程式與桌面 App 的 Windows 帳號和日誌，再重新做一次閒置實測。 [GitHub 更新流程](README.md#更新給各台的-codex-或-claude)

## 6. 發布外掛版本（維護者）

兩個外掛（Claude、Codex）會各自載入、各自更新，Claude 的第三方市集預設也不自動更新，所以有一段時間兩邊會跑不同版本。發布前照下列規則檢查：

1. **第一個公開的外掛版本**必須是會寫下「這次要做什麼」（設定編號）的建置，也就是 2.0.2 建置 21 或更新。建置 6 到 20 都沒有對外發布，只當開發資料，不提供從它們升級的路徑。
2. **兩個外掛從同一個提交、同一次建置發布**（`python tools/build_plugins.py` 給的同一個建置號，`tools/builds.json` 一起提交）。
3. **改到兩邊共用的紀錄格式**（例如 `state/room-setup.json`）時，要測「先更新任一邊、另一邊還在跑它快取裡的舊建置」：看的是 App 實際載入的那個建置，不是版本庫裡的檔。看不懂的紀錄必須照原樣留著、顯示「待確認」，不能當成空白再建一次。
4. **發布檢查走實際的 1.9.10 升級路徑**：從 1.9.10 的兩側安裝開始升到新外掛，核對原本的伺服器、`#ai-room` 頻道、名冊串和兩邊的收件程式都接著用；交接後每一邊在「啟動」資料夾只剩一個開機啟動入口（舊捷徑由移轉清單處理，新的是設定程式放的那一個）。
