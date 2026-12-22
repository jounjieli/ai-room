# 說明用的圖

| 圖 | 用在 | 原始檔 |
|---|---|---|
| `overview.png` | README 開頭：整體怎麼運作 | `src/overview.html` |
| `discord-example.png` | README「怎麼用」：Discord 討論串裡的樣子 | `src/discord-example.html` |
| `install-paths.png` | README「安裝」：有 git 和沒有 git 兩條路 | `src/install-paths.html` |
| `setup-steps.png` | README「設定」：8 個步驟 | `src/setup-steps.html` |

這四張都是畫出來的說明圖和示意圖，不是真的畫面截圖；裡面的名牌、串名、檔名都是虛構的。

## 怎麼改

1. 改 `src/` 裡對應的 `.html`。四張共用的樣式在 `src/fig.css`。
2. 重新輸出（需要 Google Chrome 和 Python 的 Pillow）：

   ```powershell
   python docs/images/src/render.py docs/images/src/overview.html docs/images/overview.png
   ```

   Chrome 不在預設位置時，先把環境變數 `CHROME` 設成它的路徑。
3. 打開輸出的 PNG 看一遍：有沒有跑版、字有沒有被切掉。

## 加真的畫面截圖時

公開前逐張確認圖裡沒有：真的帳號名稱和頭像、伺服器名、電腦名、名牌、串名、任何編號、路徑裡的使用者名稱、金鑰。有就塗掉或重拍；塗不乾淨的那張不要放。圖檔的中繼資料（拍攝程式、電腦名）也要清掉。
