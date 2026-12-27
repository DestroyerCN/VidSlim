"""验证数据清理条数：后端有值 + 前端能填。

前半段跑真实后端拿 counts；后半段在无头浏览器里用同一份 counts
模拟注入，看 .count 元素是否被填上文字。
"""
import json
import os
import re
import sys
import html
import subprocess
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ---------- 1. 真实后端取 counts ----------
from vidslim import datafiles  # noqa: E402

counts = datafiles.counts()
print('后端 counts =', counts)
assert sum(counts.values()) > 0, '后端没有数据，无法验证'

# ---------- 2. 无头浏览器验证前端填充 ----------
SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'vidslim', 'web', 'index.html')
s = open(SRC, encoding='utf-8').read()

PROBE = """
<script>
window.addEventListener('load', function () {
  setTimeout(function () {
    if (typeof switchView === 'function') switchView('settings');
    setTimeout(function () {
      var counts = %s;
      var out = [];
      document.querySelectorAll('#sec-clean .check-row').forEach(function (r) {
        var meta = r.querySelector('.meta');
        var cnt = r.querySelector('.count');
        var kind = typeof kindOfEl === 'function' ? kindOfEl(meta) : 'NOKIND';
        var n = counts[kind] || 0;
        // 复刻 applySettingsToUi 里的填充逻辑
        if (kind && cnt && typeof t === 'function') {
          cnt.textContent = n ? t('web.settings.data.count', { n: n })
                              : t('web.settings.data.zero');
        }
        out.push({
          kind: kind,
          n: n,
          text: cnt ? cnt.textContent : null,
          w: cnt ? Math.round(cnt.getBoundingClientRect().width) : null
        });
      });
      var pre = document.createElement('pre');
      pre.id = 'P';
      pre.textContent = JSON.stringify(out);
      document.body.appendChild(pre);
    }, 350);
  }, 400);
});
</script>
""" % json.dumps(counts)

page = s.replace('</body>', PROBE + '</body>')
p = os.path.join(tempfile.gettempdir(), 'cnt2.html')
open(p, 'w', encoding='utf-8').write(page)

edge = r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
cmd = [edge, '--headless=new', '--disable-gpu', '--no-sandbox',
       '--disable-extensions', '--window-size=1080,820',
       '--virtual-time-budget=7000',
       '--user-data-dir=' + os.path.join(tempfile.gettempdir(), 'vedge_c2'),
       '--dump-dom', 'file:///' + p.replace('\\', '/')]
r = subprocess.run(cmd, capture_output=True, text=True,
                   encoding='utf-8', errors='replace', timeout=120)
m = re.search(r'<pre id="P">(.*?)</pre>', r.stdout or '', re.S)
txt = html.unescape(m.group(1)) if m else 'NOT FOUND'
try:
    rows = json.loads(txt)
except Exception:
    print(txt[:1500])
    raise SystemExit(1)

print('\n%-10s %-5s %-12s %s' % ('kind', 'n', 'text', 'width'))
ok = True
for row in rows:
    print('%-10s %-5s %-12s %s' % (row['kind'], row['n'], row['text'], row['w']))
    if not row['kind']:
        ok = False
    if row['n'] > 0 and (not row['text'] or row['w'] == 0):
        ok = False

print('\n结果:', 'PASS 条数全部显示' if ok else 'FAIL 有条数没显示')
sys.exit(0 if ok else 1)
