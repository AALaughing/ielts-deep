"""Offline speech recognition for Speaking recordings.

The runtime only loads a model from an explicit local directory. Model setup is
an opt-in operation handled by tools/download_speaking_asr_model.py.
"""
from __future__ import annotations

import gc
import importlib
import importlib.metadata
import importlib.util
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

log = logging.getLogger("ielts.speaking.asr")
DEFAULT_ASR_PROMPT = "IELTS Speaking test response in natural English with clear punctuation."


class ASRError(RuntimeError):
    def __init__(self, message: str, *, code: str = "asr_error", status: int = 503):
        super().__init__(message)
        self.code = code
        self.status = status


_MODEL_LOCK = threading.RLock()
_MODEL_PATH: str | None = None
_MODEL: Any = None


def default_model_path(project_root: str | Path, model_size: str = "small") -> Path:
    if model_size not in {"small", "medium"}:
        raise ValueError("model_size must be 'small' or 'medium'")
    return Path(project_root).resolve() / "models" / f"faster-whisper-{model_size}"


def resolve_model_path(
    configured_path: str | None,
    project_root: str | Path,
    model_size: str = "small",
) -> Path:
    raw = (configured_path or "").strip()
    path = Path(raw).expanduser() if raw else default_model_path(project_root, model_size)
    if not path.is_absolute():
        path = Path(project_root) / path
    return path.resolve()


def _model_directory_problem(path: Path) -> str | None:
    if not path.exists():
        return "本地模型目录不存在。请先运行本地模型安装步骤，或在口语设置中填写目录。"
    if not path.is_dir():
        return "本地模型路径不是文件夹。"
    missing = [name for name in ("model.bin", "config.json", "tokenizer.json") if not (path / name).is_file()]
    if missing:
        return "模型文件不完整，缺少：" + ", ".join(missing)
    return None


def get_asr_status(
    configured_path: str | None,
    project_root: str | Path,
    model_size: str = "small",
) -> dict[str, Any]:
    model_path = resolve_model_path(configured_path, project_root, model_size)
    installed = importlib.util.find_spec("faster_whisper") is not None
    runtime_ready = False
    if installed:
        try:
            importlib.import_module("faster_whisper")
            runtime_ready = True
        except Exception:
            runtime_ready = False
    problem = _model_directory_problem(model_path)
    if not installed:
        message = "本地识别组件未安装。请运行 tools/setup-speaking-asr.cmd。"
        code = "dependency_missing"
    elif not runtime_ready:
        message = "本地识别组件已安装但无法在当前Python环境加载。请运行 tools/setup-speaking-asr.cmd 并检查安装输出。"
        code = "dependency_load_failed"
    elif problem:
        message = problem
        code = "model_missing"
    else:
        message = "本地英语识别已就绪。录音只在本机处理，不会上传识别服务。"
        code = "ready"
    try:
        version = importlib.metadata.version("faster-whisper") if installed else None
    except importlib.metadata.PackageNotFoundError:
        version = None
    return {
        "ready": installed and runtime_ready and problem is None,
        "installed": installed,
        "runtimeReady": runtime_ready,
        "engine": "faster-whisper",
        "version": version,
        "device": "cpu",
        "computeType": "int8",
        "modelSize": model_size,
        "modelPath": str(model_path),
        "code": code,
        "message": message,
    }


def _load_model(model_path: Path):
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:
        raise ASRError(
            "本地识别组件无法加载，请运行 tools/setup-speaking-asr.cmd 检查依赖。",
            code="dependency_load_failed",
        ) from exc
    try:
        # The directory and tokenizer are validated before construction. This
        # prevents model names or incomplete folders from triggering downloads.
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        return WhisperModel(
            str(model_path),
            device="cpu",
            compute_type="int8",
            local_files_only=True,
        )
    except Exception as exc:
        raise ASRError(
            "本地模型无法加载。请检查模型文件完整性和 faster-whisper 安装。",
            code="model_load_failed",
        ) from exc


def _get_model(model_path: Path):
    global _MODEL, _MODEL_PATH
    key = str(model_path.resolve())
    with _MODEL_LOCK:
        if _MODEL is None or _MODEL_PATH != key:
            if _MODEL is not None:
                _MODEL = None
                _MODEL_PATH = None
                gc.collect()
            _MODEL = _load_model(model_path)
            _MODEL_PATH = key
        return _MODEL


def _join_segments(segments: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for segment in segments:
        piece = segment.get("text", "")
        if not piece:
            continue
        if not parts:
            parts.append(piece.lstrip())
            continue
        prev = parts[-1]
        if prev[-1].isspace() or piece[0].isspace() or piece[0] in ",.;:!?)]}":
            parts.append(piece)
        else:
            parts.append(" " + piece)
    return "".join(parts).strip()


def transcribe_local(
    audio_path: str | Path,
    model_path: str | Path,
    *,
    model_loader=None,
) -> dict[str, Any]:
    audio = Path(audio_path).resolve()
    model_dir = Path(model_path).resolve()
    if not audio.is_file() or audio.stat().st_size <= 0:
        raise ASRError("录音文件不存在或为空。", code="audio_missing", status=404)
    problem = _model_directory_problem(model_dir)
    if problem:
        raise ASRError(problem, code="model_missing")
    if importlib.util.find_spec("faster_whisper") is None and model_loader is None:
        raise ASRError(
            "本地识别组件未安装。请运行 tools/setup-speaking-asr.cmd。",
            code="dependency_missing",
        )

    started = time.perf_counter()
    try:
        with _MODEL_LOCK:
            model = model_loader(model_dir) if model_loader else _get_model(model_dir)
            segments_iter, info = model.transcribe(
                str(audio),
                task="transcribe",
                language="en",
                beam_size=5,
                vad_filter=True,
                initial_prompt=DEFAULT_ASR_PROMPT,
            )
            # faster-whisper is lazy; iterating here runs inference to completion.
            segments = list(segments_iter)
    except ASRError:
        raise
    except Exception as exc:
        log.exception("Local ASR transcription failed for %s", audio)
        raise ASRError(
            "本地识别失败。请确认录音可播放、模型可用后重试。",
            code="transcription_failed",
        ) from exc

    normalized = [
        {
            "start": round(float(segment.start), 3),
            "end": round(float(segment.end), 3),
            "text": str(segment.text),
        }
        for segment in segments
    ]
    return {
        "rawText": _join_segments(normalized),
        "segments": normalized,
        "language": getattr(info, "language", "en"),
        "languageProbability": round(float(getattr(info, "language_probability", 0.0)), 4),
        "durationSeconds": round(float(getattr(info, "duration", 0.0)), 3),
        "elapsedSeconds": round(time.perf_counter() - started, 3),
        "model": model_dir.name,
        "engine": "faster-whisper",
        "device": "cpu",
        "computeType": "int8",
    }
