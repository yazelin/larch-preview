//! 本機版 Larch Studio 的桌面外殼。
//!
//! 外殼本身很薄：在背景跑 larch-preview 的 serve.py（只綁 127.0.0.1、埠由系統挑），主視窗載入它的 /studio。
//! 官方前端不打包進來，用 larch-preview 資料夾裡 sync.py 抓的那份（預設 ~/larch-preview，可用 LARCH_PREVIEW_DIR 換）。
//! 專案檔操作（新建、下載、zip）交給 desktop/helper.py，這裡只管視窗、選單、子行程。

use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{mpsc, Mutex};
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use tauri::menu::{Menu, MenuBuilder, MenuItemBuilder, SubmenuBuilder};
use tauri::{AppHandle, Emitter, Manager, RunEvent, Url, WebviewUrl, WebviewWindowBuilder, Wry};
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};
use tauri_plugin_opener::OpenerExt;

const INJECT: &str = include_str!("inject.js");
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
    /// 自我測試時，頁面回報的 studio 載入結果送到這裡
    selftest: Mutex<Option<mpsc::Sender<Value>>>,
}

// ---------- 路徑與設定 ----------

fn home() -> PathBuf {
    dirs::home_dir().unwrap_or_else(|| PathBuf::from("."))
}

fn repo_dir() -> PathBuf {
    std::env::var_os("LARCH_PREVIEW_DIR").map(PathBuf::from).unwrap_or_else(|| home().join("larch-preview"))
}

fn projects_root() -> PathBuf {
    std::env::var_os("LARCH_PROJECTS_DIR").map(PathBuf::from).unwrap_or_else(|| home().join("LarchProjects"))
}

fn python() -> String {
    std::env::var("LARCH_PYTHON").unwrap_or_else(|_| "python3".into())
}

/// 執行系統的 python3。AppImage 的啟動程式會設 PYTHONHOME、PYTHONPATH、LD_LIBRARY_PATH 指到映像檔裡面，
/// 系統的 python3 吃到就起不來（2026-12-04 實測），一律拿掉。
fn py_command() -> Command {
    let mut c = Command::new(python());
    for k in ["PYTHONHOME", "PYTHONPATH", "LD_LIBRARY_PATH", "PYTHONNOUSERSITE"] {
        c.env_remove(k);
    }
    c
}

fn vendor_ok() -> bool {
    repo_dir().join("vendor/larch/index.html").is_file()
}

fn key_ok() -> bool {
    std::env::var("LARCH_API_KEY").map(|k| !k.trim().is_empty()).unwrap_or(false)
        || home().join(".config/larch/key").is_file()
}

fn recent_file(app: &AppHandle) -> PathBuf {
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
    std::fs::canonicalize(&p).map_err(|e| e.to_string())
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
            repo_dir().join("vendor/larch").display()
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

fn error_box(app: &AppHandle, title: &str, msg: &str) {
    app.dialog().message(msg).title(title).kind(MessageDialogKind::Error).blocking_show();
}

fn info_box(app: &AppHandle, title: &str, msg: &str) {
    app.dialog().message(msg).title(title).kind(MessageDialogKind::Info).blocking_show();
}

fn open_or_report(app: &AppHandle, path: &Path) {
    if let Err(e) = open_project(app, path) {
        error_box(app, "打不開專案", &e);
    }
}

// ---------- 選單 ----------

fn build_menu(app: &AppHandle) -> tauri::Result<Menu<Wry>> {
    let mut recent = SubmenuBuilder::new(app, "最近開啟");
    let list = load_recent(app);
    if list.is_empty() {
        recent = recent.item(&MenuItemBuilder::with_id("recent_none", "（還沒有）").enabled(false).build(app)?);
    }
    for (i, p) in list.iter().enumerate() {
        let path = Path::new(p);
        let label = format!("{}　{}", project_name(path), path.parent().map(|d| d.display().to_string()).unwrap_or_default());
        recent = recent.item(&MenuItemBuilder::with_id(format!("recent_{i}"), label).enabled(path.is_file()).build(app)?);
    }
    let recent = recent.build()?;
    let has = app.state::<AppState>().project.lock().unwrap().is_some();

    let file = SubmenuBuilder::new(app, "檔案")
        .item(&MenuItemBuilder::with_id("launcher", "專案清單").accelerator("CmdOrCtrl+Shift+O").build(app)?)
        .item(&MenuItemBuilder::with_id("open_file", "開啟專案 JSON…").accelerator("CmdOrCtrl+O").build(app)?)
        .item(&MenuItemBuilder::with_id("open_folder", "開啟專案資料夾…").build(app)?)
        .item(&recent)
        .separator()
        .item(&MenuItemBuilder::with_id("new_project", "新建專案…").build(app)?)
        .item(&MenuItemBuilder::with_id("download", "從 Larch 下載專案…").build(app)?)
        .item(&MenuItemBuilder::with_id("import_zip", "匯入 zip…").build(app)?)
        .item(&MenuItemBuilder::with_id("export_zip", "匯出 zip…").enabled(has).build(app)?)
        .item(&MenuItemBuilder::with_id("reveal", "在檔案管理員顯示").enabled(has).build(app)?)
        .separator()
        .item(&MenuItemBuilder::with_id("quit", "結束").accelerator("CmdOrCtrl+Q").build(app)?)
        .build()?;
    let view = SubmenuBuilder::new(app, "檢視")
        .item(&MenuItemBuilder::with_id("view_studio", "Studio 編輯器").accelerator("CmdOrCtrl+1").enabled(has).build(app)?)
        .item(&MenuItemBuilder::with_id("view_play", "預覽播放").accelerator("CmdOrCtrl+2").enabled(has).build(app)?)
        .item(&MenuItemBuilder::with_id("view_board", "白板（唯讀）").accelerator("CmdOrCtrl+3").enabled(has).build(app)?)
        .separator()
        .item(&MenuItemBuilder::with_id("reload", "重新整理").accelerator("CmdOrCtrl+R").build(app)?)
        .item(&MenuItemBuilder::with_id("devtools", "開發者工具").accelerator("F12").build(app)?)
        .build()?;
    let sync = SubmenuBuilder::new(app, "同步")
        .item(&MenuItemBuilder::with_id("sync_vendor", "更新官方前端").build(app)?)
        .separator()
        .item(&MenuItemBuilder::with_id("push_larch", "推回 Larch…").enabled(has).build(app)?)
        .item(&MenuItemBuilder::with_id("push_github", "推素材到 GitHub…").enabled(has).build(app)?)
        .build()?;
    MenuBuilder::new(app).items(&[&file, &view, &sync]).build()
}

fn rebuild_menu(app: &AppHandle) {
    let app2 = app.clone();
    let _ = app.run_on_main_thread(move || {
        if let Ok(menu) = build_menu(&app2) {
            let _ = app2.set_menu(menu);
        }
    });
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
            let _ = navigate(app, "/preview/local?view=board");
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
            let _ = WebviewWindowBuilder::new(&app2, "sync", WebviewUrl::App("sync.html".into()))
                .title("更新官方前端")
                .inner_size(720.0, 460.0)
                .build();
        }
    });
    let app = app.clone();
    std::thread::spawn(move || {
        // 等同步視窗的頁面掛好事件監聽
        std::thread::sleep(Duration::from_millis(800));
        let code = run_sync(&app);
        app.state::<AppState>().syncing.store(false, Ordering::SeqCst);
        let _ = app.emit_to("sync", "sync-done", json!({ "code": code, "vendorOk": vendor_ok() }));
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
    child.wait().ok().and_then(|s| s.code()).unwrap_or(-1)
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
        "vendorOk": vendor_ok(), "projectsRoot": projects_root(), "keyOk": key_ok(),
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
    handle_menu(&app, &id);
}

/// 注入到 serve.py 頁面的程式回報狀態（studio 卡片畫好了、存檔撞到 409）
#[tauri::command]
async fn page_report(app: AppHandle, kind: String, data: Value) {
    eprintln!("[page] {kind} {data}");
    if kind == "studio" {
        if let Some(tx) = app.state::<AppState>().selftest.lock().unwrap().as_ref() {
            let _ = tx.send(data);
        }
    }
}

// ---------- 自我測試 ----------

fn pid_alive(pid: u32) -> bool {
    Path::new(&format!("/proc/{pid}")).exists()
        && std::fs::read_to_string(format!("/proc/{pid}/stat")).map(|s| !s.contains(") Z ")).unwrap_or(false)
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
    let wait_studio = |rx: &mpsc::Receiver<Value>| rx.recv_timeout(Duration::from_secs(120)).ok();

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
    for (name, route) in [("預覽播放頁回 200", "/"), ("白板頁回 200", "/preview/local?view=board")] {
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
    let under_root = cur.as_ref().map(|p| p.starts_with(projects_root())).unwrap_or(false);
    step("匯出 zip 再匯入，打開匯入的專案", ex.is_ok() && nodes > 0 && under_root,
         json!({ "export": ex.err(), "import": im.err(), "nodes": nodes, "current": cur }));

    let last_pid = current_pid(&app);
    println!("{}", json!({ "selftest": if ok { "pass" } else { "fail" }, "lastServePid": last_pid }));
    stop_serve(&app);
    app.exit(if ok { 0 } else { 1 });
}

// ---------- 進入點 ----------

pub fn run() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let selftest_args = match args.iter().position(|a| a == "--selftest") {
        Some(i) if args.len() >= i + 3 => Some((PathBuf::from(&args[i + 1]), PathBuf::from(&args[i + 2]))),
        _ => None,
    };
    let open_arg = if selftest_args.is_none() { args.iter().find(|a| !a.starts_with("--")).cloned() } else { None };

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(AppState::default())
        .invoke_handler(tauri::generate_handler![
            env_info, open_path, pick_open, new_project, download_project, import_zip_path,
            import_zip_bytes, remove_recent, run_sync_cmd, menu_action, page_report
        ])
        .setup(move |app| {
            let handle = app.handle().clone();
            WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title(APP_TITLE)
                .inner_size(1440.0, 920.0)
                .min_inner_size(900.0, 600.0)
                // 拖放交給網頁：編輯器自己收圖片，zip 由注入的程式攔下來匯入
                .disable_drag_drop_handler()
                .initialization_script(INJECT)
                .on_page_load(|_w, p| eprintln!("[load] {:?} {}", p.event(), p.url()))
                .build()?;
            handle.set_menu(build_menu(&handle)?)?;
            handle.on_menu_event(|app, ev| {
                let id = ev.id().0.clone();
                let app = app.clone();
                std::thread::spawn(move || handle_menu(&app, &id));
            });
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
