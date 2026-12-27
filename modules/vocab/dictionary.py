"""Online dictionary fetcher (Youdao Web JSON API + fallback) and Fig-2 structured card builder."""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from typing import Any

YOUDAO_API_URL = "https://dict.youdao.com/jsonapi_s?doctype=json&jsonversion=4&q={q}&le=en&t=1&client=web"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def _strip_tags(html: str) -> str:
    return re.sub(r"<[^>]+>", "", str(html or "")).strip()


def _parse_ai_definition(raw_content: str) -> dict[str, Any] | None:
    """Parse Youdao aiDefinition markdown-like content into structured overview + sections."""
    text = str(raw_content or "").strip()
    if not text:
        return None

    # Split by ### headings
    parts = re.split(r"(?m)^###\s+", text)
    overview = parts[0].strip()
    sections: list[dict[str, Any]] = []
    for part in parts[1:]:
        lines = part.splitlines()
        if not lines:
            continue
        title = lines[0].strip()
        body_lines = [ln.rstrip() for ln in lines[1:]]
        # Group paragraphs and bullet lists
        blocks: list[dict[str, Any]] = []
        bullets: list[str] = []
        para_buf: list[str] = []

        def flush_para() -> None:
            if para_buf:
                blocks.append({"type": "p", "html": " ".join(para_buf).strip()})
                para_buf.clear()

        def flush_bullets() -> None:
            if bullets:
                blocks.append({"type": "ul", "items": list(bullets)})
                bullets.clear()

        for ln in body_lines:
            stripped = ln.strip()
            if not stripped:
                flush_para()
                flush_bullets()
                continue
            if stripped.startswith(("- ", "• ", "* ")):
                flush_para()
                bullets.append(stripped[2:].strip())
            else:
                flush_bullets()
                para_buf.append(stripped)
        flush_para()
        flush_bullets()
        if title and blocks:
            sections.append({"title": title, "blocks": blocks})

    if not overview and not sections:
        return None
    return {"overview": overview, "sections": sections}


def _extract_concise(data: dict[str, Any]) -> tuple[str, str, list[dict[str, str]], list[str]]:
    ec = data.get("ec") or {}
    word_obj = ec.get("word") or {}
    if isinstance(word_obj, list):
        word_obj = word_obj[0] if word_obj else {}
    ukphone = str(word_obj.get("ukphone") or "").strip()
    usphone = str(word_obj.get("usphone") or "").strip()
    if not ukphone and not usphone:
        simple_words = (data.get("simple") or {}).get("word") or []
        if simple_words and isinstance(simple_words, list):
            sw = simple_words[0] or {}
            ukphone = str(sw.get("ukphone") or sw.get("phone") or "").strip()
            usphone = str(sw.get("usphone") or "").strip()

    trs_out: list[dict[str, str]] = []
    for tr in word_obj.get("trs") or []:
        if not isinstance(tr, dict):
            continue
        pos = str(tr.get("pos") or "").strip()
        tran = str(tr.get("tran") or "").strip()
        if not tran and isinstance(tr.get("tr"), list):
            # Alternate Youdao nested schema
            try:
                tran = str(tr["tr"][0]["l"]["i"][0]).strip()
            except (KeyError, IndexError, TypeError):
                tran = ""
        if tran:
            trs_out.append({"pos": pos, "tran": tran})

    exam_types = [str(x) for x in (ec.get("exam_type") or []) if x]
    return ukphone, usphone, trs_out, exam_types


def _extract_collins(data: dict[str, Any]) -> list[dict[str, Any]]:
    collins = data.get("collins") or {}
    out: list[dict[str, Any]] = []
    for ce in collins.get("collins_entries") or []:
        entries = (ce.get("entries") or {}).get("entry") or []
        for entry in entries:
            for te in entry.get("tran_entry") or []:
                pos_entry = te.get("pos_entry") or {}
                pos = str(pos_entry.get("pos") or "").strip()
                pos_tips = str(pos_entry.get("pos_tips") or "").strip()
                tran = str(te.get("tran") or "").strip()
                if not tran:
                    see_alsos = (te.get("seeAlsos") or {}).get("seeAlso") or []
                    see_words = [str(s.get("seeword")) for s in see_alsos if s.get("seeword")]
                    if see_words:
                        tran = f"参见 {', '.join(see_words)}"
                sents = []
                for ex in (te.get("exam_sents") or {}).get("sent") or []:
                    eng = str(ex.get("eng_sent") or "").strip()
                    chn = str(ex.get("chn_sent") or "").strip()
                    if eng:
                        sents.append({"en": eng, "zh": chn})
                if tran:
                    out.append({
                        "pos": pos,
                        "posTips": pos_tips,
                        "tran": tran,
                        "examples": sents[:2],
                    })
                if len(out) >= 6:
                    return out
    return out


def _extract_wordnet(data: dict[str, Any]) -> list[dict[str, Any]]:
    ee = (data.get("ee") or {}).get("word") or {}
    out: list[dict[str, Any]] = []
    for tr_group in ee.get("trs") or []:
        pos = str(tr_group.get("pos") or "").strip()
        defs = []
        for item in tr_group.get("tr") or []:
            tran = str(item.get("tran") or "").strip()
            if tran:
                defs.append(tran)
        if defs:
            out.append({"pos": pos, "defs": defs[:3]})
    return out[:4]


def _extract_examples(data: dict[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()

    # Prefer authoritative examples from expand_ec first
    for w in (data.get("expand_ec") or {}).get("word") or []:
        for tl in w.get("transList") or []:
            content = tl.get("content") or {}
            for s in content.get("sents") or []:
                en_html = str(s.get("sentOrig") or "").strip()
                zh = str(s.get("sentTrans") or "").strip()
                src = str(s.get("source") or "").strip()
                plain = _strip_tags(en_html).lower()
                if en_html and plain not in seen:
                    seen.add(plain)
                    out.append({"enHtml": en_html, "zh": zh, "source": src})
                if len(out) >= 4:
                    return out

    # Supplement with blng_sents_part
    for sp in (data.get("blng_sents_part") or {}).get("sentence-pair") or []:
        en_html = str(sp.get("sentence-eng") or sp.get("sentence") or "").strip()
        zh = str(sp.get("sentence-translation") or "").strip()
        src = str(sp.get("source") or "").strip()
        plain = _strip_tags(en_html).lower()
        if en_html and plain not in seen:
            seen.add(plain)
            out.append({"enHtml": en_html, "zh": zh, "source": src})
        if len(out) >= 4:
            return out
    return out


def _extract_phrases(data: dict[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for p in (data.get("phrs") or {}).get("phrs") or []:
        hw = str(p.get("headword") or "").strip()
        tr = str(p.get("translation") or "").strip()
        if hw and tr:
            out.append({"phrase": hw, "tran": tr})
        if len(out) >= 6:
            break
    return out


def _extract_rel_words(data: dict[str, Any]) -> dict[str, Any] | None:
    rw = data.get("rel_word") or {}
    stem = str(rw.get("stem") or "").strip()
    rels_out: list[dict[str, Any]] = []
    for item in rw.get("rels") or []:
        rel = item.get("rel") or {}
        pos = str(rel.get("pos") or "").strip()
        words = []
        for w in rel.get("words") or []:
            word = str(w.get("word") or "").strip()
            tran = str(w.get("tran") or "").strip()
            if word:
                words.append({"word": word, "tran": tran})
        if words:
            rels_out.append({"pos": pos, "words": words[:4]})
    if not stem and not rels_out:
        return None
    return {"stem": stem, "groups": rels_out[:5]}


def _extract_wfs(data: dict[str, Any]) -> list[dict[str, str]]:
    ec = data.get("ec") or {}
    word_obj = ec.get("word") or {}
    if isinstance(word_obj, list):
        word_obj = word_obj[0] if word_obj else {}
    out: list[dict[str, str]] = []
    for item in word_obj.get("wfs") or []:
        wf = item.get("wf") or {}
        name = str(wf.get("name") or "").strip()
        value = str(wf.get("value") or "").strip()
        if name and value:
            out.append({"name": name, "value": value})
    return out


def fetch_youdao_card(word: str, timeout: float = 8.0) -> dict[str, Any] | None:
    """Query Youdao Web JSON API and normalize into our compact Fig-2 card schema."""
    query = str(word or "").strip()
    if not query:
        return None
    url = YOUDAO_API_URL.format(q=urllib.parse.quote(query))
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None

    ukphone, usphone, concise, exam_types = _extract_concise(raw)
    ai_words = (raw.get("aiDefinition") or {}).get("words") or []
    ai_def = None
    if ai_words and isinstance(ai_words, list):
        ai_def = _parse_ai_definition(ai_words[0].get("content") or "")

    collins = _extract_collins(raw)
    wordnet = _extract_wordnet(raw)
    examples = _extract_examples(raw)
    phrases = _extract_phrases(raw)
    rel_words = _extract_rel_words(raw)
    wfs = _extract_wfs(raw)

    # Fallback: web_trans if concise is empty
    if not concise:
        wt = (raw.get("web_trans") or {}).get("web-translation") or []
        if wt and isinstance(wt, list):
            vals = [str(t.get("value") or "").strip() for t in (wt[0].get("trans") or []) if t.get("value")]
            if vals:
                concise = [{"pos": "", "tran": "；".join(vals[:4])}]

    if not concise and not ai_def and not collins and not wordnet:
        return None

    return {
        "word": query.lower(),
        "ukphone": ukphone,
        "usphone": usphone,
        "examTypes": exam_types,
        "aiDefinition": ai_def,
        "concise": concise,
        "collins": collins,
        "wordnet": wordnet,
        "examples": examples,
        "phrases": phrases,
        "relWords": rel_words,
        "wfs": wfs,
        "source": "youdao",
    }
