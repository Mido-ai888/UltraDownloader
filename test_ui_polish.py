import os, tempfile
from pathlib import Path
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
os.environ['ULTRA_DATA'] = tempfile.mkdtemp(prefix='ultra-ui-')
exec(Path('main.py').read_text(encoding='utf8').split("if '--smoke'")[0])
from PySide6.QtTest import QTest
assert [win.fmt.itemText(i) for i in range(win.fmt.count())][0] == 'MP4'
assert win.fmt.currentText() == 'MP4'
win.more.setChecked(True)
QTest.qWait(200)
for dark in (False, True):
    win.dark.setChecked(dark)
    QTest.qWait(200)
    win.fmt.showPopup(); QTest.qWait(150)
    pop = win.fmt.view()
    img = pop.grab().toImage()
    for x,y in ((0,0),(img.width()-1,0),(0,img.height()-1),(img.width()-1,img.height()-1)):
        assert img.pixelColor(x,y).alpha() == 0, (dark, x, y, img.pixelColor(x,y).getRgb())
    center = img.pixelColor(img.width()//2, img.height()//2)
    if dark:
        assert center.lightness() < 80, center.getRgb()
    else:
        assert center.lightness() > 200, center.getRgb()
    win.fmt.hidePopup(); QTest.qWait(80)
    dt = win.when
    QTest.mouseClick(dt, Qt.LeftButton, Qt.NoModifier, QPoint(dt.width()-18, dt.height()//2))
    QTest.qWait(200)
    calpop = dt.calendarWidget().window()
    assert calpop.isVisible()
    img = calpop.grab().toImage()
    for x,y in ((0,0),(img.width()-1,0),(0,img.height()-1),(img.width()-1,img.height()-1)):
        assert img.pixelColor(x,y).alpha() == 0, ('cal', dark, x, y, img.pixelColor(x,y).getRgb())
    assert not calpop.mask().isEmpty()
    calpop.hide(); QTest.qWait(80)
print('UI format, dropdown and calendar corner checks passed')
win.quitApp()
