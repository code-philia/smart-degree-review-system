"""Repair evidence must carry the same reference-usage decision as detection."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from five_rule_detector import Line
import five_rule_detector as detector


def line(page, text, y=100):
    return Line(page, text, (70, y, 530, y + 12), 600, 800)


def document(body='Prior work [1] supports this method.'):
    return [line(1, 'Chapter 1 Introduction', 50), line(1, body),
            line(2, 'References', 50),
            line(2, '[1] AUTHOR A. Previous work.', 90),
            line(2, '[2] BRYANT R E.', 120),
            line(2, 'Data-Intensive Supercomputing: The Case for DISC.', 135)]


def test_unused_entry_includes_complete_entry_and_verified_scan_scope():
    context = detector.reference_usage_context(document(), 2, page_count=2)
    assert context['status'] == 'verified_uncited'
    assert context['reference_number'] == 2
    assert context['entry_text'] == '[2] BRYANT R E.\nData-Intensive Supercomputing: The Case for DISC.'
    assert context['entry_page'] == 2
    assert context['scope_pages'] == [1]
    assert context['bibliography_entries'] == 2
    assert context['citation_found'] is False


@pytest.mark.parametrize('body', ['Prior work [1,2] supports this.', 'Prior work [1–2] supports this.'])
def test_cited_entry_is_not_presented_as_a_confirmed_unused_reference(body):
    context = detector.reference_usage_context(document(body), 2, page_count=2)
    assert context['status'] == 'citation_found'
    assert context['citation_found'] is True


def test_missing_entry_does_not_manufacture_a_negative_citation_proof():
    context = detector.reference_usage_context(document(), 157, page_count=2)
    assert context['status'] == 'unverified'
    assert not context.get('entry_text')


def test_unreliable_bibliography_does_not_claim_a_completed_negative_scan():
    context = detector.reference_usage_context([line(1, 'Chapter 1 Introduction'), line(1, 'Plain text.')], 2, page_count=1)
    assert context['status'] == 'unverified'


def test_running_headers_do_not_prove_image_only_body_pages_have_no_citations():
    lines = [line(1, 'Chapter 1 Introduction', 50), line(1, 'University Thesis'),
             line(2, 'University Thesis'),
             *[line(3, item.text, item.bbox[1]) for item in document()[2:]]]
    context = detector.reference_usage_context(lines, 2, page_count=3)
    assert context['status'] == 'unverified'
    assert context['unreadable_body_pages'] == [1, 2]


def test_one_unreadable_body_page_prevents_a_claim_of_complete_absence():
    lines = [*document()[:2], line(2, 'University Thesis'),
             *[line(3, item.text, item.bbox[1]) for item in document()[2:]]]
    context = detector.reference_usage_context(lines, 2, page_count=3)
    assert context['status'] == 'unverified'
    assert context['unreadable_body_pages'] == [2]


def test_access_date_line_is_part_of_the_reference_not_a_new_entry():
    lines = [*document(), line(2, '[2024]. https://example.test/disc', 150)]
    context = detector.reference_usage_context(lines, 2, page_count=2)
    assert context['entry_text'].endswith('[2024]. https://example.test/disc')
    assert context['entry_truncated'] is False


def test_bibliography_without_body_never_proves_a_reference_is_unused():
    context = detector.reference_usage_context([line(1, item.text, item.bbox[1]) for item in document()[2:]], 2, page_count=1)
    assert context['status'] == 'unverified'


def test_a_confirmed_citation_survives_an_unreadable_unrelated_page():
    lines = [*document('Prior work [1,2] supports this method.')[:2], line(2, 'University Thesis'),
             *[line(3, item.text, item.bbox[1]) for item in document()[2:]]]
    assert detector.reference_usage_context(lines, 2, page_count=3)['status'] == 'citation_found'


def test_one_page_paper_can_have_substantive_body_before_its_bibliography():
    lines = [*document()[:2], *[line(1, item.text, item.bbox[1]+200) for item in document()[2:]]]
    assert detector.reference_usage_context(lines, 2, page_count=1)['status'] == 'verified_uncited'


def test_running_header_before_bibliography_does_not_create_an_unreadable_body_page():
    lines = [*document()[:2], line(2, 'University Thesis', 35), *document()[2:]]
    assert detector.reference_usage_context(lines, 2, page_count=2)['status'] == 'verified_uncited'


def test_a_pdf_verified_empty_page_does_not_make_the_body_unreadable():
    lines = [*document()[:2], *[line(3, item.text, item.bbox[1]) for item in document()[2:]]]
    context = detector.reference_usage_context(lines, 2, page_count=3, blank_pages={2})
    assert context['status'] == 'verified_uncited'
    assert context['excluded_blank_pages'] == [2]


@pytest.mark.parametrize('middle_content', ['blank', 'image', 'vector'])
def test_pdf_audit_only_excludes_pages_with_no_text_images_or_drawings(tmp_path, middle_content):
    import pymupdf
    from repair_pdf_evidence import reference_usage_from_pdf
    path = tmp_path / 'paper.pdf'
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        page.insert_text((70, 50), 'Chapter 1 Introduction')
        page.insert_text((70, 120), 'Prior work [1] supports this method.')
        page = pdf.new_page(width=600, height=800)
        if middle_content == 'image':
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 10, 10), False)
            pixmap.clear_with(0)
            page.insert_image(pymupdf.Rect(70, 80, 530, 700), pixmap=pixmap)
        elif middle_content == 'vector':
            page.draw_rect(pymupdf.Rect(70, 80, 530, 700), color=(0, 0, 0))
        page = pdf.new_page(width=600, height=800)
        for item in document()[2:]:
            page.insert_text((70, item.bbox[1]), item.text)
        pdf.save(path)
    context = reference_usage_from_pdf(path, 2)
    assert context['status'] == ('verified_uncited' if middle_content == 'blank' else 'unverified')
    if middle_content != 'blank':
        assert context['unreadable_body_pages'] == [2]
