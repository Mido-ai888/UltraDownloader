from connect import *
import updater
from engine import (clip_from_fields, is_channel_url, is_playlist_url, job_file_missing,
                    list_playlist, normalize_clip, preview_url)
from extras import (apply_post_download, clipboard_video_url, compress_video, export_backup,
                    extract_audio, import_backup, is_video_file, play_complete_sound)
from bridge import BridgeServer, parse_launch_url
from picker import PlaylistPicker
if len(sys.argv) in (4,5) and sys.argv[1]=='--photos' and valid(sys.argv[3]):
    import gallery_dl
    target=Path(sys.argv[2])
    sys.stdout=sys.stderr=open(target/'photos.log','w',encoding='utf8',buffering=1)
    extra=['--cookies-from-browser',sys.argv[4]] if len(sys.argv)==5 and sys.argv[4] in ('chrome','edge','firefox') else []
    sys.argv=['gallery-dl','--config-ignore','--retries','3','--timeout','30']+extra+['--filter',"extension in ('jpg','jpeg','png','webp','gif','avif')",'--Print','after:FILE {_path}','-d',str(target),'--',sys.argv[3]]
    sys.exit(gallery_dl.main())
from PySide6.QtWidgets import *
from PySide6.QtCore import *
from PySide6.QtGui import *
from collections import deque
app=QApplication(sys.argv)
app.setApplicationName('Ultra Downloader')
guard=QLockFile(str(DATA/'app.lock'))
if not guard.tryLock(0):sys.exit()
SETTINGS_RECOVERED=False
if not updater.settings_file_ok(DATA/'options.ini'):
    try:
        (DATA/'options.ini').replace(DATA/('options.ini.corrupt-'+time.strftime('%Y%m%d-%H%M%S')))
        SETTINGS_RECOVERED=True
    except OSError:pass
prefs=QSettings(str(DATA/'options.ini'),QSettings.IniFormat)
prefs.remove('glass')  # glass transparency was removed; ignore/clean the old preference
get=prefs.value
ar=get('lang','ar')=='ar'
def t(a,b):return a if ar else b
app.setLayoutDirection(Qt.RightToLeft if ar else Qt.LeftToRight)
import appearance as style
style.typography(app,ROOT,ar)
icon=QIcon(str(ROOT/'ultra.ico'))
app.setWindowIcon(icon)
def row(layout,*widgets):
    h=QHBoxLayout()
    layout.addLayout(h)
    for w in widgets:
        if isinstance(w,str):
            w=QLabel(w);w.setObjectName('fieldTitle')
        h.addWidget(w)
    return h
def button(label,fn,main=False,glyph=None):
    w=QPushButton(('  ' if glyph is not None else '')+label)
    if glyph is not None:w.setProperty('glyph',glyph)
    w.clicked.connect(lambda:fn())
    w.setObjectName('primary' if main else 'btn')
    w.setCursor(Qt.PointingHandCursor)
    return w
def combo(values,descriptions=None):
    w=style.Picker(descriptions)
    w.addItems(values)
    return w
class Stepper(QFrame):
    # Dynamic-Island pill: minus and plus are separate round buttons on
    # the sides, the number sits in the middle and never touches them.
    valueChanged=Signal(int)
    def __init__(self,maximum,value=0):
        super().__init__()
        self.setObjectName('stepper')
        self.setLayoutDirection(Qt.LeftToRight)
        self.setMinimumHeight(48)
        self.box=QSpinBox()
        self.box.setObjectName('stepperValue')
        self.box.setRange(0,maximum)
        self.box.setValue(value)
        self.box.setLayoutDirection(Qt.LeftToRight)
        self.box.setAlignment(Qt.AlignCenter)
        self.box.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.box.setKeyboardTracking(False)
        self.box.setFrame(False)
        self.box.setMinimumWidth(36)
        self.minus=QPushButton('−')
        self.plus=QPushButton('+')
        for b,delta in [(self.minus,-1),(self.plus,1)]:
            b.setObjectName('stepperBtn')
            b.setFixedSize(38,38)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False,d=delta:self.box.setValue(self.box.value()+d))
        h=QHBoxLayout(self)
        h.setContentsMargins(5,5,5,5)
        h.setSpacing(4)
        h.addWidget(self.minus)
        h.addWidget(self.box,1)
        h.addWidget(self.plus)
        self.box.valueChanged.connect(self.valueChanged)
        self.box.valueChanged.connect(lambda _v:self._sync())
        self._sync()
    def _sync(self):
        self.minus.setEnabled(self.box.value()>self.box.minimum())
        self.plus.setEnabled(self.box.value()<self.box.maximum())
    def value(self):return self.box.value()
    def setValue(self,v):self.box.setValue(v)
    def setMinimum(self,v):
        self.box.setMinimum(v);self._sync()
    def setMaximum(self,v):
        self.box.setMaximum(v);self._sync()
def spin(maximum,value=0):
    return Stepper(maximum,value)
def field_group(title,field,hint=None):
    box=QVBoxLayout()
    box.setSpacing(6)
    title_label=style.label(title,'fieldTitle')
    box.addWidget(title_label)
    box.addWidget(field)
    if hint:
        hint_label=style.label(hint,'hint')
        box.addWidget(hint_label)
    else:
        box.addSpacing(18)
    return box
def check(key,label,default='0'):
    w=style.Switch(label)
    w.setChecked(get(key,default)=='1')
    w.toggled.connect(lambda v:prefs.setValue(key,str(int(v))))
    return w
def edit(hint):
    w=QLineEdit()
    w.setPlaceholderText(hint)
    w.setLayoutDirection(Qt.LeftToRight)
    return w
def background(fn,*args):
    threading.Thread(target=fn,args=args,daemon=True).start()
states=[t('انتظار','Queued'),t('جارٍ التحميل','Running'),t('متوقف','Paused'),t('مكتمل','Done'),t('تعذر التحميل','Failed')]
class Window(QMainWindow):
    eventData=Signal(object)
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Ultra Downloader')
        self.resize(1110,735)
        self.eventData.connect(self.receive)
        self.jobs={}
        self.historyRecovered=False
        self.db=self.openHistory()
        try:
            rows=list(self.db.execute('select id,data from jobs order by id desc'))
        except sqlite3.Error:
            self.db.close()
            self.db=self.openHistory(replace=True)
            rows=[]
        for i,d in rows:
            j=normalize_job(d)
            if j:self.jobs[i]=j
        self.active={}
        self.runSeq=0
        self.updating=False
        self.analyzing=False
        self.uploadQueue=None
        self.analysisSeq=0
        self.polling=False
        self.nextPoll=0
        root=QWidget()
        root.setObjectName('root')
        self.setCentralWidget(root)
        h=QHBoxLayout(root)
        h.setContentsMargins(14,14,14,14)
        h.setSpacing(14)
        panel=QFrame()
        panel.setObjectName('panel')
        panel.setFixedWidth(250)
        nav=QVBoxLayout(panel)
        nav.setContentsMargins(16,26,16,20)
        nav.setSpacing(6)
        logo=QLabel()
        logo.setPixmap(icon.pixmap(42,42))
        brand=QLabel('Ultra Downloader')
        brand.setObjectName('brand')
        row(nav,logo,brand)
        nav.addSpacing(32)
        h.addWidget(panel)
        self.stack=QStackedWidget()
        self.stack.setAutoFillBackground(False)
        self.navGroup=QButtonGroup(self)
        self.navGroup.setExclusive(True)
        h.addWidget(self.stack,1)
        self.nav=[]
        pages=[]
        for idx,name in enumerate([t('تحميل جديد','New download'),t('قائمة التحميل','Queue'),t('السجل','History'),t('الإعدادات','Settings')]):
            b=button(name,lambda n=idx:self.page(n),glyph=idx)
            b.setObjectName('nav')
            b.setCheckable(True)
            self.navGroup.addButton(b,idx)
            nav.addWidget(b)
            self.nav.append(b)
            frame=QWidget()
            frame.setObjectName('page')
            frame.setAutoFillBackground(False)
            v=QVBoxLayout(frame)
            v.setContentsMargins(26,19,26,20)
            v.setSpacing(12)
            heading=style.label(name,'heading')
            if idx==2:
                headrow=QHBoxLayout()
                headrow.addWidget(heading)
                self.historyCount=style.label('','countBadge')
                headrow.addWidget(self.historyCount)
                headrow.addStretch()
                v.addLayout(headrow)
            else:
                v.addWidget(heading)
            pages.append(v)
            if idx in (0,3):
                area=QScrollArea()
                area.setObjectName('page')
                area.setAutoFillBackground(False)
                area.viewport().setAutoFillBackground(False)
                area.setWidgetResizable(True)
                area.setWidget(frame)
                self.stack.addWidget(area)
            else:self.stack.addWidget(frame)
        nav.addStretch()
        self.count=QLabel()
        self.count.setObjectName('islandMuted')
        nav.addWidget(self.count)
        version=style.label('v'+updater.APP_VERSION+'    •    Windows x64','islandMuted')
        nav.addWidget(version)
        v,q,hist,s=pages
        source=style.card(v)
        self.urls=QPlainTextEdit()
        self.urls.setObjectName('urls')
        self.urls.setLayoutDirection(Qt.LeftToRight)
        self.urls.setPlaceholderText(t('ألصق الرابط هنا','Paste a link here'))
        opt=self.urls.document().defaultTextOption()
        opt.setTextDirection(Qt.LeftToRight)
        self.urls.document().setDefaultTextOption(opt)
        self.urls.setFixedHeight(104)
        row(source,style.label(t('روابط التحميل','Download links'),'section'),button(t('لصق','Paste'),self.pasteLinks,glyph=4)).setStretch(0,1)
        source.addWidget(self.urls)
        row(source,style.label(t('ضع كل رابط في سطر مستقل','Enter one URL per line')),button(t('تحليل أول رابط','Analyze first link'),self.analyze,glyph=5)).setStretch(0,1)
        preview=style.card(v)
        self.previewFrame=preview.parentWidget()
        self.previewFrame.hide()
        self.pic=QLabel()
        self.pic.setFixedSize(125,70)
        self.title=style.label(t('تفاصيل الوسائط','Media details'),'section')
        self.title.setWordWrap(True)
        self.title.setTextFormat(Qt.PlainText)
        self.title.setMaximumHeight(98)
        row(preview,self.pic,self.title).setStretch(1,1)
        self.info=QPlainTextEdit()
        self.info.setReadOnly(True)
        self.info.setLayoutDirection(Qt.LeftToRight)
        self.info.setPlaceholderText('ID    Format    Resolution    FPS    HDR    Video    Audio    Size')
        self.info.setFixedHeight(154)
        info_font=QFont('Consolas');info_font.setFamilies(['Consolas','Cascadia Mono','IBM Plex Sans Arabic']);info_font.setPixelSize(14);self.info.setFont(info_font)
        preview.addWidget(self.info)
        self.previewSeq=0
        self.previewTimer=QTimer(self)
        self.previewTimer.setSingleShot(True)
        self.previewTimer.setInterval(450)
        self.previewTimer.timeout.connect(self.previewLink)
        self.quickPreview=style.card(v)
        self.quickFrame=self.quickPreview.parentWidget()
        self.quickFrame.setObjectName('previewCard')
        self.quickFrame.hide()
        self.quickPic=QLabel()
        self.quickPic.setFixedSize(112,64)
        self.quickTitle=style.label('','section')
        self.quickTitle.setWordWrap(True)
        self.quickMeta=style.label('','hint')
        row(self.quickPreview,self.quickPic,self.quickTitle).setStretch(1,1)
        self.quickPreview.addWidget(self.quickMeta)
        self.urls.textChanged.connect(self.onUrlsChanged)
        custom=style.card(v)
        self.more=button(t('خيارات إضافية','More options'),lambda:None,glyph=7)
        self.more.setObjectName('more')
        self.more.setCheckable(True)
        row(custom,style.label(t('تخصيص التحميل','Customize download'),'section'),self.more).setStretch(0,1)
        # MP4 is the basic/default format; a format the user picks
        # manually is remembered and restored.
        formats=['MP4','MKV','WEBM','MP3','WAV','Photos']
        self.fmt=combo(formats,[
            t('فيديو متوافق مع كل الأجهزة','Video that plays everywhere'),
            t('أعلى جودة وحاويات متقدمة','Best quality, advanced container'),
            t('فيديو ويب خفيف','Lightweight web video'),
            t('صوت فقط','Audio only'),
            t('صوت خام بدون ضغط','Uncompressed audio'),
            t('صور المنشور','Post images')])
        # One-time migration: older builds defaulted to (and saved) MKV,
        # so a stored MKV from before MP4 became the basic format is not
        # a deliberate choice. Reset it to MP4 once; after that, whatever
        # the user picks manually is remembered as before.
        if get('fmtMp4Default','')!='1':
            prefs.setValue('fmt','MP4')
            prefs.setValue('fmtMp4Default','1')
        saved_fmt=str(get('fmt','MP4') or 'MP4')
        self.fmt.setCurrentIndex(formats.index(saved_fmt) if saved_fmt in formats else 0)
        self.fmt.currentTextChanged.connect(lambda value:prefs.setValue('fmt',value))
        self.quality=combo([t('الأفضل','Best'),'4320p','2160p','1440p','1080p','720p','480p','360p'])
        settings=row(custom,t('الصيغة','Format'),self.fmt,t('الجودة','Quality'),self.quality)
        settings.setStretch(1,1)
        settings.setStretch(3,1)
        advanced=QWidget()
        details=QVBoxLayout(advanced)
        details.setContentsMargins(0,6,0,6)
        custom.addWidget(advanced)
        advanced.hide()
        self.more.toggled.connect(advanced.setVisible)
        self.more.toggled.connect(lambda on:self.theme())
        self.subsLang=combo([t('بدون ترجمة','No subtitles'),t('العربية','Arabic'),t('الإنجليزية','English'),t('عربي وإنجليزي','Arabic and English')])
        self.subsLang.setCurrentIndex(safe_int(get('subsLang',0),0,0,3))
        self.subsLang.currentIndexChanged.connect(lambda n:prefs.setValue('subsLang',n))
        self.sub=style.Switch(t('ترجمة عربية وإنجليزية','AR / EN subtitles'))
        self.sub.hide()
        self.thumb=style.Switch(t('الصورة المصغرة مع الفيديو','Thumbnail with video'))
        self.thumbOnly=style.Switch(t('الصورة المصغرة فقط','Thumbnail only'))
        row(details,self.subsLang,self.thumb,self.thumbOnly)
        self.play=style.Switch(t('قائمة / قناة','Playlist / channel'))
        self.items=edit(t('أرقام مثل 1,3-6 أو فارغ للكل','Items 1,3-6 or blank for all'))
        self.clipStart=edit(t('بداية 01:20','Start 01:20'))
        self.clipEnd=edit(t('نهاية 03:45','End 03:45'))
        self.clip=edit('00:00:10-00:01:30')
        self.clip.hide()
        self.channelLimit=spin(100,safe_int(get('channelLimit',10),10,1,100))
        self.channelLimit.setMinimum(1)
        self.channelLimit.valueChanged.connect(lambda n:prefs.setValue('channelLimit',n))
        row(details,self.play,self.items,t('من','From'),self.clipStart,t('إلى','To'),self.clipEnd)
        row(details,t('حد القناة','Channel limit'),self.channelLimit,button(t('تحميل الصورة المصغرة','Download thumbnail'),self.downloadThumb))
        self.when=QDateTimeEdit(QDateTime.currentDateTime())
        self.when.setCalendarPopup(True)
        self.when.setLayoutDirection(Qt.LeftToRight)
        self.when.setDisplayFormat('yyyy-MM-dd HH:mm')
        self.when.setMinimumHeight(46)
        style.style_calendar(self.when,ar)
        self.scheduled=style.Switch(t('جدولة','Schedule'))
        row(details,self.scheduled,self.when)
        self.fmt.currentIndexChanged.connect(lambda n:self.quality.setEnabled(n<3))
        self.quality.setEnabled(self.fmt.currentIndex()<3)
        self.pathLabel=style.label('')
        self.pathLabel.setLayoutDirection(Qt.LeftToRight)
        self.pathLabel.setTextFormat(Qt.PlainText)
        self.pathLabel.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.openFolderButton=button(t('فتح المجلد','Open folder'),self.openSaveFolder,glyph=6)
        self.openFolderButton.setToolTip(t('افتح مجلد الحفظ في مستكشف الملفات','Open the save folder in Explorer'))
        self.addButton=button(t('تحميل / إضافة إلى القائمة','Download / add to queue'),self.addInteractive,True,0)
        self.addButton.setToolTip(t('Ctrl+Enter','Ctrl+Enter'))
        row(custom,button(t('مجلد الحفظ','Save to'),self.folder,glyph=6),self.pathLabel,self.openFolderButton,self.addButton).setStretch(1,1)
        # Ctrl+Enter inside the link box starts the download right away.
        self.urls.installEventFilter(self)
        v.addStretch()
        self.views=[]
        for pageIndex,page in enumerate([q,hist]):
            search=edit(t('بحث بالعنوان أو الرابط','Search title or URL'))
            filt=combo([t('كل الحالات','All states')]+states)
            search.setClearButtonEnabled(True)
            search.setLayoutDirection(app.layoutDirection())
            search.setMinimumHeight(46)
            filt.setMinimumWidth(182)
            sort=combo([t('الأحدث','Newest'),t('الأقدم','Oldest'),t('العنوان','Title'),t('الحالة','State')])
            sort.setMinimumWidth(150)
            table=QTableWidget(0,5 if pageIndex==0 else 5)
            table.history=pageIndex==1
            if pageIndex==1:
                table.setColumnCount(5)
                table.setHorizontalHeaderLabels(['',t('العنوان','Title'),t('الحالة','State'),t('الحجم','Size'),t('الموعد','Scheduled')])
                table.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
                table.setColumnWidth(0,46)
                table.setColumnWidth(2,168)
                table.setColumnWidth(3,92)
                table.setColumnWidth(4,128)
                title_item=table.horizontalHeaderItem(1)
                if title_item:title_item.setTextAlignment((Qt.AlignRight if ar else Qt.AlignLeft)|Qt.AlignVCenter)
            else:
                table.setHorizontalHeaderLabels([t('العنوان','Title'),t('الحالة','State'),t('التقدم والسرعة','Progress and speed'),t('الحجم','Size'),t('الموعد','Scheduled')])
                table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch)
                table.setColumnWidth(1,155)
                table.setColumnWidth(2,228)
                table.setColumnWidth(3,82)
                table.setColumnWidth(4,150)
            table.horizontalHeader().setFixedHeight(50)
            table.horizontalHeader().setMinimumSectionSize(40)
            table.setSelectionBehavior(QAbstractItemView.SelectRows)
            table.setSelectionMode(QAbstractItemView.ExtendedSelection)
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            table.verticalHeader().hide()
            table.verticalHeader().setDefaultSectionSize(49)
            table.setShowGrid(False)
            style.style_table(table)
            # One 'Delete' button deletes one or many selected rows.
            specs=[('pause',t('إيقاف مؤقت','Pause')),('resume',t('استكمال / إعادة','Resume / retry')),('open',t('فتح الملف','Open file')),('folder',t('المجلد','Folder')),('details',t('تفاصيل','Details')),('delete',t('حذف','Delete'))]
            if pageIndex==1:specs=[x for x in specs if x[0]!='pause']  # history holds finished jobs
            table.actions=[k for k,_ in specs]
            table.controls=[]
            for k,label in specs:
                b=button(label,lambda k=k,w=table:self.action(w,k))
                if k=='delete':
                    b.setObjectName('danger')
                    table.deleteButton=b
                table.controls.append(b)
            table.bulkControls=[button(t('تنظيف السجل','Clear history') if pageIndex==1 else t('تنظيف المكتمل والفاشل','Clear done and failed'),self.clearFinished)]
            table.setContextMenuPolicy(Qt.CustomContextMenu)
            table.customContextMenuRequested.connect(lambda pos,w=table:self.rowMenu(w,pos))
            if pageIndex==0:
                row(page,search,filt,sort).setStretch(0,1)
                row(page,*table.controls)
                table.allControls=[button(t('إيقاف الكل','Pause all'),self.pauseAll),button(t('استكمال الكل','Resume all'),self.resumeAll)]
                row(page,*table.allControls,*table.bulkControls).addStretch()
            else:
                toolbar=row(page,search,filt,sort,*table.controls,*table.bulkControls)
                toolbar.setStretch(0,1)
            table.doubleClicked.connect(lambda index,w=table:self.action(w,'open'))
            table.itemSelectionChanged.connect(lambda w=table:self.controls(w))
            page.addWidget(table,1)
            overlay=QVBoxLayout(table.viewport())
            overlay.setContentsMargins(0,0,0,0)
            table.empty=QWidget()
            empty=QVBoxLayout(table.empty)
            empty.setAlignment(Qt.AlignCenter)
            image=QLabel()
            image.setPixmap(style.symbol(2 if page is hist else 0,'#2b7de0').pixmap(44,44))
            empty.addWidget(image,0,Qt.AlignCenter)
            table.emptyText=style.label('','section')
            empty.addWidget(table.emptyText,0,Qt.AlignCenter)
            table.emptyButton=button('',lambda w=table:self.resetOrAdd(w),True)
            empty.addWidget(table.emptyButton,0,Qt.AlignCenter)
            overlay.addWidget(table.empty,0,Qt.AlignCenter)
            self.views.append((table,search,filt,sort))
            debounce=QTimer(self)
            debounce.setSingleShot(True)
            debounce.setInterval(180)
            debounce.timeout.connect(self.refresh)
            table.debounce=debounce
            search.textChanged.connect(lambda _text,d=debounce:d.start())
            filt.currentIndexChanged.connect(self.refresh)
            sort.currentIndexChanged.connect(self.refresh)
        self.dest=edit('')
        self.dest.setText(str(get('folder',str(Path.home()/'Downloads'/'Ultra')) or Path.home()/'Downloads'/'Ultra'))
        self.dest.setReadOnly(True)
        self.dest.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.dest.textChanged.connect(self.showPath)
        self.showPath(self.dest.text())
        row(s,self.dest,button(t('مجلد الحفظ','Destination'),self.folder))
        self.group=combo([t('مجلد واحد','Single folder'),t('حسب الموقع','By site'),t('حسب القناة','By channel')])
        self.group.setMinimumWidth(150)
        self.group.setCurrentIndex(safe_int(get('group',1),1,0,2))
        self.limit=spin(10,safe_int(get('limit',2),2,1,10))
        self.limit.setMinimum(1)
        self.rate=spin(999999,safe_int(get('rate',0),0,0,999999))
        for key,w,sig in [('limit',self.limit,self.limit.valueChanged),('rate',self.rate,self.rate.valueChanged),('group',self.group,self.group.currentIndexChanged)]:
            sig.connect(lambda n,k=key:prefs.setValue(k,n))
        self.group.setMinimumHeight(48)
        rate_unit=style.label('KiB/s','unit')
        rate_unit.setLayoutDirection(Qt.LeftToRight)
        rate_field=QWidget()
        rate_row=QHBoxLayout(rate_field)
        rate_row.setContentsMargins(0,0,0,0)
        rate_row.setSpacing(8)
        rate_row.setDirection(QBoxLayout.LeftToRight)
        rate_row.addWidget(self.rate,1)
        rate_row.addWidget(rate_unit)
        prefs_row=QHBoxLayout()
        prefs_row.setSpacing(18)
        prefs_row.addLayout(field_group(t('تنظيم الملفات','File organization'),self.group),3)
        prefs_row.addLayout(field_group(t('التزامن','Concurrent downloads'),self.limit,t('مهام في نفس الوقت','Jobs at the same time')),2)
        prefs_row.addLayout(field_group(t('السرعة لكل مهمة','Rate per job'),rate_field,t('0 = بلا حد','0 = unlimited')),3)
        s.addLayout(prefs_row)
        self.cookies=combo([t('بدون كوكيز','No cookies'),'Chrome','Edge','Firefox'])
        self.cookies.setCurrentIndex(safe_int(get('cookies',0),0,0,3))
        self.cookies.currentIndexChanged.connect(lambda n:prefs.setValue('cookies',n))
        row(s,style.label(t('كوكيز المتصفح للمواقع اللي بتطلب تسجيل دخول','Browser cookies for login-walled sites'),'fieldTitle'),self.cookies,style.label(t('اختياري — بيقرأ جلسة المتصفح المختار بس','Optional — reads only the chosen browser session'),'hint'))
        self.cookiesFile=edit(t('ملف كوكيز يدوي (اختياري)','Manual cookies file (optional)'))
        self.cookiesFile.setText(str(get('cookiesFile','') or ''))
        self.cookiesFile.textChanged.connect(lambda text:prefs.setValue('cookiesFile',text))
        row(s,self.cookiesFile,button(t('اختيار ملف كوكيز','Choose cookies file'),self.pickCookiesFile))
        self.dark=check('dark',t('الوضع الداكن','Dark mode'))
        self.dark.hide()
        self.themeChoice=combo([t('فاتح','Light'),t('داكن','Dark')])
        self.themeChoice.setCurrentIndex(1 if self.dark.isChecked() else 0)
        self.themeChoice.currentIndexChanged.connect(lambda n:self.dark.setChecked(n==1))
        self.dark.toggled.connect(lambda v:self.themeChoice.setCurrentIndex(1 if v else 0))
        self.dark.toggled.connect(self.theme)
        row(s,t('المظهر','Appearance'),self.themeChoice)
        self.monitor=check('monitor',t('التقاط الروابط المنسوخة','Capture copied links'))
        self.hideTray=check('tray',t('إغلاق إلى الخلفية','Close to tray'))
        self.notifyDone=check('notifyDone',t('إشعار عند اكتمال التحميل','Notify when a download finishes'),'1')
        row(s,self.monitor,self.hideTray,self.notifyDone)
        self.afterQueue=combo([t('بدون إجراء','Do nothing'),t('تشغيل صوت الاكتمال','Play completion sound'),t('سكون الجهاز','Sleep PC'),t('إيقاف تشغيل الجهاز','Shut down PC')])
        self.afterQueue.setCurrentIndex(safe_int(get('afterQueue',0),0,0,3))
        self.afterQueue.currentIndexChanged.connect(lambda n:prefs.setValue('afterQueue',n))
        row(s,t('بعد انتهاء القائمة','When the queue finishes'),self.afterQueue)
        row(s,button(t('تصدير نسخة احتياطية','Export backup'),self.exportBackup),button(t('استيراد نسخة احتياطية','Import backup'),self.importBackup))
        # SSL bypass option removed from Settings; always verify certificates.
        prefs.setValue('insecure','0')
        class _AlwaysOff:
            def isChecked(self):return False
        self.insecure=_AlwaysOff()
        s.addWidget(style.label(t('التحديث الذاتي','Self-update'),'section'))
        self.autoEngine=check('autoEngine',t('تحديث محرك التحميل تلقائيًا','Update the download engine automatically'),'1')
        self.autoApp=check('autoAppUpdate',t('فحص تحديثات البرنامج تلقائيًا','Check for app updates automatically'),'1')
        s.addWidget(self.autoEngine)
        s.addWidget(self.autoApp)
        self.engineLabel=style.label(t('محرك yt-dlp: جارٍ الفحص…','yt-dlp engine: checking…'))
        row(s,button(t('English • بعد إعادة التشغيل','العربية • restart required'),self.language),button(t('تحديث / إصلاح المحرك','Update / repair engine'),lambda:self.work(lambda:self.runEngineUpdateOrRepair())))
        s.addWidget(self.engineLabel)
        self.appLabel=style.label(t('إصدار البرنامج ','App version ')+updater.APP_VERSION)
        row(s,button(t('فحص تحديث البرنامج','Check for app update'),lambda:self.checkAppUpdate(manual=True)),self.appLabel)
        row(s,style.label(t('البرنامج بيحدّث محرك التحميل لوحده، ولو نزل إصدار جديد من البرنامج على GitHub هيعرضه عليك هنا وتوافق قبل أي تثبيت. النسخة المنشورة حاليًا v1.0.0 ما فيهاش التحديث الذاتي، فأول مرة ثبّت النسخة الجديدة يدويًا، وبعدها التحديثات توصلك من البرنامج نفسه.','The engine updates itself; a new app release on GitHub is offered here for your approval before anything installs. The currently published v1.0.0 has no self-update, so install this build manually once — after that, updates arrive in-app.'),'hint'))
        s.addWidget(style.label(t('التكاملات الاختيارية','Optional integrations'),'section'))
        self.drive=check('upload',t('رفع تلقائي إلى Drive','Auto-upload to Drive'))
        row(s,self.drive,button('Google OAuth • Desktop JSON',self.oauth))
        self.bot=check('telegram','Telegram')
        self.token=edit('Bot token')
        self.token.setEchoMode(QLineEdit.Password)
        self.uid=edit('Telegram user ID')
        self.uid.setText(str(get('uid','') or ''))
        row(s,self.bot,self.uid,self.token,button(t('حفظ','Save'),self.saveBot))
        s.addStretch()
        self.tray=QSystemTrayIcon(icon,self)
        self.menu=QMenu()
        self.menu.setAttribute(Qt.WA_TranslucentBackground)
        self.menu.addAction(t('فتح','Open'),self.restore)
        self.menu.addAction(t('إيقاف / استكمال','Pause / Resume'),self.togglePauseFromTray)
        self.menu.addAction(t('خروج','Quit'),self.quitApp)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(lambda reason:self.restore() if reason==QSystemTrayIcon.Trigger else None)
        self.tray.show()
        app.clipboard().dataChanged.connect(self.capture)
        self.theme()
        background(self.startupChecks)
        if SETTINGS_RECOVERED:self.note(t('ملف الإعدادات كان تالف، احتفظت بنسخة احتياطية منه ورجعت لقيم آمنة. راجع إعداداتك.','Settings file was corrupt; backed it up and restored safe defaults. Please review your settings.'))
        elif self.historyRecovered:self.note(t('ملف السجل كان تالف، احتفظت بنسخة احتياطية وبدأت سجل جديد.','History file was corrupt; backed it up and started a fresh history.'))
        self.page(0)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(800)
        self.refresh()
        self.lastClip=''
        self.queueWasBusy=False
        self.bridge=BridgeServer(lambda url:self.eventData.emit(('bridge',url)))
        self.bridge.start()
        launch=parse_launch_url(sys.argv[1:])
        if launch:
            self.urls.setPlainText(launch)
            self.page(0)

    def onUrlsChanged(self):
        self.analysisSeq+=1
        self.previewFrame.hide()
        self.previewSeq+=1
        self.previewTimer.start()
    def previewLink(self):
        u=self.urls.toPlainText().strip().partition('\n')[0].strip()
        if not valid(u):
            self.quickFrame.hide()
            return
        seq=self.previewSeq
        cookies=['','chrome','edge','firefox'][self.cookies.currentIndex()]
        def run():
            info=preview_url(u,cookies)
            self.eventData.emit(('preview',(seq,info)))
        background(run)
    def showQuickPreview(self,info):
        if not info:
            self.quickFrame.hide()
            return
        self.quickFrame.show()
        self.quickTitle.setText(info.get('title') or '')
        sizes_map=info.get('sizes') or {}
        bits=[info.get('duration') or '', info.get('extractor') or '']
        for key in ('best','2160','1080','720'):
            if sizes_map.get(key):
                bits.append(('Best' if key=='best' else key+'p')+' ~ '+sizes_map[key])
        self.quickMeta.setText('  •  '.join(x for x in bits if x))
        pic=info.get('pic')
        self.quickPic.clear()
        if pic:
            p=QPixmap();p.loadFromData(pic)
            self.quickPic.setPixmap(p.scaled(self.quickPic.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
    def pickCookiesFile(self):
        path=QFileDialog.getOpenFileName(self,t('ملف كوكيز','Cookies file'),'','Text (*.txt);;All (*.*)')[0]
        if path:self.cookiesFile.setText(path)
    def downloadThumb(self):
        self.thumbOnly.setChecked(True)
        self.add()
    def addInteractive(self):
        lines=[x.strip() for x in self.urls.toPlainText().splitlines() if x.strip()]
        first=next((x for x in lines if valid(x)),'')
        if first and (is_playlist_url(first) or self.play.isChecked()) and not is_channel_url(first) and not self.items.text().strip():
            cookies=['','chrome','edge','firefox'][self.cookies.currentIndex()]
            self.note(t('جارٍ قراءة القائمة…','Reading the playlist…'))
            def run():
                try:self.eventData.emit(('playlistPick',list_playlist(first,cookies)))
                except Exception as e:self.eventData.emit(('error',str(e)))
            background(run)
            return
        self.add()
    def togglePauseFromTray(self):
        if self.active:self.pauseAll()
        else:self.resumeAll()
    def runFfmpegTool(self,path,kind):
        path=Path(path)
        self.note(t('جارٍ معالجة ffmpeg…','Running ffmpeg…'))
        def run():
            try:
                out=extract_audio(path) if kind=='audio' else compress_video(path)
                self.eventData.emit(('ffmpegDone',t('تم الحفظ: ','Saved: ')+out))
            except Exception as e:
                self.eventData.emit(('error',str(e)))
        background(run)
    def exportBackup(self):
        path=QFileDialog.getSaveFileName(self,t('تصدير نسخة احتياطية','Export backup'),'ultra-backup.json','JSON (*.json);;ZIP (*.zip)')[0]
        if not path:return
        settings={k:get(k) for k in prefs.allKeys()}
        jobs={str(i):j for i,j in self.jobs.items()}
        try:
            export_backup(path,settings,jobs)
            self.note(t('اتصدرت النسخة الاحتياطية','Backup exported'))
        except Exception as e:
            self.note(str(e))
    def importBackup(self):
        path=QFileDialog.getOpenFileName(self,t('استيراد نسخة احتياطية','Import backup'),'','JSON (*.json);;ZIP (*.zip)')[0]
        if not path:return
        try:
            settings,jobs=import_backup(path)
        except Exception as e:
            return self.note(str(e))
        for key,value in settings.items():
            prefs.setValue(key,value)
        for raw_id,raw in jobs.items():
            job=normalize_job(raw)
            if not job:continue
            i=safe_int(raw_id,0,1) or (max(self.jobs,default=0)+1)
            self.jobs[i]=job
            self.save(i,commit=False)
        self.db.commit()
        self.refresh()
        self.note(t('اتستوردت النسخة الاحتياطية. أعد التشغيل لو اتغيرت اللغة.','Backup imported. Restart if the language changed.'))
    def maybeFinishQueue(self):
        busy=bool(self.active) or any(j['state'] in (0,1) for j in self.jobs.values())
        if busy:
            self.queueWasBusy=True
            return
        if not getattr(self,'queueWasBusy',False):
            return
        self.queueWasBusy=False
        action=['none','sound','sleep','shutdown'][self.afterQueue.currentIndex()]
        if action=='none':return
        if action=='sound':
            play_complete_sound()
            self.note(t('اكتملت قائمة التحميل','Download queue finished'))
            return
        self.countdownPower(action)
    def countdownPower(self,action):
        box=QMessageBox(self)
        box.setWindowTitle(t('إجراء بعد التحميل','Post-download action'))
        seconds={'n':20}
        def label():
            verb=t('السكون','sleep') if action=='sleep' else t('إيقاف التشغيل','shut down')
            return t(f'هيتم {verb} الجهاز بعد {seconds["n"]} ثانية. تقدر تلغي.',
                     f'The PC will {action} in {seconds["n"]} seconds. You can cancel.')
        box.setText(label())
        cancel=box.addButton(t('إلغاء','Cancel'),QMessageBox.RejectRole)
        timer=QTimer(box)
        def tick():
            seconds['n']-=1
            if seconds['n']<=0:
                timer.stop();box.accept();apply_post_download(action)
            else:
                box.setText(label())
        timer.timeout.connect(tick)
        timer.start(1000)
        box.exec()
        timer.stop()
    def openHistory(self,replace=False):
        path=DATA/'history.sqlite'
        if replace and path.exists():
            self.historyRecovered=True
            backup=path.with_name(path.name+'.corrupt-'+time.strftime('%Y%m%d-%H%M%S'))
            try:path.replace(backup)
            except OSError:path=DATA/'history-recovered.sqlite'
        try:
            db=sqlite3.connect(path)
            db.execute('CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, data TEXT)')
            db.commit()
            return db
        except sqlite3.Error:
            if replace:raise
            return self.openHistory(replace=True)
    def page(self,n):
        for i in range(self.stack.count()):
            if i!=n:self.stack.widget(i).hide()
        self.stack.setCurrentIndex(n)
        current=self.stack.currentWidget()
        current.show()
        current.raise_()
        for i,b in enumerate(self.nav):b.setChecked(n==i)
        if hasattr(self,'dark'):self.theme()
        self.stack.update()
        current.repaint()
        if hasattr(self,'views'):self.refresh()
    def theme(self):
        style.paint(self,ar)
    def pasteLinks(self):
        text=app.clipboard().text().strip()
        if text:self.urls.appendPlainText(text)
        self.urls.setFocus()
    def showPath(self,path):
        self.pathLabel.setText(self.pathLabel.fontMetrics().elidedText(QDir.toNativeSeparators(path),Qt.ElideMiddle,305))
        self.pathLabel.setToolTip(path)
    def note(self,msg):self.statusBar().showMessage(str(msg),13000)
    def folder(self):
        p=QFileDialog.getExistingDirectory(self,'Ultra Downloader',self.dest.text())
        if p:self.dest.setText(p);prefs.setValue('folder',p)
    def language(self):
        prefs.setValue('lang','en' if ar else 'ar')
        self.note(t('أعد تشغيل البرنامج لتطبيق اللغة','Restart to apply'))
    def capture(self):
        u=clipboard_video_url(app.clipboard().text())
        if not self.monitor.isChecked() or not u:return
        if u==getattr(self,'lastClip',''):return
        if u in self.urls.toPlainText().splitlines():
            self.lastClip=u
            return
        self.lastClip=u
        self.urls.appendPlainText(u)
        self.note(t('اتضاف رابط من الحافظة','Added a link from the clipboard'))
    def saveBot(self):
        token=self.token.text().strip()
        uid=self.uid.text().strip()
        if token and not re.fullmatch(r'\d+:[\w-]+',token):
            return self.note(t('التوكن شكله غلط. انسخه كامل من BotFather: رقم، نقطتين، وبعده حروف وأرقام.','That token looks wrong. Copy it whole from BotFather.'))
        if uid and not uid.isdecimal():
            return self.note(t('رقم الحساب لازم يكون أرقام بس.','The user ID must be digits only.'))
        try:
            if token:
                secret('bot',token)
                self.token.clear()
                prefs.setValue('offset',0)
        except Exception:
            return self.note(t('تعذّر حفظ التوكن مشفرًا على الجهاز.','Could not save the token encrypted on this device.'))
        prefs.setValue('uid',uid)
        def register():
            try:set_bot_commands()
            except Exception:pass
        background(register)
        self.note(t('تم الحفظ','Saved'))
    def oauth(self):
        path=QFileDialog.getOpenFileName(self,'OAuth','','JSON (*.json)')[0]
        if path:self.work(lambda:login(path))
    def engineText(self,version):
        if not version:return t('محرك yt-dlp غير متاح — دوس «تحديث / إصلاح المحرك»','yt-dlp engine unavailable — press Update / repair engine')
        stale=ytdlp_stale(version)
        return 'yt-dlp '+version+(t(' • قديم',' • outdated') if stale else t(' • حديث',' • up to date'))
    def runEngineUpdateOrRepair(self):
        # One button: update yt-dlp; if it is missing, broken, or the
        # update fails, re-download a verified copy (repair).
        exe=BIN/'yt-dlp.exe'
        if not exe.is_file() or not updater.engine_version(exe):
            return self.runEngineUpdate(repair=True)
        try:return self.runEngineUpdate()
        except ValueError as e:
            if self.active or self.analyzing or self.updating:raise
            try:return self.runEngineUpdate(repair=True)
            except ValueError:raise e
    def runEngineUpdate(self,repair=False):
        # Manual update/repair; refuses while downloads run so the
        # binary is never swapped under a live job.
        if self.active or self.analyzing:raise ValueError(t('أوقف التحميلات الشغالة الأول قبل تحديث yt-dlp','Pause running downloads before updating yt-dlp'))
        if self.updating:raise ValueError(t('التحديث شغال أصلًا','Update already running'))
        self.updating=True
        try:
            exe=BIN/'yt-dlp.exe'
            if repair or not exe.is_file():
                ok,info=updater.repair_engine(exe,DATA/'backups',requests.get)
            else:
                ok,info=updater.update_engine(exe,DATA/'backups')
        finally:self.updating=False
        self.eventData.emit(('engine',self.engineText(updater.engine_version(BIN/'yt-dlp.exe'))))
        if not ok:
            raise ValueError(t('تحديث محرك yt-dlp فشل ورجعت للنسخة السابقة. اتأكد من النت وجرّب «تحديث / إصلاح المحرك».','yt-dlp update failed and the previous version was restored. Check your connection and try Update / repair engine.')+' ('+str(info)+')')
        return t('محرك yt-dlp بقى ','yt-dlp is now ')+info+t(' • محاكاة المتصفح متاحة',' • Browser impersonation available')
    def startupChecks(self):
        # Background only: never blocks the window, at most once a day
        # per check, and the engine is swapped only while idle.
        try:
            version=updater.engine_version(BIN/'yt-dlp.exe')
            self.eventData.emit(('engine',self.engineText(version)))
            if self.autoEngine.isChecked() and updater.should_check(get('lastEngineCheck',0)):
                prefs.setValue('lastEngineCheck',time.time())
                if not version or ytdlp_stale(version):
                    waited=0
                    while (self.active or self.analyzing or self.updating) and waited<600:
                        time.sleep(5);waited+=5
                    if not self.active and not self.analyzing and not self.updating:
                        self.updating=True
                        try:
                            exe=BIN/'yt-dlp.exe'
                            if exe.is_file():ok,info=updater.update_engine(exe,DATA/'backups')
                            else:ok,info=updater.repair_engine(exe,DATA/'backups',requests.get)
                        finally:self.updating=False
                        self.eventData.emit(('engine',self.engineText(updater.engine_version(BIN/'yt-dlp.exe'))))
                        self.eventData.emit(('note',t('حدّثت محرك التحميل تلقائيًا إلى ','Download engine auto-updated to ')+info if ok else t('تحديث محرك التحميل التلقائي فشل، والنسخة السابقة شغالة. جرّب «تحديث / إصلاح المحرك» من الإعدادات.','Automatic engine update failed; the previous version still works. Try Update / repair engine in Settings.')))
            if self.autoApp.isChecked() and updater.should_check(get('lastAppCheck',0)):
                prefs.setValue('lastAppCheck',time.time())
                release=updater.fetch_latest_release(requests.get)
                if release and release.get('update'):
                    dismissed=str(get('dismissedVersion','') or '')==release['version'] and not updater.should_check(get('dismissedAt',0),interval=updater.DISMISS_SNOOZE)
                    if dismissed:
                        self.eventData.emit(('appLabel',t('فيه إصدار أحدث ','A newer release ')+release['version']+t(' — افحص من الزر ده لما تحب تحدّث',' is available — check here when ready')))
                    else:
                        self.eventData.emit(('appUpdate',release))
        except Exception:
            pass
    def checkAppUpdate(self,manual=False):
        def run():
            release=updater.fetch_latest_release(requests.get)
            prefs.setValue('lastAppCheck',time.time())
            if release is None:
                return t('مقدرتش أفحص التحديثات دلوقتي. اتأكد من النت وجرّب تاني.','Could not check for updates. Check your connection and retry.')
            if not release.get('update'):
                self.eventData.emit(('appLabel',t('إصدار البرنامج ','App version ')+updater.APP_VERSION+t(' • ده أحدث إصدار',' • up to date')))
                return t('انت على أحدث إصدار ','You are on the latest version ')+updater.APP_VERSION
            self.eventData.emit(('appUpdate',release))
            return t('فيه إصدار أحدث: ','A newer release is available: ')+release['version']
        self.work(run)
    def showUpdateDialog(self,release,exec_=True):
        box=QMessageBox(self)
        box.setWindowTitle(t('تحديث البرنامج','App update'))
        box.setTextFormat(Qt.PlainText)
        notes=(release.get('notes') or '').strip()
        box.setText(t('فيه إصدار أحدث من Ultra Downloader: ','A newer Ultra Downloader is available: ')+release['version']
            +t('\nإصدارك الحالي: ','\nYour version: ')+updater.APP_VERSION
            +(('\n\n'+notes[:600]) if notes else '')
            +t('\n\nلو وافقت هنزّل المثبت الرسمي من GitHub وأتحقق منه، وبعدين البرنامج يقفل والمثبت يشتغل.','\n\nIf you approve, the official installer downloads from GitHub, is verified, then the app closes and the installer runs.'))
        now=box.addButton(t('تحديث الآن','Update now'),QMessageBox.AcceptRole)
        box.addButton(t('لاحقًا','Later'),QMessageBox.RejectRole)
        if not exec_:
            box.show()
            return box
        box.exec()
        if box.clickedButton() is now:
            if self.active:
                confirm=QMessageBox.question(self,t('تحديث البرنامج','App update'),t('فيه تحميلات شغالة هتتوقف مؤقتًا عشان التحديث. أكمل؟','Running downloads will pause for the update. Continue?'))
                if confirm!=QMessageBox.Yes:return
                self.pauseAll()
            self.note(t('بنزّل المثبت الرسمي وبنتحقق منه…','Downloading and verifying the official installer…'))
            def download():
                try:
                    path=updater.download_installer(release,DATA/'updates',requests.get)
                    self.eventData.emit(('installerReady',str(path)))
                except Exception as e:
                    self.eventData.emit(('error',t('تنزيل التحديث فشل ومفيش حاجة اتثبتت: ','Update download failed; nothing was installed: ')+str(e)))
            background(download)
        else:
            prefs.setValue('dismissedVersion',release['version'])
            prefs.setValue('dismissedAt',time.time())
            self.appLabel.setText(t('فيه إصدار أحدث ','A newer release ')+release['version']+t(' — افحص من الزر ده لما تحب تحدّث',' is available — check here when ready'))
    def engineRetry(self,job_id):
        try:
            exe=BIN/'yt-dlp.exe'
            if exe.is_file():ok,info=updater.update_engine(exe,DATA/'backups')
            else:ok,info=updater.repair_engine(exe,DATA/'backups',requests.get)
        except Exception as e:
            ok,info=False,str(e)
        self.eventData.emit(('engine',self.engineText(updater.engine_version(BIN/'yt-dlp.exe'))))
        self.eventData.emit(('engineRetry',(job_id,ok,info)))
    def work(self,fn,kind='note'):
        def run():
            try:self.eventData.emit((kind,fn() or 'OK'))
            except Exception as e:self.eventData.emit(('boterr' if kind=='bot' else 'error',str(e)))
        self.note('…')
        background(run)
    def eventFilter(self,obj,event):
        if obj is getattr(self,'urls',None) and event.type()==QEvent.KeyPress and event.key() in (Qt.Key_Return,Qt.Key_Enter) and event.modifiers()&Qt.ControlModifier:
            self.add()
            return True
        return super().eventFilter(obj,event)
    def openSaveFolder(self):
        p=Path(self.dest.text()).expanduser()
        try:p.mkdir(parents=True,exist_ok=True)
        except OSError:return self.note(t('تعذّر فتح مجلد الحفظ','Could not open the save folder'))
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
    def analyze(self):
        u=self.urls.toPlainText().strip().partition('\n')[0].strip()
        if not valid(u):return self.note(t('الرابط غير صالح','Invalid URL'))
        if self.analyzing:return self.note(t('التحليل شغال، استنى يخلص','Analysis already running'))
        play=self.play.isChecked()
        cookies=['','chrome','edge','firefox'][self.cookies.currentIndex()]
        self.analyzing=True
        self.analysisSeq+=1
        seq=self.analysisSeq
        self.pic.clear()
        self.previewFrame.show()
        self.title.setText('…')
        self.info.clear()
        self.note('…')
        def run():
            try:self.eventData.emit(('info',inspect_url(u,play,cookies),seq))
            except Exception as e:self.eventData.emit(('error',str(e),seq))
        background(run)
    def receive(self,event):
        k,d=event[:2]
        if k in ('info','error') and len(event)>2:
            self.analyzing=False
            if event[2]!=self.analysisSeq:return
        if k=='playlistPick':
            listing=d
            if listing and listing.get('entries'):
                dlg=PlaylistPicker(listing,ar,self.fmt.currentText(),self.quality.currentText(),self)
                if dlg.exec()!=QDialog.Accepted:return
                self.items.setText(dlg.items_spec())
                self.play.setChecked(True)
                self.add()
            else:
                self.add()
            return
        if k=='bridge':
            url=str(d or '').strip()
            if valid(url):
                if url not in self.urls.toPlainText().splitlines():
                    self.urls.appendPlainText(url)
                self.restore()
                self.page(0)
                self.note(t('وصل رابط من إضافة المتصفح','Received a link from the browser extension'))
            return
        if k=='preview':
            seq,info=d if isinstance(d,tuple) else (0,d)
            if seq!=getattr(self,'previewSeq',0):return
            self.showQuickPreview(info)
            return
        if k=='ffmpegDone':
            self.note(d)
            self.refresh()
            return
        if k=='info':
            title,dur,rows,pic=d
            self.title.setText(title+'\n'+dur)
            self.title.setToolTip(title)
            self.info.setPlainText('\n'.join(rows))
            if pic:
                p=QPixmap()
                p.loadFromData(pic)
                self.pic.setPixmap(p.scaled(self.pic.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
            self.note('')
        elif k=='bot':
            self.polling=False
            offset,actions=d
            if self.bot.isChecked():
                for action in actions:self.botAction(action)
                prefs.setValue('offset',offset)
        elif k=='boterr':
            self.polling=False
            self.nextPoll=time.time()+45
            self.note(d)
        elif k=='error':
            self.note(d)
            if self.title.text()=='…':self.info.setPlainText(d);self.title.clear()
        elif k=='note':self.note(d)
        elif k=='engine':self.engineLabel.setText(d)
        elif k=='appLabel':self.appLabel.setText(d)
        elif k=='appUpdate':self.showUpdateDialog(d)
        elif k=='installerReady':
            try:
                subprocess.Popen(updater.installer_launch_command(d),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            except Exception as e:
                return self.note(t('المثبت اتنزّل واتحقق منه لكن مقدرتش أشغّله. شغّله بنفسك من: ','Installer downloaded and verified but could not start. Run it yourself from: ')+d)
            self.note(t('هيقفل البرنامج ويشتغل المثبت…','Closing the app and starting the installer…'))
            self.quitApp()
        elif k=='engineRetry':
            self.updating=False
            job_id,ok,info=d
            j=self.jobs.get(job_id)
            if j is not None and j['state']!=3:
                if ok:
                    j.update(state=0,at=time.time(),tries=0,detail=t('اتحدّث محرك التحميل إلى ','Engine updated to ')+str(info)+t(' — إعادة المحاولة…',' — retrying…'))
                    self.note(j['detail'])
                else:
                    summary=failure(j.get('error',''),ar)[0]
                    j.update(state=4,detail=summary+t(' وتحديث المحرك التلقائي فشل، جرّب «تحديث / إصلاح المحرك» من الإعدادات.',' Automatic engine update also failed; try Update / repair engine in Settings.'))
                    self.tray.showMessage(t('تعذّر التحميل','Failed'),j['detail'])
                    if j.get('remote'):self.notifyBot('تعذّر التحميل ❌ '+j['detail'])
                self.save(job_id)
                self.refresh()
        else:
            if d not in self.jobs:return
            j=self.jobs[d]
            value=event[2]
            gen=event[3] if len(event)>3 else None
            handle=self.active.get(d)
            if gen is not None and (handle is None or handle[2]!=gen):
                return
            if k=='end':
                self.active.pop(d,None)
                if j['state']==1:
                    if value and self.autoEngine.isChecked() and not j.get('engineRetried') and not self.updating and updater.needs_engine_update(value):
                        j['engineRetried']=True
                        j['error']=value
                        j['state']=0
                        j['at']=time.time()+3600
                        j['detail']=t('الموقع اتغير على الأرجح — بحدّث محرك التحميل وأعيد المحاولة مرة…','The site likely changed — updating the download engine and retrying once…')
                        self.updating=True
                        self.note(j['detail'])
                        background(self.engineRetry,d)
                    elif value:
                        summary,retry=failure(value,ar)
                        j['error']=value
                        j['tries']+=1
                        j['state']=4 if not retry or j['tries']>=3 else 0
                        j['detail']=summary
                        if j['state']==0:
                            j['at']=time.time()+20*j['tries']
                            j['detail']+=t(f" إعادة تلقائية ({j['tries']}/3) بعد {20*j['tries']} ثانية.",f" Retrying ({j['tries']}/3) in {20*j['tries']}s.")
                        else:
                            self.tray.showMessage(t('تعذّر التحميل','Failed'),summary)
                            if j.get('remote'):self.notifyBot('تعذّر التحميل ❌ '+summary)
                    else:
                        partial=j.get('partial','')
                        if partial:
                            # Partial is resumable, not done: keep it in the
                            # queue as failed so Resume can fetch the rest.
                            j.update(state=4,error=partial,detail=t('اكتمل جزئيًا — ','Completed partially — ')+failure(partial,ar)[0]+t(' دوس استكمال لإكمال الباقي.',' Press Resume to fetch the rest.'))
                            self.tray.showMessage(t('اكتمل جزئيًا','Partially completed'),j['title'])
                            if j.get('remote'):self.notifyBot('اكتمل التحميل جزئيًا ⚠️ اللي اتحمّل موجود على اللاب. دوس «استكمال» في البرنامج لإكمال الباقي، وبعدها هبعتلك الملف هنا.')
                        else:
                            detail=('100%' if not j.get('silent') else t('100% • فيديو بلا مسار صوت','100% • No audio track'))
                            j.update(state=3,error='',detail=detail)
                            if getattr(self,'notifyDone',None) is None or self.notifyDone.isChecked():
                                self.tray.showMessage(t('اكتمل التحميل','Completed'),j['title'])
                            if j.get('remote'):self.deliverBot(j)
                self.save(d)
                self.refresh()
            elif j['state']==1:
                if k=='progress':
                    j['speed']=value.get('speed','');j['eta']=value.get('eta','')
                    m=re.match(r'([\d.]+)\s*(KiB|MiB|GiB|KB|MB|GB)',value.get('size',''))
                    if m:j['size']=int(float(m.group(1))*{'KiB':1024,'MiB':1048576,'GiB':1073741824,'KB':1000,'MB':1000000,'GB':1000000000}[m.group(2)])
                elif k=='partial':j['partial']=value
                elif k=='playlist':j['playlist']=value
                elif k=='file':
                    j['file']=value
                    if value not in j.setdefault('files',[]):j['files'].append(value)
                    if self.drive.isChecked():self.queueUpload(value)
                else:j[k]=value
    def queueUpload(self,path):
        import queue as queue_module
        if self.uploadQueue is None:
            self.uploadQueue=queue_module.Queue()
            def worker():
                while True:
                    item=self.uploadQueue.get()
                    try:upload(item)
                    except Exception as e:self.eventData.emit(('error',str(e)))
                    finally:
                        self.uploading.discard(item)
                        self.uploadQueue.task_done()
            background(worker)
        if path in getattr(self,'uploading',set()):return
        self.uploading=getattr(self,'uploading',set())|{path}
        self.uploadQueue.put(path)
    def save(self,i,commit=True):
        try:
            self.db.execute('insert or replace into jobs values(?,?)',(i,json.dumps(self.jobs[i])))
            if commit:self.db.commit()
        except sqlite3.Error:
            try:self.db.rollback()
            except Exception:pass
    def add(self,best=False,remote=None):
        remote_opts={}
        if isinstance(remote,dict):
            remote_opts=dict(fmt=remote.get('fmt','MP4'),height=safe_int(remote.get('height'),0,0,4320))
            remote=remote.get('url')
        lines=[remote] if remote else [x.strip() for x in self.urls.toPlainText().splitlines() if x.strip()]
        invalid=[x for x in lines if not valid(x)]
        lines=[x for x in lines if valid(x)]
        if not lines:return self.note(t('تحقق من الروابط','Check URLs'))
        items='' if remote else self.items.text().strip()
        clip='' if remote else (normalize_clip(self.clip.text().strip()) or clip_from_fields(self.clipStart.text(),self.clipEnd.text()))
        if (self.clipStart.text().strip() or self.clipEnd.text().strip() or self.clip.text().strip()) and not remote and not clip:
            return self.note(t('صيغة المقطع: 01:20 إلى 03:45','Clip format: 01:20 to 03:45'))
        if items and not re.fullmatch(r'[1-9]\d*(?:-[1-9]\d*)?(?:,[1-9]\d*(?:-[1-9]\d*)?)*',items):return self.note('1,3-6')
        if clip and (not re.fullmatch(r'\d\d:[0-5]\d:[0-5]\d-\d\d:[0-5]\d:[0-5]\d',clip) or clip[:8]>=clip[9:]):return self.note('00:00:10-00:01:30')
        # MP4 is the basic format everywhere (bot and manual Best
        # quality included); H.264/AAC is preferred in engine.command
        # so files play in Telegram/iPhone. Height 0 = best available.
        lang=['','ar','en','both'][self.subsLang.currentIndex()] if not remote else ''
        o=dict(dir=self.dest.text(),group=self.group.currentIndex(),rate=self.rate.value(),cookies=['','chrome','edge','firefox'][self.cookies.currentIndex()],fmt=remote_opts.get('fmt','MP4') if remote else ('MP4' if best else self.fmt.currentText()),height=remote_opts.get('height',0) if remote else (0 if best or not self.quality.currentIndex() else int(self.quality.currentText()[:-1])),subs=bool(lang) and not remote,thumb=(self.thumb.isChecked() or self.thumbOnly.isChecked()) and not remote,all=bool(not remote and (self.play.isChecked() or items)),items=items,clip=clip,insecure=False,subsLang=lang,cookiesFile=self.cookiesFile.text().strip(),channel=False,channelLimit=self.channelLimit.value(),thumbOnly=self.thumbOnly.isChecked() and not remote,embedSubs=True)
        if o['thumbOnly']:o['fmt']='Thumb'
        if o['fmt'] in ('MP3','WAV','Photos'):o['height']=0
        if o['fmt']=='Photos' and (clip or items or o['all']):
            return self.note(t('ألغِ القص واختيار القائمة عند تحميل الصور','Clear clip and playlist options for photos'))
        added=0
        duplicate=[]
        opt_keys=('fmt','clip','items','all','height','subs','thumb','dir','group','rate','cookies','insecure')
        existing={(identity(j['url'],j['opts']['all']),tuple(j['opts'].get(k) for k in opt_keys)) for j in self.jobs.values() if j['state']!=3 or Path(j['file']).is_file()}
        # Same link already queued, running or paused (not finished/failed).
        active_ids={identity(j['url'],j['opts']['all']) for j in self.jobs.values() if j['state'] in (0,1,2)}
        active_dup=[]
        next_id=max(self.jobs,default=0)+1
        for u in lines:
            job_opts=dict(o)
            if o['fmt'] not in ('Photos','Thumb') and is_playlist_url(u):job_opts['all']=True
            if o['fmt'] not in ('Photos','Thumb') and is_channel_url(u):
                job_opts['all']=True
                job_opts['channel']=True
                job_opts['channelLimit']=self.channelLimit.value()
            key=(identity(u,job_opts['all']),tuple(job_opts[k] for k in opt_keys))
            if key[0] in active_ids:
                active_dup.append(u)
                duplicate.append(u)
                continue
            if key in existing:
                duplicate.append(u)
                continue
            existing.add(key)
            active_ids.add(key[0])
            i=next_id;next_id+=1
            self.jobs[i]=dict(url=u,opts=job_opts,title=u,state=0,at=self.when.dateTime().toSecsSinceEpoch() if self.scheduled.isChecked() and not remote else time.time(),detail='',file='',files=[],remote=bool(remote),tries=0,error='',partial='',silent=False,size=0,speed='',eta='')
            self.save(i,commit=False)
            added+=1
        if added:self.db.commit()
        self.refresh()
        if not remote:
            if added:
                self.urls.setPlainText('\n'.join(invalid))
                self.page(1)
            message=t('تمت الإضافة','Added')+f' {added}'
            if active_dup:message+=t(' • الرابط موجود بالفعل في قائمة التحميل ولم يُضف مرة أخرى ',' • Already in the download queue, not added again ')+f'({len(active_dup)})'
            if len(duplicate)>len(active_dup):message+=t(' • مكرر ',' • Duplicates ')+str(len(duplicate)-len(active_dup))
            if invalid:message+=t(' • روابط غير صالحة بقيت في الإدخال ',' • Invalid links left in input ')+str(len(invalid))
            self.note(message)
        return added
    def botAction(self,action):
        kind=action.get('type')
        if kind=='help':return self.notifyBot(BOT_HELP)
        if kind=='status':
            counts={}
            for j in self.jobs.values():counts[j['state']]=counts.get(j['state'],0)+1
            lines=['حالة التحميلات:']
            for state in range(5):
                if counts.get(state):lines.append(f"{states[state]}: {counts[state]}")
            active=[j for j in self.jobs.values() if j['state']==1]
            for j in active[:5]:lines.append('⬇️ '+j['title'][:60]+' — '+str(j['detail']))
            if len(lines)==1:lines.append('مفيش تحميلات لسه. ابعت رابط وأنا أبدأ.')
            return self.notifyBot('\n'.join(lines))
        if kind=='cancel':
            candidates=[i for i,j in self.jobs.items() if j.get('remote') and j['state'] in (0,1)]
            if not candidates:return self.notifyBot('مفيش تحميل من البوت شغال أو مستني عشان ألغيه.')
            i=max(candidates)
            self.pauseJob(i)
            self.refresh()
            return self.notifyBot('اتلغى آخر تحميل من البوت ⏸️ تقدر تستكمله من البرنامج لو عايز.')
        if kind=='url':
            if self.add(True,action):
                label={'MP3':'صوت MP3','Photos':'صور'}.get(action.get('fmt'),'فيديو MP4')
                if action.get('height'):label+=f" لحد {action['height']}p"
                self.notifyBot(f'وصل الرابط ✅ بدأ تحميل {label} على اللاب، وهبعتلك الملف هنا لما يخلص (لو حجمه لحد 50 MB).')
            else:
                self.notifyBot('الرابط ده موجود أصلًا في قائمة التحميل بنفس الخيارات، مش هضيفه تاني.')
    def notifyBot(self,text):
        # Status messages only for bot jobs, and only while Telegram is
        # enabled; a missing/deleted token makes send_message a no-op.
        if not self.bot.isChecked():return
        uid=str(get('uid','') or '')
        def run():
            try:send_message(uid,text)
            except Exception:pass
        background(run)
    def deliverBot(self,j):
        if not self.bot.isChecked():return
        uid=str(get('uid','') or '')
        paths=list(j.get('files') or ([j['file']] if j.get('file') else []))
        title=j.get('title','')
        background(lambda:telegram_result(uid,paths,title))
    def tick(self):
        if self.bot.isChecked() and not self.polling and time.time()>self.nextPoll:
            self.polling=True
            uid,off=str(get('uid','') or ''),safe_int(get('offset',0),0,0)
            background(self.pollBot,uid,off)
        if not self.updating:
            for i in sorted(self.jobs):
                if len(self.active)>=self.limit.value():break
                j=self.jobs[i]
                if j['state']==0 and j['at']<=time.time() and i not in self.active:
                    j.update(state=1,detail=t('جارٍ الاتصال…','Connecting…'),silent=False,error='',partial='')
                    self.save(i)
                    self.runSeq+=1
                    handle=self.active[i]=[None,False,self.runSeq]
                    background(self.download,i,j,handle)
        if self.active and time.time()-getattr(self,'lastTickRefresh',0)>1.6:
            self.lastTickRefresh=time.time()
            self.refresh('tick')
        self.maybeFinishQueue()
    def pollBot(self,uid,off):
        try:self.eventData.emit(('bot',messages(uid,off)))
        except Exception as e:self.eventData.emit(('boterr',str(e)))
    def download(self,i,j,handle):
        gen=handle[2]
        def emit(kind,value):
            self.eventData.emit((kind,i,value,gen))
        error=''
        try:
            check_folder(j['opts']['dir'])
            photos=j['opts']['fmt']=='Photos'
            thumb=j['opts'].get('thumbOnly') or j['opts']['fmt']=='Thumb'
            folder=Path(j['opts']['dir'])/'Photos'/str(i) if photos else None
            if photos:folder.mkdir(parents=True,exist_ok=True)
            destination=folder if photos else j['opts']['dir']
            variants=[0] if photos else download_variants(j['url'],j['opts'].get('cookies',''))
            found=False
            emitted=set()
            def accept(path):
                nonlocal found
                found=True
                if path not in emitted:
                    emitted.add(path)
                    emit('file',path)
            def verify(path):
                if photos or thumb:
                    from PIL import Image
                    with Image.open(path) as image:image.verify()
                    return True
                return verify_media(path,j['opts']['fmt'])
            # A finished file from an earlier attempt: accept it without
            # re-downloading; a corrupt one is moved aside so the fresh
            # download is not blocked by --no-overwrites forever.
            if not photos and not thumb and not j['opts']['all']:
                for path in existing_outputs(destination,j['url'],j['opts']):
                    try:
                        if not verify(path):emit('silent',True)
                    except Exception:
                        try:Path(path).replace(Path(path).with_name(Path(path).name+'.bad-'+time.strftime('%H%M%S')))
                        except OSError:pass
                        continue
                    accept(path)
                if found:
                    emit('end','')
                    return
            before=set()
            if photos:
                before={str(x) for x in folder.rglob('*') if x.is_file()}
            for variant in variants:
                if handle[1] or found:break
                logs=deque(maxlen=40)
                bad=[]
                code=1
                restarted=False
                while True:
                    if photos:
                        args=[sys.executable]+([] if getattr(sys,'frozen',False) else [__file__])
                        args+=['--photos',str(folder),j['url']]
                        if j['opts'].get('cookies'):args.append(j['opts']['cookies'])
                    else:args=command(j['url'],j['opts'],variant)
                    if variant:emit('detail',t('جارٍ تجربة طريقة اتصال بديلة…','Trying an alternate connection method…'))
                    proc=handle[0]=launch(args)
                    if handle[1]:stop(proc)
                    import queue as queue_module
                    lines=queue_module.Queue()
                    def reader(proc=proc,lines=lines):
                        try:
                            for line in proc.stdout:lines.put(line)
                        except Exception:pass
                        lines.put(None)
                    background(reader)
                    last_activity=time.time()
                    merging=False
                    while True:
                        try:line=lines.get(timeout=5)
                        except queue_module.Empty:
                            if handle[1]:
                                stop(proc)
                                continue
                            # Stall watchdog: no output at all for 3
                            # minutes means a hung connection/ffmpeg,
                            # not a slow download (progress lines flow).
                            if time.time()-last_activity>(900 if merging else 180) and proc.poll() is None:
                                logs.append('ERROR: Download stalled: no progress output for 180 seconds (timed out)')
                                stop(proc)
                            continue
                        if line is None:break
                        last_activity=time.time()
                        tag,_,v=line.strip().partition(' ')
                        if tag=='PROG':
                            prog=parse_progress(v.replace('N/A',''))
                            emit('progress',prog)
                            bits=[prog['percent']]
                            if prog['speed']:bits.append(prog['speed'])
                            if prog['eta']:bits.append(t('متبقي ','ETA ')+prog['eta'])
                            emit('detail',' • '.join(x for x in bits if x))
                        elif tag=='NAME':emit('title',v)
                        elif tag=='FILE':
                            emit('detail',t('جارٍ فحص الملف…','Checking file…'))
                            try:
                                path=checked_output(v,destination,'Thumb' if thumb else j['opts']['fmt'])
                                if not verify(path):emit('silent',True)
                            except Exception as err:
                                bad.append(str(err))
                                continue
                            accept(path)
                        elif line.strip():
                            logs.append(line.strip())
                            counter=playlist_counter(line) if not photos else None
                            if tag=='PL':counter=playlist_counter('PL '+v)
                            if counter:emit('playlist',f'{counter[0]} / {counter[1]}')
                            if re.search(r'\[Merger\]|\[ExtractAudio\]|\[VideoConvertor\]|Merging formats|Deleting original',line):
                                merging=True
                                emit('detail',t('جارٍ دمج الصوت والصورة…','Merging audio and video…'))
                    code=proc.wait()
                    # HTTP 416: the .part file no longer matches the
                    # source; discard it and restart this variant once.
                    if not found and not restarted and not handle[1] and re.search(r'http error 416|requested range not satisfiable',error_lines(logs),re.I):
                        restarted=True
                        root=Path(destination)
                        for part in root.rglob('*'+output_key(j['url'],j['opts'])+'*.part'):
                            try:part.unlink()
                            except OSError:pass
                        logs.clear();bad=[]
                        continue
                    break
                if photos:
                    log=folder/'photos.log'
                    if log.is_file():logs.extend(log.read_text(encoding='utf8',errors='replace').splitlines()[-40:])
                    for candidate in folder.rglob('*'):
                        if candidate.is_file() and candidate.suffix.lower() in IMAGE_EXTENSIONS:
                            if code and str(candidate) in before:continue
                            try:
                                path=checked_output(candidate,folder,'Photos')
                                verify(path)
                            except Exception as err:
                                bad.append(str(err))
                                continue
                            accept(path)
                elif not found:
                    for path in existing_outputs(destination,j['url'],j['opts']):
                        try:
                            if not verify(path):emit('silent',True)
                        except Exception as err:
                            bad.append(str(err))
                            continue
                        accept(path)
                if found:
                    partial=error_lines(logs) if code else ''
                    if bad:partial=(partial+'\n' if partial else '')+'\n'.join(bad[-3:])
                    if partial and (code or bad):emit('partial',partial)
                    error=''
                    break
                error=bad[-1] if bad and not logs else (error_lines(logs) or 'No media')
                # Only site-block / network failures are worth another
                # connection method; login, format, disk etc. would repeat.
                if handle[1] or not re.search(r'403|412|cloudflare|blocked|captcha|unexpected response|unable to (?:extract|download)|timed out|timeout|connection|impersonate|fresh cookies|sign in|ssl|certificate|handshake',error,re.I):break
        except Exception as e:error=str(e)
        emit('end',error)
    def rowMenu(self,table,pos):
        index=table.indexAt(pos)
        if not index.isValid() or index.row()>=len(getattr(table,'ids',[])):return
        if not table.selectionModel().isRowSelected(index.row(),QModelIndex()):
            table.clearSelection()
            table.selectionModel().select(table.model().index(index.row(),0),QItemSelectionModel.ClearAndSelect|QItemSelectionModel.Rows)
            table.setCurrentCell(index.row(),0)
        i=table.ids[index.row()]
        j=self.jobs.get(i)
        if j is None:return
        menu=QMenu(table)
        menu.setAttribute(Qt.WA_TranslucentBackground)
        menu.setLayoutDirection(Qt.RightToLeft if ar else Qt.LeftToRight)
        file=Path(j['file']) if j.get('file') else None
        has_file=bool(file and file.is_file())
        folder=file.parent if has_file else Path(j['opts']['dir'])
        a_open=menu.addAction(t('فتح الملف','Open file'))
        a_open.setEnabled(has_file)
        a_folder=menu.addAction(t('فتح المجلد','Open folder'))
        a_folder.setEnabled(has_file or folder.is_dir())
        a_copy=menu.addAction(t('نسخ الرابط','Copy URL'))
        a_audio=menu.addAction(t('استخراج الصوت MP3','Extract MP3 audio'))
        a_compress=menu.addAction(t('ضغط الفيديو','Compress video'))
        video_ok=has_file and is_video_file(file)
        a_audio.setEnabled(video_ok)
        a_compress.setEnabled(video_ok)
        menu.addSeparator()
        a_delete=menu.addAction(t('حذف','Delete'))
        rows=[r.row() for r in table.selectionModel().selectedRows() if r.row()<len(table.ids)]
        a_delete.setEnabled(any(table.ids[r] in self.jobs and self.jobs[table.ids[r]]['state']!=1 and table.ids[r] not in self.active for r in rows))
        chosen=menu.exec(table.viewport().mapToGlobal(pos))
        if chosen is a_open:self.action(table,'open')
        elif chosen is a_folder:
            target=folder
            if target.exists():QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
            else:self.note(t('المجلد غير موجود','Folder not found'))
        elif chosen is a_copy:
            QApplication.clipboard().setText(j['url'])
            self.note(t('اتنسخ الرابط','URL copied'))
        elif chosen is a_audio:self.runFfmpegTool(file,'audio')
        elif chosen is a_compress:self.runFfmpegTool(file,'compress')
        elif chosen is a_delete:self.deleteSelected(table)
    def resetOrAdd(self,table):
        for w,search,filt,sort in self.views:
            if w is table:
                if search.text() or filt.currentIndex():
                    search.clear()
                    filt.setCurrentIndex(0)
                else:
                    self.page(0)
                    self.urls.setFocus()
    def controls(self,table):
        selected=table.selectionModel().selectedRows()
        j=self.jobs[table.ids[selected[0].row()]] if selected and selected[0].row()<len(table.ids) else None
        rows=[r.row() for r in table.selectionModel().selectedRows() if r.row()<len(getattr(table,'ids',[]))]
        deletable=any(table.ids[r] in self.jobs and self.jobs[table.ids[r]]['state']!=1 and table.ids[r] not in self.active for r in rows)
        enabled={'pause':j and j['state'] in (0,1),'resume':j and j['state'] in (2,4),'open':j and j['file'],'folder':j,'details':j,'delete':deletable}
        for b,k in zip(table.controls,table.actions):
            b.setEnabled(bool(enabled[k]))
        if hasattr(table,'bulkControls'):
            table.bulkControls[0].setEnabled(any(x['state'] in (3,4) for x in self.jobs.values()))
        if hasattr(table,'allControls'):
            table.allControls[0].setEnabled(any(x['state'] in (0,1) for x in self.jobs.values()))
            table.allControls[1].setEnabled(any(x['state'] in (2,4) for x in self.jobs.values()))
    def refresh(self,*args):
        self.count.setText(t('قيد التنفيذ','Running')+f'   {len(self.active)} '+t('من','of')+f' {self.limit.value()}')
        current=self.stack.currentIndex() if hasattr(self,'stack') else 1
        for idx,(table,search,filt,sort) in enumerate(self.views):
            # Queue is page 1, history page 2; a hidden table does not
            # need rebuilding on every progress tick.
            if args and current!=idx+1:continue
            ids=filter_sort_jobs(self.jobs,search.text(),None if not filt.currentIndex() else filt.currentIndex()-1,('newest','oldest','title','state')[sort.currentIndex()],queue_only=not idx)
            table.empty.setVisible(not ids)
            if not ids:
                filtered=search.text() or filt.currentIndex()
                table.emptyText.setText(t('لا توجد نتائج مطابقة','No matching downloads') if filtered else (t('السجل فارغ','No history yet') if idx else t('لا توجد تحميلات حاليًا','No downloads in the queue')))
                table.emptyButton.setText(t('مسح الفلاتر','Clear filters') if filtered else t('تحميل جديد','New download'))
            if getattr(table,'ids',None)!=ids:
                selected=table.selectionModel().selectedRows()
                keep=[table.ids[r.row()] for r in selected if getattr(table,'ids',None) and r.row()<len(table.ids)]
                table.ids=ids
                table.setRowCount(len(ids))
                table.clearSelection()
                for job_id in keep:
                    if job_id in ids:table.selectRow(ids.index(job_id))
            for r,i in enumerate(ids):
                j=self.jobs[i]
                size=j.get('size') or 0
                if not size and j['state']==3 and j.get('file'):
                    try:size=j['size']=Path(j['file']).stat().st_size
                    except OSError:size=0
                progress=j['detail']
                if (j.get('opts') or {}).get('all') and j.get('playlist'):
                    progress=j['playlist']+((' • '+progress) if progress else '')
                stamp=time.localtime(j['at'])
                when=time.strftime('%Y-%m-%d',stamp)+'\n'+time.strftime('%H:%M',stamp)
                missing=job_file_missing(j)
                state_text=t('الملف غير موجود','File missing') if missing else states[j['state']]
                state_role=5 if missing else j['state']
                title=j['title']
                if idx:
                    values=['',title,state_text,sizes(size) if not missing else '—',when]
                else:
                    values=[title,states[j['state']],progress,sizes(size),time.strftime('%Y-%m-%d %H:%M',stamp)]
                for c,x in enumerate(values):
                    item=table.item(r,c)
                    if item is None:item=QTableWidgetItem();table.setItem(r,c,item)
                    if item.text()!=x:item.setText(x);item.setToolTip(x)
                    role_col=2 if idx else 1
                    if c==role_col and item.data(Qt.UserRole)!=(state_role if idx else j['state']):
                        item.setData(Qt.UserRole,state_role if idx else j['state'])
                    if idx and c==0:
                        item.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable|Qt.ItemIsUserCheckable)
                        item.setCheckState(Qt.Checked if table.selectionModel().isRowSelected(r,QModelIndex()) else Qt.Unchecked)
                    if c:item.setTextAlignment(Qt.AlignCenter)
            if idx and hasattr(self,'historyCount'):
                self.historyCount.setText(t(f'{len(ids)} عناصر',f'{len(ids)} items'))
            if idx and hasattr(table,'deleteButton'):
                n=len(table.selectionModel().selectedRows())
                table.deleteButton.setText(t(f'حذف ({n})',f'Delete ({n})') if n else t('حذف','Delete'))
            self.controls(table)
    def pauseJob(self,i,commit=True):
        j=self.jobs[i]
        if j['state'] not in (0,1):return False
        j['state']=2
        if i in self.active:
            handle=self.active[i]
            handle[1]=True
            background(stop,handle[0])
        self.save(i,commit=commit)
        return True
    def pauseAll(self):
        changed=0
        for i in list(self.jobs):
            if self.pauseJob(i,commit=False):changed+=1
        if changed:self.db.commit()
        if changed:self.note(t('تم إيقاف الكل','Paused all')+f' ({changed})')
        self.refresh()
    def resumeAll(self):
        changed=0
        for i,j in list(self.jobs.items()):
            if j['state'] in (2,4) and i not in self.active:
                j.update(state=0,at=time.time(),tries=0)
                self.save(i,commit=False)
                changed+=1
        if changed:self.db.commit()
        if changed:self.note(t('تم استكمال الكل','Resumed all')+f' ({changed})')
        self.refresh()
    def deleteSelected(self,table):
        rows=table.selectionModel().selectedRows()
        ids=[table.ids[r.row()] for r in rows if r.row()<len(getattr(table,'ids',[])) and table.ids[r.row()] in self.jobs and self.jobs[table.ids[r.row()]]['state']!=1 and table.ids[r.row()] not in self.active]
        for i in ids:
            del self.jobs[i]
            self.db.execute('delete from jobs where id=?',(i,))
        if ids:
            self.db.commit()
            self.note(t('اتحذف من القائمة','Deleted from list')+f' ({len(ids)})')
        self.refresh()
    def clearFinished(self):
        ids=[i for i,j in self.jobs.items() if j['state'] in (3,4) and i not in self.active]
        for i in ids:
            del self.jobs[i]
            self.db.execute('delete from jobs where id=?',(i,))
        if ids:
            self.db.commit()
            self.note(t('اتنظفت القائمة','List cleaned')+f' ({len(ids)})')
        self.refresh()
    def action(self,table,k):
        if isinstance(k,int):k=('pause','resume','open','folder','details','delete')[k]
        if not table.selectedItems():return self.note(t('اختر مهمة','Select a job'))
        i=table.ids[table.selectedItems()[0].row()]
        j=self.jobs[i]
        if k=='pause':
            self.pauseJob(i)
        elif k=='resume' and i in self.active:return self.note(t('المهمة لسه بتقف، استنى ثواني وجرّب الاستكمال تاني','The job is still stopping; wait a few seconds and resume again'))
        elif k=='resume' and j['state']!=3:j.update(state=0,tries=0,at=time.time())
        elif k in ('open','folder'):
            p=Path(j['file'] or j['opts']['dir'])
            if k=='folder' and p.is_file():p=p.parent
            if k=='open' and (not p.is_file() or p.suffix.lower() not in ('.mkv','.mp4','.webm','.mp3','.wav','.jpg','.jpeg','.png','.webp','.gif','.avif')):return self.note('—')
            if p.exists():QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
        elif k=='delete':
            if j['state']==1 or i in self.active:return self.note(t('أوقف المهمة واستنى لما تقف خالص الأول','Pause the job and wait for it to stop first'))
            return self.deleteSelected(table)
        elif k=='details':
            box=QMessageBox(self)
            box.setTextFormat(Qt.PlainText)
            box.setText('\n'.join([j['url'],j['file'],j['detail'],j.get('error','')]))
            box.exec()
        self.save(i)
        self.refresh()
    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
    def quitApp(self):
        self.timer.stop()
        threads=[]
        for p in list(self.active.values()):
            p[1]=True
            thread=threading.Thread(target=stop,args=(p[0],),daemon=True)
            thread.start()
            threads.append(thread)
        for thread in threads:thread.join(timeout=3)
        if getattr(self,'bridge',None):self.bridge.stop()
        self.tray.hide()
        prefs.sync()
        app.quit()
    def closeEvent(self,e):
        tray_ok=self.tray.isSystemTrayAvailable()
        stay=self.hideTray.isChecked() or bool(self.active) or self.monitor.isChecked()
        if stay and tray_ok:e.ignore();self.hide()
        else:self.quitApp()
win=Window()
win.show()
if '--smoke' in sys.argv and os.getenv('ULTRA_DATA'):
    win.dest.setText(str(DATA/'output'))
    def smoke():
        win.urls.setPlainText('bad')
        win.add()
        assert not win.jobs
        win.urls.setPlainText(sys.argv[-1])
        win.add(True)
        def verify():
            j=next(iter(win.jobs.values()))
            if j['state'] in (3,4):
                (DATA/'result.json').write_text(json.dumps(j))
                win.quitApp()
            else:QTimer.singleShot(500,verify)
        verify()
    QTimer.singleShot(300,smoke)
sys.exit(app.exec())
