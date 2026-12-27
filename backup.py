"""Consistent backup and restore for the local data directory."""
from __future__ import annotations

import json
import shutil
import sqlite3
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import db
from papers import PaperError, _safe_extract

BACKUP_MARKER = "IELTSLocalBackup"
BACKUP_MAX_FILE_BYTES = 2 * 1024 * 1024 * 1024
BACKUP_MAX_TOTAL_BYTES = 8 * 1024 * 1024 * 1024
_PRECOMPRESSED_SUFFIXES = {
    ".mp3", ".webm", ".ogg", ".m4a", ".aac", ".3gp", ".mp4",
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".zip", ".gz", ".br",
}


def _compression_for(path: Path) -> int:
    return zipfile.ZIP_STORED if path.suffix.lower() in _PRECOMPRESSED_SUFFIXES else zipfile.ZIP_DEFLATED


def _write_tree_to_zip(zf: zipfile.ZipFile, source_dir: Path, archive_prefix: str) -> None:
    if not source_dir.is_dir():
        return
    for path in sorted(source_dir.rglob("*")):
        if path.is_file():
            arcname = f"{archive_prefix}/{path.relative_to(source_dir).as_posix()}"
            zf.write(path, arcname, compress_type=_compression_for(path))


class _SeekableStreamAdapter:
    """Expose the seekable method expected by older zipfile versions."""

    def __init__(self, stream):
        self._stream = stream

    def __getattr__(self, name):
        return getattr(self._stream, name)

    def seekable(self):
        return True


def create_backup(data_dir: str | Path, db_path: str | Path, *, scope: str = "full") -> Path:
    if scope not in {"full", "user"}:
        raise PaperError("备份范围必须是 full 或 user")
    data_dir = Path(data_dir)
    db_path = Path(db_path)
    backups = data_dir / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    prefix = "ielts-backup" if scope == "full" else "ielts-user-backup"
    out = backups / f"{prefix}-{stamp}.zip"
    if out.exists():
        out = backups / f"{prefix}-{stamp}-{uuid.uuid4().hex[:6]}.zip"
    tmp = backups / f".tmp-{uuid.uuid4().hex}"
    tmp.mkdir()
    try:
        dest_db = tmp / "app.sqlite3"
        source = sqlite3.connect(str(db_path), timeout=30)
        source.execute("PRAGMA busy_timeout=5000")
        target = sqlite3.connect(str(dest_db))
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        manifest_bytes = json.dumps(
            {
                "marker": BACKUP_MARKER,
                "scope": scope,
                "createdAt": datetime.now().isoformat(timespec="seconds"),
                "appVersion": db.APP_VERSION,
            },
            ensure_ascii=False,
            indent=2,
        ).encode("utf-8")
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
            zf.writestr("backup.json", manifest_bytes, compress_type=zipfile.ZIP_DEFLATED)
            zf.write(dest_db, "app.sqlite3", compress_type=zipfile.ZIP_DEFLATED)
            if scope == "full":
                _write_tree_to_zip(zf, data_dir / "papers", "papers")
                _write_tree_to_zip(zf, data_dir / "speaking" / "assets", "speaking/assets")
            _write_tree_to_zip(zf, data_dir / "speaking" / "recordings", "speaking/recordings")
    except Exception:
        out.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def _find_root(staging: Path) -> Path:
    if (staging / "backup.json").is_file():
        return staging
    for child in staging.iterdir():
        if child.is_dir() and (child / "backup.json").is_file():
            return child
    raise PaperError("备份中找不到 backup.json")


REQUIRED_TABLES = {
    "papers", "paper_versions", "attempts", "section_runs", "answers",
    "essays", "marks", "annotations", "view_positions", "results", "settings",
}


def _validate_database(path: Path) -> None:
    if not path.is_file() or path.stat().st_size == 0:
        raise PaperError("备份中的数据库为空")
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise PaperError(f"无法打开备份数据库：{exc}") from None
    try:
        check = conn.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise PaperError("备份数据库完整性检查失败")
        fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
        if fk_errors:
            raise PaperError("备份数据库外键完整性检查失败")
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = REQUIRED_TABLES - tables
        if missing:
            raise PaperError(f"备份数据库缺少表：{', '.join(sorted(missing))}")
    except sqlite3.DatabaseError as exc:
        raise PaperError(f"备份数据库无法读取：{exc}") from None
    finally:
        conn.close()


def _resolve_contained_path(base: Path, rel: str) -> Path | None:
    rel_clean = rel.replace("\\", "/").strip().lstrip("/")
    if not rel_clean:
        return None
    base_resolved = base.resolve()
    target = (base_resolved / rel_clean).resolve()
    if base_resolved != target and base_resolved not in target.parents:
        return None
    return target


def _check_backup_contents(root: Path, restored_db: Path, data_dir: Path, scope: str) -> list[str]:
    """Validate referenced personal recordings and check paper/speaking media files."""
    missing_resources: list[str] = []
    conn = sqlite3.connect(f"{restored_db.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "speaking_answers" in tables:
            missing_recordings: list[str] = []
            for row in conn.execute(
                "SELECT audio_path FROM speaking_answers WHERE audio_path IS NOT NULL AND TRIM(audio_path) != ''"
            ):
                rel = str(row["audio_path"]).lstrip("/\\")
                target = _resolve_contained_path(root, rel)
                if target is None or not target.is_file():
                    missing_recordings.append(rel)
            if missing_recordings:
                raise PaperError(f"备份缺少数据库引用的个人录音文件：{', '.join(missing_recordings)}")

        asset_base = root if scope == "full" else data_dir
        if "paper_versions" in tables:
            checked_dirs: set[str] = set()
            for row in conn.execute(
                "SELECT asset_root, manifest_json FROM paper_versions WHERE asset_root IS NOT NULL AND TRIM(asset_root) != ''"
            ):
                asset_root = str(row["asset_root"]).strip().replace("\\", "/").strip("/")
                asset_dir = _resolve_contained_path(asset_base, asset_root)
                if asset_dir is None or not asset_dir.is_dir():
                    if asset_root not in checked_dirs:
                        missing_resources.append(asset_root)
                        checked_dirs.add(asset_root)
                    continue
                try:
                    manifest = json.loads(row["manifest_json"] or "{}")
                except (json.JSONDecodeError, TypeError):
                    manifest = {}
                for asset in manifest.get("assets") or []:
                    if not isinstance(asset, dict):
                        continue
                    rel_asset = str(asset.get("path") or "").strip().replace("\\", "/").lstrip("/")
                    if not rel_asset:
                        continue
                    file_path = _resolve_contained_path(asset_dir, rel_asset)
                    if file_path is None or not file_path.is_file():
                        missing_resources.append(f"{asset_root}/{rel_asset}")

        if "speaking_assets" in tables:
            for row in conn.execute(
                "SELECT relative_path FROM speaking_assets WHERE relative_path IS NOT NULL AND TRIM(relative_path) != ''"
            ):
                rel_asset = str(row["relative_path"]).strip().replace("\\", "/").lstrip("/")
                file_path = _resolve_contained_path(asset_base, rel_asset)
                if file_path is None or not file_path.is_file():
                    missing_resources.append(rel_asset)
    finally:
        conn.close()
    unique_missing = sorted(set(missing_resources))
    if scope == "full" and unique_missing:
        raise PaperError(f"完整备份缺少以下资源文件：{', '.join(unique_missing)}")
    return unique_missing


def _remove_path(target: Path) -> None:
    if target.is_dir() and not target.is_symlink():
        shutil.rmtree(target)
    elif target.exists() or target.is_symlink():
        target.unlink()


def _rollback_swaps(rollback_stack: list[tuple[Path, Path | None]]) -> list[str]:
    """Restore moved originals in reverse swap order, collecting any per-item failures."""
    errors: list[str] = []
    for live_target, saved_slot in reversed(rollback_stack):
        try:
            if saved_slot is not None:
                if not saved_slot.exists():
                    errors.append(f"{live_target.name}: 暂存原件缺失")
                    continue
                _remove_path(live_target)
                live_target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(saved_slot), str(live_target))
            else:
                _remove_path(live_target)
        except Exception as exc:
            errors.append(f"{live_target.name}: {exc}")
    return errors


def _verify_original_db_readonly(db_path: Path) -> str | None:
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return "原数据库文件缺失或为空"
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
        check = conn.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            return "原数据库完整性检查失败"
        return None
    except sqlite3.Error as exc:
        return f"原数据库无法只读打开：{exc}"
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _verify_restored_target(data_dir: Path, db_path: Path) -> None:
    db.init_db(db_path)
    conn = db.connect(db_path)
    try:
        check = conn.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise RuntimeError("恢复后数据库完整性校验失败")
        conn.execute("SELECT COUNT(*) FROM attempts").fetchone()
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "speaking_answers" in tables:
            sample = conn.execute(
                "SELECT audio_path FROM speaking_answers WHERE audio_path IS NOT NULL AND TRIM(audio_path) != '' LIMIT 1"
            ).fetchone()
            if sample and not (data_dir / sample["audio_path"]).is_file():
                raise RuntimeError(f"恢复后找不到样本录音文件：{sample['audio_path']}")
    finally:
        conn.close()


def restore_backup(data_dir: str | Path, db_path: str | Path, stream) -> dict[str, Any]:
    data_dir = Path(data_dir)
    db_path = Path(db_path)
    staging = data_dir / "staging" / f"restore-{uuid.uuid4().hex}"
    staging.mkdir(parents=True)
    keep_staging = False
    try:
        try:
            zip_stream = stream if callable(getattr(stream, "seekable", None)) else _SeekableStreamAdapter(stream)
            with zipfile.ZipFile(zip_stream) as zf:
                _safe_extract(
                    zf,
                    staging,
                    max_file_size=BACKUP_MAX_FILE_BYTES,
                    max_total_size=BACKUP_MAX_TOTAL_BYTES,
                )
        except zipfile.BadZipFile:
            raise PaperError("上传文件不是合法备份 ZIP") from None
        root = _find_root(staging)
        try:
            meta = json.loads((root / "backup.json").read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise PaperError("备份 backup.json 不是合法 JSON") from None
        if meta.get("marker") != BACKUP_MARKER:
            raise PaperError("这不是本软件生成的备份")
        scope = meta.get("scope", "full")
        if scope not in {"full", "user"}:
            raise PaperError("备份 scope 不受支持")
        restored_db = root / "app.sqlite3"
        if not restored_db.is_file():
            raise PaperError("备份中缺少数据库")
        _validate_database(restored_db)
        missing_resources = _check_backup_contents(root, restored_db, data_dir, scope)
        conn = db.connect(db_path)
        try:
            active = conn.execute(
                "SELECT COUNT(*) AS c FROM attempts WHERE status IN ('pending','running','paused','interrupted')"
            ).fetchone()["c"]
            speaking_table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='speaking_sessions'"
            ).fetchone()
            active_speaking = (
                conn.execute(
                    "SELECT COUNT(*) AS c FROM speaking_sessions WHERE mode='mock' AND status='running'"
                ).fetchone()["c"]
                if speaking_table
                else 0
            )
        finally:
            conn.close()
        if active or active_speaking:
            raise PaperError("还有未完成的考试或进行中的口语模考，请先完成或保存退出后再恢复")
        safety = create_backup(data_dir, db_path, scope=scope)
        prev_dir = staging / "prev"
        prev_dir.mkdir(parents=True, exist_ok=True)
        rollback_stack: list[tuple[Path, Path | None]] = []
        slot_seq = 0

        def _swap_entry(live_target: Path, staged_source: Path | None) -> None:
            nonlocal slot_seq
            saved_slot: Path | None = None
            if live_target.exists():
                slot_seq += 1
                saved_slot = prev_dir / f"slot-{slot_seq}-{live_target.name}"
                shutil.move(str(live_target), str(saved_slot))
            rollback_stack.append((live_target, saved_slot))
            if staged_source is not None and staged_source.exists():
                live_target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(staged_source), str(live_target))

        with db.DB_LOCK:
            try:
                db_path.parent.mkdir(parents=True, exist_ok=True)
                _swap_entry(db_path, restored_db)
                for suffix in ("-wal", "-shm"):
                    _swap_entry(Path(str(db_path) + suffix), None)
                if scope == "full":
                    restored_papers = root / "papers"
                    papers_dest = data_dir / "papers"
                    _swap_entry(papers_dest, restored_papers if restored_papers.is_dir() else None)
                restored_speaking = root / "speaking"
                speaking_destination = data_dir / "speaking"
                folders = ("assets", "recordings") if scope == "full" else ("recordings",)
                for folder in folders:
                    destination = speaking_destination / folder
                    source = restored_speaking / folder
                    _swap_entry(destination, source if source.is_dir() else None)
                _verify_restored_target(data_dir, db_path)
                db.restore_incomplete_marker(db_path).unlink(missing_ok=True)
            except Exception as exc:
                rb_errors = _rollback_swaps(rollback_stack)
                db_err = _verify_original_db_readonly(db_path)
                if db_err:
                    rb_errors.append(db_err)
                if rb_errors:
                    keep_staging = True
                    marker = db.restore_incomplete_marker(db_path)
                    marker.parent.mkdir(parents=True, exist_ok=True)
                    marker.write_text(
                        json.dumps(
                            {
                                "stagingPrev": prev_dir.relative_to(data_dir).as_posix(),
                                "safetyBackup": safety.name,
                                "errors": rb_errors,
                                "cause": str(exc),
                            },
                            ensure_ascii=False,
                            indent=2,
                        ),
                        encoding="utf-8",
                    )
                    raise PaperError(
                        f"恢复失败且自动回滚未完成（{'; '.join(rb_errors)}）。"
                        f"未归位原件保留在 {prev_dir.relative_to(data_dir).as_posix()}，"
                        f"安全备份：{safety.name}。请先将安全备份恢复到空白目录确认原记录完整，勿继续写入。"
                    ) from exc
                db.restore_incomplete_marker(db_path).unlink(missing_ok=True)
                if isinstance(exc, PaperError):
                    raise
                raise PaperError(f"恢复失败，已自动回滚到原数据（安全备份：{safety.name}）：{exc}") from exc
        return {
            "restored": True,
            "scope": scope,
            "message": "恢复完成，请重启软件后查看记录",
            "safetyBackup": safety.name,
            "missingResources": missing_resources,
        }
    finally:
        if not keep_staging:
            shutil.rmtree(staging, ignore_errors=True)
