# -*- coding: utf-8 -*-
"""录像列表、剪辑工作台与录制设置的交互及控件生命周期契约测试。"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO / "code") not in sys.path:
    sys.path.insert(0, str(REPO / "code"))
if str(REPO / "tests") not in sys.path:
    sys.path.insert(0, str(REPO / "tests"))

_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qt_rec_lifecycle_"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EVO_DATA_DIR"] = str(_TMP)

import qt_guard  # noqa: E402, F401

import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QImage, QMouseEvent, QPainter, QPixmap  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QStyleOptionViewItem, QWidget  # noqa: E402

import panel_recordings  # noqa: E402
import qt_rec_edit  # noqa: E402
import qt_rec_settings  # noqa: E402
import qt_recordings  # noqa: E402
import storage  # noqa: E402

_APP = QApplication.instance() or QApplication([])


def _sample_card(stem="2026-12-20_212600"):
    folder = panel_recordings.folder()
    folder.mkdir(parents=True, exist_ok=True)
    mp4 = folder / f"{stem}.mp4"
    mp4.write_bytes(b"\x00" * 1024)
    return {
        "id": stem,
        "group": stem,
        "path": str(mp4),
        "title": "Crypto",
        "subtitle": "排位 · World's Edge · 今天",
        "clock": "4:02",
        "size": 1024,
        "size_text": "1 KB",
        "group_size": 1024,
        "group_size_text": "1 KB",
        "favorite": False,
        "clips": [],
        "events": [],
    }


def _paint_delegate(compact):
    model = qt_recordings.RecordingModel()
    model.set_rows([_sample_card()])
    delegate = qt_recordings.RecordCardDelegate(model)
    delegate.compact = compact
    rect = QRect(0, 0, 520, qt_recordings.REC_COMPACT_H) if compact else QRect(0, 0, qt_recordings.CARD_W, qt_recordings.CARD_H)
    box = rect.toRectF().adjusted(
        qt_recordings.CARD_GAP / 2,
        qt_recordings.CARD_GAP / 2,
        -qt_recordings.CARD_GAP / 2,
        -qt_recordings.CARD_GAP / 2,
    )
    opt = QStyleOptionViewItem()
    opt.rect = rect
    canvas = QPixmap(rect.size())
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    try:
        delegate.paint(painter, opt, model.index(0, 0))
    finally:
        painter.end()
    return delegate, box


def test_delegate_star_hit_rect_card_mode():
    delegate, box = _paint_delegate(compact=False)
    assert delegate._stars[0] == delegate.star_rect(box)
    assert delegate._stars[0] != delegate.more_rect(box)


def test_delegate_star_hit_rect_compact_mode():
    delegate, box = _paint_delegate(compact=True)
    assert delegate._stars[0] == delegate.star_rect(box)
    assert delegate._stars[0] != delegate.more_rect(box)


def test_recordings_delete_confirm_text_not_double_joined(monkeypatch):
    conn = storage.connect(_TMP / "delete_confirm.db")
    page = qt_recordings.RecordingsPage(conn=conn)
    captured = []

    def _fake_exec(box):
        captured.append(box.text())
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "exec", _fake_exec)
    card = _sample_card("2026-12-20_delete_test")
    page._ask_delete([card])
    assert len(captured) == 1
    assert ".mp4（共 " in captured[0]
    assert "会从电脑上删掉，不能恢复。" in captured[0]
    assert "会\n\n从\n\n电\n\n脑" not in captured[0]

    captured.clear()
    page._confirm_delete("删除确认", ["第一段文案", "第二段文案"])
    assert captured == ["第一段文案\n\n第二段文案"]
    page.close()
    conn.close()


def test_recordings_double_click_emits_opened_once():
    conn = storage.connect(_TMP / "double_click.db")
    page = qt_recordings.RecordingsPage(conn=conn)
    card = _sample_card("2026-12-20_dclick_test")
    page.model.set_rows([card])
    page.grid.setVisible(True)
    page.resize(800, 600)
    page.show()
    _APP.processEvents()

    opened = []
    page.opened.connect(opened.append)
    idx = page.model.index(0, 0)
    center = page.grid.visualRect(idx).center()
    for etype in (
        QEvent.Type.MouseButtonPress,
        QEvent.Type.MouseButtonRelease,
        QEvent.Type.MouseButtonDblClick,
        QEvent.Type.MouseButtonRelease,
    ):
        btns = Qt.MouseButton.LeftButton if etype != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton
        ev = QMouseEvent(
            etype,
            QPointF(center),
            QPointF(center),
            Qt.MouseButton.LeftButton,
            btns,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(page.grid.viewport(), ev)
    _APP.processEvents()
    assert opened == [card["id"]]

    page.grid.setCurrentIndex(idx)
    QTest.keyClick(page.grid, Qt.Key.Key_Return)
    _APP.processEvents()
    assert opened == [card["id"], card["id"]]
    page.close()
    conn.close()


def test_recordings_page_stops_timers_on_hide_and_close():
    page = qt_recordings.RecordingsPage(conn=None)
    page.show()
    _APP.processEvents()

    page._spin(True)
    page._note("提示")
    assert page._spin_timer.isActive()
    assert page._note_t.isActive()

    page.hide()
    _APP.processEvents()
    assert not page._spin_timer.isActive()
    assert not page._note_t.isActive()

    page.show()
    page._spin(True)
    page._note("再次提示")
    assert page._spin_timer.isActive()
    assert page._note_t.isActive()

    page.close()
    _APP.processEvents()
    assert not page._spin_timer.isActive()
    assert not page._note_t.isActive()


def test_thumb_ask_run_safe_after_object_deleted(monkeypatch, tmp_path):
    img_path = tmp_path / "thumb.png"
    img = QImage(16, 9, QImage.Format.Format_RGB32)
    img.fill(Qt.GlobalColor.white)
    assert img.save(str(img_path))

    monkeypatch.setattr(qt_recordings.recorder, "make_thumbnail", lambda *_a, **_k: img_path)
    ask = qt_recordings._ThumbAsk("ffmpeg", [("vid1", str(img_path), 1.0)])
    shiboken6.delete(ask)
    assert not shiboken6.isValid(ask)
    ask.run()


def test_edit_lane_set_pieces_disposes_old_cuts():
    lane = qt_rec_edit.EditLane(None, duration=100.0, pieces=[[10.0, 20.0], [30.0, 40.0]], selected=0)
    lane.set_pieces([[10.0, 20.0], [30.0, 40.0]], selected=0)
    first_cuts = list(lane._caches)
    assert len(first_cuts) == 2

    for _ in range(3):
        lane.set_pieces([[5.0, 15.0]], selected=0)
    _APP.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    _APP.processEvents()

    living_cuts = lane.findChildren(qt_rec_edit.Cut)
    assert len(living_cuts) == 1
    assert len(lane._caches) == 1
    for old in first_cuts:
        assert not shiboken6.isValid(old)


def test_edit_panel_render_schedules_delete_later_on_old_rows():
    panel = qt_rec_edit.EditPanel(None, view={
        "duration": 100.0,
        "keyframes": [0.0, 10.0, 20.0],
        "pieces": [[10.0, 20.0]],
        "max_pieces": 30,
        "min_seconds": 0.5,
    })
    old_rows = list(panel.rows)
    assert len(old_rows) == 1

    panel.render()
    _APP.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    _APP.processEvents()
    assert not shiboken6.isValid(old_rows[0])
    panel.close()


def test_edit_panel_preview_empty_pieces_safe():
    panel = qt_rec_edit.EditPanel(None, view={
        "duration": 100.0,
        "keyframes": [0.0, 10.0],
        "pieces": [],
        "max_pieces": 30,
        "min_seconds": 0.5,
    })
    assert panel.preview() is None
    assert panel.zoom.play.text() == panel.zoom.playing_text(False)
    panel.close()


def test_zoom_bar_release_clears_drag_state():
    zoom = qt_rec_edit.ZoomBar(None, duration=100.0, piece=[10.0, 30.0], view={"lo": 0.0, "hi": 50.0, "n": 1})
    zoom.track.resize(200, 28)

    press = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(20.0, 10.0),
        QPointF(20.0, 10.0),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(40.0, 10.0),
        QPointF(40.0, 10.0),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        QPointF(40.0, 10.0),
        QPointF(40.0, 10.0),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )

    zoom.track.mousePressEvent(press)
    assert zoom._drag in ("start", "end")
    zoom.track.mouseMoveEvent(move)
    assert zoom._drag in ("start", "end")
    zoom.track.mouseReleaseEvent(release)
    assert zoom._drag is None


def test_autosave_form_stops_timers_on_hide_and_close():
    form = qt_rec_edit.AutosaveForm(None, kind="select-one", field="quality")
    form.show()
    _APP.processEvents()

    form.changed("select-one", "change", fire=True)
    form.say("已保存", ok=True)
    assert form.timer.isActive()
    assert form.fade.isActive()

    form.hide()
    _APP.processEvents()
    assert not form.timer.isActive()
    assert not form.fade.isActive()

    form.show()
    form.changed("select-one", "change", fire=True)
    form.say("再次保存", ok=True)
    assert form.timer.isActive()
    assert form.fade.isActive()

    form.close()
    _APP.processEvents()
    assert not form.timer.isActive()
    assert not form.fade.isActive()


def test_rec_settings_test_cancel_dispatch_and_refresh(monkeypatch):
    calls = []
    status_calls = []

    class _FakeTest:
        def stop(self, keep):
            calls.append(keep)
            return True

        def status(self):
            status_calls.append(True)
            return {"state": "idle"}

    monkeypatch.setattr(panel_recordings, "recording_test", _FakeTest())
    panel = qt_rec_settings.RecPanel(None, view={
        "shown": True,
        "enabled": True,
        "strategy": "evo",
        "mode": "full",
        "audio": "game",
    })
    res = qt_rec_settings.save_row(panel.section, "test_cancel", False)
    assert res == qt_rec_settings.TEST_STATUS_CANCELLING
    assert calls == [False]

    status_calls.clear()
    panel._changed("test_cancel", False)
    assert len(status_calls) >= 1
    panel.close()


def test_rec_settings_quality_invalid_value_returns_none():
    section = QWidget()
    assert qt_rec_settings.save_row(section, "quality", "bad") is None
    assert qt_rec_settings.save_row(section, "quality", ("unknown", "1080p")) is None


def test_rec_settings_folder_dialog_sets_delete_on_close(monkeypatch):
    shown_dialogs = []

    def _fake_show(dlg):
        shown_dialogs.append(dlg)

    monkeypatch.setattr(QFileDialog, "show", _fake_show)
    parent = QWidget()
    qt_rec_settings._folder_write(parent, "pick")
    assert len(shown_dialogs) == 1
    dlg = shown_dialogs[0]
    assert dlg.testAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dlg.close()
    parent.close()


def test_rec_panel_stops_test_and_move_timers_on_hide_and_close(monkeypatch):
    monkeypatch.setattr(qt_rec_settings.RecPanel, "test_watch", lambda self: "")
    panel = qt_rec_settings.RecPanel(None, view={
        "shown": True,
        "enabled": True,
        "strategy": "evo",
        "mode": "full",
        "audio": "game",
    })
    panel.show()
    _APP.processEvents()

    panel._test_t.start()
    panel._move_t.start()
    assert panel._test_t.isActive()
    assert panel._move_t.isActive()

    panel.hide()
    _APP.processEvents()
    assert not panel._test_t.isActive()
    assert not panel._move_t.isActive()

    panel.show()
    panel._test_t.start()
    panel._move_t.start()
    assert panel._test_t.isActive()
    assert panel._move_t.isActive()

    panel.close()
    _APP.processEvents()
    assert not panel._test_t.isActive()
    assert not panel._move_t.isActive()
