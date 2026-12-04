---
name: larch-preview
description: 在本機用 Larch 自己的播放器預覽專案 JSON，讓使用者直接在畫面上留回饋（改台詞、標語音、演出問題、附截圖），回饋寫成 feedback.jsonl 給 agent 修。做完或改完 Larch 劇本、要給人看成品之前用；不必推上平台、不必發佈。觸發詞：預覽、給我看、看成品、試玩、本機跑起來、回饋、修台詞、語音唸錯。
---

# larch-preview

本機伺服器供應 Larch 前端的快取，只把專案資料換成本機的 JSON，所以畫面就是 Larch 真正的播放器。
repo 在 `~/larch-preview`。前端快取由 `python3 sync.py` 從官網取得並存放於本機 `vendor/larch/`。

## 什麼時候用

- 寫完或改完劇本，要讓使用者看成品：**先用這個，不要為了看一眼就推版子或發佈**。
- 使用者說「這句唸錯」「這裡立繪不對」：請他在預覽上按 F 留回饋，比口頭描述準（會帶卡片 id、第幾句、截圖）。

## 不需要 Larch 專案

只要一個專案 JSON 檔就能跑，**不需要 Larch 帳號、金鑰或線上專案**。最少只要 `boards`：

```json
{"boards": [{"id": "main",
  "nodes": [
    {"id": "a", "data": {"type": "dialogue", "start": true, "speaker": "小明", "text": "你好。"}},
    {"id": "b", "data": {"type": "dialogue", "speaker": "小華", "text": "第二句。"}}],
  "edges": [{"source": "a", "target": "b"}]}]}
```

其他平台建專案時本來就有的欄位（`settings`、`characters`、`media`、`variables`、`languages`、名稱、卡片的 `position`、邊的 `id`）由 serve.py 自動補上；有寫就用你寫的。
沒補的話播放器會直接壞掉（沒有 `settings` 會壞、卡片沒有 `position` 也會壞），所以別自己刪那段補值。
卡片的 `data` 怎麼寫（`dialogueLines`、`stage.actors`、`background`、`bgm`、選擇卡、場景卡…）照 larch-vn skill 的欄位說明，跟推上平台的格式一樣，之後可以原樣推上去。
範本：`~/larch-preview/fixtures/minimal/project.json`（最小）、`fixtures/demo/project.json`（有場景卡與本機背景圖）。

## 開預覽

```bash
python3 ~/larch-preview/serve.py path/to/project.json      # http://127.0.0.1:8790/
python3 ~/larch-preview/serve.py --market <發佈id>          # 看市集上的作品（存成 ./larch-<id>/project.json）
python3 ~/larch-preview/serve.py --project <專案id>         # 抓自己線上的專案（~/.config/larch/key，只讀）
```

- 專案 JSON 吃三種形狀：裸專案、agent API 的 `{"project": …}`、市集回應。
- 素材可以寫相對路徑（`bg/night.webp`、`voice/l0.mp3`），從 JSON 所在資料夾讀，還沒上傳也能看。檔名不要有空白。
- **serve.py 要在背景一直開著**，把網址給使用者。之後你改 JSON，畫面一秒內自動重整並停在原本那張卡，不必叫使用者重新整理。
- port 被佔用會自動往後找空的，**網址以 serve.py 印出來的那行為準**。常有好幾條工作線同時開預覽，
  所以腳本要從輸出讀網址，或用 `--port 0` 讓系統挑。**關 server 只關自己啟動的那個 PID**，
  不要用「誰佔著這個 port 就關誰」，那可能是別條線的預覽。改了 serve.py 之後要重開，舊的 server 跑的是舊程式。

## 請使用者留回饋時要講的話

- 左上角「回饋」或按 **F**。每次打開預覽頁，**第一次**會跳出「分享這個分頁」的授權，按分享才會附截圖。之後都不用再按。
- 要全螢幕請按 **F11**。播放器自己的「全螢幕」鈕在預覽裡不作用，這是刻意的：它會蓋掉回饋鈕。
- 面板的「從這張卡開始」會跳過標題直接播那張卡，並補上前面延續下來的背景、BGM、立繪。**變數不會補**，條件分支在跳卡模式下可能跟實際路線不同。
- 按 **←** 回上一句（播放器本身沒有這個功能）：同一張卡就從上一句重播，已經在第一句就回上一張卡的最後一句（照走過的紀錄，沒有紀錄就照連線往回找）。是用跳卡做的，背景、BGM、立繪會補，**變數不會倒回去**。
- 左上角「跳到…」選單可以直接跳到任何一張卡；網址也吃參數：`http://127.0.0.1:8790/?card=<卡片id>&line=<第幾句>`，跳卡時網址會跟著更新，存書籤或重新整理都停在那裡。卡片 id 不存在會常駐提示並從頭播。

## 素材庫（唯讀）

頂欄「素材庫」另開一頁（`/shell/library.html`），列出專案 JSON 裡的角色（立繪、差分）與 `media`（圖、音訊、影片），每個標出被卡片用到幾次，沒用到的標紅。專案檔一改兩秒內自己更新。**只能看不能改**：要改角色或素材就改 JSON，或在 Larch 網頁改完用「雲端」拉回來。「用到幾次」是拿網址去數 boards 裡出現幾次，卡片用的是本機相對路徑、清單裡是雲端網址的話會顯示沒用到。

## 素材放 GitHub 走 jsDelivr

**先決定要不要用 jsDelivr**：素材所在的 repo 已經開了 GitHub Pages（例如每晚發文的日記網站），就直接用 Pages 網址，不要走 jsDelivr。素材放在沒開 Pages 的公開 repo、內容做完就固定，才用 jsDelivr 加下面的孤兒 tag。2026-11-03《優理的圖文日記》實測同一批 12 張圖、兩邊輪流抓兩輪：Pages 每張中位數約 0.32 秒、24 次全部 200；jsDelivr `@main` 冷啟動中位數 0.94 秒、最慢 3.8 秒，快取後 0.18 秒，但 repo 的 docs 有 94 MB，24 次裡有 4 次回 50 MB 上限的 403。每天都有新圖的作品走 jsDelivr，得每天打 tag、換網址。

卡片的圖、配樂可以放在公開 GitHub repo，JSON 填 `https://cdn.jsdelivr.net/gh/<帳號>/<repo>@<版本>/<路徑>`，本機預覽與 Larch 都載得到（RPG 地圖的圖例外，本機代理只放行 Larch 網域）。兩個坑（2026-10-07《仙泉．香布纏》實測）：

- **一個版本超過 50 MB 就 403**，回應內文是 `Package size exceeded the configured limit of 50 MB`。jsDelivr 算的是 `@<版本>` 那個時間點整個 repo 有哪些檔案（不看歷史），所以**釘在大 repo 的某個 commit 也一樣超過**（《格莉奇・調查篇》的 `@8b099dd` 是 686 MB）。快取裡的還拿得到，症狀是「有些圖慢、有些出不來、重新整理又好」，一次抓不準。
- **解法是孤兒 tag**：一個沒有上一層、只放這部作品用到的檔案的 commit，打 tag，網址的 `@main` 換成 `@<tag>`。用的是 repo 裡現成的 blob，不必 checkout，repo 也不會變大：
  ```bash
  export GIT_INDEX_FILE=$(mktemp -u)          # 暫存 index，不動工作目錄
  git ls-tree -r -z main -- <路徑…> | git update-index -z --index-info
  tree=$(git write-tree); unset GIT_INDEX_FILE
  git tag <tag> $(git commit-tree $tree -m "jsDelivr：<作品>")
  git push origin <tag>
  ```
  同一批 64 張實測：測試用的孤兒分支（31 MB）64/64，250 MB 的大 repo 56/64。tag 跟分支一樣是指到一個 commit，jsDelivr 照那個 commit 的檔案算大小。
- **怎麼分組看用到的總量**：上限是 50 MB，每組抓在 40 MB 以內，留空間給之後補檔。作品用到的檔案加起來 40 MB 以內，一個 tag 就夠；超過就分。要算的是作品實際用到的檔案，不是 repo 大小：《格莉奇・調查篇》的 repo 有 747 MB，用到的只有約 118 MB（配音 43、配樂與音效 55、圖 20），照類型分（配樂與音效單類就超過 40 MB，再拆兩組）比較合適，照卡片切會變成幾百個不到 1 MB 的 tag。《仙泉．香布纏》用一張卡片一個 tag（共 92 個，最大 17 MB）：好幾張卡共用的檔案放在第一張用到它的卡片，網址只有一個。實作在 larch-taoyuan 的 `buchan/jsd_tags.py`。
- **tag 打了就不改**：換圖就打下一版（`card-v3-8-r2`）再換網址，舊網址照樣能用。原本用 `@main` 為的是「重錄推上去不用改網址」，改成 tag 就沒有這個方便，要自己換。
- **tag 名不要用「v＋數字」開頭**：`v2-act1` 會被當成版本號解析不到，回 404。加前綴（`card-v2-act1`）就好。
- 驗收要把每個網址實際 GET 一次看狀態碼，不要只抓幾張；同一個網址在大 repo 上這次 403、下次 200 都發生過。

## 讀回饋、修、標記完成

```bash
python3 -m lp.feedback list <專案資料夾>                      # 在 ~/larch-preview 底下跑；一行一筆 open 的 JSON
python3 -m lp.feedback done <專案資料夾> <id> "改了什麼"        # 修完標記，搬進 feedback/archive/，面板上就不再出現
python3 -m lp.feedback archive-done <專案資料夾>               # 舊版留下、已處理但還沒搬走的一次清掉
```

（不在 `~/larch-preview` 底下的話：`PYTHONPATH=~/larch-preview python3 -m lp.feedback …`）

每筆的欄位：

| 欄位 | 意思 |
|---|---|
| `at` | `boardId`、`nodeId`、`lineIndex`、`speaker`、`text`。`matched` 是 `exact`／`prefix`／`picked`（使用者自己選的）／`none`（位置不確定，看 `note` 與截圖） |
| `text` | `from` → `to`，照改 |
| `voice` | `kind`：`misread`（`chars` 哪個字、`should` 該怎麼唸）／`tone`／`redo`／`other` |
| `staging` | `tags`：`actor` `expression` `background` `bgm` `effect` `transition` `other`，細節在 `note` |
| `rpg` | 只在 RPG 地圖卡上有：`map`（目前地圖卡 id）、`pos`（主角座標與朝向）、`vars`（這次遊玩中改過的變數，例如劇情進度 `phase`、`year`）、`recent`（最近 15 個事件：變數改動、跳卡、音樂、存檔）。RPG 在 sandbox iframe 裡讀不到畫面上的字，用這些對回程式裡的事件。變數只記這次遊玩中有改動的（讀檔或跳卡進來的舊值不會出現） |
| `screenshot` | 相對於專案資料夾的 PNG，**打開看**使用者當下看到什麼 |

- **專案 JSON 是從劇本產生的，就改劇本再重新產生**，不要只改 JSON，下次重產會被蓋回去。
- **不要直接改寫 `feedback.jsonl`**，要走 CLI：面板可能正在寫入，CLI 有檔案鎖。
- 語音唸錯的修法（同音字替身、重配）看 larch-vn 與 tts skill，這裡只負責把問題帶到你手上。

## 自己要看畫面

截圖授權要真人按，agent 自己看畫面走 Playwright 或 chrome-devtools MCP，直接開 `http://127.0.0.1:8790/`：
- 對話在 iframe `#player` 裡：講者 `.vn2-nameplate b`、內文 `.vn2-text`、對話框 `.vn2-box`。
- **點對話框會翻頁**，要把焦點移進播放器用 `#player` 的 `focus()`，不要用點的。
- 要跳到某張卡：`curl -X POST -H 'Content-Type: application/json' -d '{"card":"<nodeId>","line":0}' http://127.0.0.1:8790/api/lp/card`（`null` 回到從頭播）。
- 完整範例：`~/larch-preview/smoke.mjs`。

## 白板

上方的「白板」鈕（或按 **B**）切到 Larch 官方的白板檢視：整張版子的卡片、連線、分支、場景縮圖，不用登入。
網址帶 `?view=board` 直接開白板。卡片上的 ▶ 從那張卡開始試播，右上「預覽播放」從標題開始；
改了專案 JSON 白板也會自動重整。要給使用者看結構、檢查接線，丟這個比丟 JSON 清楚。
從選單跳卡會自動切回播放。

## RPG 地圖卡

Larch 2.0.0 的 RPG 地圖與戰鬥卡（`larch-rpg-system`）播得動：圖塊、角色、像素字型、血條、任務欄都在。
回饋面板判斷不出 RPG 對話框裡是哪一句，請使用者在「位置」手動選卡片、細節寫在備註。
RPG 用 WASD、方向鍵、q／e，跟預覽的 F（回饋）、B（白板）不衝突；但 2.2.0 起作者可以自訂 RPG 按鍵，
**如果把 F 或 B 設成 RPG 的按鍵，在預覽裡會被回饋或白板先攔走**，改用上方的按鈕操作。
RPG 地圖之間靠地圖事件跳轉、不是白板連線，所以跳到地圖卡時不會出現「從起點走不到」的提示。

## 網頁遊戲卡（2026-11 Larch 新卡）

`type: "plugin"`、`pluginId: "larch-web-game"`、`pluginCardId: "game"`，`pluginValues.game` 是遊戲 id。播放器從 `/webgame/<game>/<entry>` 載入：預覽先找專案 JSON 旁的 `webgame/<game>/`，沒有就向 larch.ink 代理已上傳的版本。範例：`fixtures/webgame/`，測試：`node tests/test_webgame.mjs`。

- **卡片要寫 `pluginPresentation: "fullscreen"`**，專案 `settings.plugins["larch-web-game"]` 要 `{"enabled": true}`。沒設全螢幕，播放器（線上也一樣）會在遊戲上蓋一般插件框擋住點擊。預覽不替它補，只在終端機印提醒。
- 內嵌框 `sandbox="allow-scripts allow-pointer-lock allow-orientation-lock"`：不能下載檔案、不能開新視窗（小遊戲卡、HUD 只有 `allow-scripts`，更少）。
- 遊戲裡的 AI 聊天（`/api/runtime/web-game-chat`）本機沒有後端，回 503 給遊戲。
- 格莉奇自己的作品用這種卡（見 glitch-agent 的 docs/作品製作.md）。

## 做不到的事

- 平台自己的 AI 卡（AI 對話、AI 導演）、雲端存檔、彈幕、登入功能：要打 larch.ink 的 API，本機一律沒有。
- 插件卡在 sandbox iframe 裡，回饋判斷不出那一刻在插件的哪一步，請使用者寫在備註。

## 匯出純靜態網頁 / GitHub Pages（突破專案大小上限 & 支援 Larch 插件卡全螢幕內嵌）

當專案過大（例如幾百個節點、數百 MB 素材，超出 Larch 雲端上傳限制）時，可使用 `export_pages.py` 將專案匯出為純靜態網頁：

```bash
# 匯出靜態網頁（預設使用軟連結，節省本機空間供本機測試）
python3 ~/larch-preview/export_pages.py path/to/project.json [輸出目錄]

# 匯出要 push 上 GitHub Pages 的版本（實體複製所有素材檔案）
python3 ~/larch-preview/export_pages.py path/to/project.json [輸出目錄] --copy-assets
```

- **無後端執行**：完全不依賴 Python 或 Node.js 後端，任何靜態託管（GitHub Pages, Cloudflare Pages）皆可直接執行。
- **支援任意子目錄**：已修補 Vite 動態載入路徑與路由，放在 `username.github.io/repo/` 也能運作。
- **沙盒 Storage 相容**：內建記憶體 Polyfill，即便被放在沙盒 `<iframe>` 中也不會觸發 `SecurityError`。
- **回嵌 Larch 專案**：在另一個外層 Larch 專案中使用「插件卡（Plugin Card）」，設定 `pluginPresentation: "fullscreen"` 即可無縫內嵌該 GitHub Pages 遊戲，並透過 `larch:complete` 雙向通訊返回主線。

## 前端快取

`vendor/larch/` 由 `python3 ~/larch-preview/sync.py` 從 larch.ink 下載，官網更新播放器後重跑即可，約 10 分鐘。帶雜湊的檔案抓不到時會重查官網版本：版本沒變代表官網自己也缺（2026-11-27 第五屆活動頁的 FifthChallengePage 就是），照常更新只警告；版本變了代表同步途中官網發版，不更新，再跑一次。
