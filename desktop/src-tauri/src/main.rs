// 發行版不要多開一個終端機視窗（Windows）
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    larch_studio_local_lib::run()
}
