"""本機 Studio 的設定檔：~/.config/larch-preview/studio.json（LARCH_PREVIEW_CONFIG 可指定別的路徑）。

{
  "image": {
    "provider": "dot11",                                  // dot11：送 .11 的 codex-image；off：關掉 AI 生圖
    "base": "https://ching-tech.ddns.net/codex-image",
    "key": "",                                            // 留空就讀環境變數 CODEX_IMAGE_KEY，再沒有就讀 ~/.bashrc 那行 export
    "quality": "high"
  },
  "github": {
    "repo": "帳號/repo",                                  // 素材推孤兒 tag 用的公開 repo
    "tagPrefix": "assets"                                 // tag 名＝<前綴>-<專案短碼>-<組號>；不可以 v＋數字開頭
  }
}

金鑰不進 repo：設定檔在家目錄，程式只讀不寫。沒有設定檔就全部用預設值（AI 生圖關閉）。
"""
import json
import os
import re

DEFAULTS = {
    'image': {'provider': 'off', 'base': 'https://ching-tech.ddns.net/codex-image', 'key': '', 'quality': 'high'},
    'github': {'repo': '', 'tagPrefix': 'assets'},
}


def path():
    return os.environ.get('LARCH_PREVIEW_CONFIG') or os.path.expanduser('~/.config/larch-preview/studio.json')


def load():
    """每次呼叫都重讀，改了設定檔不用重開伺服器。"""
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        with open(path(), encoding='utf-8') as f:
            user = json.load(f)
    except (OSError, ValueError):
        user = {}
    for section, values in (user or {}).items():
        if isinstance(values, dict) and isinstance(cfg.get(section), dict):
            cfg[section].update(values)
        else:
            cfg[section] = values
    return cfg


def image_key(cfg=None):
    cfg = cfg or load()
    key = (cfg.get('image') or {}).get('key') or os.environ.get('CODEX_IMAGE_KEY')
    if key:
        return key.strip()
    try:   # ~/.bashrc 的 export 對非互動腳本無效（伺服器從桌面程式啟動時讀不到），直接讀那一行
        with open(os.path.expanduser('~/.bashrc'), encoding='utf-8') as f:
            for line in f:
                m = re.match(r'\s*(?:export\s+)?CODEX_IMAGE_KEY=(["\']?)([^"\'\s]+)\1', line)
                if m:
                    return m.group(2)
    except OSError:
        pass
    return ''
