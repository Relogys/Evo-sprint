"""录像测试与面板启停锁粒度收缩及 OBS 握手套接字清理契约测试。

覆盖：
- RecordingTest.start 与 MicTest.start 执行磁盘清理/配置读取/设备枚举时未持有 self.lock，且并发重入与异常回滚正确
- PanelServer.open 与 PanelServer.close 执行窗口/日志/浏览器/阻塞停机时未持有 self._lock，且 close 幂等
- ObsClient.connect 在响应头超长、Hello op 非法或 _recv_some 异常时自动关闭底层 socket 且置空 client.sock

运行：python tests/test_lock_scope_obs_socket.py
"""

import atexit
import base64
import gc
import hashlib
import json
import os
import shutil
import socket
import struct
import sys
import tempfile
import threading
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
CODE = ROOT / "code"

_TEMP = Path(tempfile.mkdtemp(prefix="evo-lock-obs-"))


def _cleanup():
    gc.collect()
    shutil.rmtree(_TEMP, ignore_errors=True)


atexit.register(_cleanup)
os.environ["EVO_DATA_DIR"] = str(_TEMP)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(CODE))

import evo_app  # noqa: E402
import obs_control  # noqa: E402
import panel_recordings  # noqa: E402


def _lock_is_free(lock: threading.Lock) -> bool:
    acquired = lock.acquire(blocking=False)
    if acquired:
        lock.release()
    return acquired


def recording_and_mic_lock_checks(tmp: Path) -> dict[str, bool]:
    out: dict[str, bool] = {}

    # 1. RecordingTest.start 在 clean / app_settings.load / _obs_dir 期间不持有 self.lock，且并发重入被挡回
    rec = panel_recordings.RecordingTest()
    lock_free_events = {}
    concurrent_result = []
    started_checks = []

    class DummyRecordingCheck:
        def __init__(self, settings, folder, data_dir, obs_dir=None, log=print):
            self.settings = settings
            self.folder = Path(folder)
            self.state = "starting"
            self._alive = False

        def start(self):
            self._alive = True
            started_checks.append(self)

        def is_alive(self):
            return self._alive

    rec_dir = tmp / "rec_test"
    rec_dir.mkdir(parents=True, exist_ok=True)
    orig_clean = rec.clean

    def tracked_clean(keep=None):
        lock_free_events["clean"] = _lock_is_free(rec.lock)
        if lock_free_events["clean"]:
            concurrent_result.append(rec.start())
        return orig_clean(keep=keep)

    def tracked_load():
        lock_free_events["load"] = _lock_is_free(rec.lock)
        return {}

    def tracked_obs_dir():
        lock_free_events["obs_dir"] = _lock_is_free(rec.lock)
        return tmp

    with (
        mock.patch.object(panel_recordings, "RECORD_TEST_DIR", rec_dir),
        mock.patch.object(rec, "clean", side_effect=tracked_clean),
        mock.patch.object(panel_recordings.app_settings, "load", side_effect=tracked_load),
        mock.patch.object(panel_recordings, "_obs_dir", side_effect=tracked_obs_dir),
        mock.patch.object(panel_recordings.obs_engine, "RecordingCheck", DummyRecordingCheck),
    ):
        err = rec.start()

    out["RecordingTest.start 锁外执行 clean/load/_obs_dir 且挡回并发重入"] = (
        err is None
        and lock_free_events == {"clean": True, "load": True, "obs_dir": True}
        and concurrent_result == ["正在试录，等这一段录完"]
        and len(started_checks) == 1
    )

    # 2. RecordingTest.start 启动期间异常时回滚占位并清理刚建临时目录
    rec_fail = panel_recordings.RecordingTest()
    fail_dir = tmp / "rec_fail"
    fail_dir.mkdir(parents=True, exist_ok=True)
    raised = False
    with (
        mock.patch.object(panel_recordings, "RECORD_TEST_DIR", fail_dir),
        mock.patch.object(panel_recordings.app_settings, "load", side_effect=RuntimeError("boom")),
    ):
        try:
            rec_fail.start()
        except RuntimeError:
            raised = True
    leftover = list(fail_dir.glob(f"{rec_fail.prefix}*"))
    out["RecordingTest.start 异常时释放占位锁并清理新建临时目录"] = (
        raised and not leftover and _lock_is_free(rec_fail.lock) and not getattr(rec_fail, "_starting", False)
    )

    # 3. MicTest.start 在 _obs_dir / _microphones / clean 期间不持有 self.lock，且挡回并发重入
    mic = panel_recordings.MicTest()
    mic_dir = tmp / "mic_test"
    mic_dir.mkdir(parents=True, exist_ok=True)
    mic_free = {}
    mic_reentry = []

    class DummyMicCheck:
        def __init__(self, obs_dir, folder, seconds, device=""):
            self.folder = Path(folder)
            self.device = device
            self.state = "starting"
            self.path = None

        def start(self):
            pass

    def mic_obs_dir():
        mic_free["obs_dir"] = _lock_is_free(mic.lock)
        return tmp

    def mic_enum():
        mic_free["microphones"] = _lock_is_free(mic.lock)
        if mic_free["microphones"]:
            mic_reentry.append(mic.start("dev-1"))
        return [{"id": "dev-1", "name": "Test Mic", "default": True}]

    orig_mic_clean = mic.clean

    def mic_clean(keep=None):
        mic_free["clean"] = _lock_is_free(mic.lock)
        return orig_mic_clean(keep=keep)

    with (
        mock.patch.object(panel_recordings, "MIC_TEST_DIR", mic_dir),
        mock.patch.object(panel_recordings, "MIC_CHECK", DummyMicCheck),
        mock.patch.object(panel_recordings, "_obs_dir", side_effect=mic_obs_dir),
        mock.patch.object(panel_recordings, "_microphones", side_effect=mic_enum),
        mock.patch.object(mic, "clean", side_effect=mic_clean),
    ):
        mic_err = mic.start("dev-1")

    out["MicTest.start 锁外执行 _obs_dir/_microphones/clean 且挡回并发重入"] = (
        mic_err is None
        and mic_free == {"obs_dir": True, "microphones": True, "clean": True}
        and mic_reentry == ["正在录，等这一段录完"]
    )
    return out


def panel_server_lock_checks() -> dict[str, bool]:
    out: dict[str, bool] = {}

    # 1. PanelServer.close 在 qt_shell.close_window / server.shutdown / server.server_close 时未持有 self._lock 且幂等
    panel = evo_app.PanelServer(lambda *_: None)
    lock_free = {}
    calls = []

    class DummyServer:
        def shutdown(self):
            lock_free["shutdown"] = _lock_is_free(panel._lock)
            calls.append("shutdown")

        def server_close(self):
            lock_free["server_close"] = _lock_is_free(panel._lock)
            calls.append("server_close")

    panel._server = DummyServer()

    fake_qt_shell = types.ModuleType("qt_shell")
    fake_qt_shell.close_window = lambda: (
        lock_free.__setitem__("close_window", _lock_is_free(panel._lock)),
        calls.append("close_window"),
    )

    with (
        mock.patch.dict(sys.modules, {"qt_shell": fake_qt_shell}),
        mock.patch.object(panel_recordings.recording_test, "close", side_effect=lambda: calls.append("rec_close")),
    ):
        panel.close()
        panel.close()

    out["PanelServer.close 锁外执行关窗与阻塞停机且二次调用幂等"] = (
        lock_free == {"close_window": True, "shutdown": True, "server_close": True}
        and calls == ["close_window", "shutdown", "server_close", "rec_close"]
        and panel._server is None
        and panel._closing is True
    )

    # 2. PanelServer.open 在 qt_shell.open_window 失败回退 _write_log 与 webbrowser.open 时未持有 self._lock
    panel_open = evo_app.PanelServer(lambda *_: None)
    open_free = {}
    panel_open.url = "http://127.0.0.1:5000/"
    panel_open._server = object()

    fake_qt_open = types.ModuleType("qt_shell")
    fake_qt_open.is_open = lambda: False

    def fail_open_window(url=None, on_closed=None):
        open_free["open_window"] = _lock_is_free(panel_open._lock)
        raise RuntimeError("qt unavailable")

    fake_qt_open.open_window = fail_open_window
    fake_notice = types.ModuleType("notice_center")
    fake_notice.request_open = lambda: None

    def tracked_write_log(*args, **kwargs):
        open_free["write_log"] = _lock_is_free(panel_open._lock)

    def tracked_browser(url):
        open_free["browser"] = _lock_is_free(panel_open._lock)

    with (
        mock.patch.dict(sys.modules, {"qt_shell": fake_qt_open, "notice_center": fake_notice}),
        mock.patch.object(evo_app, "_write_log", side_effect=tracked_write_log),
        mock.patch.object(evo_app.webbrowser, "open", side_effect=tracked_browser),
    ):
        got_url = panel_open.open(window=True)

    out["PanelServer.open 锁外执行开窗、写错日志与回退浏览器"] = (
        got_url == "http://127.0.0.1:5000/"
        and open_free == {"open_window": True, "write_log": True, "browser": True}
    )
    return out


class _FakeSocket:
    """记录 close() 调用的最小内存套接字替身"""

    def __init__(self, chunks=None, recv_exc=None):
        self._chunks = list(chunks or [])
        self._recv_exc = recv_exc
        self.sent = bytearray()
        self.closed = False

    def sendall(self, data):
        self.sent.extend(data)

    def recv(self, _n):
        if self._chunks:
            return self._chunks.pop(0)
        if self._recv_exc is not None:
            raise self._recv_exc
        return b""

    def settimeout(self, _t):
        pass

    def close(self):
        self.closed = True


def _ws_text_frame(payload_obj: dict) -> bytes:
    data = json.dumps(payload_obj).encode("utf-8")
    n = len(data)
    if n < 126:
        head = bytes([0x81, n])
    else:
        head = bytes([0x81, 126]) + struct.pack(">H", n)
    return head + data


def obs_connect_socket_cleanup_checks() -> dict[str, bool]:
    out: dict[str, bool] = {}

    # 1. 响应头超长（> 65536）自动关流
    oversized_sock = _FakeSocket(chunks=[b"A" * 65537])
    c1 = obs_control.ObsClient(4455, "")
    err1 = None
    with mock.patch.object(obs_control.socket, "create_connection", return_value=oversized_sock):
        try:
            c1.connect()
        except obs_control.ObsError as e:
            err1 = str(e)
    out["ObsClient.connect 响应头超长时关闭底层 socket 且 sock 置空"] = (
        err1 == "OBS 的回答不对" and oversized_sock.closed and c1.sock is None
    )

    # 2. Hello 帧 op != 0 时自动关流
    key_bytes = b"\x01" * 16
    key = base64.b64encode(key_bytes).decode()
    accept = base64.b64encode(hashlib.sha1((key + obs_control.GUID).encode()).digest()).decode()
    upgrade_resp = (
        f"HTTP/1.1 101 Switching Protocols\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
    ).encode("latin-1")
    bad_op_sock = _FakeSocket(chunks=[upgrade_resp + _ws_text_frame({"op": 9, "d": {}})])
    c2 = obs_control.ObsClient(4455, "")
    err2 = None
    with (
        mock.patch.object(obs_control.socket, "create_connection", return_value=bad_op_sock),
        mock.patch.object(obs_control.os, "urandom", return_value=key_bytes),
    ):
        try:
            c2.connect()
        except obs_control.ObsError as e:
            err2 = str(e)
    out["ObsClient.connect 收到非法 Hello op 时关闭底层 socket 且 sock 置空"] = (
        err2 == "OBS 的回答不对" and bad_op_sock.closed and c2.sock is None
    )

    # 3. _recv_some 抛超时异常时自动关流
    timeout_sock = _FakeSocket(recv_exc=socket.timeout("timed out"))
    c3 = obs_control.ObsClient(4455, "")
    err3 = None
    with mock.patch.object(obs_control.socket, "create_connection", return_value=timeout_sock):
        try:
            c3.connect()
        except obs_control.ObsTimeout as e:
            err3 = str(e)
    out["ObsClient.connect 握手阶段 _recv_some 超时时关闭底层 socket 且 sock 置空"] = (
        err3 is not None and "超时" in err3 and timeout_sock.closed and c3.sock is None
    )

    return out


def main():
    checks = {}
    checks.update(recording_and_mic_lock_checks(_TEMP))
    checks.update(panel_server_lock_checks())
    checks.update(obs_connect_socket_cleanup_checks())

    failed = []
    for name, ok in checks.items():
        mark = "OK" if ok else "FAIL"
        print(f"  [{mark}] {name}")
        if not ok:
            failed.append(name)

    print(f"\n共 {len(checks)} 项，通过 {len(checks) - len(failed)} 项，失败 {len(failed)} 项。")
    return not failed


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
