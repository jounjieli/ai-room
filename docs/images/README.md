# 教學圖與重製方式

[回首頁](../../README.md) · [安裝指南](../setup.md) · [管理中心](../manager.md)

## 管理中心實際介面

[src/manager.ps1](src/manager.ps1) 載入管理中心原有的 WPF 介面與名冊事件處理函式，使用虛構的資料，在記憶體中排版並加上步驟編號。程式不開啟使用者的視窗，不送出 Discord 訊息，也不寫入本機名冊。畫面呈現操作前後的範例，無法用來證明實機已收件。

從儲存庫根目錄用 Windows PowerShell 執行，會覆寫本目錄中下表的九張 PNG。若要先看成品，可加 `-OutputDir` 指定另一個已存在的資料夾。

```powershell
powershell.exe -NoProfile -STA -File docs/images/src/manager.ps1
```

| 畫面 | 圖檔 |
|---|---|
| 總覽 | [manager-home.png](manager-home.png) |
| 安裝與設定 | [manager-setup.png](manager-setup.png) |
| 依討論串看全部名牌 | [roster-thread.png](roster-thread.png) |
| 依名牌看未加入 | [roster-person.png](roster-person.png) |
| 加入後反查 | [roster-joined.png](roster-joined.png) |
| 建立討論串 | [roster-create.png](roster-create.png) |
| 訊息與喚醒 | [manager-wake.png](manager-wake.png) |
| 診斷與修復 | [manager-check.png](manager-check.png) |
| 更新與移除 | [manager-update.png](manager-update.png) |

重新產圖時，先核對範例版號、操作名稱和實際程式相符。`manager.ps1` 以帶 BOM 的 UTF-8 儲存，讓 Windows PowerShell 能正確讀取中文。版面變更後請逐張檢查標記位置，尤其是捲動區域。請勿以真實工作階段截圖覆蓋示範資料。

## 首次安裝與 Discord

[安裝前的 Codex](first-empty.png) 與[安裝後的 Claude](first-installed.png) 是 Windows 在獨立空白使用者設定目錄下，以本版管理中心搭配建置 124 外掛，從 WPF 畫面直接輸出。電腦名稱使用 DEMO。先開啟尚未安裝的平台，再以管理中心的安裝流程安裝外掛、重新讀取設定進度。兩張圖均未接入 Discord。[金鑰專用視窗](first-keybox.png)只拍攝尚未填入任何內容的第 4 步。請勿用日常使用的名冊或金鑰重製。

[Discord 截圖教學](../discord.md)裡的 `discord-*.jpg` 是在 Discord 網頁版與開發者後台實際操作時擷取的局部畫面。只保留測試資料。更新時請避開個人帳號、私訊、識別碼、授權網址和權杖，不要擷取顯示金鑰的畫面。

其他附外部連結的截圖與動圖透過原站網址載入，來源為 Discord 說明中心、Discord 開發者支援和 discord.py 文件。各段附原文連結。更新時請用 GitHub 頁面核對圖片、說明和現行按鈕位置，也請檢查 README 和安裝指南中重複引用的圖片。下方的重製工具只處理本庫自製的圖。

## 說明圖

以下五張是 HTML 繪製的示意圖，採用 [fig.css](src/fig.css) 共用樣式。產圖使用 [render.py](src/render.py)、Chrome 和 Python 的 Pillow。Chrome 不在預設位置時，設定 `CHROME` 環境變數。

| 圖檔 | 原始檔 |
|---|---|
| [整體運作](overview.png) | [overview.html](src/overview.html) |
| [Discord 交辦](discord-example.png) | [discord-example.html](src/discord-example.html) |
| [市集與資料夾安裝](install-paths.png) | [install-paths.html](src/install-paths.html) |
| [八步設定](setup-steps.png) | [setup-steps.html](src/setup-steps.html) |
| [機器人選項](bot-settings.png) | [bot-settings.html](src/bot-settings.html) |

只改一張圖時，將下面兩個檔名換成該圖的檔名。

```powershell
python docs/images/src/render.py docs/images/src/bot-settings.html docs/images/bot-settings.png
```

發布前請檢查文字可讀、圖文相符、連結有效。勿帶入真實帳號、頭像、伺服器或電腦名稱、專案、名牌、編號、金鑰、使用者路徑及可識別環境的中繼資料。
