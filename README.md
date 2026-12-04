# larch-preview

在本機用 [Larch](https://larch.ink) 自己的播放器預覽專案 JSON，不必推上雲端平台。預覽畫面上可以直接留回饋，回饋寫成檔案，AI Agent 讀了就能直接修復。

存檔後大約 1 秒，預覽自己重整，停在原本那張卡、那一句。改的時候不打雲端 API，就不會撞到官方的寫入限流（2026-10-06 實測：agent 連續第 13 次寫入回 429，要等 49～52 秒）。

### macOS / Linux

```bash
git clone https://github.com/yazelin/larch-preview ~/larch-preview
cd ~/larch-preview && python3 sync.py
ln -s ~/larch-preview ~/.claude/skills/larch-preview     # Claude Code
ln -s ~/larch-preview ~/.agents/skills/larch-preview     # Codex、agy、GitHub Copilot CLI 等讀 ~/.agents/skills 的 agent
```

### Windows（PowerShell 原生執行，免 WSL）

在開始功能表搜尋打開「PowerShell」，依序複製貼上執行：

```powershell
git clone https://github.com/yazelin/larch-preview "$HOME\larch-preview"
cd "$HOME\larch-preview"
python sync.py

# 建立 Agent Skill 連結（免管理員權限）
New-Item -ItemType Junction -Path "$HOME\.claude\skills\larch-preview" -Target "$HOME\larch-preview" -Force
New-Item -ItemType Junction -Path "$HOME\.agents\skills\larch-preview" -Target "$HOME\larch-preview" -Force
```

> **注意**：播放器前端的程式碼屬於 Larch 官方，這個 repo 不放。第一次安裝、或 Larch 平台更新之後，跑一次 `sync.py`，它會從 larch.ink 把前端抓到本機的 `vendor/larch/`（第一次大約 26 MB）。前端沒變就不會重抓，要整包重抓加 `--force`。

`sync.py` 以 8 條並行下載前端檔案。若同步途中遇到帶雜湊檔案回 404，會重新抓避開快取的首頁並重爬；首頁版本改變時立即重抓，版本相同時等 120 秒再試，最多爬 4 輪。每日排程在台灣時間 03:17 執行。

## 用法

```bash
python3 serve.py path/to/project.json      # 開 http://127.0.0.1:8790/
python3 serve.py --market <發佈id>          # 抓市集那份存成 ./larch-<id>/project.json 再預覽
python3 serve.py --project <專案id>         # 用 ~/.config/larch/key 抓自己的線上專案（只讀）
```

- **專案格式**：專案 JSON 吃三種形狀：裸專案、agent API 的 `{"project": …}`、市集回應。
- **不需要 Larch 帳號/專案**：最少只要 `boards`（見 `fixtures/minimal/project.json`），`settings`、`characters`、卡片座標等欄位會由伺服器自動補上。
- **本地素材支援**：素材可以寫相對路徑（`bg/night.webp`、`voice/l0.mp3`），從專案 JSON 所在資料夾讀取，還沒上傳雲端也能完整預覽。
- **素材放 GitHub 走 jsDelivr**：JSON 填 `cdn.jsdelivr.net/gh/<帳號>/<repo>@<版本>/<路徑>`，本機預覽載得到（RPG 地圖的圖例外）。兩個坑：jsDelivr 把整個 repo 當一個套件，**超過 50 MB 就回 403**（快取過期的那幾張會慢或出不來），釘在大 repo 的某個 commit 也一樣超過（算的是那個版本整個 repo 的檔案）。解法是**孤兒 tag**：只放作品用到的檔案、沒有上一層的 commit，網址指到那個 tag，用到的超過 40 MB 就分成幾個（例如一張卡片一個）；**tag 名不要用「v＋數字」開頭**，`v2-act1` 會被當成版本號而 404。
- **1 秒熱重載**：修改專案 JSON 後，畫面一秒內自動重整並停在原本那張卡。
- **白板模式**：按鍵盤 `B` 或點擊上方「白板」按鈕，切換到 Larch 官方的白板畫面（在本機跑，只能看）。
- **即時回饋**：按鍵盤 `F` 彈出回饋面板，自動帶入卡片 ID、行數與即時截圖。在 RPG 地圖卡上另外記下目前地圖、主角座標、這次遊玩改過的變數與最近的事件（`rpg` 欄位），因為 RPG 在 sandbox iframe 裡、讀不到畫面上的字。
- **素材庫（唯讀）**：上方「素材庫」另開一頁，列出角色的立繪與差分、專案的圖片音訊影片，標出每個被卡片用到幾次。只能看，要改請改專案 JSON。

## 本機 Studio

serve.py 開著時，用瀏覽器打開 `http://127.0.0.1:8790/studio`，就是 Larch 官方的編輯器，不用登入，讀寫的是本機那份 project.json。網址會自動帶上專案 id。

- **改了就存進本機檔**：白板拖卡、改台詞、連線、刪卡、角色工坊，都直接寫回 project.json，預覽同時跟著更新。編輯器按「播放」可以試玩，RPG 地圖卡也能玩。
- **寫入前留備份**：專案資料夾裡的 `.studio-backups/`，十分鐘最多一份，留最近 30 份。
- **外面改過就不蓋掉**：編輯器開著時，VS Code 或 agent 改了 project.json，編輯器下一次整份存檔會被擋下，避免蓋掉外面的修改。看到存檔失敗就重新整理頁面。
- **離線**：編輯器的 API 全部由本機回應，不連 larch.ink。圖片、音樂如果放在 R2 或 jsDelivr，斷網時看不到，台詞和白板照樣能改。
- **插件定義**：專案啟用的插件（例如 RPG 系統），第一次打開時向 larch.ink 的公開端點抓一次，存在 `vendor/larch-plugins/`，之後一天更新一次，斷網就用舊的。
- **試玩存檔**：放在伺服器記憶體裡，關掉 serve.py 就清空，不會寫進專案檔。

做法：官方前端一行不改，serve.py 只回應編輯器打的那幾支 API。專案讀寫和共同編輯協定在 `serve.py`、`lp/collab.py`，其他端點的本機假資料在 `lp/studio.py`。這些替身只回給 `/studio` 頁面，播放器（`/`、`/play/…`）照舊拿 404，行為不變。

本機用不到的功能：AI 生圖、配音、上傳素材、版本紀錄、分享連結、協作者，這些都在雲端，按下去會失敗。

編輯器存檔時，會照它自己的規則整理專案：補卡片的 `measured` 尺寸和 `type`、在 `settings` 加一組 `liveApiKey`、把插件設定的 JSON 字串換成有空格的格式。內容不變，只是推回 Larch 前用 diff 看會多出這些差異。

Larch 換了前端版本之後（`sync.py` 跑完），跑一次檢查：

```bash
node tests/test_studio.mjs                                   # 用 fixtures/minimal
node tests/test_studio.mjs path/to/project.json [卡片id]       # 用自己的專案（會先複製，原檔不動）
ONLINE=1 node tests/test_studio.mjs path/to/project.json      # 放行外部圖片，RPG 地圖要看圖時用
```

它會實際操作一遍：打開編輯器、雙擊卡片改一句台詞、按完成、確認專案檔改了、重開頁面台詞還在、按播放進到第一張卡，並列出哪支 API 回了錯誤。

## 網頁遊戲卡

用新版 Larch 播放器快取開啟下列範例，點過第一句對話就會進入遊戲。選出口 A 或 B，會接到各自的下一張卡。

```bash
python3 serve.py fixtures/webgame/project.json
```

把遊戲建置放在 `project.json` 同層的 `webgame/<game>/`。卡片用 `type: "plugin"`、`pluginId: "larch-web-game"` 和 `pluginCardId: "game"`。`pluginValues.game` 是 16 到 40 個小寫英文字母或數字，`entry` 預設為 `index.html`。`pluginValues.params` 和 `pluginValues.exits` 都是 JSON 字串。白板連線的 `sourceHandle` 用 `wg-<出口 id>`。

卡片一定要寫 `pluginPresentation: "fullscreen"`，專案的 `settings.plugins["larch-web-game"]` 要是 `{"enabled": true}`。少了全螢幕設定，播放器會在遊戲上面蓋一個一般插件框，擋住點擊，線上 larch.ink 也一樣。預覽不會替你補上這個值，只在終端機印提醒，讓本機看到的跟線上一致。插件沒啟用時，預覽會先補上再提醒你，因為 Larch 編輯器新增這種卡時也會自動啟用。

- 有同 ID 的本機資料夾時，播放器從該資料夾讀取整個遊戲。缺少本機資料夾時，預覽伺服器會向 `https://larch.ink/webgame/` 讀取線上建置。用 `--market` 或 `--project` 下載的專案也適用。
- 本機伺服器會替 Unity 的 `.gz`、`.br` 建置檔送出對應的 `Content-Encoding`，`.unityweb` 由 Unity 載入程式解壓縮。
- 遊戲跑在隔離的 iframe 裡。本機建置會原樣送出，可用範例的 `postMessage` 協定讀取參數、寫變數、存檔和選出口。存檔存在瀏覽器，同一網址與遊戲 ID 在重整後可讀回。AI 聊天會收到本機無法使用的錯誤。

```bash
python3 export_pages.py fixtures/webgame/project.json web_player --copy-assets
```

靜態匯出會一併帶上本機的 `webgame/<game>/`，也能放在 GitHub Pages 的子路徑。預設建立軟連結，部署用 `--copy-assets` 複製檔案。靜態站沒有線上遊戲代理。若建置使用預壓縮檔案，靜態主機須設定對應的 `Content-Type`、`Content-Encoding`，以及讓隔離 iframe 讀取檔案的 CORS 回應標頭。

回歸測試可用 `node tests/test_webgame.mjs` 執行，需先裝好 `playwright-core` 和 `/opt/google/chrome/chrome`，並等播放器快取同步完成。

## 給 AI Agent：回饋修復迴圈

1. 在背景開著 `python3 serve.py <project.json>`。
2. 讀取待處理回饋：`python3 -m lp.feedback list <專案資料夾>`（一行一筆 JSON）。
3. 取得位置（`boardId`、`nodeId`、`lineIndex`）與修改內容（`text` / `voice` / `staging` / `screenshot`）；RPG 地圖卡看 `rpg`（`map`、`pos`、`vars`、`recent`）。
4. 修改專案後標記完成：`python3 -m lp.feedback done <專案資料夾> <id> "改了什麼"`。

## 授權

MIT © 林亞澤

---

[GitHub](https://github.com/yazelin) · [Facebook](https://www.facebook.com/yaze.lin.gm) · [請亞澤喝咖啡](https://buymeacoffee.com/yazelin) · [亞澤的部落格](https://yazelin.github.io/)
