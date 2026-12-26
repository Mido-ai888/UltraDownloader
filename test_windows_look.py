import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
from PySide6.QtWidgets import QApplication,QMainWindow,QWidget,QHBoxLayout,QDateTimeEdit,QCalendarWidget
from PySide6.QtCore import Qt,QDate,QDateTime,QTime,QLocale
from PySide6.QtTest import QTest
import appearance as style

app=QApplication.instance() or QApplication([])
style.typography(app,Path('.'),True)
# Fusion is forced, not the Windows native style.
assert 'fusion' in app.style().objectName().lower(),app.style().objectName()

win=QMainWindow();win.resize(900,600)
page=QWidget(win);win.setCentralWidget(page)
row=QHBoxLayout(page)
sched=style.Switch('جدولة');sched.setChecked(True)
sched.setLayoutDirection(Qt.RightToLeft)
field=QDateTimeEdit(QDateTime(QDate(2026,12,25),QTime(14,2)))
field.setCalendarPopup(True)
field.setDisplayFormat('yyyy-MM-dd HH:mm')
style.style_calendar(field,True)
row.addWidget(sched);row.addWidget(field,1)
win.show();app.processEvents()

# Switch keeps its natural width in a stretched row: no long frame.
assert sched.width()==sched.sizeHint().width(),(sched.width(),sched.sizeHint())
assert sched.width()<220,sched.width()
assert field.width()>sched.width()

cal=field.calendarWidget()
assert isinstance(cal,QCalendarWidget)
field.setDateTime(QDateTime(QDate(2026,12,25),QTime(14,2)))
assert field.dateTime().date()==QDate(2026,12,25)
# Arabic locale on the calendar used by the Arabic UI.
assert cal.locale().language()==QLocale.Language.Arabic or 'ar' in cal.locale().name().lower()
assert field.text().startswith('2026-12-25')

# English field uses an English locale.
en=QDateTimeEdit(QDateTime(QDate(2026,12,25),QTime(9,30)))
en.setCalendarPopup(True)
style.style_calendar(en,False)
assert en.calendarWidget().locale().language()!=QLocale.Language.Arabic

print('Windows-look checks passed')
