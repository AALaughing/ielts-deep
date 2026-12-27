"""Paper package loading, validation, registration and ZIP import."""
from __future__ import annotations

import json
import shutil
import tempfile
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from db import dumps, iso, write_tx

SCHEMA_VERSION = 1
_UNSAFE_SEGMENT_CHARS = set('/\\:*?"<>|')


class PaperError(ValueError):
    pass


def _safe_path_segment(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if (
        not text
        or text in {".", ".."}
        or any(ch in _UNSAFE_SEGMENT_CHARS or ord(ch) < 32 for ch in text)
        or text.endswith((".", " "))
    ):
        raise PaperError(f"{field} 包含非法路径字符：{value}")
    return text


def _read_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise PaperError(f"缺少文件：{path.name}") from None
    except json.JSONDecodeError as exc:
        raise PaperError(f"{path.name} 不是合法 JSON：{exc}") from None


def load_paper_dir(root: str | Path) -> dict[str, Any]:
    root = Path(root)
    manifest = _read_json(root / "manifest.json")
    content = _read_json(root / "content.json")
    keys = _read_json(root / "keys.json")
    review_file = _read_json(root / "review.json")
    if not isinstance(manifest, dict) or not isinstance(content, dict):
        raise PaperError("manifest.json / content.json 必须是对象")
    paper = dict(manifest)
    paper.update(content)
    paper["keys"] = keys if isinstance(keys, dict) else {}
    paper["review"] = review_file.get("items", {}) if isinstance(review_file, dict) else {}
    paper["transcript"] = review_file.get("transcript", []) if isinstance(review_file, dict) else []
    return paper


def _iter_section_groups(paper: dict[str, Any], section: str) -> list[dict[str, Any]]:
    groups = {g.get("id"): g for g in paper.get("groups", []) if isinstance(g, dict)}
    if section == "listening":
        ids = [gid for part in paper.get("listening", {}).get("parts", []) for gid in part.get("groupIds", [])]
    elif section == "reading":
        ids = [gid for p in paper.get("reading", {}).get("passages", []) for gid in p.get("groupIds", [])]
    else:
        return []
    return [groups[gid] for gid in ids if gid in groups]


def paper_counts(paper: dict[str, Any]) -> dict[str, Any]:
    listening_items = [i for g in _iter_section_groups(paper, "listening") for i in g.get("items", [])]
    reading_items = [i for g in _iter_section_groups(paper, "reading") for i in g.get("items", [])]
    listening_numbers = len({n for i in listening_items for n in i.get("numbers", [])})
    reading_numbers = len({n for i in reading_items for n in i.get("numbers", [])})
    return {
        "listening": {
            "parts": len(paper.get("listening", {}).get("parts", [])),
            "questions": listening_numbers,
        },
        "reading": {
            "passages": len(paper.get("reading", {}).get("passages", [])),
            "questions": reading_numbers,
        },
        "writing": {
            "tasks": len(paper.get("writing", {}).get("tasks", [])),
        },
    }


def completeness(paper: dict[str, Any]) -> dict[str, Any]:
    counts = paper_counts(paper)
    has_audio = any(a.get("mime", "").startswith("audio/") for a in paper.get("assets", []))
    full_ready = (
        counts["listening"]["parts"] >= 4
        and counts["listening"]["questions"] >= 40
        and has_audio
        and counts["reading"]["passages"] >= 3
        and counts["reading"]["questions"] >= 40
        and counts["writing"]["tasks"] >= 2
    )
    return {"counts": counts, "fullReady": full_ready, "hasAudio": has_audio}


def validate_paper(paper: dict[str, Any], root: str | Path | None = None, full_demo: bool = False) -> None:
    if paper.get("schemaVersion") != SCHEMA_VERSION:
        raise PaperError(f"schemaVersion 必须为 {SCHEMA_VERSION}")
    for field in ("paperId", "version", "title", "examType"):
        if not str(paper.get(field, "")).strip():
            raise PaperError(f"缺少字段 {field}")
    _safe_path_segment(paper.get("paperId"), "paperId")
    _safe_path_segment(paper.get("version"), "version")
    if paper.get("examType") != "academic":
        raise PaperError("当前只支持 IELTS Academic")
    if not isinstance(paper.get("assets", []), list):
        raise PaperError("assets 必须是数组")

    asset_ids: set[str] = set()
    asset_paths: dict[str, str] = {}
    for asset in paper.get("assets", []):
        if not isinstance(asset, dict) or not asset.get("id") or not asset.get("path"):
            raise PaperError("asset 缺少 id 或 path")
        if asset["id"] in asset_ids:
            raise PaperError(f"重复 asset id：{asset['id']}")
        asset_ids.add(asset["id"])
        rel = PurePosixPath(str(asset["path"]))
        if rel.is_absolute() or ".." in rel.parts:
            raise PaperError(f"asset 路径越界：{asset['path']}")
        asset_paths[asset["id"]] = str(asset["path"])

    group_ids: set[str] = set()
    item_ids: set[str] = set()
    group_section: dict[str, str] = {}
    for part in paper.get("listening", {}).get("parts", []):
        for gid in part.get("groupIds", []):
            if gid in group_section and group_section[gid] != "listening":
                raise PaperError(f"group 被多个科目引用：{gid}")
            group_section[gid] = "listening"
    for passage in paper.get("reading", {}).get("passages", []):
        for gid in passage.get("groupIds", []):
            if gid in group_section and group_section[gid] != "reading":
                raise PaperError(f"group 被多个科目引用：{gid}")
            group_section[gid] = "reading"
    numbers_by_section: dict[str, set[int]] = {"listening": set(), "reading": set()}
    for group in paper.get("groups", []):
        gid = group.get("id")
        if not gid or gid in group_ids:
            raise PaperError(f"group id 缺失或重复：{gid}")
        group_ids.add(gid)
        section = group_section.get(gid)
        if section is None:
            raise PaperError(f"group 未被任何部分引用：{gid}")
        if not group.get("instruction"):
            raise PaperError(f"group {gid} 缺少 instruction")
        if group.get("presentation") not in {"plain", "judgment", "matching", "completion", "diagram"}:
            raise PaperError(f"group {gid} presentation 非法")
        for item in group.get("items", []):
            iid = item.get("id")
            if not iid or iid in item_ids:
                raise PaperError(f"item id 缺失或重复：{iid}")
            item_ids.add(iid)
            nums = item.get("numbers")
            if not isinstance(nums, list) or not nums or not all(isinstance(n, int) for n in nums):
                raise PaperError(f"item {iid} numbers 非法")
            for n in nums:
                if n in numbers_by_section[section]:
                    raise PaperError(f"{section} 题号重复：{n}")
                numbers_by_section[section].add(n)
            kind = item.get("input")
            if kind not in {"text", "single", "multi"}:
                raise PaperError(f"item {iid} input 非法")
            options = item.get("options", [])
            opt_ids: set[str] = set()
            for opt in options:
                oid = opt.get("id")
                if not oid or oid in opt_ids:
                    raise PaperError(f"item {iid} option 缺失或重复")
                opt_ids.add(oid)
            if kind in {"single", "multi"} and not options:
                raise PaperError(f"item {iid} 缺少 options")
            if kind == "multi":
                max_sel = item.get("maxSelections")
                if not isinstance(max_sel, int) or max_sel < 1:
                    raise PaperError(f"item {iid} maxSelections 非法")
            rule = paper.get("keys", {}).get(iid)
            if not rule:
                raise PaperError(f"缺少答案键：{iid}")
            rkind = rule.get("kind")
            if rkind not in {"text", "single", "unordered"}:
                raise PaperError(f"{iid} 答案键 kind 非法")
            if kind == "text" and rkind != "text":
                raise PaperError(f"{iid} 答案键类型不匹配")
            if kind == "single" and rkind != "single":
                raise PaperError(f"{iid} 答案键类型不匹配")
            if kind == "multi" and rkind != "unordered":
                raise PaperError(f"{iid} 答案键类型不匹配")
            if kind == "single":
                if rule.get("correctOptionId") not in opt_ids:
                    raise PaperError(f"{iid} 正确选项不存在")
                allowed = rule.get("allowedOptionIds")
                if allowed is not None:
                    if (
                        not isinstance(allowed, list)
                        or not allowed
                        or len(set(allowed)) != len(allowed)
                        or any(c not in opt_ids for c in allowed)
                        or rule.get("correctOptionId") not in allowed
                    ):
                        raise PaperError(f"{iid} allowedOptionIds 非法")
                if int(rule.get("maxScore", 0)) < 1:
                    raise PaperError(f"{iid} maxScore 非法")
            if kind == "multi":
                correct = rule.get("correctOptionIds", [])
                if not correct or any(c not in opt_ids for c in correct) or len(set(correct)) != len(correct):
                    raise PaperError(f"{iid} 正确选项集合非法")
                max_score = int(rule.get("maxScore", 0))
                if max_score < 1 or max_score > len(correct):
                    raise PaperError(f"{iid} maxScore 非法")
            if kind == "text":
                accepted = rule.get("accepted", [])
                if not accepted or not all(isinstance(a, str) and a.strip() for a in accepted):
                    raise PaperError(f"{iid} accepted 非法")
                if not int(rule.get("maxScore", 0)):
                    raise PaperError(f"{iid} maxScore 非法")
                word_rule = item.get("wordRule")
                if word_rule:
                    if not isinstance(word_rule.get("maxWords"), int) or word_rule["maxWords"] < 0:
                        raise PaperError(f"{iid} wordRule 非法")
                    allowance = int(word_rule.get("numberAllowance", 0))
                    if allowance not in (0, 1, 2, 3):
                        raise PaperError(f"{iid} numberAllowance 非法")
                    for accepted_value in accepted:
                        from scoring import _word_limit_ok

                        if not _word_limit_ok(accepted_value, word_rule):
                            raise PaperError(f"{iid} accepted 超出字数限制：{accepted_value}")

    for section in ("listening", "reading"):
        for group in _iter_section_groups(paper, section):
            if group.get("id") not in group_ids:
                raise PaperError(f"{section} 引用了不存在的 group")
    for gid in group_ids:
        if not any(g.get("id") == gid for g in paper.get("groups", [])):
            raise PaperError(f"group 不存在：{gid}")

    for part in paper.get("listening", {}).get("parts", []):
        for gid in part.get("groupIds", []):
            if gid not in group_ids:
                raise PaperError(f"listening part 引用了不存在的 group：{gid}")
    for passage in paper.get("reading", {}).get("passages", []):
        if not passage.get("blocks"):
            raise PaperError(f"阅读文章 {passage.get('id')} 缺少 blocks")
        for gid in passage.get("groupIds", []):
            if gid not in group_ids:
                raise PaperError(f"reading passage 引用了不存在的 group：{gid}")

    timeline = paper.get("listening", {}).get("timeline", [])
    for seg in timeline:
        if seg.get("kind") == "audio":
            if seg.get("assetId") not in asset_ids:
                raise PaperError(f"timeline 引用了不存在的 asset：{seg.get('assetId')}")
        elif seg.get("kind") != "silence":
            raise PaperError(f"timeline segment kind 非法：{seg.get('kind')}")
        if not isinstance(seg.get("durationMs"), int) or seg["durationMs"] <= 0:
            raise PaperError(f"timeline segment {seg.get('id')} durationMs 非法")

    if root is not None:
        root = Path(root)
        for asset in paper.get("assets", []):
            if not (root / asset["path"]).is_file():
                raise PaperError(f"缺少素材文件：{asset['path']}")
    if full_demo:
        counts = paper_counts(paper)
        if counts["listening"]["parts"] != 4 or counts["listening"]["questions"] != 40:
            raise PaperError("完整演示题听力必须为 4 部分 40 题")
        if counts["reading"]["passages"] != 3 or counts["reading"]["questions"] != 40:
            raise PaperError("完整演示题阅读必须为 3 篇 40 题")
        if counts["writing"]["tasks"] != 2:
            raise PaperError("完整演示题写作必须为 2 项")


def public_paper(paper: dict[str, Any]) -> dict[str, Any]:
    out = json.loads(json.dumps(paper, ensure_ascii=False))
    for k in [key for key in out if str(key).startswith("_")]:
        out.pop(k, None)
    out.pop("keys", None)
    out.pop("review", None)
    out.pop("transcript", None)
    out["assets"] = [{"id": a["id"], "mime": a.get("mime", "")} for a in out.get("assets", [])]
    return out


def paper_summary(paper: dict[str, Any]) -> dict[str, Any]:
    comp = completeness(paper)
    return {
        "paperId": paper.get("paperId"),
        "title": paper.get("title"),
        "examType": paper.get("examType"),
        "version": paper.get("version"),
        "license": paper.get("license", {}),
        "counts": comp["counts"],
        "fullReady": comp["fullReady"],
        "hasAudio": comp["hasAudio"],
    }


def _resolve_data_dir(conn, data_dir: str | Path | None = None) -> Path | None:
    if data_dir is not None:
        return Path(data_dir)
    try:
        for row in conn.execute("PRAGMA database_list").fetchall():
            if row["name"] == "main" and row["file"]:
                db_path = Path(row["file"]).resolve()
                if db_path.parent.name == "db":
                    return db_path.parent.parent
    except Exception:
        pass
    return None


def _content_identity(paper: dict[str, Any]) -> tuple:
    """Keep saved answers and selections compatible with a disk text correction.

    Option labels and writing display strings may be corrected just like item
    prompts. Their containers, ordering, IDs, gap references and all non-display
    metadata remain part of the identity.
    """
    def display_structure(value):
        if isinstance(value, list):
            return [display_structure(child) for child in value]
        if isinstance(value, dict):
            return {
                key: "" if key in {"text", "instruction", "prompt", "title", "alt", "caption", "label"}
                and isinstance(child, str) else display_structure(child)
                for key, child in value.items()
            }
        return value

    def item_identity(item):
        result = {k: v for k, v in item.items() if k != "prompt"}
        if "options" in result:
            result["options"] = [
                {k: "" if k == "text" and isinstance(v, str) else v for k, v in option.items()}
                for option in result["options"]
            ]
        return result

    return (
        paper.get("listening"),
        display_structure(paper.get("writing")),
        [
            (p.get("id"), p.get("groupIds"), [b.get("id") for b in p.get("blocks", [])])
            for p in paper.get("reading", {}).get("passages", [])
        ],
        [
            (
                g.get("id"),
                [item_identity(item) for item in g.get("items", [])],
            )
            for g in paper.get("groups", [])
        ],
    )


def get_paper_version(conn, version_id: int, data_dir: str | Path | None = None):
    row = conn.execute(
        "SELECT pv.*, p.title AS paper_title FROM paper_versions pv "
        "JOIN papers p ON p.id = pv.paper_id WHERE pv.id=?",
        (version_id,),
    ).fetchone()
    if not row:
        return None, None
    paper = json.loads(row["manifest_json"])
    # Hot-merge disk review.json so curated explanations/evidence apply immediately
    # to both new and previously completed attempts without re-importing papers.
    root = _resolve_data_dir(conn, data_dir)
    asset_root = str(row["asset_root"] or "")
    if root and asset_root:
        try:
            review_path = (root / asset_root / "review.json").resolve()
            if root.resolve() in review_path.parents and review_path.is_file():
                # Apply curated question text without changing the database snapshot,
                # answer keys, item identities, or historical answer mappings.
                content_path = review_path.with_name("content.json")
                if content_path.is_file():
                    try:
                        content_override = _read_json(content_path)
                        if isinstance(content_override, dict) and set(content_override) == {
                            "listening", "reading", "writing", "groups"
                        }:
                            candidate = {**paper, **content_override}
                            if _content_identity(candidate) == _content_identity(paper):
                                validate_paper(candidate)
                                paper = candidate
                    except (PaperError, TypeError, KeyError, AttributeError):
                        # An incomplete edit must not hide the registered paper or
                        # prevent the independently curated review from loading.
                        pass
                keys_path = review_path.with_name("keys.json")
                if keys_path.is_file():
                    try:
                        keys_override = _read_json(keys_path)
                        if isinstance(keys_override, dict) and set(keys_override) == set(
                            (paper.get("keys") or {})
                        ):
                            candidate = {**paper, "keys": keys_override}
                            validate_paper(candidate)
                            paper = candidate
                    except (PaperError, TypeError, KeyError, AttributeError):
                        pass
                review_data = _read_json(review_path)
                if isinstance(review_data, dict):
                    items_override = review_data.get("items")
                    if isinstance(items_override, dict) and items_override:
                        paper["review"] = items_override
                    tr_override = review_data.get("transcript")
                    if isinstance(tr_override, list) and tr_override:
                        paper["transcript"] = tr_override
        except Exception:
            pass
    return row, paper


def register_paper(conn, paper: dict[str, Any], asset_root: str) -> int:
    with write_tx(conn):
        conn.execute(
            "INSERT INTO papers(id,title,exam_type,archived_at) VALUES(?,?,?,NULL) "
            "ON CONFLICT(id) DO NOTHING",
            (paper["paperId"], paper["title"], paper["examType"]),
        )
        existing = conn.execute(
            "SELECT id FROM paper_versions WHERE paper_id=? AND version=?",
            (paper["paperId"], paper["version"]),
        ).fetchone()
        if existing:
            raise PaperError("该 paperId + version 已存在，请修改 version 后另存新版本")
        cur = conn.execute(
            "INSERT INTO paper_versions(paper_id,version,manifest_json,asset_root,created_at) VALUES(?,?,?,?,?)",
            (paper["paperId"], paper["version"], dumps(paper), asset_root, iso()),
        )
        return int(cur.lastrowid)


def ensure_demo_paper(conn, data_dir: str | Path, source_dir: str | Path) -> int | None:
    source = Path(source_dir)
    if not (source / "manifest.json").is_file():
        return None
    paper = load_paper_dir(source)
    validate_paper(paper, root=source, full_demo=True)
    row = conn.execute(
        "SELECT id FROM paper_versions WHERE paper_id=? AND version=?",
        (paper["paperId"], paper["version"]),
    ).fetchone()
    if row:
        return int(row["id"])
    data_dir = Path(data_dir)
    dest = data_dir / "papers" / paper["paperId"] / str(paper["version"])
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, dest)
    return register_paper(conn, paper, dest.relative_to(data_dir).as_posix())


def _safe_extract(
    zf: zipfile.ZipFile,
    dest: Path,
    *,
    max_file_size: int = 100 * 1024 * 1024,
    max_total_size: int = 500 * 1024 * 1024,
) -> None:
    dest = dest.resolve()
    total = 0
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        rel = PurePosixPath(name)
        if rel.is_absolute() or ".." in rel.parts or (rel.parts and ":" in rel.parts[0]):
            raise PaperError(f"ZIP 内含非法路径：{name}")
        if info.file_size > max_file_size:
            raise PaperError(f"ZIP 内文件过大：{name}")
        total += info.file_size
        if total > max_total_size:
            raise PaperError("ZIP 解压后体积过大")
        target = (dest / name).resolve()
        if dest not in target.parents and target != dest:
            raise PaperError(f"ZIP 路径越界：{name}")
    zf.extractall(dest)


def _paper_root(staging: Path) -> Path:
    if (staging / "manifest.json").is_file():
        return staging
    children = [p for p in staging.iterdir() if p.is_dir()]
    if len(children) == 1 and (children[0] / "manifest.json").is_file():
        return children[0]
    for child in children:
        if (child / "manifest.json").is_file():
            return child
    raise PaperError("ZIP 中找不到 manifest.json")


def import_zip(conn, data_dir: str | Path, file_stream, original_name: str = "paper.zip") -> dict[str, Any]:
    data_dir = Path(data_dir)
    staging_root = data_dir / "staging"
    staging_root.mkdir(parents=True, exist_ok=True)
    staging = staging_root / f"import-{uuid.uuid4().hex}"
    staging.mkdir()
    try:
        try:
            with zipfile.ZipFile(file_stream) as zf:
                _safe_extract(zf, staging)
        except zipfile.BadZipFile:
            raise PaperError("上传文件不是合法 ZIP") from None
        root = _paper_root(staging)
        paper = load_paper_dir(root)
        validate_paper(paper, root=root)
        paper_id = _safe_path_segment(paper["paperId"], "paperId")
        version = _safe_path_segment(paper["version"], "version")
        papers_root = (data_dir / "papers").resolve()
        dest = (papers_root / paper_id / version).resolve()
        if papers_root not in dest.parents:
            raise PaperError("paperId 或 version 路径越界")
        if dest.exists():
            raise PaperError("该 paperId + version 已存在，请修改 version 后另存新版本")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(root), str(dest))
        try:
            version_id = register_paper(conn, paper, dest.relative_to(data_dir.resolve()).as_posix())
        except Exception:
            shutil.rmtree(dest, ignore_errors=True)
            raise
        return {"versionId": version_id, "summary": paper_summary(paper)}
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def resolve_asset(data_dir: str | Path, paper: dict[str, Any], asset_id: str) -> tuple[Path, str] | None:
    asset = next((a for a in paper.get("assets", []) if a.get("id") == asset_id), None)
    if not asset:
        return None
    data_dir = Path(data_dir).resolve()
    source = Path(asset["path"])
    # asset_root is stored on the version row; caller passes it in via paper["_asset_root"].
    root = Path(paper.get("_asset_root", ""))
    base = (data_dir / root).resolve() if not root.is_absolute() else root.resolve()
    path = (base / source).resolve()
    if base != path and base not in path.parents:
        return None
    if not path.is_file():
        return None
    return path, str(asset.get("mime") or "application/octet-stream")
