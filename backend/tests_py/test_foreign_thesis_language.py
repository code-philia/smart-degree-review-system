"""The admission language gate is based on sustained thesis body prose."""

import pymupdf
import pytest

from check_paper_document import check_document


ENGLISH = 'The study uses a structured method and compares its results with other research in the field.'
CHINESE = '本研究对已有方法进行比较，并结合实验结果分析所提出的处理方法及其适用范围。'
JAPANESE = '本研究では既存の方法を比較し，その結果を示したうえで，提案した手法について詳しく検討する。'
FRENCH = ('Dans cette étude, nous avons comparé les méthodes qui sont utilisées pour cette recherche. '
          'Les résultats de notre analyse montrent que cette méthode peut être utilisée dans des conditions variées.')


def make_thesis(tmp_path, body, *, quotations=False, foreign_references=False):
    pdf = tmp_path / 'thesis.pdf'
    with pymupdf.open() as doc:
        def page_with_text(title, prose=None, font='helv'):
            page = doc.new_page()
            page.insert_text((60, 110), title, fontname=font, fontsize=18)
            if prose:
                assert page.insert_textbox((60, 155, 535, 725), prose, fontname=font, fontsize=11) >= 0
            return page

        page_with_text('A Thesis', ENGLISH)
        abstract = page_with_text('摘要', CHINESE * 4, 'china-s')
        abstract.insert_text((60, 340), '关键词：研究；方法', fontname='china-s', fontsize=11)
        abstract = page_with_text('Abstract', (ENGLISH + ' ') * 5)
        abstract.insert_text((60, 340), 'Keywords: research; methods', fontsize=11)
        page_with_text('Contents', 'Introduction .................... 1\nMethods ......................... 2\n'
                       'Conclusion ...................... 8\nReferences ...................... 9')
        for index, (prose, font) in enumerate(body, 1):
            title = f'Chapter {index} Introduction' if index == 1 else (
                f'Chapter {index} Conclusion' if index == len(body) else f'Chapter {index} Methods')
            page = page_with_text(title, (prose + '\n') * 8, font)
            if quotations:
                quote = '「' + (JAPANESE + '\n') * 4 + '」'
                assert page.insert_textbox((60, 510, 535, 710), quote, fontname='japan', fontsize=11) >= 0
        references = page_with_text('References')
        references.insert_text((60, 155), '[1] Author. A study on document analysis, 2025.', fontsize=11)
        if foreign_references:
            for _ in range(12):
                page_with_text('Bibliographic sources', (JAPANESE + '\n') * 8, 'japan')
        doc.save(pdf)
    return pdf


@pytest.mark.parametrize(('prose', 'font'), [(JAPANESE, 'japan'), (FRENCH, 'helv')])
def test_unsupported_body_language_is_identified_despite_chinese_and_english_abstracts(tmp_path, prose, font):
    result = check_document(make_thesis(tmp_path, [(prose, font)] * 9))
    assert result['status'] == 'rejected'
    assert result['stage'] == 'language'
    assert result['reason_code'] == 'unsupported_thesis_language'
    assert result['reason'] == '该论文不是中文或英文的学位论文'
    assert result['compiled'] is False
    proof = result['language_assessment']
    assert proof['status'] == 'unsupported'
    assert proof['decisive_pages'] >= 8


@pytest.mark.parametrize('body', [[(ENGLISH, 'helv')] * 9,
                                [(CHINESE, 'china-s')] * 5 + [(ENGLISH, 'helv')] * 4])
def test_chinese_english_body_with_japanese_quotations_and_references_stays_supported(tmp_path, body):
    result = check_document(make_thesis(tmp_path, body, quotations=True, foreign_references=True))
    assert result['status'] == 'accepted'
    assert 'language_assessment' not in result


def test_foreign_prose_on_a_minority_of_main_pages_does_not_add_a_severe_alert(tmp_path):
    body = [(ENGLISH, 'helv')] * 4 + [(FRENCH, 'helv')] + [(ENGLISH, 'helv')] * 4
    result = check_document(make_thesis(tmp_path, body))
    assert result['status'] == 'accepted'
    assert 'language_assessment' not in result
