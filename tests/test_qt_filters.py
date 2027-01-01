# -*- coding: utf-8 -*-
"""战绩页筛选栏控件单元测试（`code/qt_filters.py`）。

覆盖 `FilterPick` 初始化、切换、`set_items(value=None)` 重置为「全部」、省略 `value` 保持当前、
不存在值回退首项、空选项与信号防重入，以及 `FilterSeg` / `FilterBar` 重置联动。

运行：python tests/test_qt_filters.py
"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtfilters"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: E402, F401  别弹浏览器（要赶在项目代码之前 import）

from PySide6.QtWidgets import QApplication  # noqa: E402

import qt_filters  # noqa: E402
from qt_model import Query  # noqa: E402

app = QApplication.instance() or QApplication([])


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


def filter_pick_checks():
    out = {}
    pick = qt_filters.FilterPick("传奇", "全部传奇")
    out["初始化首项为全部且值为 None"] = (
        pick.combo.count() == 1
        and pick.combo.itemText(0) == "全部传奇"
        and pick.value() is None
    )

    emitted = []
    pick.picked.connect(emitted.append)

    items = [("wraith", "恶灵"), ("bloodhound", "寻血猎犬"), ("pathfinder", "探路者")]
    pick.set_items(items, "wraith")
    out["set_items 填充选项并选中指定值"] = (
        pick.combo.count() == 4
        and pick.value() == "wraith"
        and pick.combo.currentText() == "恶灵"
    )
    out["set_items 阻塞信号不触发 picked"] = len(emitted) == 0

    pick.combo.setCurrentIndex(2)
    out["手动切换选项触发 picked 信号"] = (
        pick.value() == "bloodhound"
        and emitted == ["bloodhound"]
    )

    # 省略 value 参数时保持当前选中
    pick.set_items(items)
    out["set_items 省略 value 时保持当前选中"] = (
        pick.value() == "bloodhound"
        and len(emitted) == 1
    )

    # 显式传入 value=None 必须重置为首项「全部」
    pick.set_items(items, None)
    out["set_items 显式传入 value=None 重置为全部"] = (
        pick.value() is None
        and pick.combo.currentIndex() == 0
        and pick.combo.currentText() == "全部传奇"
    )
    out["set_items 重置时阻塞信号防重入"] = len(emitted) == 1

    # 传入不存在的 value 时回退到首项「全部」
    pick.set_items(items, "wraith")
    pick.set_items(items, "nonexistent")
    out["set_items 传入不存在 value 回退到全部"] = (
        pick.value() is None
        and pick.combo.currentIndex() == 0
    )

    # 传入空选项列表时保留「全部」且不发信号
    pick.set_items(items, "pathfinder")
    pick.set_items([], None)
    out["set_items 空选项保留全部且无信号泄漏"] = (
        pick.combo.count() == 1
        and pick.value() is None
        and len(emitted) == 1
    )

    # 省略 value 但旧值已不在新列表中时回退到全部
    pick.set_items(items, "pathfinder")
    pick.set_items([("wraith", "恶灵")])
    out["set_items 省略 value 且旧值消失时回退全部"] = (
        pick.value() is None
        and pick.combo.currentIndex() == 0
    )

    pick.deleteLater()
    app.processEvents()
    return out


def filter_seg_and_bar_checks():
    out = {}
    seg = qt_filters.FilterSeg([("", "全部"), ("ranked", "排位"), ("pubs", "匹配")], title="模式")
    picked = []
    seg.picked.connect(picked.append)
    out["FilterSeg 默认选中首项"] = seg.key() == ""
    seg.pick("ranked")
    out["FilterSeg.pick 切换选中但不发信号"] = seg.key() == "ranked" and len(picked) == 0
    seg._buttons[2].click()
    out["FilterSeg 点击按钮切换并发出 picked"] = seg.key() == "pubs" and picked == ["pubs"]

    bar = qt_filters.FilterBar()
    changed = []
    bar.changed.connect(lambda: changed.append(True))
    bar.set_query(Query(legend="恶灵", map_name="世界尽头"), legends=["恶灵", "探路者"], maps=["世界尽头"])
    out["FilterBar.set_query 设置传奇与地图不发 changed"] = (
        bar.legend.value() == "恶灵"
        and bar.map_name.value() == "世界尽头"
        and len(changed) == 0
    )
    bar.set_query(Query(legend=None, map_name=None), legends=["恶灵", "探路者"], maps=["世界尽头"])
    out["FilterBar.set_query 传 None 可重置传奇与地图为全部"] = (
        bar.legend.value() is None
        and bar.map_name.value() is None
        and len(changed) == 0
    )

    seg.deleteLater()
    bar.deleteLater()
    app.processEvents()
    return out


groups = (
    ("filter_pick_checks", filter_pick_checks),
    ("filter_seg_and_bar_checks", filter_seg_and_bar_checks),
)


def main():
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
