"""Restrict typo checks to independently visible native PDF body text.

This module reads PDF drawing provenance only. It never renders/recognizes text,
uses OCR, changes the compiler IR, or treats an existing PDF text layer as proof
of native text. A raster union covering 80% of a page is conservatively a scan:
the entire page is skipped even when it has a visible or invisible text overlay.
A repeated full-page background with a verified faint soft mask does not count
toward raster coverage when painted before the page's other content.
On a mixed page, only visible native source lines outside every raster region
are retained. Ordinary body text beside a raster figure remains eligible; text
inside the figure is outside the supported scope. Unsupported/ambiguous source
lines are excluded rather than joined across a removed span.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import math
from pathlib import Path
import re
import statistics
from typing import Any

import pymupdf
from paper_compiler.frontend import ENTRY
from pdf_rules.numbering import caption_match, normalize_label, normalize_text
from pdf_rules.visible_images import visible_images


_ADMIN_TITLE = re.compile(
    r"^(?:.{0,30}大学)?(?:博士|硕士)?(?:学位)?论文(?:答辩(?:委员会)?决议书?|原创性声明|版权使用授权书|使用授权书|授权声明)$"
    r"|^(?:学位论文)?(?:原创性声明|版权使用授权书|答辩委员会决议书|答辩决议书)$"
    r"|^(?:(?:doctoral|master'?s?|degree)?thesis|dissertation)?(?:defen[cs]eresolution|defen[cs]ecommitteeresolution|declarationoforiginality|copyrightauthorization)$",
    re.I,
)
_CHAPTER_TITLE = re.compile(r"^(?:第[一二三四五六七八九十百\d]+章\s*\S|Chapter\s+\d+\b|\d+(?:\.\d+)*\s+\S)", re.I)
_OBJECT_REFERENCE_PROSE = re.compile(
    r"^[图表]\s*[A-Za-z]?\d+(?:\s*[.．\-–—]\s*\d+)*\s*"
    r"(?:(?:还|也|同时|进一步|分别|同样|主要|直接)\s*){0,2}"
    r"(?:中(?:的|所列|可见)|所示|显示|列出|列示|给出|表明|说明|展示|将|把)"
    r"[^。！？\n]{8,}[。！？]"
)
_HAN_AUTHORS = re.compile(
    r"^\s*([\u3400-\u9fff·]{2,12}?(?:\s*[,，、;；]\s*[\u3400-\u9fff·]{2,12}?)*?)"
    r"\s*(?:等\s*)?[.．。]"
)


def _rect(value):
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        result = tuple(float(v) for v in value)
    except (TypeError, ValueError):
        return None
    return result if all(math.isfinite(v) for v in result) and result[2] > result[0] and result[3] > result[1] else None


def _intersection(left, right):
    x0, y0 = max(left[0], right[0]), max(left[1], right[1])
    x1, y1 = min(left[2], right[2]), min(left[3], right[3])
    return max(0.0, x1 - x0) * max(0.0, y1 - y0)


def _union_area(rectangles):
    """Area of the actual rectangle union; repeated overlays cannot inflate it."""
    edges = sorted({r[i] for r in rectangles for i in (0, 2)})
    area = 0.0
    for left, right in zip(edges, edges[1:]):
        spans = sorted((r[1], r[3]) for r in rectangles if r[0] < right and r[2] > left)
        covered, end = 0.0, -math.inf
        for lower, upper in spans:
            covered += max(0.0, upper - max(lower, end))
            end = max(end, upper)
        area += (right - left) * covered
    return area


def _body_nodes(ir):
    nodes = {node.get("id"): node for node in ir.get("nodes", []) if isinstance(node, dict)}
    bodies = [node for node in nodes.values() if node.get("kind") == "Body"]
    eligible, seen = set(), set()
    reference_prose = set()

    def walk(node_id):
        if node_id in seen:
            return
        seen.add(node_id)
        node = nodes.get(node_id, {})
        if node.get("kind") in {"Paragraph", "Heading"}:
            eligible.add(node_id)
        elif node.get("kind") == "Caption":
            reference_prose.add(node_id)
        for child in node.get("children", []) or []:
            walk(child)

    for body in bodies:
        walk(body.get("id"))
    return nodes, eligible, reference_prose


def _source_box(source):
    if not isinstance(source, dict):
        return None
    return _rect(source.get("bbox"))


def _page_furniture(piece, source, page, repeated_top):
    box = _source_box(source)
    if not box:
        return False
    top, bottom = box[1], box[3]
    text = re.sub(r"\s+", "", piece)
    return ((top > .85 * page["height"] and bool(re.fullmatch(r"[-—–]?(?:\d{1,4}|[IVX]{1,6})[-—–]?", text)))
            or (bottom < .12 * page["height"]
                and (text in repeated_top
                     or bool(re.fullmatch(r"[^。！？；:：]{2,36}(?:大学|学院|研究院)[^。！？；:：]{0,20}学位论文", text)))))


def _reference_prose_continues(left, right):
    """Same font-sized, adjacent lines in the same body column."""
    left_box, right_box = _source_box(left), _source_box(right)
    if not left_box or not right_box or left.get("page_index") != right.get("page_index"):
        return False
    line_height = min(left_box[3] - left_box[1], right_box[3] - right_box[1])
    gap = right_box[1] - left_box[3]
    return (-.1 * line_height <= gap <= line_height
            and -2.5 * line_height <= right_box[0] - left_box[0] <= .35 * line_height
            and right_box[2] <= left_box[2] + line_height)


def _reference_continuation(left, node, lines_after, pages):
    continuation = []
    text = node.get("text") or ""
    for source in (node.get("provenance") or [])[:3]:
        if (not _verified_source(pages, source, text)
                or lines_after.get(left.get("line_id")) != source.get("line_id")
                or not _reference_prose_continues(left, source)):
            break
        continuation.append(text[source["node_text_start"]:source["node_text_end"]].strip())
        left = source
        if re.search(r"[。！？]", continuation[-1]):
            break
    return "".join(continuation)


def _native_context(ir, nodes, body_ids, captions, pages):
    """Identify wrapped body prose and bibliography authors with native evidence."""
    lines_after = {}
    for page in ir.get("layout", {}).get("pages", []):
        lines = page.get("lines") or []
        lines_after.update((left["id"], right["id"]) for left, right in zip(lines, lines[1:]))
    paragraphs = {sources[0].get("line_id"): node
                  for node_id in body_ids if (node := nodes[node_id]).get("kind") == "Paragraph"
                  and (sources := node.get("provenance")) and isinstance(sources[0], dict)
                  and sources[0].get("line_id")}
    prose = {}
    for node_id in captions:
        node = nodes[node_id]
        text = (node.get("text") or "").strip()
        sources = node.get("provenance") or []
        if len(sources) == 1 and isinstance(sources[0], dict):
            left = sources[0]
            next_line = lines_after.get(left.get("line_id"))
            continuation = _reference_continuation(left, paragraphs.get(next_line, {}), lines_after, pages)
            if (_OBJECT_REFERENCE_PROSE.match(text)
                    or (continuation and _OBJECT_REFERENCE_PROSE.match(text + continuation))):
                prose[node_id] = next_line if continuation else None
    bibliography_entries = [entry for bibliography in nodes.values() if bibliography.get("kind") == "Bibliography"
                            for child in bibliography.get("children", [])
                            if (entry := nodes.get(child, {})).get("kind") == "BibliographyEntry"]
    labels = Counter(str(entry.get("attrs", {}).get("key", "")) for entry in bibliography_entries)
    authors_by_citation = {}
    for entry in bibliography_entries:
        label = str(entry.get("attrs", {}).get("key", ""))
        if not label.isdecimal() or labels[label] != 1:
            continue
        text = entry.get("text") or ""
        prefix = ""
        for source in (entry.get("provenance") or [])[:3]:
            if not _verified_source(pages, source, text):
                break
            prefix += text[source["node_text_start"]:source["node_text_end"]].strip()
            marker = ENTRY.match(prefix)
            if not marker or (marker.group(1) or marker.group(2)) != label:
                break
            names = _HAN_AUTHORS.match(prefix[marker.end():])
            if names:
                authors_by_citation[label] = tuple(re.split(r"\s*[,，、;；]\s*", names[1]))
                break
            if re.search(r"[.．。]", prefix[marker.end():]):
                break
    return prose, authors_by_citation


def _verified_source(pages, source, text):
    if not isinstance(source, dict) or source.get("kind") != "source" or source.get("source_id") != "pdf":
        return False
    page, start, end = (source.get(key) for key in ("page_index", "node_text_start", "node_text_end"))
    return (all(type(value) is int for value in (page, start, end))
            and 0 <= page < len(pages) and 0 <= start < end <= len(text)
            and pages[page]["raster_coverage"] < .8
            and _line_status(pages[page], text[start:end], _source_box(source)) is None)


def _native_object_titles(nodes, pages, eligible, administrative):
    """Read caption text only when the original page corroborates its object."""
    titles = set()
    for node_id in eligible:
        node = nodes[node_id]
        text = node.get("text") or ""
        for source in node.get("provenance") or []:
            if not isinstance(source, dict):
                continue
            page_index, start, end = (source.get(key) for key in ("page_index", "node_text_start", "node_text_end"))
            if (not all(type(value) is int for value in (page_index, start, end))
                    or not 0 <= page_index < len(pages) or page_index in administrative
                    or not pages[page_index]["images"] or not 0 <= start < end <= len(text)):
                continue
            line = normalize_text(text[start:end]).strip()
            kind = "table" if re.match(r"^(?:表|Tab)", line, re.I) else "figure"
            match = caption_match(line, kind)
            if not match or not _verified_source(pages, source, text):
                continue
            page = pages[page_index]
            left, top, right, bottom = _source_box(source)
            title = re.sub(r"\s+", "", line[match.end("number"):].lstrip(" .:："))
            for x0, y0, x1, y1 in page["images"]:
                gap = y0 - bottom if kind == "table" else top - y1
                overlap = min(right, x1) - max(left, x0)
                if (0 <= gap <= max(24, 2 * (bottom - top))
                        and x1 - x0 >= .1 * page["width"] and y1 - y0 >= 16
                        and overlap >= .5 * min(right - left, x1 - x0)):
                    titles.add((kind, normalize_label(match.group("number")), title))
                    break
    return sorted(titles)


def _line_status(page, text, box):
    """A source line must match PDF glyphs, all visible and raster-independent."""
    if not box:
        return "source_geometry_unavailable"
    glyphs = [glyph for glyph in page["glyphs"]
              if box[0] - .5 <= glyph["cx"] <= box[2] + .5
              and box[1] - .5 <= glyph["cy"] <= box[3] + .5]
    if not glyphs:
        return "native_glyphs_unavailable"
    if any(not glyph["visible"] for glyph in glyphs):
        return "nonvisible_text"
    if any(any(_intersection(glyph["bbox"], image) > .1 * glyph["area"]
               for image in page["images"]) for glyph in glyphs):
        return "raster_backed_text"
    observed = Counter(glyph["text"] for glyph in glyphs if not glyph["text"].isspace())
    expected = Counter(char for char in text if not char.isspace())
    # Font-metric line boxes can also enclose an adjacent formula's superscript.
    # Every requested character needs native evidence; extra visible glyphs do
    # not invalidate the independently sourced line.
    if not expected or expected - observed:
        return "native_text_mismatch"
    # Glyph counts prove available paint, not source reading order. Corroborate
    # the complete line against the same rawdict character order/box convention
    # used by the compiler. This permits native columns and separately painted
    # glyphs without allowing stale/reordered text to borrow the same glyphs.
    compact = "".join(char for char in text if not char.isspace())
    if not any(compact == "".join(char for char in line["text"] if not char.isspace())
               and max(abs(a - b) for a, b in zip(box, line["bbox"])) <= .05
               for line in page["native_lines"]):
        return "native_text_mismatch"
    return None


def _faint_soft_mask(document, image):
    xref = image["xref"]
    ref_type, ref = document.xref_get_key(xref, "SMask")
    if ref_type != "xref" or document.xref_get_key(xref, "Mask")[0] != "null":
        return False
    mask_xref = int(ref.split()[0])
    if (document.xref_get_key(mask_xref, "Decode")[0] != "null"
            or document.xref_get_key(mask_xref, "BitsPerComponent")[1] != "8"):
        return False
    # Validate dimensions before decoding. An unknown or opaque mask keeps the
    # original conservative image scope.
    size = image["width"], image["height"]
    if size[0] * size[1] > 4_000_000 or any(
            document.xref_get_key(mask_xref, key) != ("int", str(value))
            for key, value in zip(("Width", "Height"), size)):
        return False
    try:
        mask = pymupdf.Pixmap(document, mask_xref)
        return (mask.n == 1 and not mask.alpha and (mask.width, mask.height) == size
                and max(mask.samples) <= 25)
    except (KeyError, OSError, RuntimeError, ValueError):
        return False


def _faint_background_box(page, images, image_pages, checked_masks):
    if not images or pymupdf.Rect(images[0]).get_area() < .95 * page.rect.get_area():
        return None
    operations = page.get_bboxlog()
    if not operations or operations[0][0] != "fill-image":
        return None
    first = tuple(pymupdf.Rect(operations[0][1]) & page.rect)
    if images[0] != first or images.count(first) != 1:
        return None
    placements = page.get_image_info(xrefs=True)
    if not placements or tuple(pymupdf.Rect(placements[0]["bbox"]) & page.rect) != first:
        return None
    image = placements[0]
    xref = image["xref"]
    if not xref or image_pages[xref] < 2:
        return None
    if xref not in checked_masks:
        checked_masks[xref] = _faint_soft_mask(page.parent, image)
    return first if checked_masks[xref] else None


def _observe_page(page, image_pages, checked_masks):
    # Compiler provenance is explicitly unrotated; inspect in that same frame.
    page.set_rotation(0)
    width, height = float(page.rect.width), float(page.rect.height)
    images = []
    for image in page.get_image_info():
        image_box = pymupdf.Rect(image["bbox"]) & page.rect
        if not image_box.is_empty:
            images.append(tuple(image_box))
    # Image-info placements do not include active PDF/Form clipping. Reuse the
    # existing native SVG display-list reader; its conservative fallback keeps
    # unknown image regions. This is geometric parsing, never text recognition.
    background = _faint_background_box(page, images, image_pages, checked_masks)
    images = list(visible_images(page, tuple(images)))
    if background is not None and images.count(background) == 1:
        images.remove(background)
    glyphs, dedup = [], set()
    for span in page.get_texttrace():
        visible = span.get("type") in (0, 1) and float(span.get("opacity", 0)) > 0
        for char in span.get("chars", []):
            box = _rect(char[3])
            if box is None or not 0 <= char[0] <= 0x10FFFF:
                continue
            # Fill+stroke fonts may expose the same visible glyph twice.
            key = (char[0], tuple(round(v, 3) for v in box), visible)
            if key in dedup:
                continue
            dedup.add(key)
            glyphs.append({"text": chr(char[0]), "bbox": box,
                           "cx": (box[0] + box[2]) / 2, "cy": (box[1] + box[3]) / 2,
                           "area": (box[2] - box[0]) * (box[3] - box[1]), "visible": visible})
    result = {"images": images, "glyphs": glyphs, "width": width, "height": height,
              "raster_coverage": _union_area(images) / (width * height), "administrative_title": False}
    raw = page.get_text("rawdict", sort=True, flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
    lines = []
    for block in raw["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            chars = [char for span in line["spans"] for char in span.get("chars", [])]
            if not chars:
                continue
            box = [max(0, min(width, min(char["bbox"][0] for char in chars))),
                   max(0, min(height, min(char["bbox"][1] for char in chars))),
                   max(0, min(width, max(char["bbox"][2] for char in chars))),
                   max(0, min(height, max(char["bbox"][3] for char in chars)))]
            lines.append({**line, "text": "".join(char["c"] for char in chars), "bbox": box})
    result["native_lines"] = lines
    sizes = [float(span["size"]) for line in lines for span in line["spans"]]
    normal = statistics.median(sizes) if sizes else 12
    for line in sorted(lines, key=lambda row: (row["bbox"][1], row["bbox"][0]))[:4]:
        value = line["text"]
        compact = re.sub(r"\s+", "", value)
        prominent = any(float(span["size"]) >= normal * 1.1 or span.get("flags", 0) & 16 for span in line["spans"])
        if (_ADMIN_TITLE.fullmatch(compact) and line["bbox"][1] < height * .35 and prominent
                and _line_status(result, value, _rect(line["bbox"])) is None):
            result["administrative_title"] = True
            break
    return result


def filter_native_typo_ir(pdf: Path | str | None, ir: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return a typo-only IR clone and JSON-safe, one-based page coverage audit.

    Call before creating typo chunks. Use ``coverage == 'none'`` as no supported
    input, never as a completed whole-document check. This IR is a private view
    for the typo rule; other rules must keep using the original compiler IR.
    Missing files/provenance fail closed. No filename/content allowlists exist.
    """
    cloned = deepcopy(ir)
    nodes, body_ids, captions = _body_nodes(ir)
    try:
        if not pdf:
            raise ValueError('native PDF source is unavailable')
        with pymupdf.open(pdf) as document:
            image_pages = Counter(xref for page in document for xref in {row[0] for row in page.get_images()})
            checked_masks = {}
            pages = [_observe_page(page, image_pages, checked_masks) for page in document]
    except (OSError, RuntimeError, ValueError):
        pages = []
        source_status = "unavailable"
    else:
        source_status = "observed"
    reference_prose, authors_by_citation = _native_context(ir, nodes, body_ids, captions, pages)
    body_ids.update(reference_prose)
    cloned["_typo_bibliography_authors"] = authors_by_citation
    candidate_pages = [source["page_index"] for node_id in body_ids
                       for source in nodes[node_id].get("provenance", [])
                       if isinstance(source, dict) and type(source.get("page_index")) is int]
    first_body_page = min(candidate_pages) if candidate_pages else len(pages)
    chapter_pages = {source["page_index"] for node_id in body_ids
                     if nodes[node_id].get("kind") == "Heading" and _CHAPTER_TITLE.match(str(nodes[node_id].get("text") or ""))
                     for source in nodes[node_id].get("provenance", [])
                     if isinstance(source, dict) and type(source.get("page_index")) is int}
    administrative, active_admin = set(), False
    for index, page in enumerate(pages):
        if index in chapter_pages:
            active_admin = False
        if page["administrative_title"] and index >= first_body_page:
            active_admin = True
        if active_admin:
            administrative.add(index)
    cloned["_typo_object_titles"] = _native_object_titles(
        nodes, pages, (body_ids | captions) - reference_prose.keys(), administrative)
    top_labels = Counter()
    for layout in ir.get("layout", {}).get("pages", []):
        if not layout.get("height"):
            continue
        top_labels.update({re.sub(r"\s+", "", line["text"]) for line in layout.get("lines", [])
                           if line.get("bbox") and line["bbox"][3] < .12 * layout["height"]
                           and 8 <= len(line.get("text", "")) <= 90
                           and not re.search(r"[。！？；:：]", line["text"])})
    repeated_top = {label for label, count in top_labels.items() if count >= 3}
    counts = [{"eligible": 0, "excluded": 0, "reasons": Counter()} for _ in pages]
    reasons = Counter()
    replacement_ids, additions = {}, []
    existing_ids = set(nodes)
    for node in cloned.get("nodes", []):
        if not isinstance(node, dict) or not isinstance(node.get("text"), str):
            continue
        original_text = node["text"]
        # Empty everything outside Body too: _body_chunks has a legacy fallback
        # that otherwise reintroduces front/back matter when no body survives.
        if node.get("id") not in body_ids:
            node["text"], node["provenance"] = "", []
            continue
        if node["id"] in reference_prose:
            node["kind"] = "Paragraph"
            node["_typo_reference_prose"] = True
            node["_typo_next_line"] = reference_prose[node["id"]]
        groups, current = [], []
        sources = node.get("provenance") or []
        if not sources:
            reasons["source_provenance_unavailable"] += 1
        previous_end = -1
        for source in sources:
            reason, page_index, piece = None, None, ""
            if not isinstance(source, dict):
                reason = "source_provenance_unavailable"
            else:
                page_index = source.get("page_index")
                start, end = source.get("node_text_start"), source.get("node_text_end")
                if source.get("kind") != "source" or source.get("source_id") != "pdf":
                    reason = "non_pdf_source"
                elif type(page_index) is not int or not 0 <= page_index < len(pages):
                    reason = "pdf_page_unavailable"
                elif type(start) is not int or type(end) is not int or not 0 <= start < end <= len(original_text) or start < previous_end:
                    reason = "source_offsets_unavailable"
                else:
                    previous_end = end
                    piece = original_text[start:end]
                    if _page_furniture(piece, source, pages[page_index], repeated_top):
                        continue
                    if pages[page_index]["raster_coverage"] >= .8:
                        reason = "page_raster_scan"
                    elif page_index in administrative:
                        reason = "administrative_back_matter"
                    else:
                        reason = _line_status(pages[page_index], piece, _rect(source.get("bbox")))
            if reason:
                reasons[reason] += 1
                if type(page_index) is int and 0 <= page_index < len(pages):
                    counts[page_index]["excluded"] += 1
                    counts[page_index]["reasons"][reason] += 1
                if current:
                    groups.append(current)
                    current = []
            else:
                counts[page_index]["eligible"] += 1
                current.append((piece, source))
        if current:
            groups.append(current)
        replacement_ids[node.get("id")] = []
        if not groups:
            node["text"], node["provenance"] = "", []
        for index, group in enumerate(groups):
            target = node if index == 0 else deepcopy(node)
            if index:
                candidate = f"{node['id']}__native_typo_{index}"
                while candidate in existing_ids:
                    candidate += "_"
                existing_ids.add(candidate)
                target["id"] = candidate
                target["children"] = []
                additions.append(target)
            target["text"], target["provenance"] = "", []
            for piece, source in group:
                if target["text"]:
                    target["text"] += "\n"
                copied = deepcopy(source)
                copied["node_text_start"] = len(target["text"])
                target["text"] += piece
                copied["node_text_end"] = len(target["text"])
                target["provenance"].append(copied)
            replacement_ids[node.get("id")].append(target["id"])
    cloned.setdefault("nodes", []).extend(additions)
    for node in cloned["nodes"]:
        if "children" in node:
            node["children"] = [new_id for child in node["children"] for new_id in replacement_ids.get(child, [child])]
    decisions = []
    for index, (page, count) in enumerate(zip(pages, counts)):
        page_reasons = set(count["reasons"])
        if page["raster_coverage"] >= .8:
            page_reasons.add("page_raster_scan")
        if index in administrative:
            page_reasons.add("administrative_back_matter")
        status = "partial" if count["eligible"] and count["excluded"] else "eligible" if count["eligible"] else "excluded" if page_reasons else "out_of_scope"
        decisions.append({"page_index": index, "page_number": index + 1, "status": status,
                          "reasons": sorted(page_reasons), "raster_coverage": round(page["raster_coverage"], 6),
                          "eligible_source_count": count["eligible"], "excluded_source_count": count["excluded"]})
    eligible_count = sum(count["eligible"] for count in counts)
    scanned = [i + 1 for i, page in enumerate(pages) if page["raster_coverage"] >= .8]
    audit = {"policy": "native_visible_body_without_raster/1", "source_status": source_status,
             "coverage": "none" if not eligible_count else "partial" if reasons or scanned or administrative else "native_body",
             "eligible_pages": [i + 1 for i, count in enumerate(counts) if count["eligible"]],
             "excluded_pages": [row["page_number"] for row in decisions if row["status"] == "excluded"],
             "scanned_pages": scanned, "administrative_pages": sorted(i + 1 for i in administrative),
             "eligible_source_count": eligible_count, "excluded_source_count": sum(reasons.values()),
             "skip_reasons": dict(sorted(reasons.items())), "page_decisions": decisions}
    return cloned, audit
