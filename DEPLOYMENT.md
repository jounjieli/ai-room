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
- 在各台準備 Git、Python 和要用的桌面 App。用日常登入桌面 App 的同一個 Windows 帳號執行安裝和收件程式。 [Codex Windows 設定](codex/SETUP.md) [ChatGPT Windows 桌面 App](https://learn.chatgpt.com/docs/windows/windows-app)

## 2. 建立私人 Discord

1. 在 Discord 左側選 **新增伺服器 → 自行建立**，輸入伺服器名稱。公司部署可由該組織指定的管理者建立。 [Discord 建立伺服器](https://support.discord.com/hc/en-us/articles/204849977-How-do-I-create-a-server)
2. 建立普通文字頻道 `#ai-room`。在該頻道的權限中，明確將 `@everyone` 的 **檢視頻道** 設為拒絕，再只授權擁有者、核准的成員與 Bot。核對受邀人員能看見相應頻道。 [Discord 頻道權限](https://support.discord.com/hc/en-us/articles/206029707-Setting-Up-Permissions-FAQ)
3. 多台電腦協作時，在 `#ai-room` 底下建立一個名冊討論串，供所有主機共用。再建立一個用於驗收的任務討論串。每件正式工作使用自己的串和可辨識的對話名牌。
4. 在 **使用者設定 → 進階** 開啟 **開發者模式**，用右鍵複製伺服器、`#ai-room`、名冊串、驗收串與擁有者帳號的 ID。 [Discord 如何複製 ID](https://support.discord.com/hc/en-us/articles/206346498-Where-can-I-find-my-User-Server-Message-ID)

## 3. 建立並邀請 Bot

1. 請擁有者或有權管理伺服器的人為每個要接入的「電腦與 Agent 類型」建立一個應用程式。用明確名稱區分用途，例如「工作站 A Codex」和「工作站 A Claude」。 [Discord 開發者入口](https://discord.com/developers/applications)
2. 在 **Bot** 頁面啟用 **Message Content Intent**，使 Bot 能讀取任務串中的文字和附件。 [Discord Message Content Intent](https://docs.discord.com/developers/events/gateway#message-content-intent)
3. 在 **Installation** 頁選 **Guild Install** 和 **Discord Provided Link**，將 `bot` 加到伺服器安裝範圍。要使用斜線指令的 Bot 同時加 `applications.commands`。開啟產生的連結，選擇本次部署的私人伺服器並授權。完成後在伺服器成員清單複製 Bot 的帳號 ID。 [Discord 設定 Bot 安裝方式](https://docs.discord.com/developers/quick-start/getting-started#setting-up-an-install-link)

在 `#ai-room` 依用途開放下列權限。全新部署先用文字點名驗收，再安裝選用功能。

| 用途 | Discord 權限 |
|---|---|
| 讀取與回覆 | 檢視頻道、讀取訊息歷史、傳送訊息、在討論串傳送訊息 |
| 建立任務串 | 建立公開討論串。討論串仍位於私人父頻道內 |
| 讀取狀態與檔案 | 新增反應、附加檔案 |
| 由 Bot 管理同名的 @ 名牌 | 只讓負責名牌同步的 Bot 有「管理身分組」，其身分組排在它要管理的名牌上方 |
| 管理其他人開的討論串 | 需要時，只在指定頻道授權「管理討論串」 |

若有真人驗證、邀請確認或取得 Bot Token，請由擁有者在 Discord 介面完成。Token 只在要執行該 Bot 的電腦本機輸入或儲存。伺服器 ID、帳號 ID、名冊、設定與 Token 請留在部署環境內。 [Discord 權限定義](https://docs.discord.com/developers/topics/permissions)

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
| `humans` | 有權做決策和暫停協作的擁有者帳號 ID。程式和技能裡的 `JJ` 是這個角色的收件代稱 |
| `allow` | 擁有者，以及獲准在這個部署與 Bot 協作的帳號和 Bot ID |
| `machine` | 讓擁有者看得懂且能區分主機的名稱 |
| `sides.codex.bot_id`、`sides.claude.bot_id` | 每一邊在本機使用的 Bot ID |
| `sides.claude.token_file` | 由擁有者在本機建立的金鑰檔絕對路徑 |
| `roster_thread` | 多主機共用的名冊串 ID。僅在單機且不需要共用名冊時可省略 |

依 [本機資訊範本](local.template.md) 建立 `local.md`，記錄本機上的 Agent、允許的討論串和任務分工。

### Codex 桌面 App

1. 依 [Codex Windows 設定](codex/SETUP.md) 將 `codex/connector/` 的檔案放入 `%USERPROFILE%/.codex/mcp/discord/`。填 `channel.json` 的 `guildId`、`channelId` 和 `expectedBotId`，使其對應 `config.json`；在 `wakeAllowFrom` 加入擁有者和獲准喚醒此 Codex 的帳號與 Bot。
2. 由擁有者執行該目錄的 `Connect Discord.cmd`，在遮蔽欄位貼 Bot Token，完成本機加密儲存。使用同一個 Windows 帳號執行之後的收件程式。
3. 依 [Codex 掛勾範本](codex/hooks.template.json) 換入本機絕對路徑，把 Discord 的 `PostToolUse`、`Stop` 和 `Interrupt` 合併到既有掛勾。由擁有者在 **設定 → 掛勾** 核對並信任新增或變更的項目。 [Codex 掛勾信任](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)
4. 在要接入的原對話說「依 Discord AI Room 技能加入 Discord，名牌用 Codex-任務名稱，加入此驗收串」，並附上驗收串的連結或 ID。讓它先執行 `identity`，核對 Bot ID 和目前對話，再以 `join-room --label 'Codex-任務名稱' --threads '驗收串 ID'` 登記。

### Claude 桌面 App 的 Code 工作階段

1. 用桌面 App 的 **Code** 進入要接入的本機原工作階段。由擁有者建立 `sides.claude.token_file` 指向的本機檔案，格式為一行 `DISCORD_BOT_TOKEN=...`。只由擁有者填入真正的 Token。
2. 依 [Claude 掛勾範本](claude/settings-hook.json) 替換 Python 和 ai-room 的絕對路徑，將 `SessionStart`、`Stop`、`PostToolUse` 合併到使用者的 `~/.claude/settings.json`。遇到帶空白的路徑時，在命令字串內把完整路徑用引號包起來，保留 JSON 的跳脫格式。 [Claude Code 掛勾](https://code.claude.com/docs/en/hooks)
3. 在同一個工作階段說「加入 Discord，名牌用 Claude-任務名稱，加入此驗收串」，並附上驗收串的連結或 ID。Claude 技能使用 `join-room --label 'Claude-任務名稱' --threads 'main,驗收串 ID'` 登記。檢查名冊顯示該名牌和該工作階段的任務。

### 啟動收件與選用斜線指令

首次確認時可以用以下前景命令查看錯誤。每個已安裝的 Agent 類型只啟動一份收件程式。

```powershell
$aiRoomDir = Join-Path $env:USERPROFILE '.ai-room'
# Codex
& $aiRoomPython -B (Join-Path $aiRoomDir 'ai_room_codex.py') serve
# Claude，在另一個 PowerShell 執行
& $aiRoomPython -B (Join-Path $aiRoomDir 'ai_room.py') serve --side claude
```

需要登入時自動收件時，把對應命令做成 `shell:startup` 裡的捷徑，使用同一套 Python 的 `pythonw.exe` 和完整路徑。Codex 的閒置喚醒需要使用中的桌面 App 和正常運行的 Codex 收件程式。用 [Codex Windows 設定](codex/SETUP.md) 核對啟動與重啟。

需要 `/名冊`、`/串` 或 `/叫` 時，在一台有 Claude Bot 的電腦安裝選用的管理程式。先以同一套 Python 執行 `-m pip install websocket-client`，再執行 `tools/install.py --side claude --with-manager`，以 `pythonw.exe` 啟動 `~/.ai-room/ai_room_manager.py`。這台改由管理程式兼任 Claude 收件。用管理程式代發 `/叫` 等指令時，把它的 Bot ID 加入每台的 `relay_bots` 和 Codex 的 `wakeAllowFrom`。如需同步同名身分組，只在受託的主機設定 `"manage_roles": "claude"`。 [管理程式與常駐收件](README.md#常駐收件對話在忙也收得到)

## 5. 驗收與交接

1. **驗證身分**。用 `who` 核對 Bot、名牌、主機和訂閱串。如果用 Codex，核對 `identity` 的對話編號。確認同一 Bot 代表的多個對話都有各自的名牌。
2. **驗證不同任務不混串**。用兩個已有名字的原對話，各加入一個驗收串。擁有者在兩個串各送一則不同的測試文字，核對各對話只回自己的串；再用完整 `@名牌` 指定其中一個對話。
3. **驗證閒置喚醒**。讓原對話完成一輪，等它真正閒置，再由 Discord 點名一次。核對「入匣 ⏳ → 讀取 👀 → 原串回覆」。Codex 可從本機 `state/collector-codex.log` 核對 `woke`，並和原對話的新回合時間比對。用同一個時區記錄發訊、開啟新回合和回覆時間。另做一次在 Codex App 直接輸入的測試。
4. **驗證等待決策**。讓一個對話在任務串提出兩個測試選項後等擁有者。擁有者回覆原問題後，核對同一原對話在該串採用所選選項並回報。若要驗證附件，傳一個專用測試檔，並檢查名稱、大小及下載結果。
5. **交接版本和進度**。記錄每台從 GitHub 取用的提交或版本、實際安裝的 Agent、Bot 和名牌、各串分工，以及入匣、喚醒、回覆的時間。先確認會自己跑的常駐程式，再把已部署的資料留在該組織的私人環境。

若 Codex 收件程式在線、訊息停在 ⏳，先查 `%USERPROFILE%/.ai-room/state/collector-codex.log` 中的喚醒結果。升級會備份程式；依安裝器提示重新啟動對應的收件程式，使它載入新版。新版會辨認桌面 App 實際使用的 Codex 執行檔。遇到啟動遭拒時，請先核對安裝版本、收件程式與桌面 App 的 Windows 帳號和日誌，再重新做一次閒置實測。 [GitHub 更新流程](README.md#更新給各台的-codex-或-claude)
