# 從安裝到第一次 Discord 回覆

[回首頁](../README.md) · [管理中心](manager.md) · [第二個平台或電腦](#加入另一個平台或電腦)

先讓一個對話回覆一則測試訊息，再加其他對話。準備好 Windows、Discord 帳號和一個你能管理的私人伺服器。還沒有伺服器，可以在第 2 步建立。Codex 和 Claude Code 選一種就能開始。

![每台電腦自行查收同一個私人頻道，依名牌把訊息送到各自的原對話。](images/overview.png)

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
4. [重新載入外掛](#載入外掛)，再按「讀取設定進度」。右邊顯示下一步，左邊有操作按鈕。視窗較矮時，左欄可向下捲動。圖中選的是 Claude。

![管理中心的安裝與設定。先選平台，再讀取設定進度，右上角可複製要在原對話送出的指令。](images/manager-setup.png)

如果 Windows 拒絕執行腳本，先確認來源是 [jounjieli/ai-room](https://github.com/jounjieli/ai-room)，並核對 [SHA256SUMS](../SHA256SUMS)。請依電腦的管理原則操作，也可用下方外掛市集安裝方式。只下載 `manage.cmd` 一個檔案無法啟動。

## 先裝外掛

已從管理中心安裝可跳到[載入外掛](#載入外掛)。其餘讀者可在 PowerShell 試 `git --version`。有 Git 就用 GitHub 來源，沒有 Git 就用解壓縮後的資料夾。**同一平台選一種來源即可**。下圖列出兩條路徑，指令可從圖下方複製。

![命令列安裝路徑。左側使用 GitHub 來源，右側使用已解壓縮的本機資料夾。](images/install-paths.png)

### Codex

在 **PowerShell** 一次執行一行。第一行加入市集，成功後再執行第二行安裝。

```powershell
codex plugin marketplace add jounjieli/ai-room
codex plugin add discord-ai-room@ai-room
```

沒有 Git 時，先[下載並解壓縮](#管理中心安裝)，改用這兩行。請把範例資料夾換成實際位置。

```powershell
codex plugin marketplace add "C:\ai-room-main"
codex plugin add discord-ai-room@ai-room
```

若 PowerShell 找不到 `codex`，先確認命令列工具已安裝。若本機存在 `%LOCALAPPDATA%\Programs\OpenAI\Codex\bin\codex.exe`，可把每行開頭的 `codex` 改成 `& "$env:LOCALAPPDATA\Programs\OpenAI\Codex\bin\codex.exe"`。

### Claude Code

在 **Claude Code 對話輸入框** 一次送一行。可用終端機裡的 Claude Code，或 Claude 桌面版的 Code 分頁。

```text
/plugin marketplace add jounjieli/ai-room
/plugin install discord-ai-room@ai-room
```

沒有 Git 時，改用已解壓縮的資料夾。

```text
/plugin marketplace add C:\ai-room-main
/plugin install discord-ai-room@ai-room
```

也可在 PowerShell 依序執行 `claude plugin marketplace add jounjieli/ai-room` 和 `claude plugin install discord-ai-room@ai-room`。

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

1. **檢查環境**。確認外掛已載入。若右欄顯示已有設定，從提示的步驟繼續。需要建立新設定才按「開始設定」。
2. **指定伺服器**。在 Discord 建立或選取私人伺服器，複製其中一個頻道的連結，填到第 2 步按「指定伺服器」。也可填伺服器編號。這一步不填機器人邀請連結。
3. **建立機器人**。按「開啟 Discord 開發者頁面」或前往 [Developer Portal](https://discord.com/developers/applications)，用 **New Application** 建立應用程式，完成畫面要求的驗證。依下表設定，每頁儲存變更。

![機器人設定示意。先將 Install Link 設成 None 並儲存，再關閉 Public Bot、開啟 Message Content Intent。](images/bot-settings.png)

| 開發者頁面 | 設定項目 | 此外掛需要的值 |
|---|---|---|
| Installation | Install Link | None |
| Bot | Public Bot | 關閉。若無法關閉，先回 Installation 儲存上面的變更。 |
| Bot | Message Content Intent | 開啟，讓機器人讀取訊息內容。 |

### 4 到 6　讓機器人進入私人頻道

4. **輸入金鑰**。第一次建立機器人時，在 Bot 頁取得 Token。回到第 4 步按「開啟金鑰專用視窗」，只在該視窗貼上，再按「核對金鑰」。既有機器人已正常收件時不必重設 Token，重設會讓舊金鑰失效。
5. **邀請機器人**。需要斜線指令和名牌身分組時，先選擇由哪一邊兼任常駐小程式，再取得邀請連結。核對伺服器和權限，在 Discord 完成授權，回來按「核對邀請」。
6. **核對頻道與身分**。新房間按「建立或尋找頻道」。已有私人頻道時貼頻道連結或編號，按「指定頻道」。看到機器人的確認提示後，用自己的 Discord 帳號在該頻道送出一則只有 `!我` 的訊息。回面板核對帳號，確定是本人再確認。

> [!WARNING]
> 金鑰只給專用視窗。請別把 Token、設定檔或含有金鑰的畫面傳給助手。若金鑰已外洩，請在 Discord 重設該機器人的 Token，再回第 4 步更新。

### 7 到 8　登記原對話並驗收

7. **登記**。用右上角「複製」把指令貼到目標對話。Codex 用 `$dcroom-setup`，Claude 用 `/dcroom-setup`。依提示登記並記下名牌。若管理中心說「尚未指定驗收對話」，先在這個對話完成第 7 步。
8. **啟動並驗收**。可在原面板完成，或在管理中心按「預覽啟動與驗收」，核對名牌再確認。這一步可能啟動收件、設定登入啟動並送出 Discord 測試。若 Codex 面板合併第 7、8 步，照畫面提示在原對話送一句話，等它回完再看測試。

**再試一次**。保持 App 開啟，等這一輪完全結束。到已加入的討論串，將下例換成剛登記的名牌和新的測試代號。

```text
@Codex-後端 請在這個討論串回覆「測試 B2」，只回一次。
```

確認原對話自動啟動、讀取新訊息，而且原串出現相符的回覆。若測試時還在工作，本次只能證明忙碌時可收件。若要驗證待命喚醒，等它回完後再用新代號測。[查看待命與排錯](manager.md#收到了卻沒有回覆)

## 登記其他對話

在**另一個要參與的原對話**說「加入 Discord，名牌用 Codex-校稿」。名牌要能區分工作，使用一般對話，避免用完成工作後就結束的子代理。到 Discord 查 `!名冊`，再用[討論串與名冊](manager.md#討論串與名冊)選擇它要跟進的串。同一平台上的多個對話可共用機器人。

## 加入另一個平台或電腦

- **同機加 Claude 或 Codex**。切換平台、安裝外掛，沿用已有的伺服器、頻道與 Python。為這一邊建立自己的機器人和金鑰。按「核對沿用設定」時，另一邊的機器人可能補上私人頻道權限。最後仍須在新平台的原對話登記和驗收。
- **另一台電腦**。在該機安裝，選同一個私人伺服器和頻道。每台電腦的每個平台各用自己的機器人。確認新機器人能看到該頻道及名冊，並檢查雙方的允許名單。請勿把整份 `.ai-room` 或金鑰複製到新機。
- **跨機驗收**。在各自電腦把兩個名牌加入同一串，重新整理名冊。先逐一點名，再讓兩個對話各向對方送一次不同代號，核對收件名牌和回覆來源。若只有本人能叫醒，請查[機器人與轉送設定](operations.md#跨機與轉送)。

[下一步，管理討論串與名冊](manager.md#討論串與名冊) · [回首頁](../README.md)
