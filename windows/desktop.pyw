"""Windowless Windows entry point for the local IELTS server and its stop shortcut."""
from __future__ import annotations

import _thread
import _winapi
import ctypes
import io
import logging
import signal
import sys
import threading
from contextlib import redirect_stdout
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Local events disappear with the process. No PID files or network stop route.
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.CreateEventW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
kernel.CreateEventW.restype = wintypes.HANDLE
kernel.OpenEventW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
kernel.OpenEventW.restype = wintypes.HANDLE
kernel.SetEvent.argtypes = (wintypes.HANDLE,)
kernel.SetEvent.restype = wintypes.BOOL
ERROR_ALREADY_EXISTS = 183
EVENT_MODIFY_STATE = 0x0002


def message(text, style=0x40):
    if "--no-browser" in sys.argv:
        if sys.stderr is not None:
            print(text, file=sys.stderr)
        return True
    return ctypes.windll.user32.MessageBoxW(None, text, "IELTS Academic", style) == 6


def create_event(name):
    handle = kernel.CreateEventW(None, False, False, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle, ctypes.get_last_error() == ERROR_ALREADY_EXISTS


def send(handle):
    if not kernel.SetEvent(handle):
        raise ctypes.WinError(ctypes.get_last_error())


def stop(name):
    handle = kernel.OpenEventW(EVENT_MODIFY_STATE, False, name)
    if not handle:
        error = ctypes.get_last_error()
        if error != 2:  # ERROR_FILE_NOT_FOUND
            raise ctypes.WinError(error)
        message("当前没有静默运行的 IELTS 服务。\n如果旧终端还开着，请在保存练习后按 Ctrl+C 停止。")
        return 0
    try:
        if message("确定停止 IELTS 后台服务吗？\n请先保存练习和录音。停止后，已打开的练习网页将断开连接。", 0x124):
            send(handle)
    finally:
        _winapi.CloseHandle(handle)
    return 0


def main():
    stopping = "--stop" in sys.argv
    if stopping:
        sys.argv.remove("--stop")
    import run

    args = run.parse_args()
    data = args.data_dir or run.default_data_dir()
    key = f"Local\\IELTS-{run.path_id(ROOT)}-{run.path_id(data)}"
    if stopping:
        return stop(key + "-stop")

    # Claim the launch before the first port check, even on a rapid double-click.
    reopen, existing = create_event(key + "-open")
    try:
        if existing:
            if not args.no_browser:
                send(reopen)
            return 0
        shutdown, _ = create_event(key + "-stop")
        try:
            def on_listening(url):
                def listen():
                    while True:
                        action = _winapi.WaitForMultipleObjects([shutdown, reopen], False, _winapi.INFINITE)
                        if action == _winapi.WAIT_OBJECT_0:
                            # Use the same orderly Waitress shutdown as Ctrl+C.
                            _thread.interrupt_main()
                            return
                        run.open_browser(url)

                signal.signal(signal.SIGINT, signal.default_int_handler)
                threading.Thread(target=listen, name="ielts-desktop", daemon=True).start()

            with redirect_stdout(io.StringIO()) as output:
                result = run.launch(args, on_listening=on_listening)
            if result:
                message(output.getvalue().strip() or "启动失败，请运行 windows\\start.cmd 查看详情。", 0x10)
            return result
        finally:
            _winapi.CloseHandle(shutdown)
    finally:
        _winapi.CloseHandle(reopen)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        logging.exception("IELTS desktop startup failed")
        message(f"无法运行 IELTS Academic。\n{exc}\n请运行 windows\\start.cmd 查看详情。", 0x10)
        raise SystemExit(1)
