"""Native-PDF regressions for separate Chinese and English keyword counts."""
import sys
from pathlib import Path
import pytest
import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paper_compiler.frontend import _build_source_tree
from paper_compiler.local_checks import detect_ir

MESSAGE = '{}关键词共{}个，按最新国标要求关键词为3-8个，该范围为质量优化建议，不属于强制校验红线，后续学校模版会做同步更新。'

def paper(tmp_path, chinese=('关键词：软件；分析；检测',), english=('Keywords: software; analysis; review',), body_keywords=None, continuation_x=110):
    path = tmp_path/'keywords.pdf'
    with pymupdf.open() as doc:
        def page(title, prose, terms):
            p=doc.new_page(width=600,height=800)
            p.insert_text((60,90),title,fontname='helv' if title.isascii() else 'china-s',fontsize=18)
            p.insert_text((60,140),prose,fontname='helv' if prose.isascii() else 'china-s',fontsize=12)
            for i,text in enumerate(terms): p.insert_text((60 if i==0 else continuation_x,210+i*22),text,fontname='helv' if text.isascii() else 'china-s',fontsize=12)
        if chinese is not None: page('摘要','本文提出一种论文检测方法，对文档结构进行建模与验证。',chinese)
        if english is not None: page('Abstract','This study describes a method for document analysis and review.',english)
        page('第1章 绪论','本文研究方法可以有效改进论文检测。', (body_keywords,) if body_keywords else ())
        doc.save(path)
    return _build_source_tree(path,include_citations=False)

def findings(ir): return detect_ir(ir,[36])['36']['findings']

@pytest.mark.parametrize('count',[2,3,8,9])
def test_english_limits_are_checked_separately(tmp_path,count):
    ir=paper(tmp_path,english=('Keywords: '+'; '.join('term '+str(i) for i in range(count)),))
    found=findings(ir)
    if 3<=count<=8: assert found==[]
    else:
        assert len(found)==1
        assert found[0]['message']==MESSAGE.format('英文',count)
        assert found[0]['location']['page_number']==2

def test_both_lists_can_have_their_own_advisory(tmp_path):
    found=findings(paper(tmp_path,chinese=('关键词：软件；分析',),english=('Keywords: software; analysis',)))
    assert [f['message'] for f in found]==[MESSAGE.format('中文',2),MESSAGE.format('英文',2)]
    assert [f['location']['page_number'] for f in found]==[1,2]


def test_lists_without_a_colon_are_counted(tmp_path):
    ir = paper(tmp_path, chinese=('关键词 软件；分析',), english=('Keywords  software; analysis',))
    assert [item['message'] for item in findings(ir)] == [MESSAGE.format('中文', 2), MESSAGE.format('英文', 2)]


def test_compact_chinese_label_is_bound_to_separated_keywords(tmp_path):
    from paper_model_bilingual_rules import extract_bilingual_facts

    ir = paper(tmp_path, chinese=('关键词软件；分析；检测；核验',))
    facts = extract_bilingual_facts(ir)
    assert facts['chinese_keywords']['values'] == ['软件', '分析', '检测', '核验']
    assert facts['locations']['chinese_keywords']['page_number'] == 1

@pytest.mark.parametrize('label',['Keywords:','Key words:','KEY WORDS:','Index terms—'])
def test_english_label_variants(tmp_path,label):
    found=findings(paper(tmp_path,english=(label+' machine learning; document analysis',)))
    assert len(found)==1 and found[0]['message']==MESSAGE.format('英文',2)

def test_wrapped_english_final_period_is_included(tmp_path):
    assert findings(paper(tmp_path,english=('Keywords: machine learning; document analysis;', 'academic review.')))==[]


@pytest.mark.parametrize('count', [2, 4, 9])
def test_wrap_returns_to_body_left_margin_after_indented_english_keyword_label(count):
    from test_display_math_period_scope import native_ir

    terms = ['machine learning', 'document analysis', 'academic review', 'quality control',
             'source matching', 'search evaluation', 'author review', 'layout recognition',
             'text arrangement'][:count]
    rows = [
        ('This study evaluates methods for document review and source retrieval.', [80, 150, 440, 166], 1),
        ('KEY WORDS: ' + '; '.join(terms[:2]) + (';' if count > 2 else ''), [104, 669, 519, 685], 2),
    ]
    if count > 2:
        rows.append(('; '.join(terms[2:5]), [80, 700, 519, 716], 3))
    if count > 5:
        rows.append(('; ' + '; '.join(terms[5:]), [80, 731, 519, 747], 4))
    result = detect_ir(native_ir(rows), [36])['36']
    assert result['status'] == 'completed'
    assert [f['message'] for f in result['findings']] == ([MESSAGE.format('英文', count)] if count in (2, 9) else [])

def test_label_on_its_own_line_is_not_counted_as_a_term(tmp_path):
    found=findings(paper(tmp_path,english=('Keywords', 'machine learning; document analysis')))
    assert len(found)==1 and found[0]['message']==MESSAGE.format('英文',2)

def test_english_only_paper_is_supported(tmp_path):
    found=findings(paper(tmp_path,chinese=None,english=('Keywords: machine learning; document analysis',)))
    assert len(found)==1 and found[0]['location']['page_number']==1

def test_body_keyword_mentions_are_excluded(tmp_path):
    assert findings(paper(tmp_path,body_keywords='Keywords: two; terms'))==[]

def test_multiword_english_terms_are_not_split_on_spaces(tmp_path):
    found=findings(paper(tmp_path,english=('Keywords: large language model; natural language processing',)))
    assert len(found)==1 and found[0]['message']==MESSAGE.format('英文',2)


def test_compact_scientific_comma_does_not_increase_english_keyword_count(tmp_path):
    found = findings(paper(tmp_path, english=('Keywords: chiral compounds; P,N ligands',)))
    assert [item['message'] for item in found] == [MESSAGE.format('英文', 2)]


def test_keyword_level_prose_is_not_a_keyword_label(tmp_path):
    from paper_compiler.local_checks import _keyword_terms
    assert _keyword_terms('It introduces a benchmark with domain instructions and\nkeyword-level annotations, prompting, decoding, evaluation.') is None
    ir=paper(tmp_path,english=('keyword-level annotations, prompting, decoding, evaluation,',
                              'robustness, alignment, performance, accuracy, precision.',
                              'Keywords: machine learning; document analysis; review'))
    assert findings(ir)==[]


def test_english_label_in_merged_abstract_keeps_final_continuation(tmp_path):
    from paper_compiler.local_checks import _keyword_block, _keyword_terms
    ir=paper(tmp_path,english=('Keywords: machine learning; document analysis;', 'academic review.'))
    node=next(n for n in ir['nodes'] if (n['text'] or '').startswith('Keywords:'))
    node['text']='This abstract explains the study.\n'+node['text']
    assert len(_keyword_terms(_keyword_block(ir,node)['text']))==3


@pytest.mark.parametrize('label',['Keywords -','Key words -','Index terms -','Keywords-'])
def test_dash_heading_with_a_list_on_the_next_line(tmp_path,label):
    assert findings(paper(tmp_path,english=(label, 'machine learning; document analysis; review')))==[]


@pytest.mark.parametrize('chinese_count,english_count',[(3,2),(2,3),(2,2),(3,3),(0,3),(0,2),(3,0),(0,0)])
def test_both_languages_in_one_native_paragraph_are_counted_separately(tmp_path,chinese_count,english_count):
    zh='关键词：'+'；'.join(['软件','分析','检测'][:chinese_count])
    en='Keywords: '+'; '.join(['software','analysis','review'][:english_count])
    ir=paper(tmp_path,chinese=None,english=(zh,en),continuation_x=60)
    assert any(zh in (n['text'] or '') and en in (n['text'] or '') for n in ir['nodes'])
    found=findings(ir)
    assert [f['message'] for f in found]==[MESSAGE.format(lang,n) for lang,n in [('中文',chinese_count),('英文',english_count)] if n<3]


@pytest.mark.parametrize('count', [2, 5])
def test_count_reads_values_positioned_to_the_right_of_keyword_label(tmp_path, count):
    path = tmp_path / 'positioned-keywords.pdf'
    values = ['document planning', 'structure analysis', 'source matching', 'review', 'evaluation'][:count]
    with pymupdf.open() as doc:
        page = doc.new_page(width=600, height=800)
        page.insert_text((80, 90), 'Abstract', fontsize=18)
        page.insert_text((80, 140), 'This study describes a method for document review.', fontsize=12)
        page.insert_text((80, 210), 'Key words:', fontname='hebo', fontsize=12)
        page.insert_text((160, 210), '; '.join(values[:-1]) + ';', fontsize=12)
        page.insert_text((80, 230), values[-1], fontsize=12)
        doc.save(path)

    ir = _build_source_tree(path, include_citations=False)
    result = detect_ir(ir, [36])['36']
    assert result['status'] == 'completed'
    assert [finding['message'] for finding in result['findings']] == ([MESSAGE.format('英文', 2)] if count == 2 else [])


@pytest.mark.parametrize('count', [2, 4])
def test_native_abstract_with_a_misspelled_title_keeps_keyword_continuation(tmp_path, count):
    from scripts.check_paper_document import check_document
    from test_paper_structure_compilation import thesis
    from fast_local_detector import run

    path = tmp_path / 'abstract-with-misspelled-title.pdf'
    prose = ('This study compares document analysis methods, evaluates the effect on source retrieval, '
             'and reports the measured accuracy over independent samples. ') * 7
    with pymupdf.open(thesis(tmp_path, missing='Abstract')) as doc:
        first = doc.new_page(pno=2)
        assert first.insert_textbox((70, 174, 525, 205), 'ABSTRCT',
                                    fontsize=16, align=pymupdf.TEXT_ALIGN_CENTER) >= 0
        assert first.insert_textbox((80, 225, 520, 747), prose, fontsize=14) >= 0
        second = doc.new_page(pno=3)
        assert second.insert_textbox((80, 85, 520, 160), prose[:150], fontsize=14) >= 0
        second.insert_text((80, 195), 'KEY WORDS: Document indexing, Source matching' + (',' if count == 4 else ''),
                           fontsize=14)
        if count == 4:
            second.insert_text((80, 220), 'Layout analysis, Evidence retrieval', fontsize=14)
        doc.save(path)

    admission = check_document(path)
    assert admission['stage'] == 'complete'
    assert admission['structure']['abstract_sections']['英文摘要']['page_number'] == 3
    result = run(path, [36], allow_incomplete_structure=True)['rules']['36']
    assert result['status'] == 'completed'
    assert [finding['message'] for finding in result['findings'] if finding['message'].startswith('英文')] == (
        [MESSAGE.format('英文', 2)] if count == 2 else [])


def test_misspelled_abstract_heading_in_body_cannot_supply_an_abstract(tmp_path):
    from scripts.check_paper_document import check_document
    from test_paper_structure_compilation import thesis

    path = tmp_path / 'body-section.pdf'
    with pymupdf.open(thesis(tmp_path, missing='Abstract')) as doc:
        page = doc.new_page(pno=6)
        assert page.insert_textbox((70, 174, 525, 205), 'ABSTRCT',
                                   fontsize=16, align=pymupdf.TEXT_ALIGN_CENTER) >= 0
        prose = ('This study describes and evaluates a document analysis method against a comparable baseline. ') * 10
        assert page.insert_textbox((80, 225, 520, 600), prose, fontsize=14) >= 0
        page.insert_text((80, 648), 'Keywords: document indexing, source matching', fontsize=14)
        doc.save(path)
    admission = check_document(path)
    assert '英文摘要' in admission['structure']['missing_sections']


@pytest.mark.parametrize("continuation", [True, False])
def test_keyword_wrap_reassembles_justified_native_heading_fragments(continuation):
    from test_display_math_period_scope import native_ir

    native_rows = [
        ("This study examines the structure of complex documents.", [90, 150, 490, 165], 1),
        ("KEYWORDS: machine-assisted analysis, automated document", [90, 552, 518, 572], 2),
    ]
    if continuation:
        native_rows.extend([
            ("review,", [90, 577, 131, 597], 3),
            ("quality", [145, 577, 200, 597], 3),
            ("control,", [214, 577, 269, 597], 3),
            ("proof", [283, 577, 322, 597], 3),
            ("verification and evaluation", [335, 577, 518, 597], 3),
            ("methods", [90, 602, 147, 622], 4),
        ])
    ir = native_ir(native_rows)
    for node in ir["nodes"]:
        if any(span.get("bbox", [0, 0])[1] >= 552 for span in node["provenance"]):
            node["kind"] = "Heading"
    assert [finding["message"] for finding in findings(ir)] == (
        [] if continuation else [MESSAGE.format("英文", 2)])
