# -*- coding: utf-8 -*-
"""自定义折行布局 WrapBox 与 _Item 的无头契约测试。

单独跑：python tests/test_qt_layouts.py
覆盖 PySide6 布局协议（expandingDirections / alignment / isEmpty）、
非零原点 setGeometry、middle 垂直居中、隐藏控件不占空间与 takeAt 清理 _right。
"""

import os
import pathlib
import sys

CODE = str(pathlib.Path(__file__).resolve().parent.parent / "code")
TESTS = str(pathlib.Path(__file__).resolve().parent)
for entry in (CODE, TESTS):
    if entry not in sys.path:
        sys.path.insert(0, entry)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）

from PySide6.QtCore import QRect, QSize, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QWidget  # noqa: E402

import qt_layouts as L  # noqa: E402

app = QApplication.instance() or QApplication([])


def _box_widget(width, height, parent=None):
    w = QLabel("", parent)
    w.setFixedSize(width, height)
    return w


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


def protocol_checks():
    out = {}
    host = QWidget()
    box = L.WrapBox(host, spacing=8, align="bottom")
    w_vis = _box_widget(60, 20, host)
    w_hid = _box_widget(60, 20, host)
    w_hid.hide()
    box.addWidget(w_vis)
    box.addWidget(w_hid)

    item_vis = box.itemAt(0)
    item_hid = box.itemAt(1)
    item_none = L._Item(None)

    out["_Item.isEmpty 可见控件为 False"] = item_vis.isEmpty() is False
    out["_Item.isEmpty 隐藏控件为 True"] = item_hid.isEmpty() is True
    out["_Item.isEmpty 空控件为 True"] = item_none.isEmpty() is True

    try:
        item_dir = item_vis.expandingDirections()
        out["_Item.expandingDirections 返回 Qt.Orientation"] = isinstance(item_dir, Qt.Orientation)
    except Exception:
        out["_Item.expandingDirections 返回 Qt.Orientation"] = False

    try:
        align = item_vis.alignment()
        out["_Item.alignment 返回 Qt.AlignmentFlag(0)"] = align == Qt.AlignmentFlag(0)
    except Exception:
        out["_Item.alignment 返回 Qt.AlignmentFlag(0)"] = False

    try:
        box_dir = box.expandingDirections()
        out["WrapBox.expandingDirections 返回 Horizontal"] = box_dir == Qt.Orientation.Horizontal
    except Exception:
        out["WrapBox.expandingDirections 返回 Horizontal"] = False

    return out


def geometry_checks():
    out = {}

    # 1. 非零原点 setGeometry(QRect(20, 30, ...)) + super().setGeometry(rect)
    host = QWidget()
    box = L.WrapBox(host, spacing=10, align="bottom")
    box.setContentsMargins(4, 6, 4, 6)
    a = _box_widget(80, 20, host)
    b = _box_widget(80, 40, host)
    c = _box_widget(80, 20, host)
    box.addWidget(a)
    box.addWidget(b)
    box.addWidget(c)
    target = QRect(20, 30, 180, 200)
    box.setGeometry(target)

    out["setGeometry 同步 super().geometry 原点"] = (
        box.geometry().x() == 20 and box.geometry().y() == 30 and box.geometry().width() == 180
    )
    # left_edge = 20 + 4 = 24, top_edge = 30 + 6 = 36, usable = 180 - 8 = 172
    # 第一行放 a(80) + 10 + b(80) = 170 <= 172, tall = 40; bottom 对齐 a.y = 36 + 20 = 56, b.y = 36
    # 第二行放 c(80): y = 36 + 40 + 10 = 86, x = 24
    out["非零原点第一行首项坐标正确"] = a.pos().x() == 24 and a.pos().y() == 56
    out["非零原点第一行次项坐标正确"] = b.pos().x() == 114 and b.pos().y() == 36
    out["非零原点折行第二行坐标正确"] = c.pos().x() == 24 and c.pos().y() == 86
    out["heightForWidth 与非零原点高度一致"] = box.heightForWidth(180) == (6 + 40 + 10 + 20 + 6)

    # 2. middle 垂直居中对齐
    host_mid = QWidget()
    mid = L.WrapBox(host_mid, spacing=8, align="middle")
    tall_w = _box_widget(50, 40, host_mid)
    short_w = _box_widget(50, 16, host_mid)
    mid.addWidget(tall_w)
    mid.addWidget(short_w)
    mid.setGeometry(QRect(10, 20, 200, 100))
    # tall = 40, short = 16 -> offset = (40 - 16) // 2 = 12 -> short.y = 20 + 12 = 32
    out["middle 对齐垂直居中正确"] = tall_w.pos().y() == 20 and short_w.pos().y() == 32

    # 3. 隐藏控件不占空间也不导致折行错位
    host_hid = QWidget()
    hid_box = L.WrapBox(host_hid, spacing=10, align="top")
    w1 = _box_widget(60, 20, host_hid)
    w_hidden = _box_widget(150, 50, host_hid)
    w_hidden.hide()
    w2 = _box_widget(60, 20, host_hid)
    hid_box.addWidget(w1)
    hid_box.addWidget(w_hidden)
    hid_box.addWidget(w2)
    hid_box.setGeometry(QRect(0, 0, 140, 100))
    # 60 + 10 + 60 = 130 <= 140，隐藏控件不应把 w2 挤到第二行也不应撑高行高
    out["隐藏控件不挤占折行位置"] = w1.pos().x() == 0 and w2.pos().x() == 70 and w2.pos().y() == 0
    out["隐藏控件不撑高 heightForWidth"] = hid_box.heightForWidth(140) == 20

    # 4. takeAt 同步清理 _right 并调用 invalidate()
    host_take = QWidget()
    take_box = L.WrapBox(host_take, spacing=8)
    left_w = _box_widget(60, 20, host_take)
    right_w = _box_widget(50, 20, host_take)
    take_box.addWidget(left_w)
    take_box.addWidget(right_w)
    take_box.push_right(right_w)

    invalidated = []
    orig_invalidate = take_box.invalidate

    def spy_invalidate():
        invalidated.append(True)
        return orig_invalidate()

    take_box.invalidate = spy_invalidate
    taken = take_box.takeAt(1)
    out["takeAt 返回被移除的 item"] = taken is not None and taken.widget() is right_w
    out["takeAt 同步清理 _right"] = right_w not in take_box._right
    out["takeAt 触发 invalidate"] = len(invalidated) >= 1
    out["takeAt 越界返回 None"] = take_box.takeAt(5) is None and take_box.takeAt(-1) is None

    # 5. 移除 _right 后再排版不残留空位或报错
    take_box.setGeometry(QRect(0, 0, 200, 100))
    out["清理 _right 后剩余项排版正常"] = left_w.pos().x() == 0 and left_w.size() == QSize(60, 20)

    return out


def main():
    groups = (("protocol_checks", protocol_checks), ("geometry_checks", geometry_checks))
    good = total = 0
    for name, func in groups:
        print(f"[{name}]")
        out = func()
        good += sum(1 for value in out.values() if value)
        total += len(out)
        report(out)
    print(f"{good} / {total} 通过")
    return good == total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
