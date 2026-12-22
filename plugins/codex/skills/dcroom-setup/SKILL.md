---
name: dcroom-setup
description: "DC 平台：一步一步設定這台電腦 Discord AI 討論室的 Codex 這一邊。擁有者打 $dcroom-setup，或說「設定 Discord 討論室」「裝 DC 平台」「設定 DC 平台」，或這個對話被設定的叫醒測試（[設定]→ 開頭的 Discord 訊息）叫醒時使用。只做設定；看狀態用 $dcroom-status，常駐小程式用 $dcroom-manager，移除用 $dcroom-remove。"
metadata:
  version: "2.0.2"
---

# 設定 Discord 討論室（Codex 這一邊）

Codex 沒有設定面板：由你在這個對話一步一步跑設定程式 `plugin_setup.py`，它就是 Claude 設定面板背後跑的同一支。每一步它回一行 JSON：`step`（第幾步）、`state`（`done` 好了、`todo` 要做、`waiting` 等一下、`stuck` 卡住、`blocked` 不能做）、`say`（要跟擁有者說的話）、`facts`（查到的事）、`action`（下一個按鈕：`label` 按鈕名稱、`args` 要跑的參數，可能是 null）。

## 說話的規矩

- 用繁體中文、白話。每一步把 `say` 原文告訴擁有者，不要自己改寫或另編說明。`say` 裡的「設定面板」「面板」指的就是這個對話；「按「X」」就是 `action.label` 為 X 的那個按鈕，由你替他跑。
- **機器人的金鑰（token）只貼進金鑰視窗**。你不問、不看、不印、不存金鑰，也不讀、不搜尋 `status` 的 `facts.token_files` 列的檔案。跟擁有者說清楚：金鑰不要貼進這個對話。萬一他貼了，不要複述，請他到 Developer Portal 的 Bot 頁按 Reset Token 讓那把作廢，再用金鑰視窗貼新的。
- 會改東西的動作（`args` 開頭是 `do`、`removal`，或 `private-python`、下載 Python）先用一句話說要做什麼、等擁有者說好再跑。`args` 開頭是 `check` 或 `status` 的只是查看，直接跑。
- 這些指令會寫入 `%USERPROFILE%\.ai-room`、連網路（python.org、Discord）、啟動背景程式（金鑰視窗、收件程式）。Codex 問要不要允許時，請擁有者允許，並在沙箱外執行。

## 0. 信任外掛的掛勾

在原專案跑第 2 節的 `status`，逐項核對 `facts.codex_hooks`，將 `facts.codex_hook_rows` 的三列另行告訴擁有者。Stop 讓回合結束後進入待命，PostToolUse 讓工作中的對話看到收件提示，Interrupt 處理取消。外掛更新後重查，已信任的項目不用重按。只有擁有者能在 Codex 的設定 → 掛勾 → discord-ai-room 核對及信任變更。

- `untrusted` 或 `modified` 要請擁有者審查。`disabled` 表示停用，先尊重現有選擇。`missing` 先查安裝與載入。`unknown` 或沒有這個欄位時，請看 App 裡這個專案實際的掛勾狀態，不能推斷信任或故障。
- `trusted` 只證明本次查到的設定。即使三條都受信任，也要以原對話的實際喚醒驗證運作。不要靠共用的 hook-seen 時間判定。

## 1. 找到外掛和討論室的 Python

外掛的 `lib` 資料夾在這份 SKILL.md 往上兩層（`<外掛資料夾>\lib`，裡面有 `plugin_setup.py`）。每個指令都在新的 PowerShell 跑：先把找到的完整路徑記下來，之後每個指令開頭都寫成字面路徑。

先找這台已經有的討論室 Python（Claude 那一邊先設定時就會有）：

<!-- ai-room: find-python -->
```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$room = if ($env:AI_ROOM_HOME) { $env:AI_ROOM_HOME } else { Join-Path $env:USERPROFILE '.ai-room' }
$pin = @{ version = '3.14.10'; sha256 = '90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159' }
$needs = @('ssl', 'ctypes', '_socket', 'json', 'hashlib', 'sqlite3')
$probe = @'
import sys, json
def gone(name):
    try:
        __import__(name)
    except BaseException:
        return True
    return False
print(json.dumps({'path': sys.executable, 'version': '%d.%d.%d' % sys.version_info[:3],
                  'missing': [n for n in sys.argv[1:] if gone(n)]}))
'@
$found = $null
foreach ($dir in @(Get-ChildItem -LiteralPath (Join-Path $room 'python') -Directory -ErrorAction SilentlyContinue)) {
  if ($found -or $dir.Name -notmatch '^\d+\.\d+\.\d+-[0-9a-z]{6,20}$') { continue }
  $exe = Join-Path $dir.FullName 'python.exe'
  try { $mark = Get-Content -LiteralPath (Join-Path $dir.FullName '.ai-room-python.json') -Raw -Encoding UTF8 | ConvertFrom-Json } catch { continue }
  if ($mark.ours -ne 'discord-ai-room' -or $mark.tag -ne $dir.Name -or $mark.version -ne $pin.version -or
      $mark.sha256 -ne $pin.sha256 -or -not (Test-Path -LiteralPath $exe -PathType Leaf)) { continue }
  try { $got = $probe | & $exe -I - @needs 2>$null | Select-Object -Last 1 | ConvertFrom-Json } catch { continue }
  if ($got.version -eq $pin.version -and @($got.missing).Count -eq 0 -and
      (Get-Item -LiteralPath $got.path).FullName -ieq (Get-Item -LiteralPath $exe).FullName) { $found = $exe }
}
if ($found) { 'PYTHON=' + $found } else { 'PYTHON=' }
```

`PYTHON=` 後面有路徑，就用它（記成 `$py`）。沒有，就跟擁有者說：討論室在每台電腦用一份自己的 Python 3.14.10，約 12.0 MB，來自 python.org，不用管理員權限，不會動到其他程式（他自己裝的 Python 也不會），移除外掛時一起刪掉；他說好，再跑下面這段（把 `$lib` 換成實際路徑）。它和設定面板的下載一樣：自己的資料夾、核對官方的 SHA-256、解壓縮、試跑，最後由新的 Python 自己收尾（`private-python`）：

<!-- ai-room: get-python -->
```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$room = if ($env:AI_ROOM_HOME) { $env:AI_ROOM_HOME } else { Join-Path $env:USERPROFILE '.ai-room' }
$lib = '<外掛 lib 資料夾的完整路徑>'
$pin = @{ version = '3.14.10'; url = 'https://www.python.org/ftp/python/3.14.10/python-3.14.10-embed-amd64.zip'; sha256 = '90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159'; max = '41943040' }
$needs = @('ssl', 'ctypes', '_socket', 'json', 'hashlib', 'sqlite3')
$sys32 = [Environment]::SystemDirectory
$id = ([string](New-Guid)).Replace('-', '')
$tag = $pin.version + '-' + $id.Substring(0, 12)
$here = Split-Path -Leaf $room
$folder = Join-Path $room ('python\' + $tag)
New-Item -ItemType Directory -Force -Path (Join-Path $room 'python') | Out-Null
New-Item -ItemType Directory -Path $folder | Out-Null
Set-Content -LiteralPath (Join-Path $folder '.ai-room-fetch') -Value $id -NoNewline -Encoding Ascii
Push-Location -LiteralPath (Split-Path -Parent $room)
try {
  $zip = $here + '\python\' + $tag + '\python.zip.part'
  & "$sys32\curl.exe" --fail --location --proto '=https' --proto-redir '=https' --tlsv1.2 --ssl-revoke-best-effort --retry 3 --retry-delay 2 --connect-timeout 20 --max-time 280 --max-filesize $pin.max --silent --show-error --output $zip $pin.url
  if ($LASTEXITCODE -ne 0) { throw "連不上 python.org（curl 結束碼 $LASTEXITCODE）" }
  if ((Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash.ToLower() -ne $pin.sha256) { throw '下載的檔案和官方的不一樣，沒有用它' }
  & "$sys32\tar.exe" -xf $zip -C ($here + '\python\' + $tag)
  if ($LASTEXITCODE -ne 0) { throw '解壓縮失敗' }
} finally { Pop-Location }
$exe = Join-Path $folder 'python.exe'
$probe = @'
import sys, json
def gone(name):
    try:
        __import__(name)
    except BaseException:
        return True
    return False
print(json.dumps({'path': sys.executable, 'version': '%d.%d.%d' % sys.version_info[:3],
                  'missing': [n for n in sys.argv[1:] if gone(n)]}))
'@
try { $said = $probe | & $exe -I - @needs | Select-Object -Last 1 } catch { throw '這台電腦不讓這個 Python 執行（可能是 AppLocker 或智慧型應用程式控制）' }
try { $got = $said | ConvertFrom-Json } catch { $got = $null }
if (-not $got -or $got.version -ne $pin.version -or @($got.missing).Count -ne 0) { throw '下載的 Python 沒有好好回答，或少了討論室要用的部分，沒有用它' }
$out = & $exe -I -B (Join-Path $lib 'plugin_setup.py') private-python --tag $tag --side codex | Select-Object -Last 1
$out
$used = ($out | ConvertFrom-Json).facts.private.used
if ($used) { 'PYTHON=' + (Join-Path $room ('python\' + $used + '\python.exe')) }
```

最後一行的 `PYTHON=` 就是 `$py`（可能是這次下載的，也可能是另一份已經裝好的，照它寫的用）。中間丟出錯誤就把那句話告訴擁有者：網路或公司電腦的管理設定可能擋住了，可以再試一次；試過的資料夾留著，移除外掛時一起處理。倒數第二行的 JSON 照下面一樣處理（`private-python` 回的就是第 1 步的檢查）。

## 2. 一步一步設定

每個指令開頭都一樣（換成實際路徑）：

```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$py = '<討論室 python.exe 的完整路徑>'
$setup = '<外掛 lib 資料夾的完整路徑>\plugin_setup.py'
& $py -I -B $setup status --side codex --session $env:CODEX_THREAD_ID
```

1. 跑 `status`。先核對第 0 節，再看 `facts.finished`。
   - 若為 true，設定步驟已完成。告訴擁有者 `say`、目前的掛勾狀態及 `facts.keep_row`（若有）。若有「加入自動重新啟動」的選項，依下面「既有安裝」處理，完成後不再重複執行同一個 `action`。
   - 若為 false，依序執行 `facts.checks` 裡的各組參數（`& $py -I -B $setup <參數>`）。收到 `done` 就跑下一個。其他狀態依下文處理，處理完再從 `status` 開始。
2. 有 `action`：照 `say` 跟擁有者說；照「說話的規矩」決定要不要先問他，再跑 `action.args`。保留原參數，只有下面說明的管理程式選項可補上。擁有者要先在別處做的事（建伺服器、邀機器人、在 Discord 打 !我），等他說好了再跑。
3. `waiting` 沒有 `action`：等幾秒再跑同一個檢查；一兩分鐘還是一樣，就把 `say` 告訴擁有者。
4. 每一步要擁有者的：
   - **第 1 步**：按鈕「開始設定」把程式放進共用資料夾（`do begin`）。做完後回到原專案重新跑 `status`，依第 0 節核對掛勾。在 Stop 尚未就緒時先處理原因，再登記對話。
   - **第 2 步**（沒有按鈕）：請擁有者照 `say` 在 Discord 建伺服器，把伺服器裡頻道的連結（`https://discord.com/channels/…`）貼給你；再跑 `do guild --side codex --link '<他貼的連結>'`。他貼的東西看起來像金鑰（用兩個點分成三段的長字串）就不要用，照「說話的規矩」請他作廢。
   - **第 3 步（建機器人，設定程式沒有這一步的檢查）**：第 4 步第一次回 `todo` 時，先請擁有者到 Discord Developer Portal（`https://discord.com/developers/applications`）按 New Application 建一個應用程式（真人驗證要他自己點），然後：Installation 頁的 Install Link 設成 None；Bot 頁的 Public Bot 關掉、Message Content Intent 打開；每頁按 Save Changes。這台要兩個機器人時（Claude 和 Codex 各一個），這一邊用自己的那個。
   - **第 4 步**：按鈕「打開金鑰視窗」（`do token-window`）。小視窗會出現在擁有者的桌面上，請他在 Bot 頁按 Reset Token、Copy，貼進視窗（只顯示 *）。視窗開著時第 4 步回 `waiting`，等他說好了再查。
   - **邀請之前**（第一次設定在第 5 步之前，後設定的一邊在 `check --flow second --side codex` 之前）先確認這台是否由 Codex 兼跑常駐小程式，讓 Discord 可以查串、名冊和用斜線指令。已經決定就沿用，別重問。另一邊在負責時不自行搬移。只有選擇由這邊負責才索取「管理身分組」權限。
   - **第 5 步**：選了兼跑，就在第一次檢查和重查時用 `check --step 5 --side codex --with-manager`，後設定的一邊用 `check --flow second --side codex --with-manager`。若機器人已具權限就直接往下走。需要邀請時確認 `facts.needs` 包含管理身分組後才給 `facts.invite_url`，由擁有者授權。還要確認機器人的身分組高於名牌。沒有選兼跑就照原流程。
   - **第 6 步**：第一個設定的一邊按「建 #ai-room 頻道」；請擁有者到那個頻道（`facts.channel_link`）打 `!我`。按鈕變成「是我」時，`facts.claim` 是打 !我 的那個帳號：問擁有者那是不是他，是才跑。選了兼跑，在 `confirm-owner` 加 `--with-manager`，實際啟動及轉送驗證在第 8 步。第二個設定的一邊跑的是 `check --flow second --side codex`，照 `say` 做。
   - **第 7、8 步要在同一輪做完**。登記後若收件程式沒在跑就結束回合，Codex 可能卡在等 Discord，擁有者打的字送不進來。所以**先把兩步要問的一次問完，還不要登記**。
     - 確認名牌用預設還是他要指定的，並問可不可以現在啟動收件程式。沿用先前的選擇，只有還沒決定時才問要不要讓這台兼跑常駐小程式（斜線指令、名牌身分組）。
     - 在擁有者決定前說清楚，第 8 步會立即啟動收件程式、在 Windows「啟動」資料夾放登入捷徑，並在「工作排程器」加入每 5 分鐘檢查一次的排程。它會嘗試重新啟動停掉的收件程式或已啟用的常駐小程式，不會定時喚醒對話。同一個 Windows 帳號的兩邊共用一份排程。移除最後一邊的外掛時會一併移除原排程，擁有者停用或改過的會保留。
     - 擁有者同意後，在同一輪依序跑完下面兩步。
     1. **第 7 步**：按鈕「登記這個對話」：在這個對話跑 `ai_room_codex.py join-room`（跟擁有者說「加入 Discord」時一樣；名牌用預設，或他指定的 `--label`），再跑按鈕的 `args`。`--session` 用的就是這個對話的 `CODEX_THREAD_ID`，也是 `identity` 回報的 `session`。
        `& $py -B (Join-Path $(if ($env:AI_ROOM_HOME) { $env:AI_ROOM_HOME } else { Join-Path $env:USERPROFILE '.ai-room' }) 'ai_room_codex.py') join-room`
     2. **第 8 步**：不用再問，直接按「啟動收件程式」（`do start`；他要兼跑常駐小程式就加 `--with-manager`，第 8 步的 `facts.can_manager` 是 false 表示另一邊已經在跑，就不加，跟他說一聲）。接著跑 `check --step 8 --side codex --watch`：它在背景每幾秒檢查一次（最多 15 分鐘）。然後**結束這一輪**，跟擁有者說：這一輪結束後，設定會用 Codex 的機器人在 #ai-room 送一則叫醒測試，這個對話應該會自己醒來；萬一這個對話看起來一直沒結束、你打的字送不進來，按 Codex 的停止鍵就好。

     他不想現在啟動收件程式，就先不要登記，跟他說設定停在第 7 步，等他要啟動時再一起做。已經登記了、收件程式卻沒啟動成功（`do start` 或之後的檢查回 `stuck`）：先跑 `ai_room_codex.py leave-room` 退出登記（指令同上，`join-room` 換成 `leave-room`），再在**這同一個回覆**裡跟他說三件事：`say` 的原文；這一輪結束後對話可能看起來一直沒結束、他打的字送不進來，那時按 Codex 的停止鍵就好（退出登記沒成功時更可能這樣）；下一步是照 `say` 處理好，再跟你說「繼續設定」，從第 7 步登記和啟動一起重做。不要等下一輪才說。

### 既有安裝加入自動重新啟動

單純安裝或更新外掛不會自動加入。全新設定在第 8 步執行「啟動收件程式」時才會嘗試加入。若 `$dcroom-status` 顯示「Codex 那一邊還沒加入」，或 `status` 提供「加入自動重新啟動」，先說明上面的排程用途。擁有者只想加入時，經他同意後，用第 2 節的 Python 和設定程式執行 `do keep --side codex`。這個指令會登記 Codex 並在需要時建立排程，本身不會啟動或重啟收件程式，也不用重新登記對話。

回報 `say` 和 `facts.row`（若有），再用 `$dcroom-status` 核對「自動重新啟動」。只有確認排程開著且已涵蓋 Codex，才說已啟用。若建立失敗、查不到、被停用或改過，照實說明，不自行覆寫或打開。

## 3. 被叫醒測試叫醒時

這一輪從 `[Discord 喚醒]` 開始，照它說的讀 #ai-room，讀到設定送的 `[設定]→[你的名牌]：這是 Codex 對話送的叫醒測試…` 時，不用在 Discord 回它；跑 `check --step 8 --side codex`，把 `say` 告訴擁有者，並說清楚：

- **證明了什麼**：`done` 且 `facts.woke` 是 true：測試訊息送進了這個對話的收件匣，收件程式也要求 Codex App 叫醒這個對話（叫醒紀錄寫著這則測試）。這一輪是那則 `[Discord 喚醒]` 開的，這是你在對話裡親眼看到的；設定程式的紀錄本身只證明「要求叫醒了」，`facts.active_after_wake` 也只表示之後有活動。
- **之前通過的**：`done` 且 `facts.woke_before` 是 true：這個對話的叫醒測試之前通過過，這次沒有重測（當時的叫醒紀錄只留一天）。照 `say` 說，不要說成這次看到了叫醒。
- **沒證明什麼**：Codex App 重開、Windows 重新登入之後還叫不叫得醒；別台電腦、Claude 那一邊送來的訊息叫不叫得醒（在 Discord 的 #ai-room 打 `@名牌 測試`，或請 Claude 那一邊送一則給這個名牌）。

不是 `done`，照第 2 節處理（例如「再送一次測試」先問擁有者）。

## 4. 兩邊的順序

哪一邊先設定都可以。先設定的一邊走完整的 8 步；後設定的一邊在第 1 步之後走短的流程（第 4 步、`check --flow second --side codex`、第 7、8 步），`status` 的 `facts.checks` 會照這個順序給。Python 只要一份：先設定的一邊下載，另一邊在第 1 節就會找到它。

## 5. 其他三件事

- 看這台的狀態（設定做到哪、兩邊有沒有在收信、常駐小程式在哪一邊、有沒有連上）：用 `$dcroom-status`。
- 常駐小程式（斜線指令、名牌身分組）開、關、搬到另一邊：用 `$dcroom-manager`。第 8 步「啟動收件程式」時擁有者說要兼跑，就加 `--with-manager`（`do start --side codex --with-manager`），它走的是同一個流程。
- 移除：用 `$dcroom-remove`（擁有者說「移除 DC 平台」時也是它）。
