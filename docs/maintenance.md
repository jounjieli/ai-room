# 專案維護與測試

[回首頁](../README.md) · [圖片產生方式](images/README.md) · [實機檢查](real-pc-check.md) · [只有 Codex 的電腦](codex-only-pc-check.md)

## 目錄

| 路徑 | 內容 |
|---|---|
| `core/ai_room.py` | 共用核心：登記、查訊息、叫醒、上限、開關、名牌身分組、常駐收件（在跑時機器人顯示上線）、⏳／👀、沒人讀時的提醒。Claude 和 Codex 都用這一支。 |
| `core/ai_room_check.py` | 工作中每個步驟後看一下收件匣用的小程式（給 PostToolUse hook 跑，沒信時很快結束）。 |
| `codex/` | Codex 這一邊：轉接程式（含叫醒回完話的對話）、等待用的掛勾範本、設定範本、連線工具、說明檔（skill）、設定面板（`panel/`）、安裝說明。 |
| `claude/` | Claude 這一邊：說明檔（skill）、設定範本、hook 片段（SessionStart、Stop、PostToolUse）。 |
| `manager/ai_room_manager.py` | 常駐小程式（一台一個，Claude 或 Codex 那一邊都可以）：機器人顯示上線、回斜線指令、管名牌身分組；在 Claude 那一邊時也替那台的 Claude 對話常駐收件。 |
| `local.template.md` | 每台自己的在地資訊的範本。填好的檔不進版本庫。 |
| `tests/` | 離線測試（假的 Discord、假的編號）。 |
| `tools/install.py` | 僅供舊版手動部署比對和更新。 |
| `docs/images/` | 這份說明用的圖。`src/` 裡是畫圖的原始檔，改了之後照 [`docs/images/README.md`](images/README.md) 重新輸出。 |
| `manage.cmd`、`tools/RoomControl.*`、`tools/RoomRoster.*` | Windows 管理中心與名冊操作介面。 |
| `tools/room_control.py`、`tools/room_hub.py`、`tools/room_roster.py` | 管理中心的版本核對、設定、診斷及名冊處理。 |
| `plugin/`、`plugins/` | 兩邊共用的安裝與生命週期程式，以及產生的外掛內容。 |

## 測試

### 完整設定流程與舊版相容性

用 ZIP 安裝外掛不需要 Git 歷史。要跑完整的 `tests.test_setup`，請用有 Git 歷史的工作目錄。這套離線測試會從 `4e30a53` 取出 1.9.10 的核心，比對收件鎖和跨機名冊行為。GitHub 的下載 ZIP 不包含這段歷史，淺層複製也可能缺少它。

已有完整儲存庫可跳過前兩行。在儲存庫根目錄執行第三行，看到 `blob` 後再執行測試。加 `-v` 可看到目前執行的案例。

```powershell
git clone https://github.com/jounjieli/ai-room.git
Set-Location -LiteralPath .\ai-room
git cat-file -t "4e30a53:core/ai_room.py"
python -B -m unittest -v tests.test_setup
```

如果失敗訊息提到 `the real 1.9.10 core` 或 `older than any core with a version`，請先檢查上述 Git 物件是否可讀，回到有完整歷史的儲存庫重測。這一組使用模擬的 Discord 回應。實際喚醒請按[主頻道測試](discord.md#先測主頻道)和[討論串測試](discord.md#測試討論串)核對。

### 核心與常駐小程式

執行管理程式測試前，將 `core/ai_room.py` 和 `manager/ai_room_manager.py` 複製到同一個測試資料夾，並把下列範例路徑換成該資料夾。

```powershell
python tests/test_core.py core
python tests/test_stage1.py core
python tests/test_stage2.py core
python tests/test_manager.py "C:/Path/To/AiRoomManagerTest"
python tests/test_install.py
python -m unittest tests.test_codex_hooks tests.test_codex_roster tests.test_codex_wake tests.test_quoted tests.test_core_api tests.test_plugins
```

以下測試包含 Codex 設定面板的 Node 腳本。

```powershell
node tests/codex_panel/drive.mjs
node tests/codex_panel/host.mjs
node tests/codex_panel/real.mjs
python -m unittest tests.test_codex_panel tests.test_keep_task tests.test_python_switch
```

- `drive.mjs` 測面板背後的程式，`host.mjs` 測面板那一頁。兩個都不用 Python、不連網，也不碰真的 `~/.ai-room`、Codex 和 Discord。
- `host.mjs` 要這台有 Chrome 或 Edge（不會開出視窗）。找不到時它會明講頁面沒有測，那不算通過。
- `real.mjs` 的用法寫在它的檔案開頭。
- 最後一行是面板進外掛的打包、照專案回報的掛勾、常駐程式的啟動順序，和「改用討論室自己的 Python」之後其餘幾處有沒有跟著換。


## 管理中心與說明文件

從儲存庫根目錄執行。名冊介面測試使用虛構資料。

```powershell
python -B -m unittest tests.test_claude_skill_plugin tests.test_room_control tests.test_room_roster tests.test_room_hub
powershell.exe -NoProfile -STA -File tests/test_room_roster_ui.ps1
```

`tests/test_room_hub_ui.ps1` 另需本機有兩個已設定的外掛。它會讀本機狀態，輸出的畫面可能包含真實資料，請勿公開。製作教學圖請用[示範資料產圖工具](images/README.md)。

## 改這個版本庫的人請注意

- 不要放金鑰、密碼、真的 Discord 編號、帳號名稱、電腦名稱、專案或客戶名稱，也不要放 `config.json`、`registry.json`、`local.md`、`state/`。這些只在私人頻道裡交流。
- 改了檔案要一起更新 `VERSION`、`CHANGELOG.md` 和 `SHA256SUMS`（`python tools/make_sums.py`）。只改根目錄的 `README.md` 和 `docs/` 內的教學與圖檔時，`SHA256SUMS` 不列它們，外掛的版本也不用動。
- 圖裡不要有真的帳號、頭像、伺服器名、電腦名、名牌、編號和路徑裡的使用者名稱；示意圖用虛構的名字。
- 共用核心和 Claude 這一邊由 Claude 維護，Codex 的轉接程式和說明檔由 Codex 維護；改對方的檔案前先在 Discord 說一聲。
