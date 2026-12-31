"""对局详情卡契约测试（code/qt_detail.py）：账号同步顺序、取消收藏确认流、空队友可见性与截图事件清理。

运行：python tests/test_qt_detail.py
"""

import os
import pathlib
import sys
import tempfile
import webbrowser
from unittest import mock

_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(_ROOT / "code") not in sys.path:
    sys.path.insert(0, str(_ROOT / "code"))
if str(_ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(_ROOT / "tests"))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from fake_game import _TEMP, report  # noqa: E402  必须在项目代码前导入

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget  # noqa: E402

import panel_recordings  # noqa: E402
import panel_rows  # noqa: E402
import qt_detail  # noqa: E402
import storage  # noqa: E402


def _app():
    return QApplication.instance() or QApplication(["test_qt_detail"])


def _seed_db(name):
    db_path = pathlib.Path(tempfile.mkdtemp(prefix=f"{name}_", dir=_TEMP)) / "evo.db"
    conn = storage.connect(db_path)
    conn.execute("INSERT INTO game_accounts (account_id, confirmed, created_at) VALUES (10, 1, '2026-12-01')")
    conn.execute("INSERT INTO game_accounts (account_id, confirmed, created_at) VALUES (20, 1, '2026-12-01')")
    conn.execute("INSERT OR REPLACE INTO player_names (name_key, account_id, confirmed) VALUES ('alpha', 10, 1)")
    conn.execute("INSERT OR REPLACE INTO player_names (name_key, account_id, confirmed) VALUES ('beta', 20, 1)")
    mid1 = storage.insert_match(conn, {
        "ended_at": "2026-12-10 20:00:00",
        "mode": "ranked",
        "map": "世界尽头",
        "legend": "恶灵",
        "placement": 3,
        "kills": 4,
        "assists": 2,
        "knockdowns": 3,
        "damage": 1200,
        "survival_time": 600,
        "rp_delta": 45,
        "player_name": "Alpha",
        "account_id": 10,
        "needs_review": 0,
        "favorite": 1,
    })
    mid2 = storage.insert_match(conn, {
        "ended_at": "2026-12-10 20:30:00",
        "mode": "ranked",
        "map": "风暴点",
        "legend": "探路者",
        "placement": 5,
        "kills": 2,
        "assists": 1,
        "knockdowns": 1,
        "damage": 700,
        "survival_time": 420,
        "rp_delta": 12,
        "player_name": "Beta",
        "account_id": 20,
        "needs_review": 0,
        "favorite": 0,
    })
    conn.commit()
    return conn, mid1, mid2


def _view_for(conn, match_id, **overrides):
    row = storage.get_match(conn, match_id)
    view = panel_rows.view(row)
    view.update(overrides)
    return view


def _click_widget(widget):
    pos = QPointF(max(1.0, widget.width() / 2), max(1.0, widget.height() / 2))
    press = QMouseEvent(
        QEvent.Type.MouseButtonPress, pos, pos,
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QEvent.Type.MouseButtonRelease, pos, pos,
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, press)
    QApplication.sendEvent(widget, release)


def account_sync_checks(out):
    """修改或清空玩家名保存时，account_id 必须同步更新而不因先写库而早退。"""
    app = _app()
    conn, mid1, _ = _seed_db("detail_acct")
    detail = qt_detail.MatchDetail(conn)
    detail.resize(900, 500)
    detail.show()
    try:
        detail.set_match(_view_for(conn, mid1), mates=[])
        app.processEvents()

        # 修改为另一已登记账号的玩家名 -> account_id 同步到 20
        detail.player.setText("Beta")
        detail._save()
        row = storage.get_match(conn, mid1)
        out["改玩家名为已登记账号：player_name 与 account_id 同步更新"] = (
            row["player_name"] == "Beta" and row["account_id"] == 20
        )

        # 修改为未登记玩家名 -> account_id 清空为 None
        detail.player.setText("UnknownPlayer")
        detail._save()
        row = storage.get_match(conn, mid1)
        out["改玩家名为未登记账号：account_id 置为 None"] = (
            row["player_name"] == "UnknownPlayer" and row["account_id"] is None
        )

        # 重新挂回账号 20 后清空玩家名 -> account_id 显式置 None 且不抛 AttributeError
        storage.update_match(conn, mid1, {"player_name": "Beta", "account_id": 20})
        detail.set_match(_view_for(conn, mid1), mates=[])
        detail.player.setText("")
        detail._save()
        row = storage.get_match(conn, mid1)
        out["清空玩家名：player_name 与 account_id 均置为 None"] = (
            row["player_name"] is None and row["account_id"] is None
        )
    finally:
        detail.close()
        detail.deleteLater()
        app.processEvents()
        conn.close()


def favorite_confirm_checks(out):
    """取消收藏触发 confirm 时弹窗确认并经 finish_favorite 落库，取消则保持原状。"""
    app = _app()
    conn, mid1, _ = _seed_db("detail_fav")
    detail = qt_detail.MatchDetail(conn)
    detail.resize(900, 500)
    detail.show()
    toggled = []
    detail.favorite_toggled.connect(toggled.append)
    try:
        # 1. confirm + Yes (keep) -> 调用 finish_favorite 并落库 favorite=0
        calls = []

        def fake_fav(match_id, enabled, choice=None, expected_id=None, conn=None):
            calls.append((match_id, enabled, choice, expected_id))
            if not enabled and choice is None:
                return {"confirm": 701}
            return {}

        storage.update_match(conn, mid1, {"favorite": 1})
        detail.set_match(_view_for(conn, mid1), mates=[])
        toggled.clear()
        with (mock.patch.object(panel_recordings, "favorite_for_match", side_effect=fake_fav),
              mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as ask):
            detail._toggle_favorite()
        out["confirm 选保留录像：弹出确认框并带 keep 落库 favorite=0"] = (
            ask.call_count == 1
            and len(calls) == 2
            and calls[1] == (mid1, False, "keep", 701)
            and storage.get_match(conn, mid1)["favorite"] == 0
            and detail.fav_btn.text() == "收藏这一局"
            and toggled == [0]
        )

        # 2. confirm + No (remove) -> 调用 finish_favorite 并落库 favorite=0
        calls.clear()
        storage.update_match(conn, mid1, {"favorite": 1})
        detail.set_match(_view_for(conn, mid1), mates=[])
        toggled.clear()
        with (mock.patch.object(panel_recordings, "favorite_for_match", side_effect=fake_fav),
              mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as ask):
            detail._toggle_favorite()
        out["confirm 选同时取消录像：弹出确认框并带 remove 落库 favorite=0"] = (
            ask.call_count == 1
            and len(calls) == 2
            and calls[1] == (mid1, False, "remove", 701)
            and storage.get_match(conn, mid1)["favorite"] == 0
            and detail.fav_btn.text() == "收藏这一局"
            and toggled == [0]
        )

        # 3. confirm + Cancel -> 不落库、按钮文案不变、不发 favorite_toggled
        calls.clear()
        storage.update_match(conn, mid1, {"favorite": 1})
        detail.set_match(_view_for(conn, mid1), mates=[])
        toggled.clear()
        with (mock.patch.object(panel_recordings, "favorite_for_match", side_effect=fake_fav),
              mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel) as ask):
            detail._toggle_favorite()
        out["confirm 用户取消：不落库、按钮保持已收藏且不发信号"] = (
            ask.call_count == 1
            and len(calls) == 1
            and storage.get_match(conn, mid1)["favorite"] == 1
            and detail.fav_btn.text() == "已收藏"
            and toggled == []
        )

        # 4. warning / kept 响应 -> 不弹确认框并正常更新按钮和库状态
        for key, payload in (("warning", {"warning": "录像已变更"}), ("kept", {"kept": 702})):
            storage.update_match(conn, mid1, {"favorite": 1})
            detail.set_match(_view_for(conn, mid1), mates=[])
            toggled.clear()
            with (mock.patch.object(panel_recordings, "favorite_for_match", return_value=payload),
                  mock.patch.object(QMessageBox, "question") as ask):
                detail._toggle_favorite()
            out[f"返回 {key} 时不弹确认框并正常更新状态"] = (
                ask.call_count == 0
                and storage.get_match(conn, mid1)["favorite"] == 0
                and detail.fav_btn.text() == "收藏这一局"
                and toggled == [0]
            )
    finally:
        detail.close()
        detail.deleteLater()
        app.processEvents()
        conn.close()


def empty_mates_visibility_checks(out):
    """空队友时 evoDetailMatesGroup 保持可见，展示 MATE_NONE / MATE_NONE_REVIEW。"""
    app = _app()
    conn, mid1, _ = _seed_db("detail_mates")
    detail = qt_detail.MatchDetail(conn)
    detail.resize(900, 500)
    detail.show()
    try:
        mates_group = detail.card.findChild(QWidget, "evoDetailMatesGroup")

        detail.set_match(_view_for(conn, mid1, no_summary=False), mates=[])
        app.processEvents()
        empty_line = detail.mates_box.itemAt(0).widget()
        out["空队友（常规）：evoDetailMatesGroup 与空提示行均可见"] = (
            mates_group is not None
            and mates_group.isVisibleTo(detail)
            and empty_line is not None
            and empty_line.isVisibleTo(detail)
            and empty_line.name.text() == qt_detail.MATE_NONE
        )

        detail.set_match(_view_for(conn, mid1, no_summary=True), mates=[])
        app.processEvents()
        review_line = detail.mates_box.itemAt(0).widget()
        out["空队友（无总结页）：evoDetailMatesGroup 与 MATE_NONE_REVIEW 可见"] = (
            mates_group is not None
            and mates_group.isVisibleTo(detail)
            and review_line is not None
            and review_line.isVisibleTo(detail)
            and review_line.name.text() == qt_detail.MATE_NONE_REVIEW
        )
    finally:
        detail.close()
        detail.deleteLater()
        app.processEvents()
        conn.close()


def shot_cleanup_checks(out):
    """有截图切到无截图或坏图对局后，彻底清理点击回调、tooltip、手型属性与光标。"""
    app = _app()
    conn, mid1, mid2 = _seed_db("detail_shot")
    shot_file = _TEMP / "detail-valid-shot.png"
    QPixmap(320, 180).save(str(shot_file))
    storage.update_match(conn, mid1, {"evidence_path": str(shot_file)})

    detail = qt_detail.MatchDetail(conn)
    detail.resize(900, 500)
    detail.show()
    try:
        # 先切到有截图对局：确认点击能打开对应 URL
        detail.set_match(_view_for(conn, mid1), mates=[])
        app.processEvents()
        with mock.patch.object(webbrowser, "open") as fake_open:
            _click_widget(detail.evidence)
        out["有截图对局点击可打开当前对局截图链接"] = (
            fake_open.call_count == 1
            and fake_open.call_args[0][0].endswith(f"/evidence/{mid1}")
            and detail.evidence.toolTip() == "点击查看大图"
            and detail.evidence.cursor().shape() == Qt.CursorShape.PointingHandCursor
        )

        # 切换到无截图对局（has_evidence=False）
        detail.set_match(_view_for(conn, mid2), mates=[])
        app.processEvents()
        with mock.patch.object(webbrowser, "open") as fake_open:
            _click_widget(detail.evidence)
        out["切到无截图对局：点击不打开旧图且 tooltip/手型属性/光标已清理"] = (
            fake_open.call_count == 0
            and "mousePressEvent" not in detail.evidence.__dict__
            and detail.evidence.toolTip() == ""
            and not detail.evidence.property("_evo_hand_cursor")
            and detail.evidence.cursor().shape() != Qt.CursorShape.PointingHandCursor
        )

        # 再切回有截图对局，随后切到截图路径损坏/缺失对局（shot.isNull()）
        detail.set_match(_view_for(conn, mid1), mates=[])
        app.processEvents()
        broken_path = _TEMP / "detail-missing-shot.png"
        if broken_path.exists():
            broken_path.unlink()
        storage.update_match(conn, mid2, {"evidence_path": str(broken_path)})
        detail.set_match(_view_for(conn, mid2), mates=[])
        app.processEvents()
        with mock.patch.object(webbrowser, "open") as fake_open:
            _click_widget(detail.evidence)
        out["切到坏图/缺失截图对局：点击不打开旧图且交互状态已清理"] = (
            fake_open.call_count == 0
            and "mousePressEvent" not in detail.evidence.__dict__
            and detail.evidence.toolTip() == ""
            and not detail.evidence.property("_evo_hand_cursor")
            and detail.evidence.cursor().shape() != Qt.CursorShape.PointingHandCursor
        )
    finally:
        detail.close()
        detail.deleteLater()
        app.processEvents()
        conn.close()


def main():
    _app()
    checks = {}
    account_sync_checks(checks)
    favorite_confirm_checks(checks)
    empty_mates_visibility_checks(checks)
    shot_cleanup_checks(checks)
    return report(checks)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
