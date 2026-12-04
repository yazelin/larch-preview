// 列出外殼的指令，產生 allow-<指令> 權限。本機 serve.py 的頁面算「遠端」，
// Tauri 2 只讓遠端頁面呼叫 capability 明確開放的 app 指令（見 capabilities/local-server.json）。
const COMMANDS: &[&str] = &[
    "env_info", "open_path", "pick_open", "new_project", "download_project", "import_zip_path",
    "import_zip_bytes", "remove_recent", "run_sync_cmd", "menu_action", "page_report",
    "capture_view", "cancel_sync",
];

fn main() {
    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(tauri_build::AppManifest::new().commands(COMMANDS)),
    )
    .expect("tauri build 失敗");
}
