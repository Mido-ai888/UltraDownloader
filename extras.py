"""v1.3.0 helpers: FFmpeg tools, backup, post-download actions, clipboard URLs."""
import json
import os
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

from engine import DATA, IMAGE_EXTENSIONS, tool_path, valid

VIDEO_EXTS={'.mp4','.mkv','.webm','.mov','.m4v','.avi'}
AUDIO_EXTS={'.mp3','.wav','.m4a','.opus','.ogg','.flac'}


def ffmpeg_bin():
    path=tool_path('ffmpeg')
    if not path.is_file():
        raise ValueError('ffmpeg is not installed')
    return str(path)


def run_ffmpeg(args, timeout=600):
    cmd=[ffmpeg_bin(),'-hide_banner','-loglevel','error','-y']+list(args)
    result=subprocess.run(cmd,capture_output=True,encoding='utf8',errors='replace',timeout=timeout,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:
        raise ValueError((result.stderr or result.stdout or 'ffmpeg failed')[-400:])
    return True


def extract_audio(src, dest=None):
    src=Path(src)
    if not src.is_file():
        raise ValueError('File not found')
    dest=Path(dest) if dest else src.with_suffix('.mp3')
    if dest==src:
        dest=src.with_name(src.stem+' audio.mp3')
    run_ffmpeg(['-i',str(src),'-vn','-acodec','libmp3lame','-q:a','2',str(dest)])
    if not dest.is_file() or not dest.stat().st_size:
        raise ValueError('Audio extract produced no file')
    return str(dest)


def compress_video(src, dest=None, target_mb=16):
    """Re-encode to a WhatsApp/Telegram-friendly MP4 under roughly target_mb."""
    src=Path(src)
    if not src.is_file():
        raise ValueError('File not found')
    dest=Path(dest) if dest else src.with_name(src.stem+' compact.mp4')
    target_mb=max(4,min(int(target_mb or 16),49))
    # Aim for ~target_mb using a conservative video bitrate; audio stays AAC.
    duration=probe_duration(src) or 60
    audio_k=96
    video_k=max(250,int((target_mb*8192)/max(duration,1)-audio_k))
    run_ffmpeg(['-i',str(src),'-c:v','libx264','-preset','veryfast','-b:v',f'{video_k}k',
                '-maxrate',f'{video_k}k','-bufsize',f'{video_k*2}k','-vf','scale=\'min(1280,iw)\':-2',
                '-c:a','aac','-b:a',f'{audio_k}k','-movflags','+faststart',str(dest)],timeout=1800)
    if not dest.is_file() or not dest.stat().st_size:
        raise ValueError('Compress produced no file')
    return str(dest)


def probe_duration(path):
    probe=tool_path('ffprobe')
    if not probe.is_file():
        return 0
    try:
        result=subprocess.run([str(probe),'-v','error','-show_entries','format=duration','-of','csv=p=0',str(path)],
                              capture_output=True,encoding='utf8',errors='replace',timeout=30,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        return float((result.stdout or '0').strip() or 0)
    except Exception:
        return 0


def is_video_file(path):
    return Path(path).suffix.lower() in VIDEO_EXTS


def export_backup(path, settings, jobs):
    path=Path(path)
    payload={'app':'Ultra Downloader','version':'1.3.0','exported':time.time(),
             'settings':settings or {},'jobs':jobs or {}}
    if path.suffix.lower()=='.zip':
        with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr('backup.json',json.dumps(payload,ensure_ascii=False,indent=2))
    else:
        path.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf8')
    return str(path)


def import_backup(path):
    path=Path(path)
    if not path.is_file():
        raise ValueError('Backup file not found')
    if path.suffix.lower()=='.zip':
        with zipfile.ZipFile(path) as z:
            raw=z.read('backup.json').decode('utf8')
    else:
        raw=path.read_text(encoding='utf8')
    data=json.loads(raw)
    if not isinstance(data,dict) or data.get('app') not in (None,'Ultra Downloader'):
        raise ValueError('Not an Ultra Downloader backup')
    settings=data.get('settings') if isinstance(data.get('settings'),dict) else {}
    jobs=data.get('jobs') if isinstance(data.get('jobs'),dict) else {}
    return settings,jobs


def clipboard_video_url(text):
    text=str(text or '').strip()
    if not text:
        return ''
    for token in text.split():
        token=token.strip('<>()[]{}"\'.,')
        if valid(token):
            return token
    return text if valid(text) else ''


def post_download_command(action):
    """Windows sleep/shutdown commands. Other platforms return None (no-op)."""
    action=str(action or 'none')
    if os.name!='nt':
        return None
    if action=='sleep':
        return ['rundll32.exe','powrprof.dll,SetSuspendState','0,1,0']
    if action=='shutdown':
        return ['shutdown','/s','/t','0']
    return None


def apply_post_download(action):
    cmd=post_download_command(action)
    if not cmd:
        return False
    subprocess.Popen(cmd,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    return True


def play_complete_sound():
    try:
        if os.name=='nt':
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
            return True
    except Exception:
        pass
    return False
