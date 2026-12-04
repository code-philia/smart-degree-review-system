"""Bibliography marker variants must agree across admission and detectors."""
from pathlib import Path
import sys

import pymupdf
import pytest

from paper_compiler.frontend import build_paper
from paper_compiler.local_checks import core_parts
from test_paper_structure_compilation import thesis

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from check_paper_document import check_document
from five_rule_detector import detect_pdf, extract_lines, reference_usage_context


@pytest.mark.parametrize('label', ['第七章  参 考 文 献', '参考文献Reference：'])
def test_bibliography_variants_keep_entries_separate_from_numbered_acknowledgements(tmp_path, label):
    original = thesis(tmp_path, missing='参考文献')
    path = tmp_path / 'numbered-references.pdf'
    with pymupdf.open(original) as doc:
        doc[-2].insert_text((55, 740), '相关研究见文献[1]，另见文献[2]及文献[3]。', fontname='china-s')
        refs = doc.new_page()
        refs.insert_text((195, 108), label, fontname='china-s', fontsize=17)
        refs.insert_text((64, 150), '[1] Chen. First published work. 2023.', fontsize=11)
        refs.insert_text((64, 176), '[2] Wu. Second published work. 2025.', fontsize=11)
        back = doc.new_page()
        back.insert_text((210, 108), '第八章  致 谢', fontname='china-s', fontsize=17)
        back.insert_text((64, 150), '感谢同事参与讨论和审核。', fontname='china-s')
        doc.save(path)

    proof = check_document(path)
    assert proof['compiled'] and proof['structure']['observed_sections']['参考文献']
    ir = build_paper(path, include_citations=False)
    assert core_parts(ir)['参考文献']
    entries = [node for node in ir['nodes'] if node['kind'] == 'BibliographyEntry']
    assert [node['attrs']['key'] for node in entries] == ['1', '2']
    assert '感谢' not in entries[-1]['text']
    assert any(node['kind'] == 'Acknowledgements' for node in ir['nodes'])

    detected = detect_pdf(path, [22, 24])['rules']
    assert all(run['status'] == 'completed' for run in detected.values())
    assert [finding['token'] for finding in detected['22']['findings']] == ['3']
    assert not detected['24']['findings']
    lines, page_count = extract_lines(path)
    assert '感谢' not in reference_usage_context(lines, 2, page_count)['entry_text']


def test_thesis_actually_missing_bibliography_stays_partial_and_unsupported(tmp_path):
    path = thesis(tmp_path, missing='参考文献')
    proof = check_document(path)
    assert proof['stage'] == 'partial'
    assert proof['structure']['missing_sections'] == ['参考文献']
    ir = build_paper(path, include_citations=False, allow_incomplete_structure=True)
    assert not core_parts(ir)['参考文献']
    detected = detect_pdf(path, [22, 24])['rules']
    assert all(run['status'] == 'unsupported' for run in detected.values())
