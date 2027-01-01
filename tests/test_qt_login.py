# -*- coding: utf-8 -*-
"""平台登录窗口的测试（阶段 5 第 45 轮，code/qt_login.py + 摘壳那四件）。

单独跑：python tests/test_qt_login.py
三组：logic_checks 纯逻辑（配置、存凭证地址、Cookie 判定、文案、轮询的算法）
     + dialog_checks 那个小窗口（没装 WebEngine 时的退化、信号版收 Cookie、交给后台、玩家自己关）
     + shell_checks 摘壳（login_window 只剩纯逻辑、requirements 没有 pywebview/pythonnet、evo.spec 没有 webview2 datas）
"""

import os
import pathlib
import re
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


import login_window  # noqa: E402
import qt_login as L  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

CFG = {
    "douyu": {"name": "斗鱼", "login_page": "https://passport.douyu.com/h5/login",
              "login_domains": ["https://www.douyu.com", "https://passport.douyu.com"],
              "login_signals": ["acf_auth", "dy_auth"], "user_agent": "Mozilla/5.0"},
    "bad_page": {"name": "X", "login_page": "http://passport.invalid", "login_domains": ["https://a"],
                 "login_signals": ["s"]},
    "bad_domains": {"name": "X", "login_page": "https://a", "login_domains": [], "login_signals": ["s"]},
    "http_domain": {"name": "X", "login_page": "https://a", "login_domains": ["http://b"],
                    "login_signals": ["s"]},
    "bad_signals": {"name": "X", "login_page": "https://a", "login_domains": ["https://b"],
                    "login_signals": []},
    "no_name": {"login_page": "https://a", "login_domains": ["https://b"], "login_signals": ["s"]},
    "huya": {"name": "虎牙"},
}
COOKIES = [("dy_did", "1"), ("acf_auth", "T"), ("dy_auth", ""), ("x", "2")]

_good = 0
_total = 0


def ck(name, got, want):
    global _good, _total
    _total += 1
    if got == want:
        _good += 1
        return True
    print(f"  ❌ {name}: {got!r} 期望 {want!r}")
    return False


def _have_webengine():
    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401  PLC0415

        return True
    except ImportError:
        return False


HAVE_WEBENGINE = _have_webengine()
if HAVE_WEBENGINE:
    from PySide6.QtWebEngineCore import QWebEngineProfile  # noqa: E402  PLC0415


def report():
    return f"{_good} / {_total} 通过"


def reset():
    global _good, _total
    _good = _total = 0


class FakeCookie:
    def __init__(self, name, value, domain=".douyu.com"):
        self.name = name
        self.value = value
        self.domain = domain


def logic_checks():
    reset()
    ck("window_title", L.window_title("斗鱼"), "登录斗鱼 · Evo")
    ck("login_button", L.login_button("斗鱼"), "登录斗鱼看原画")
    ck("login_button 空", L.login_button(""), L.BTN_LOGIN)
    ck("hint_text 好了", L.hint_text(L.STATE_DONE, "斗鱼"), "斗鱼登录好了")
    ck("hint_text 没存上", L.hint_text(L.STATE_FAILED), L.HINT_FAIL)
    ck("hint_text 没存上带话", L.hint_text(L.STATE_FAILED, detail="面板 500"), "面板 500")
    ck("hint_text 没配置", L.hint_text(L.STATE_NOCFG, "虎牙"), "虎牙没有官方登录页，去网页上看吧。")
    ck("hint_text 开着", L.hint_text(L.STATE_OPEN, "斗鱼"),
       "在弹出的窗口里登录斗鱼，登录好了这里自动关。原画清晰度要登录了才有。")
    got = L.login_config(CFG, "douyu")
    ck("login_config 有", (got["name"], got["user_agent"]), ("斗鱼", "Mozilla/5.0"))
    ck("login_config 页", got["page"], "https://passport.douyu.com/h5/login")
    ck("login_config 域", got["domains"], ["https://www.douyu.com", "https://passport.douyu.com"])
    ck("login_config 信号", got["signals"], {"acf_auth", "dy_auth"})
    ck("login_config 没名字", L.login_config(CFG, "no_name")["name"], "no_name")
    ck("login_config 没这个平台", L.login_config(CFG, "nope"), None)
    ck("login_config 不是 dict", L.login_config(CFG, "huya"), None)
    ck("login_config 空", L.login_config({}, "douyu"), None)
    ck("login_config 页不是 https", L.login_config(CFG, "bad_page"), None)
    ck("login_config 域空", L.login_config(CFG, "bad_domains"), None)
    ck("login_config 域不是 https", L.login_config(CFG, "http_domain"), None)
    ck("login_config 信号空", L.login_config(CFG, "bad_signals"), None)
    ck("save_url", L.save_url("http://127.0.0.1:5123/esports/live/watch", "douyu"),
       "http://127.0.0.1:5123/esports/login/douyu/save")
    ck("save_url https", L.save_url("https://127.0.0.1:5123/", "douyu"), None)
    ck("save_url 别的主机", L.save_url("http://example.invalid:5123/", "douyu"), None)
    ck("save_url 没端口", L.save_url("http://127.0.0.1/", "douyu"), None)
    ck("save_url 转义", L.save_url("http://127.0.0.1:5123/", "a/../b"),
       "http://127.0.0.1:5123/esports/login/a%2F..%2Fb/save")
    ck("save_url 空", L.save_url("", "douyu"), None)
    ck("signed_in 有", L.signed_in([("dy_did", "1"), ("dy_auth", "T")], {"dy_auth"}), True)
    ck("signed_in 值空", L.signed_in([("dy_auth", "")], {"dy_auth"}), False)
    ck("signed_in 没", L.signed_in(COOKIES, {"nope"}), False)
    ck("signed_in 空", L.signed_in([], {"dy_auth"}), False)
    ck("cookie_text", L.cookie_text(COOKIES), "dy_did=1; acf_auth=T; x=2")
    ck("cookie_text 同名", L.cookie_text([("dy_did", "first"), ("dy_did", "second")]), "dy_did=second")
    ck("cookie_text 空", L.cookie_text([]), "")
    ck("cookie_names", L.cookie_names(COOKIES), ["dy_did", "acf_auth", "x"])
    ck("signal_found", L.signal_found(COOKIES, {"dy_auth", "acf_auth"}), ["acf_auth"])
    plan = L.watch_plan(got, "http://127.0.0.1:5123/s", "tok")
    ck("watch_plan 标题", plan["title"], "登录斗鱼 · Evo")
    ck("watch_plan 地址", plan["url"], "http://127.0.0.1:5123/s")
    ck("watch_plan 口令", plan["token"], "tok")
    ck("watch_plan 大小", (plan["size"], plan["min"]), (L.SIZE, L.MIN_SIZE))
    ck("watch_plan 秒数", (plan["poll"], plan["settle"]), (L.POLL, L.SETTLE))
    ck("watch_plan 信号", plan["signals"], {"acf_auth", "dy_auth"})
    ck("openable", L.openable(got, "u", "t"), {"ok": True, "raise": False, "why": ""})
    ck("openable 已开", L.openable(got, "u", "t", already=1), {"ok": True, "raise": True, "why": ""})
    ck("openable 没配置", L.openable(None, "u", "t"), {"ok": False, "why": L.STATE_NOCFG})
    ck("openable 没地址", L.openable(got, "", "t"), {"ok": False, "why": "nourl"})
    ck("openable 没口令", L.openable(got, "u", ""), {"ok": False, "why": "notoken"})
    ck("poll_once", (L.poll_once(COOKIES, {"dy_auth"}, False), L.poll_once(COOKIES, {"dy_auth"}, True)),
       (False, False))
    ck("poll_once 命中", L.poll_once([("dy_auth", "T")], {"dy_auth"}, False), True)
    ck("delete_plan", L.delete_plan(COOKIES), [("dy_did", "1"), ("acf_auth", "T"), ("x", "2")])
    ck("state_after", (L.state_after(True), L.state_after(False)), (L.STATE_DONE, L.STATE_FAILED))
    ck("常量", (L.SIZE, L.MIN_SIZE, L.POLL, L.SETTLE), ((460, 780), (360, 560), 1.0, 1.5))
    ck("login_window 的纯逻辑还在", [hasattr(login_window, one) for one in
                                    ("config", "save_url", "signed_in", "cookie_text", "post")],
       [True] * 5)
    ck("两边 config 一样", L.login_config(login_window.PLATFORMS, "douyu")["page"],
       login_window.config("douyu")["page"])
    return report()


def dialog_checks():
    reset()
    cfg = L.login_config(login_window.PLATFORMS, "douyu")
    box = L.LoginDialog(cfg, "http://127.0.0.1:5123/s", "tok")
    ck("标题", box.windowTitle(), "登录斗鱼 · Evo")
    ck("大小", (box.size().width(), box.size().height()), (460, 780))
    ck("最小", (box.minimumWidth(), box.minimumHeight()), (360, 560))
    # ⚠ **两档**：`PySide6-WebEngine` 是 requirements.txt 里注释掉的可选包。装上了走真浏览器
    # 那一支（第 96 轮 2026-12-22 装上的；那一支**从来没人量过** —— PySide6 的
    # `QWebEngineView` 没有 `setProfile`（C++ 那边有），只有 `setPage`，profile 挂在 page 上）；
    # 没装走退化那一支。原来两条都写死「退化」，装上了就全红
    if HAVE_WEBENGINE:
        ck("装了 WebEngine：真浏览器那一支", (box.state, box._view is not None), (L.STATE_OPEN, True))
        ck("profile 挂在 page 上（不是 view.setProfile）",
           (box._profile is not None, box._view.page().profile() is box._profile), (True, True))
        # 「只放内存、不落盘」量的是**构造那句不给 persistentName**：Qt 认出来以后把
        # `persistentStoragePath()` 指到一个 `…/QtWebEngine/OffTheRecord`（内存档的临时目录），
        # 而不是 `…/QtWebEngine/<名字>` 那种落盘的
        ck("Cookie 策略不是强制落盘",
           box._profile.persistentCookiesPolicy() !=
           QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies, True)
        ck("存储目录是 OffTheRecord 那一档（不给 persistentName 的效果）",
           box._profile.persistentStoragePath().replace("\\", "/").endswith("OffTheRecord"), True)
        ck("cookie store 拿得到", box._profile.cookieStore() is not None, True)
    else:
        ck("没装 WebEngine 就退化", (box.state, box._view), (L.STATE_NOCFG, None))
        ck("退化写了提示", "虎牙" not in box.tip.text(), True)
        ck("提示里有斗鱼", box.tip.text().startswith("虎牙") or "斗鱼" in box.tip.text(), True)
    ck("自己那一步", box.cancelled(), box)
    ck("取消后状态", box.state, L.STATE_IDLE)
    box2 = L.LoginDialog(cfg, "http://127.0.0.1:5123/s", "tok")
    box2._profile = object()  # 骗过退化那条
    box2.state = L.STATE_OPEN
    box2._on_cookie(FakeCookie("dy_did", "1"))
    ck("收着一条", box2.cookies(), [("dy_did", "1")])  # .douyu.com 命中 www.douyu.com
    box2._on_cookie(FakeCookie("dy_did", "1"))
    ck("同名的不重复", len(box2.cookies()), 1)
    box2._on_cookie(FakeCookie("dy_auth", "T"))
    ck("同域收到", len(box2.cookies()), 2)
    box3 = L.LoginDialog(cfg, "http://127.0.0.1:5123/s", "tok")
    box3._on_cookie(FakeCookie("dy_auth", "T", domain=".other.com"))
    ck("别的域不收", box3.cookies(), [])
    box4 = L.LoginDialog(cfg, "http://127.0.0.1:5123/s", "tok")
    box4._on_cookie(FakeCookie("", ""))
    ck("空的不要", box4.cookies(), [])
    box5 = L.LoginDialog(cfg, "http://127.0.0.1:5123/s", "tok")
    got = []
    box5.asked_done.connect(lambda state: got.append(state))
    box5._hand_over = lambda: (got.append("hand"), box5)[1]
    box5._hand_over()
    ck("_hand_over 接上了", got, ["hand"])
    ck("delete_plan 全给", L.delete_plan(box5.found), [])
    box6 = L.LoginDialog(cfg, "http://127.0.0.1:5123/s", "tok")
    closed = []
    box6.asked_close.connect(lambda state: closed.append(state))
    box6.state = L.STATE_OPEN
    box6.cancelled()
    ck("关的时候发一次", closed, [L.STATE_IDLE])
    ck("关完状态", box6.state, L.STATE_IDLE)
    box7 = L.LoginDialog(cfg, "http://127.0.0.1:5123/s", "tok")
    box7.start()
    ck("start 不炸", box7._view if not HAVE_WEBENGINE else box7._view is not None,
       None if not HAVE_WEBENGINE else True)
    ck("apply_theme", box7.apply_theme() is box7, True)
    ck("cookies 拷一份", box7.cookies(), [])
    got2 = L.attach_login(box7, box7)
    ck("attach_login", (list(got2), got2["state"]), (["dialog", "page", "open", "state"], L.STATE_IDLE))
    ck("open_login_of 没开", L.open_login_of("nope"), False)
    return report()


def open_login_checks():
    """⚠ 第 148 轮（PR #297 评审）：`open_login` 缓存里躺着的隐形弹窗。

    右上角 X 关掉的那个不走 `close_login`、`destroyed` 也不发——缓存里留着它，
    再开命中就 `raise_()` 一下返回 ok，屏幕上什么都没有。看不见就当没开过，重新建。
    真开着的那一个照旧命中缓存（raise 激活、不重建）。cfg 传**整份 platforms 字典**
    （`login_config` 要 `(found or {}).get(platform)`；dialog_checks 里那份是已经
    拆好的单项，传进去永远 None → 全走 nocfg 那一支）。"""
    reset()
    import login_window

    cfg = login_window.PLATFORMS          # 整份字典
    saver = lambda text: text             # noqa: E731
    ghost = L.LoginDialog(L.login_config(cfg, "douyu"), "http://127.0.0.1:5123/s", "tok", saver=saver)
    L._OPEN["douyu"] = ghost              # 建了、没 show——右上角 X 关掉后的样子
    res = L.open_login(None, "douyu", "tok", cfg=cfg, saver=saver)
    ck("隐形弹窗不当已开", (res.get("ok"), res.get("raise")), (True, False))
    ck("缓存换成新建的", L._OPEN.get("douyu") is not ghost, True)
    #: 真开着的那一个：命中缓存 raise 激活、不重建
    alive_box = L._OPEN.get("douyu")
    alive_box.show()
    again = L.open_login(None, "douyu", "tok", cfg=cfg, saver=saver)
    ck("真开着命中缓存", (again.get("ok"), again.get("raise"), again.get("why")), (True, True, ""))
    ck("还是那一个", L._OPEN.get("douyu") is alive_box, True)
    alive_box.close()
    # 关窗后立即重开（deleteLater 尚未执行），随后 processEvents() 触发旧弹窗 destroyed
    # 不得误删新弹窗在 _OPEN 中的缓存
    reopen = L.open_login(None, "douyu", "tok", cfg=cfg, saver=saver)
    new_box = L._OPEN.get("douyu")
    ck("关窗后立即重开建新弹窗", (reopen.get("ok"), reopen.get("raise"), new_box is not None and new_box is not alive_box),
       (True, False, True))
    app.processEvents()
    ck("旧弹窗延迟销毁不误删新弹窗缓存", L._OPEN.get("douyu") is new_box, True)
    ck("close_login 仍可命中新弹窗", L.close_login("douyu"), True)
    app.processEvents()
    ck("关闭新弹窗并处理事件后缓存清空", L._OPEN.get("douyu"), None)
    # 正常关窗（不经 close_login）后，当前实例的 destroyed 仍应自动清理缓存
    reopen2 = L.open_login(None, "douyu", "tok", cfg=cfg, saver=saver)
    box3 = L._OPEN.get("douyu")
    ck("再次打开成功", (reopen2.get("ok"), box3 is not None), (True, True))
    box3.close()
    app.processEvents()
    ck("正常关窗后 destroyed 回调自动清理缓存", L._OPEN.get("douyu"), None)
    return report()


def shell_checks():
    reset()
    lw = (REPO / "code" / "login_window.py").read_text(encoding="utf-8", errors="replace")
    ck("login_window 行数 ≤ 90", len(lw.splitlines()) <= 90, True)
    ck("没有 import webview", "import webview" in lw, False)
    ck("没有 pythonnet", "pythonnet" in lw and "System" in lw, False)
    ck("没有 CoreWebView2", "CoreWebView2" in lw, False)
    ck("没有 open_login", "def open_login" in lw, False)
    ck("还有 config", "def config(" in lw, True)
    ck("还有 post", "def post(" in lw, True)
    req = (REPO / "requirements.txt").read_text(encoding="utf-8", errors="replace")
    ck("requirements 没有 pywebview", "pywebview==" in req, False)
    ck("requirements 没有 pythonnet", "pythonnet==" in req, False)
    ck("还有 Essentials", "PySide6-Essentials==6.12.1" in req, True)
    ck("写了 WebEngine 那段", "PySide6-WebEngine" in req, True)
    # 2026-12-22 第 96 轮：那两个可选包**装上了**（以前一直是注释掉的，于是
    # `qt_login._build_view` 的真浏览器那一支和 `QVideoWidget` 那三处全没人量过）
    ck("Addons 那行不注释了", "\nPySide6-Addons==6.12.1" in req, True)
    ck("WebEngine 那行不注释了", "\nPySide6-WebEngine==6.12.1.140" in req, True)
    # ⚠ WebEngine 的包号是**四段**（PyPI 上只有 `6.12.1.140` 这种，
    # `==6.12.1` 会 `No matching distribution found`）—— 这一条钉住它
    ck("WebEngine 包号四段", any(line.startswith("PySide6-WebEngine==6.12.1.") for line
                                 in req.splitlines()), True)
    ck("spec 收 Addons 的许可证", '"PySide6-Essentials", "PySide6_Addons"' in
       (REPO / "tools" / "evo.spec").read_text(encoding="utf-8", errors="replace"), True)
    spec = (REPO / "tools" / "evo.spec").read_text(encoding="utf-8", errors="replace")
    ck("spec 没有 webview2 datas", 'MicrosoftEdgeWebview2Setup.exe"), "webview2"' in spec, False)
    ck("spec 记了这笔账", "第 45 轮摘壳" in spec, True)
    qss = (REPO / "code" / "qt_theme.py").read_text(encoding="utf-8", errors="replace")
    ck("QSS 有 evoLoginDialog", "evoLoginDialog" in qss, True)
    code = [p for p in (REPO / "code").glob("*.py")]
    users = []
    for path in code:
        text = path.read_text(encoding="utf-8", errors="replace")
        if re.search(r"(?m)^\s*(import webview\b|from webview import\b)", text):
            users.append(path.name)
    ck("code/ 里没有 import webview 的了（注释里那句不算）", users, [])
    return report()


def lifecycle_checks():
    """取消或关闭登录弹窗后停止延迟交接定时器且不再保存凭据。"""
    import time

    reset()
    cfg = L.login_config(login_window.PLATFORMS, "douyu")
    saved = []
    old_settle = L.SETTLE
    L.SETTLE = 0.05
    try:
        box = L.LoginDialog(cfg, "http://127.0.0.1:5123/s", "tok", saver=lambda text: (saved.append(text), True)[1])
        box.state = L.STATE_OPEN
        box._on_cookie(FakeCookie("dy_did", "1"))
        box._on_cookie(FakeCookie("dy_auth", "T"))
        box._on_cookie(FakeCookie("acf_auth", "A"))
        box.cancelled()
        settle_timer = getattr(box, "_settle_timer", None)
        ck("取消后延迟定时器存在且未激活", settle_timer is not None and not settle_timer.isActive(), True)
        deadline = time.monotonic() + 0.15
        while time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        ck("取消后不再调用 saver", saved, [])
        # 关闭窗口也必须停表且不保存
        box2 = L.LoginDialog(cfg, "http://127.0.0.1:5123/s", "tok", saver=lambda text: (saved.append(text), True)[1])
        box2.state = L.STATE_OPEN
        box2.show()
        box2._on_cookie(FakeCookie("dy_auth", "T"))
        box2.close()
        settle_timer2 = getattr(box2, "_settle_timer", None)
        ck("close 后延迟定时器未激活", settle_timer2 is not None and not settle_timer2.isActive(), True)
        deadline = time.monotonic() + 0.15
        while time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        ck("close 后不再调用 saver", saved, [])
        # 取消后直接调用 _hand_over 也不保存
        box._hand_over()
        ck("非 OPEN 状态调用 _hand_over 不保存", saved, [])
    finally:
        L.SETTLE = old_settle
    return report()


def webengine_contract_checks():
    """Red-on-base 契约测试：QNetworkCookie 方法调用、urlChanged 不清空页面、UA 写入 profile、取消关闭释放与 WA_DeleteOnClose。"""
    import types
    from PySide6.QtCore import QByteArray, Qt, Signal
    from PySide6.QtNetwork import QNetworkCookie
    from PySide6.QtWidgets import QWidget

    reset()
    cfg = L.login_config(login_window.PLATFORMS, "douyu")

    class StubCookieStore:
        def __init__(self):
            self.callbacks = []
            self.cleared = 0

        class _Sig:
            def __init__(self, store):
                self._store = store

            def connect(self, fn):
                self._store.callbacks.append(fn)

            def disconnect(self, fn):
                if fn in self._store.callbacks:
                    self._store.callbacks.remove(fn)

        @property
        def cookieAdded(self):
            return self._Sig(self)

        def clearAllCookies(self):
            self.cleared += 1

    class StubProfile:
        def __init__(self, parent=None):
            self.parent = parent
            self.store = StubCookieStore()
            self.user_agent = None
            self.deleted = False

        def cookieStore(self):
            return self.store

        def setHttpUserAgent(self, ua):
            self.user_agent = ua

        def deleteLater(self):
            self.deleted = True

    class StubPage:
        def __init__(self, profile, parent=None):
            self._profile = profile
            self.parent = parent
            self.html_calls = []
            self.bad_ua_calls = []
            self.deleted = False

        def profile(self):
            return self._profile

        def setHtml(self, html):
            self.html_calls.append(html)

        def setUserAgent(self, ua):
            self.bad_ua_calls.append(ua)

        def deleteLater(self):
            self.deleted = True

    class StubWebEngineView(QWidget):
        urlChanged = Signal(str)

        def __init__(self, parent=None):
            super().__init__(parent)
            self._page = None
            self.html_calls = []
            self.urls = []
            self.stopped = 0

        def setPage(self, page):
            self._page = page

        def page(self):
            return self._page

        def setHtml(self, html):
            self.html_calls.append(html)

        def setUrl(self, url):
            self.urls.append(url)
            self.urlChanged.emit(str(url))

        def stop(self):
            self.stopped += 1

    class MethodCookie:
        def __init__(self, name, value, domain):
            self._name = name
            self._value = value
            self._domain = domain

        def name(self):
            return self._name

        def value(self):
            return self._value

        def domain(self):
            return self._domain

    core_mod = types.ModuleType("PySide6.QtWebEngineCore")
    core_mod.QWebEnginePage = StubPage
    core_mod.QWebEngineProfile = StubProfile
    core_mod.QWebEngineUrlRequestInterceptor = object
    widgets_mod = types.ModuleType("PySide6.QtWebEngineWidgets")
    widgets_mod.QWebEngineView = StubWebEngineView

    saved_core = sys.modules.get("PySide6.QtWebEngineCore")
    saved_widgets = sys.modules.get("PySide6.QtWebEngineWidgets")
    sys.modules["PySide6.QtWebEngineCore"] = core_mod
    sys.modules["PySide6.QtWebEngineWidgets"] = widgets_mod
    try:
        box = L.LoginDialog(cfg, "http://127.0.0.1:5123/s", "tok")
        view = box._view
        profile = box._profile
        page = view.page()

        # 1. QNetworkCookie 与方法式桩 Cookie 解析
        real_cookie = QNetworkCookie(b"acf_auth", b"tok_real")
        real_cookie.setDomain(".douyu.com")
        box._on_cookie(real_cookie)
        ck("QNetworkCookie 方法调用解析成功", ("acf_auth", "tok_real") in box.cookies(), True)

        qba_cookie = MethodCookie(QByteArray(b"dy_did"), QByteArray(b"did_123"), ".passport.douyu.com")
        box._on_cookie(qba_cookie)
        ck("方法式 QByteArray 桩 Cookie 解析成功", ("dy_did", "did_123") in box.cookies(), True)

        other_cookie = QNetworkCookie(b"acf_auth", b"wrong")
        other_cookie.setDomain(".evil.example")
        box._on_cookie(other_cookie)
        ck("非目标域名 QNetworkCookie 被拦截", ("acf_auth", "wrong") in box.cookies(), False)

        # 2. start() 设置 profile.setHttpUserAgent 且 urlChanged 不调用 setHtml("")
        box.start()
        ck("start 写入 profile.setHttpUserAgent", profile.user_agent, cfg["user_agent"])
        ck("start 不调用不存在的 page.setUserAgent", page.bad_ua_calls, [])
        view.urlChanged.emit("https://passport.douyu.com/h5/login?step=2")
        box._on_load()
        ck("urlChanged 与 _on_load 不调用 view.setHtml('')", "" in view.html_calls, False)

        # 3. cancelled() 关闭窗口、停止加载并释放 view/profile 引用
        closed_events = []
        box.asked_close.connect(lambda state: closed_events.append(state))
        box.cancelled()
        ck("cancelled 关闭弹窗", box.isVisible(), False)
        ck("cancelled 仅发射一次 asked_close", closed_events, [L.STATE_IDLE])
        ck("cancelled 停止视图加载", view.stopped >= 1, True)
        ck("cancelled 释放 view 与 profile 引用", (box._view is None, box._profile is None), (True, True))

        # 4. 关闭后延迟收到 Cookie 回调安全早退不抛 RuntimeError
        before_cookies = list(box.cookies())
        late_cookie = QNetworkCookie(b"late_key", b"late_val")
        late_cookie.setDomain(".douyu.com")
        late_err = None
        try:
            box._on_cookie(late_cookie)
        except RuntimeError as exc:
            late_err = exc
        ck("关闭后延迟 Cookie 不抛 RuntimeError 且不追加",
           (late_err is None, box.cookies() == before_cookies), (True, True))

        # 5. open_login() 设置 WA_DeleteOnClose
        saver = lambda text: True  # noqa: E731
        L.close_login("douyu")
        res = L.open_login(None, "douyu", "tok", cfg=login_window.PLATFORMS, saver=saver)
        opened = L._OPEN.get("douyu")
        ck("open_login 成功打开并设置 WA_DeleteOnClose",
           (res.get("ok"), opened is not None and opened.testAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)),
           (True, True))
        if opened is not None:
            opened.close()
        L.close_login("douyu")
        app.processEvents()
    finally:
        if saved_core is None:
            sys.modules.pop("PySide6.QtWebEngineCore", None)
        else:
            sys.modules["PySide6.QtWebEngineCore"] = saved_core
        if saved_widgets is None:
            sys.modules.pop("PySide6.QtWebEngineWidgets", None)
        else:
            sys.modules["PySide6.QtWebEngineWidgets"] = saved_widgets
    return report()


def main():
    ok = True
    for name, func in (("logic_checks", logic_checks), ("dialog_checks", dialog_checks),
                       ("open_login_checks", open_login_checks), ("shell_checks", shell_checks),
                       ("lifecycle_checks", lifecycle_checks),
                       ("webengine_contract_checks", webengine_contract_checks)):
        print(f"[{name}]")
        func()
        print(f"  {report()}")
        ok = ok and (_good == _total)
    print(f"{_good} / {_total} 通过")
    return ok


if __name__ == "__main__":
    sys.exit(0 if main() else 1)