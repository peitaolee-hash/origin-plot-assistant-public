"""用户入口：在导入绘图模块前检查环境，记录故障。"""
import importlib.util
import logging
import os
from pathlib import Path
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
RESOURCES = ('infrared_atmospheric_window.otp',
             'infrared_atmospheric_transmittance.csv',
             'ultraviolet_reflectance_am15.otpu', 'ultraviolet_am15_reference.csv',
             'assets/app-icon.ico')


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
        problems = check_environment()
        if problems:
            raise RuntimeError('\n\n'.join(problems))
        import plot_data
        plot_data.main()
    except Exception as exc:
        logging.exception('启动或运行失败')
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
