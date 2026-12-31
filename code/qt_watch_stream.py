"""看直播那一格：本机中转的字节接成 `QIODevice`，喂给 `QMediaPlayer`（2026-12-22 第 96 轮）。

网页那边是 `/esports/stream/<player_id>` 那个路由吐字节，页面里的 mpegts.js / 官方嵌入播放器
去连；壳里没有页面，`flv_relay.Relay.stream()` 那个生成器的字节直接给 `QMediaPlayer`。

**为什么以前没有**：`qt_watch.py:16` 和 `qt_esports_watch.py:13` 的文件头都写着
「Qt 这边用 `QtMultimedia` 的 `QVideoWidget`（自带 FFmpeg，FLV 和 TS 都能放，不需要
WebEngine）」，`qt_watch_player.WatchPlayer` 第 44 轮也留了 `set_video()` 那个口子 ——
可 `code/qt_watch.py` 里 **`QVideoWidget(` 一次都没出现**，`_play_in()` 光
`WatchPlayer(...)` 就把那一格交出去了。那一页的画面从头到尾是空的，
四格多屏同看摆的是四个空框。

三个平台的接法（`panel_esports.open_relay()` 里那一份，这里只管接字节）：

| 平台 | 地址怎么来 | 字节 |
|---|---|---|
| 斗鱼 | `watch_douyu.open_segment()` 取 FLV 地址、到期换一段 | `flv_relay.Relay` 转 FLV |
| B站 | `watch_bilibili.open_relay()`，优先 HLS | `hls_relay` 接成一条 TS 流（没 HLS 才是 FLV） |
| Twitch | `watch_twitch.open_relay()`，要播放令牌再要目录 | HLS 经本机中转 |
| 抖音 | `watch_douyin.DIRECT = True`：页面直接连平台的视频服务器 | 不走中转，`QUrl` 直接喂 |

⚠ `readData()` 里那个 `next(self._gen)` 是**阻塞**的：`Relay.stream()` 在
`self._body.read(CHUNK)` 上等着，`Relay` 自己有个后台线程提前连下一段
（`flv_relay.Relay._prefetch`），所以正常情况下这里立刻有字节。连着几段什么都没有
的时候 `stream()` 自己会停（`empty` 那一支），生成器抛 `StopIteration`，这边收尾。
"""

from __future__ import annotations

import threading

import shiboken6
from PySide6.QtCore import QCoreApplication, QIODevice, QObject, Qt, Signal


def _qt_valid(obj) -> bool:
    if obj is None:
        return True
    if isinstance(obj, QObject):
        return shiboken6.isValid(obj)
    return True


def _close_stream_result(got) -> None:
    """释放过期或宿主已销毁的异步流结果 避免中继线程与句柄泄漏。"""
    if not isinstance(got, tuple) or len(got) != 2:
        return
    device, relay = got
    if device is not None:
        try:
            device.close()
        except Exception:  # noqa: BLE001
            pass
    if relay is not None:
        try:
            relay.close()
        except Exception:  # noqa: BLE001
            pass


class AsyncNetRunner(QObject):
    """轻量级可取消后台网络执行器 经 QueuedConnection 将结果安全回传主线程。"""

    _done = Signal(int)

    def __init__(self, owner=None):
        parent = owner if isinstance(owner, QObject) else None
        super().__init__(parent)
        self._owner = owner
        self._lock = threading.Lock()
        self._gen = 0
        self._busy_token = None
        self._pending = {}
        self._results = {}
        self._done.connect(self._on_done, Qt.ConnectionType.QueuedConnection)
        if isinstance(owner, QObject):
            owner.destroyed.connect(lambda _obj=None: self.cancel())

    def generation(self) -> int:
        with self._lock:
            return self._gen

    def cancel(self) -> int:
        """递增请求代数并释放尚未投递到主线程的过期结果。"""
        with self._lock:
            self._gen += 1
            self._busy_token = None
            self._pending.clear()
            undelivered = list(self._results.values())
            self._results.clear()
            gen = self._gen
        for result, error, on_stale in undelivered:
            if on_stale is not None and error is None:
                try:
                    on_stale(result)
                except Exception:  # noqa: BLE001
                    pass
        return gen

    def submit(self, fn, on_ok=None, on_err=None, on_stale=None, *, dedup=False, name="evo-watch-net"):
        with self._lock:
            if dedup and self._busy_token is not None and self._busy_token == self._gen:
                return None
            self._gen += 1
            token = self._gen
            self._busy_token = token
            self._pending[token] = (on_ok, on_err, on_stale)

        def _worker():
            result = None
            error = None
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001
                error = exc
            stale = False
            with self._lock:
                if token != self._gen:
                    stale = True
                    self._pending.pop(token, None)
                    if self._busy_token == token:
                        self._busy_token = None
                else:
                    self._results[token] = (result, error, on_stale)
            if stale or not shiboken6.isValid(self) or not _qt_valid(self._owner):
                with self._lock:
                    self._results.pop(token, None)
                if on_stale is not None and error is None:
                    try:
                        on_stale(result)
                    except Exception:  # noqa: BLE001
                        pass
                return
            try:
                self._done.emit(token)
            except RuntimeError:
                with self._lock:
                    self._results.pop(token, None)
                if on_stale is not None and error is None:
                    try:
                        on_stale(result)
                    except Exception:  # noqa: BLE001
                        pass

        threading.Thread(target=_worker, name=name, daemon=True).start()
        return token

    def _on_done(self, token: int) -> None:
        with self._lock:
            callbacks = self._pending.pop(token, None)
            delivered = self._results.pop(token, None)
            if self._busy_token == token:
                self._busy_token = None
            is_current = token == self._gen
        if callbacks is None or delivered is None:
            return
        on_ok, on_err, on_stale = callbacks
        result, error, _ = delivered
        if not is_current or not shiboken6.isValid(self) or not _qt_valid(self._owner):
            if on_stale is not None and error is None:
                on_stale(result)
            return
        if error is not None:
            if on_err is not None:
                on_err(error)
            return
        if on_ok is not None:
            on_ok(result)


class StreamDevice(QIODevice):
    """`Relay.stream()` 那个生成器包成一个只读设备。

    `QMediaPlayer.setDevice()` 要的是 `QIODevice`，生成器不是 —— 这一层就是那根转接头。
    `close()` 顺带把 `Relay` 也停掉（换选手、关直播、关窗口三条路都走它）。
    """

    def __init__(self, gen, relay=None, parent=None):
        QIODevice.__init__(self, parent)
        self._gen = gen
        self._relay = relay
        self._buf = b""
        self._done = False
        self.open(QIODevice.ReadOnly)

    # ---------- QIODevice ----------
    def isSequential(self) -> bool:
        return True

    def readData(self, maxlen: int) -> bytes:
        """最多给 `maxlen` 个字节；不够就从生成器再要（`stream()` 一次给一块）。"""
        if maxlen <= 0:
            return b""
        while len(self._buf) < maxlen and not self._done:
            try:
                chunk = next(self._gen)
            except StopIteration:
                self._done = True
                break
            except Exception:  # noqa: BLE001  平台那边断了：`stream()` 里已经记过日志，这边收尾
                self._done = True
                break
            if chunk:
                self._buf += bytes(chunk)
        out, self._buf = self._buf[:maxlen], self._buf[maxlen:]
        # ⚠ `bytes` 不是 `QByteArray`：PySide6 把 `QByteArray` 也收下去（不报错），
        # 可 FFmpeg 那一侧拿到的长度不对，探流探不出来 —— `duration()` 是 0（第 96 轮）
        return bytes(out)

    def atEnd(self) -> bool:
        return self._done and not self._buf

    def bytesAvailable(self) -> int:
        return len(self._buf)

    def close(self):
        self._done = True
        relay, self._relay = self._relay, None
        if relay is not None:
            try:
                relay.close()
            except Exception:  # noqa: BLE001  停不掉也该把设备关掉
                pass
        QIODevice.close(self)
        return True


def open_stream(player_id, slot="0", rate=None, on_event=None, on_quality=None):
    """这一格接到那个平台上：`(StreamDevice, Relay)`；不能用 Evo 自己的播放器播、
    或者取不到地址是 `None`。

    `player_id` 是名单里那一位（`panel_esports.member()` 给的 `id`）。
    `slot` 是第几格（`"0"`–`"3"`，`_playing` 那本账按格子记，换选手时停掉这一格的上一路）。
    """
    import panel_esports as PE  # noqa: PLC0415

    player = PE._player(str(player_id))
    if player is None:
        return None
    platform = player.get("platform") if isinstance(player, dict) else None
    module = PE.PLAYERS.get(platform)
    if module is None:
        if on_event is not None:
            on_event(f"没接上：未知平台 {platform!r}")
        return None

    def tell_quality(found):
        """这一路有哪些清晰度（`[{"id", "name"}]`）→ 交给 `play()` 填那个菜单。"""
        items = (found or {}).get("qualities") if isinstance(found, dict) else None
        if on_quality is not None and items:
            on_quality(items)

    try:
        if getattr(module, "DIRECT", False):
            # 抖音：不中转，直接拿平台的视频地址给 QMediaPlayer（`play()` 那一支自己走 QUrl）
            found = module.resolve(player["room"], rate)
            tell_quality(found)
            return {"direct": True, "url": found["url"], "player": player}
        relay = PE.open_relay(player, rate, slot or PE.SLOTS[0], on_event=on_event)
        # 中转那一路：清晰度在平台模块的 resolve 里，`open_relay` 不往外传，所以自己问一次
        if hasattr(module, "resolve"):
            try:
                tell_quality(module.resolve(player["room"], rate, reuse=True))
            except Exception:  # noqa: BLE001  问不到就不点亮那一格（按钮灰着，和网页一样）
                pass
    except PE.RelayFail as exc:
        if on_event is not None:
            on_event(f"没接上（{exc.reason}）：{exc.detail}")
        return None
    except Exception as exc:  # noqa: BLE001  平台模块自己的各种错
        if on_event is not None:
            on_event(f"没接上：{type(exc).__name__}: {exc}")
        return None
    return StreamDevice(relay.stream(), relay), relay


def _runner_for(host) -> AsyncNetRunner:
    runner = getattr(host, "_watch_runner", None)
    if runner is None or not shiboken6.isValid(runner):
        runner = AsyncNetRunner(host)
        host._watch_runner = runner  # noqa: SLF001
    return runner


def play(host, one, slot="0", rate=None, on_event=None):
    """把 `host` 那个 `WatchPlayer` 异步接到 `one`（名单里那一位）上。返回是否已受理。

    `one` 没有 `id`（主舞台那一路、或者名单没给全）就什么都不做。
    """
    from PySide6.QtCore import QUrl  # noqa: PLC0415
    from qt_watch_player import saved_quality  # noqa: PLC0415

    pid = str((one or {}).get("id") or "")
    if not pid:
        return False
    host._watch_id = pid  # noqa: SLF001  换选手的时候核对（同一个 id 不重开一路）
    #: 这一格是谁、第几格（`WatchPlayer.replay()` 换清晰度重开时照抄）
    host._watch_one = one  # noqa: SLF001
    host._watch_slot = slot  # noqa: SLF001
    runner = _runner_for(host)
    picked = {}
    app = QCoreApplication.instance()
    gui_thread = app.thread() if app is not None else None

    def _work():
        got = open_stream(pid, slot=slot, rate=rate, on_event=on_event,
                          on_quality=lambda items: picked.update(items=items))
        if isinstance(got, tuple) and len(got) == 2 and isinstance(got[0], QObject) and gui_thread is not None:
            got[0].moveToThread(gui_thread)
        return got

    def _apply(got):
        if not _qt_valid(host) or getattr(host, "_watch_id", None) != pid or getattr(host, "_watch_req", None) != token:
            _close_stream_result(got)
            return
        if got is None:
            host.set_source(None)
            return
        # 这一路有哪些清晰度 → 控制条那一格（换一档就 `replay()` 重开）
        if picked.get("items"):
            host.set_quality(picked["items"], selected=str(rate or "") or saved_quality())
        if isinstance(got, dict):  # 抖音：DIRECT，地址直接喂
            host.set_source(QUrl(got["url"]))
            return
        device, _relay = got
        host.set_source(device)

    token = runner.submit(_work, on_ok=_apply, on_stale=_close_stream_result, name=f"evo-watch-play-{slot}")
    host._watch_req = token  # noqa: SLF001
    return token is not None