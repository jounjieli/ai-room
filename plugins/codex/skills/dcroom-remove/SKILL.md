---
name: dcroom-remove
description: "DC 平台：移除這台電腦 Discord AI 討論室的 Codex 這一邊（或兩邊），先預覽會拿掉什麼、留什麼、要他自己做什麼，他確定了才移除。擁有者打 $dcroom-remove，或說「移除 DC 平台」時使用。"
metadata:
  version: "2.1.0"
---

# 移除 DC 平台

這個技能只做移除。移除前一定先預覽（只看），擁有者看過、明確說好，才跑確定的按鈕。

## 說話的規矩

- 用繁體中文、白話。把 `say` 原文告訴擁有者，不要自己改寫。
- 預覽（沒有 `--confirm`）直接跑；有 `--confirm` 的會刪東西，**先問他，他明確說好才跑**，原樣跑按鈕的 `args`，一個字都不改。
- Codex 問要不要允許時，請擁有者允許，並在沙箱外執行。

## 找到設定程式

外掛的 `lib` 資料夾在這份 SKILL.md 往上兩層（`<外掛資料夾>\lib`，裡面有 `plugin_setup.py`）。每個指令都在新的 PowerShell 跑，開頭都一樣（把 `$setup` 換成實際的完整路徑）：

<!-- ai-room: remove -->
```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$room = if ($env:AI_ROOM_HOME) { $env:AI_ROOM_HOME } else { Join-Path $env:USERPROFILE '.ai-room' }
$noted = Get-Content -LiteralPath (Join-Path $room 'python.txt') -TotalCount 1 -ErrorAction SilentlyContinue
$py = if ($noted -like 'python\*') { Join-Path $room $noted } else { $noted }
$setup = '<外掛 lib 資料夾的完整路徑>\plugin_setup.py'
```

## 移除

擁有者說要移除時，先看會做什麼（只看，什麼都不動）：

```powershell
& $py -I -B $setup removal --side codex
```

要連 Claude 那一邊也一起移除，加 `--both`。把 `facts.remove`（會拿掉的）、`facts.keep`（留著的）、`facts.by_hand`（要他自己做的）每列「標籤：值」列給他。`facts.relay_ids` 有東西又沒有按鈕時，問他 relay_bots 裡的機器人要留著還是拿掉，再用 `--relay keep` 或 `--relay drop` 重看一次。`facts.helper_to` 有值時，常駐小程式正在要移除的這一邊跑、另一邊還在：問他要先搬到另一邊（`facts.choices` 裡「先把常駐小程式搬到…再刪」那個，加 `--manager move` 重看一次），還是跟著停（`--manager stop`，不選就是這個）。選搬的話，按確定後會先搬，搬不過去就暫停移除、什麼都不刪，照 `say` 告訴他。他明確說好，才跑按鈕（「確定只刪這邊」或「確定兩邊都刪」）的 `args`，原樣不改。他的檔案和 Discord 伺服器、頻道、機器人都不動。

跑完之後你只回報，不自己動手：

- 照 `say` 原樣告訴他。它分三段說：這台的檔案、App 裡的外掛（Codex 的；兩邊都刪時也有 Claude 的）、最後整理；`facts.parts` 是同樣三段，每列「標籤：值」。`facts.by_hand` 有東西就一列一列給他，那是要他自己做的（例如在 Claude App 的 Code 分頁送出 `/plugin uninstall discord-ai-room@ai-room`）。
- 外掛由背景的程式拿掉、讀回 App 的清單確認，再做最後整理。**你不要自己跑 `codex plugin remove`、`claude plugin uninstall`，也不要刪任何檔案或資料夾**（包括 `.ai-room`、`state`、系統暫存資料夾裡的 `ai-room-cleaner-…`）。
- `facts.plugin_later` 是 true 時，外掛還在背景從 Codex 拿掉。**先告訴擁有者：確認拿掉之前別關閉或重開 Codex**。背景那支是在 Codex 底下啟動的，Codex 一關它就跟著停，外掛會留在 Codex 裡。這時候不要說「移除完成」，等下一條查到 `done` 再說。
- `facts.plugin_out_check` 有東西時，等一下（約 15 秒）跑一次 `& $py -I -B $setup <它的參數>`，把它的 `say` 和 `facts.parts` 告訴他；`waiting` 就說還在背景拿掉，不要一直重跑。跑不起來（討論室的 Python 已經一起拿掉了）、或這個對話隨外掛一起結束，都沒關係：背景的程式會自己確認，之後再開討論室的任何部分也會確認。
