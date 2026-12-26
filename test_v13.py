import json
import os
import tempfile
import time
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['ULTRA_DATA'] = tempfile.mkdtemp(prefix='ultra-v13-')

from engine import (command, is_channel_url, job_file_missing, normalize_clip,
                    normalize_job, parse_timestamp, clip_from_fields, quality_sizes)
from extras import (clipboard_video_url, compress_video, export_backup, extract_audio,
                    import_backup, is_video_file, post_download_command)
from bridge import parse_launch_url, BridgeServer
import updater

assert updater.APP_VERSION == '1.3.0'
assert updater.APP_REPO == 'Mido-ai888/UltraDownloader'

# Clip parsing: MM:SS and HH:MM:SS
assert parse_timestamp('01:20') == '00:01:20'
assert parse_timestamp('00:03:45') == '00:03:45'
assert normalize_clip('01:20-03:45') == '00:01:20-00:03:45'
assert normalize_clip('00:00:10-00:01:30') == '00:00:10-00:01:30'
assert clip_from_fields('01:20', '03:45') == '00:01:20-00:03:45'
assert normalize_clip('03:45-01:20') == ''
job = normalize_job('{"url":"https://example.org","opts":{"clip":"01:20-03:45","subs":true}}')
assert job['opts']['clip'] == '00:01:20-00:03:45'
assert job['opts']['subsLang'] == 'both'

# Channel detection and command flags
assert is_channel_url('https://www.youtube.com/@mkbhd/videos')
assert is_channel_url('https://www.tiktok.com/@scout')
assert not is_channel_url('https://www.youtube.com/watch?v=abcdefghijk')
assert not is_channel_url('https://www.youtube.com/playlist?list=PLabc')

opts = dict(dir='/tmp/dl', group=0, rate=0, fmt='MP4', height=0, subs=True, thumb=True,
            all=False, items='', clip='01:20-03:45', cookies='chrome', subsLang='ar',
            cookiesFile='', channel=False, channelLimit=10, thumbOnly=False, embedSubs=True)
cmd = command('https://www.youtube.com/watch?v=abcdefghijk', opts)
assert '--download-sections' in cmd and '*00:01:20-00:03:45' in cmd
assert '--write-subs' in cmd and '--embed-subs' in cmd
assert cmd[cmd.index('--sub-langs') + 1] == 'ar.*'
assert '--cookies-from-browser' in cmd and 'chrome' in cmd
assert '--write-thumbnail' in cmd

opts_en = dict(opts, subsLang='en', cookies='', cookiesFile='')
# cookies file is used only when the file exists
cookie_file = Path(tempfile.mkdtemp()) / 'cookies.txt'
cookie_file.write_text('# Netscape HTTP Cookie File\n', encoding='utf8')
cmd = command('https://example.org/v', dict(opts_en, cookiesFile=str(cookie_file)))
assert '--cookies' in cmd and str(cookie_file) in cmd

ch = dict(opts, all=True, channel=True, channelLimit=10, clip='', cookies='')
cmd = command('https://www.youtube.com/@mkbhd/videos', ch)
assert '--playlist-end' in cmd and cmd[cmd.index('--playlist-end') + 1] == '10'
assert cmd[cmd.index('-o') + 1].startswith('%(channel,uploader|Channel)')
assert '--yes-playlist' in cmd

thumb = dict(opts, fmt='Thumb', thumbOnly=True, subs=False, clip='', cookies='')
cmd = command('https://www.youtube.com/watch?v=abcdefghijk', thumb)
assert '--skip-download' in cmd and '--write-thumbnail' in cmd

# Missing file badge helper
assert job_file_missing({'state': 3, 'file': '/definitely/missing-ultra.mp4'})
assert not job_file_missing({'state': 4, 'file': '/definitely/missing-ultra.mp4'})
with tempfile.TemporaryDirectory() as temp:
    present = Path(temp) / 'ok.mp4'
    present.write_bytes(b'video')
    assert not job_file_missing({'state': 3, 'file': str(present)})

# Size estimates from format list
sizes = quality_sizes({'formats': [
    {'height': 1080, 'filesize': 50_000_000},
    {'height': 720, 'filesize_approx': 20_000_000},
]})
assert '1080' in sizes and '720' in sizes

# Backup round-trip JSON and ZIP
with tempfile.TemporaryDirectory() as temp:
    settings = {'dark': '1', 'lang': 'ar'}
    jobs = {'1': {'url': 'https://example.org', 'title': 'Demo'}}
    json_path = Path(temp) / 'backup.json'
    zip_path = Path(temp) / 'backup.zip'
    export_backup(json_path, settings, jobs)
    export_backup(zip_path, settings, jobs)
    s1, j1 = import_backup(json_path)
    s2, j2 = import_backup(zip_path)
    assert s1['dark'] == '1' and j1['1']['title'] == 'Demo'
    assert s2['lang'] == 'ar' and j2['1']['url'] == 'https://example.org'

# Clipboard / launch URL helpers
assert clipboard_video_url('see https://youtu.be/abcdefghijk please') == 'https://youtu.be/abcdefghijk'
assert clipboard_video_url('not a link') == ''
assert parse_launch_url(['--url', 'https://example.org/v']) == 'https://example.org/v'
assert parse_launch_url(['ultra-downloader://add?url=https://example.org/v']) == 'https://example.org/v'

# Bridge accepts a URL on loopback
received = []
server = BridgeServer(received.append, port=17991)
assert server.start()
import urllib.request
req = urllib.request.Request('http://127.0.0.1:%d/add' % server.port,
                             data=json.dumps({'url': 'https://example.org/from-ext'}).encode(),
                             headers={'Content-Type': 'application/json'})
assert json.loads(urllib.request.urlopen(req, timeout=3).read())['ok'] is True
assert received == ['https://example.org/from-ext']
server.stop()

# Post-download commands stay Windows-only
if os.name != 'nt':
    assert post_download_command('shutdown') is None

# FFmpeg extract/compress when ffmpeg is available
import shutil, subprocess
ffmpeg = shutil.which('ffmpeg')
if ffmpeg:
    with tempfile.TemporaryDirectory() as temp:
        src = Path(temp) / 'clip.mp4'
        subprocess.run([ffmpeg, '-y', '-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=24',
                        '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', '-t', '1',
                        '-c:v', 'libx264', '-c:a', 'aac', str(src)],
                       check=True, capture_output=True)
        assert is_video_file(src)
        audio = extract_audio(src, Path(temp) / 'clip.mp3')
        assert Path(audio).is_file() and Path(audio).stat().st_size
        compact = compress_video(src, Path(temp) / 'clip-small.mp4', target_mb=8)
        assert Path(compact).is_file() and Path(compact).stat().st_size

print('Engine/extras v1.3 checks passed')

# UI checks
exec(Path('main.py').read_text(encoding='utf8').split("if '--smoke'")[0])
from PySide6.QtTest import QTest
win.timer.stop()
assert win.historyCount is not None
hist = win.views[1][0]
assert hist.history is True
assert hist.columnCount() == 5
assert hist.horizontalHeaderItem(1).text() in ('العنوان', 'Title')
assert hist.deleteButton.objectName() == 'danger'
assert hasattr(win, 'clipStart') and hasattr(win, 'clipEnd')
assert hasattr(win, 'subsLang') and hasattr(win, 'channelLimit')
assert hasattr(win, 'cookiesFile') and hasattr(win, 'afterQueue')
assert hasattr(win, 'bridge')
assert 'SponsorBlock' not in Path('main.py').read_text(encoding='utf8')
assert 'sponsorblock' not in Path('engine.py').read_text(encoding='utf8').lower()

# History missing-file badge and two-line timestamp
missing = Path(tempfile.mkdtemp()) / 'gone.mp4'
win.jobs[1] = dict(url='https://example.org/a', opts=dict(opts, cookies=''), title='Missing clip',
                   state=3, at=time.time(), detail='100%', file=str(missing), files=[], remote=False,
                   tries=0, error='', partial='', silent=False, size=0, speed='', eta='')
present = Path(tempfile.mkdtemp()) / 'here.mp4'
present.write_bytes(b'video-bytes')
win.jobs[2] = dict(url='https://example.org/b', opts=dict(opts, cookies=''), title='Present clip',
                   state=3, at=time.time(), detail='100%', file=str(present), files=[str(present)],
                   remote=False, tries=0, error='', partial='', silent=False, size=11, speed='', eta='')
win.page(2)
win.refresh()
QTest.qWait(200)
assert hist.rowCount() == 2
texts = [hist.item(r, 2).text() for r in range(hist.rowCount())]
assert any(x in ('الملف غير موجود', 'File missing') for x in texts), texts
assert any('\n' in (hist.item(r, 4).text() or '') for r in range(hist.rowCount()))
assert win.historyCount.text()

# Playlist picker dialog constructs and range-selects
from picker import PlaylistPicker
listing = dict(title='دورة بايثون كاملة', url='https://www.youtube.com/playlist?list=PLpython2026',
               extractor='YouTube', entries=[
                   dict(index=i, title=f'درس {i}', duration='10:00', channel='قناة', resolution='1080p')
                   for i in range(1, 6)])
dlg = PlaylistPicker(listing, True, 'MP4', 'الأفضل', win)
assert dlg.list.count() == 5
dlg._set_all(False)
assert dlg.selected_indexes() == []
dlg.checks[0][1].setChecked(True)
dlg.checks[2][1].setChecked(True)
assert dlg.selected_indexes() == [1, 3]
assert '1' in dlg.items_spec()
dlg.close()

# Clipboard monitor does not repeat the same URL
win.monitor.setChecked(True)
win.lastClip = ''
win.urls.clear()
from PySide6.QtWidgets import QApplication
QApplication.clipboard().setText('https://example.org/clip-one')
win.capture()
assert 'https://example.org/clip-one' in win.urls.toPlainText()
win.urls.clear()
win.capture()
assert win.urls.toPlainText().strip() == ''

# Channel URL queues as a channel job
win.thumbOnly.setChecked(False)
win.urls.setPlainText('https://www.youtube.com/@mkbhd/videos')
win.add()
job = next(j for j in win.jobs.values() if 'mkbhd' in j['url'])
assert job['opts']['channel'] is True and job['opts']['all'] is True

# Preview failure hides the card and does not raise
win.quickFrame.show()
win.showQuickPreview(None)
assert not win.quickFrame.isVisible()

print('UI v1.3 checks passed')
win.quitApp()
