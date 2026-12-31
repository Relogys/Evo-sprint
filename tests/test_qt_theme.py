"""Qt 主题与样式表契约测试（code/qt_theme.py）。

四组（无头 QT_QPA_PLATFORM=offscreen）：
1. qss      —— _BASE_QSS 无非法注释，深浅主题后半段规则全部被真实 QApplication 解析生效，evoRecEmpty 保持 13px
2. nav      —— 设置页 8 个导航按钮伪状态独立，未选中时不常驻选中态，选中后切换高亮
3. listener —— follow_system 幂等替换、apply / unfollow_system 解绑、接收控件销毁后安全不抛 RuntimeError
4. icons    —— holly_pixmap / spark_pixmap / light_pixmap 2x DPR 逻辑坐标绘制（含奇数尺寸）居中且不裁切
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CODE = ROOT / "code"
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))
if str(HERE) not in sys.path:
    sys.path.insert(1, str(HERE))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, Signal  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget  # noqa: E402

import qt_theme  # noqa: E402

NAV_NAMES = (
    "evoNavGeneral",
    "evoNavSounds",
    "evoNavRecog",
    "evoNavVideo",
    "evoNavData",
    "evoNavStats",
    "evoNavEsports",
    "evoNavUpdate",
)


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _flush_deletes(app: QApplication) -> None:
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def _non_transparent_bbox(image: QImage):
    """返回非透明像素边界框 (min_x, min_y, max_x, max_y) 与数量，无像素返回 None。"""
    w, h = image.width(), image.height()
    min_x, min_y, max_x, max_y = w, h, -1, -1
    count = 0
    for y in range(h):
        for x in range(w):
            if image.pixelColor(x, y).alpha() > 0:
                count += 1
                if x < min_x:
                    min_x = x
                if y < min_y:
                    min_y = y
                if x > max_x:
                    max_x = x
                if y > max_y:
                    max_y = y
    if count == 0:
        return None
    return (min_x, min_y, max_x, max_y, count)


def qss_checks() -> dict[str, bool]:
    out = {}
    qss = qt_theme._BASE_QSS
    in_block = False
    bad_lines = []
    for lineno, line in enumerate(qss.splitlines(), 1):
        stripped = line.strip()
        if "/*" in stripped:
            in_block = True
        if not in_block:
            if stripped.startswith("#") and not re.match(r"^#[A-Za-z_][A-Za-z0-9_-]*", stripped):
                bad_lines.append(lineno)
            if "//" in stripped:
                bad_lines.append(lineno)
        if "*/" in stripped:
            in_block = False
    out["无非法 #: 或 // 注释行"] = len(bad_lines) == 0

    app = _app()
    for theme in ("dark", "light"):
        qt_theme.apply(app, theme)
        packs_val = QLabel("99")
        packs_val.setObjectName("evoPacksValue")
        packs_val.ensurePolished()
        out[f"{theme} 后半段 evoPacksValue 字号 26px 生效"] = (
            packs_val.font().pixelSize() == 26 and packs_val.font().bold()
        )

        wf_status = QLabel("ok")
        wf_status.setObjectName("evoRecZoomWfStatus")
        wf_status.ensurePolished()
        out[f"{theme} 末尾 evoRecZoomWfStatus 字号 12px 生效"] = (
            wf_status.font().pixelSize() == 12
        )

        rec_empty = QLabel("empty")
        rec_empty.setObjectName("evoRecEmpty")
        rec_empty.ensurePolished()
        out[f"{theme} evoRecEmpty 保持 13px 字号"] = rec_empty.font().pixelSize() == 13
    return out


def nav_checks() -> dict[str, bool]:
    out = {}
    app = _app()
    qt_theme.apply(app, "dark")

    # 静态解析检查：hover / checked 行中 8 个按钮均携带对应伪状态
    qss = qt_theme._BASE_QSS
    out["8 个导航按钮均带 :hover 伪状态"] = all(f"QPushButton#{name}:hover" in qss for name in NAV_NAMES)
    out["8 个导航按钮均带 :checked 伪状态"] = all(f"QPushButton#{name}:checked" in qss for name in NAV_NAMES)

    # 真实控件渲染检查：未选中时 8 个按钮均不应呈现 $card 选中底色，选中后首项与末项切换为 $card
    card_hex = qt_theme.colors("dark")["card"].lower()
    btns = []
    unchecked_bgs = []
    for name in NAV_NAMES:
        btn = QPushButton(name)
        btn.setObjectName(name)
        btn.setCheckable(True)
        btn.setChecked(False)
        btn.resize(120, 36)
        btn.ensurePolished()
        unchecked_bgs.append(btn.grab().toImage().pixelColor(10, 4).name().lower())
        btns.append(btn)

    out["未选中时 8 个导航按钮均不常驻 $card 选中底色"] = all(bg != card_hex for bg in unchecked_bgs)

    btns[0].setChecked(True)
    btns[0].ensurePolished()
    btns[-1].setChecked(True)
    btns[-1].ensurePolished()

    out["选中后首项与末项背景均切换为 $card"] = (
        btns[0].grab().toImage().pixelColor(10, 4).name().lower() == card_hex
        and btns[-1].grab().toImage().pixelColor(10, 4).name().lower() == card_hex
    )
    return out


class _FakeHints(QObject):
    colorSchemeChanged = Signal(object)

    def __init__(self, scheme=Qt.ColorScheme.Dark):
        super().__init__()
        self._scheme = scheme

    def colorScheme(self):
        return self._scheme

    def set_scheme(self, scheme):
        self._scheme = scheme
        self.colorSchemeChanged.emit(scheme)


class _FakeApp:
    """最小 app 替身：承载真实 Qt Signal 的 styleHints，记录 setPalette/setStyleSheet 变更。"""

    def __init__(self, scheme=Qt.ColorScheme.Dark):
        self._hints = _FakeHints(scheme)
        self.style_sheets: list[str] = []
        self.palettes = []
        self.style_name = None

    def styleHints(self):
        return self._hints

    def setStyle(self, name):
        self.style_name = name

    def setPalette(self, pal):
        self.palettes.append(pal)

    def setStyleSheet(self, text):
        self.style_sheets.append(text)

    def setFont(self, _font):
        pass


def listener_checks() -> dict[str, bool]:
    out = {}
    app = _app()

    # 1. 重复调用 follow_system 幂等替换，不叠加触发
    fake = _FakeApp(Qt.ColorScheme.Dark)
    calls_a: list[str] = []
    calls_b: list[str] = []
    qt_theme.follow_system(fake, on_change=calls_a.append)
    qt_theme.follow_system(fake, on_change=calls_b.append)
    fake.styleHints().set_scheme(Qt.ColorScheme.Light)
    out["重复调用 follow_system 仅触发最新监听"] = (
        calls_a == ["dark"] and calls_b == ["dark", "light"]
    )

    # 2. apply() 切回手动主题后自动解绑，系统变色不再覆盖样式
    qt_theme.apply(fake, "dark")
    before_sheets = len(fake.style_sheets)
    fake.styleHints().set_scheme(Qt.ColorScheme.Dark)
    fake.styleHints().set_scheme(Qt.ColorScheme.Light)
    out["apply 手动主题后系统变色不再覆盖样式"] = (
        len(fake.style_sheets) == before_sheets and calls_b == ["dark", "light"]
    )

    # 3. unfollow_system 显式解绑且无连接时重复调用幂等安全
    has_unfollow = hasattr(qt_theme, "unfollow_system")
    out["提供 unfollow_system 接口"] = has_unfollow
    if has_unfollow:
        calls_c: list[str] = []
        qt_theme.follow_system(fake, on_change=calls_c.append)
        qt_theme.unfollow_system(fake)
        qt_theme.unfollow_system(fake)
        fake.styleHints().set_scheme(Qt.ColorScheme.Dark)
        out["unfollow_system 解绑后不再回调且幂等"] = calls_c == ["light"]
    else:
        out["unfollow_system 解绑后不再回调且幂等"] = False

    # 4. 接收控件销毁后触发 colorSchemeChanged 不抛 RuntimeError 且不调用回调
    widget = QWidget()
    widget_calls: list[str] = []

    def _on_widget_theme(theme):
        widget.setProperty("last_theme", theme)
        widget_calls.append(theme)

    fake2 = _FakeApp(Qt.ColorScheme.Dark)
    try:
        qt_theme.follow_system(fake2, on_change=_on_widget_theme, receiver=widget)
    except TypeError:
        # 基线版本尚不支持 receiver 参数，回退无 receiver 调用以复现销毁崩溃
        qt_theme.follow_system(fake2, on_change=_on_widget_theme)

    widget.deleteLater()
    _flush_deletes(app)
    slot_errors: list[BaseException] = []
    prev_hook = sys.excepthook
    sys.excepthook = lambda _t, exc, _tb: slot_errors.append(exc)
    try:
        fake2.styleHints().set_scheme(Qt.ColorScheme.Light)
    except RuntimeError as exc:
        slot_errors.append(exc)
    finally:
        sys.excepthook = prev_hook
    out["接收控件销毁后系统变色不抛 RuntimeError"] = (
        not shiboken6.isValid(widget) and not slot_errors and widget_calls == ["dark"]
    )

    # 5. 绑定方法所属 QObject 销毁后也能自动受保护
    class _ReceiverWidget(QWidget):
        def __init__(self):
            super().__init__()
            self.seen: list[str] = []

        def on_theme(self, theme):
            self.setProperty("bound_theme", theme)
            self.seen.append(theme)

    bound = _ReceiverWidget()
    fake3 = _FakeApp(Qt.ColorScheme.Dark)
    qt_theme.follow_system(fake3, on_change=bound.on_theme)
    bound.deleteLater()
    _flush_deletes(app)
    bound_errors: list[BaseException] = []
    prev_hook = sys.excepthook
    sys.excepthook = lambda _t, exc, _tb: bound_errors.append(exc)
    try:
        fake3.styleHints().set_scheme(Qt.ColorScheme.Light)
    except RuntimeError as exc:
        bound_errors.append(exc)
    finally:
        sys.excepthook = prev_hook
    out["绑定方法宿主销毁后系统变色不抛 RuntimeError"] = not bound_errors

    # 6. 真实 QApplication.styleHints().colorSchemeChanged 信号连通与解绑
    real_calls: list[str] = []
    qt_theme.follow_system(app, on_change=real_calls.append)
    app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Light)
    qt_theme.apply(app, "dark")
    before_real = len(real_calls)
    app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Dark)
    app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Light)
    out["真实 QApplication 信号响应且 apply 后解绑"] = (
        "light" in real_calls and len(real_calls) == before_real
    )
    return out


def icons_checks() -> dict[str, bool]:
    out = {}
    _app()

    # 1. spark_pixmap：居中对称四角星（默认偶数 10 与奇数 11）
    for sz in (10, 11):
        pix = qt_theme.spark_pixmap("#FFD264", size=sz)
        img = pix.toImage()
        bbox = _non_transparent_bbox(img)
        w = sz * 2
        center_alpha = img.pixelColor(sz, sz).alpha()
        corners_clear = all(
            img.pixelColor(x, y).alpha() == 0
            for x, y in ((0, 0), (w - 1, 0), (0, w - 1), (w - 1, w - 1))
        )
        out[f"spark_pixmap({sz}) 2x DPR 且居中不裁切"] = (
            pix.devicePixelRatio() == 2.0
            and pix.width() == w
            and pix.height() == w
            and bbox is not None
            and center_alpha == 255
            and corners_clear
        )

    # 2. holly_pixmap：冬青叶与果点落在 2x 画布内（不偏移裁切到右下角外）
    for sz in (24, 25):
        pix = qt_theme.holly_pixmap("#3BA55D", size=sz)
        img = pix.toImage()
        bbox = _non_transparent_bbox(img)
        # 在逻辑 24×24 内，两片叶与两颗果主要分布在 y ∈ [0..14] 逻辑坐标（物理 y ∈ [0..28]）
        # 错误乘 2 时会偏移到物理 y ∈ [16..48] 且右半叶和右侧果完全裁切出右边界
        out[f"holly_pixmap({sz}) 2x DPR 且上下左右不裁切"] = (
            pix.devicePixelRatio() == 2.0
            and pix.width() == sz * 2
            and pix.height() == sz * 2
            and bbox is not None
            and bbox[0] <= 4
            and bbox[2] <= sz * 2 - 1
            and bbox[3] < int(sz * 2 * 0.75)
        )

    # 3. light_pixmap：灯泡本体与高光居中（默认 6 与奇数 7）
    for sz in (6, 7):
        pix = qt_theme.light_pixmap("#FF5466", size=sz)
        img = pix.toImage()
        w, h = sz, int(sz * 8 / 6)
        pad = 4
        exp_w, exp_h = (w + pad * 2) * 2, (h + pad * 2) * 2
        # 中心像素应为不透明灯泡本体（alpha == 255）；错误乘 2 时中心像素只是半透明光晕（alpha < 255）
        center_alpha = img.pixelColor(exp_w // 2, exp_h // 2).alpha()
        # 左上角内部灯泡起点附近 (pad*2 + 2, pad*2 + 2) 也应为本体不透明像素
        tl_bulb_alpha = img.pixelColor(pad * 2 + 2, pad * 2 + 2).alpha()
        out[f"light_pixmap({sz}) 2x DPR 且本体居中不裁切"] = (
            pix.devicePixelRatio() == 2.0
            and pix.width() == exp_w
            and pix.height() == exp_h
            and center_alpha == 255
            and tl_bulb_alpha == 255
        )

    return out


GROUPS = (
    ("qss", qss_checks),
    ("nav", nav_checks),
    ("listener", listener_checks),
    ("icons", icons_checks),
)


def main() -> bool:
    total = passed = 0
    for name, fn in GROUPS:
        res = fn()
        good = sum(1 for v in res.values() if v)
        total += len(res)
        passed += good
        print(f"{name}：{good} / {len(res)} 通过")
        for key, value in res.items():
            if not value:
                print(f"  ❌ {key}")
    print(f"\n{passed} / {total} 通过")
    return passed == total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
