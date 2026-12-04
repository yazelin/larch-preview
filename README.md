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
- **離線**：編輯器的 API 全部由本機回應，不連 larch.ink。圖片、音樂如果還放在 R2 或 jsDelivr，先用下面的「素材抓回本機」搬進專案資料夾，斷網也看得到，RPG 地圖也能玩。
- **插件定義**：專案啟用的插件（例如 RPG 系統），第一次打開時向 larch.ink 的公開端點抓一次，存在 `vendor/larch-plugins/`，之後一天更新一次，斷網就用舊的。
- **試玩存檔**：放在伺服器記憶體裡，關掉 serve.py 就清空，不會寫進專案檔。

做法：官方前端一行不改，serve.py 只回應編輯器打的那幾支 API。專案讀寫和共同編輯協定在 `serve.py`、`lp/collab.py`，其他端點的本機假資料在 `lp/studio.py`。這些替身只回給 `/studio` 頁面，播放器（`/`、`/play/…`）照舊拿 404，行為不變。

### 設定檔

`~/.config/larch-preview/studio.json`（環境變數 `LARCH_PREVIEW_CONFIG` 可改路徑），每次用到都重讀，改了不用重開：

```json
{
  "image": { "provider": "dot11", "base": "https://ching-tech.ddns.net/codex-image", "quality": "high" },
  "github": { "repo": "你的帳號/素材repo", "tagPrefix": "assets" }
}
```

金鑰不寫進 repo：`image.key` 沒填時，依序找環境變數 `CODEX_IMAGE_KEY`、`~/.bashrc` 裡的 `CODEX_IMAGE_KEY=`。`provider` 設成 `off` 就關掉生圖。

### AI 生圖

編輯器「專案素材 → AI 生成」、角色工坊換表情、去背，都轉送到 .11 的 codex-image，不扣 Larch 點數。

- 產出存成專案資料夾的 `media/ai/*.webp`，專案裡記相對路徑。
- 立繪、道具、表情包先叫模型畫在純綠底上，回來自動去背、去綠邊，存成透明 WebP。
- 排隊跟 `cg_jobs.py` 共用 `~/.cache/cg_jobs`（間隔、同時張數照那邊的設定），本機和其他產圖腳本不會一起塞給 .11。
- 配音、影片沒有本機替代，按下去會顯示「本機版不支援」。

### 上傳素材

「專案素材 → 上傳素材」的檔案存進 `media/uploads/`，同名不覆蓋（自動加 -2、-3），專案裡記相對路徑。大檔走分段上傳，素材「換檔」另存新檔、舊檔留著。

專案裡的相對路徑，送給編輯器與播放器時會改成 `/files/…`（RPG 地圖只認絕對網址），存回時再改回相對路徑；磁碟上的 project.json 永遠是相對路徑，搬資料夾、推 GitHub 都不受影響。

### 本機工具

編輯器左下角的「本機工具」按鈕（緊貼官方「回饋｜AI 協助」那顆，試玩時自動收起來）打開一個面板。版型照官方「設定」視窗：左邊分類、右邊內容，Esc 或點外面灰底都能關。分類有：

- **AI 生圖**：顯示編輯器的生圖目前送到哪裡（見上面的設定檔）。

- **素材抓回本機**：專案裡 jsDelivr、R2、Larch 的網址全部下載到 `media/remote/`，改成相對路徑。已經在本機的 jsDelivr 檔直接指回原檔，不重抓。
- **推上 GitHub**：專案資料夾裡的圖轉成 WebP、長邊縮到 1920，分批推成孤兒 tag（每個 40 MB 以內，jsDelivr 單一 repo 有 50 MB 上限；tag 名稱不以 v＋數字開頭，免得被當成版本號）。每個網址都打過、回 200 才改專案檔。repo 會公開，推之前會再問一次。
- **Larch 雲端**：「比對」列出雲端那份跟本機差在哪（每張白板、每張卡改了哪些欄位，濾掉 `measured`、`type: story` 這類編輯器自己補的雜訊）；確定後才能按「推送」。推送前一律拿掉 `settings.liveApiKey`；比對之後雲端又被改過就不推，要重新比對。「拉回」把雲端那份蓋回本機。

以上三件改專案檔之前，都先在 `.studio-backups/` 留一份。指令列也能做：

```bash
python3 -m lp.assets pull path/to/project.json
python3 -m lp.assets publish path/to/project.json --repo 帳號/repo [--prefix assets]
```

桌面程式專案選單的「推回 Larch」「推素材到 GitHub」，打開的是同一個面板的這兩區，整頁顯示，「回到編輯器」或 Esc 回去（`GET /api/lp/desktop/capabilities`）。

### 版本紀錄

編輯器的「版本紀錄」列出 `.studio-backups/` 裡的每一份：自動備份、自己按「記下這個版本」的、抓素材與推 GitHub 前留的。可以下載、還原；還原前目前那份會先留一份。自己記下的版本不會被自動備份的輪替刪掉。編輯器在還原前送來的「手上那份」最多留 10 份。

本機用不到的功能：配音、影片生成、分享連結、協作者，這些都在雲端。

編輯器存檔時，會照它自己的規則整理專案：補卡片的 `measured` 尺寸和 `type`、在 `settings` 加一組 `liveApiKey`、把插件設定的 JSON 字串換成有空格的格式。內容不變，只是推回 Larch 前用 diff 看會多出這些差異。

Larch 換了前端版本之後（`sync.py` 跑完），跑一次檢查：

```bash
node tests/test_studio.mjs                                   # 用 fixtures/minimal
node tests/test_studio.mjs path/to/project.json [卡片id]       # 用自己的專案（會先複製，原檔不動）
ONLINE=1 node tests/test_studio.mjs path/to/project.json      # 放行外部圖片，RPG 地圖要看圖時用
```

它會實際操作一遍：打開編輯器、雙擊卡片改一句台詞、按完成、確認專案檔改了、重開頁面台詞還在、按播放進到第一張卡，再上傳一張圖、用測試自己開的假 .11 生一張圖並按「使用這張」、記下版本再還原、打開本機工具面板，最後列出哪支 API 回了錯誤、專案資料夾裡的素材有沒有載不到。生圖不會打真的 .11，不花額度。單元測試：`python3 -m pytest tests`。

## 桌面程式

`desktop/` 是本機 Studio 的桌面外殼（Tauri 2），有 Linux 與 Windows 版。打開就是專案清單，選一個專案後主視窗載入它的 `/studio`。

安裝檔都不帶 Larch 的程式碼（官方前端）：第一次用時從 larch.ink 下載一份到本機。

- **Linux**：外殼在背景跑這個資料夾的 `serve.py`，官方前端用 `sync.py` 抓到 `vendor/larch/` 的那份。所以要先照上面裝好 larch-preview（預設在 `~/larch-preview`），安裝檔裡只有外殼。
- **Windows**：不用裝 Python、不用 clone。安裝檔自己帶一份嵌入版 Python（含 Pillow）與 `serve.py`、`lp/`、`shell/`；官方前端第一次開程式時自動下載到 `%LOCALAPPDATA%\tw.yazelin.larch-studio-local\vendor`。

### 安裝

```bash
cd ~/larch-preview/desktop/src-tauri
cargo tauri build                    # 需要 Rust、tauri-cli 2、libwebkit2gtk-4.1-dev
sudo apt install ./target/release/bundle/deb/larch-studio-local_0.2.0_amd64.deb
```

裝好後應用程式選單有「Larch 本機工作室」，也可以在終端機打 `larch-studio-local`，或直接帶專案路徑 `larch-studio-local path/to/project.json`。不想安裝就跑 `target/release/bundle/appimage/` 裡的 AppImage。

#### Windows

安裝檔由 GitHub Actions 的 `windows` 工作流程建（`.github/workflows/windows.yml`），在那次執行的 Artifacts 下載 `larch-studio-local-windows`，裡面有兩種，擇一：

- `larch-studio-local_0.2.0_x64-setup.exe`（建議）：裝到目前使用者（`%LOCALAPPDATA%\larch-studio-local`），不用系統管理員權限。
- `larch-studio-local_0.2.0_x64_zh-TW.msi`：裝到 Program Files，要系統管理員權限。

安裝檔沒有程式碼簽章，Windows 會跳「Windows 已保護您的電腦」：按「其他資訊」→「仍要執行」。Windows 10、11 內建 WebView2；沒有的話安裝程式會自動下載。

第一次打開會自動開始下載官方前端（約 26 MB、幾分鐘，可以取消；沒網路會說連不上）。之後不用網路也能開專案、編輯、預覽、回饋。

| | Windows 的位置 |
| --- | --- |
| 新專案、下載、匯入的專案 | `文件\LarchProjects` |
| 官方前端 | `%LOCALAPPDATA%\tw.yazelin.larch-studio-local\vendor` |
| 最近開啟清單 | `%APPDATA%\tw.yazelin.larch-studio-local\recent.json` |
| Larch API 金鑰（從 Larch 下載、推回雲端用） | `%USERPROFILE%\.config\larch\key`（純文字一行），或環境變數 `LARCH_API_KEY` |
| 本機 Studio 設定 | `%USERPROFILE%\.config\larch-preview\studio.json` |

AI 生圖預設關閉：要在 `studio.json` 設自己的生圖服務與金鑰才會開（見上面「AI 生圖」），沒設時編輯器的生圖會說明沒開，不會出錯。

自己建（要在 Windows 上，裝好 Rust、Node、Python 3.12）：

```powershell
python desktop\win_runtime.py          # 組 desktop\win-runtime\{python,app}（嵌入版 Python＋Pillow＋serve.py）
cd desktop\src-tauri
npx @tauri-apps/cli@2 build             # 產出 target\release\bundle\{msi,nsis}
```

`tauri.windows.conf.json` 只在 Windows 生效：打包 msi、nsis，把 `desktop/win-runtime/` 放進安裝檔的資源資料夾。外殼開啟時看資源資料夾裡有沒有 `app/serve.py` 與 `python/`，有就用它（Windows 版），沒有就照 Linux 的做法找 `~/larch-preview`。

### 功能

- **專案清單**：最近開過的專案、開啟專案 JSON 或資料夾、新建空專案、從 Larch 下載專案（填專案 ID，金鑰照 `~/.config/larch/key` 或 `LARCH_API_KEY`）、匯入 zip。新建、下載、匯入的專案放在 `~/LarchProjects/`。
- **拖放 zip 匯入**：把專案 zip 拖進視窗（專案清單或編輯器畫面都可以），就解開成新專案並打開。拖進圖片、音檔等其他檔案時，外殼把檔案讀進來、在放開的位置重新觸發一次 drop 交給編輯器（例如角色工坊的立繪區），單檔上限 25 MB。外殼自己接拖放，因為 WebKitGTK 2.52 把外部拖進來的檔案交給網頁時 `files` 是空的（Nautilus 實測）。
- **匯出 zip**：專案選單的「匯出 zip」把專案資料夾打包，不含 `.studio-backups/`、`feedback/` 和 `.bak` 備份檔。
- **切換專案**：專案選單的「最近開啟」或專案清單（Ctrl+Shift+O）。切換時先停掉舊的 serve.py 再開新的。同一個專案每次用同一個埠（由路徑算出，20000 到 28999），編輯器存在瀏覽器裡的偏好與草稿才不會每次歸零。
- **上方浮動列**：視窗沒有傳統選單列，改成畫面上方中央一條跟官方工具列同樣式的浮動列，在編輯器裡會自動擺在官方左上工具列與右上播放鈕之間，視窗窄時收成只剩圖示。左邊是專案名稱，點開是專案選單（專案清單、開啟專案、最近開啟、匯出 zip、在檔案管理員顯示、推回 Larch、推素材到 GitHub、更新官方前端、重新整理、開發者工具、結束），方向鍵可以移動、Esc 關掉；右邊是編輯、預覽、白板三顆切換鈕，在編輯器裡還有「本機工具」。在預覽與白板，預覽頁自己的工具列收起來，回饋、素材庫、雲端同步、跳到哪張卡都搬進這一條；素材庫開成浮層，Esc 或右上角關閉鈕關掉。白板頁的播放器會往下讓出浮動列的高度。按鈕看得到字時不跳提示，視窗窄到只剩圖示才有。
- **快捷鍵**：編輯器 Ctrl+1、預覽播放 Ctrl+2、白板唯讀 Ctrl+3、專案清單 Ctrl+Shift+O、開啟專案 Ctrl+O、重新整理 Ctrl+R、開發者工具 F12、結束 Ctrl+Q。焦點在遊戲畫面、本機工具或素材庫裡也有效。
- **回饋截圖**：按回饋（F 或浮動列的「回饋」）時，先把浮動列與工具列藏起來，請外殼把主視窗目前的畫面畫成 PNG（WebKitGTK 的 snapshot，`capture_view` 指令），再打開回饋視窗；截圖跟回饋一起存進 `feedback/`。播放器的立繪、背景、台詞，白板，RPG 地圖（WebGL）都截得到，Xvfb 與 Wayland 都實測過。外殼 8 秒沒回應或截圖失敗，回饋視窗照樣打開並寫出原因；「重新截圖」可以再截一次。瀏覽器裡照舊用分頁擷取，授權視窗 6 秒沒回應就先開回饋、不附圖。
- **頁面錯誤紀錄**：頁面上沒接住的錯誤會印在終端機（`[page] error …`），從終端機啟動時查得到。
- **同步**：專案選單或專案清單右上的「更新官方前端」跑 `sync.py`，另開視窗顯示進度（每 100 個檔案一行）。「取消」、Esc 或關掉進度視窗都會停止下載，刪掉下載到一半的 `vendor/larch.new`，原本的前端不動；換版用兩次改名，中途被打斷下次啟動會還原。第一次沒有前端快取時，專案清單上方會提示並提供同一顆按鈕。
- **存檔衝突提示**：專案檔在編輯器打開後被外部改過（VS Code、agent），編輯器存檔會被 serve.py 擋下（409）。外殼在畫面上方跳一張白色提示卡，按「重新整理」載入最新版。
- **視窗標題**：顯示目前專案名稱。
- **視窗大小**：預設 1440×920，螢幕工作區放不下就縮到工作區四周各留 24 像素、置中；專案清單的開始卡片依寬度自動換行。
- **確認與訊息視窗**：推送、拉回、推素材前的確認，打不開專案、匯入匯出結果，都用 Larch 風格的對話框（`shell/confirm.js`、`inject.js` 的 `__lslNotice`），不用系統的 confirm／GTK 訊息框。會蓋掉資料的動作預設焦點在「取消」，Esc＝取消；推送前的改動清單太長時在框裡捲動。
- **回饋時遊戲凍結**：回饋、雲端視窗開著時，播放器換成剛截的定格畫面、本身 `display: none`，RPG 地圖不再重繪；沒凍結時 WebKitGTK 的頁面行程吃滿一核，快速打字會掉字（Xvfb 實測 50 字只進 9 到 22 字，凍結後 5 輪都 50 字）。
- **關閉不留行程**：關視窗或 Ctrl+Q 會結束 serve.py；外殼被強制結束時，serve.py 也會跟著結束（Linux 用 PR_SET_PDEATHSIG，Windows 把子行程放進「Job 關閉就全部結束」的 Job Object）。
- **回饋截圖**：Linux 叫 WebKitGTK 的 snapshot，Windows 叫 WebView2 的 CapturePreview，都截主視窗目前看得到的範圍（含 iframe 裡的播放器、RPG 的 WebGL canvas）。

專案選單的「推回 Larch」「推素材到 GitHub」由 serve.py 那一側實作。外殼的約定：`GET /api/lp/desktop/capabilities` 回 `{"pushLarch": "/頁面路徑", "pushGithub": "/頁面路徑"}`，外殼就把主視窗導到那一頁；端點不存在或缺那一項時，選單顯示還沒啟用。

### 介面樣式

自己做的頁面（專案清單、本機工具、預覽外框與回饋、素材庫、提示卡）共用 `shell/larch-ui.css`，顏色、圓角、陰影、字型照 Larch 編輯器實際量到的值；圖示是 `shell/icons.js`，從 lucide-static 取出用到的那幾個打包進 repo，不走 CDN。`desktop/ui/` 裡的 `larch-ui.css`、`icons.js` 是同一份的副本（外殼的專案清單不經過 serve.py），改了要一起複製，`tests/test_ui_assets.py` 會比對。

### 環境變數

| 變數 | 預設 | 用途 |
| --- | --- | --- |
| `LARCH_PREVIEW_DIR` | `~/larch-preview`（Windows：安裝資料夾的 `app`） | larch-preview 資料夾（serve.py、sync.py） |
| `LARCH_VENDOR_DIR` | `<larch-preview>/vendor`（Windows：`%LOCALAPPDATA%\tw.yazelin.larch-studio-local\vendor`） | 官方前端快取的上層資料夾（底下有 `larch/`、`larch-plugins/`）；serve.py、sync.py 也認這個變數 |
| `LARCH_PROJECTS_DIR` | `~/LarchProjects`（Windows：`文件\LarchProjects`） | 新建、下載、匯入專案的存放處 |
| `LARCH_PYTHON` | `python3`（Windows：安裝資料夾的 `python\python.exe`） | 執行 serve.py 用的 Python |

### 測試

```bash
python3 -m pytest tests/test_desktop_helper.py       # 新建、zip 匯入匯出
node tests/test_desktop_inject.mjs                   # 注入頁面的程式：409 提示、拖放 zip、浮動列與選單、快捷鍵（含焦點在 iframe 裡）
node tests/test_confirm.mjs                          # 確認視窗：Esc／Enter、預設焦點、長清單捲動、推送取消不送出
node tests/test_desktop_feedback.mjs                 # 桌面回饋截圖的頁面這一側：截圖時機、存檔、失敗與逾時
python3 -m pytest tests/test_ui_assets.py           # 介面共用檔：desktop/ui 的副本、圖示齊全、沒有 emoji
cd desktop/src-tauri && cargo test                   # 外殼的小函式
xvfb-run -a desktop/src-tauri/target/release/larch-studio-local --selftest A/project.json B/project.json
```

`--selftest` 不用手動操作：依序開 A、開 B、從「最近開啟」選單切回 A、匯出 zip 再匯入、在匯入的那份按回饋送出並檢查存下的截圖（不是一片空白、沒截到浮動列與回饋視窗），每一步確認 `/studio` 白板畫出卡片、舊的 serve.py 已結束、埠沒變，結果一行一筆 JSON，最後自己關掉。自我測試的最近開啟清單寫在暫存資料夾，跑完就刪，不會動到平常用的清單。兩個選用的環境變數：`LSL_SELFTEST_SCENARIO=腳本.js` 在按回饋前先在預覽頁跑一段腳本（例如按「開始遊戲」進到 RPG 地圖），`LSL_SELFTEST_SHOT_OUT=資料夾` 把截圖另存一份出來看。在 Wayland 桌面跑：`GDK_BACKEND=wayland larch-studio-local --selftest A B`。跑完用 `ps` 看沒有殘留的 `serve.py`。

Windows 版在 GitHub Actions 的 windows runner 上驗（`.github/workflows/windows.yml`）：組執行環境、`cargo test`、打包、用 NSIS 安裝檔裝起來，接著跑 `tests/win_gui.mjs`（外殼設 `LSL_WEBVIEW_DEBUG_PORT` 時 WebView2 開除錯埠，用 playwright 接上去實際操作：第一次開程式自動下載官方前端並按取消、再讓它下載完、新建專案開 `/studio`、沒生圖金鑰時的說明、用 taskkill 強制結束外殼看 serve.py 有沒有跟著結束）、`--selftest`（同上，含 WebView2 回饋截圖）、Windows 上的 pytest。截圖與安裝後的檔案上傳成那次執行的 artifact。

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
