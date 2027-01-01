# -*- coding: utf-8 -*-
"""电竞观赛页扫码登录异步轮询与推荐弹窗生命周期契约测试（code/qt_esports_watch.py）。"""

from __future__ import annotations

import ctypes
import os
import pathlib
import sys
import threading
import time
import types
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
import qt_guard  # noqa: F401

if sys.platform != "win32":
    if not hasattr(ctypes, "WinDLL"):
        ctypes.WinDLL = mock.MagicMock(return_value=mock.MagicMock())
    if not hasattr(ctypes, "WINFUNCTYPE"):
        ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE
    sys.modules.setdefault("winreg", mock.MagicMock())

from PySide6.QtWidgets import QApplication  # noqa: E402

import panel_esports as PE  # noqa: E402
import qt_esports_watch as EW  # noqa: E402
import qt_recommend  # noqa: E402


def _app():
    return QApplication.instance() or QApplication([])


def _pump_until(pred, timeout=3.0):
    app = _app()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if pred():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(pred())


def test_qr_login_ask_qr_and_poll_nonblocking_and_dedup():
    _app()
    start_gate = threading.Event()
    start_entered = threading.Event()
    poll_gate = threading.Event()
    poll_entered = threading.Event()
    poll_calls = []

    def slow_start():
        start_entered.set()
        start_gate.wait(2.0)
        return {"key": "k_async", "url": "https://example.test/qr-async"}

    def slow_poll(key):
        poll_calls.append((key, threading.current_thread().ident))
        poll_entered.set()
        poll_gate.wait(2.0)
        return {"state": "ok", "name": "Tester"}

    fake_login = types.SimpleNamespace(start=slow_start, poll=slow_poll, logout=lambda: None)
    main_tid = threading.current_thread().ident

    with mock.patch.dict(PE.LOGINS, {"bilibili": fake_login}, clear=False):
        dlg = EW.QrLoginDialog(None, "bilibili", "B站")
        dlg.show()
        _app().processEvents()

        t0 = time.monotonic()
        ok = dlg.ask_qr()
        elapsed_qr = time.monotonic() - t0
        assert ok is True
        assert elapsed_qr < 0.2, f"ask_qr() blocked main thread for {elapsed_qr:.3f}s"
        assert start_entered.wait(1.0)
        start_gate.set()
        assert _pump_until(lambda: dlg.key() == "k_async" and dlg._timer.isActive())
        assert dlg.qr.pixmap() is not None and not dlg.qr.pixmap().isNull()

        t1 = time.monotonic()
        dlg.poll()
        elapsed_poll = time.monotonic() - t1
        assert elapsed_poll < 0.2, f"poll() blocked main thread for {elapsed_poll:.3f}s"
        assert poll_entered.wait(1.0)
        # 在途轮询去重 避免并发堆叠
        dlg.poll()
        dlg.poll()
        assert len(poll_calls) == 1
        assert poll_calls[0][1] != main_tid

        poll_gate.set()
        assert _pump_until(lambda: dlg.logout.isVisible() and not dlg._timer.isActive())
        assert "Tester" in dlg.status.text()
        assert dlg.key() == ""
        dlg.close()


def test_qr_login_close_discards_inflight_callbacks_without_error():
    _app()
    gate = threading.Event()
    entered = threading.Event()

    def slow_start():
        entered.set()
        gate.wait(2.0)
        return {"key": "k_late", "url": "https://example.test/late"}

    fake_login = types.SimpleNamespace(start=slow_start, poll=lambda _k: None, logout=lambda: None)
    with mock.patch.dict(PE.LOGINS, {"bilibili": fake_login}, clear=False):
        dlg = EW.QrLoginDialog(None, "bilibili", "B站")
        dlg.show()
        _app().processEvents()
        assert dlg.ask_qr() is True
        assert entered.wait(1.0)
        dlg.close()
        _pump_until(lambda: False, timeout=0.05)
        gate.set()
        _pump_until(lambda: False, timeout=0.1)


def test_qr_login_refresh_cancels_previous_inflight_qr():
    _app()
    gate1 = threading.Event()
    entered1 = threading.Event()
    seq = {"n": 0}

    def start_fn():
        seq["n"] += 1
        n = seq["n"]
        if n == 1:
            entered1.set()
            gate1.wait(2.0)
            return {"key": "k_old", "url": "https://example.test/old"}
        return {"key": "k_new", "url": "https://example.test/new"}

    fake_login = types.SimpleNamespace(start=start_fn, poll=lambda _k: {"state": "waiting"}, logout=lambda: None)
    with mock.patch.dict(PE.LOGINS, {"bilibili": fake_login}, clear=False):
        dlg = EW.QrLoginDialog(None, "bilibili", "B站")
        dlg.show()
        _app().processEvents()
        assert dlg.ask_qr() is True
        assert entered1.wait(1.0)
        assert dlg.ask_qr() is True
        assert _pump_until(lambda: dlg.key() == "k_new")
        gate1.set()
        _pump_until(lambda: False, timeout=0.1)
        assert dlg.key() == "k_new"
        dlg.close()


def test_ask_recommend_reuses_dialog_without_leaking_instances():
    _app()
    page = EW.EsportsWatchPage(data={"event": {"name": "demo"}, "players": [], "teams": []}, solo=True)
    page.show()
    _app().processEvents()

    d1 = page.ask_recommend()
    d2 = page.ask_recommend()
    assert d1 is d2
    dialogs = page.findChildren(qt_recommend.RecommendDialog)
    assert len(dialogs) == 1

    d1.close()
    page.close()


def test_wall_full_button_toggles_window_fullscreen_and_restores_state():
    _app()
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    win = QWidget()
    layout = QVBoxLayout(win)
    data = {
        "event": {"name": "demo"},
        "players": [
            {"id": "p1", "name": "A", "platform": "douyu", "platform_name": "斗鱼", "url": "https://example.test/1"},
        ],
        "teams": [],
        "by_id": {
            "p1": {"id": "p1", "name": "A", "platform": "douyu", "platform_name": "斗鱼", "url": "https://example.test/1"},
        },
        "selected": "p1",
        "layout": 2,
        "grid": False,
    }
    page = EW.EsportsWatchPage(win, data=data, solo=True)
    layout.addWidget(page)
    win.show()
    _app().processEvents()

    page.set_screen(2, False)
    page.set_apex(True)
    _app().processEvents()

    seen = []
    page.asked_wall_full.connect(seen.append)

    # 连续两次点击全屏按钮应在 True / False 间切换
    page.wall_full.click()
    _app().processEvents()
    assert seen == [True], f"first click expected [True], got {seen}"
    assert win.isFullScreen() is True
    assert page.side.isHidden() is True
    assert page.apex.isHidden() is True

    page.wall_full.click()
    _app().processEvents()
    assert seen == [True, False], f"second click expected [True, False], got {seen}"
    assert win.isFullScreen() is False
    assert page.side.isHidden() is False
    assert page.apex.isHidden() is False

    # 从最大化窗口进入全屏后退出应恢复最大化
    win.showMaximized()
    _app().processEvents()
    assert win.isMaximized() is True
    page.wall_full.click()
    _app().processEvents()
    assert win.isFullScreen() is True
    page.wall_full.click()
    _app().processEvents()
    assert win.isFullScreen() is False
    assert win.isMaximized() is True

    win.close()


def test_fill_side_reload_destroys_old_widgets():
    _app()
    from PySide6.QtCore import QEvent
    from shiboken6 import isValid

    data1 = {
        "event": {"name": "match1"},
        "players": [
            {"id": "p1", "name": "A", "platform": "douyu", "platform_name": "斗鱼"},
        ],
        "teams": [],
    }
    data2 = {
        "event": {"name": "match2"},
        "players": [
            {"id": "p2", "name": "B", "platform": "bilibili", "platform_name": "B站"},
        ],
        "teams": [],
    }
    page = EW.EsportsWatchPage(data=data1, solo=True)
    page.show()
    _app().processEvents()

    old_widgets = []
    for idx in range(page.side_box.count()):
        w = page.side_box.itemAt(idx).widget()
        if w is not None:
            old_widgets.append(w)
    assert len(old_widgets) > 0

    destroyed = []
    for w in old_widgets:
        w.destroyed.connect(lambda _obj=None, wid=id(w): destroyed.append(wid))

    page.set_data(data2)
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    _app().processEvents()

    assert len(destroyed) == len(old_widgets), f"expected all {len(old_widgets)} old side widgets destroyed, got {len(destroyed)}"
    assert all(not isValid(w) for w in old_widgets)
    page.close()


def main():
    tests = [
        test_qr_login_ask_qr_and_poll_nonblocking_and_dedup,
        test_qr_login_close_discards_inflight_callbacks_without_error,
        test_qr_login_refresh_cancels_previous_inflight_qr,
        test_ask_recommend_reuses_dialog_without_leaking_instances,
        test_wall_full_button_toggles_window_fullscreen_and_restores_state,
        test_fill_side_reload_destroys_old_widgets,
    ]
    for fn in tests:
        fn()
    print(f"{len(tests)} / {len(tests)} 通过")
    return True


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
