"""介面共用檔：desktop/ui 裡的樣式與圖示是 shell/ 那份的複本（桌面程式的內建頁面讀不到 serve.py 的 /shell/），兩份要一樣。"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class UiAssets(unittest.TestCase):
    def test_desktop_copies_match_shell(self):
        for name in ('larch-ui.css', 'icons.js'):
            self.assertEqual(read('shell', name), read('desktop', 'ui', name), f'desktop/ui/{name} 跟 shell/{name} 不一樣，改完要複製過去')

    def test_icons_used_in_pages_exist(self):
        icons = set(re.findall(r'^"([a-z0-9-]+)":', read('shell', 'icons.js'), re.M))
        pages = [('shell', 'index.html'), ('shell', 'tools.html'), ('shell', 'library.html'),
                 ('desktop', 'ui', 'index.html'), ('desktop', 'ui', 'sync.html')]
        for parts in pages:
            text = read(*parts)
            used = set(re.findall(r'data-icon="([a-z0-9-]+)"', text)) | set(re.findall(r"icon\('([a-z0-9-]+)'", text))
            missing = used - icons
            self.assertFalse(missing, f'{"/".join(parts)} 用到 icons.js 沒有的圖示：{missing}')

    def test_inject_icons_are_complete(self):
        text = read('desktop', 'src-tauri', 'src', 'inject.js')
        table = re.search(r'const P = (\{.*?\});', text).group(1)
        have = set(re.findall(r'"([a-z0-9-]+)":', table))
        used = set(re.findall(r"ico\('([a-z0-9-]+)'", text)) | set(re.findall(r"item\('([a-z0-9-]+)'", text))
        self.assertFalse(used - have, f'inject.js 用到沒內建的圖示：{used - have}')

    def test_no_emoji_in_pages(self):
        emoji = re.compile('[\U0001F300-\U0001FAFF☀-➿⬆⬇⬅➡]')
        for parts in [('shell', 'index.html'), ('shell', 'panel.js'), ('shell', 'tools.html'), ('shell', 'tools.js'),
                      ('shell', 'library.html'), ('desktop', 'ui', 'index.html'), ('desktop', 'ui', 'sync.html'),
                      ('desktop', 'src-tauri', 'src', 'inject.js'), ('shell', 'studio-tools.js')]:
            self.assertIsNone(emoji.search(read(*parts)), f'{"/".join(parts)} 有 emoji')


if __name__ == '__main__':
    unittest.main()
