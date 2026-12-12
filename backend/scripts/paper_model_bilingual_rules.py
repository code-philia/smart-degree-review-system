"""Paper Model backed bilingual abstract and keyword semantic checks."""
from __future__ import annotations
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paper_compiler.frontend import build_paper
from paper_compiler.local_checks import (
    BARE_KEYWORD_SEPARATOR, KEYWORD_LABEL_COLONS, keyword_row_fragments, keyword_row_text, split_keyword_values,
)
from paper_compiler.structure import english_chapter_prefix

_CJK = re.compile(r"[\u3400-\u9fff]")
_KEYWORD_LABEL = r"关键词|关键字|key\s*words?|index\s+terms"
_COMPACT_ZH_KEYWORD_LIST = r"(?<=[词字])(?=[^,，;；、.!?。！？]{1,28}(?:[，,;；、][^,，;；、.!?。！？]{1,40}){2,9}$)"
_KEYWORDS = re.compile(
    rf"^[ \t]*({_KEYWORD_LABEL})(?:[ \t]*[{KEYWORD_LABEL_COLONS}][ \t]*|{BARE_KEYWORD_SEPARATOR}|{_COMPACT_ZH_KEYWORD_LIST})(.*)$",
    re.I,
)
_BARE_KEYWORD_LABEL = re.compile(rf"(?:{_KEYWORD_LABEL})", re.I)
_KEYWORD_LABEL_FRAGMENT = re.compile(rf"(?:{_KEYWORD_LABEL}|key|index)", re.I)
_SEPARATOR = re.compile(r"\s*[,，;；、]\s*")


def _keyword_match_values(values: list[str]) -> list[str]:
    """Return values unchanged when no line-boundary metadata is available."""
    return [str(value) for value in values]


def _join_wrapped_keyword_lines(parts: list[str], *, remove_wrap_hyphen: bool = False) -> str:
    """Join PDF keyword lines, optionally normalizing only wrap hyphens."""
    if not parts:
        return ""
    combined = parts[0].strip()
    for part in parts[1:]:
        next_part = part.strip()
        if not next_part:
            continue
        if re.search(r"[A-Za-z]-$", combined) and re.match(r"^[A-Za-z]", next_part):
            combined = (combined[:-1] if remove_wrap_hyphen else combined) + next_part
        elif _CJK.search(combined[-1:]) and _CJK.match(next_part):
            combined += next_part
        else:
            combined += " " + next_part
    return combined


def load_paper_model(pdf_path: Path) -> dict[str, Any]:
    return build_paper(pdf_path, include_citations=False)


def _node_text(node: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> str:
    parts = []
    for child_id in node.get("children", []):
        child = by_id.get(child_id)
        if not child: continue
        if child.get("kind") != "Heading" and child.get("text"): parts.append(str(child["text"]))
        parts.append(_node_text(child, by_id))
    return "\n".join(part for part in parts if part).strip()

def _line_rows(ir):
    return [str(line.get("text", "")).strip() for page in ir.get("layout", {}).get("pages", []) for line in page.get("lines", []) if str(line.get("text", "")).strip()]


def _joined_keyword_row(parts):
    anchor = parts[0]
    if len(parts) == 1:
        return anchor
    return {**anchor, "text": keyword_row_text(parts),
            "bbox": [anchor['bbox'][0], min(part['bbox'][1] for part in parts),
                     parts[-1]['bbox'][2], max(part['bbox'][3] for part in parts)]}


def _keyword_layout_lines(lines):
    """Rejoin source fragments on a labeled keyword row in physical reading order."""
    replacements, consumed = {}, set()
    indices = {id(line): index for index, line in enumerate(lines)}
    for line in lines:
        text = str(line.get("text", "")).strip()
        if not line.get("bbox") or not (_KEYWORDS.match(text) or _KEYWORD_LABEL_FRAGMENT.fullmatch(text)):
            continue
        parts = keyword_row_fragments(line, lines, _KEYWORDS.match)
        if len(parts) < 2:
            continue
        # Justified PDF text can expose "Key", "words:" and the terms as
        # separate fragments. Accept the row only after the label is complete.
        row = _joined_keyword_row(parts)
        if not _KEYWORDS.match(row["text"].strip()):
            continue
        joined = [indices[id(part)] for part in parts]
        replacements[min(joined)] = row
        consumed.update(joined)
    rows = [replacements[i] if i in replacements else line
            for i, line in enumerate(lines) if i in replacements or i not in consumed]
    labelled_rows = [(match.group(1).casefold(), row["bbox"]) for row in rows if row.get("bbox")
                     and (match := _KEYWORDS.match(row["text"].strip()))]
    return [row for row in rows if not (row.get("bbox") and _BARE_KEYWORD_LABEL.fullmatch(row["text"].strip())
            and any(row["text"].strip().casefold() == label and abs(row["bbox"][0] - box[0]) <= 3
                    and abs(row["bbox"][1] - box[1]) <= 3 for label, box in labelled_rows))]


def _overlapping_keyword_fragment(previous_bbox, current_bbox, previous_text, current_text):
    """Ignore a stray text layer overlapping a wrapped keyword line.

    Some PDFs contain a short duplicated/overlaid text span between ``Re-`` and
    the next physical line. It must not become part of the keyword value.
    Restrict this heuristic to an ASCII token, a preceding hyphen, and clear
    vertical overlap with the preceding line so normal hyphenated keywords are
    preserved.
    """
    if not (previous_bbox and current_bbox and previous_text.rstrip().endswith("-")):
        return False
    if not re.fullmatch(r"[A-Za-z]{2,16}", current_text.strip()):
        return False
    px1, py1, px2, py2 = map(float, previous_bbox)
    cx1, cy1, cx2, cy2 = map(float, current_bbox)
    overlap = min(py2, cy2) - max(py1, cy1)
    height = min(py2 - py1, cy2 - cy1)
    return overlap >= max(1.0, height * 0.5) and cx2 <= px1 + 12


def extract_bilingual_facts(ir, *, keyword_boxes=False):
    nodes = ir.get("nodes", [])
    by_id = {node.get("id"): node for node in nodes if node.get("id")}
    # Native layout is authoritative: paragraph nodes can contain only the first
    # keyword row, or can still belong to a front-matter section after its end.
    pages = ir.get("layout", {}).get("pages", [])
    page_lines = {page.get("page_index"): _keyword_layout_lines(page.get("lines", [])) for page in pages}
    flat = [(page, line) for page in pages for line in page_lines[page.get("page_index")]
            if str(line.get("text", "")).strip()]

    def compact(text):
        return re.sub(r"\s+", "", text).casefold()

    def text_at(index):
        return str(flat[index][1].get("text", "")).strip()

    def locator(text):
        return bool(re.fullmatch(r"(?:[-—–]\s*)?(?:第\s*)?[ivxlcdm\d]+(?:\s*页)?(?:\s*[-—–])?",
                                 text.strip(), re.I))

    def metadata(text):
        return bool(re.match(r"^(?:中图分类号|分类号|CLC\s*code|UDC)\s*[:：]", text, re.I))

    def section_boundary(text, index=None, previous_body=None):
        value = compact(text)
        numbered = False
        if index and previous_body is not None and re.fullmatch(r"\d+(?:\.\d+)*\s+\S.{0,65}", text):
            box = flat[index][1].get("bbox")
            previous_box = flat[previous_body][1].get("bbox")
            numbered = bool(box and previous_box and box[3] - box[1] >
                            (previous_box[3] - previous_box[1]) * 1.2)
        return (value in {"目录", "目次", "contents", "tableofcontents", "摘要", "中文摘要", "英文摘要", "abstract"}
                or value in {'introduction','绪论','引言','references','bibliography','参考文献','acknowledgements','致谢'}
                or metadata(text) or numbered
                or bool(english_chapter_prefix(text) or re.match(r"^第[一二三四五六七八九十百\d]+章", text)))

    def location(index):
        page, _line = flat[index]
        return {"page_number": int(page.get("page_index", 0)) + 1,
                "text_excerpt": text_at(index)[:500]}

    ignored_ids = {source.get("line_id") for node in nodes
                   if node.get("attrs", {}).get("role") in {"running_header", "running_footer", "page_number"}
                   for source in node.get("provenance", [])}
    top_rows = {}
    top_sizes = {}
    for page, line in flat:
        box = line.get("bbox")
        if box and box[1] < float(page.get("height") or 840) * .13:
            value = compact(str(line.get("text", "")))
            top_rows.setdefault(value, set()).add(page.get("page_index"))
            top_sizes.setdefault(value, []).append(float(line.get("font_size") or box[3] - box[1]))

    def noise(index):
        page, line = flat[index]
        if line.get("id") in ignored_ids or locator(text_at(index)):
            return True
        box = line.get("bbox")
        return bool(box and box[1] < float(page.get("height") or 840) * .13
                    and len(top_rows.get(compact(text_at(index)), set())) > 1)

    def line_size(line):
        box = line.get("bbox")
        return float(line.get("font_size") or (box[3] - box[1] if box else 0))

    def corroborated_running_row(index):
        page, line = flat[index]
        if line.get('id') in ignored_ids:
            return True
        box = line.get('bbox')
        if not box or not noise(index):
            return False
        return any(other.get('bbox') and compact(str(other.get('text', ''))) == compact(text_at(index))
                   and 0 < page.get('page_index', 0) - earlier.get('page_index', 0) <= 3
                   and (abs(other['bbox'][0] - box[0]) <= 4
                        or abs(other['bbox'][0] - (float(page.get('width') or 600) - box[2])) <= 4)
                   and abs(other['bbox'][1] - box[1]) <= 4
                   and abs(line_size(other) - line_size(line)) <= 1
                   for earlier, other in flat[:index])

    def keyword_continuation_header(index, keyword_index):
        """Corroborate a small repeated header against the keyword source page.

        An equally sized new abstract title is a boundary, even when repeated
        near the top of two pages. Require both a matching small header in the
        same position and a larger independent title on the original page.
        """
        _page, line = flat[index]
        box = line.get("bbox")
        if not box:
            return False
        size = line_size(line)
        original_page = flat[keyword_index][0].get("page_index")
        earlier = [other for page, other in flat[:keyword_index]
                   if 0 <= original_page - page.get("page_index", original_page) <= 3
                   and compact(str(other.get("text", ""))) == compact(text_at(index))]
        return (any(line_size(other) > size * 1.15 for other in earlier)
                and any(other.get("bbox")
                        and (abs(other['bbox'][0] - box[0]) <= 3
                             or abs(other['bbox'][0] - (float(flat[index][0].get('width') or 600) - box[2])) <= 3)
                        and abs(other["bbox"][1] - box[1]) <= 3
                        and abs(line_size(other) - size) <= 1 for other in earlier))

    def opens_abstract_title(index, previous_line, pending_separator):
        # Confirm a centered title against its abstract heading on the same page.
        page, row = flat[index]
        box = row.get("bbox")
        width = float(page.get("width") or 600)
        if not box or abs((box[0] + box[2] - width) / 2) > width * .05:
            return False
        title = text_at(index)
        prominent = line_size(row) > line_size(previous_line) * 1.05
        if not (prominent or (not pending_separator and title.isupper())):
            return False
        for later in range(index + 1, min(index + 9, len(flat))):
            later_page, _ = flat[later]
            if later_page is not page or _KEYWORDS.match(text_at(later)):
                break
            if compact(text_at(later)) in {"abstract", "摘要", "中文摘要", "英文摘要"} and not noise(later):
                return True
        return False

    keywords = []
    bare_keywords = {}
    keyword_locations = {}
    for index, (page, line) in enumerate(flat):
        match = _KEYWORDS.match(text_at(index))
        bare = False
        if not match and _BARE_KEYWORD_LABEL.fullmatch(text_at(index)) and index + 1 < len(flat):
            following_page, following_line = flat[index + 1]
            if page is following_page and line.get("bbox") and following_line.get("bbox") and not noise(index + 1):
                # Reuse the inline list requirement, then let the native row loop
                # collect the terms so wrapped lines retain the usual boundaries.
                match = _KEYWORDS.match(f"{text_at(index)} {text_at(index + 1)}")
                bare = bool(match)
        if not match:
            continue
        parts = ["" if bare else match.group(2)]
        previous = line
        previous_page = page.get("page_index")
        joined_fragments = set()
        for following_index in range(index + 1, len(flat)):
            following_page, following_line = flat[following_index]
            if id(following_line) in joined_fragments:
                continue
            following = str(following_line.get("text", "")).strip()
            wrapped = bool(re.search(r"[A-Za-z]-$", parts[-1].rstrip()))
            next_page = following_page.get("page_index")
            crossing_page = next_page != previous_page
            if crossing_page:
                if not (previous_page == page.get('page_index') and next_page == previous_page + 1):
                    break
                source_box = previous.get('bbox')
                if not wrapped and (not source_box or source_box[3] < float(page.get('height') or 840) * .6):
                    break
            # A split word may continue on the adjacent page. Ignore only
            # corroborated small headers/footers, never a new full-size title.
            near_page_end = bool(previous.get('bbox') and previous['bbox'][3] >= float(page.get('height') or 840) * .6)
            if (wrapped or crossing_page or near_page_end) and noise(following_index):
                boundary = section_boundary(following) or compact(following) in {"摘", "要", "中文摘要", "英文摘要"}
                furniture = (keyword_continuation_header(following_index, index) if boundary
                             else line_size(following_line) <= line_size(previous) * 1.15)
                if locator(following) or following_line.get("id") in ignored_ids or furniture:
                    continue
            if _overlapping_keyword_fragment(previous.get("bbox"), following_line.get("bbox"),
                                             str(previous.get("text", "")), following) and not crossing_page:
                continue
            if locator(following) or _KEYWORDS.match(following) or section_boundary(following, following_index, index):
                break
            row_parts = [following_line]
            if following_line.get('bbox'):
                row_parts = keyword_row_fragments(following_line, page_lines[next_page],
                                                   lambda value: _KEYWORDS.match(value) or section_boundary(value))
                following_line = _joined_keyword_row(row_parts)
                following = following_line['text'].strip()
            if crossing_page:
                if wrapped and not re.match(r'^[a-z]', following):
                    break
                if not wrapped:
                    box = following_line.get('bbox')
                    pending_separator = bool(re.search(r'[,，;；、]\s*$', parts[-1]))
                    list_tail = bool(_SEPARATOR.search(following))
                    if (not box or line_size(following_line) > line_size(previous) * 1.2
                            or box[1] > float(following_page.get('height') or 840) * .4
                            or opens_abstract_title(following_index, previous, pending_separator)
                            or not (pending_separator or list_tail)
                            or len(following) > 250 or re.search(r'[。！？.!?:：]', following)):
                        break
            previous_box, box = previous.get("bbox"), following_line.get("bbox")
            if previous_box and box and not crossing_page:
                line_height = max(previous_box[3] - previous_box[1], box[3] - box[1], 1)
                # A continuation is the next physical text row, not arbitrary
                # subsequent text elsewhere on the page.
                gap = box[1] - previous_box[3]
                if gap < -line_height * .5 or gap > line_height * 1.5:
                    break
            parts.append(following)
            joined_fragments.update(id(fragment) for fragment in row_parts[1:])
            previous = following_line
            previous_page = next_page
        combined = _join_wrapped_keyword_lines(parts)
        match_combined = _join_wrapped_keyword_lines(parts, remove_wrap_hyphen=True)
        label = match.group(1)
        english = not _CJK.search(label)
        values = split_keyword_values(combined, english=english)
        if not values:
            continue
        item = {"label": label, "values": values,
                "match_values": split_keyword_values(match_combined, english=english),
                "text": combined}
        if bare:
            bare_keywords[index] = item
        else:
            keywords.append(item)
        keyword_locations[id(item)] = {
            **location(index),
            **({'bbox': line.get('bbox'), 'line_id': line.get('id')} if keyword_boxes else {}),
        }

    if not flat:
        for node in nodes:
            for part in str(node.get("text") or "").splitlines():
                match = _KEYWORDS.match(part)
                if match:
                    values = split_keyword_values(match.group(2), english=not _CJK.search(match.group(1)))
                    if values:
                        keywords.append({"label": match.group(1), "values": values,
                                         "match_values": _keyword_match_values(values), "text": part})

    def heading_end(index, label):
        value = compact(text_at(index))
        end = index
        aliases = {'摘要', '中文摘要'} if label == '摘要' else {'abstract', '英文摘要'}
        if value not in aliases:
            if not (label == "摘要" and value == "摘" and index + 1 < len(flat)
                    and compact(text_at(index + 1)) == "要"
                    and flat[index + 1][0].get("page_index") == flat[index][0].get("page_index")):
                return None
            first_box, next_box = flat[index][1].get("bbox"), flat[index + 1][1].get("bbox")
            if first_box and next_box and abs(first_box[1] - next_box[1]) > max(first_box[3] - first_box[1], 1) * .5:
                return None
            end += 1
        # TOC labels may be exposed as exact titles with a separate page
        # locator on the same baseline. They are not content headings.
        box = flat[end][1].get("bbox")
        if box:
            for other_page, other in flat[end + 1:end + 4]:
                other_box = other.get("bbox")
                if other_page.get("page_index") != flat[index][0].get("page_index"):
                    break
                if (other_box and abs(other_box[1] - box[1]) <= max(box[3] - box[1], 1) * .5
                        and locator(str(other.get("text", "")))):
                    return None
        return end

    def section(label):
        candidates = []
        for start in range(len(flat)):
            source_label = label
            end = heading_end(start, source_label)
            if end is None:
                source_label = "摘要" if label == "abstract" else "abstract"
                end = heading_end(start, source_label)
            if end is None:
                continue
            if noise(start):
                line = flat[start][1]
                box = line.get("bbox")
                size = float(line.get("font_size") or (box[3] - box[1] if box else 0))
                # A real title can share its text and top-margin position with
                # smaller continuation headers. Retain its source typography.
                next_body = next((flat[index][1] for index in range(end + 1, min(end + 7, len(flat)))
                                  if flat[index][0].get("page_index") == flat[start][0].get("page_index")
                                  and not noise(index)), None)
                prominent = next_body is not None and size > line_size(next_body) * 1.2
                if size <= min(top_sizes.get(compact(text_at(start)), [size])) and not prominent:
                    continue
            body = []
            first_body = None
            previous_body = None
            matched_keywords = False
            bare_ending = None
            cursor = end + 1
            while cursor < len(flat):
                text = text_at(cursor)
                keyword = _KEYWORDS.match(text)
                bare_keyword = bare_keywords.get(cursor)
                if keyword or bare_keyword:
                    keyword_label = keyword.group(1) if keyword else bare_keyword["label"]
                    matched_keywords = bool(_CJK.search(keyword_label)) == (label == "摘要")
                    if matched_keywords:
                        bare_ending = bare_keyword
                    break
                repeated_heading = heading_end(cursor, source_label)
                if repeated_heading is not None:
                    page, line = flat[cursor]
                    box = line.get("bbox")
                    small_top_heading = (box and box[1] < float(page.get("height") or 840) * .13
                                         and line_size(line) < line_size(flat[start][1]) * .98)
                    if line.get("id") in ignored_ids or small_top_heading:
                        cursor = repeated_heading + 1
                        continue
                    break
                if section_boundary(text, cursor, previous_body):
                    page, current_line = flat[cursor]
                    box = current_line.get('bbox')
                    shared_page_header = (
                        page is not flat[start][0] and box
                        and compact(text) in {'摘要', '中文摘要', '英文摘要', 'abstract'}
                        and box[1] < float(page.get('height') or 840) * .12
                        and abs((box[0] + box[2]) / 2 - float(page.get('width') or 595) / 2)
                            > float(page.get('width') or 595) * .2
                        and any(other_page is page and compact(str(other.get('text', ''))) == compact(text)
                                and line_size(other) >= line_size(current_line) * 1.25
                                for other_page, other in flat[cursor + 1:cursor + 14])
                    )
                    if corroborated_running_row(cursor) or shared_page_header:
                        cursor += 1
                        continue
                    break
                if not noise(cursor):
                    body.append(text)
                    first_body = first_body or location(cursor)
                    previous_body = cursor
                cursor += 1
            if body:
                text = "\n".join(body)
                if source_label != label:
                    han = len(_CJK.findall(text))
                    words = len(re.findall(r"\b[A-Za-z]{2,}\b", text))
                    language_matches = (words >= 6 and words > han * 2) if label == "abstract" else (han >= 8 and han > words * 2)
                    if not matched_keywords or not language_matches:
                        continue
                candidates.append((matched_keywords, text, first_body, bare_ending))
        if label == "abstract" and not any(item[0] for item in candidates):
            # The source structure check provides the prose and keyword
            # boundaries for an image-backed English abstract.
            evidence = (ir.get("metadata", {}).get("document_admission", {}).get("structure", {})
                        .get("abstract_sections", {}).get("英文摘要", {}))
            if evidence.get("image_heading_bbox"):
                start = evidence["page_number"] - 1, evidence["first_prose_bbox"][1]
                end = evidence["keyword_page_number"] - 1, evidence["keyword_bbox"][1]
                body = [index for index, (page, line) in enumerate(flat)
                        if line.get("bbox") and start <= (page["page_index"], line["bbox"][1]) < end
                        and not noise(index)]
                if body:
                    candidates.append((True, "\n".join(text_at(index) for index in body), location(body[0]), None))
        if candidates:
            # A matching keyword terminator corroborates the actual abstract,
            # rather than a title mentioned elsewhere in the front matter.
            selected = next((item for item in candidates if item[0]), candidates[0])
            return selected[1], selected[2], selected[3]
        if not flat:
            abstracts = [_node_text(node, by_id) for node in nodes if node.get("kind") == "Abstract"]
            return next((text for text in abstracts if text and bool(_CJK.search(text)) == (label == "摘要")), None), None, None
        return None, None, None

    chinese_abstract, chinese_abstract_location, chinese_bare_keywords = section("摘要")
    english_abstract, english_abstract_location, english_bare_keywords = section("abstract")
    chinese_keywords = chinese_bare_keywords or next((item for item in keywords if _CJK.search(item["label"])), None)
    english_keywords = english_bare_keywords or next((item for item in keywords if not _CJK.search(item["label"])), None)
    return {
        "model_version": ir.get("model_version"),
        "schema_version": ir.get("schema_version"),
        "chinese_abstract": chinese_abstract,
        "english_abstract": english_abstract,
        "chinese_keywords": chinese_keywords,
        "english_keywords": english_keywords,
        "locations": {
            "chinese_abstract": chinese_abstract_location,
            "english_abstract": english_abstract_location,
            "chinese_keywords": keyword_locations.get(id(chinese_keywords)),
            "english_keywords": keyword_locations.get(id(english_keywords)),
        },
    }

def _bounded_text(text: str, limit: int = 12000) -> str:
    if len(text) <= limit:
        return text
    head = limit // 2
    return text[:head] + "\n...[middle omitted]...\n" + text[-head:]

def _json_object(content: str):
    """Decode one JSON object from an OpenAI-compatible model response.

    Some compatible gateways prepend a short instruction or wrap the object in
    Markdown even when ``response_format=json_object`` is requested. Keep the
    semantic rule contract strict (one object, no arrays or scalar values), but
    tolerate that transport envelope by scanning for the first complete object.
    """
    if not isinstance(content, str):
        raise ValueError("DeepSeek response must be JSON text")
    value = content.strip()
    decoder = json.JSONDecoder(parse_constant=lambda token: (_ for _ in ()).throw(
        ValueError(f"invalid JSON constant: {token}")))
    try:
        result = decoder.decode(value)
    except (json.JSONDecodeError, ValueError):
        result = None
        for index, char in enumerate(value):
            if char != "{":
                continue
            try:
                candidate, _ = decoder.raw_decode(value[index:])
            except (json.JSONDecodeError, ValueError):
                continue
            if isinstance(candidate, dict):
                result = candidate
                break
    if not isinstance(result, dict):
        raise ValueError("DeepSeek response must contain one JSON object")
    return result

PAPER_MODEL_FACTS = None

def set_paper_model_facts(facts):
    global PAPER_MODEL_FACTS
    PAPER_MODEL_FACTS = facts

class PaperModelBilingualRule:
    default_severity = "warning"
    params_model = None
    def __init__(self, *, rule_id: str, ainvoke: Callable[[list[PromptMessage]], Awaitable[str]], contracts):
        self.rule_id, self._ainvoke, self._contracts = rule_id, ainvoke, contracts
    async def execute(self, context, entry):
        from novref.domain.paper_lint.rules.base import completed_from_findings, unsupported
        facts = PAPER_MODEL_FACTS
        if not facts: return unsupported(entry, message="paper_model_unavailable")
        if self.rule_id.endswith("abstract_consistency_check"):
            left, right = facts["chinese_abstract"], facts["english_abstract"]
            if not left or not right: return unsupported(entry, message="bilingual_abstracts_not_detected")
            prompt = ("Compare the Chinese and English abstracts of the same thesis. Judge research object, method, data, main results and conclusion. Do not require literal translation. Return JSON only with keys: outcome (consistent|inconsistent|inconclusive), summary, mismatches (array).\nChinese abstract:\n" + _bounded_text(left) + "\n\nEnglish abstract:\n" + _bounded_text(right))
        else:
            left, right = facts["chinese_keywords"], facts["english_keywords"]
            if not left or not right: return unsupported(entry, message="bilingual_keywords_not_detected")
            prompt = ("Match Chinese and English thesis keywords by meaning, not by count. English alphabetic hyphens may be caused by a PDF line wrap; ignore that presentation difference during semantic matching and do not call it a spelling error. Return JSON only with keys: outcome (consistent|inconsistent|inconclusive), summary, pairs (array of objects with chinese, english, match, reason), missing_chinese (array), missing_english (array).\nChinese keywords: " + json.dumps(left.get("match_values", left["values"]), ensure_ascii=False) + "\nEnglish keywords: " + json.dumps(right.get("match_values", right["values"]), ensure_ascii=False))
        payload = _json_object(await self._ainvoke([PromptMessage("human", prompt)]))
        outcome = str(payload.get("outcome", "inconclusive")).lower()
        if outcome == "inconclusive":
            return self._contracts["RuleRun"](rule_id=entry.rule_id, severity=entry.severity, params=entry.params, execution_status="completed", evidence_mode="derived", outcome="inconclusive", message=str(payload.get("summary") or "语义证据不足"), findings=[])
        if outcome != "inconsistent": return completed_from_findings(entry, findings=[], evidence_mode="derived")
        default_message = "中英文摘要在研究内容上存在语义不一致。" if self.rule_id.endswith("abstract_consistency_check") else "中英文关键词存在语义不对应。"
        default_suggestion = "请依据中文摘要核对英文摘要的研究对象、方法、数据、结果和结论。" if self.rule_id.endswith("abstract_consistency_check") else "请按语义逐项核对中文关键词与英文关键词，并补齐、删除或修正不对应项。"
        finding = self._contracts["Finding"](rule_id=entry.rule_id, message=str(payload.get("summary") or default_message), suggestion=default_suggestion, location=None, anchors=[])
        return completed_from_findings(entry, findings=[finding], evidence_mode="derived")
