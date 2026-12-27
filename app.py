"""Flask application and HTTP API."""
from __future__ import annotations

import io
import json
import logging
import os
import sys
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any

from flask import Flask, Response, g, jsonify, render_template, request, send_file
from werkzeug.exceptions import HTTPException

import db
import exam
import papers
from backup import create_backup, restore_backup
from core.launcher import PROJECT_ROOT, path_id
from modules.vocab import service as vocab_service
from speaking.routes import create_blueprint as create_speaking_blueprint

APP_VERSION = db.APP_VERSION
INSTANCE_ID = uuid.uuid4().hex
log = logging.getLogger("ielts")


def default_data_dir() -> Path:
    """Return the platform's default application data directory."""
    if os.name == "nt":
        # Keep Windows data inside the Desktop project folder.
        return Path(__file__).resolve().parent / "user-data"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "IELTSLocal"


def create_app(data_dir: str | Path | None = None, seed_demo: bool = True) -> Flask:
    app = Flask(__name__, static_folder="static", template_folder="templates")
    root = Path(data_dir) if data_dir else default_data_dir()
    root.mkdir(parents=True, exist_ok=True)
    app.config["DATA_DIR"] = root
    app.config["MAX_CONTENT_LENGTH"] = 300 * 1024 * 1024
    app.config["MAX_BACKUP_CONTENT_LENGTH"] = 8 * 1024 * 1024 * 1024
    app.config["JSON_SORT_KEYS"] = False
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    app.config["DB_PATH"] = root / "db" / "app.sqlite3"
    app.config["PAPERS_DIR"] = root / "papers"
    app.config["BACKUPS_DIR"] = root / "backups"
    db.init_db(app.config["DB_PATH"])
    app.register_blueprint(create_speaking_blueprint())
    if seed_demo:
        conn = db.connect(app.config["DB_PATH"])
        try:
            version_count = conn.execute("SELECT COUNT(*) AS c FROM paper_versions").fetchone()["c"]
            if not version_count:
                source = Path(__file__).parent / "resources" / "demo-paper"
                try:
                    papers.ensure_demo_paper(conn, root, source)
                except papers.PaperError as exc:
                    log.warning("demo paper not registered: %s", exc)
        finally:
            conn.close()

    @app.before_request
    def _open_db():
        db.check_restore_state(app.config["DB_PATH"])
        request.max_content_length = (
            app.config["MAX_BACKUP_CONTENT_LENGTH"]
            if request.path == "/api/restore"
            else app.config["MAX_CONTENT_LENGTH"]
        )
        g.db = db.connect(app.config["DB_PATH"])

    @app.teardown_appcontext
    def _close_db(_exc=None):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    @app.after_request
    def _headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if request.path == "/" or request.path.startswith(("/api/", "/static/")):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    def body() -> dict[str, Any]:
        data = request.get_json(silent=True)
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise exam.ApiError("请求体必须是 JSON 对象")
        return data

    def ok(data: Any, status: int = 200):
        return jsonify({"ok": True, "data": data}), status

    def int_param(value: Any, name: str, default: int = 0, minimum: int = 0) -> int:
        if value is None or value == "":
            return default
        try:
            number = int(value)
        except (TypeError, ValueError):
            raise exam.ApiError(f"{name} 必须是整数")
        if minimum is not None and number < minimum:
            raise exam.ApiError(f"{name} 不能小于 {minimum}")
        return number

    @app.errorhandler(exam.ApiError)
    def _api_error(exc: exam.ApiError):
        return jsonify({"ok": False, "error": {"message": exc.message}}), exc.status

    @app.errorhandler(papers.PaperError)
    def _paper_error(exc: papers.PaperError):
        return jsonify({"ok": False, "error": {"message": str(exc)}}), 400

    @app.errorhandler(HTTPException)
    def _http_error(exc: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": {"message": exc.description or exc.name}}), exc.code
        return exc

    @app.errorhandler(Exception)
    def _unexpected(exc: Exception):
        log.exception("unhandled error")
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": {"message": "服务器内部错误，请查看日志"}}), 500
        return "Internal Server Error", 500

    @app.get("/")
    def index():
        return render_template("index.html", app_version=APP_VERSION)

    @app.get("/api/health")
    def health():
        return ok(
            {
                "version": APP_VERSION,
                "instanceId": INSTANCE_ID,
                "status": "ok",
                "projectId": path_id(PROJECT_ROOT),
                "dataId": path_id(app.config["DATA_DIR"]),
            }
        )

    @app.get("/api/papers")
    def list_papers():
        include_archived = (request.args.get("includeArchived") or "").strip().lower() in {"1", "true", "yes"}
        where_clause = "" if include_archived else "WHERE p.archived_at IS NULL "
        rows = g.db.execute(
            "SELECT pv.id, pv.paper_id, pv.version, pv.manifest_json, pv.created_at, p.title, p.archived_at, "
            "(SELECT COUNT(*) FROM attempts a WHERE a.paper_version_id=pv.id) AS attempt_count "
            "FROM paper_versions pv JOIN papers p ON p.id=pv.paper_id "
            f"{where_clause}ORDER BY pv.id"
        ).fetchall()
        stats_rows = g.db.execute(
            "SELECT a.paper_version_id, a.id AS attempt_id, "
            "COALESCE(a.finished_at, a.created_at) AS at_ts, "
            "r.section, r.raw_score, r.max_score, r.details_json "
            "FROM attempts a "
            "LEFT JOIN results r ON r.attempt_id = a.id "
            "WHERE a.status = 'completed'"
        ).fetchall()
        completed_by_vid: dict[int, set[int]] = {}
        last_at_by_vid: dict[int, str] = {}
        best_scores: dict[tuple[int, str], tuple[float, int, int]] = {}
        for srow in stats_rows:
            vid = srow["paper_version_id"]
            completed_by_vid.setdefault(vid, set()).add(srow["attempt_id"])
            at_ts = srow["at_ts"]
            if at_ts and (vid not in last_at_by_vid or at_ts > last_at_by_vid[vid]):
                last_at_by_vid[vid] = at_ts
            section = srow["section"]
            if section in ("listening", "reading") and srow["max_score"]:
                details = json.loads(srow["details_json"]) if srow["details_json"] else {}
                if not details.get("ungraded"):
                    ratio = srow["raw_score"] / srow["max_score"]
                    candidate = (ratio, int(srow["raw_score"]), int(srow["max_score"]))
                    key = (vid, section)
                    if key not in best_scores or candidate > best_scores[key]:
                        best_scores[key] = candidate
        out = []
        for row in rows:
            vid = row["id"]
            paper = json.loads(row["manifest_json"])
            summary = papers.paper_summary(paper)
            best_l = best_scores.get((vid, "listening"))
            best_r = best_scores.get((vid, "reading"))
            summary.update(
                {
                    "versionId": vid,
                    "paperId": row["paper_id"],
                    "title": paper.get("title") or row["title"],
                    "version": row["version"],
                    "createdAt": row["created_at"],
                    "archived": bool(row["archived_at"]),
                    "archivedAt": row["archived_at"],
                    "attemptCount": row["attempt_count"],
                    "completedCount": len(completed_by_vid.get(vid, ())),
                    "lastAttemptAt": last_at_by_vid.get(vid),
                    "bestListening": {"rawScore": best_l[1], "maxScore": best_l[2]} if best_l else None,
                    "bestReading": {"rawScore": best_r[1], "maxScore": best_r[2]} if best_r else None,
                }
            )
            out.append(summary)
        return ok({"items": out})

    @app.post("/api/papers/<paper_id>/archive")
    def archive_paper_route(paper_id: str):
        return ok(exam.archive_paper(g.db, paper_id))

    @app.post("/api/papers/<paper_id>/restore")
    def restore_paper_route(paper_id: str):
        return ok(exam.restore_paper(g.db, paper_id))

    @app.get("/api/papers/<int:version_id>/public")
    def paper_public(version_id: int):
        row, paper = papers.get_paper_version(g.db, version_id)
        if not row:
            raise exam.ApiError("试卷版本不存在", 404)
        return ok({"versionId": version_id, "paper": papers.public_paper(paper), "summary": papers.paper_summary(paper)})

    @app.post("/api/preflight")
    def preflight():
        data = body()
        version_id = int_param(data.get("versionId"), "versionId")
        row, paper = papers.get_paper_version(g.db, version_id)
        if not row:
            raise exam.ApiError("试卷版本不存在", 404)
        paper["_asset_root"] = row["asset_root"]
        root = Path(app.config["DATA_DIR"]) / row["asset_root"]
        assets = []
        all_ok = True
        for asset in paper.get("assets", []):
            path = (root / asset["path"]).resolve()
            exists = path.is_file() and path.stat().st_size > 0
            if not exists:
                all_ok = False
            assets.append({"id": asset["id"], "mime": asset.get("mime", ""), "exists": exists, "size": path.stat().st_size if path.is_file() else 0})
        timeline_ids = [seg.get("assetId") for seg in paper.get("listening", {}).get("timeline", []) if seg.get("kind") == "audio"]
        audio_ok = all(any(a["id"] == aid and a["exists"] for a in assets) for aid in timeline_ids)
        comp = papers.completeness(paper)
        audio_check = next((a["id"] for a in paper.get("assets", []) if a["id"] == "audio-check"), None)
        return ok(
            {
                "ok": all_ok and audio_ok,
                "assets": assets,
                "counts": comp["counts"],
                "fullReady": comp["fullReady"],
                "audioCheckAssetId": audio_check,
                "summary": papers.paper_summary(paper),
                "versionId": version_id,
            }
        )

    @app.post("/api/attempts")
    def create_attempt():
        data = body()
        attempt_id = exam.create_attempt(
            g.db,
            int_param(data.get("versionId"), "versionId"),
            str(data.get("mode") or "practice"),
            data.get("sections"),
            timed=bool(data.get("timed", True)),
            selection=data.get("selection") or {},
            duration_override_ms=data.get("durationMsOverride"),
        )
        return ok({"attemptId": attempt_id, "snapshot": exam.snapshot(g.db, attempt_id)}, 201)

    @app.post("/api/attempts/<int:attempt_id>/start")
    def start(attempt_id: int):
        data = body()
        return ok(exam.start_attempt(g.db, attempt_id, bool(data.get("mediaReady"))))

    @app.get("/api/attempts/<int:attempt_id>")
    def get_attempt(attempt_id: int):
        return ok(exam.snapshot(g.db, attempt_id))

    @app.post("/api/attempts/<int:attempt_id>/draft")
    def draft(attempt_id: int):
        return ok(exam.save_draft(g.db, attempt_id, body()))

    @app.post("/api/attempts/<int:attempt_id>/heartbeat")
    def heartbeat(attempt_id: int):
        return ok(exam.heartbeat(g.db, attempt_id, body()))

    @app.post("/api/attempts/<int:attempt_id>/audio-next")
    def audio_next(attempt_id: int):
        return ok(exam.audio_next(g.db, attempt_id, body()))

    @app.post("/api/attempts/<int:attempt_id>/submit")
    def submit(attempt_id: int):
        data = body()
        result = exam.submit_section(
            g.db,
            attempt_id,
            data.get("finalDraft"),
            data.get("section"),
            part_timings=data.get("partTimings"),
        )
        result["snapshot"] = exam.snapshot(g.db, attempt_id)
        return ok(result)

    @app.post("/api/attempts/<int:attempt_id>/interrupt")
    def interrupt(attempt_id: int):
        data = body()
        return ok(exam.interrupt_attempt(g.db, attempt_id, data.get("finalDraft"), part_timings=data.get("partTimings")))

    @app.post("/api/attempts/<int:attempt_id>/resume")
    def resume(attempt_id: int):
        return ok(exam.resume_attempt(g.db, attempt_id))

    @app.post("/api/attempts/<int:attempt_id>/pause")
    def pause(attempt_id: int):
        return ok(exam.pause_attempt(g.db, attempt_id, body()))

    @app.delete("/api/attempts/<int:attempt_id>")
    def delete_attempt_route(attempt_id: int):
        return ok(exam.delete_attempt(g.db, attempt_id))

    @app.get("/api/attempts/<int:attempt_id>/report")
    def get_report(attempt_id: int):
        return ok(exam.report(g.db, attempt_id))

    @app.get("/api/attempts/<int:attempt_id>/review-vocab")
    def get_review_vocab(attempt_id: int):
        attempt = exam.attempt_row(g.db, attempt_id)
        if attempt["status"] != exam.STATUS_COMPLETED:
            raise exam.ApiError("真经词汇标注仅在交卷完成后的复盘阶段可用", 403)
        _, paper = exam.paper_for_attempt(g.db, attempt)
        selection = db.loads(attempt["selection_json"], {}) or {}
        passage_ids = selection.get("passageIds") or None
        return ok(vocab_service.build_reading_vocab_payload(g.db, paper, passage_ids=passage_ids))

    @app.get("/api/vocab/card")
    def get_vocab_card():
        surface = (request.args.get("surface") or "").strip()
        if not surface:
            raise exam.ApiError("缺少 surface 参数")
        lemma = (request.args.get("lemma") or "").strip() or None
        form_type = (request.args.get("formType") or "").strip() or None
        change_label = (request.args.get("changeLabel") or "").strip() or None
        refresh = (request.args.get("refresh") or "").strip().lower() in {"1", "true", "yes"}
        allow_online = (request.args.get("offline") or "").strip().lower() not in {"1", "true", "yes"}
        return ok(
            vocab_service.get_vocab_card_detail(
                g.db,
                surface,
                lemma_hint=lemma,
                form_type_hint=form_type,
                change_label_hint=change_label,
                allow_online=allow_online,
                force_refresh=refresh,
            )
        )

    @app.put("/api/vocab/mastered")
    def put_vocab_mastered():
        data = body()
        lemma_key = str(data.get("lemmaKey") or "").strip().lower()
        if not lemma_key:
            raise exam.ApiError("缺少 lemmaKey")
        mastered = bool(data.get("mastered", True))
        return ok(vocab_service.set_mastered(g.db, lemma_key, mastered))

    @app.get("/api/history")
    def get_history():
        include_stats_raw = (request.args.get("includeStats") or "").strip().lower()
        include_stats = include_stats_raw not in {"0", "false", "no"}
        return ok(
            exam.history(
                g.db,
                limit=int_param(request.args.get("limit"), "limit", 20, 1),
                offset=int_param(request.args.get("offset"), "offset", 0, 0),
                mode=request.args.get("mode"),
                status=request.args.get("status"),
                section=request.args.get("section"),
                include_stats=include_stats,
            )
        )

    @app.get("/api/media/<int:version_id>/<asset_id>")
    def media(version_id: int, asset_id: str):
        row, paper = papers.get_paper_version(g.db, version_id)
        if not row:
            raise exam.ApiError("试卷版本不存在", 404)
        paper["_asset_root"] = row["asset_root"]
        resolved = papers.resolve_asset(app.config["DATA_DIR"], paper, asset_id)
        if not resolved:
            raise exam.ApiError("素材不存在", 404)
        path, mime = resolved
        return send_file(path, mimetype=mime, conditional=True)

    @app.get("/api/audio-check")
    def audio_check():
        path = Path(app.root_path) / "resources" / "demo-paper" / "assets" / "audio-check.mp3"
        if not path.is_file():
            raise exam.ApiError("内置音频检查素材不存在", 404)
        return send_file(path, mimetype="audio/mpeg", conditional=True)

    @app.post("/api/imports")
    def import_paper():
        upload = request.files.get("file")
        if not upload or not upload.filename:
            raise exam.ApiError("请选择 ZIP 题包")
        if not upload.filename.lower().endswith(".zip"):
            raise exam.ApiError("只支持 ZIP 题包")
        try:
            result = papers.import_zip(g.db, app.config["DATA_DIR"], upload.stream, upload.filename)
        finally:
            upload.close()
        return ok(result, 201)

    @app.get("/api/attempts/<int:attempt_id>/annotations")
    def get_annotations(attempt_id: int):
        exam.attempt_row(g.db, attempt_id)
        return ok({"items": exam._annotations(g.db, attempt_id)})

    @app.put("/api/attempts/<int:attempt_id>/annotations")
    def put_annotations(attempt_id: int):
        data = body()
        ops = data.get("operations")
        if not isinstance(ops, list):
            raise exam.ApiError("operations 必须是数组")
        return ok({"items": exam.put_annotations(g.db, attempt_id, ops)})

    @app.put("/api/attempts/<int:attempt_id>/view")
    def put_view(attempt_id: int):
        exam.put_view(g.db, attempt_id, body())
        return ok({"saved": True})

    @app.get("/api/review-positions/latest")
    def get_latest_review_position():
        raw_attempt = (request.args.get("attemptId") or "").strip()
        aid = exam._as_int(raw_attempt, "attemptId") if raw_attempt else None
        return ok({"position": exam.latest_review_position(g.db, attempt_id=aid)})

    @app.get("/api/attempts/<int:attempt_id>/review-position")
    def get_attempt_review_position(attempt_id: int):
        section = (request.args.get("section") or "").strip() or None
        return ok(exam.get_review_position(g.db, attempt_id, section=section))

    @app.put("/api/attempts/<int:attempt_id>/review-position")
    def put_attempt_review_position(attempt_id: int):
        return ok(exam.put_review_position(g.db, attempt_id, body()))

    @app.delete("/api/attempts/<int:attempt_id>/review-position")
    def delete_attempt_review_position(attempt_id: int):
        section = (request.args.get("section") or "").strip() or None
        return ok(exam.delete_review_position(g.db, attempt_id, section=section))

    @app.get("/api/attempts/<int:attempt_id>/highlights/export")
    def export_highlights(attempt_id: int):
        fmt = request.args.get("format") or None
        content = exam.export_highlights(g.db, attempt_id, export_format=fmt)
        return Response(
            content,
            mimetype="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="highlights-{attempt_id}.md"'},
        )

    @app.post("/api/attempts/<int:attempt_id>/highlights/export-to-desktop")
    def export_highlights_to_desktop(attempt_id: int):
        data = body()
        fmt = data.get("format") or request.args.get("format") or None
        return ok(exam.export_highlights_to_desktop(g.db, attempt_id, app.config["DATA_DIR"], export_format=fmt))

    @app.post("/api/highlights/export-all")
    def export_all_highlights_to_desktop():
        data = body()
        fmt = data.get("format") or request.args.get("format") or None
        return ok(exam.export_all_highlights_to_desktop(g.db, app.config["DATA_DIR"], export_format=fmt))

    @app.get("/api/highlights")
    def list_all_highlights():
        only_notes = (request.args.get("onlyNotes") or "").strip().lower() in {"1", "true", "yes"}
        return ok(
            exam.all_highlights(
                g.db,
                search=request.args.get("search") or None,
                color=(request.args.get("color") or "").strip() or None,
                paper_id=(request.args.get("paperId") or "").strip() or None,
                only_notes=only_notes,
                limit=int_param(request.args.get("limit"), "limit", 60, 1),
                offset=int_param(request.args.get("offset"), "offset", 0, 0),
            )
        )

    @app.get("/api/highlights/export.csv")
    def export_highlights_csv_route():
        only_notes = (request.args.get("onlyNotes") or "").strip().lower() in {"1", "true", "yes"}
        csv_text = exam.export_highlights_csv(
            g.db,
            search=request.args.get("search") or None,
            color=(request.args.get("color") or "").strip() or None,
            paper_id=(request.args.get("paperId") or "").strip() or None,
            only_notes=only_notes,
        )
        return Response(
            csv_text,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="ielts-highlights.csv"'},
        )

    @app.get("/api/synonyms")
    def list_synonyms():
        only_wrong = (request.args.get("onlyWrong") or "").strip().lower() in {"1", "true", "yes"}
        return ok(
            exam.synonym_cards(
                g.db,
                search=request.args.get("search") or None,
                section=(request.args.get("section") or "").strip() or None,
                paper_id=(request.args.get("paperId") or "").strip() or None,
                only_wrong=only_wrong,
                limit=int_param(request.args.get("limit"), "limit", 60, 1),
                offset=int_param(request.args.get("offset"), "offset", 0, 0),
            )
        )

    @app.get("/api/synonyms/export.csv")
    def export_synonyms_csv_route():
        only_wrong = (request.args.get("onlyWrong") or "").strip().lower() in {"1", "true", "yes"}
        csv_text = exam.export_synonyms_csv(
            g.db,
            search=request.args.get("search") or None,
            section=(request.args.get("section") or "").strip() or None,
            paper_id=(request.args.get("paperId") or "").strip() or None,
            only_wrong=only_wrong,
        )
        return Response(
            csv_text,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="ielts-synonyms.csv"'},
        )

    @app.get("/api/attempts/<int:attempt_id>/essay-revisions")
    def get_essay_revisions(attempt_id: int):
        exam.attempt_row(g.db, attempt_id)
        return ok({"items": exam.essay_revisions(g.db, attempt_id)})

    @app.post("/api/attempts/<int:attempt_id>/essay-revisions")
    def post_essay_revision(attempt_id: int):
        return ok(exam.add_essay_revision(g.db, attempt_id, body()), 201)

    @app.put("/api/attempts/<int:attempt_id>/essay-revisions/<int:revision_id>")
    def put_essay_revision(attempt_id: int, revision_id: int):
        return ok(exam.update_essay_revision(g.db, attempt_id, revision_id, body()))

    @app.delete("/api/attempts/<int:attempt_id>/essay-revisions/<int:revision_id>")
    def delete_essay_revision_route(attempt_id: int, revision_id: int):
        return ok(exam.delete_essay_revision(g.db, attempt_id, revision_id))

    @app.get("/api/attempts/<int:attempt_id>/writing/export.md")
    def export_writing_markdown_route(attempt_id: int):
        content = exam.export_writing_markdown(
            g.db,
            attempt_id,
            task_id=(request.args.get("taskId") or "").strip() or None,
        )
        return Response(
            content,
            mimetype="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="writing-{attempt_id}.md"'},
        )

    @app.get("/api/settings")
    def get_settings():
        return ok(exam.get_settings(g.db))

    @app.put("/api/settings")
    def put_settings():
        return ok(exam.put_settings(g.db, body()))

    @app.get("/api/wrong-items")
    def get_wrong_items():
        dedup_raw = (request.args.get("dedup") or "").strip().lower()
        return ok(
            exam.wrong_items(
                g.db,
                limit=int_param(request.args.get("limit"), "limit", 50, 1),
                offset=int_param(request.args.get("offset"), "offset", 0, 0),
                section=request.args.get("section"),
                dedup=dedup_raw in {"1", "true", "yes"},
                paper_id=(request.args.get("paperId") or "").strip() or None,
                qtype=(request.args.get("qtype") or "").strip() or None,
            )
        )

    @app.post("/api/retries")
    def retries():
        data = body()
        attempt_id = int_param(data.get("attemptId"), "attemptId") if data.get("attemptId") is not None else None
        version_id = int_param(data.get("versionId"), "versionId") if data.get("versionId") is not None else None
        if attempt_id is None and version_id is None:
            raise exam.ApiError("缺少 attemptId 或 versionId")
        item_ids = data.get("itemIds") or []
        if not isinstance(item_ids, list):
            raise exam.ApiError("itemIds 必须是数组")
        new_id = exam.retry_items(
            g.db,
            attempt_id,
            [str(x) for x in item_ids],
            bool(data.get("timed", True)),
            version_id=version_id,
        )
        return ok({"attemptId": new_id}, 201)

    backup_tokens_lock = threading.Lock()
    backup_tokens: dict[str, Path] = {}

    def _backup_scope() -> str:
        data = body()
        scope = str(data.get("scope") or request.args.get("scope") or "full").strip().lower()
        if scope not in {"full", "user"}:
            raise exam.ApiError("scope 必须是 full 或 user")
        return scope

    @app.post("/api/backups")
    def backup():
        path = create_backup(app.config["DATA_DIR"], app.config["DB_PATH"], scope=_backup_scope())
        return send_file(path, as_attachment=True, download_name=path.name, mimetype="application/zip")

    @app.post("/api/backups/prepare")
    def prepare_backup():
        scope = _backup_scope()
        path = create_backup(app.config["DATA_DIR"], app.config["DB_PATH"], scope=scope)
        token = uuid.uuid4().hex
        with backup_tokens_lock:
            if len(backup_tokens) >= 16:
                oldest = next(iter(backup_tokens))
                backup_tokens.pop(oldest, None)
            backup_tokens[token] = path
        return ok(
            {
                "token": token,
                "filename": path.name,
                "size": path.stat().st_size,
                "scope": scope,
                "downloadUrl": f"/api/backups/download/{token}",
            }
        )

    @app.get("/api/backups/download/<token>")
    def download_backup(token: str):
        with backup_tokens_lock:
            path = backup_tokens.get(token)
        if not path or not path.is_file():
            raise exam.ApiError("备份下载链接无效或已过期，请重新生成", 404)
        return send_file(path, as_attachment=True, download_name=path.name, mimetype="application/zip")

    @app.post("/api/restore")
    def restore():
        upload = request.files.get("file")
        if not upload or not upload.filename:
            raise exam.ApiError("请选择备份 ZIP")
        # Close this request's connection before replacing the database file on Windows.
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()
        try:
            result = restore_backup(app.config["DATA_DIR"], app.config["DB_PATH"], upload.stream)
        finally:
            upload.close()
        return ok(result)

    return app
