"""工具脚本编码与系统文件夹查询（tools/install.py、tools/build.py、tools/build_ffmpeg.py、tools/qt_audit.py、tools/evo_fixture.py、tests/run_all.py、code/evo_usage.py）：
- install.special_folder 用 SHGetKnownFolderPath 查 Desktop / Programs，不走 PowerShell，保留中文路径，成功后释放指针，不支持的名字抛 ValueError
- install.make_shortcut 和 build_ffmpeg.self_check 的 PowerShell / 子进程命令显式传 encoding="utf-8" 与 errors="replace"（2026-12-19 第 48 轮：build.get_webview2_setup 那半边跟着 webview2.py 一起删了）
- build_ffmpeg.self_check 显式传 encoding="utf-8" 与 errors="replace"
- build.add_ffmpeg 在打包前强制校验 dist/ffmpeg/evo_sources.json 源码指纹与 build_ffmpeg.self_check 能力自检
- run_all.main 在 syntax_gate 失败时返回 False（入口退出码非 0）且安全防护无 reconfigure 的 stdout
- evo_usage.OWN_PROCESSES 全部小写并包含 qtwebengineprocess.exe，own_descendants 正确命中大小写进程名
- qt_audit.heal_fixture 子进程显式传 UTF-8 与 PYTHONIOENCODING，evo_fixture.main 入口安全配置 stdout UTF-8

运行：python tests/test_tools_encoding.py
"""

import ctypes
import io
import json
import shutil
import subprocess
import sys
import tempfile
import uuid
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

DESKTOP_GUID = uuid.UUID("B4BFCC3A-DB2C-424C-B029-7FE99A87C641").bytes_le
PROGRAMS_GUID = uuid.UUID("A77F5D77-2E2B-44C3-A6A2-ABA601054A51").bytes_le


def _import_tools():
    with ExitStack() as stack:
        if sys.platform != "win32":
            # 非 Windows 环境仅在导入时补齐系统依赖桩 避免测试无法脱离 Windows 复核
            stack.enter_context(mock.patch.object(ctypes, "WinDLL", create=True, return_value=mock.MagicMock()))
            stack.enter_context(mock.patch.dict(sys.modules, {"winreg": mock.MagicMock()}))
        import build
        import build_ffmpeg
        import install
    return install, build, build_ffmpeg


def _report(checks):
    ok = True
    for name, passed in checks.items():
        print(f"  {'✅' if passed else '❌'} {name}")
        ok = ok and bool(passed)
    return ok


def test_install_known_folders_and_shortcut(install):
    """契约 1：install.special_folder 走 SHGetKnownFolderPath 且 install.make_shortcut 强制无 BOM UTF-8。"""
    expected_paths = {
        DESKTOP_GUID: r"C:\Users\测试用户\OneDrive\桌面",
        PROGRAMS_GUID: r"C:\Users\测试用户\AppData\Roaming\Microsoft\Windows\Start Menu\Programs",
    }
    seen_guids = []
    freed = []

    shell32 = mock.MagicMock()

    def fake_sh_get_known_folder_path(rfid_ptr, flags, token, out_ptr):
        raw = bytes(rfid_ptr._obj)
        seen_guids.append((raw, flags, token))
        out_ptr._obj.value = expected_paths[raw]
        return 0

    shell32.SHGetKnownFolderPath.side_effect = fake_sh_get_known_folder_path

    ole32 = mock.MagicMock()
    ole32.CoTaskMemFree.side_effect = lambda ptr: freed.append(ptr.value)

    def fake_windll(name, *args, **kwargs):
        if name.lower() == "shell32":
            return shell32
        if name.lower() == "ole32":
            return ole32
        raise AssertionError(f"unexpected DLL: {name}")

    with mock.patch.object(ctypes, "WinDLL", create=True, side_effect=fake_windll), \
            mock.patch.object(install.subprocess, "run") as mock_run:
        try:
            desktop = install.special_folder("Desktop")
            programs = install.special_folder("Programs")
            folder_err = None
        except Exception as exc:
            desktop = programs = None
            folder_err = exc
        no_powershell_for_folders = mock_run.call_count == 0

        try:
            install.special_folder("Downloads")
            unsupported_raises = False
        except ValueError:
            unsupported_raises = True
        except Exception:
            unsupported_raises = False

    with mock.patch.object(install.subprocess, "run") as mock_shortcut_run:
        link = Path(r"C:\Users\测试用户\OneDrive\桌面\Evo.lnk")
        target = Path(r"D:\工具'目录\Evo\Evo.exe")
        folder = Path(r"D:\工具'目录\Evo")
        install.make_shortcut(link, target, folder)
        shortcut_cmd = mock_shortcut_run.call_args.args[0]
        shortcut_kwargs = mock_shortcut_run.call_args.kwargs

    ps_script = shortcut_cmd[-1]
    return _report({
        "special_folder(Desktop/Programs) 不调用 PowerShell 并返回完整中文路径":
            folder_err is None
            and no_powershell_for_folders
            and desktop == Path(expected_paths[DESKTOP_GUID])
            and programs == Path(expected_paths[PROGRAMS_GUID]),
        "special_folder 传入正确的 FOLDERID_Desktop / FOLDERID_Programs GUID 且调用 CoTaskMemFree":
            seen_guids == [(DESKTOP_GUID, 0, None), (PROGRAMS_GUID, 0, None)]
            and freed == [expected_paths[DESKTOP_GUID], expected_paths[PROGRAMS_GUID]],
        "special_folder 对不支持的目录名抛出 ValueError": unsupported_raises,
        "make_shortcut 设无 BOM UTF-8 且显式传 encoding='utf-8' 与 errors='replace'":
            "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false);" in ps_script
            and "$OutputEncoding = [Console]::OutputEncoding;" in ps_script
            and shortcut_kwargs.get("encoding") == "utf-8"
            and shortcut_kwargs.get("errors") == "replace"
            and shortcut_kwargs.get("check") is True,
    })


def test_build_and_ffmpeg_utf8(build, build_ffmpeg):
    """契约 2：build_ffmpeg.self_check 显式使用 UTF-8 解码子进程输出。

    第 48 轮以前这半边还有 build.get_webview2_setup（下载 WebView2 安装程序那 18 行）；
    webview2.py 整个删掉以后只剩 ffmpeg 这半边。
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        fake_ffmpeg = tmp / "ffmpeg.exe"
        fake_ffmpeg.write_bytes(b"bin-" + build_ffmpeg.NV_MIN_DRIVER.encode() + b"-end")
        all_tokens = []
        for kind, names in build_ffmpeg.ENABLE.items():
            for name in names:
                all_tokens.append(build_ffmpeg.LISTED_AS.get((kind, name), name))
        fake_ffmpeg_out = subprocess.CompletedProcess(
            args=[str(fake_ffmpeg)],
            returncode=0,
            stdout="\n".join(all_tokens) + "\n",
            stderr="",
        )
        with mock.patch.object(build_ffmpeg.subprocess, "run", return_value=fake_ffmpeg_out) as mock_ff_run:
            build_ffmpeg.self_check(fake_ffmpeg)
            ff_calls = list(mock_ff_run.call_args_list)

    return _report({
        "build_ffmpeg.self_check 每次 subprocess.run 均显式传 encoding='utf-8' 与 errors='replace'":
            len(ff_calls) == 8
            and all(
                c.kwargs.get("capture_output") is True
                and c.kwargs.get("text") is True
                and c.kwargs.get("encoding") == "utf-8"
                and c.kwargs.get("errors") == "replace"
                for c in ff_calls
            ),
    })


def test_build_ffmpeg_packaging_guard(build, build_ffmpeg):
    """契约 3：build.add_ffmpeg 在打包前执行 evo_sources.json 源码指纹与 self_check 双重守卫。"""
    all_tokens = []
    for kind, names in build_ffmpeg.ENABLE.items():
        for name in names:
            all_tokens.append(build_ffmpeg.LISTED_AS.get((kind, name), name))

    def fake_run_with_tokens(tokens):
        stdout = "\n".join(tokens) + "\n"
        return lambda cmd, **kwargs: subprocess.CompletedProcess(args=cmd, returncode=0, stdout=stdout, stderr="")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        sources = tmp / "fake_sources"
        sources.mkdir()
        copies = []
        for f in build_ffmpeg.FINGERPRINT_FILES:
            dst = sources / Path(f).name
            shutil.copy2(f, dst)
            copies.append(dst)

        fake_ffmpeg_build = tmp / "fake_ffmpeg_build"
        fake_ffmpeg_build.mkdir()
        fake_exe = fake_ffmpeg_build / "ffmpeg.exe"
        valid_bin = b"bin-" + build_ffmpeg.NV_MIN_DRIVER.encode() + b"-end"
        fake_exe.write_bytes(valid_bin)
        (fake_ffmpeg_build / "BUILD.txt").write_text("Evo ffmpeg", encoding="utf-8")

        fake_dist = tmp / "pack" / "Evo"
        (fake_dist / "licenses").mkdir(parents=True)
        readme = fake_dist / "licenses" / "README.txt"

        def pack(tokens=all_tokens):
            shutil.rmtree(fake_dist / "ffmpeg", ignore_errors=True)
            readme.write_text("", encoding="utf-8")
            with mock.patch.object(build_ffmpeg.subprocess, "run", side_effect=fake_run_with_tokens(tokens)):
                try:
                    build.add_ffmpeg()
                    return None
                except SystemExit as exc:
                    return str(exc)

        with mock.patch.dict(sys.modules, {"build_ffmpeg": build_ffmpeg}), \
                mock.patch.object(build, "FFMPEG_BUILD", fake_ffmpeg_build), \
                mock.patch.object(build, "DIST", fake_dist), \
                mock.patch.object(build_ffmpeg, "FINGERPRINT_FILES", copies):
            fp_file = fake_ffmpeg_build / build_ffmpeg.FINGERPRINT_NAME
            fp_file.write_text(
                json.dumps({"made": "2026-12-23", "files": build_ffmpeg.fingerprint()}, ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            valid_err = pack()
            valid_copied = (
                (fake_dist / "ffmpeg" / "ffmpeg.exe").exists()
                and (fake_dist / "ffmpeg" / "BUILD.txt").exists()
                and (fake_dist / "ffmpeg" / build_ffmpeg.FINGERPRINT_NAME).exists()
            )
            valid_note = readme.read_text(encoding="utf-8")

            # 缺少 evo_sources.json 与 JSON 损坏均阻断打包
            fp_file.unlink()
            missing_fp_err = pack()
            missing_fp_not_copied = not (fake_dist / "ffmpeg").exists()

            fp_file.write_text("{broken json", encoding="utf-8")
            corrupt_fp_err = pack()
            corrupt_fp_not_copied = not (fake_dist / "ffmpeg").exists()

            # 修改临时副本后指纹失配阻断打包
            fp_file.write_text(
                json.dumps({"made": "2026-12-23", "files": build_ffmpeg.fingerprint()}, ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            with open(copies[0], "a", encoding="utf-8") as f:
                f.write("\n# edited\n")
            stale_err = pack()
            stale_not_copied = not (fake_dist / "ffmpeg").exists()

            # 更新指纹后验证缺少 hevc 能力项或驱动下限不符时阻断打包
            fp_file.write_text(
                json.dumps({"made": "2026-12-23", "files": build_ffmpeg.fingerprint()}, ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            no_hevc_tokens = [t for t in all_tokens if t != "hevc"]
            missing_cap_err = pack(tokens=no_hevc_tokens)
            missing_cap_not_copied = not (fake_dist / "ffmpeg").exists()

            fake_exe.write_bytes(b"bin-570.00-end")
            bad_driver_err = pack()
            bad_driver_not_copied = not (fake_dist / "ffmpeg").exists()

    return _report({
        "build.add_ffmpeg 在指纹与能力均有效时复制产物并追加 FFMPEG_NOTE":
            valid_err is None and valid_copied and build.FFMPEG_NOTE.strip() in valid_note,
        "build.add_ffmpeg 在缺少或损坏 evo_sources.json 时抛出 SystemExit 且不复制":
            missing_fp_err is not None
            and "没有记源码的指纹" in missing_fp_err
            and "python tools/build_ffmpeg.py" in missing_fp_err
            and missing_fp_not_copied
            and corrupt_fp_err is not None
            and "没有记源码的指纹" in corrupt_fp_err
            and corrupt_fp_not_copied,
        "build.add_ffmpeg 在 build_ffmpeg.py 改动后指纹失配时阻断打包并指明文件名与重编命令":
            stale_err is not None
            and "build_ffmpeg.py" in stale_err
            and "python tools/build_ffmpeg.py" in stale_err
            and stale_not_copied,
        "build.add_ffmpeg 在指纹匹配但缺少 hevc 能力或 NV_MIN_DRIVER 不符时阻断打包":
            missing_cap_err is not None
            and "hevc" in missing_cap_err
            and missing_cap_not_copied
            and bad_driver_err is not None
            and build_ffmpeg.NV_MIN_DRIVER in bad_driver_err
            and bad_driver_not_copied,
    })


def test_run_all_syntax_gate_exit_code():
    """契约 4：tests/run_all.py 语法闸失败时 main() 返回 False 且入口退出码为 1。"""
    tests_dir = str(ROOT / "tests")
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    import run_all

    class _ReconfigStream(io.StringIO):
        def reconfigure(self, **kwargs):
            pass

    fake_bad = [("code/broken.py", 1, 0, "def (")]
    with mock.patch.object(run_all, "syntax_gate", return_value=fake_bad), \
            mock.patch.object(sys, "stdout", _ReconfigStream()):
        res_with_reconfig = run_all.main(argv=[])
    exit_code = 0 if res_with_reconfig else 1

    stringio_ok = False
    try:
        with mock.patch.object(run_all, "syntax_gate", return_value=fake_bad), \
                mock.patch.object(sys, "stdout", io.StringIO()):
            res_stringio = run_all.main(argv=[])
        stringio_ok = res_stringio is False
    except AttributeError:
        stringio_ok = False

    return _report({
        "run_all.main 在 syntax_gate 失败时返回 False 且入口退出码为 1":
            res_with_reconfig is False and exit_code == 1,
        "run_all.main 在 sys.stdout 为 StringIO 无 reconfigure 时不抛 AttributeError":
            stringio_ok,
    })


def test_evo_usage_own_processes_lowercase():
    """契约 5：code/evo_usage.OWN_PROCESSES 全部小写且包含 qtwebengineprocess.exe 并正确匹配快照。"""
    code_dir = str(ROOT / "code")
    if code_dir not in sys.path:
        sys.path.insert(0, code_dir)
    with ExitStack() as stack:
        if sys.platform != "win32":
            # 非 Windows 环境仅在导入时补齐系统依赖桩 避免测试无法脱离 Windows 复核
            stack.enter_context(mock.patch.object(ctypes, "WinDLL", create=True, return_value=mock.MagicMock()))
            stack.enter_context(mock.patch.dict(sys.modules, {"winreg": mock.MagicMock()}))
        import evo_usage
        import process_info

    all_lower = all(name == name.lower() for name in evo_usage.OWN_PROCESSES)
    has_webengine = "qtwebengineprocess.exe" in evo_usage.OWN_PROCESSES
    Proc = process_info.Proc
    procs = {
        10: Proc(10, 1, "evo.exe", 100, 0.0, 20.0),
        11: Proc(11, 10, "qtwebengineprocess.exe", 110, 0.0, 30.0),
        12: Proc(12, 10, "QtWebEngineProcess.exe", 120, 0.0, 30.0),
        13: Proc(13, 10, "chrome.exe", 130, 0.0, 30.0),
    }
    desc = evo_usage.own_descendants(procs, 10, exe_path=None)

    return _report({
        "evo_usage.OWN_PROCESSES 全部为小写且包含 qtwebengineprocess.exe":
            all_lower and has_webengine,
        "evo_usage.own_descendants 同时命中全小写与混合大小写 QtWebEngineProcess 并排除外部浏览器":
            desc == {10, 11, 12},
    })


def test_qt_audit_and_evo_fixture_utf8():
    """契约 6：tools/qt_audit.py 子进程调用与 tools/evo_fixture.py 标准输出均显式配置 UTF-8。"""
    import evo_fixture
    import qt_audit

    class _SpyStream(io.StringIO):
        def __init__(self):
            super().__init__()
            self.reconfig_calls = []

        def reconfigure(self, **kwargs):
            self.reconfig_calls.append(kwargs)

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        fake_done = subprocess.CompletedProcess(
            args=[sys.executable],
            returncode=0,
            stdout="  ✓ evo.db：20 局\n",
            stderr="",
        )
        with mock.patch.object(evo_fixture, "report", return_value=[("evo.db", "没有", True)]), \
                mock.patch.object(subprocess, "run", return_value=fake_done) as mock_run:
            qt_audit.heal_fixture(tmp)
            run_kwargs = mock_run.call_args.kwargs if mock_run.call_args else {}

        spy_out = _SpyStream()
        spy_err = _SpyStream()
        with mock.patch.object(sys, "stdout", spy_out), \
                mock.patch.object(sys, "stderr", spy_err):
            evo_fixture.main(["--dir", str(tmp), "--check"])

        plain_out = io.StringIO()
        stringio_ok = False
        try:
            with mock.patch.object(sys, "stdout", plain_out), \
                    mock.patch.object(sys, "stderr", io.StringIO()):
                evo_fixture.main(["--dir", str(tmp), "--check"])
            stringio_ok = "✗" in plain_out.getvalue()
        except AttributeError:
            stringio_ok = False

    return _report({
        "qt_audit.heal_fixture 的 subprocess.run 显式传 encoding='utf-8'、errors='replace' 与 PYTHONIOENCODING":
            run_kwargs.get("text") is True
            and run_kwargs.get("encoding") == "utf-8"
            and run_kwargs.get("errors") == "replace"
            and (run_kwargs.get("env") or {}).get("PYTHONIOENCODING") == "utf-8",
        "evo_fixture.main 入口对支持 reconfigure 的 stdout 显式设置 UTF-8 replace":
            any(
                c.get("encoding") == "utf-8" and c.get("errors") == "replace"
                for c in spy_out.reconfig_calls
            ),
        "evo_fixture.main 在 sys.stdout 为 StringIO 无 reconfigure 时正常输出不抛 AttributeError":
            stringio_ok,
    })


def main():
    print("工具脚本编码与系统文件夹查询")
    install, build, build_ffmpeg = _import_tools()
    ok1 = test_install_known_folders_and_shortcut(install)
    ok2 = test_build_and_ffmpeg_utf8(build, build_ffmpeg)
    ok3 = test_build_ffmpeg_packaging_guard(build, build_ffmpeg)
    ok4 = test_run_all_syntax_gate_exit_code()
    ok5 = test_evo_usage_own_processes_lowercase()
    ok6 = test_qt_audit_and_evo_fixture_utf8()
    return ok1 and ok2 and ok3 and ok4 and ok5 and ok6


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
