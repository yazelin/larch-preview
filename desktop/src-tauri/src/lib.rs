//! 本機版 Larch Studio 的桌面外殼。
//!
//! 外殼本身很薄：在背景跑 larch-preview 的 serve.py（只綁 127.0.0.1、埠由系統挑），主視窗載入它的 /studio。
//! 官方前端不打包進來，用 larch-preview 資料夾裡 sync.py 抓的那份（預設 ~/larch-preview，可用 LARCH_PREVIEW_DIR 換）。
//! Windows 版不靠使用者裝 python 或 clone repo：安裝檔帶一份 Python 與 serve.py、lp/（資源資料夾 python/、app/），
//! 官方前端第一次開程式時下載到 %LOCALAPPDATA%\tw.yazelin.larch-studio-local\vendor。
//! 專案檔操作（新建、下載、zip）交給 desktop/helper.py，這裡只管視窗、選單、子行程。

use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{mpsc, Mutex};
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter, Manager, RunEvent, Url, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};
use tauri_plugin_opener::OpenerExt;

const INJECT: &str = include_str!("inject.js");
const FRAME_KEYS: &str = include_str!("frame-keys.js");
const SELFTEST_CAPTURE: &str = include_str!("selftest-capture.js");
const APP_TITLE: &str = "Larch 本機工作室";
const MAX_RECENT: usize = 12;

struct Serve {
    child: Child,
    port: u16,
}

#[derive(Default)]
struct AppState {
    serve: Mutex<Option<Serve>>,
    project: Mutex<Option<PathBuf>>,
    syncing: AtomicBool,
    /// 跑中的 sync.py 行程 id（取消用）、使用者按了取消
    sync_pid: Mutex<Option<u32>>,
    sync_cancelled: AtomicBool,
    /// 自我測試時，頁面回報的 studio 載入結果送到這裡
    selftest: Mutex<Option<mpsc::Sender<Value>>>,
}

// ---------- 路徑與設定 ----------

fn home() -> PathBuf {
    dirs::home_dir().unwrap_or_else(|| PathBuf::from("."))
}

/// 安裝檔自帶的執行環境（Windows 版）：資源資料夾裡有 app/serve.py 就用它與 python/，
/// 官方前端放使用者資料夾（程式裝在唯讀的 Program Files）。Linux 的 .deb、AppImage 沒有帶，照舊用 ~/larch-preview。
struct Bundle {
    app: PathBuf,
    python: PathBuf,
    data: PathBuf,
}

static BUNDLE: std::sync::OnceLock<Option<Bundle>> = std::sync::OnceLock::new();

fn init_bundle(app: &tauri::App) {
    let found = app.path().resource_dir().ok().and_then(|res| {
        let res = dunce::simplified(&res).to_path_buf();
        let py = if cfg!(windows) { res.join("python").join("python.exe") } else { res.join("python").join("bin").join("python3") };
        let data = app.path().app_local_data_dir().ok()?;
        (res.join("app").join("serve.py").is_file() && py.is_file()).then(|| Bundle { app: res.join("app"), python: py, data })
    });
    if let Some(b) = &found {
        eprintln!("[bundle] 用安裝檔帶的執行環境：{}，官方前端放 {}", b.app.display(), b.data.join("vendor").display());
    }
    let _ = BUNDLE.set(found);
}

fn bundle() -> Option<&'static Bundle> {
    BUNDLE.get().and_then(|b| b.as_ref())
}

fn repo_dir() -> PathBuf {
    if let Some(p) = std::env::var_os("LARCH_PREVIEW_DIR") {
        return PathBuf::from(p);
    }
    match bundle() {
        Some(b) => b.app.clone(),
        None => home().join("larch-preview"),
    }
}

/// 官方前端快取的上層資料夾（底下有 larch/、larch-plugins/）。serve.py、sync.py 用 LARCH_VENDOR_DIR 收到同一個位置。
fn vendor_dir() -> PathBuf {
    if let Some(p) = std::env::var_os("LARCH_VENDOR_DIR") {
        return PathBuf::from(p);
    }
    match bundle() {
        Some(b) => b.data.join("vendor"),
        None => repo_dir().join("vendor"),
    }
}

fn projects_root() -> PathBuf {
    if let Some(p) = std::env::var_os("LARCH_PROJECTS_DIR") {
        return PathBuf::from(p);
    }
    // Windows 放「文件」底下（使用者找得到）；其他平台照舊 ~/LarchProjects
    #[cfg(windows)]
    if let Some(d) = dirs::document_dir() {
        return d.join("LarchProjects");
    }
    home().join("LarchProjects")
}

fn python() -> String {
    if let Ok(p) = std::env::var("LARCH_PYTHON") {
        return p;
    }
    match bundle() {
        Some(b) => b.python.to_string_lossy().to_string(),
        None => "python3".into(),
    }
}

/// 執行系統的 python3。AppImage 的啟動程式會設 PYTHONHOME、PYTHONPATH、LD_LIBRARY_PATH 指到映像檔裡面，
/// 系統的 python3 吃到就起不來（2026-12-04 實測），一律拿掉。
fn py_command() -> Command {
    let mut c = Command::new(python());
    for k in ["PYTHONHOME", "PYTHONPATH", "LD_LIBRARY_PATH", "PYTHONNOUSERSITE"] {
        c.env_remove(k);
    }
    c.env("LARCH_VENDOR_DIR", vendor_dir());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        // 不跳出黑色主控台視窗；中文 Windows 的預設編碼是 cp950，輸出、讀寫檔一律改 UTF-8
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        c.creation_flags(CREATE_NO_WINDOW).env("PYTHONUTF8", "1").env("PYTHONIOENCODING", "utf-8");
    }
    c
}

/// 把子行程綁到外殼的壽命：Linux 在 spawn 前設 PR_SET_PDEATHSIG（見 spawn_serve_here），
/// Windows 把它放進一個「Job 關閉就全部結束」的 Job Object。外殼被工作管理員強制結束時，
/// 系統關掉 Job 的最後一個 handle，serve.py、sync.py 跟著結束，不留在背景佔著埠。
#[cfg(windows)]
fn bind_to_app_lifetime(child: &Child) {
    use std::os::windows::io::AsRawHandle;
    use windows_sys::Win32::System::JobObjects::*;
    static JOB: std::sync::OnceLock<usize> = std::sync::OnceLock::new();
    let job = *JOB.get_or_init(|| unsafe {
        let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if job.is_null() {
            return 0;
        }
        let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            &info as *const _ as *const std::ffi::c_void,
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        );
        // handle 不關：跟程式同壽，程式一結束系統才關它
        job as usize
    });
    if job != 0 {
        unsafe {
            AssignProcessToJobObject(job as _, child.as_raw_handle() as _);
        }
    }
}

#[cfg(not(windows))]
fn bind_to_app_lifetime(_child: &Child) {}

fn vendor_ok() -> bool {
    vendor_dir().join("larch").join("index.html").is_file()
}

fn key_ok() -> bool {
    std::env::var("LARCH_API_KEY").map(|k| !k.trim().is_empty()).unwrap_or(false)
        || home().join(".config/larch/key").is_file()
}

fn recent_file(app: &AppHandle) -> PathBuf {
    // --selftest 時外殼設了 LSL_CONFIG_DIR 指到暫存目錄，測試開過的專案不進使用者的最近清單
    if let Ok(d) = std::env::var("LSL_CONFIG_DIR") {
        if !d.is_empty() {
            return PathBuf::from(d).join("recent.json");
        }
    }
    app.path().app_config_dir().unwrap_or_else(|_| home().join(".config/larch-studio-local")).join("recent.json")
}

fn load_recent(app: &AppHandle) -> Vec<String> {
    std::fs::read_to_string(recent_file(app))
        .ok()
        .and_then(|s| serde_json::from_str::<Vec<String>>(&s).ok())
        .unwrap_or_default()
}

fn save_recent(app: &AppHandle, list: &[String]) {
    let f = recent_file(app);
    if let Some(d) = f.parent() {
        let _ = std::fs::create_dir_all(d);
    }
    let _ = std::fs::write(&f, serde_json::to_string_pretty(list).unwrap_or_default());
}

fn push_recent(app: &AppHandle, path: &Path) {
    let p = path.to_string_lossy().to_string();
    let mut list = load_recent(app);
    list.retain(|x| x != &p);
    list.insert(0, p);
    list.truncate(MAX_RECENT);
    save_recent(app, &list);
}

/// 專案名稱：JSON 的 name（裸專案或 {"project": …}），讀不到就用資料夾名
fn project_name(path: &Path) -> String {
    let from_json = std::fs::read_to_string(path)
        .ok()
        .and_then(|s| serde_json::from_str::<Value>(&s).ok())
        .and_then(|v| {
            let p = v.get("project").cloned().unwrap_or(v);
            p.get("name").and_then(|n| n.as_str()).map(|s| s.to_string())
        })
        .filter(|s| !s.trim().is_empty());
    from_json.unwrap_or_else(|| {
        path.parent().and_then(|d| d.file_name()).map(|s| s.to_string_lossy().to_string()).unwrap_or_default()
    })
}

/// 使用者給的可能是資料夾或 JSON：資料夾就找裡面的 project.json
fn resolve_project(p: &Path) -> Result<PathBuf, String> {
    let p = if p.is_dir() { p.join("project.json") } else { p.to_path_buf() };
    if !p.is_file() {
        return Err(format!("找不到專案檔：{}", p.display()));
    }
    dunce::canonicalize(&p).map_err(|e| e.to_string())
}

// ---------- helper.py ----------

fn helper(args: &[&str]) -> Result<Value, String> {
    let script = repo_dir().join("desktop/helper.py");
    let out = py_command()
        .arg(&script)
        .args(args)
        .current_dir(repo_dir())
        .stdin(Stdio::null())
        .output()
        .map_err(|e| format!("執行 {} 失敗：{e}", script.display()))?;
    let text = String::from_utf8_lossy(&out.stdout);
    let line = text.lines().rev().find(|l| l.trim_start().starts_with('{')).unwrap_or("");
    let v: Value = serde_json::from_str(line).map_err(|_| {
        format!("helper.py 沒有回應結果：{}{}", text.trim(), String::from_utf8_lossy(&out.stderr).trim())
    })?;
    if let Some(e) = v.get("error").and_then(|e| e.as_str()) {
        return Err(e.to_string());
    }
    Ok(v)
}

// ---------- serve.py 子行程 ----------

enum ServeMsg {
    Port(u16),
    Line(String),
}

type SpawnReq = (PathBuf, mpsc::Sender<Result<Serve, String>>);

/// PR_SET_PDEATHSIG 綁的是「建立子行程的那條執行緒」：執行緒一結束，子行程就收到 SIGTERM。
/// 開專案多半在短命的工作執行緒裡，所以一律交給這條跟程式同壽的執行緒去 spawn。
fn spawner() -> &'static Mutex<mpsc::Sender<SpawnReq>> {
    static S: std::sync::OnceLock<Mutex<mpsc::Sender<SpawnReq>>> = std::sync::OnceLock::new();
    S.get_or_init(|| {
        let (tx, rx) = mpsc::channel::<SpawnReq>();
        std::thread::Builder::new()
            .name("serve-spawner".into())
            .spawn(move || {
                for (path, reply) in rx {
                    let _ = reply.send(spawn_serve_here(&path));
                }
            })
            .expect("建立 serve-spawner 執行緒失敗");
        Mutex::new(tx)
    })
}

fn spawn_serve(project: &Path) -> Result<Serve, String> {
    let (tx, rx) = mpsc::channel();
    spawner().lock().unwrap().send((project.to_path_buf(), tx)).map_err(|e| e.to_string())?;
    rx.recv().map_err(|e| e.to_string())?
}

fn spawn_serve_here(project: &Path) -> Result<Serve, String> {
    if !vendor_ok() {
        return Err(format!(
            "找不到官方前端快取（{}）。用選單「同步 > 更新官方前端」下載一次。",
            vendor_dir().join("larch").display()
        ));
    }
    let mut cmd = py_command();
    cmd.arg("-u")
        .arg(repo_dir().join("serve.py"))
        .arg(project)
        .args(["--port", &stable_port(project).to_string()])
        .current_dir(project.parent().unwrap_or(Path::new(".")))
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(target_os = "linux")]
    unsafe {
        use std::os::unix::process::CommandExt;
        // 外殼被強制結束（kill -9、當掉）時，子行程跟著收到 SIGTERM，不留孤兒
        cmd.pre_exec(|| {
            libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGTERM);
            Ok(())
        });
    }
    let mut child = cmd.spawn().map_err(|e| format!("啟動 serve.py 失敗：{e}"))?;
    bind_to_app_lifetime(&child);
    let (tx, rx) = mpsc::channel::<ServeMsg>();
    let out = child.stdout.take().unwrap();
    let err = child.stderr.take().unwrap();
    let tx2 = tx.clone();
    std::thread::spawn(move || {
        for line in BufReader::new(out).lines().map_while(Result::ok) {
            eprintln!("[serve] {line}");
            if let Some(port) = parse_port(&line) {
                let _ = tx.send(ServeMsg::Port(port));
            }
        }
    });
    std::thread::spawn(move || {
        for line in BufReader::new(err).lines().map_while(Result::ok) {
            eprintln!("[serve] {line}");
            let _ = tx2.send(ServeMsg::Line(line));
        }
    });
    let deadline = Instant::now() + Duration::from_secs(30);
    let mut errors = Vec::new();
    while Instant::now() < deadline {
        match rx.recv_timeout(Duration::from_millis(200)) {
            Ok(ServeMsg::Port(port)) => return Ok(Serve { child, port }),
            Ok(ServeMsg::Line(l)) => errors.push(l),
            Err(mpsc::RecvTimeoutError::Timeout) => {}
            Err(mpsc::RecvTimeoutError::Disconnected) => break,
        }
        if let Ok(Some(status)) = child.try_wait() {
            // 讓讀錯誤輸出的執行緒把最後幾行送完
            while let Ok(m) = rx.recv_timeout(Duration::from_millis(300)) {
                if let ServeMsg::Line(l) = m {
                    errors.push(l)
                }
            }
            return Err(format!("serve.py 結束了（{status}）：{}", tail(&errors)));
        }
    }
    let _ = child.kill();
    let _ = child.wait();
    Err(format!("serve.py 30 秒內沒有回報網址：{}", tail(&errors)))
}

/// 同一個專案每次用同一個埠：編輯器的偏好、離線救援草稿、網頁遊戲存檔都存在瀏覽器、以來源（含埠）區分，
/// 埠每次不同就全部歸零。埠由專案路徑雜湊到 20000–28999；被佔用時 serve.py 會自己往後找。
fn stable_port(project: &Path) -> u16 {
    let mut h: u32 = 0x811c9dc5;
    for b in project.to_string_lossy().bytes() {
        h = (h ^ b as u32).wrapping_mul(0x01000193);
    }
    20000 + (h % 9000) as u16
}

fn tail(lines: &[String]) -> String {
    let n = lines.len().saturating_sub(6);
    lines[n..].join("\n")
}

/// serve.py 啟動時印「預覽：http://127.0.0.1:<port>/　回饋：…」
fn parse_port(line: &str) -> Option<u16> {
    let i = line.find("http://127.0.0.1:")? + "http://127.0.0.1:".len();
    let digits: String = line[i..].chars().take_while(|c| c.is_ascii_digit()).collect();
    digits.parse().ok()
}

fn stop_serve(app: &AppHandle) {
    let state = app.state::<AppState>();
    let old = state.serve.lock().unwrap().take();
    if let Some(mut s) = old {
        let _ = s.child.kill();
        let _ = s.child.wait();
    }
}

fn current_port(app: &AppHandle) -> Option<u16> {
    app.state::<AppState>().serve.lock().unwrap().as_ref().map(|s| s.port)
}

fn current_pid(app: &AppHandle) -> Option<u32> {
    app.state::<AppState>().serve.lock().unwrap().as_ref().map(|s| s.child.id())
}

// ---------- 視窗 ----------

// 開啟時的視窗大小：預設 1440×920，但不超過螢幕的工作區（扣掉工作列、面板），四周留一點邊。
// 1280×800 的螢幕原本會被 1440×920 撐出去，編輯器右邊、底部工具列、小地圖都被切掉。
const DEFAULT_SIZE: (f64, f64) = (1440.0, 920.0);
const MIN_SIZE: (f64, f64) = (900.0, 600.0);
const SCREEN_MARGIN: f64 = 24.0;

/// 工作區（邏輯像素）放得下的視窗大小與最小大小。螢幕比最小大小還小時，最小大小也跟著縮，不讓視窗撐出螢幕。
fn window_size_for(work_w: f64, work_h: f64) -> ((f64, f64), (f64, f64)) {
    let avail_w = (work_w - SCREEN_MARGIN * 2.0).max(320.0);
    let avail_h = (work_h - SCREEN_MARGIN * 2.0).max(240.0);
    let size = (DEFAULT_SIZE.0.min(avail_w), DEFAULT_SIZE.1.min(avail_h));
    let min = (MIN_SIZE.0.min(size.0), MIN_SIZE.1.min(size.1));
    (size, min)
}

/// 主視窗的大小、最小大小、左上角位置（邏輯像素），依主螢幕的工作區算。
/// 視窗建立前就算好交給 builder：建立後才 center() 的話，GTK 還不知道視窗多大，會把左上角放在螢幕正中央（Xvfb 實測）。
fn initial_geometry(app: &tauri::App) -> Option<((f64, f64), (f64, f64), (f64, f64))> {
    let m = app.primary_monitor().ok().flatten().or_else(|| app.available_monitors().ok()?.into_iter().next())?;
    let scale = m.scale_factor();
    let wa = m.work_area();
    let (ww, wh) = (wa.size.width as f64 / scale, wa.size.height as f64 / scale);
    let (size, min) = window_size_for(ww, wh);
    let pos = (wa.position.x as f64 / scale + (ww - size.0) / 2.0, wa.position.y as f64 / scale + (wh - size.1) / 2.0);
    eprintln!("[window] 工作區 {}x{}（縮放 {}），視窗 {}x{} 放在 {},{}", wa.size.width, wa.size.height, scale, size.0, size.1, pos.0, pos.1);
    Some((size, min, pos))
}

/// Windows 實測（tests/win_gui.mjs）要用 CDP 接上 WebView2：設了 LSL_WEBVIEW_DEBUG_PORT 才開除錯埠。
/// 環境變數 WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS 會被 wry 自己設的參數蓋掉（CI 實測埠沒開），所以從這裡加。
/// 同一個 WebView2 資料夾的每個視窗參數必須一樣，主視窗與同步視窗都套這個。前面幾個 --disable-features 是 wry 的預設值。
fn with_test_args<'a, R: tauri::Runtime, M: Manager<R>>(b: WebviewWindowBuilder<'a, R, M>) -> WebviewWindowBuilder<'a, R, M> {
    #[cfg(windows)]
    if let Some(port) = std::env::var("LSL_WEBVIEW_DEBUG_PORT").ok().filter(|p| p.chars().all(|c| c.is_ascii_digit()) && !p.is_empty()) {
        return b.additional_browser_args(&format!(
            "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection --remote-debugging-port={port}"
        ));
    }
    b
}

fn main_window(app: &AppHandle) -> Option<tauri::WebviewWindow> {
    app.get_webview_window("main")
}

fn launcher_url() -> Url {
    #[cfg(windows)]
    let u = "http://tauri.localhost/index.html";
    #[cfg(not(windows))]
    let u = "tauri://localhost/index.html";
    Url::parse(u).unwrap()
}

fn show_launcher(app: &AppHandle) {
    if let Some(w) = main_window(app) {
        let _ = w.navigate(launcher_url());
    }
}

fn navigate(app: &AppHandle, route: &str) -> Result<(), String> {
    let port = current_port(app).ok_or("還沒打開專案")?;
    let url = Url::parse(&format!("http://127.0.0.1:{port}{route}")).map_err(|e| e.to_string())?;
    main_window(app).ok_or("找不到主視窗")?.navigate(url).map_err(|e| e.to_string())
}

fn set_title(app: &AppHandle) {
    let title = match app.state::<AppState>().project.lock().unwrap().as_ref() {
        Some(p) => format!("{} — {}", project_name(p), APP_TITLE),
        None => APP_TITLE.to_string(),
    };
    if let Some(w) = main_window(app) {
        let _ = w.set_title(&title);
    }
}

fn open_project(app: &AppHandle, path: &Path) -> Result<(), String> {
    let path = resolve_project(path)?;
    stop_serve(app);
    let serve = spawn_serve(&path)?;
    let state = app.state::<AppState>();
    *state.serve.lock().unwrap() = Some(serve);
    *state.project.lock().unwrap() = Some(path.clone());
    push_recent(app, &path);
    set_title(app);
    rebuild_menu(app);
    navigate(app, "/studio")
}

// 訊息改用頁面裡 Larch 風格的訊息視窗（inject.js 的 __lslNotice）；GTK 原生訊息框標題、按鈕都跟介面不搭。
// 頁面還在載入（__lslNotice 還沒定義）就等一下再試；沒有主視窗時才退回原生訊息框。
fn notice(app: &AppHandle, kind: &str, title: &str, msg: &str, native: MessageDialogKind) {
    if let Some(w) = main_window(app) {
        let args = format!(
            "{},{},{}",
            serde_json::to_string(kind).unwrap(),
            serde_json::to_string(title).unwrap(),
            serde_json::to_string(msg).unwrap()
        );
        let js = format!(
            "(function f(n){{if(window.__lslNotice)window.__lslNotice({args});else if(n<40)setTimeout(function(){{f(n+1)}},250);}})(0)"
        );
        if w.eval(&js).is_ok() {
            return;
        }
    }
    app.dialog().message(msg).title(title).kind(native).blocking_show();
}

fn error_box(app: &AppHandle, title: &str, msg: &str) {
    notice(app, "error", title, msg, MessageDialogKind::Error);
}

fn info_box(app: &AppHandle, title: &str, msg: &str) {
    notice(app, "info", title, msg, MessageDialogKind::Info);
}

fn open_or_report(app: &AppHandle, path: &Path) {
    if let Err(e) = open_project(app, path) {
        error_box(app, "打不開專案", &e);
    }
}

// ---------- 選單 ----------

/// 原生選單列拿掉了（2026-12-04 改成頁面上的 Larch 風格浮動選單，見 inject.js），
/// 專案或最近清單變了就叫目前頁面重新讀一次。
fn rebuild_menu(app: &AppHandle) {
    if let Some(w) = main_window(app) {
        let _ = w.eval("window.dispatchEvent(new Event('lsl-state'))");
    }
}

fn handle_menu(app: &AppHandle, id: &str) {
    let project = app.state::<AppState>().project.lock().unwrap().clone();
    match id {
        "launcher" | "new_project" | "download" => show_launcher(app),
        "open_file" => {
            if let Some(p) = app.dialog().file().set_title("開啟專案 JSON").add_filter("Larch 專案", &["json"]).blocking_pick_file() {
                if let Ok(p) = p.into_path() {
                    open_or_report(app, &p);
                }
            }
        }
        "open_folder" => {
            if let Some(p) = app.dialog().file().set_title("開啟專案資料夾").blocking_pick_folder() {
                if let Ok(p) = p.into_path() {
                    open_or_report(app, &p);
                }
            }
        }
        "import_zip" => {
            if let Some(p) = app.dialog().file().set_title("匯入 zip").add_filter("zip", &["zip"]).blocking_pick_file() {
                if let Ok(p) = p.into_path() {
                    match import_zip(app, &p) {
                        Ok(_) => {}
                        Err(e) => error_box(app, "匯入失敗", &e),
                    }
                }
            }
        }
        "export_zip" => {
            let Some(proj) = project else { return };
            let name = format!("{}.zip", project_name(&proj));
            let dlg = app.dialog().file().set_title("匯出 zip").add_filter("zip", &["zip"]).set_file_name(&name);
            let dlg = match proj.parent().and_then(|d| d.parent()) {
                Some(d) => dlg.set_directory(d),
                None => dlg,
            };
            if let Some(out) = dlg.blocking_save_file() {
                if let Ok(out) = out.into_path() {
                    match helper(&["export-zip", &proj.to_string_lossy(), &out.to_string_lossy()]) {
                        Ok(v) => info_box(app, "匯出完成", &format!("{}\n共 {} 個檔案", out.display(), v["files"])),
                        Err(e) => error_box(app, "匯出失敗", &e),
                    }
                }
            }
        }
        "reveal" => {
            if let Some(proj) = project {
                if let Err(e) = app.opener().reveal_item_in_dir(&proj) {
                    error_box(app, "打不開檔案管理員", &e.to_string());
                }
            }
        }
        "quit" => {
            stop_serve(app);
            app.exit(0);
        }
        "view_studio" => {
            let _ = navigate(app, "/studio");
        }
        "view_play" => {
            let _ = navigate(app, "/");
        }
        "view_board" => {
            let _ = navigate(app, "/?view=board");
        }
        "reload" => {
            if let Some(w) = main_window(app) {
                let _ = w.eval("location.reload()");
            }
        }
        "devtools" => {
            if let Some(w) = main_window(app) {
                w.open_devtools();
            }
        }
        "sync_vendor" => start_sync(app),
        "push_larch" => open_feature(app, "pushLarch", "推回 Larch"),
        "push_github" => open_feature(app, "pushGithub", "推素材到 GitHub"),
        _ => {
            if let Some(i) = id.strip_prefix("recent_").and_then(|s| s.parse::<usize>().ok()) {
                if let Some(p) = load_recent(app).get(i) {
                    open_or_report(app, Path::new(p));
                }
            }
        }
    }
}

/// 推回 Larch、推素材到 GitHub 由功能線在 serve.py 實作。
/// 約定：GET /api/lp/desktop/capabilities 回 {"pushLarch": "/頁面路徑", "pushGithub": "/頁面路徑"}，
/// 外殼把主視窗導到那一頁；端點不存在或沒有那一項，就顯示還沒啟用。
fn open_feature(app: &AppHandle, key: &str, label: &str) {
    let Some(port) = current_port(app) else { return };
    let route = ureq::get(&format!("http://127.0.0.1:{port}/api/lp/desktop/capabilities"))
        .set("Origin", &format!("http://127.0.0.1:{port}"))
        .timeout(Duration::from_secs(5))
        .call()
        .ok()
        .and_then(|r| r.into_string().ok())
        .and_then(|s| serde_json::from_str::<Value>(&s).ok())
        .and_then(|v| v.get(key).and_then(|x| x.as_str()).map(|s| s.to_string()))
        .filter(|s| s.starts_with('/'));
    match route {
        Some(r) => {
            let _ = navigate(app, &r);
        }
        None => info_box(app, label, &format!("「{label}」要等功能線完成後啟用。")),
    }
}

// ---------- 同步官方前端 ----------

fn start_sync(app: &AppHandle) {
    let state = app.state::<AppState>();
    if state.syncing.swap(true, Ordering::SeqCst) {
        if let Some(w) = app.get_webview_window("sync") {
            let _ = w.set_focus();
        }
        return;
    }
    let app2 = app.clone();
    let _ = app.run_on_main_thread(move || {
        if app2.get_webview_window("sync").is_none() {
            let _ = with_test_args(WebviewWindowBuilder::new(&app2, "sync", WebviewUrl::App("sync.html".into())))
                .title("更新官方前端")
                .inner_size(720.0, 460.0)
                .build();
        }
    });
    let app = app.clone();
    std::thread::spawn(move || {
        // 等同步視窗的頁面掛好事件監聽
        std::thread::sleep(Duration::from_millis(800));
        let st = app.state::<AppState>();
        st.sync_cancelled.store(false, Ordering::SeqCst);
        let first = !vendor_ok();   // 第一次下載（本來沒有官方前端）：完成後不用重新整理，同步視窗自己關
        let code = run_sync(&app);
        let cancelled = st.sync_cancelled.swap(false, Ordering::SeqCst);
        // Windows 沒有 SIGTERM，取消是直接結束 sync.py，它來不及刪下載到一半的 larch.new，這裡代刪。
        // 正好結束在換版的兩次改名之間的話，下次 sync.py 開頭的 recover() 會把 larch.old 放回去。
        #[cfg(windows)]
        if cancelled {
            let _ = std::fs::remove_dir_all(vendor_dir().join("larch.new"));
        }
        st.syncing.store(false, Ordering::SeqCst);
        let _ = app.emit("sync-done", json!({ "code": code, "cancelled": cancelled, "vendorOk": vendor_ok(), "first": first }));
    });
}

fn run_sync(app: &AppHandle) -> i32 {
    let mut child = match py_command()
        .arg("-u")
        .arg(repo_dir().join("sync.py"))
        .current_dir(repo_dir())
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
    {
        Ok(c) => c,
        Err(e) => {
            let _ = app.emit_to("sync", "sync-log", format!("啟動 sync.py 失敗：{e}"));
            return -1;
        }
    };
    bind_to_app_lifetime(&child);
    *app.state::<AppState>().sync_pid.lock().unwrap() = Some(child.id());
    let err = child.stderr.take().unwrap();
    let app2 = app.clone();
    let t = std::thread::spawn(move || {
        for line in BufReader::new(err).lines().map_while(Result::ok) {
            let _ = app2.emit_to("sync", "sync-log", line);
        }
    });
    for line in BufReader::new(child.stdout.take().unwrap()).lines().map_while(Result::ok) {
        let _ = app.emit_to("sync", "sync-log", line);
    }
    let _ = t.join();
    let code = child.wait().ok().and_then(|s| s.code()).unwrap_or(-1);
    *app.state::<AppState>().sync_pid.lock().unwrap() = None;
    code
}

/// 取消同步：送 SIGTERM 給 sync.py。sync.py 收到後刪掉下載到一半的 vendor/larch.new，
/// 原本的 vendor/larch 不動；正在換版（兩次 rename）的那一瞬間它會先做完再結束。
fn stop_sync(app: &AppHandle) {
    let st = app.state::<AppState>();
    let pid = *st.sync_pid.lock().unwrap();
    if let Some(pid) = pid {
        st.sync_cancelled.store(true, Ordering::SeqCst);
        #[cfg(unix)]
        unsafe {
            libc::kill(pid as libc::pid_t, libc::SIGTERM);
        }
        #[cfg(windows)]
        terminate_pid(pid);
    }
}

#[cfg(windows)]
fn terminate_pid(pid: u32) {
    use windows_sys::Win32::Foundation::CloseHandle;
    use windows_sys::Win32::System::Threading::{OpenProcess, TerminateProcess, PROCESS_TERMINATE};
    unsafe {
        let h = OpenProcess(PROCESS_TERMINATE, 0, pid);
        if !h.is_null() {
            TerminateProcess(h, 130);
            CloseHandle(h);
        }
    }
}

#[tauri::command]
async fn cancel_sync(app: AppHandle) {
    stop_sync(&app);
}

// ---------- 給頁面呼叫的指令 ----------

fn import_zip(app: &AppHandle, zip: &Path) -> Result<Value, String> {
    let v = helper(&["import-zip", &zip.to_string_lossy(), &projects_root().to_string_lossy()])?;
    let path = v["path"].as_str().ok_or("匯入結果沒有路徑")?.to_string();
    open_project(app, Path::new(&path))?;
    Ok(v)
}

#[tauri::command]
async fn env_info(app: AppHandle) -> Value {
    let recent: Vec<Value> = load_recent(&app)
        .iter()
        .map(|p| {
            let path = Path::new(p);
            json!({ "path": p, "name": project_name(path), "exists": path.is_file(),
                    "dir": path.parent().map(|d| d.display().to_string()) })
        })
        .collect();
    let current = app.state::<AppState>().project.lock().unwrap().clone();
    json!({
        "repo": repo_dir(), "repoOk": repo_dir().join("serve.py").is_file(),
        "vendorOk": vendor_ok(), "vendor": vendor_dir(), "bundled": bundle().is_some(),
        "keyPath": home().join(".config").join("larch").join("key"),
        "projectsRoot": projects_root(), "keyOk": key_ok(),
        "recent": recent, "current": current, "port": current_port(&app),
    })
}

#[tauri::command]
async fn open_path(app: AppHandle, path: String) -> Result<(), String> {
    open_project(&app, Path::new(&path))
}

#[tauri::command]
async fn pick_open(app: AppHandle, kind: String) -> Result<bool, String> {
    let picked = if kind == "folder" {
        app.dialog().file().set_title("開啟專案資料夾").blocking_pick_folder()
    } else {
        app.dialog().file().set_title("開啟專案 JSON").add_filter("Larch 專案", &["json"]).blocking_pick_file()
    };
    match picked.and_then(|p| p.into_path().ok()) {
        Some(p) => open_project(&app, &p).map(|_| true),
        None => Ok(false),
    }
}

#[tauri::command]
async fn new_project(app: AppHandle, name: String) -> Result<(), String> {
    let v = helper(&["new", &projects_root().to_string_lossy(), name.trim()])?;
    open_project(&app, Path::new(v["path"].as_str().unwrap_or_default()))
}

#[tauri::command]
async fn download_project(app: AppHandle, id: String) -> Result<(), String> {
    let id = id.trim().trim_start_matches("https://larch.ink/studio?project=").to_string();
    if id.is_empty() || !id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_') {
        return Err("專案 ID 只能有英數字、- 和 _".into());
    }
    let v = helper(&["download", &projects_root().to_string_lossy(), &id])?;
    open_project(&app, Path::new(v["path"].as_str().unwrap_or_default()))
}

#[tauri::command]
async fn import_zip_path(app: AppHandle, path: String) -> Result<(), String> {
    import_zip(&app, Path::new(&path)).map(|_| ())
}

/// 拖進視窗的 zip：頁面把檔案內容整包送過來（原始位元組），檔名放在 x-name 標頭
#[tauri::command]
async fn import_zip_bytes(app: AppHandle, request: tauri::ipc::Request<'_>) -> Result<(), String> {
    let tauri::ipc::InvokeBody::Raw(bytes) = request.body() else {
        return Err("要送 zip 的原始內容".into());
    };
    let name = request
        .headers()
        .get("x-name")
        .and_then(|h| h.to_str().ok())
        .map(percent_decode)
        .unwrap_or_else(|| "imported.zip".into());
    let name = Path::new(&name).file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or("imported.zip".into());
    let tmpdir = std::env::temp_dir().join(format!("larch-studio-import-{}", std::process::id()));
    std::fs::create_dir_all(&tmpdir).map_err(|e| e.to_string())?;
    let tmp = tmpdir.join(&name);
    std::fs::write(&tmp, bytes).map_err(|e| e.to_string())?;
    let r = import_zip(&app, &tmp);
    let _ = std::fs::remove_dir_all(&tmpdir);
    r.map(|_| ())
}

// ---------- 拖檔進視窗 ----------
const DROP_FILE_MAX: u64 = 25 * 1024 * 1024;
const DROP_TOTAL_MAX: u64 = 60 * 1024 * 1024;

fn base64(bytes: &[u8]) -> String {
    const T: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(bytes.len().div_ceil(3) * 4);
    for c in bytes.chunks(3) {
        let n = (c[0] as u32) << 16 | (*c.get(1).unwrap_or(&0) as u32) << 8 | *c.get(2).unwrap_or(&0) as u32;
        out.push(T[(n >> 18 & 63) as usize] as char);
        out.push(T[(n >> 12 & 63) as usize] as char);
        out.push(if c.len() > 1 { T[(n >> 6 & 63) as usize] as char } else { '=' });
        out.push(if c.len() > 2 { T[(n & 63) as usize] as char } else { '=' });
    }
    out
}

fn mime_of(path: &Path) -> &'static str {
    match path.extension().and_then(|e| e.to_str()).map(|e| e.to_ascii_lowercase()).as_deref() {
        Some("png") => "image/png",
        Some("jpg") | Some("jpeg") => "image/jpeg",
        Some("webp") => "image/webp",
        Some("gif") => "image/gif",
        Some("svg") => "image/svg+xml",
        Some("mp3") => "audio/mpeg",
        Some("wav") => "audio/wav",
        Some("ogg") => "audio/ogg",
        Some("m4a") => "audio/mp4",
        Some("mp4") => "video/mp4",
        Some("webm") => "video/webm",
        Some("json") => "application/json",
        _ => "application/octet-stream",
    }
}

/// 拖進視窗的檔案。zip 由外殼直接匯入（可能幾百 MB，不經過網頁）；其他檔案讀進來，
/// 在網頁上同一個位置重新觸發一次 drop（inject.js 的 __lslNativeDrop），編輯器照常收圖片、音檔。
fn on_file_drop(app: &AppHandle, paths: &[PathBuf], x: f64, y: f64) {
    let Some(w) = main_window(app) else { return };
    let zip = paths.iter().find(|p| p.extension().and_then(|e| e.to_str()).is_some_and(|e| e.eq_ignore_ascii_case("zip")));
    let mut files = Vec::new();
    let mut skipped = Vec::new();
    let mut total = 0u64;
    if zip.is_none() {
        for p in paths.iter().filter(|p| p.is_file()) {
            let name = p.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
            let size = std::fs::metadata(p).map(|m| m.len()).unwrap_or(u64::MAX);
            if size > DROP_FILE_MAX || total + size > DROP_TOTAL_MAX {
                skipped.push(name);
                continue;
            }
            match std::fs::read(p) {
                Ok(b) => {
                    total += size;
                    files.push(json!({ "name": name, "type": mime_of(p), "b64": base64(&b) }));
                }
                Err(_) => skipped.push(name),
            }
        }
    }
    let msg = json!({
        "x": x, "y": y,
        "zip": zip.map(|z| z.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default()),
        "files": files, "skipped": skipped,
    });
    let _ = w.eval(&format!("window.__lslNativeDrop && window.__lslNativeDrop({msg})"));
    if let Some(z) = zip.cloned() {
        let app = app.clone();
        std::thread::spawn(move || {
            if let Err(e) = import_zip(&app, &z) {
                error_box(&app, "匯入失敗", &e);
            }
        });
    }
}

fn percent_decode(s: &str) -> String {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            if let Some(v) = std::str::from_utf8(&b[i + 1..i + 3]).ok().and_then(|h| u8::from_str_radix(h, 16).ok()) {
                out.push(v);
                i += 3;
                continue;
            }
        }
        out.push(b[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).to_string()
}

#[tauri::command]
async fn remove_recent(app: AppHandle, path: String) {
    let mut list = load_recent(&app);
    list.retain(|x| x != &path);
    save_recent(&app, &list);
    rebuild_menu(&app);
}

#[tauri::command]
async fn run_sync_cmd(app: AppHandle) {
    start_sync(&app);
}

#[tauri::command]
async fn menu_action(app: AppHandle, id: String) {
    // 開檔對話框會擋住，放到自己的執行緒，跟原本原生選單的做法一樣
    std::thread::spawn(move || handle_menu(&app, &id));
}

/// 注入到 serve.py 頁面的程式回報狀態（studio 卡片畫好了、存檔撞到 409）
#[tauri::command]
async fn page_report(app: AppHandle, kind: String, data: Value) {
    eprintln!("[page] {kind} {data}");
    if matches!(kind.as_str(), "studio" | "boot" | "capture") {
        if let Some(tx) = app.state::<AppState>().selftest.lock().unwrap().as_ref() {
            let _ = tx.send(json!({ "kind": kind, "data": data }));
        }
    }
}

// ---------- 回饋截圖 ----------
// 回饋要附「現在畫面長怎樣」給 AI 看。WebKitGTK 的 getDisplayMedia 不會回應，改請 WebKit 把主視窗目前看得到的範圍畫成圖：
// 含 iframe 裡的播放器、白板與 RPG 的 WebGL canvas（實測見 README）。回傳 PNG 原始位元組，頁面自己轉 data URL。
#[tauri::command]
async fn capture_view(app: AppHandle) -> Result<tauri::ipc::Response, String> {
    let win = main_window(&app).ok_or("找不到主視窗")?;
    let (tx, rx) = std::sync::mpsc::channel::<Result<Vec<u8>, String>>();
    #[cfg(target_os = "linux")]
    win.with_webview(move |wv| {
        use webkit2gtk::{SnapshotOptions, SnapshotRegion, WebViewExt};
        wv.inner().snapshot(SnapshotRegion::Visible, SnapshotOptions::NONE, None::<&webkit2gtk::gio::Cancellable>, move |res| {
            let png = res.map_err(|e| format!("WebKit 截圖失敗：{e}")).and_then(|surface| {
                let img = cairo::ImageSurface::try_from(surface).map_err(|_| "截到的不是點陣圖".to_string())?;
                let mut buf = Vec::new();
                img.write_to_png(&mut buf).map_err(|e| format!("轉 PNG 失敗：{e}"))?;
                Ok(buf)
            });
            let _ = tx.send(png);
        });
    })
    .map_err(|e| format!("拿不到畫面：{e}"))?;
    // Windows：WebView2 的 CapturePreview 把目前顯示的畫面（含 iframe、WebGL canvas）寫進記憶體串流
    #[cfg(windows)]
    win.with_webview(move |wv| unsafe {
        use webview2_com::Microsoft::Web::WebView2::Win32::COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_PNG;
        use webview2_com::CapturePreviewCompletedHandler;
        use windows::Win32::Foundation::HGLOBAL;
        use windows::Win32::System::Com::StructuredStorage::{CreateStreamOnHGlobal, GetHGlobalFromStream};
        use windows::Win32::System::Memory::{GlobalLock, GlobalSize, GlobalUnlock};
        let start = (|| -> windows::core::Result<()> {
            let core = wv.controller().CoreWebView2()?;
            let stream = CreateStreamOnHGlobal(HGLOBAL::default(), true)?;
            let s2 = stream.clone();
            let tx2 = tx.clone();
            let handler = CapturePreviewCompletedHandler::create(Box::new(move |res| {
                let png = res.map_err(|e| format!("WebView2 截圖失敗：{e}")).and_then(|_| {
                    let h = GetHGlobalFromStream(&s2).map_err(|e| e.to_string())?;
                    let n = GlobalSize(h);
                    let p = GlobalLock(h) as *const u8;
                    if p.is_null() || n == 0 {
                        return Err("截圖是空的".to_string());
                    }
                    let buf = std::slice::from_raw_parts(p, n).to_vec();
                    let _ = GlobalUnlock(h);
                    Ok(buf)
                });
                let _ = tx2.send(png);
                Ok(())
            }));
            core.CapturePreview(COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_PNG, &stream, &handler)
        })();
        if let Err(e) = start {
            let _ = tx.send(Err(format!("WebView2 截圖失敗：{e}")));
        }
    })
    .map_err(|e| format!("拿不到畫面：{e}"))?;
    #[cfg(not(any(target_os = "linux", windows)))]
    {
        let _ = (win, &tx);
        return Err("這個平台還不支援截圖".into());
    }
    #[allow(unreachable_code)]
    let got = tauri::async_runtime::spawn_blocking(move || rx.recv_timeout(Duration::from_secs(6)))
        .await
        .map_err(|e| e.to_string())?;
    match got {
        Ok(Ok(png)) => Ok(tauri::ipc::Response::new(png)),
        Ok(Err(e)) => Err(e),
        Err(_) => Err("截圖逾時（6 秒）".into()),
    }
}

// ---------- 自我測試 ----------

#[cfg(not(windows))]
fn pid_alive(pid: u32) -> bool {
    Path::new(&format!("/proc/{pid}")).exists()
        && std::fs::read_to_string(format!("/proc/{pid}/stat")).map(|s| !s.contains(") Z ")).unwrap_or(false)
}

#[cfg(windows)]
fn pid_alive(pid: u32) -> bool {
    use windows_sys::Win32::Foundation::{CloseHandle, STILL_ACTIVE};
    use windows_sys::Win32::System::Threading::{GetExitCodeProcess, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION};
    unsafe {
        let h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if h.is_null() {
            return false;
        }
        let mut code = 0u32;
        let ok = GetExitCodeProcess(h, &mut code) != 0;
        CloseHandle(h);
        ok && code == STILL_ACTIVE as u32
    }
}

/// --selftest A B：開 A → 開 B → 從「最近開啟」選單切回 A，每一步確認 studio 白板有卡片、舊的 serve.py 已結束，
/// 最後結束程式。結果一行一筆 JSON 印到標準輸出；外面再用 ps 確認沒有殘留行程。
fn selftest(app: AppHandle, a: PathBuf, b: PathBuf) {
    let (tx, rx) = mpsc::channel::<Value>();
    *app.state::<AppState>().selftest.lock().unwrap() = Some(tx);
    let mut ok = true;
    let mut step = |name: &str, pass: bool, detail: Value| {
        ok &= pass;
        println!("{}", json!({ "step": name, "pass": pass, "detail": detail }));
    };
    let wait_studio = |rx: &mpsc::Receiver<Value>| wait_kind(rx, "studio", |_| true, 120);

    // 1. 開 A
    let r = open_project(&app, &a);
    let pid_a = current_pid(&app);
    let port_a = current_port(&app);
    let rep = if r.is_ok() { wait_studio(&rx) } else { None };
    let nodes = rep.as_ref().and_then(|v| v["nodes"].as_u64()).unwrap_or(0);
    step("開啟專案 A，/studio 白板畫出卡片", r.is_ok() && nodes > 0,
         json!({ "error": r.err(), "nodes": nodes, "port": current_port(&app), "pid": pid_a }));
    let title = main_window(&app).and_then(|w| w.title().ok()).unwrap_or_default();
    step("視窗標題有專案名", title.contains(&project_name(&resolve_project(&a).unwrap_or(a.clone()))), json!({ "title": title }));

    // 2. 開 B（切換專案）
    let r = open_project(&app, &b);
    let pid_b = current_pid(&app);
    let rep = if r.is_ok() { wait_studio(&rx) } else { None };
    let nodes = rep.as_ref().and_then(|v| v["nodes"].as_u64()).unwrap_or(0);
    step("切換到專案 B，白板畫出卡片", r.is_ok() && nodes > 0, json!({ "error": r.err(), "nodes": nodes, "pid": pid_b }));
    step("A 的 serve.py 已結束", pid_a.map(|p| !pid_alive(p)).unwrap_or(false), json!({ "pid": pid_a }));

    // 3. 從「最近開啟」選單切回 A（最近清單第 0 筆是 B、第 1 筆是 A）
    let recent = load_recent(&app);
    let a_real = resolve_project(&a).map(|p| p.to_string_lossy().to_string()).unwrap_or_default();
    step("最近開啟清單有 A、B", recent.len() >= 2 && recent[1] == a_real, json!({ "recent": recent }));
    handle_menu(&app, "recent_1");
    let rep = wait_studio(&rx);
    let nodes = rep.as_ref().and_then(|v| v["nodes"].as_u64()).unwrap_or(0);
    let cur = app.state::<AppState>().project.lock().unwrap().clone();
    step("從最近開啟選單切回 A", nodes > 0 && cur.as_ref().map(|p| p.to_string_lossy() == a_real).unwrap_or(false),
         json!({ "nodes": nodes, "current": cur }));
    step("B 的 serve.py 已結束", pid_b.map(|p| !pid_alive(p)).unwrap_or(false), json!({ "pid": pid_b }));
    step("A 再開用同一個埠（編輯器存在瀏覽器的資料留得住）", port_a.is_some() && port_a == current_port(&app),
         json!({ "first": port_a, "again": current_port(&app) }));

    // 4. 檢視切換：預覽播放、白板的網址回 200
    let port = current_port(&app).unwrap_or(0);
    for (name, route) in [("預覽播放頁回 200", "/"), ("白板頁回 200", "/preview/local?view=board"), ("預覽外框的白板回 200", "/?view=board")] {
        let code = ureq::get(&format!("http://127.0.0.1:{port}{route}")).timeout(Duration::from_secs(10)).call()
            .map(|r| r.status()).unwrap_or(0);
        step(name, code == 200, json!({ "status": code }));
    }

    // 5. 匯出 zip 再匯入：匯入後自動打開新專案
    let zip = std::env::temp_dir().join(format!("larch-studio-selftest-{}.zip", std::process::id()));
    let ex = helper(&["export-zip", &a_real, &zip.to_string_lossy()]);
    let im = import_zip(&app, &zip);
    let _ = std::fs::remove_file(&zip);
    let rep = if im.is_ok() { wait_studio(&rx) } else { None };
    let nodes = rep.as_ref().and_then(|v| v["nodes"].as_u64()).unwrap_or(0);
    let cur = app.state::<AppState>().project.lock().unwrap().clone();
    let root = dunce::canonicalize(projects_root()).unwrap_or_else(|_| projects_root());
    let under_root = cur.as_ref().map(|p| p.starts_with(&root)).unwrap_or(false);
    step("匯出 zip 再匯入，打開匯入的專案", ex.is_ok() && nodes > 0 && under_root,
         json!({ "export": ex.err(), "import": im.err(), "nodes": nodes, "current": cur }));

    // 6. 回饋截圖：在匯入的那份（暫存資料夾）切到預覽、按回饋送出，讀回存下的 PNG 驗內容
    let fb_dir = cur.as_ref().and_then(|p| p.parent()).map(|d| d.join("feedback"));
    let before: Vec<PathBuf> = fb_dir.as_ref().map(|d| list_png(d)).unwrap_or_default();
    while rx.try_recv().is_ok() {}
    handle_menu(&app, "view_play");
    let booted = wait_kind(&rx, "boot", |d| d["url"].as_str().map(|u| u.trim_end_matches('/').ends_with(&format!(":{}", current_port(&app).unwrap_or(0)))).unwrap_or(false), 60);
    let scenario = std::env::var("LSL_SELFTEST_SCENARIO").ok().and_then(|p| std::fs::read_to_string(p).ok()).unwrap_or_default();
    let driver = SELFTEST_CAPTURE.replace("/*SCENARIO*/", &format!("await (async () => {{ {scenario}\n }})();"));
    if booted.is_some() {
        if let Some(w) = main_window(&app) { let _ = w.eval(&driver); }
    }
    let rep = wait_kind(&rx, "capture", |_| true, 180);
    let shot = fb_dir.as_ref().and_then(|d| list_png(d).into_iter().find(|p| !before.contains(p)));
    let check = shot.as_ref().map(|p| png_check(p));
    let (w, h, colors, bar_white, dlg_white) = check.clone().flatten().unwrap_or((0, 0, 0, 1.0, 1.0));
    if let (Some(p), Ok(out)) = (&shot, std::env::var("LSL_SELFTEST_SHOT_OUT")) {
        let _ = std::fs::create_dir_all(&out);
        let _ = std::fs::copy(p, Path::new(&out).join(p.file_name().unwrap_or_default()));
    }
    let status = rep.as_ref().and_then(|v| v["status"].as_str()).unwrap_or("").to_string();
    step("回饋截圖：送出後存下 PNG，不是一片空白，沒截到浮動列與回饋視窗",
         rep.as_ref().map(|v| v["ok"] == true).unwrap_or(false) && status == "已附截圖" && w >= 600 && h >= 400 && colors >= 8
             && bar_white < 0.5 && dlg_white < 0.8,
         json!({ "report": rep, "png": shot, "width": w, "height": h, "colors": colors, "barWhite": bar_white, "dialogWhite": dlg_white }));

    let last_pid = current_pid(&app);
    println!("{}", json!({ "selftest": if ok { "pass" } else { "fail" }, "lastServePid": last_pid }));
    stop_serve(&app);
    if let Ok(d) = std::env::var("LSL_CONFIG_DIR") {
        let _ = std::fs::remove_dir_all(d);
    }
    app.exit(if ok { 0 } else { 1 });
}

/// 等某一種頁面回報（studio、boot、capture），其他種類略過；逾時回 None
fn wait_kind(rx: &mpsc::Receiver<Value>, kind: &str, ok: impl Fn(&Value) -> bool, secs: u64) -> Option<Value> {
    let deadline = Instant::now() + Duration::from_secs(secs);
    while let Some(left) = deadline.checked_duration_since(Instant::now()) {
        match rx.recv_timeout(left) {
            Ok(v) if v["kind"] == kind && ok(&v["data"]) => return Some(v["data"].clone()),
            Ok(_) => continue,
            Err(_) => return None,
        }
    }
    None
}

fn list_png(dir: &Path) -> Vec<PathBuf> {
    std::fs::read_dir(dir).map(|it| it.flatten().map(|e| e.path()).filter(|p| p.extension().map(|x| x == "png").unwrap_or(false)).collect()).unwrap_or_default()
}

/// 讀 PNG：回傳寬、高、抽樣格點裡有幾種不同顏色（一片空白或全黑只會有一兩種），
/// 以及浮動列位置（上方中央）、回饋視窗位置（正中央）近白色的比例：截圖時兩者都該藏起來
#[cfg(target_os = "linux")]
fn png_check(p: &Path) -> Option<(i32, i32, usize, f64, f64)> {
    let mut f = std::fs::File::open(p).ok()?;
    let mut img = cairo::ImageSurface::create_from_png(&mut f).ok()?;
    let (w, h, stride) = (img.width(), img.height(), img.stride());
    let data = img.data().ok()?;
    let mut seen = std::collections::HashSet::new();
    for gy in 0..40 {
        for gx in 0..60 {
            let (x, y) = (gx * w / 60, gy * h / 40);
            let i = (y * stride + x * 4) as usize;
            if i + 3 < data.len() { seen.insert([data[i] >> 3, data[i + 1] >> 3, data[i + 2] >> 3]); }
        }
    }
    let white = |x0: i32, x1: i32, y0: i32, y1: i32| {
        let (mut n, mut wn) = (0usize, 0usize);
        for y in (y0..y1).step_by(4) {
            for x in (x0..x1).step_by(4) {
                let i = (y * stride + x * 4) as usize;
                if i + 3 >= data.len() { continue; }
                n += 1;
                if data[i] > 235 && data[i + 1] > 235 && data[i + 2] > 235 { wn += 1; }
            }
        }
        if n == 0 { 0.0 } else { wn as f64 / n as f64 }
    };
    let bar = white(w * 3 / 10, w * 7 / 10, 22, 54.min(h));
    let dlg = white(w * 7 / 20, w * 13 / 20, h / 5, h * 4 / 5);
    Some((w, h, seen.len(), bar, dlg))
}
#[cfg(not(target_os = "linux"))]
fn png_check(p: &Path) -> Option<(i32, i32, usize, f64, f64)> {
    let f = std::fs::File::open(p).ok()?;
    let mut dec = png::Decoder::new(std::io::BufReader::new(f));
    dec.set_transformations(png::Transformations::normalize_to_color8() | png::Transformations::ALPHA);
    let mut reader = dec.read_info().ok()?;
    let mut buf = vec![0u8; reader.output_buffer_size()?];
    let info = reader.next_frame(&mut buf).ok()?;
    let (w, h) = (info.width as i32, info.height as i32);
    let bpp = (info.line_size / info.width as usize) as i32;
    let stride = info.line_size as i32;
    let data = &buf[..info.buffer_size()];
    png_stats(data, w, h, stride, bpp)
}

/// 抽樣格點的顏色種類、浮動列與回饋視窗位置的近白比例（data 每個像素前三個位元組是顏色，順序不影響判斷）
#[cfg(not(target_os = "linux"))]
fn png_stats(data: &[u8], w: i32, h: i32, stride: i32, bpp: i32) -> Option<(i32, i32, usize, f64, f64)> {
    if bpp < 3 || w <= 0 || h <= 0 {
        return None;
    }
    let mut seen = std::collections::HashSet::new();
    for gy in 0..40 {
        for gx in 0..60 {
            let (x, y) = (gx * w / 60, gy * h / 40);
            let i = (y * stride + x * bpp) as usize;
            if i + 2 < data.len() { seen.insert([data[i] >> 3, data[i + 1] >> 3, data[i + 2] >> 3]); }
        }
    }
    let white = |x0: i32, x1: i32, y0: i32, y1: i32| {
        let (mut n, mut wn) = (0usize, 0usize);
        for y in (y0..y1).step_by(4) {
            for x in (x0..x1).step_by(4) {
                let i = (y * stride + x * bpp) as usize;
                if i + 2 >= data.len() { continue; }
                n += 1;
                if data[i] > 235 && data[i + 1] > 235 && data[i + 2] > 235 { wn += 1; }
            }
        }
        if n == 0 { 0.0 } else { wn as f64 / n as f64 }
    };
    let bar = white(w * 3 / 10, w * 7 / 10, 22, 54.min(h));
    let dlg = white(w * 7 / 20, w * 13 / 20, h / 5, h * 4 / 5);
    Some((w, h, seen.len(), bar, dlg))
}

// ---------- 進入點 ----------

pub fn run() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let selftest_args = match args.iter().position(|a| a == "--selftest") {
        Some(i) if args.len() >= i + 3 => Some((PathBuf::from(&args[i + 1]), PathBuf::from(&args[i + 2]))),
        _ => None,
    };
    if selftest_args.is_some() {
        // 自我測試開的專案、匯入的 zip 都放暫存目錄，不進使用者的最近清單與 ~/LarchProjects
        let tmp = std::env::temp_dir().join(format!("larch-studio-selftest-cfg-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&tmp);
        std::env::set_var("LSL_CONFIG_DIR", &tmp);
        if std::env::var_os("LARCH_PROJECTS_DIR").is_none() {
            std::env::set_var("LARCH_PROJECTS_DIR", tmp.join("projects"));
        }
    }
    let open_arg = if selftest_args.is_none() { args.iter().find(|a| !a.starts_with("--")).cloned() } else { None };

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(AppState::default())
        .invoke_handler(tauri::generate_handler![
            env_info, open_path, pick_open, new_project, download_project, import_zip_path,
            import_zip_bytes, remove_recent, run_sync_cmd, menu_action, page_report, capture_view, cancel_sync
        ])
        .on_window_event(|window, event| match event {
            tauri::WindowEvent::DragDrop(tauri::DragDropEvent::Drop { paths, position }) if window.label() == "main" => {
                // GTK 給的是視窗內的邏輯座標，跟網頁的 CSS 像素一樣（頁面沒有縮放時）；
                // Windows 給的是實體像素，125%、150% 縮放的螢幕要除回 CSS 像素，否則圖會掉到錯的位置
                #[cfg(windows)]
                let (x, y) = {
                    let l = position.to_logical::<f64>(window.scale_factor().unwrap_or(1.0));
                    (l.x, l.y)
                };
                #[cfg(not(windows))]
                let (x, y) = (position.x, position.y);
                on_file_drop(window.app_handle(), paths, x, y);
            }
            // 同步進度視窗被關掉：同步一起取消，不在背景偷偷跑
            tauri::WindowEvent::Destroyed if window.label() == "sync" => stop_sync(window.app_handle()),
            _ => {}
        })
        .setup(move |app| {
            init_bundle(app);
            let handle = app.handle().clone();
            let geo = initial_geometry(app);
            let (size, min) = geo.map(|g| (g.0, g.1)).unwrap_or((DEFAULT_SIZE, MIN_SIZE));
            let mut builder = with_test_args(WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into())))
                .title(APP_TITLE)
                .inner_size(size.0, size.1)
                .min_inner_size(min.0, min.1);
            builder = match geo {
                Some((_, _, (x, y))) => builder.position(x, y),
                None => builder.center(),
            };
            builder
                // 拖檔進視窗由外殼接（on_file_drop）：WebKitGTK 2.52 把外部拖進來的檔案交給網頁時 files 是空的
                // （Xvfb＋Nautilus 實測，types 只有 text/uri-list），網頁自己收不到。
                .initialization_script(INJECT)
                .initialization_script_for_all_frames(FRAME_KEYS)
                .on_page_load(|_w, p| eprintln!("[load] {:?} {}", p.event(), p.url()))
                .build()?;
            if let Some((a, b)) = selftest_args.clone() {
                std::thread::spawn(move || selftest(handle, a, b));
            } else if let Some(p) = open_arg.clone() {
                std::thread::spawn(move || open_or_report(&handle, Path::new(&p)));
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("啟動桌面程式失敗");

    app.run(|app, event| {
        if let RunEvent::Exit = event {
            stop_serve(app);
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn base64_matches_reference() {
        assert_eq!(base64(b""), "");
        assert_eq!(base64(b"f"), "Zg==");
        assert_eq!(base64(b"fo"), "Zm8=");
        assert_eq!(base64(b"foo"), "Zm9v");
        assert_eq!(base64(b"foobar"), "Zm9vYmFy");
        assert_eq!(base64(&[0xff, 0xfe, 0x00]), "//4A");
    }

    #[test]
    fn window_fits_small_and_large_screens() {
        // 1280×800、扣掉 GNOME 頂端列約 32
        let ((w, h), (mw, mh)) = window_size_for(1280.0, 768.0);
        assert!(w <= 1280.0 - 2.0 * SCREEN_MARGIN && h <= 768.0 - 2.0 * SCREEN_MARGIN, "{w}x{h}");
        assert!(mw <= w && mh <= h);
        // 1920×1080 維持預設
        assert_eq!(window_size_for(1920.0, 1040.0).0, DEFAULT_SIZE);
        // 比最小大小還小的螢幕：最小大小跟著縮
        let ((w, h), (mw, mh)) = window_size_for(800.0, 600.0);
        assert!(w <= 800.0 && h <= 600.0 && mw <= w && mh <= h);
    }

    #[test]
    fn port_from_serve_line() {
        assert_eq!(parse_port("預覽：http://127.0.0.1:43127/　回饋：/x/feedback"), Some(43127));
        assert_eq!(parse_port("8790 已被佔用，改用 8791"), None);
    }

    #[test]
    fn stable_port_is_stable_and_in_range() {
        let a = stable_port(Path::new("/x/a/project.json"));
        assert_eq!(a, stable_port(Path::new("/x/a/project.json")));
        assert!((20000..29000).contains(&a));
        assert_ne!(a, stable_port(Path::new("/x/b/project.json")));
    }

    #[test]
    fn percent_decoding() {
        assert_eq!(percent_decode("%E9%A6%99.zip"), "香.zip");
        assert_eq!(percent_decode("a%2"), "a%2");
    }
}
