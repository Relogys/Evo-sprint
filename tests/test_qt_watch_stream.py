# -*- coding: utf-8 -*-
"""观赛流设备与异步开播契约测试（code/qt_watch_stream.py）。"""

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

from PySide6.QtCore import QCoreApplication, QEvent, QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import panel_esports as PE  # noqa: E402
import qt_watch_player as WP  # noqa: E402
import qt_watch_stream as WS  # noqa: E402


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


class _FakeMediaPlayer:
    def __init__(self):
        self.stopped = 0
        self.device = None
        self.url = None

    def stop(self):
        self.stopped += 1

    def setSource(self, url):
        self.url = url
        self.device = None

    def setSourceDevice(self, dev):
        self.device = dev


class _FakeRelay:
    def __init__(self, chunks=(b"FLV1", b"DATA")):
        self._chunks = list(chunks)
        self.closed = 0

    def stream(self):
        yield from self._chunks

    def close(self):
        self.closed += 1


def _make_host():
    _app()
    host = WP.WatchPlayer(danmaku=False)
    host._player = _FakeMediaPlayer()
    return host


def test_stream_device_is_sequential():
    _app()
    relay = _FakeRelay([b"ABCD"])
    dev = WS.StreamDevice(relay.stream(), relay)
    try:
        assert dev.isSequential() is True
        assert bytes(dev.read(4)) == b"ABCD"
    finally:
        dev.close()
    assert relay.closed == 1


def test_play_async_nonblocking_and_delivers_on_main_thread():
    host = _make_host()
    gate = threading.Event()
    started = threading.Event()
    relay = _FakeRelay([b"1234"])
    worker_threads = []

    def slow_open_relay(player, rate, slot, on_event=None):
        worker_threads.append(threading.current_thread().ident)
        started.set()
        gate.wait(2.0)
        return relay

    fake_mod = types.SimpleNamespace(
        DIRECT=False,
        resolve=lambda room, rate=None, reuse=False: {
            "qualities": [{"id": "0", "name": "原画"}, {"id": "2", "name": "高清"}]
        },
    )
    main_tid = threading.current_thread().ident
    with mock.patch.object(PE, "_player", return_value={"id": "p1", "platform": "douyu", "room": "100"}), \
         mock.patch.dict(PE.PLAYERS, {"douyu": fake_mod}, clear=False), \
         mock.patch.object(PE, "open_relay", side_effect=slow_open_relay):
        t0 = time.monotonic()
        ok = WS.play(host, {"id": "p1", "name": "A"}, slot="0")
        elapsed = time.monotonic() - t0
        assert ok is True
        assert elapsed < 0.2, f"play() blocked main thread for {elapsed:.3f}s"
        assert started.wait(1.0)
        assert worker_threads and worker_threads[0] != main_tid
        gate.set()
        assert _pump_until(lambda: host._player.device is not None)
        assert isinstance(host._player.device, WS.StreamDevice)
        assert host._player.device.isSequential() is True
        assert host.bar.quality.isEnabled() is True
    host.stop()
    host.close()
    assert relay.closed >= 1


def test_play_stale_switch_closes_discarded_relay():
    host = _make_host()
    gate1 = threading.Event()
    started1 = threading.Event()
    relay1 = _FakeRelay([b"OLD"])
    relay2 = _FakeRelay([b"NEW"])

    def fake_open_relay(player, rate, slot, on_event=None):
        if player["id"] == "p1":
            started1.set()
            gate1.wait(2.0)
            return relay1
        return relay2

    fake_mod = types.SimpleNamespace(DIRECT=False)
    with mock.patch.object(PE, "_player", side_effect=lambda pid: {"id": pid, "platform": "douyu", "room": pid}), \
         mock.patch.dict(PE.PLAYERS, {"douyu": fake_mod}, clear=False), \
         mock.patch.object(PE, "open_relay", side_effect=fake_open_relay):
        assert WS.play(host, {"id": "p1"}, slot="0") is True
        assert started1.wait(1.0)
        assert WS.play(host, {"id": "p2"}, slot="0") is True
        assert _pump_until(lambda: host._player.device is not None)
        active_dev = host._player.device
        gate1.set()
        assert _pump_until(lambda: relay1.closed >= 1)
        assert host._watch_id == "p2"
        assert host._player.device is active_dev
        assert relay2.closed == 0
    host.stop()
    host.close()
    assert relay2.closed >= 1


def test_play_destroyed_host_discards_and_closes_relay():
    host = _make_host()
    gate = threading.Event()
    started = threading.Event()
    relay = _FakeRelay([b"LATE"])

    def slow_open_relay(player, rate, slot, on_event=None):
        started.set()
        gate.wait(2.0)
        return relay

    fake_mod = types.SimpleNamespace(DIRECT=False)
    with mock.patch.object(PE, "_player", return_value={"id": "p3", "platform": "douyu", "room": "300"}), \
         mock.patch.dict(PE.PLAYERS, {"douyu": fake_mod}, clear=False), \
         mock.patch.object(PE, "open_relay", side_effect=slow_open_relay):
        assert WS.play(host, {"id": "p3"}, slot="1") is True
        assert started.wait(1.0)
        host.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        _pump_until(lambda: False, timeout=0.05)
        gate.set()
        assert _pump_until(lambda: relay.closed >= 1)


def test_play_direct_mode_sets_qurl_on_main_thread():
    host = _make_host()
    fake_mod = types.SimpleNamespace(
        DIRECT=True,
        resolve=lambda room, rate=None: {
            "url": "https://example.test/live.flv",
            "qualities": [{"id": "origin", "name": "原画"}],
        },
    )
    with mock.patch.object(PE, "_player", return_value={"id": "dy1", "platform": "douyin", "room": "999"}), \
         mock.patch.dict(PE.PLAYERS, {"douyin": fake_mod}, clear=False):
        assert WS.play(host, {"id": "dy1"}, slot="0") is True
        assert _pump_until(lambda: isinstance(host._player.url, QUrl) and host._player.url.toString() == "https://example.test/live.flv")
    host.stop()
    host.close()


def main():
    tests = [
        test_stream_device_is_sequential,
        test_play_async_nonblocking_and_delivers_on_main_thread,
        test_play_stale_switch_closes_discarded_relay,
        test_play_destroyed_host_discards_and_closes_relay,
        test_play_direct_mode_sets_qurl_on_main_thread,
    ]
    for fn in tests:
        fn()
    print(f"{len(tests)} / {len(tests)} 通过")
    return True


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
