"""Visual playlist picker matching the v1.3.0 mockup."""
from PySide6.QtWidgets import *
from PySide6.QtCore import *
from PySide6.QtGui import *


class PlaylistPicker(QDialog):
    def __init__(self, listing, ar=True, fmt='MP4', quality='Best', parent=None):
        super().__init__(parent)
        self.ar=ar
        self.listing=listing or {}
        self.entries=list(self.listing.get('entries') or [])
        self.setWindowTitle(self.t('اختيار فيديوهات البلاى ليست','Choose playlist videos'))
        self.setModal(True)
        self.resize(760,640)
        self.setLayoutDirection(Qt.RightToLeft if ar else Qt.LeftToRight)
        root=QVBoxLayout(self)
        root.setContentsMargins(22,18,22,18)
        root.setSpacing(12)
        head=QHBoxLayout()
        title=QLabel(self.t('اختيار فيديوهات البلاى ليست','Choose playlist videos'))
        title.setObjectName('section')
        close=QPushButton('×')
        close.setFixedSize(36,36)
        close.clicked.connect(self.reject)
        head.addWidget(title,1)
        head.addWidget(close)
        root.addLayout(head)
        meta=QHBoxLayout()
        name=QLabel(str(self.listing.get('title') or ''))
        name.setWordWrap(True)
        name.setObjectName('section')
        badge=QLabel((self.listing.get('extractor') or 'Playlist')+' Playlist')
        badge.setObjectName('resBadge')
        url=QLabel(str(self.listing.get('url') or ''))
        url.setLayoutDirection(Qt.LeftToRight)
        url.setObjectName('hint')
        meta.addWidget(name,1)
        meta.addWidget(badge)
        root.addLayout(meta)
        root.addWidget(url)
        self.search=QLineEdit()
        self.search.setPlaceholderText(self.t('ابحث داخل البلاى ليست...','Search this playlist...'))
        self.search.setClearButtonEnabled(True)
        root.addWidget(self.search)
        pills=QHBoxLayout()
        self.selectAll=QPushButton(self.t('تحديد الكل','Select all'))
        self.selectNone=QPushButton(self.t('إلغاء التحديد','Select none'))
        self.selectRange=QPushButton(self.t('اختيار نطاق','Select range'))
        for b in (self.selectAll,self.selectNone,self.selectRange):
            b.setCursor(Qt.PointingHandCursor)
            pills.addWidget(b)
        pills.addStretch()
        root.addLayout(pills)
        self.list=QListWidget()
        self.list.setSpacing(6)
        self.list.setSelectionMode(QAbstractItemView.NoSelection)
        root.addWidget(self.list,1)
        foot=QHBoxLayout()
        self.summary=QLabel()
        self.summary.setObjectName('hint')
        cancel=QPushButton(self.t('إلغاء','Cancel'))
        cancel.clicked.connect(self.reject)
        self.download=QPushButton()
        self.download.setObjectName('primary')
        self.download.clicked.connect(self.accept)
        foot.addWidget(self.summary,1)
        foot.addWidget(cancel)
        foot.addWidget(self.download)
        root.addLayout(foot)
        self.fmt=fmt
        self.quality=quality
        self.checks=[]
        self._fill()
        self.search.textChanged.connect(self._filter)
        self.selectAll.clicked.connect(lambda:self._set_all(True))
        self.selectNone.clicked.connect(lambda:self._set_all(False))
        self.selectRange.clicked.connect(self._range)
        self._refresh_summary()

    def t(self,a,b):
        return a if self.ar else b

    def _fill(self):
        self.list.clear()
        self.checks=[]
        for entry in self.entries:
            item=QListWidgetItem()
            item.setSizeHint(QSize(100,78))
            row=QWidget()
            h=QHBoxLayout(row)
            h.setContentsMargins(10,8,10,8)
            box=QCheckBox()
            box.setChecked(True)
            box.stateChanged.connect(self._refresh_summary)
            num=QLabel(f"{int(entry.get('index') or 0):03d}")
            num.setFixedWidth(40)
            thumb=QLabel(entry.get('duration') or '')
            thumb.setFixedSize(92,52)
            thumb.setAlignment(Qt.AlignCenter)
            thumb.setStyleSheet('background:#1d4ed8;color:white;border-radius:10px;')
            title=QLabel(str(entry.get('title') or ''))
            title.setWordWrap(True)
            sub=QLabel(' • '.join(x for x in (entry.get('channel'), self.listing.get('title')) if x))
            sub.setObjectName('hint')
            text=QVBoxLayout()
            text.addWidget(title)
            text.addWidget(sub)
            res=QLabel(entry.get('resolution') or '')
            res.setObjectName('resBadge')
            h.addWidget(box)
            h.addWidget(num)
            h.addWidget(thumb)
            h.addLayout(text,1)
            if entry.get('resolution'):
                h.addWidget(res)
            self.list.addItem(item)
            self.list.setItemWidget(item,row)
            self.checks.append((entry,box,item))

    def _filter(self,text):
        needle=str(text or '').lower()
        for entry,box,item in self.checks:
            item.setHidden(bool(needle) and needle not in str(entry.get('title') or '').lower())

    def _set_all(self,on):
        for entry,box,item in self.checks:
            if not item.isHidden():
                box.setChecked(on)
        self._refresh_summary()

    def _range(self):
        text,ok=QInputDialog.getText(self,self.t('اختيار نطاق','Select range'),self.t('أرقام مثل 1-10','Items such as 1-10'))
        if not ok or not text.strip():
            return
        chosen=set()
        for part in text.replace(' ','').split(','):
            if '-' in part:
                a,b=part.split('-',1)
                if a.isdigit() and b.isdigit():
                    chosen.update(range(int(a),int(b)+1))
            elif part.isdigit():
                chosen.add(int(part))
        for entry,box,item in self.checks:
            box.setChecked(int(entry.get('index') or 0) in chosen)
        self._refresh_summary()

    def selected_indexes(self):
        return [int(entry.get('index') or 0) for entry,box,_ in self.checks if box.isChecked()]

    def items_spec(self):
        indexes=self.selected_indexes()
        if not indexes or len(indexes)==len(self.entries):
            return ''
        return ','.join(str(i) for i in indexes)

    def _refresh_summary(self,*_):
        n=len(self.selected_indexes())
        total=len(self.entries)
        self.summary.setText(self.t(f'تم تحديد {n} من {total} فيديو  •  الصيغة: {self.fmt}  •  الجودة: {self.quality}',
                                    f'{n} of {total} selected  •  Format: {self.fmt}  •  Quality: {self.quality}'))
        self.download.setText(self.t(f'تحميل المحدد ({n})',f'Download selected ({n})'))
        self.download.setEnabled(n>0)
