"""Convert the existing Aitingxie Speaking JSON corpus to app records."""
from __future__ import annotations

import hashlib
import html
import mimetypes
import re
import shutil
from pathlib import Path, PurePosixPath
from typing import Any


EXPECTED_COUNTS = {
    "topics": 92,
    "questions": 642,
    "parts": {1: 241, 2: 58, 3: 343},
    "withReference": 625,
    "withoutReference": 17,
}


class SourceDataError(ValueError):
    """Raised when the source corpus cannot be safely converted."""


def clean_html(value: Any) -> str:
    """Remove the source's HTML while preserving deliberate line breaks."""
    if value is None:
        return ""
    text = str(value)
    text = re.sub(r"<\s*br\s*/?\s*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</\s*(?:p|div|li)\s*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]*>", "", text)
    text = html.unescape(text).replace("\r", "")
    lines = [re.sub(r"[\t ]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def part_two_cues(prompt: str) -> list[str]:
    """Extract cue lines without removing any text from the stored prompt."""
    lines = prompt.splitlines()
    start = next(
        (i for i, line in enumerate(lines) if re.match(r"^(you should say|talk about)\s*:?(?:\s|$)", line, re.I)),
        None,
    )
    if start is None:
        return []
    return [
        re.sub(r"^[\s•*\-–—]+", "", line).strip()
        for line in lines[start + 1:]
        if line.strip()
    ]


def _asset_id(relative_path: str) -> str:
    stem = PurePosixPath(relative_path).stem
    if re.fullmatch(r"[0-9a-f]{32,64}", stem, re.I):
        return f"audio:{stem.lower()}"
    return f"audio:{hashlib.sha256(relative_path.encode('utf-8')).hexdigest()}"


def _mapped_asset_id(url: str | None, media_map: dict[str, str]) -> str | None:
    relative = media_map.get(url) if url else None
    if not relative:
        return None
    pure = PurePosixPath(relative.replace("\\", "/"))
    if pure.is_absolute() or ".." in pure.parts:
        raise SourceDataError(f"unsafe media path in source: {relative}")
    return _asset_id(pure.as_posix())


def _asset_for_url(
    url: str | None,
    media_map: dict[str, str],
    source_root: Path,
    assets: dict[str, dict[str, Any]],
    missing_mappings: list[str],
    missing_files: list[str],
) -> str | None:
    if not url:
        return None
    relative = media_map.get(url)
    if not relative:
        missing_mappings.append(url)
        return None
    pure = PurePosixPath(relative.replace("\\", "/"))
    if pure.is_absolute() or ".." in pure.parts:
        raise SourceDataError(f"unsafe media path in source: {relative}")
    local_path = source_root.joinpath(*pure.parts)
    asset_id = _asset_id(pure.as_posix())
    mime = mimetypes.guess_type(pure.name)[0] or "application/octet-stream"
    if asset_id not in assets:
        assets[asset_id] = {
            "id": asset_id,
            "relative_path": pure.as_posix(),
            "mime": mime,
            "source_url": url,
            "kind": "audio",
            "source_path": str(local_path),
            "bytes": local_path.stat().st_size if local_path.is_file() else 0,
        }
    if not local_path.is_file():
        missing_files.append(pure.as_posix())
    return asset_id


def _alignment(value: dict[str, Any] | None) -> Any:
    if not value:
        return None
    return value.get("word_alignments") or value.get("wordAlignments")


def convert_records(records: Any, source_root: str | Path) -> dict[str, Any]:
    """Return normalized topics/questions/assets and source-validation stats."""
    if not isinstance(records, list):
        raise SourceDataError("speaking.json root must be an array of records")
    root = Path(source_root)
    topics: dict[str, dict[str, Any]] = {}
    questions: list[dict[str, Any]] = []
    extension_by_id: dict[str, dict[str, Any]] = {}
    extension_topic_by_id: dict[str, dict[str, Any]] = {}
    media_by_url: dict[str, str] = {}
    seen_question_ids: set[str] = set()
    errors: list[str] = []

    for record in records:
        if not isinstance(record, dict):
            errors.append("non-object record")
            continue
        exam_id = record.get("exam_id")
        exam_name = str(record.get("exam_name") or "").strip()
        if exam_id is None or not exam_name:
            errors.append(f"record missing exam_id or exam_name: {exam_id!r}")
            continue
        topic_id = f"aitingxie:{exam_id}"
        topic_metadata: dict[str, Any] = {
            "examType": record.get("exam_type"),
            "module": record.get("module"),
            "sourceUrl": record.get("source_url"),
        }
        topics[topic_id] = {
            "id": topic_id,
            "title": exam_name,
            "source": "aitingxie",
            "source_id": str(exam_id),
            "metadata": topic_metadata,
        }
        local_media: dict[str, str] = {}
        for ext_topic in record.get("speaking_topics") or []:
            if not isinstance(ext_topic, dict):
                continue
            for media in ext_topic.get("media") or []:
                if not isinstance(media, dict):
                    continue
                url, relative = media.get("source_url"), media.get("path")
                if not url or not relative:
                    continue
                url, relative = str(url), str(relative)
                prior = media_by_url.get(url)
                if prior and prior != relative:
                    errors.append(f"media URL maps to multiple paths: {url}")
                media_by_url[url] = relative
                local_media[url] = relative
            for ext_question in ext_topic.get("questions") or []:
                if not isinstance(ext_question, dict) or ext_question.get("topic_issues_id") is None:
                    continue
                key = str(ext_question["topic_issues_id"])
                if key in extension_by_id:
                    errors.append(f"duplicate extension question ID: {key}")
                else:
                    extension_by_id[key] = ext_question
                    extension_topic_by_id[key] = ext_topic

        for source_question in record.get("questions") or []:
            if not isinstance(source_question, dict):
                errors.append(f"non-object question in topic {exam_id}")
                continue
            try:
                part = int(source_question.get("part"))
            except (TypeError, ValueError):
                errors.append(f"invalid Part for question {source_question.get('question_id')}")
                continue
            if part not in (1, 2, 3):
                errors.append(f"unsupported Part {part} for question {source_question.get('question_id')}")
                continue
            source_question_id = source_question.get("source_question_id")
            if source_question_id is None:
                errors.append(f"question missing source_question_id: {source_question.get('question_id')}")
                continue
            source_question_id = str(source_question_id)
            if source_question_id in seen_question_ids:
                errors.append(f"duplicate standard question ID: {source_question_id}")
            seen_question_ids.add(source_question_id)
            ext_question = extension_by_id.get(source_question_id)
            ext_topic = extension_topic_by_id.get(source_question_id)
            if ext_question and ext_topic is not None:
                ext_media = {
                    str(media.get("source_url")): str(media.get("path"))
                    for media in (ext_topic.get("media") or [])
                    if isinstance(media, dict) and media.get("source_url") and media.get("path")
                }
                local_media.update(ext_media)
            prompt = clean_html(source_question.get("question_stem"))
            if not prompt:
                errors.append(f"question has empty prompt: {source_question.get('question_id')}")
                continue

            answer_ideas = (ext_question or {}).get("answer_ideas") or {}
            idea_rows = answer_ideas.get("ideas") or []
            prompt_asset_id = None
            reference: dict[str, Any] = {"available": bool(idea_rows)}
            if idea_rows:
                prompt_asset_id = _mapped_asset_id(answer_ideas.get("question_audio_url"), local_media)
                reference["sourceLabel"] = "来源参考示例"
                reference["questionAudioAssetId"] = prompt_asset_id
                reference["ideas"] = []
                for idea in idea_rows:
                    points = [
                        {
                            "en": point.get("en", ""),
                            "zh": point.get("zh", ""),
                            "wordAlignments": point.get("word_alignments"),
                        }
                        for point in idea.get("points") or []
                        if isinstance(point, dict)
                    ]
                    bands: dict[str, Any] = {}
                    for source_key, target_key in (("band_6_0", "band6"), ("band_7_0", "band7")):
                        band = idea.get(source_key) or {}
                        bands[target_key] = {
                            "en": band.get("en", ""),
                            "zh": band.get("zh", ""),
                            "wordAlignments": _alignment(band),
                            "audioAssetId": _mapped_asset_id(band.get("audio_url"), local_media),
                        }
                    reference["ideas"].append({
                        "titleEn": idea.get("title_en", ""),
                        "titleZh": idea.get("title_zh", ""),
                        "points": points,
                        **bands,
                    })
            else:
                reference["sourceLabel"] = "暂无来源参考"

            questions.append({
                "id": str(source_question.get("question_id") or f"aitingxie:speaking:{source_question_id}"),
                "topic_id": topic_id,
                "source_question_id": source_question_id,
                "part": part,
                "prompt": prompt,
                "cue": part_two_cues(prompt) if part == 2 else [],
                "reference": reference,
                "prompt_asset_id": prompt_asset_id,
                "source_url": source_question.get("source_url"),
                "source_date": None,
                "extension_question_id": str((ext_question or {}).get("topic_issues_id") or ""),
                "extension_topic_title": (ext_topic or {}).get("title"),
            })

    # Validate media and build its deduplicated inventory without copying it.
    missing_mappings: list[str] = []
    missing_files: list[str] = []
    assets: dict[str, dict[str, Any]] = {}
    for question in questions:
        ext = extension_by_id.get(question["source_question_id"])
        if not ext:
            continue
        ext_topic = extension_topic_by_id[question["source_question_id"]]
        local_media = {
            str(media.get("source_url")): str(media.get("path"))
            for media in (ext_topic.get("media") or [])
            if isinstance(media, dict) and media.get("source_url") and media.get("path")
        }
        answer_ideas = ext.get("answer_ideas") or {}
        audio_urls = [answer_ideas.get("question_audio_url")]
        for idea in answer_ideas.get("ideas") or []:
            audio_urls.extend((
                (idea.get("band_6_0") or {}).get("audio_url"),
                (idea.get("band_7_0") or {}).get("audio_url"),
            ))
        for url in audio_urls:
            _asset_for_url(url, local_media, root, assets, missing_mappings, missing_files)

    if errors:
        raise SourceDataError("; ".join(errors[:20]))

    parts = {part: sum(1 for q in questions if q["part"] == part) for part in (1, 2, 3)}
    with_reference = sum(1 for q in questions if q["reference"].get("available"))
    source_question_ids = {question["source_question_id"] for question in questions}
    matched_extension_questions = sum(
        1 for question in questions if question["source_question_id"] in extension_by_id
    )
    p3_by_topic: dict[str, list[dict[str, Any]]] = {}
    for question in questions:
        if question["part"] == 3:
            p3_by_topic.setdefault(question["topic_id"], []).append(question)
    p2_samples = []
    for question in questions:
        if question["part"] != 2 or not p3_by_topic.get(question["topic_id"]):
            continue
        p2_samples.append({
            "topic": topics[question["topic_id"]]["title"],
            "p2": question["prompt"],
            "cue": question["cue"],
            "p3": [item["prompt"] for item in p3_by_topic[question["topic_id"]][:3]],
        })
        if len(p2_samples) == 2:
            break

    return {
        "topics": list(topics.values()),
        "questions": questions,
        "assets": list(assets.values()),
        "stats": {
            "topics": len(topics),
            "questions": len(questions),
            "matchedExtensionQuestions": matched_extension_questions,
            "standardQuestionsWithoutExtension": len(questions) - matched_extension_questions,
            "extensionQuestionsWithoutStandard": len(set(extension_by_id) - source_question_ids),
            "parts": parts,
            "withReference": with_reference,
            "withoutReference": len(questions) - with_reference,
            "promptAudioQuestions": sum(1 for q in questions if q["prompt_asset_id"]),
            "audioAssets": len(assets),
            "missingAudioMappings": len(set(missing_mappings)),
            "missingAudioFiles": len(set(missing_files)),
            "audioBytes": sum(item["bytes"] for item in assets.values()),
            "p2Samples": p2_samples,
        },
        "mediaByUrl": media_by_url,
    }


def load_and_convert(source_path: str | Path) -> dict[str, Any]:
    """Read the source array and convert it using its corpus root for media."""
    import json

    path = Path(source_path)
    try:
        records = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise SourceDataError(f"cannot read source file {path}: {exc}") from None
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise SourceDataError(f"source file is not valid JSON: {exc}") from None
    # speaking.json lives in parsed/, while media/ is at the corpus root.
    source_root = path.parent.parent
    return convert_records(records, source_root)


def import_to_data_dir(
    data_dir: str | Path,
    converted: dict[str, Any],
    *,
    progress=None,
) -> dict[str, int]:
    """Copy referenced audio locally, then idempotently import the corpus."""
    import db
    from .repository import import_corpus

    root = Path(data_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    source_assets = converted["assets"]
    required_bytes = 0
    planned: list[tuple[dict[str, Any], Path, str]] = []
    for asset in source_assets:
        source_path = Path(asset["source_path"])
        if not source_path.is_file():
            raise SourceDataError(f"mapped source audio file is missing: {source_path}")
        filename = f"{asset['id'].removeprefix('audio:')}{source_path.suffix.lower()}"
        relative = f"speaking/assets/{filename}"
        destination = (root / relative).resolve()
        try:
            destination.relative_to(root)
        except ValueError:
            raise SourceDataError(f"audio destination is outside the data directory: {relative}") from None
        if not destination.is_file() or destination.stat().st_size != source_path.stat().st_size:
            required_bytes += source_path.stat().st_size
        planned.append((asset, destination, relative))

    if required_bytes:
        free_bytes = shutil.disk_usage(root).free
        if free_bytes < required_bytes + 64 * 1024 * 1024:
            raise SourceDataError(
                f"insufficient free disk space: need about {required_bytes + 64 * 1024 * 1024} bytes, "
                f"have {free_bytes}"
            )

    imported_assets: list[dict[str, Any]] = []
    copied = 0
    total = len(planned)
    for index, (asset, destination, relative) in enumerate(planned, start=1):
        destination.parent.mkdir(parents=True, exist_ok=True)
        source_path = Path(asset["source_path"])
        if not destination.is_file() or destination.stat().st_size != source_path.stat().st_size:
            shutil.copy2(source_path, destination)
            if destination.stat().st_size != source_path.stat().st_size:
                raise SourceDataError(f"copied audio size does not match source: {relative}")
            copied += 1
        imported_assets.append({
            "id": asset["id"],
            "relative_path": relative,
            "mime": asset["mime"],
            "source_url": asset.get("source_url"),
            "kind": asset["kind"],
        })
        if progress and (index % 250 == 0 or index == total):
            progress(index, total, copied)

    db_path = root / "db" / "app.sqlite3"
    db.init_db(db_path)
    conn = db.connect(db_path)
    try:
        result = import_corpus(
            conn,
            converted["topics"],
            converted["questions"],
            imported_assets,
        )
    finally:
        conn.close()
    result["copiedAssets"] = copied
    result["reusedAssets"] = total - copied
    result["audioBytes"] = sum(Path(asset["source_path"]).stat().st_size for asset, _, _ in planned)
    return result


def expected_count_differences(stats: dict[str, Any]) -> list[str]:
    differences = []
    for key in ("topics", "questions", "withReference", "withoutReference"):
        if stats[key] != EXPECTED_COUNTS[key]:
            differences.append(f"{key}: expected {EXPECTED_COUNTS[key]}, got {stats[key]}")
    for part, expected in EXPECTED_COUNTS["parts"].items():
        actual = stats["parts"].get(part)
        if actual != expected:
            differences.append(f"Part {part}: expected {expected}, got {actual}")
    if stats["matchedExtensionQuestions"] != stats["questions"]:
        differences.append(
            f"standard questions matched to extensions: {stats['matchedExtensionQuestions']}/{stats['questions']}"
        )
    if stats["extensionQuestionsWithoutStandard"]:
        differences.append(
            f"extension questions without standard questions: {stats['extensionQuestionsWithoutStandard']}"
        )
    if stats["missingAudioMappings"]:
        differences.append(f"missing audio mappings: {stats['missingAudioMappings']}")
    if stats["missingAudioFiles"]:
        differences.append(f"missing mapped audio files: {stats['missingAudioFiles']}")
    return differences
