# -*- coding: utf-8 -*-
"""EvoWindow 生命周期、统一页面注册表与主窗/侧栏交互契约测试。

单独跑：QT_QPA_PLATFORM=offscreen python tests/test_qt_app.py
覆盖：
1. 关窗/销毁后延迟回调不抛 RuntimeError 且不重启 _update_timer
2. reconnect_db() 清空页面缓存与命名引用、递增代数令牌作废在途建页、_swap_in() already 分支不丢映射
3. _pick_account() 保持当前页、apply_theme("system") 浅色不被覆写、_cloud_bind() 解码 base64、
   _watch_status() 索引不错位、侧栏折叠即时重算 _body 宽度
4. SideBar 账号按钮仅弹菜单不直连 asked_account，且菜单通过 mapToGlobal 锚定在按钮正下方
"""

import base64
import os
import pathlib
import sys
import tempfile
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
sys.path.insert(0, str(REPO / "tools"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtapp"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  防止测试期间拉起系统浏览器

import shiboken6  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QWidget  # noqa: E402

import qt_app  # noqa: E402
import qt_side  # noqa: E402
import qt_theme  # noqa: E402
import storage  # noqa: E402

app = QApplication.instance() or QApplication([])


def _pump(rounds=6):
    for _ in range(rounds):
        app.processEvents()


def _make_window():
    db_file = _TMP / f"evo_{id(object())}.db"
    conn = storage.connect(str(db_file))
    win = qt_app.EvoWindow(conn=conn, db_path=str(db_file))
    win.resize(*qt_app.WINDOW_SIZE)
    win.show()
    _pump(4)
    return win, conn, db_file


def _close_and_cleanup(win, conn=None):
    try:
        win.close()
    except Exception:  # noqa: BLE001
        pass
    try:
        win.deleteLater()
    except Exception:  # noqa: BLE001
        pass
    _pump(4)
    if conn is not None:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def _png_base64():
    img = QImage(8, 8, QImage.Format.Format_ARGB32)
    img.fill(QColor("#22AA66"))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return base64.b64encode(bytes(buf.data())).decode("ascii")


def report(d):
    ok = sum(1 for v in d.values() if v)
    for k, v in d.items():
        print(f"  {'✅' if v else '❌'} {k}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 关窗与销毁后的延迟回调安全 ----------
def lifecycle_timer_checks():
    out = {}
    db_file = _TMP / "lifecycle.db"
    conn = storage.connect(str(db_file))
    errors = []
    old_hook = sys.excepthook

    def _capture(exc_type, exc_val, exc_tb):
        errors.append((exc_type, exc_val))

    sys.excepthook = _capture
    try:
        fake_job = {"phase": "downloading", "version": "9.9.9", "pct": 10}
        with mock.patch.object(qt_app, "updater_known", return_value={"version": "9.9.9"}), \
             mock.patch("updater.state", return_value=fake_job), \
             mock.patch("updater.take_result", return_value=None):
            win = qt_app.EvoWindow(conn=conn, db_path=str(db_file))
            # 刚构造即关窗，__init__ 里排队的 refresh_update / _ask_first_run / _place_body / _defer_build 仍在队列中
            win.close()
            _pump(8)
            out["关窗后队列回调不抛异常"] = not errors
            out["关窗后不重启 _update_timer"] = not win._update_timer.isActive()

            # 再测 C++ 对象销毁后排队回调不触发 RuntimeError
            win2 = qt_app.EvoWindow(conn=conn, db_path=str(db_file))
            shiboken6.delete(win2)
            _pump(8)
            out["销毁后队列回调不抛 RuntimeError"] = not errors
    finally:
        sys.excepthook = old_hook
        _close_and_cleanup(win, conn)
    return out


# ---------- ② 统一页面注册表、代数令牌与 _swap_in already 分支 ----------
def registry_and_swap_checks():
    out = {}
    win, conn, db_file = _make_window()
    new_conn = None
    try:
        # 预填 4 个命名页面引用
        dummy_acct = QLabel("acct")
        dummy_rec = QLabel("rec")
        dummy_watch = QLabel("watch")
        dummy_msg = QLabel("msg")
        win._account_view = dummy_acct
        win._rec_watch_page = dummy_rec
        win._watch_page = dummy_watch
        win._messages_page = dummy_msg

        # 切到未建页面触发延迟建页，再切回 overview 后立刻 reconnect_db 作废旧代数
        gen_before = getattr(win, "_page_gen", None)
        win.show_page("feedback.page")
        win.show_page("overview")

        db_file2 = _TMP / "reconnected.db"
        new_conn = storage.connect(str(db_file2))
        import qt_shell

        with mock.patch.object(qt_shell, "open_db", return_value=new_conn), \
             mock.patch.object(qt_shell, "db_file", return_value=str(db_file2)), \
             mock.patch.object(qt_shell, "remember_conn"):
            win.reconnect_db()

        gen_after = getattr(win, "_page_gen", None)
        out["reconnect_db 递增 _page_gen"] = (
            isinstance(gen_before, int) and isinstance(gen_after, int) and gen_after > gen_before
        )
        out["reconnect_db 清空全部 4 个命名页面引用"] = (
            getattr(win, "_account_view", None) is None
            and getattr(win, "_rec_watch_page", None) is None
            and getattr(win, "_watch_page", None) is None
            and getattr(win, "_messages_page", None) is None
        )

        # 旧代数延迟回调必须无副作用退出
        built_keys = []
        orig_make = win._make_page

        def _spy_make(k):
            built_keys.append(k)
            return orig_make(k)

        win._make_page = _spy_make
        if gen_before is not None:
            try:
                win._defer_build("feedback.page", None, gen_before)
                win._swap_in("feedback.page", None, gen_before)
            except TypeError:
                built_keys.append("old_sig_no_gen")
        _pump(6)
        out["旧代数 _defer_build/_swap_in 无副作用退出"] = "feedback.page" not in built_keys and "old_sig_no_gen" not in built_keys

        # _swap_in already=True 分支：保留映射且不重复构造实例
        built_keys.clear()
        win.show_page("tools.page")
        first = win.current_page()  # 同步排干骨架
        count_after_first = built_keys.count("tools.page")
        _pump(6)  # 让队列里的 _defer_build -> _swap_in 触发 already=True 分支
        after_pump = win.current_page()
        out["_swap_in already=True 后保留 self._pages 映射"] = win._pages.get("tools.page") is first
        out["_swap_in already=True 后 current_page 返回同一实例且不重复构造"] = (
            after_pump is first and built_keys.count("tools.page") == count_after_first
        )
    finally:
        _close_and_cleanup(win, new_conn or conn)
    return out


# ---------- ③ 主窗交互：切号、系统浅色主题、云绑定二维码、观赛状态、侧栏折叠 ----------
def interaction_checks():
    out = {}
    win, conn, _db_file = _make_window()
    try:
        # 1. _pick_account() 保持当前页而非强跳 overview
        win.show_page("matches")
        _pump(4)
        with mock.patch("app_settings.get", return_value={}), \
             mock.patch("app_settings.set_value"):
            win._pick_account("all")
        out["_pick_account 保持当前页 matches"] = win._current == "matches"

        # 2. apply_theme("system") 在浅色系统下保持 light
        hints = app.styleHints()
        with mock.patch.object(hints, "colorScheme", return_value=Qt.ColorScheme.Light):
            win.apply_theme("system")
        out['apply_theme("system") 浅色系统保持 light'] = (
            win.current_theme() == "light" and qt_theme.current() == "light"
        )
        # 恢复深色以免影响后续
        win.apply_theme("dark")

        # 3. _cloud_bind() 解码 base64 PNG（纯 base64 与 data URI 均支持）
        b64 = _png_base64()
        captured = []

        class _FakeBox:
            def feed_bind(self, _got):
                pass

            def feed_error(self, _msg):
                pass

        class _FakeCard:
            def view(self):
                return {}

        def _fake_open_bind(parent=None, view=None, image=None, svg="", db_path=None):
            captured.append(image)
            return _FakeBox()

        import qt_cloud

        with mock.patch.object(qt_cloud, "start_bind", return_value={"image": b64}), \
             mock.patch.object(qt_cloud, "open_bind", side_effect=_fake_open_bind):
            win._cloud_bind(win, _FakeCard())
        with mock.patch.object(qt_cloud, "start_bind", return_value={"image": f"data:image/png;base64,{b64}"}), \
             mock.patch.object(qt_cloud, "open_bind", side_effect=_fake_open_bind):
            win._cloud_bind(win, _FakeCard())
        out["_cloud_bind 解码纯 base64 PNG 非空"] = (
            len(captured) >= 1 and isinstance(captured[0], QPixmap) and not captured[0].isNull()
        )
        out["_cloud_bind 解码 data URI base64 PNG 非空"] = (
            len(captured) >= 2 and isinstance(captured[1], QPixmap) and not captured[1].isNull()
        )

        # 4. _watch_status() 含无 room 主播时不发生索引错位
        class _FakeWatchPage:
            def __init__(self):
                self.status_received = None

            def data(self):
                return {
                    "players": [
                        {"id": "p_no_room", "platform": "douyu", "room": ""},
                        {"id": "p_live", "platform": "bilibili", "room": "12345"},
                    ]
                }

            def set_status(self, got):
                self.status_received = got
                return len(got)

        import panel_esports

        seen_payload = []

        def _fake_players_status(items, _ttl):
            seen_payload.append(list(items))
            return {it["id"]: {"live": True} for it in items}

        fake_page = _FakeWatchPage()
        with mock.patch.object(panel_esports, "players_status", side_effect=_fake_players_status), \
             mock.patch.object(panel_esports, "status_view", side_effect=lambda x: x):
            win._watch_status(fake_page)
        out["_watch_status 精确配对 id/platform/room 无错位"] = (
            seen_payload == [[{"id": "p_live", "platform": "bilibili", "room": "12345"}]]
        )

        # 5. 侧栏折叠后 _body 宽度即时重算（1280 宽：展开 1064 -> 收起 1200）
        win.show_page("overview")
        _pump(6)
        w_expanded = win._body.width()
        win.sidebar.set_collapsed(True)
        _pump(6)
        w_collapsed = win._body.width()
        win.sidebar.set_collapsed(False)
        _pump(6)
        w_restored = win._body.width()
        out["侧栏折叠后 _body 宽度增大"] = w_collapsed > w_expanded
        out["侧栏展开后 _body 宽度恢复"] = w_restored == w_expanded
    finally:
        _close_and_cleanup(win, conn)
    return out


# ---------- ④ SideBar 账号按钮单连接与菜单定位 ----------
def sidebar_account_menu_checks():
    out = {}
    host = QWidget()
    host.move(200, 150)
    host.resize(300, 600)
    block = qt_side.SideBlocks(host)
    block.move(10, 20)
    block.resize(216, 500)
    host.show()
    _pump(4)
    try:
        asked = []
        block.asked_account.connect(lambda: asked.append(True))

        # 拦截菜单 popup 坐标，验证使用 mapToGlobal 锚定在按钮正下方
        menu = block._rebuild_menu()
        popped_at = []
        menu.popup = lambda pt: popped_at.append(QPoint(pt))

        block.account.click()
        _pump(2)
        expected_pt = block.account.mapToGlobal(QPoint(0, block.account.height()))
        out["点击账号按钮不直接发射 asked_account"] = len(asked) == 0
        out["点击账号按钮弹出菜单且坐标为 mapToGlobal 按钮正下方"] = (
            len(popped_at) == 1 and popped_at[0] == expected_pt
        )

        # 通过菜单内「账户设置」项触发 asked_account
        setting_action = next(a for a in menu.actions() if a.text() == "账户设置")
        setting_action.trigger()
        out["点击菜单内账户设置发射 asked_account"] = len(asked) == 1
    finally:
        host.close()
        host.deleteLater()
        _pump(4)
    return out


def main():
    groups = (
        ("① 关窗与销毁后延迟回调安全", lifecycle_timer_checks),
        ("② 页面注册表、代数令牌与 _swap_in", registry_and_swap_checks),
        ("③ 主窗交互逻辑修复", interaction_checks),
        ("④ 侧栏账号菜单单连接与定位", sidebar_account_menu_checks),
    )
    good = total = 0
    for name, func in groups:
        print(f"\n[{name}]")
        out = func()
        good += sum(1 for v in out.values() if v)
        total += len(out)
        report(out)
    print(f"\n{good} / {total} 通过")
    sys.exit(0 if good == total else 1)


if __name__ == "__main__":
    main()
