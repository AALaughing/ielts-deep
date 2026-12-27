"""Small synchronous client for the installed Codex App Server over stdio."""
from __future__ import annotations

import json
import logging
import os
import queue
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

log = logging.getLogger("ielts.speaking.codex")


class CodexAppServerError(RuntimeError):
    pass


def analyze(
    payload: dict[str, Any], coach_dir: str | Path, model: str | None = None
) -> dict[str, Any]:
    """Request structured written feedback through the local Codex App Server."""
    from .coach import build_feedback_prompt, parse_feedback_json

    prompt = build_feedback_prompt(**payload)
    try:
        response = _run_prompt(prompt, coach_dir, model=model)
    except CodexAppServerError:
        raise
    except Exception as exc:
        raise CodexAppServerError("Codex反馈请求失败。") from exc
    try:
        return parse_feedback_json(response)
    except ValueError as exc:
        raise CodexAppServerError(str(exc)) from exc


def analyze_mock(
    payload: dict[str, Any],
    coach_dir: str | Path,
    *,
    model: str | None = None,
) -> dict[str, Any]:
    """Request a structured report for a complete local mock session."""
    from .coach import build_mock_feedback_prompt, parse_mock_feedback_json

    prompt = build_mock_feedback_prompt(**payload)
    try:
        response = _run_prompt(prompt, coach_dir, model=model)
    except CodexAppServerError:
        raise
    except Exception as exc:
        raise CodexAppServerError("Codex整场反馈请求失败。") from exc
    try:
        return parse_mock_feedback_json(response, payload["answers"])
    except ValueError as exc:
        raise CodexAppServerError(str(exc)) from exc


def reply(payload: dict[str, Any], coach_dir: str | Path, model: str | None = None) -> str:
    """Request one report-scoped follow-up reply through the local Codex App Server."""
    from .coach import build_chat_prompt

    prompt = build_chat_prompt(**payload)
    try:
        response = _run_prompt(prompt, coach_dir, model=model)
    except CodexAppServerError:
        raise
    except Exception as exc:
        raise CodexAppServerError("Codex教练对话请求失败。") from exc
    response = response.strip()
    if not response:
        raise CodexAppServerError("Codex返回了空回答。")
    if len(response) > 6000:
        raise CodexAppServerError("Codex回答过长，请缩短问题后重试。")
    return response


def _send(process: subprocess.Popen, message: dict[str, Any]) -> None:
    try:
        process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
        process.stdin.flush()
    except (OSError, ValueError) as exc:
        raise CodexAppServerError("无法向 Codex App Server 发送请求。") from exc


def _read_queue(process: subprocess.Popen, messages: queue.Queue) -> None:
    try:
        for line in process.stdout:
            messages.put(line)
    finally:
        messages.put(None)


def _read_stderr(process: subprocess.Popen, tail: deque[str]) -> None:
    stream = getattr(process, "stderr", None)
    if stream is None:
        return
    try:
        for line in stream:
            cleaned = line.strip()
            if cleaned:
                tail.append(cleaned)
    except OSError:
        pass


def _next_message(messages: queue.Queue, deadline: float) -> dict[str, Any]:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise CodexAppServerError("Codex 请求超时。")
    try:
        line = messages.get(timeout=remaining)
    except queue.Empty as exc:
        raise CodexAppServerError("Codex 请求超时。") from exc
    if line is None:
        raise CodexAppServerError("Codex App Server 已提前退出。")
    try:
        message = json.loads(line)
    except (TypeError, json.JSONDecodeError) as exc:
        raise CodexAppServerError("Codex App Server 返回了无法解析的消息。") from exc
    if not isinstance(message, dict):
        raise CodexAppServerError("Codex App Server 返回了无效消息。")
    return message


def _response(messages: queue.Queue, request_id: int, deadline: float) -> dict[str, Any]:
    while True:
        message = _next_message(messages, deadline)
        if message.get("id") != request_id:
            continue
        if message.get("error"):
            error = message["error"]
            raise CodexAppServerError(str(error.get("message") or "Codex 请求失败。"))
        result = message.get("result")
        if not isinstance(result, dict):
            raise CodexAppServerError("Codex App Server 返回了无效响应。")
        return result


def _run_prompt(
    prompt: str,
    coach_dir: str | Path,
    timeout: int = 90,
    model: str | None = None,
) -> str:
    executable = os.environ.get("CODEX_BIN") or shutil.which("codex")
    if not executable:
        raise CodexAppServerError("找不到 Codex CLI；请先安装并登录 Codex。")
    root = Path(coach_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    # Keep answer text in the request payload only. The coach thread is
    # ephemeral, receives no local execution environment, and gets a
    # read-only policy as defense in depth.
    sandbox_policy = {"type": "readOnly"}
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        process = subprocess.Popen(
            [executable, "app-server", "--stdio"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creationflags,
        )
    except OSError as exc:
        raise CodexAppServerError("无法启动本机 Codex App Server。") from exc

    deadline = time.monotonic() + float(timeout)
    messages: queue.Queue = queue.Queue()
    stderr_tail: deque[str] = deque(maxlen=20)
    reader = threading.Thread(target=_read_queue, args=(process, messages), daemon=True)
    reader.start()
    err_reader = threading.Thread(target=_read_stderr, args=(process, stderr_tail), daemon=True)
    err_reader.start()
    try:
        _send(process, {
            "method": "initialize",
            "id": 0,
            "params": {
                "clientInfo": {
                    "name": "ielts_local_speaking",
                    "title": "IELTS Local Speaking Coach",
                    "version": "1.0.0",
                },
                "capabilities": {"experimentalApi": True},
            },
        })
        _response(messages, 0, deadline)
        _send(process, {"method": "initialized", "params": {}})
        thread_params = {
            "cwd": str(root),
            "approvalPolicy": "never",
            "sandbox": "read-only",
            "ephemeral": True,
            "environments": [],
            "runtimeWorkspaceRoots": [str(root)],
            "serviceName": "ielts_local_speaking",
        }
        if model:
            thread_params["model"] = model
        _send(process, {
            "method": "thread/start",
            "id": 1,
            "params": thread_params,
        })
        thread = _response(messages, 1, deadline).get("thread") or {}
        thread_id = thread.get("id")
        if not thread_id:
            raise CodexAppServerError("Codex 没有创建会话。")
        _send(process, {
            "method": "turn/start",
            "id": 2,
            "params": {
                "threadId": thread_id,
                "input": [{"type": "text", "text": prompt}],
                "cwd": str(root),
                "approvalPolicy": "never",
                "environments": [],
                "runtimeWorkspaceRoots": [str(root)],
                "sandboxPolicy": sandbox_policy,
            },
        })
        _response(messages, 2, deadline)
        final_text = ""
        while True:
            message = _next_message(messages, deadline)
            method = message.get("method")
            params = message.get("params") or {}
            if method == "item/completed":
                item = params.get("item") or {}
                if item.get("type") == "agentMessage" and isinstance(item.get("text"), str):
                    final_text = item["text"]
            elif method == "turn/completed":
                turn = params.get("turn") or {}
                if turn.get("status") != "completed":
                    error = turn.get("error") or {}
                    raise CodexAppServerError(str(error.get("message") or "Codex 请求未完成。"))
                break
            elif message.get("error"):
                error = message["error"]
                raise CodexAppServerError(str(error.get("message") or "Codex 请求失败。"))
        if not final_text.strip():
            raise CodexAppServerError("Codex 返回了空回答。")
        return final_text.strip()
    except CodexAppServerError:
        if stderr_tail:
            log.warning("Codex App Server stderr: %s", " | ".join(stderr_tail))
        raise
    finally:
        try:
            if process.stdin and not process.stdin.closed:
                process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        for stream_name in ("stdout", "stderr"):
            stream = getattr(process, stream_name, None)
            try:
                if stream and not getattr(stream, "closed", True):
                    stream.close()
            except OSError:
                pass


def check_connection(data_dir: str | Path) -> dict[str, Any]:
    """Make one small real request without sending user content."""
    try:
        response = _run_prompt(
            "Reply with exactly this text and nothing else: IELTS_LOCAL_CODEX_OK. Do not inspect files or use tools.",
            Path(data_dir) / "speaking" / "coach",
        )
    except CodexAppServerError as exc:
        return {
            "connected": False,
            "provider": "codex_app_server",
            "message": str(exc),
        }
    connected = response.strip() == "IELTS_LOCAL_CODEX_OK"
    return {
        "connected": connected,
        "provider": "codex_app_server",
        "message": "Codex 连接成功。" if connected else "Codex 已响应，但未返回预期校验文本。",
    }
