# 從安裝到第一次 Discord 回覆

[回首頁](../README.md) · **[Discord 截圖教學](discord.md)** · [管理中心](manager.md) · [第二個平台或電腦](#加入另一個平台或電腦)

先讓一個對話回覆一則測試訊息，再加其他對話。準備好 Windows、Discord 帳號和一個你能管理的私人伺服器。還沒有伺服器，可以在第 2 步建立。Codex 和 Claude Code 選一種就能開始。

![每台電腦自行查收同一個私人頻道，依名牌把訊息送到各自的原對話。](images/overview.png)

## 安裝前檢查

先選一個平台，依官方指南安裝、登入並確認原對話能收到一般回覆。請準備可使用該平台的帳號或組織授權。Discord 與 AI 平台分開登入。

| 平台 | 安裝與登入 | 在 Windows PowerShell 檢查 |
|---|---|---|
| Codex | [Windows 桌面版](https://developers.openai.com/codex/app/windows) 和 [Codex 入門](https://developers.openai.com/codex/quickstart)。想直接打字又能讓 Discord 喚醒原對話，請使用桌面版。 | `codex --version`，再執行 `codex plugin --help` |
| Claude Code | [Windows 安裝指南](https://code.claude.com/docs/en/setup)。使用終端機的 Claude Code 或桌面版的 Code 分頁。 | `claude --version`，再執行 `claude plugin --help` |

按 Windows 鍵，搜尋 **PowerShell** 並開啟。看到版本號和外掛指令說明後，就能用命令列安裝。如果找不到指令，安裝對應的命令列工具後重開 PowerShell。只有 Claude Code 介面時，可走[對話內安裝](#claude-code)。能顯示版本但沒有 `plugin` 子命令時，先更新該平台。

**想用管理中心**，再檢查 Python。在 PowerShell 分別執行以下兩行。

```powershell
Get-Command python.exe -All | Select-Object -ExpandProperty Source
python --version
```

要有 Python 3.9 以上的可用程式。若第一行只列出 `\WindowsApps\` 的路徑，管理中心會略過這個入口。若找不到 Python、跳到商店或版本太舊，請直接走[先裝外掛](#先裝外掛)，用原設定面板準備專用 Python。

## 選一種安裝方式

| 你目前的情況 | 從哪裡開始 |
|---|---|
| 電腦有可用的 Python 3.9 以上，想用視窗設定 | [管理中心安裝](#管理中心安裝) |
| 還沒有 Python，或只想從 App 裝外掛 | [先裝外掛](#先裝外掛)，再由原面板準備專用 Python |
| 總覽已列出外掛 | 選平台的「查看設定」，按「讀取設定進度」，接著做未完成的步驟 |
| 已經收得到訊息，只要再加對話 | [登記其他對話](#登記其他對話)，不必重裝或重設金鑰 |

## 管理中心安裝

1. [下載 main 的 ZIP](https://github.com/jounjieli/ai-room/archive/refs/heads/main.zip)，在檔案總管選「解壓縮全部」。若解開後還有同名資料夾，開到直接看見 `manage.cmd`、`README.md`、`plugins` 和 `tools` 的那一層。
2. 將整個資料夾放在要長期保留的位置，再雙擊 `manage.cmd`。管理中心會呼叫 Codex 或 Claude 的命令列工具，請先安裝你要用的平台。首次安裝可把此資料夾登記為 `ai-room` 市集來源，之後請勿搬移或刪除。
3. 選 **安裝與設定 → Codex 或 Claude → 安裝或更新**。確認畫面顯示的對象，再執行。已經有同名市集時，先核對來源，避免同時登記兩份。
4. [重新載入外掛](#載入外掛)，回到同一平台按「讀取設定進度」。右邊顯示下一步，左邊有操作按鈕。視窗較矮時，左欄可向下捲動。

**安裝前**　先選 Codex 或 Claude。右欄顯示「尚未安裝」時，按左欄第 1 步的「安裝或更新」。若顯示停用，先到該應用程式啟用外掛，再回管理中心按「重新整理」。若顯示內容不同，到「更新與移除」比對版本。

![空白設定的 Codex 頁，右欄引導首次使用者安裝，左欄第 1 步可安裝外掛](images/first-empty.png)

**安裝後**　先[讓應用程式載入外掛](#載入外掛)，回到同一平台按「讀取設定進度」。下圖 Claude 已找到外掛，還沒設定 Discord。此時按「檢查環境」，通過後按「開始設定」。如果你已經設定過，依右欄指示接續，保留現有的機器人和金鑰。

> 第一次收件從第 8 步啟動。「啟用新版收件」是已完成設定、更換版本時才用的按鈕。舊版管理中心若先提示「未找到對應版本」，請按上面的安裝步驟，或下載新版管理中心。

![安裝後的 Claude 頁，左上角讀取設定進度和開始設定，右側顯示首次設定](images/first-installed.png)

以下是有步驟編號的介面導覽。右上角的指令要貼到**想讓 Discord 喚醒的那個對話**。

![管理中心的安裝與設定。先選平台，再讀取設定進度，右上角可複製要在原對話送出的指令。](images/manager-setup.png)

### Windows 擋下啟動時

- 看不到 `manage.cmd`？在檔案總管開啟「檢視 → 顯示 → 副檔名」。確認已解壓縮**整包**，且同層有 `tools` 和 `plugins`。
- 若出現「未經數位簽署」，先核對 ZIP 來源是 [jounjieli/ai-room](https://github.com/jounjieli/ai-room)。在解壓縮後含有 `manage.cmd` 的資料夾，點檔案總管的網址列，輸入 `powershell` 再按 Enter。以下指令用來核對啟動腳本。

```powershell
Get-FileHash .\tools\RoomControl.ps1 -Algorithm SHA256
```

比對 [GitHub 同版 SHA256SUMS](../SHA256SUMS) 的 `tools/RoomControl.ps1` 那一行。若不同，先停止執行，確認下載版本及來源。這只檢查指定檔案。確認信任整包且電腦管理原則允許時，對原 ZIP 按右鍵 → 內容 → 一般，若有「解除封鎖」選項，勾選並套用，再解壓縮到新資料夾。若受組織政策限制，請交由管理員處理。無須調低整台電腦的執行原則。[Microsoft 執行原則說明](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_execution_policies)

## 先裝外掛

已從管理中心安裝可跳到[載入外掛](#載入外掛)。其餘讀者可在 PowerShell 試 `git --version`。有 Git 就用 GitHub 來源，沒有 Git 就用解壓縮後的資料夾。**同一平台選一種來源即可**。下圖列出兩條路徑，指令可從圖下方複製。

![命令列安裝路徑。左側使用 GitHub 來源，右側使用已解壓縮的本機資料夾。](images/install-paths.png)

### Codex

在 **PowerShell** 一次執行一行。第一行加入市集，成功後再執行第二行安裝。

```powershell
codex plugin marketplace add jounjieli/ai-room
codex plugin add discord-ai-room@ai-room
```

沒有 Git 時，先[下載並解壓縮](#管理中心安裝)，改用這兩行。請把範例資料夾換成實際位置，保留雙引號，路徑中有中文或空格也能使用。

```powershell
codex plugin marketplace add "C:\ai-room-main"
codex plugin add discord-ai-room@ai-room
```

**只裝了桌面版，PowerShell 找不到 Codex**，請先確認命令列工具是否已安裝。用下面這行查目前電腦實際可用的程式位置，找不到就回到[安裝前檢查](#安裝前檢查)。

```powershell
Get-Command codex.exe -All -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
```

若命令列工具安裝在未加入 PATH 的位置，可用已確認的完整路徑。例如，只有在本機確實有此檔案時，才把指令開頭的 `codex` 換成 `& "$env:LOCALAPPDATA\Programs\OpenAI\Codex\bin\codex.exe"`。

### Claude Code

在 **Claude Code 對話輸入框** 一次送一行。可用終端機裡的 Claude Code，或 Claude 桌面版的 Code 分頁。

```text
/plugin marketplace add jounjieli/ai-room
/plugin install discord-ai-room@ai-room
```

沒有 Git 時，改在 **PowerShell** 執行，將雙引號裡的路徑換成實際解壓位置。含空格或中文的路徑也要保留雙引號。

```powershell
claude plugin marketplace add "C:\ai-room-main"
claude plugin install discord-ai-room@ai-room
```

若有 Git 且偏好 PowerShell，也可依序執行 `claude plugin marketplace add jounjieli/ai-room` 和 `claude plugin install discord-ai-room@ai-room`。

## 載入外掛

| 平台 | 載入與檢查 | 在要登記的對話開啟設定 |
|---|---|---|
| Codex | 完整關閉再開啟。到「設定 → 掛勾」核對 `discord-ai-room` 的 `PostToolUse`、`Stop`、`Interrupt`。確認內容與來源後信任，並檢查目前專案已啟用。 | 開啟對話旁的「DC 平台設定」，或輸入 `$dcroom-setup`。 |
| Claude Code | 輸入 `/reload-plugins` 重新載入。若還看不到指令，完整退出再開啟。 | 輸入 `/dcroom-setup`，或按「DC 平台還沒設定」旁的「打開」。 |

還沒有 Python 時，從原面板第 1 步準備討論室專用的版本。面板會先詢問，再從 python.org 下載並核對檔案。Codex 面板打不開時，直接在原對話送出 `$dcroom-setup 請在對話裡帶我完成設定`。已有一邊可用時，兩邊可共用同一份 Python。

## 第一次設定

管理中心和原設定面板共用設定進度。第 1 步的「裝外掛」也會檢查執行環境。第 7 步要回到原對話，這樣測試才會喚醒你選的那一個。

![以 Claude 原設定面板為例，依序準備環境、伺服器、機器人、金鑰、邀請、頻道、對話登記與驗收。](images/setup-steps.png)

### 1 到 3　準備環境和機器人

[開啟 Discord 截圖教學](discord.md)可逐張對照。**第 2 步在 Discord 選伺服器，第 3 步換到瀏覽器建立機器人。**

1. **檢查環境**。確認外掛已載入。若右欄顯示已有設定，從提示的步驟繼續。需要建立新設定才按「開始設定」。
2. **指定伺服器**。在 Discord 左欄按 ＋ → 建立自己的（Create My Own），或選自己的私人伺服器。在文字頻道名稱上按右鍵複製連結，填到第 2 步按「指定伺服器」。找不到選單時改用[伺服器 ID 動圖教學](discord.md#取出伺服器資料)。

![Discord 繁中畫面，選最上面的建立自己的](images/discord-new-server.jpg)

[Discord 官方建服說明](https://support.discord.com/hc/zh-tw/articles/204849977) · [看新伺服器與頻道位置](discord.md#建立伺服器)

3. **建立機器人**。按「開啟 Discord 開發者頁面」或前往 [Developer Portal](https://discord.com/developers/applications)，按「新建應用程式」（New Application），完成畫面要求的驗證。若進度已顯示第 4 步，請先做完下表。每換一頁前按「儲存變更」。[看 New Application 和 Bot 的實際位置](discord.md#建立機器人)

![機器人設定示意。先將 Install Link 設成 None 並儲存，再關閉 Public Bot、開啟 Message Content Intent。](images/bot-settings.png)

| 開發者頁面 | 設定項目 | 此外掛需要的值 |
|---|---|---|
| Installation | Install Link | None |
| Bot | Public Bot | 關閉。若無法關閉，先回 Installation 儲存上面的變更。 |
| Bot | Message Content Intent | 開啟，讓機器人讀取訊息內容。 |

### 4 到 6　讓機器人進入私人頻道

| 要完成的事 | 管理中心 | Claude 原設定面板 |
|---|---|---|
| [貼金鑰](discord.md#取得金鑰) | 開啟金鑰專用視窗 | 打開金鑰視窗 |
| [邀請與授權](discord.md#邀請機器人) | 取得邀請連結 → 核對邀請 | 打開邀請連結 → 邀請好了，再檢查 |
| [建頻道與認人](discord.md#確認本人) | 建立或尋找頻道 → 核對 | 建 #ai-room 頻道 → 是我 |
| 登記與開始收件 | 複製原對話驗收指令 → 預覽啟動與驗收 | 登記這個對話 → 啟動收件程式 |

4. **輸入金鑰**。若已啟用[助手背景配對](pairing.md)，新 Bot 尚無權杖時，請本人或已獲這次明確授權的助手按「重設權杖」並確認。遇到多重認證由本人完成，看到「複製」就停在該頁，跳過手動輸入。手動設定時，第一次建立機器人時，先按「開啟金鑰專用視窗」，在 Bot 頁取得 Token 後只在該視窗貼上，再按「核對金鑰」。既有機器人已正常收件時不必重設 Token，重設會讓舊金鑰失效。
5. **邀請機器人**。只測文字收件可先略過斜線指令。若需要斜線指令和名牌身分組，在管理中心先選負責的平台，勾「一併設定斜線指令與名牌身分組」再取得邀請連結。核對伺服器和權限，在 Discord 完成授權，回來按「核對邀請」。Claude 原面板在邀請時也能選擇，第 8 步可能再出現常駐小程式選項。

![Discord 授權後可在伺服器右側成員清單找到機器人，紅框是範例位置](https://support.discord.com/hc/article_attachments/22010331765911)

上圖出自 [Discord 官方應用程式指南](https://support.discord.com/hc/en-us/articles/21334461140375-Using-Apps-on-Discord)。請找自己建立的機器人名稱，授權完成時它可能尚未上線。

6. **核對頻道與身分**。新房間按「建立或尋找頻道」。已有私人頻道時貼頻道連結或編號，按「指定頻道」。看到機器人的確認提示後，用自己的 Discord 帳號在該頻道送出一則只有 `!我` 的訊息。回面板核對帳號，確定是本人再確認。

> [!WARNING]
> 金鑰只給專用視窗。請別把 Token、設定檔或含有金鑰的畫面傳給助手。若金鑰已外洩，請在 Discord 重設該機器人的 Token，再回第 4 步更新。

### 登記原對話並驗收

7. **登記**。按右上角「複製 `$dcroom-setup`」（Codex）或「複製 `/dcroom-setup`」（Claude），再貼到想讓 Discord 喚醒的對話。第 7 步的「複製原對話驗收指令」也會複製同一條指令。依提示登記並記下名牌。若管理中心說「尚未指定驗收對話」，先在這個對話完成第 7 步。
8. **啟動並驗收**。可在原面板完成，或在管理中心按「預覽啟動與驗收」，核對名牌再確認。這一步可能啟動收件、設定登入啟動並送出 Discord 測試。若 Codex 面板合併第 7、8 步，照畫面提示在原對話送一句話，等它回完再看測試。

**核對第 8 步。** [查看兩個 Bot 實際點名的截圖](discord.md#先測主頻道)。畫面中的「不用回覆」適用於自動測試。下一步可以自行點名測試收發。

**再試一次**。Codex 桌面程式保持開啟。Claude Code 請保留原對話的終端機或 Code 分頁，若重開過，先接回該對話。等這一輪完全結束。先在 Discord 的 `#ai-room` 主頻道打 `!名冊`，把下例的名牌換成剛登記的完整名牌，再送到該頻道。

```text
@Codex-後端 請在這個頻道只回覆一次「連線成功 A7」。
```

確認原對話自動啟動、讀取新訊息，而且同一頻道出現相符的回覆。通過後再[換代號測試討論串](discord.md#測試討論串)。若測試時還在工作，本次只能證明忙碌時可收件。若要驗證待命喚醒，等它回完後再用新代號測。[查看待命與排錯](manager.md#收到了卻沒有回覆)

## 登記其他對話

在**另一個要參與的原對話**說「加入 Discord，名牌用 Codex-校稿」。名牌要能區分工作，使用一般對話，避免用完成工作後就結束的子代理。到 Discord 查 `!名冊`，再用[討論串與名冊](manager.md#討論串與名冊)選擇它要跟進的串。同一平台上的多個對話可共用機器人。

## 加入另一個平台或電腦

**同機加 Claude 或 Codex**。第一個平台完成後，切換到另一個平台。

1. 安裝並載入第二邊的外掛，按「讀取設定進度」→「檢查環境」→「開始設定」。核對右欄顯示沿用本機討論室。保留已有的伺服器、頻道與 Python。
2. 第 3 至 5 步為這一邊建立獨立的應用程式，輸入它自己的金鑰，再邀請到**同一個伺服器**。不要重設第一個機器人的權杖。
3. 第 6 步按「核對沿用設定」。第一邊的機器人可能會補上私人頻道權限。若第 6 步尚未通過，先核對兩個機器人都在同一個伺服器，第二個也能看見收件頻道。[看圖把第二個 Bot 加入私人頻道](discord.md#第二個機器人看不到私人頻道)。
4. 第 7、8 步要在**第二個平台**的目標對話完成。名冊應顯示兩張不同的名牌，請用不同代號分別測試。

**另一台電腦**。在該機安裝，選同一個私人伺服器和頻道。每台電腦的每個平台各用自己的機器人。確認新機器人能看到該頻道及名冊，並檢查雙方的允許名單。請勿把整份 `.ai-room` 或金鑰複製到新機。

**跨機驗收**。在各自電腦把兩個名牌加入同一串，重新整理名冊。先逐一點名，再讓兩個對話各向對方送一次不同代號，核對收件名牌和回覆來源。若只有本人能叫醒，請查[機器人與轉送設定](operations.md#跨機與轉送)。

[下一步，管理討論串與名冊](manager.md#討論串與名冊) · [回首頁](../README.md)
