"""Launch the local IELTS simulator with Waitress and open the default browser."""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from waitress import create_server

from app import APP_VERSION, create_app, default_data_dir
from core.launcher import (
    PROJECT_ROOT,
    connect_host_for,
    path_id,
    probe_health,
    resolve_data_dir,
)

EDGE_CANDIDATES = [
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
] if os.name == "nt" else []


def find_edge() -> str | None:
    if os.name != "nt":
        return None
    configured = os.environ.get("IELTS_EDGE")
    if configured and Path(configured).is_file():
        return configured
    for candidate in EDGE_CANDIDATES:
        if candidate.is_file():
            return str(candidate)
    return shutil.which("msedge")


def open_browser(url: str) -> None:
    edge = find_edge()
    if edge:
        try:
            subprocess.Popen([edge, "--new-window", url], close_fds=True)
            return
        except Exception:
            pass
    if os.name == "nt":
        try:
            os.startfile(url, "open", show_cmd=5)
            return
        except Exception:
            pass
    try:
        if webbrowser.open(url, new=2, autoraise=True):
            return
    except Exception:
        pass
    print(f"无法自动打开浏览器，请手动访问：{url}")


def start_command(port: int) -> str:
    if sys.platform == "darwin":
        return f"bash start-mac.sh --port {port}"
    if os.name == "nt":
        return f"windows\\start.cmd --port {port}"
    return f"{sys.executable} run.py --port {port}"


def browser_url(host: str, port: int) -> str:
    browser_host = "127.0.0.1" if host == "0.0.0.0" else "::1" if host == "::" else host
    if ":" in browser_host and not browser_host.startswith("["):
        browser_host = f"[{browser_host}]"
    return f"http://{browser_host}:{port}/"


def is_healthy_instance(
    host: str,
    port: int,
    *,
    expected_project_id: str | None = None,
    expected_data_id: str | None = None,
) -> bool:
    proj_id = expected_project_id or path_id(PROJECT_ROOT)
    data_id = expected_data_id or path_id(default_data_dir())
    status, _ = probe_health(
        host,
        port,
        expected_version=APP_VERSION,
        expected_project_id=proj_id,
        expected_data_id=data_id,
    )
    return status == "match"


def open_browser_when_ready(
    host: str,
    port: int,
    timeout: float = 20.0,
    *,
    expected_project_id: str | None = None,
    expected_data_id: str | None = None,
) -> None:
    url = browser_url(host, port)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_healthy_instance(
            host,
            port,
            expected_project_id=expected_project_id,
            expected_data_id=expected_data_id,
        ):
            open_browser(url)
            return
        time.sleep(0.25)
    print(f"服务启动超时，请手动访问：{url}")


def port_candidates(preferred: int, limit: int = 24):
    for offset in range(limit):
        port = preferred + offset * 2
        if 1 <= port <= 65535:
            yield port


def inspect_candidate_ports(
    host: str,
    preferred: int,
    *,
    expected_project_id: str,
    expected_data_id: str,
) -> tuple[str, int | None, dict | None]:
    connect_host = connect_host_for(host)
    bases = [preferred]
    if os.name == "nt":
        bases.extend(port for port in (8765, 8787) if port != preferred)
    candidates = list(dict.fromkeys(port for base in bases for port in port_candidates(base)))
    conflict: tuple[str, int, dict | None] | None = None
    for port in candidates:
        try:
            with socket.create_connection((connect_host, port), timeout=0.12):
                pass
        except OSError:
            continue
        status, data = probe_health(
            host,
            port,
            expected_version=APP_VERSION,
            expected_project_id=expected_project_id,
            expected_data_id=expected_data_id,
        )
        if status == "match":
            return "match", port, data
        if status in {"same_data_incompatible", "legacy_ielts"} and conflict is None:
            conflict = (status, port, data)
    if conflict is not None:
        return conflict
    return "none", None, None


def find_healthy_instance(
    host: str,
    preferred: int,
    *,
    expected_project_id: str | None = None,
    expected_data_id: str | None = None,
) -> int | None:
    proj_id = expected_project_id or path_id(PROJECT_ROOT)
    data_id = expected_data_id or path_id(default_data_dir())
    status, port, _ = inspect_candidate_ports(
        host,
        preferred,
        expected_project_id=proj_id,
        expected_data_id=data_id,
    )
    return port if status == "match" else None


def _probe_port(host: str, port: int) -> None:
    infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    last_error: OSError | None = None
    for family, socktype, proto, _canon, sockaddr in infos:
        probe = socket.socket(family, socktype, proto)
        try:
            probe.bind(sockaddr)
            return
        except OSError as exc:
            last_error = exc
        finally:
            probe.close()
    if last_error:
        raise last_error


def create_available_server(
    app,
    host: str,
    preferred: int,
    *,
    expected_project_id: str | None = None,
    expected_data_id: str | None = None,
):
    proj_id = expected_project_id or path_id(PROJECT_ROOT)
    data_id = expected_data_id or path_id(app.config["DATA_DIR"])
    last_error: OSError | None = None
    for port in port_candidates(preferred):
        status, _ = probe_health(
            host,
            port,
            expected_version=APP_VERSION,
            expected_project_id=proj_id,
            expected_data_id=data_id,
        )
        if status == "match":
            return None, port
        if status in {"same_data_incompatible", "legacy_ielts"}:
            raise RuntimeError(f"端口 {port} 上已有旧版或不兼容的 IELTS Local 实例，请先关闭旧实例再启动")
        if status == "other_ielts":
            continue
        try:
            _probe_port(host, port)
        except OSError as exc:
            last_error = exc
            retry_status, _ = probe_health(
                host,
                port,
                expected_version=APP_VERSION,
                expected_project_id=proj_id,
                expected_data_id=data_id,
            )
            if retry_status == "match":
                return None, port
            if retry_status in {"same_data_incompatible", "legacy_ielts"}:
                raise RuntimeError(f"端口 {port} 上已有旧版或不兼容的 IELTS Local 实例，请先关闭旧实例再启动")
            continue
        try:
            server = create_server(app, host=host, port=port, threads=4, channel_timeout=120)
        except OSError as exc:
            last_error = exc
            retry_status, _ = probe_health(
                host,
                port,
                expected_version=APP_VERSION,
                expected_project_id=proj_id,
                expected_data_id=data_id,
            )
            if retry_status == "match":
                return None, port
            continue
        return server, port
    detail = f"：{last_error}" if last_error else ""
    raise OSError(f"从端口 {preferred} 起没有可用端口{detail}")


def parse_args():
    parser = argparse.ArgumentParser(description="IELTS Local Practice")
    parser.add_argument("--data-dir", type=str, default=None, help="用户数据目录（默认使用系统用户数据目录）")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--init-only", action="store_true")
    args = parser.parse_args()

    if not 1 <= args.port <= 65535:
        parser.error("--port 必须在 1 到 65535 之间")
    return args


def launch(args, *, on_listening=None) -> int:
    try:
        target_data_dir, fallback_note = resolve_data_dir(
            args.data_dir,
            default_data_dir,
            project_root=PROJECT_ROOT,
        )
    except OSError as exc:
        print(f"指定的数据目录不可用，未启动服务（未回退到个人库）：{exc}")
        return 1

    if fallback_note:
        print(fallback_note)

    expected_project_id = path_id(PROJECT_ROOT)
    expected_data_id = path_id(target_data_dir)

    if not args.init_only:
        status, found_port, found_data = inspect_candidate_ports(
            args.host,
            args.port,
            expected_project_id=expected_project_id,
            expected_data_id=expected_data_id,
        )
        if status == "match" and found_port is not None:
            url = browser_url(args.host, found_port)
            print(f"IELTS Local 已在运行：{url}")
            if not args.no_browser:
                open_browser(url)
            return 0
        if status in {"same_data_incompatible", "legacy_ielts"} and found_port is not None:
            found_ver = (found_data or {}).get("version", "未知版本")
            print(
                f"检测到端口 {found_port} 上已有旧版或不兼容的 IELTS Local 实例（版本：{found_ver}）。"
                f"为避免重复写入同一数据目录，请先关闭旧实例后再启动。"
            )
            return 1

    app = create_app(str(target_data_dir))
    data_dir = Path(app.config["DATA_DIR"])
    log_dir = data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    if args.init_only:
        print(f"初始化完成：{data_dir}")
        return 0
    handlers = [logging.FileHandler(log_dir / "app.log", encoding="utf-8")]
    if sys.stdout is not None and on_listening is None:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=handlers,
    )
    try:
        server, port = create_available_server(
            app,
            args.host,
            args.port,
            expected_project_id=expected_project_id,
            expected_data_id=expected_data_id,
        )
    except (OSError, RuntimeError) as exc:
        print(f"无法启动 IELTS Local：{exc}")
        print(f"可尝试：{start_command(args.port + 2)}")
        return 1
    url = browser_url(args.host, port)
    if server is None:
        print(f"检测到已有 IELTS Local 实例：{url}")
        if not args.no_browser:
            open_browser(url)
        return 0
    if port != args.port:
        print(f"端口 {args.port} 不可用，已自动改用端口 {port}。")
    print(f"IELTS Local {APP_VERSION} 正在运行：{url}")
    print(f"数据目录：{data_dir}")
    if on_listening is None:
        print("按 Ctrl+C 停止。")
    else:
        logging.info("IELTS Local %s 正在后台运行 %s", APP_VERSION, url)
    if not args.no_browser:
        threading.Thread(
            target=open_browser_when_ready,
            args=(args.host, port),
            kwargs={
                "expected_project_id": expected_project_id,
                "expected_data_id": expected_data_id,
            },
            name="open-browser-when-ready",
            daemon=True,
        ).start()
    try:
        if on_listening is not None:
            on_listening(url)
        server.run()
    except KeyboardInterrupt:
        print("\n已停止。")
    if on_listening is not None:
        logging.info("IELTS Local 后台服务已停止")
    return 0


def main() -> int:
    return launch(parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
