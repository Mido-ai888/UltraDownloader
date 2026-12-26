import os, tempfile
from pathlib import Path
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
os.environ['ULTRA_DATA'] = tempfile.mkdtemp(prefix='ultra-gb2-')
from engine import command, is_playlist_url, playlist_counter, download_variants, site_args, DATA

opts = dict(dir=tempfile.mkdtemp(), group=0, rate=0, fmt='MP4', height=0, subs=False, thumb=False, all=False, items='', clip='', cookies='')
yt = 'https://www.youtube.com/watch?v=abcdefghijk'

# MP4: best real quality, MP4/H.264 only as tie-breaker
c = command(yt, opts)
sel = c[c.index('-f') + 1]
assert sel == 'bv*+ba/b/bv', sel
assert c[c.index('-S') + 1] == 'res,fps,hdr,br,ext:mp4:m4a,vcodec:h264,acodec:aac'
assert c[c.index('--merge-output-format') + 1] == 'mp4'
c = command(yt, dict(opts, height=1440))
sel = c[c.index('-f') + 1]
assert sel == 'bv*[height<=1440]+ba/b[height<=1440]/bv[height<=1440]/bv*+ba/b/bv', sel
assert c[c.index('-S') + 1].startswith('height~1440,fps,hdr,br')
# TikTok keeps combined stream first (speaker audio)
c = command('https://www.tiktok.com/@a/video/123', opts)
assert c[c.index('-f') + 1].startswith('b[ext=mp4][vcodec^=avc1][acodec^=mp4a]')

# Playlist detection
assert is_playlist_url('https://www.youtube.com/playlist?list=PLabc')
assert is_playlist_url('https://www.youtube.com/@mkbhd/videos')
assert not is_playlist_url('https://www.youtube.com/watch?v=abcdefghijk&list=PLabc')
assert not is_playlist_url('https://youtu.be/abcdefghijk?list=PLabc')
assert not is_playlist_url(yt)

# Playlist archive + folder + numbering
pl = 'https://www.youtube.com/playlist?list=PLabc'
c = command(pl, dict(opts, all=True))
out = c[c.index('-o') + 1]
assert '%(playlist_title|playlist|Playlist).60s/%(playlist_index)03d - %(title).70s' in out, out
arch = Path(c[c.index('--download-archive') + 1])
assert arch.parent == DATA / 'archives' and arch.parent.is_dir()
assert '--yes-playlist' in c
assert '--download-archive' not in command(yt, opts)
assert '%(playlist_index)' not in command(yt, opts)[command(yt, opts).index('-o') + 1]
c = command(pl, dict(opts, all=True, group=2))
assert c[c.index('-o') + 1].startswith('%(channel,uploader|Other).40s/%(playlist_title')
assert playlist_counter('[download] Downloading item 14 of 120') == (14, 120)
assert playlist_counter('[download] Destination: x') is None

# Universal fallback
assert download_variants('https://example.org/v') == [0, 3, 4]
assert download_variants('https://example.org/v', 'firefox') == [0, 3]
assert site_args('https://example.org/v', 0) == []
assert site_args(yt, 0) == []
assert site_args('https://example.org/v', 3) == ['--impersonate', 'chrome']
assert any(a.startswith('User-Agent:') for a in site_args('https://example.org/v', 4))
assert not any(a.startswith('User-Agent:') for a in site_args('https://example.org/v', 4, 'chrome'))
print('Engine GB2 checks passed')

exec(Path('main.py').read_text(encoding='utf8').split("if '--smoke'")[0])
from PySide6.QtTest import QTest
win.timer.stop()

def texts(ws): return [w.text().strip() for w in ws]
queue, hist = win.views[0][0], win.views[1][0]
assert 'pause' in queue.actions and 'pause' not in hist.actions, (queue.actions, hist.actions)
assert not any('إيقاف مؤقت' == x or x == 'Pause' for x in texts(hist.controls))
for tb in (queue, hist):
    labels = texts(tb.controls) + texts(tb.bulkControls)
    assert sum(1 for x in labels if x in ('حذف', 'Delete')) == 1, labels
    assert not any(x in ('حذف المحدد', 'Delete selected') for x in labels), labels
    assert any(x in ('تنظيف المكتمل والفاشل', 'Clear done and failed', 'تنظيف السجل', 'Clear history') for x in labels)
buttons = [w.text().strip() for w in win.findChildren(QPushButton)]
assert not any(x in ('تحميل بأعلى جودة', 'Best quality') for x in buttons), buttons
assert any(x in ('تحميل / إضافة إلى القائمة', 'Download / add to queue') for x in buttons)
assert win.addButton.objectName() == 'primary'
assert sum(1 for x in buttons if x in ('تحديث / إصلاح المحرك', 'Update / repair engine')) == 1
assert not any(x in ('إصلاح المحرك', 'Repair engine', 'تحديث محرك yt-dlp', 'Update yt-dlp') for x in buttons)
assert not hasattr(win.insecure, 'setChecked') and win.insecure.isChecked() is False
assert any('Drive' in x for x in buttons + [w.text() for w in win.findChildren(QCheckBox)] + [w.text() for w in win.findChildren(QAbstractButton)])
assert hasattr(win, 'drive') and hasattr(win, 'bot') and hasattr(win, 'openFolderButton')

# Add playlist URL -> playlist job, URL box cleared, duplicate active refused
win.urls.setPlainText(pl)
win.add()
assert len(win.jobs) == 1 and next(iter(win.jobs.values()))['opts']['all'] is True
assert win.urls.toPlainText() == ''
win.urls.setPlainText(pl)
win.add()
assert len(win.jobs) == 1
win.urls.setPlainText(yt + '&list=PLabc')
win.add()
j = [x for x in win.jobs.values() if 'watch' in x['url']][0]
assert j['opts']['all'] is False

# Ctrl+Enter adds
win.urls.setPlainText('https://example.org/ctrl-enter')
win.urls.setFocus()
QTest.keyClick(win.urls, Qt.Key_Return, Qt.ControlModifier)
assert any(x['url'] == 'https://example.org/ctrl-enter' for x in win.jobs.values())
assert win.urls.toPlainText() == ''

# Delete button deletes several selected rows; history controls enable state
win.page(2)
ids = sorted(win.jobs)
for i in ids: win.jobs[i]['state'] = 3
win.refresh()
hist.selectAll()
delete_btn = hist.controls[hist.actions.index('delete')]
assert delete_btn.isEnabled()
delete_btn.click()
assert not win.jobs, win.jobs

for n, st in enumerate([3, 4, 2], 1):
    win.jobs[n] = dict(url=f'https://example.org/{n}', opts=dict(opts), title=f'v{n}', state=st, at=time.time(), detail='', file='', files=[], remote=False, tries=0, error='', partial='', silent=False, size=0, speed='', eta='')
win.page(2)
win.refresh()
hist.selectAll()
hd = hist.controls[hist.actions.index('delete')]
assert hd.isEnabled()
hr = hist.controls[hist.actions.index('resume')]
hd.click()
assert not win.jobs
print('UI GB2 checks passed')
win.quitApp()
