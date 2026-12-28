---
name: dcroom-status
description: "DC 平台：看這台電腦 Discord AI 討論室現在的狀態（看狀態不改任何東西；清掉舊裝法要擁有者說好才動）：兩邊設定做到哪、Claude 和 Codex 有沒有在收信、常駐小程式在哪一邊跑、有沒有連上 Discord、App 裡的外掛和最後整理。擁有者打 $dcroom-status，或問「DC 平台現在怎樣」時使用。擁有者說「清掉舊裝法」（清掉外掛以前的舊裝法留下的東西）時也使用：先列給他看，他說好才清。"
metadata:
  version: "2.1.0"
---

# DC 平台的狀態（只看）

這個技能讀這台現在的狀態，照實告訴擁有者。看狀態不改任何東西，所以不用先問他，直接跑。只有最後一節「清掉舊裝法」會改檔案：那一節先列給他看，他說好才動。

在要檢查的 Codex 原專案目錄執行。三條掛勾的狀態依目前目錄及該外掛的載入來源判斷。查不到時，請在 App 內核對，勿自動信任或停用。

## 怎麼跑

外掛的 `lib` 資料夾在這份 SKILL.md 往上兩層（`<外掛資料夾>\lib`，裡面有 `plugin_setup.py`）。在新的 PowerShell 跑（把 `$setup` 換成實際的完整路徑）：

<!-- ai-room: status -->
```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$room = if ($env:AI_ROOM_HOME) { $env:AI_ROOM_HOME } else { Join-Path $env:USERPROFILE '.ai-room' }
$noted = Get-Content -LiteralPath (Join-Path $room 'python.txt') -TotalCount 1 -ErrorAction SilentlyContinue
$py = if ($noted -like 'python\*') { Join-Path $room $noted } else { $noted }
$setup = '<外掛 lib 資料夾的完整路徑>\plugin_setup.py'
& $py -I -B $setup room-status --side codex
```

## 怎麼說

- 回的是一行 JSON：把 `say` 原文說一次，再把 `facts.rows` 每一列寫成「標籤：值」，一列一行，照順序，不要自己加判斷或改寫。
- 每一列都是程式剛剛從實際的東西讀到的（收件程式拿著的鎖、常駐小程式的心跳、讀回 Discord 的斜線指令、App 的外掛清單），不是設定檔寫什麼就算什麼。
- 若「自動重新啟動」顯示「Codex 那一邊還沒加入」，告訴擁有者可以說「幫 Codex 加入自動重新啟動」。用 `$dcroom-setup` 的「既有安裝」流程處理。只查狀態時不加入，也不替 Claude 登記。
- 擁有者接著想改常駐小程式，用 `$dcroom-manager`；想繼續設定，用 `$dcroom-setup`；想移除，用 `$dcroom-remove`。這個技能自己不做這些。
- `$py` 是空的（還沒有 `python.txt`）或跑不起來（找不到 Python），就是這台還沒設定好：跟他說先用 `$dcroom-setup`。

## 清掉舊裝法（擁有者說「清掉舊裝法」）

狀態裡出現「舊裝法留下的」，表示這台還有外掛以前的裝法（1.9.x）留給 Codex 這一邊的東西。這件事會改檔案，所以跟上面不同：先列、問過他、他說好才動。用上面那段的 `$room` 和 `$py`：

1. 先列：`& $py -I -B (Join-Path $room 'plugin_life.py') legacy --side codex --json`。把 `items` 每一項寫成「what（where）」給他看，一項一行；`not_yet` 有字就照實說（外掛還沒真的接手，這次不能清），到此為止。
2. 問他要拿掉哪幾項（預設全部）。他說好之前什麼都不跑。
3. 他說好才跑：`& $py -I -B (Join-Path $room 'plugin_life.py') legacy --side codex --json --remove <項目代號…>`（代號是 `items` 裡的 `id`，用空白分開）。
4. 回報：`removed` 拿掉了什麼、`failed` 沒拿掉的和原因；拿掉前都備份在 `backup` 寫的資料夾（共用資料夾的 `trash\<日期>\` 底下），要還原就從那裡拿回去。Codex 的 Discord 連線設定和金鑰（`kept` 裡那一項）外掛版照舊用，不拿。
   開機捷徑那一項：程式會先確認外掛有自己的開機捷徑，沒有就先補一個；補不上時舊的會留著、寫在 `failed`，這樣重開機才不會沒有東西啟動收件程式。
