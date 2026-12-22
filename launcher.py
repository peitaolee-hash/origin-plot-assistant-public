"""用户入口、运行环境检查、故障日志和 Windows 客户端更新。"""
import hashlib
import importlib.util
import json
import logging
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from typing import NamedTuple
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
RESOURCES = ('infrared_atmospheric_window.otp',
             'infrared_atmospheric_transmittance.csv',
             'ultraviolet_reflectance_am15.otpu', 'ultraviolet_am15_reference.csv',
             'assets/app-icon.ico')


# 客户端只访问这个公开仓库，既不读取 Git 凭据，也不上传本机文件。
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8-sig').strip()
REPOSITORY = 'peitaolee-hash/origin-plot-assistant-public'
RELEASES = f'https://github.com/{REPOSITORY}/releases'
LATEST_API = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
PACKAGE = 'OriginPlotAssistant-Windows-x64.zip'
EXE = 'OriginPlotAssistant.exe'
APP_FILES = (EXE, '_internal', 'VERSION', 'app-icon.ico', 'CHANGELOG.md',
             'README.md', 'LICENSE', 'NOTICE.md', 'licenses')
MAX_DOWNLOAD = 150 * 1024 * 1024


class UpdateError(Exception):
    """可以直接显示给使用者的更新错误。"""


class Release(NamedTuple):
    version: str
    size: int
    sha256: str


def version_key(version):
    if not isinstance(version, str) or not re.fullmatch(r'[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}', version):
        raise UpdateError('版本号格式无法识别。')
    return tuple(map(int, version.split('.')))


class _GitHubRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urlsplit(newurl)
        if dest.scheme != 'https' or dest.netloc not in (
                'github.com', 'api.github.com', 'release-assets.githubusercontent.com',
                'objects.githubusercontent.com', 'github-releases.githubusercontent.com'):
            raise UpdateError('下载地址不是受支持的 GitHub 地址，已停止更新。')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _github(url):
    request = urllib.request.Request(url, headers={'User-Agent': f'OriginPlotAssistant/{VERSION}'})
    return urllib.request.build_opener(_GitHubRedirect).open(request, timeout=15)


def latest_release():
    with _github(LATEST_API) as response:
        data = json.loads(response.read(1024 * 1024))
    tag = data.get('tag_name')
    if data.get('draft') or data.get('prerelease') or not isinstance(tag, str) or not tag.startswith('v'):
        raise UpdateError('未找到可用的正式版本。')
    version = tag[1:]
    version_key(version)
    for asset in data.get('assets', []):
        if asset.get('name') != PACKAGE or asset.get('state') != 'uploaded':
            continue
        size = asset.get('size')
        digest = asset.get('digest') or ''
        if (isinstance(size, int) and 0 < size <= MAX_DOWNLOAD
                and re.fullmatch(r'sha256:[0-9a-fA-F]{64}', digest)):
            return Release(version, size, digest[7:].lower())
    raise UpdateError('正式版缺少可验证的 Windows 程序包，请稍后重试。')


def _download(release, path, progress):
    url = f'{RELEASES}/download/v{release.version}/{PACKAGE}'
    sha = hashlib.sha256()
    count = 0
    with _github(url) as source, path.open('xb') as dest:
        while chunk := source.read(128 * 1024):
            count += len(chunk)
            if count > release.size:
                raise UpdateError('程序包超过预期大小，已停止更新。')
            dest.write(chunk)
            sha.update(chunk)
            progress(f'正在下载 v{release.version}  ·  {count * 100 // release.size}%')
    if count != release.size or sha.hexdigest() != release.sha256:
        raise UpdateError('下载不完整或 SHA-256 校验失败。旧版未更改，请重新下载。')


def _unpack(archive, dest, version, progress):
    with zipfile.ZipFile(archive) as package:
        entries = package.infolist()
        if len(entries) > 6000 or sum(item.file_size for item in entries) > 512 * 1024**2:
            raise UpdateError('更新包解压后过大。')
        seen = set()
        for item in entries:
            parts = item.filename.rstrip('/').split('/')
            key = item.filename.rstrip('/').casefold()
            if (key in seen or '\\' in key or ':' in key or item.orig_filename != item.filename
                    or any(not part or part.endswith(('.', ' ')) or os.path.isreserved(part) for part in parts)
                    or parts[0] not in (*APP_FILES, 'examples')
                    or (item.external_attr >> 16) & 0o170000 == 0o120000):
                raise UpdateError('更新包内存在不安全或重复的路径。')
            seen.add(key)
        for index, item in enumerate(entries):
            if index % 40 == 0:
                progress(f'正在解压并检查程序文件  ·  {100 * index // len(entries)}%')
            package.extract(item, dest)
    required = [EXE, 'VERSION', '_internal/VERSION', '_internal/python313.dll',
                *(f'_internal/{resource}' for resource in RESOURCES)]
    if (not all((dest / name).is_file() for name in required)
            or any((dest / name).read_text(encoding='utf-8-sig').strip() != version
                   for name in ('VERSION', '_internal/VERSION'))):
        raise UpdateError('安装包缺少必要文件或版本号不一致，已停止更新。')


def _run_client(folder, *args, **extra_env):
    # 独立启动，防止 PyInstaller 子进程复用即将被替换的运行目录。
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1')
    env.pop('OPA_UPDATE', None)
    env.update(extra_env)
    return subprocess.Popen([str(folder / EXE), *args], cwd=folder, env=env)


def _stage_path(app, name):
    if not re.fullmatch(r'\.opa-update-[a-z0-9_]{8,32}', name):
        raise UpdateError('无效的更新工作目录。')
    path = app / name
    if path.resolve() != path or path.is_junction() or path.is_symlink():
        raise UpdateError('更新目录必须位于本程序目录中。')
    return path


def _clean_stage(app, name):
    # 仅清理此次创建的子目录。Windows 可能需要一点时间释放更新助手。
    stage = _stage_path(app, name)
    for _ in range(25):
        try:
            shutil.rmtree(stage)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.2)
    logging.warning('未能清理临时更新目录 %s', stage)


def prepare_update(release, progress, before_install):
    if not getattr(sys, 'frozen', False) or version_key(release.version) <= version_key(VERSION):
        raise UpdateError('仅支持将打包版更新到更高的正式版本。')
    app = Path(sys.executable).resolve().parent
    if sys.executable.lower() != str(app / EXE).lower():
        raise UpdateError('请保留程序的原始文件名，或从发布页手动下载。')
    stage = Path(tempfile.mkdtemp(prefix='.opa-update-', dir=app))
    try:
        archive = stage / PACKAGE
        _download(release, archive, progress)
        _unpack(archive, stage / 'new', release.version, progress)
        archive.unlink()
        before_install()
        progress('正在准备重启，请稍候……')
        runner = stage / 'runner'
        runner.mkdir()
        shutil.copy2(app / EXE, runner / EXE)
        shutil.copytree(app / '_internal', runner / '_internal')
        progress('正在启动更新助手……')
        helper = _run_client(runner, '--apply-update', str(os.getpid()))
        deadline = time.monotonic() + 25
        while not (stage / 'ready').exists():
            if helper.poll() is not None or time.monotonic() > deadline:
                raise UpdateError('更新助手未能启动，旧版未更改。')
            time.sleep(0.1)
        # 界面确认退出后才允许助手安装。未交接时助手不会修改应用。
        return stage
    except Exception:
        _clean_stage(app, stage.name)
        raise


def _replace_application(app, stage, start):
    """按文件替换，避免移动同步盘上的整棵目录，也保留用户另存的文件。"""
    import filecmp
    previous, incoming = stage / 'previous', stage / 'new'
    previous.mkdir()
    keep_examples = (app / 'examples').exists()
    moved, installed = [], []
    try:
        for source in sorted(incoming.rglob('*')):
            name = source.relative_to(incoming)
            if name.parts[0] == 'examples' and keep_examples:
                continue
            target = app / name
            if (name.parts[0] not in (*APP_FILES, 'examples') or source.is_symlink()
                    or source.is_junction() or target.is_symlink() or target.is_junction()):
                raise UpdateError(f'无效的程序组件路径：{name}')
            if source.is_dir():
                target.mkdir(exist_ok=True)
                continue
            if target.exists():
                if not target.is_file():
                    raise UpdateError(f'程序组件 {name} 与已有目录冲突。')
                if filecmp.cmp(source, target, shallow=False):
                    continue
                backup = previous / name
                backup.parent.mkdir(parents=True, exist_ok=True)
                target.replace(backup)
                moved.append(name)
            source.replace(target)
            installed.append(name)
        start()
    except Exception:
        for name in reversed(installed):
            (app / name).replace(incoming / name)
        for name in reversed(moved):
            (previous / name).replace(app / name)
        raise


def _wait_for_parent(pid, stage):
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        (stage / 'ready').touch()
        return kernel.WaitForSingleObject(handle, 60000) == 0 and (stage / 'go').exists()
    finally:
        kernel.CloseHandle(handle)


def apply_update(pid):
    runner = Path(sys.executable).resolve().parent
    stage, app = runner.parent, runner.parent.parent
    if (not getattr(sys, 'frozen', False) or runner.name != 'runner'
            or _stage_path(app, stage.name) != stage or pid != os.getppid()
            or not (app / EXE).is_file() or not (app / '_internal').is_dir()):
        raise UpdateError('更新助手的启动位置不正确。')
    if not _wait_for_parent(pid, stage):
        return

    def start():
        client = _run_client(app, OPA_UPDATE=stage.name)
        deadline = time.monotonic() + 45
        while not (stage / 'started').exists():
            if client.poll() is not None:
                raise UpdateError('新版启动失败。')
            if time.monotonic() > deadline:
                # 不在新进程仍存活时替换其文件。
                logging.warning('等待新版窗口超时，已保留备份 %s', stage)
                return
            time.sleep(0.2)

    try:
        new_version = (stage / 'new' / 'VERSION').read_text(encoding='utf-8-sig').strip()
        current = (app / '_internal' / 'VERSION').read_text(encoding='utf-8-sig').strip()
        if current != VERSION or version_key(new_version) <= version_key(current):
            raise UpdateError('本机版本发生变化，请重新检查更新。')
        _replace_application(app, stage, start)
    except Exception as exc:
        logging.exception('未能安装更新')
        if any(p.is_file() for p in (stage / 'previous').rglob('*')):
            raise UpdateError(f'更新未完成。请保留并检查备份目录：\n{stage / "previous"}') from exc
        _run_client(app, OPA_UPDATE=stage.name, OPA_ROLLBACK='1')
    finally:
        (stage / 'finished').touch()


def confirm_startup():
    """窗口就绪后通知更新助手，此后再清理临时文件。"""
    import threading
    name = os.environ.pop('OPA_UPDATE', '')
    if not name or not getattr(sys, 'frozen', False):
        return
    app = Path(sys.executable).resolve().parent
    stage = _stage_path(app, name)
    (stage / 'started').touch()
    def cleanup():
        for _ in range(260):
            if (stage / 'finished').exists():
                _clean_stage(app, name)
                return
            time.sleep(0.2)

    threading.Thread(target=cleanup, daemon=True).start()
    return 'rollback' if os.environ.pop('OPA_ROLLBACK', '') else 'updated'


def configure_app_identity():
    """让 Windows 将本工具作为独立应用显示在任务栏。"""
    if sys.platform == 'win32':
        import ctypes
        set_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        set_id.argtypes = [ctypes.c_wchar_p]
        set_id.restype = ctypes.c_long
        set_id('LiBoss.OriginPlotAssistant')


def set_window_icon(root):
    path = str(ROOT / 'assets' / 'app-icon.ico')
    root.iconbitmap(path)
    root.iconbitmap(default=path)


def enable_dpi_awareness():
    """源码启动时在创建任何窗口前启用原生 DPI；exe 通过 manifest 设置。"""
    if sys.platform != 'win32':
        return
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    try:
        set_context = user32.SetProcessDpiAwarenessContext
        set_context.argtypes = [ctypes.c_void_p]
        set_context.restype = wintypes.BOOL
        if set_context(ctypes.c_void_p(-4)) or ctypes.get_last_error() == 5:
            return  # manifest 或宿主已设置 DPI 模式时，不再修改。
    except AttributeError:
        pass
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) in (0, -2147024891):
            return
    except (AttributeError, OSError):
        pass
    user32.SetProcessDPIAware()


def check_environment():
    errors = []
    if sys.platform != 'win32' or struct.calcsize('P') != 8:
        errors.append('需要 Windows 64 位系统及 64 位运行环境。')
    for module in ('originpro', 'OriginExt', 'tkinter'):
        if importlib.util.find_spec(module) is None:
            errors.append(f'缺少组件：{module}。源码版请按 README 安装依赖；打包版请重新完整解压。')
    for name in RESOURCES:
        if not (ROOT / name).is_file():
            errors.append(f'缺少绘图资源：{name}，请重新完整解压程序。')
    if sys.platform == 'win32':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r'Origin.Application\CLSID'):
                pass
        except OSError:
            errors.append('未找到 Origin 自动化组件。请安装并激活 Origin，再手动启动一次；必要时修复安装。')
    return errors


def configure_logging():
    folder = Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'OriginPlotAssistant'
    folder.mkdir(parents=True, exist_ok=True)
    from logging.handlers import RotatingFileHandler
    path = folder / 'assistant.log'
    logging.basicConfig(level=logging.INFO, handlers=[RotatingFileHandler(
        path, maxBytes=2_000_000, backupCount=2, encoding='utf-8')],
        format='%(asctime)s %(levelname)s %(message)s')
    # PyInstaller 的窗口模式没有标准输出，已有绘图 print 仍需可用。
    if sys.stdout is None:
        sys.stdout = open(os.devnull, 'w')
    if sys.stderr is None:
        sys.stderr = open(os.devnull, 'w')
    return path


def main():
    enable_dpi_awareness()
    configure_app_identity()
    log_path = configure_logging()
    try:
        if len(sys.argv) == 3 and sys.argv[1] == '--apply-update':
            apply_update(int(sys.argv[2]))
            return 0
        problems = check_environment()
        if problems:
            raise RuntimeError('\n\n'.join(problems))
        import plot_data
        plot_data.main()
    except Exception as exc:
        logging.exception('启动或运行失败')
        if os.environ.get('OPA_UPDATE'):
            return 1  # 启动失败时交给仍在运行的更新助手回退
        text = f'{exc}\n\n故障日志：{log_path}'
        try:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk()
            set_window_icon(root)
            root.withdraw()
            messagebox.showerror('Origin 绘图助手', text, parent=root)
            root.destroy()
        except Exception:
            if sys.platform == 'win32':
                import ctypes
                ctypes.windll.user32.MessageBoxW(None, text, 'Origin 绘图助手', 0x10)
            else:
                print(text, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    raise SystemExit(main())
