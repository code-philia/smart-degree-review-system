"""An unchanged cover title must not hide the finished thesis underneath it."""
from pathlib import Path
import sys

import pymupdf
import pytest

from test_paper_structure_compilation import thesis

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from check_paper_document import check_document


TITLE = '上海交通大学学位论文格式模板'
ENGLISH = (
    'We evaluate a calibrated sampling method for document analysis using separately collected samples. '
    'The experiments isolate the effects of sampling, filtering and aggregation on the comparison metrics. '
    'Under repeated hold-out validation, the new method improves the accuracy of the fitted estimates. '
    'The results support the hypothesis that the proposed calibration is robust to measurement noise. '
    'We report uncertainty intervals and review the differences between the groups. '
)


def write_template_titled_thesis(tmp_path, *, title=TITLE, instructions=False, missing_conclusion=False):
    output = tmp_path / 'template-title.pdf'
    with pymupdf.open(thesis(tmp_path)) as doc:
        doc[0].insert_text((140, 105), title, fontname='china-s', fontsize=20)
        doc[2].add_redact_annot(pymupdf.Rect(45, 100, 555, 750))
        doc[2].apply_redactions()
        rendered = ('This template is therefore made to improve the quality of dissertations. ' if instructions else '') + ENGLISH
        assert doc[2].insert_textbox((50, 115, 550, 720), rendered, fontsize=11) >= 0
        doc[-1].add_redact_annot(pymupdf.Rect(45, 100, 555, 750))
        doc[-1].apply_redactions()
        doc[-1].insert_text((50, 135), '[1] J. Chen. Methods for document analysis. 2021.', fontsize=11)
        doc[-1].insert_text((50, 170), '[2] H. Wu. A study of sampling and calibration. 2025.', fontsize=11)
        if missing_conclusion:
            doc.delete_page(8)
        doc.save(output)
    return output


@pytest.mark.parametrize('missing_conclusion', [False, True])
def test_degree_thesis_with_exact_placeholder_title_can_compile(tmp_path, missing_conclusion):
    proof = check_document(write_template_titled_thesis(tmp_path, missing_conclusion=missing_conclusion))
    assert proof['compiled'] is True
    assert proof['structure']['profile'] == 'chinese-thesis'
    assert proof['stage'] == ('partial' if missing_conclusion else 'complete')
    assert proof['structure']['missing_sections'] == (['结论'] if missing_conclusion else [])


@pytest.mark.parametrize('options', [
    {'instructions': True},
    {'title': '上海交通大学学位论文写作格式指南'},
])
def test_instructions_and_other_non_thesis_titles_are_still_rejected(tmp_path, options):
    proof = check_document(write_template_titled_thesis(tmp_path, **options))
    assert proof['compiled'] is False
    assert proof['reason_code'] == 'non_paper_identity'
