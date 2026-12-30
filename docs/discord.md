# Discord 截圖教學

[回首頁](../README.md) · [先裝外掛](setup.md#安裝前檢查) · [登記原對話](setup.md#登記原對話並驗收) · [喚醒排錯](manager.md#收到了卻沒有回覆)

把 **Discord 電腦版或網頁版** 和 **ai-room 設定面板** 並排開著。第 3、4 步還會在瀏覽器打開 **Discord Developer Portal**。請用同一個有權管理伺服器的 Discord 帳號操作。

| 設定進度 | 畫面在哪裡 | 完成時要看到什麼 |
|---|---|---|
| [2　準備伺服器](#建立伺服器) | Discord 左欄 | 有自己的伺服器，面板接受頻道連結或伺服器 ID |
| [3　建立機器人](#建立機器人) | 開發者頁面 | 有自己的應用程式，儲存三項設定 |
| [4　取得金鑰](#取得金鑰) | Bot 頁和專用視窗 | 面板核對到正確的機器人 |
| [5　授權](#邀請機器人) | Discord 授權頁 | 伺服器裡看得到該機器人 |
| [6　確認本人](#確認本人) | 私人文字頻道 | 面板辨認出剛打 `!我` 的本人帳號 |
| [7、8　登記與測試](#先測主頻道) | 原對話和 Discord | 被點名的原對話在指定位置回覆測試代號 |

以下用「AI Room 測試室」示範。繁中畫面來自操作測試帳號時擷取的局部截圖。另附來源的英文畫面和動圖供對照。你的伺服器名稱和機器人名稱可以不同。

## 建立伺服器

已有自己的私人伺服器，跳到[取出伺服器資料](#取出伺服器資料)。第一次使用可以建立一個空伺服器，先只讓自己和測試機器人加入。

**① 在 Discord 最左邊的伺服器列按「＋」。** 在跳出的視窗選最上方的「建立自己的」（Create My Own）。下方的「加入伺服器」會要求邀請連結。

![Discord 伺服器列下方加號的位置，來自 Discord 官方說明](https://support.discord.com/hc/article_attachments/23818131662359) ![繁中建服視窗，選最上方的建立自己的](images/discord-new-server.jpg)

**② 選「我和我的好友」，取一個好認的名字。** 這裡以「AI Room 測試室」為例。頭像可以稍後再加，按右下角「建立」。先不用邀請其他人。

![選擇我和我的好友](images/discord-server-friends.jpg) ![自訂伺服器，在伺服器名稱填入 AI Room 測試室](images/discord-server-name.jpg)

**③ 確認已進入剛建立的伺服器。** 核對歡迎標題，在左欄找帶有 `#` 的「一般」或 `general` 文字頻道。先複製它的連結，第 6 步再決定要用哪個頻道收件。

![新伺服器的歡迎標題](images/discord-server-created.jpg)

[Discord 官方建服指南和加號位置](https://support.discord.com/hc/zh-tw/articles/204849977) · [英文版頻道位置示例](https://support.discord.com/hc/article_attachments/23818235534487)

## 取出伺服器資料

**第 2 步只要選定伺服器。** 在左邊文字頻道名稱上按右鍵，選「複製連結」或「複製頻道連結」。用網頁版也可以先進入一般文字頻道，再複製網址列。回管理中心第 2 步貼上，按「指定伺服器」。第 6 步才指定收件的私人頻道。

**看這張右鍵選單。** 第 2 步選中間的 **Copy Link**。最下方紅框裡的 **Copy Channel ID** 是頻道編號，只在第 6 步指定既有頻道時使用。開啟開發者模式才會看到這一項。[Discord 官方頻道選單截圖來源](https://support.discord.com/hc/en-us/articles/206346498-Where-can-I-find-my-User-Server-Message-ID)

![在文字頻道上按右鍵，Copy Link 在 Invite People 下方，Copy Channel ID 在最底下](https://support.discord.com/hc/article_attachments/30911616532119)

| 剪貼簿裡的內容 | 怎麼用 |
|---|---|
| `https://discord.com/channels/伺服器編號/頻道編號` | 正確的頻道連結。實際網址的最後兩段都是數字。 |
| 只有一串伺服器 ID 數字 | 第 2 步也接受。第 6 步若用純數字，請改填**頻道** ID。 |
| `discord.gg/…` 或 `discord.com/invite/…` | 這是邀人加入的連結，回左欄複製文字頻道連結。 |
| `…/channels/伺服器編號/頻道編號/訊息編號` | 這是訊息連結。改在頻道名稱上按右鍵。 |
| `…/channels/@me/…` | 這是私訊。先點左欄的伺服器圖示。 |

**沒有複製連結的選單時**，可改用下列方法。這兩張是動圖，載入後會自動播放。[Discord 官方 ID 查找說明](https://support.discord.com/hc/en-us/articles/206346498-Where-can-I-find-my-User-Server-Message-ID)

1. 開啟「使用者設定 ⚙ → 進階（Advanced）」，打開「開發者模式（Developer Mode）」。

![Discord 在進階設定中開啟開發者模式的動圖](https://support.discord.com/hc/article_attachments/30911629526551)

2. 回到主畫面，在最左側的**伺服器圖示**上按右鍵，選 **Copy Server ID**。將數字貼到第 2 步。這個模式只用來複製編號。

![在伺服器圖示上按右鍵，選 Copy Server ID](https://support.discord.com/hc/article_attachments/30911616506647)

## 建立機器人

**第 3 步在瀏覽器操作。** 開啟 [Discord Developer Portal → Applications](https://discord.com/developers/applications)。按「新建應用程式」（New Application），填入容易辨認的名稱，例如 `Room Lab Codex`。閱讀並同意條款後，「建立」按鈕才會亮起。按下後若出現「您是人類嗎？」，請本人完成驗證，直到左欄出現「一般資訊」「安裝」「機器人」。

![New Application 按鈕](https://discordpy.readthedocs.io/en/stable/_images/discord_create_app_button.png)

![建立新的應用程式，名稱下方須確認條款才可按建立](images/discord-create-app.jpg)

**如果畫面停在這裡**，先看名稱欄上方是否有提示。遇到「應用程式名稱無效」可換一個中性的名字，例如 `Room Lab B`。若剛做完驗證，先回應用程式清單找剛才的名稱，避免重複建立。

**同時裝 Codex 和 Claude Code**，各準備一個機器人，加入同一台伺服器。已經有專用機器人的那一邊就選原來的應用程式。

**核對左上角的應用程式名稱。** 在左欄先選「安裝」（Installation），存好設定才進「機器人」（Bot）。兩頁之間的 OAuth2 這一步用不到。

![Discord 開發人員入口網站左欄，安裝在一般資訊下方，機器人在 OAuth2 下方](images/discord-portal-menu.jpg)

[Discord 開發者入門](https://docs.discord.com/developers/quick-start/getting-started) · [英文版 New Application 按鈕圖源](https://discordpy.readthedocs.io/en/stable/discord.html)

**照下表從上到下操作**，每次換頁前按 **Save Changes**。第 1 項會影響第 2 項能否儲存。

| 頁面 | 設定 | ai-room 要用的值 |
|---|---|---|
| 安裝（Installation） | 安裝連結（Install Link） | 選「無」（None），先儲存 |
| 機器人（Bot） | 公開機器人（Public Bot） | **關閉**，讓機器人由自己管理 |
| Bot → Privileged Gateway Intents | Message Content Intent | **開啟**，讓機器人讀到訊息內容 |

**① 安裝 → 安裝連結**。把「Discord 提供的連結」改成「無」，按「儲存變更」。保留「公會安裝」。第 5 步會由 ai-room 取得邀請連結。

![安裝連結的下拉選單已選無](images/discord-install-none.jpg)

**② 機器人 → 公開機器人**。向下捲到「公開機器人」。關閉後，右端的白點在**左邊**。如果無法儲存，回上一步確認「無」已存好。

![公開機器人的開關在左側，已關閉](images/discord-private-bot.jpg)

**③ 同頁繼續往下 → Privileged Gateway Intents**。找 **Message Content Intent**，把白點切到**右邊**，按「儲存變更」。重新整理頁面，再看一次兩個開關有沒有保留。照這個文字收件範例，不需要一併打開其他 Intent。

![Message Content Intent 的開關在右側，已開啟](images/discord-intent-on.jpg)

<details>
<summary>手機看不清楚開關？展開看三項設定的放大示意圖</summary>

![ai-room 設定示意，依序將 Install Link 設成 None、關閉 Public Bot、開啟 Message Content Intent](images/bot-settings.png)

</details>

## 取得金鑰

> [!WARNING]
> 只把 Bot Token 貼進外掛的金鑰專用視窗。請勿貼到 AI 對話、管理中心的頻道欄、Discord、GitHub 或截圖裡。已經正常收件的機器人請跳過重設，重設會讓舊金鑰失效。

**第 4 步有兩種做法，選一種即可。** 如果助手已經替這個新 Bot 開啟[背景配對](pairing.md)，新 Bot 還沒有權杖時，請本人按「重設權杖」並確認，或單獨授權助手替這個新 Bot 執行一次。Discord 若要求多重認證，由本人完成。看到「複製」就留在那一頁。助手會接手核對。沒有配對工具或想自己操作時，照下面的手動方式。

**手動輸入**。先在管理中心按「開啟金鑰專用視窗」，Claude 原面板叫「打開金鑰視窗」。保留該視窗，再回瀏覽器的 **Bot** 頁。

先看專用視窗上方寫的是 **Codex** 還是 **Claude**。下圖是 Codex 的空白視窗。輸入後只會顯示星號，15 分鐘後視窗會自動關閉。如果找不到，先查看工作列，確定已關閉才重新開啟。

![第 4 步 Codex 金鑰專用視窗，空白輸入欄下方是確定和取消](images/first-keybox.png)

在「機器人」頁找到下圖的「重設權杖」（Reset Token）。這是新 Bot 第一次取用金鑰的位置。準備好專用視窗後再按。

![Discord 顯示重設權杖按鈕，截於產生權杖之前](images/discord-reset-label.jpg)

![Discord 官方 Bot 頁，黃色方框標明 Token 區塊和 Reset Token 按鈕](https://support-dev.discord.com/hc/article_attachments/6574459517591)

這張 [Discord 官方 Token 截圖](https://support-dev.discord.com/hc/en-us/articles/6470840524311-Why-can-t-I-copy-my-bot-s-token) 用來找黃色框裡的 **Reset Token**。圖下方 Public Bot 顯示開啟，ai-room 請保持**關閉**。

1. 新機器人沒有可複製的 Token 時按 **Reset Token**，出現「是否要重設機器人的權杖？」時，先核對是剛建立的新機器人。按「確定要做！」後，若跳出「多重認證」，請本人在 Discord 完成。帳號密碼和驗證碼都不要貼進外掛。重設成功才會出現 **Copy**。新金鑰只顯示一次，請在離開這頁前複製並完成下一步。
2. 切回專用視窗，點白色輸入欄，按 `Ctrl+V`。看到星號後按「確定」。管理中心按「核對金鑰」，對照 Discord 開發者頁面的應用程式 ID 和第 4 步顯示的機器人 ID。若顯示其他機器人，先停下來確認選取的應用程式。
3. 若拿到的是一串數字、Public Key 或 Client Secret，回到 **Bot** 頁。若曾誤貼到公開處，立即重設該機器人的 Token，回這一步更新並重新啟動收件。

**第 4 步看不出有沒有存好？** 回管理中心選剛才的平台，按「核對金鑰」。

| 看到的狀態 | 接下來怎麼做 |
|---|---|
| 多重認證 | 還在 Discord 這一端。即使 Chrome 已登入，重設權杖時仍可能要求本人驗證。 |
| 金鑰視窗開著，尚未存入金鑰 | 切回該平台的專用視窗。確認有星號並按「確定」，別只把它最小化。 |
| 已找到金鑰紀錄 | 等視窗關閉，再按「核對金鑰」。不用再次重設。 |
| 視窗已關閉，沒有存入 | 按「開啟金鑰專用視窗」。若 Discord 仍有剛才的「複製」按鈕，直接複製該份即可。 |
| 第 4 步好了 | 核對機器人，再到第 5 步取得邀請連結。 |

## 邀請機器人

**第 5 步**從 ai-room 取得邀請連結。初次先測文字收件即可。若要讓這一邊負責斜線指令和名牌身分組，在管理中心先勾「一併設定斜線指令與名牌身分組」，再按「取得邀請連結」。用 Claude 原面板時按「打開邀請連結」。

1. 在瀏覽器開啟上一步取得的連結。確認登入帳號、應用程式名稱和伺服器都正確。找不到伺服器時，確認目前登入的帳號可以管理它。
2. ai-room 的連結會預選第 2 步指定的伺服器。若有 **Continue** 就按下，讀過所要求的權限再按 **Authorize**。若出現驗證，照畫面完成。下方動圖示範一般應用程式的授權流程，請從**自己的邀請連結**進入，直接看選擇伺服器和授權的部分。

![Discord 官方動圖，選擇伺服器並確認授權的流程](https://support.discord.com/hc/article_attachments/22010330507159)

**對照實際按鈕。** 若瀏覽器顯示「Discord 應用程式已啟動」，改按「繼續使用 Discord」，回到授權頁。繁中版依序按「繼續」與「授權」。下圖是第二個 Bot 的權限清單下半部。不要為了排錯開放管理員權限。

![Discord 授權頁下半部，確認已勾選傳送訊息、建立討論串、附加檔案及讀取歷史等權限，右下角按授權](images/discord-permissions.jpg)

**看到成功後先核對名稱。** 下圖表示 Room Lab Codex 已加入 AI Room 測試室。這一步只確認進了伺服器，還要檢查私人頻道的權限。

![Discord 成功頁，英文顯示 Room Lab Codex 已獲授權並加入 AI Room 測試室](images/discord-success.jpg)

3. 回到 Discord，開啟伺服器成員清單，找你建立的機器人。下圖紅框是範例應用程式的位置。剛授權時自己的機器人可能在清單下方的 **OFFLINE** 區，也可能尚未顯示。

![頻道右方成員清單紅框標示加入伺服器的應用程式](https://support.discord.com/hc/article_attachments/22010331765911)

4. 回管理中心按「核對邀請」，Claude 原面板按「邀請好了，再檢查」。若成員清單找不到它，也可到「伺服器設定 → 整合」核對應用程式。授權動圖與成員清單出自 [Discord 官方應用程式說明](https://support.discord.com/hc/en-us/articles/21334461140375-Using-Apps-on-Discord)。

## 確認本人

**第 6 步在收件頻道操作。** 新房間按「建立或尋找頻道」，Claude 原面板按「建 #ai-room 頻道」。已有私人文字頻道，貼上該頻道的連結或 ID，按「指定頻道」。確認只有你信任的成員及需要收件的機器人能看到這個頻道。

1. 在 Discord 左欄點開 **`#ai-room`** 或你指定的收件頻道，等機器人在頻道裡提出本人確認。
2. 用自己的 Discord 帳號在**同一個頻道**送出下面這一行。請單獨送出，保留驚嘆號。

```text
!我
```

3. 回管理中心第 6 步按「核對」，確認面板列出的是你剛用的帳號，再依提示確認。Claude 原面板按「是我」。帳號不對請勿確認。
4. 沒出現帳號時，先核對伺服器及頻道，確認機器人能看見、發言和讀歷史。等它發出提示後，再重送一次 `!我`。如果是沿用既有設定，以面板實際要求為準。

## 第二個機器人看不到私人頻道

第 5 步成功，回到第 6 步卻顯示「這一邊的機器人還看不到 #ai-room」時，保留原本的金鑰和私人頻道。第二個 Bot 加入伺服器後，可能還沒加入這個私人頻道。

1. 用伺服器管理者帳號開啟第一個平台使用的 `#ai-room`，找到頻道最上方的「新增成員或身分組」。也可從「編輯頻道 → 權限」新增成員。
2. 搜尋第二個機器人的名稱。下圖的 **Room Lab B** 是給 Claude 的範例。選「成員」裡帶有「應用」標誌的那一列，確認上方只出現這個名稱，再按右下角「完成」。不需要讓所有成員都看得到。

![在新增成員或身分組視窗中，選中下方成員區的 Room Lab B 應用程式](images/discord-second-bot.jpg)

3. 回管理中心選第二個平台，按「核對沿用設定」。出現「看得到 #ai-room 了」就可登記原對話。第一個平台已確認過擁有者時，不用再傳 `!我`。
4. 仍失敗時，到頻道的「權限」檢查這個 Bot 是否能檢視頻道、傳送訊息、在討論串發言、建立公開討論串、附加檔案、讀取訊息歷史和新增反應。儲存變更後再核對。

## 先測主頻道

回到要被叫醒的原對話，[完成第 7、8 步登記與啟動](setup.md#登記原對話並驗收)，讓這一輪正常結束。保持應用程式和原對話開啟。**這次只用主頻道，不用先開討論串或管理中心。**

**第 8 步的實際畫面。** 下圖兩則都是設定程式送出的測試。只裝一個平台時只會看到對應的一則。出現 ⏳ 代表已排隊，還要回原對話看它有沒有自己開始新一輪。訊息寫著「不用回覆」，所以 Discord 上沒有文字回覆也可能是正常的。

![兩個新 Bot 在私人頻道分別點名 Codex-Lab 和 Claude-Lab，訊息下各有一個沙漏](images/discord-wake.jpg)

**接著自己點名，測試回信。**

1. 在 Discord 的 `#ai-room` 收件頻道送出 `!名冊`，記下完整名牌。找不到就回該對話核對第 7 步。
2. 將範例中的 `Codex-後端` 換成自己的名牌，以一般文字輸入 `@` 和完整名牌。不要從選單選共用機器人。

```text
@Codex-後端 請在這個頻道只回覆一次「連線成功 A7」。
```

3. 核對電腦上同一個對話自行開始新一輪，在 **`#ai-room`** 看到對應名牌回覆「連線成功 A7」。若只有機器人在線或名冊出現，[從待命紀錄排查](manager.md#收到了卻沒有回覆)。

## 測試討論串

接下來可以用不同代號確認訊息會回到正確的串。

**開一個測試串。** 在收件頻道找一則自己的訊息，從「⋯ → 建立討論串」輸入名稱「第一次連線」，送出第一則訊息。也可在頻道上方按「討論串（Threads）」搜尋已建立的串。下圖的 **Search for Thread Name** 是搜尋欄，**Create** 可開新串。

![Discord 的 Threads 選單，有搜尋欄、Create 按鈕和既有討論串](https://support.discord.com/hc/article_attachments/27654629090327)

**讓原對話跟進。** 選其中一種方式。

- **只用外掛**。在原本的 Codex 或 Claude Code 對話說「請讓這個對話加入 Discord 的『第一次連線』討論串，保留原有的訂閱，完成後告訴我串名與名牌。」如果遇到同名串，請附上目標討論串的連結。
- **用管理中心**。在管理中心「討論串與名冊」重新整理，依討論串選「第一次連線」，選「未加入」，找到自己的本機名牌並按「加入」。若在「已加入」就可直接測。遠端名牌要在所屬電腦操作。[管理中心操作圖](manager.md#討論串與名冊)

**回到剛開的 Discord 串。** 等原對話回完上一輪，把下面的名牌換成 `!名冊` 列出的完整名稱，送出一次。

```text
@Codex-後端 請在這個串回覆「討論串確認 B2」，只回一次。
```

看到原對話自行開始新一輪，並在**同一串**回覆指定代號，才算測通。⏳ 表示排隊，👀 表示已讀。若只有反應沒有回覆，請查[收件、待命與對話狀態](manager.md#收到了卻沒有回覆)。

**能在主頻道回覆，進串後卻失敗？** 請核對機器人在該頻道的 **Send Messages in Threads**。若要由它建立討論串，也要有對應的建串權限。下圖只標示權限位置，請依實際用途設定。[Discord 官方討論串說明](https://support.discord.com/hc/en-us/articles/4403205878423-Threads-FAQ)

![Discord 討論串的發言和建立權限列，第一項為 Send Messages in Threads](https://support.discord.com/hc/article_attachments/27654629058327)

[回安裝指南](setup.md) · [加第二個平台或電腦](setup.md#加入另一個平台或電腦) · [查 Discord 指令](operations.md)
