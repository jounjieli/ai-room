---
name: dcroom-manager
description: "DC 平台的常駐小程式（回應 Discord 斜線指令、顯示機器人在線、管名牌身分組）：看它在哪一邊跑、有沒有連上，以及開、關、在 Claude 和 Codex 之間搬。擁有者打 $dcroom-manager，或說要開／關／搬常駐小程式時使用。先看、他確定了才改。"
metadata:
  version: "2.0.2"
---

# 常駐小程式：看、開、關、搬

這個技能只管常駐小程式。一台電腦只跑一個，在 Claude 或 Codex 其中一邊，用那一邊的機器人。兩邊收信不靠它：關掉或搬走時，兩邊都照常收件。

## 說話的規矩

- 用繁體中文、白話。把 `say` 原文告訴擁有者，`facts.rows` 每列寫成「標籤：值」，不要自己改寫。
- 只看的指令（沒有 `--confirm`）直接跑。**有 `--confirm` 的會改東西（config.json、Discord 上的斜線指令、開機時跑什麼）：先把預覽的每一列給他看，問一句，他明確說好才跑**，而且原樣跑按鈕的 `args`，一個字都不改。
- 這些指令會連 Discord、啟動背景程式。Codex 問要不要允許時，請擁有者允許，並在沙箱外執行。

## 怎麼跑

外掛的 `lib` 資料夾在這份 SKILL.md 往上兩層（`<外掛資料夾>\lib`，裡面有 `plugin_setup.py`）。每個指令都在新的 PowerShell 跑，開頭都一樣（把 `$setup` 換成實際的完整路徑）：

<!-- ai-room: manager -->
```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$room = if ($env:AI_ROOM_HOME) { $env:AI_ROOM_HOME } else { Join-Path $env:USERPROFILE '.ai-room' }
$noted = Get-Content -LiteralPath (Join-Path $room 'python.txt') -TotalCount 1 -ErrorAction SilentlyContinue
$py = if ($noted -like 'python\*') { Join-Path $room $noted } else { $noted }
$setup = '<外掛 lib 資料夾的完整路徑>\plugin_setup.py'
& $py -I -B $setup manager --side codex
```

1. **看**：上面那段。`facts.rows` 是它在哪一邊、實際有沒有在跑、有沒有連上 Discord、斜線指令讀回來在不在。`facts.choices` 是可以做的改變（每個是一個按鈕：`label` 和 `args`）。
2. **擁有者選了一個**：跑那個按鈕的 `args`（像 `manager --to claude`），還是只看，什麼都不改。把 `say` 和 `facts.rows`（會做的每一件事：config.json 怎麼改、哪個機器人的斜線指令會刪、allow.json 的代發怎麼改、他手填的 relay_bots 不動、名牌身分組留著）一列一列給他。
3. **他說好**：跑這次回的 `action.args`（有 `--confirm --mark`），原樣不改。搬的時候最多要一兩分鐘：新的一邊連上 Discord、讀回斜線指令都在，才刪舊的一邊的指令；沒做到會全部回到原樣，`say` 會說為什麼。
4. 回 `stuck` 且說「設定在預覽之後變了」：重新從第 1 步看一次，不要自己改參數重跑。
5. `say` 說機器人少了權限、不在伺服器、或名牌身分組排在它上面：把 `facts.bot_check.invite_url`（有的話）給他打開按「授權」，或照 `say` 到伺服器設定調；他說好了再從第 1 步看。
6. **舊的斜線指令**：`facts.rows` 有「… 機器人留下的斜線指令」那一列、`facts.tidy_commands` 有一個按鈕（`label` 是「清掉舊的斜線指令」）時，表示不跑常駐小程式的那一邊，機器人還留著它登記過、記著編號的斜線指令（例如搬的時候 Discord 出錯沒刪成），沒人回答。把那一列給他看，問一句要不要刪；**他說好才跑**那個按鈕的 `args`（像 `manager --tidy-commands --mark <看的時候給的>`），原樣不改。它只刪記著編號的那幾個，機器人別的指令（同名但沒記下的也一樣）都不動。回 `stuck` 且說「設定在預覽之後變了」，就從第 1 步重新看；說還有沒刪成的，等一下再問他要不要再試。
