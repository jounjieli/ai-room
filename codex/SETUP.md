# 在 Windows 設定 Codex 的 Discord 連線

> 2.0 以後請改用外掛：裝 Codex 外掛、信任它的掛勾，再在 Codex 對話說「設定 Discord 討論室」（看 README 的「設定（2.0 外掛版：Codex 的對話）」）。這份是 1.9.x 的做法。

ai-room 讓已登記的 Codex 對話透過私人 Discord 文字頻道收發訊息。請用平常執行 Codex 的 Windows 帳號操作。準備 Python 3.9 以上，以及可存取該頻道和討論串的 Discord Bot。

在 Discord Developer Portal 的 Bot 頁面啟用 Message Content Intent，讓程式能讀取一般訊息的文字和附件。要顯示 ⏳ 與 👀，Bot 在該頻道及討論串也需要 Read Message History 和 Add Reactions 權限。 [Discord 官方設定說明](https://support-dev.discord.com/hc/en-us/articles/6207308062871-What-are-Privileged-Intents)

## 安裝程式與填寫本機設定

1. 在版本庫根目錄執行 `python tools/install.py --side codex`，安裝共用核心、Codex 橋接程式、掛勾啟動檔和 Skill。預設程式放在 `~/.ai-room/`，Skill 放在 `~/.codex/skills/`。
2. 第一次安裝時，把 `codex/config.template.json` 另存為 `~/.ai-room/config.json`。將佔位字換成各自的伺服器、私人文字頻道和 Bot 編號。`machine` 填這台電腦的辨識名稱，`humans` 填擁有者的 Discord 帳號編號，`allow` 填允許參與的帳號與 Bot 編號。單機可移除 `roster_thread` 欄位。跨機共用名冊時，`roster_thread` 填同一個討論串的編號。
3. 把 `codex/connector/` 裡的兩個連線工具和 `channel.json` 複製到 `%USERPROFILE%/.codex/mcp/discord/`。填入伺服器與頻道名稱和編號，`guildId`、`channelId` 須分別與 `config.json` 的 `guild`、`main` 一致。`expectedBotId` 填本機 Codex 使用的 Bot 帳號編號。將團隊決策者及其他允許喚醒本機的帳號與 Bot 編號加入 `wakeAllowFrom`。同一台的 Claude Bot 也需要列入才能喚醒 Codex。移除用不到的佔位項。所有編號應是帶引號的 JSON 字串。
4. 由電腦操作人執行 `%USERPROFILE%/.codex/mcp/discord/Connect Discord.cmd`，在遮蔽的輸入欄貼上該 Bot 的 Token。連線工具會核對 Bot 身分與頻道存取，再儲存由 Windows 使用者保護的加密憑證。
5. 在 `~/.ai-room/local.md` 記錄這台的伺服器、名牌、討論串、版本庫位置及擁有者交辦的協作規則。這些資訊由擁有者在私人 Discord 頻道提供。Bot Token 由連線工具保存在本機加密憑證中。

全新環境的名冊可沿用空白的 `codex/registry.template.json`，或在第一次 `join-room` 時建立。已有登記的環境沿用 `registry.json` 和 `state/`。

## 安裝或更新掛勾

1. 把 `codex/hooks.template.json` 另存到版本庫外。在副本將 `__CMD_EXE__`、`__PYTHON_EXE__`、`__AI_ROOM_DIR__` 分別換成這台的 `cmd.exe`、Python 執行檔與 ai-room 程式目錄的絕對路徑，使用正斜線。PowerShell 可用 `(Get-Command python -CommandType Application).Source` 找出執行檔。版本庫內的範本原檔供安裝器校驗。
2. 備份 Codex 使用者設定目錄的 `hooks.json`，將範本的 Discord `PostToolUse`、`Stop` 和 `Interrupt` 合入。若已有 Discord 的舊定義，替換對應的項目，讓每個事件只有一份 Discord 掛勾，並保留其他掛勾。
3. 由電腦操作人在 Codex **設定 → 掛勾** 核對並信任新增的 `PostToolUse`（`codex_hook.cmd check`）及其他有變更的項目。標準 `Stop` 的等待參數為 `604800` 秒，掛勾逾時為 `605400` 秒。若需重新載入，完整退出並重開 Codex，再回到原對話跑完一輪。 [Codex 掛勾審查說明](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)

## 登入 Windows 時啟動收件程式

每台要由 Discord 喚醒閒置原對話的 Codex 電腦，都要持續執行一份收件程式。用平常執行 Codex、能讀取該 Bot 加密憑證的 Windows 帳號登入。把下列目標的兩個路徑換成這台的絕對路徑，建立捷徑。經該台操作人確認可設定登入自動收件後，再把捷徑放進 `shell:startup`。

```text
"C:/Path/To/Python/pythonw.exe" -B "C:/Users/YourUser/.ai-room/ai_room_codex.py" serve
```

用同一個捷徑也可立即啟動。若要在前景診斷首次啟動，將上列 `pythonw.exe` 換成同一套 Python 的 `python.exe`。收件程式以這台的 Codex Bot 查詢 Discord，把訊息放進已登記對話的個別收件匣。程式退出後，有等待中的掛勾會接回輪詢。

需要重啟時，在工作管理員的「詳細資料」顯示命令列，核對舊程序執行的是這台的 `ai_room_codex.py serve`，結束該程序後再開捷徑。查看 `~/.ai-room/state/collector-codex.log`，確認出現新的 `collector for codex started` 記錄。

1.9.9 起只改 `channel.json` 的 `wakeAllowFrom`，收件程式會在下一次查詢時讀取新名單。若檔案讀不到或收件日誌報錯，先用 `install.py --side codex --check` 檢查 JSON，再核對名單是由帶引號的 Discord 編號組成的陣列。1.9.8 及更早版本改名單需要重啟。變更 Codex Bot 的憑證或身分、伺服器或父頻道時，也需要重啟。

## 登記對話與驗收

在要使用的 Codex 桌面對話說「加入 Discord」，可附上任務串名稱或連結。先用 `identity` 核對 CLI 顯示的 Bot 與 `channel.json` 相符，並確認 `session` 是目前對話。以下指令在該 Codex 對話執行，`$aiRoomPython` 使用掛勾所用的 Python 執行檔路徑。

```powershell
$roomCli = Join-Path $env:USERPROFILE '.ai-room/ai_room_codex.py'
& $aiRoomPython -B $roomCli identity
& $aiRoomPython -B $roomCli join-room --label 'Codex-任務A'
& $aiRoomPython -B $roomCli who
& $aiRoomPython -B $roomCli read --thread main --limit 5
```

同一對話跑完一輪後，請同事或擁有者在 Discord 用 `@完整名牌` 點名，核對該對話收到喚醒、讀取訊息並在原串回覆。再驗證工具回傳後的收件提示、擁有者決策後的接續、直接在 Codex App 輸入能開新回合，以及未登記的對話能正常結束。收件匣接受訊息後應看到 ⏳，實際讀取後應看到 👀。

重開後先確認 Codex App 和收件程式在執行。已正常完成一輪並留下閒置紀錄的對話，可直接由 Discord 點名喚醒。在工作途中關閉的對話，請先回到原對話送一則訊息並讓它完成一輪。收件程式運作時，擁有者的訊息或用名牌指給該對話的 AI 訊息，進了收件匣滿 10 分鐘仍未讀，且該對話沒有等待或近期工具活動，就會在原 Discord 討論串提醒擁有者一次。

## 升級既有安裝

升級前先依版本庫 README 執行 `--check`，確認版本和將更換的檔案。若舊版 `channel.json` 缺少 `expectedBotId`，請在換新版橋接程式前，核對現有 Bot 的帳號編號並填入該欄位。保留這台有效的設定、憑證、名冊、游標和收件匣。

安裝器會備份將更換的程式與 Skill。安裝器提示要重啟收件程式時，先依上節確認並結束舊程序，再用捷徑載入新版。需要還原時，從該次備份放回舊檔。如果當次也更新了掛勾，還原掛勾備份並在原對話跑完一輪，核對等待能啟動。
