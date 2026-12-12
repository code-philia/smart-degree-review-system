import pymupdf
import pytest
from unittest.mock import patch
import run_bilingual_semantic_lint as lint
from paper_compiler.frontend import _build_source_tree
from paper_compiler.timeout_recovery import ReadTimeoutExhausted

def image():
    with pymupdf.open() as doc:
        p=doc.new_page(width=600,height=800)
        p.insert_text((60,100),'Scanned paper page')
        return p.get_pixmap().tobytes('png')

def make_ir(tmp_path, native=False):
    path=tmp_path/'input.pdf'
    with pymupdf.open() as doc:
        if native:
            p=doc.new_page(width=600,height=800)
            p.insert_text((60,80),'Chapter 1 Introduction',fontsize=18)
            p.insert_text((60,130),'实验使用该方法分祈数据。',fontname='china-s',fontsize=12)
        p=doc.new_page(width=600,height=800)
        p.insert_image(p.rect,stream=image())
        p.insert_text((60,130),'扫描误识别多轮对活场景。',fontname='china-s',fontsize=12,render_mode=3)
        doc.save(path)
    return _build_source_tree(path,include_citations=False)

def test_all_scanned_pages_make_no_model_or_ocr_requests(tmp_path):
    ir=make_ir(tmp_path)
    with patch.object(lint,'request_json',side_effect=AssertionError('scan must not reach model')) as model, \
         patch.object(pymupdf.Page,'get_textpage_ocr',side_effect=AssertionError('OCR forbidden')):
        result=lint.run_typo_rule_from_ir(ir,max_workers=1)
    assert model.call_count==0
    assert result['outcome']=='inconclusive'
    assert result['findings']==[]
    assert result['params']['native_text_scope']['coverage']=='none'

def test_absent_pdf_provenance_makes_no_model_requests():
    ir={'nodes':[{'id':'body','kind':'Body','children':['p']},
                 {'id':'p','kind':'Paragraph','text':'没有PDF来源的疑似对活文字。','children':[]} ]}
    with patch.object(lint,'request_json',return_value=({'errors':[]},{'input_tokens':1,'output_tokens':1})) as model:
        result=lint.run_typo_rule_from_ir(ir,max_workers=1)
    assert model.call_count==0
    assert result['outcome']=='inconclusive'

def test_native_typo_is_detected_while_adjacent_scan_stays_out(tmp_path):
    ir=make_ir(tmp_path,native=True)
    requests=[]
    def respond(messages,**kwargs):
        prompt=messages[0]['content'];requests.append(prompt)
        assert '对活' not in prompt
        if '候选复核器' in prompt:
            return {'accepted':True,'reason':'分析数据中的分析是固定搭配'}, {'input_tokens':1,'output_tokens':1}
        return {'errors':[{'original':'祈','corrected':'析','context':'实验使用该方法分祈数据。','reason':'分析数据的析字误写为祈'}]}, {'input_tokens':1,'output_tokens':1}
    with patch.object(lint,'request_json',side_effect=respond), \
         patch.object(pymupdf.Page,'get_textpage_ocr',side_effect=AssertionError('OCR forbidden')):
        result=lint.run_typo_rule_from_ir(ir,max_workers=1)
    assert requests
    assert [f['message'] for f in result['findings']]==['疑似错别字：祈']
    assert result['findings'][0]['location']['page_number']==1
    assert result['params']['native_text_scope']['scanned_pages']==[2]


def wrapped_native_ir(tmp_path, lines):
    path = tmp_path / 'wrapped.pdf'
    with pymupdf.open() as doc:
        page = doc.new_page(width=850, height=800)
        page.insert_text((60, 80), 'Chapter 1 Introduction', fontsize=18)
        for index, line in enumerate(lines):
            page.insert_text((60, 130 + 20 * index), line, fontname='china-s', fontsize=12)
        doc.save(path)
    return _build_source_tree(path, include_citations=False)


@pytest.mark.parametrize(('line_start', 'suggestion', 'expected'), [
    ('作', '动', []),
    ('做', '作', ['作']),
])
@pytest.mark.parametrize('reference_predicate', ['中的监测条件同时检查', '列示监测条件并记录',
                                                '进一步给出了每个验收环节所记录的各次采样值和复检项目，并以动'])
def test_typo_reads_a_wrapped_word_after_a_body_reference_misclassified_as_a_caption(
        tmp_path, monkeypatch, line_start, suggestion, expected, reference_predicate):
    previous = (f'表3-2 {reference_predicate}' if reference_predicate.endswith('动')
                else f'表3-2 {reference_predicate}采样频次和复核阈值是否符合标准。动')
    quote = f'{line_start}序列匹配率根据采集数据与参考记录的实际重合情况分别计算并汇总。'
    suffix = []
    if reference_predicate.endswith('动'):
        quote = quote.rstrip('。')
        suffix = ['并分别记录各项标准的变化。']
    caption = '表3-3 监测数据汇总'
    ir = wrapped_native_ir(tmp_path, [previous, quote, *suffix, caption])
    assert any(node['kind'] == 'Caption' and node['text'] == previous for node in ir['nodes'])
    discovery = []

    def respond(messages, *, response_contract):
        usage = {'input_tokens': 1, 'output_tokens': 1}
        reason = f'原文中的“{line_start}”应为“{suggestion}”，构成“动作序列匹配率”。'
        if response_contract == 'typo-review':
            return {'accepted': True, 'reason': reason}, usage
        discovery.append(messages[0]['content'])
        return {'errors': [{'original': line_start, 'corrected': suggestion, 'context': quote,
                            'reason': reason}]}, usage

    monkeypatch.setattr(lint, 'request_json', respond)
    result = lint.run_typo_rule_from_ir(ir, max_workers=1)
    assert any(previous + quote in prompt for prompt in discovery)
    assert all(caption not in prompt for prompt in discovery)
    assert result['execution_status'] == 'completed'
    assert [finding['suggestion'] for finding in result['findings']] == expected


def test_a_claimed_full_word_must_be_produced_at_the_reported_glyph():
    reason = '“作”应为“动”，构成“动作序列”。'
    assert not lint.typo_reason_matches_replacement(reason, '动作序列', 1, '动')
    assert lint.typo_reason_matches_replacement(reason, '作作序列', 0, '动')


def test_a_quoted_phrase_in_the_reason_must_cover_the_actual_edited_glyph():
    assert not lint.typo_reason_matches_replacement(
        '此处应为“按30°分组”', '仍然按30°分组。', 1, '按')
    assert lint.typo_reason_matches_replacement(
        '此处应为“按30°分组”', '应照30°分组。', 1, '按')
    assert not lint.typo_reason_matches_replacement(
        '“得以”不正确，此处应为“以”', '该工艺使设备得以正常运行。', 6, '以')


@pytest.mark.parametrize(('marker', 'author', 'bibliography_author', 'expected'), [
    ('1', '陆晓炜', '陆晓炜', []),
    ('1', '陆晓炜', '陆晓伟', ['伟']),
    ('2', '陆晓炜', '陆晓伟', []),
])
def test_attached_numeric_reference_proves_author_spelling_without_targeting_bibliography(
        tmp_path, monkeypatch, marker, author, bibliography_author, expected):
    file = tmp_path / 'citation.pdf'
    with pymupdf.open() as doc:
        page = doc.new_page(width=680, height=800)
        page.insert_text((60, 80), 'Chapter 1 Introduction', fontsize=18)
        page.insert_text((60, 130), '李明验证了方法的新用途。以此为基础，陆', fontname='china-s', fontsize=12)
        cited_sentence = f'{author}[{marker}]完善了试验装置。'
        page.insert_text((60, 150), cited_sentence[1:], fontname='china-s', fontsize=12)
        page = doc.new_page(width=680, height=800)
        page.insert_text((60, 80), '参考文献', fontname='china-s', fontsize=18)
        page.insert_text((60, 130), f'[1] {bibliography_author}. 特定载荷下的仪器研究[J]. 试验技术, 2018.',
                         fontname='china-s', fontsize=12)
        page.insert_text((60, 150), '[2] 冯永佳. 电动机技术[J]. 实验力学, 2020.',
                         fontname='china-s', fontsize=12)
        doc.save(file)
    ir = _build_source_tree(file, include_citations=False)
    prompts = []

    def respond(messages, *, response_contract):
        prompt = messages[0]['content']
        prompts.append(prompt)
        usage = {'input_tokens': 1, 'output_tokens': 1}
        if response_contract == 'typo-review':
            return {'accepted': True, 'reason': '按所引文献中的作者姓名核对。'}, usage
        return {'errors': [{'original': '炜', 'corrected': '伟', 'context': cited_sentence,
                            'reason': '作者姓名用字有误。'}]}, usage

    monkeypatch.setattr(lint, 'request_json', respond)
    result = lint.run_typo_rule_from_ir(ir, max_workers=1)
    assert result['execution_status'] == 'completed'
    assert [finding['suggestion'] for finding in result['findings']] == expected
    assert all('特定载荷下的仪器研究' not in prompt and '冯永佳' not in prompt for prompt in prompts)
    if expected:
        assert any(bibliography_author in prompt for prompt in prompts if '候选复核器' in prompt)


@pytest.mark.parametrize(("actual", "proposal", "expected"), [
    ("导纳谱", "导向谱", []),
    ("导钠谱", "导纳谱", ["纳"]),
])
def test_repeated_technical_term_needs_matching_evidence_for_a_spelling_change(
        tmp_path, monkeypatch, actual, proposal, expected):
    sentence = f"测试记录中的交流{actual}显示低频峰值。"
    ir = wrapped_native_ir(tmp_path, [
        f"研究使用交流{actual}确定材料表面损耗。",
        sentence,
        "对照仪器另行记录阻抗谱，也标出了直流和交流导纳谱。",
    ] if expected else [
        f"研究使用交流{actual}确定材料表面损耗。",
        sentence,
        "对照仪器另外记录导向参数。",
    ])

    def respond(messages, *, response_contract):
        usage = {"input_tokens": 1, "output_tokens": 1}
        if response_contract == "typo-review":
            assert f"交流{actual}" in messages[0]["content"]
            return {"accepted": True, "reason": "根据该句和同文用字复核。"}, usage
        return {"errors": [{"original": actual, "corrected": proposal, "context": sentence,
                            "reason": f"“{actual}”不是规范术语，此处应为“{proposal}”。"}]}, usage

    monkeypatch.setattr(lint, "request_json", respond)
    result = lint.run_typo_rule_from_ir(ir, max_workers=1)
    assert result["execution_status"] == "completed"
    assert [finding["suggestion"] for finding in result["findings"]] == expected


@pytest.mark.parametrize(("distinct_figures", "native_captions", "expected"), [
    (True, True, []),
    (False, True, ["向"]),
    (True, False, ["向"]),
])
def test_repeated_numbered_native_titles_refute_a_term_dismissal_even_with_both_spellings(
        tmp_path, monkeypatch, distinct_figures, native_captions, expected):
    path = tmp_path / "technical-term.pdf"
    quote = "测试记录中的交流导纳谱显示低频峰值。"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=680, height=800)
        page.insert_text((60, 80), "Chapter 1 Introduction", fontsize=18)
        for index, line in enumerate(["研究使用交流导纳谱确定材料表面损耗。", quote,
                                      "对照仪器也记录了导向谱。"]):
            page.insert_text((60, 130 + index * 20), line, fontname="china-s", fontsize=12)
        for index, qualifier in enumerate(["升温时的", "降温时的"]):
            page = pdf.new_page(width=680, height=800)
            page.insert_image((100, 130, 580, 380), stream=image(), keep_proportion=False)
            label = index + 1 if distinct_figures else 1
            page.insert_text((220, 403), f"图 1.{label}  {qualifier}液体导纳谱", fontname="china-s", fontsize=10,
                             render_mode=0 if native_captions else 3)
        pdf.save(path)
    ir = _build_source_tree(path, include_citations=False)

    def respond(messages, *, response_contract):
        usage = {"input_tokens": 1, "output_tokens": 1}
        if response_contract == "typo-review":
            return {"accepted": True, "reason": "根据该句和同文用字复核。"}, usage
        candidate = {"original": "纳", "corrected": "向", "context": quote,
                     "reason": "“导纳谱”非固定术语，此处应为“导向谱”"}
        return {"errors": [candidate] if quote in messages[0]["content"] else []}, usage

    monkeypatch.setattr(lint, "request_json", respond)
    result = lint.run_typo_rule_from_ir(ir, max_workers=1)
    assert result["execution_status"] == "completed"
    assert [finding["suggestion"] for finding in result["findings"]] == expected


@pytest.mark.parametrize('path', ['direct', 'timeout_recovery', 'chunk_boundary', 'field_repair'])
def test_verifier_reads_across_native_pdf_wrap_for_short_model_quote(tmp_path, monkeypatch, path):
    previous = '先记录现有资料。然后仔细核验。完成从行动协'
    quote = '作到精神照拂的层层递进。'
    prefix = ['这' * 60] * 19 + ['笔' * 17] if path == 'chunk_boundary' else []
    ir = wrapped_native_ir(tmp_path, [*prefix, previous, quote])
    checked = []
    scanned = []

    def respond(messages, *, response_contract):
        prompt = messages[0]['content']
        usage = {'input_tokens': 1, 'output_tokens': 1}
        if response_contract == 'typo-discovery':
            scanned.append(prompt)
            if path == 'timeout_recovery' and previous + quote in prompt:
                raise ReadTimeoutExhausted('simulated discovery timeout')
            correction = '作到' if path == 'field_repair' else '做到'
            rows = [{'original': '作到', 'corrected': correction, 'context': quote,
                     'reason': '作到应为做到'}] if quote in prompt else []
            return {'errors': rows}, usage
        checked.append(prompt)
        if response_contract == 'typo-fields':
            if '完成从行动协作到精神照拂' in prompt:
                return {'accepted': False, 'reason': '作属于跨行的协作一词'}, usage
            return {'accepted': True, 'original': '作', 'corrected': '做', 'reason': '作到应为做到'}, usage
        accepted = '完成从行动协【作】到精神照拂' not in prompt
        return {'accepted': accepted, 'reason': '核对完整词语及其前后内容'}, usage

    monkeypatch.setattr(lint, 'request_json', respond)
    result = lint.run_typo_rule_from_ir(ir, max_workers=1)
    assert len(checked) == 1
    assert result['execution_status'] == 'completed'
    assert result['findings'] == []
    if path == 'chunk_boundary':
        assert result['params']['chunk_count'] == 2
        assert all(previous + quote in prompt for prompt in scanned)
    if path == 'timeout_recovery':
        assert result['params']['timeout_split_chunk_indices'] == [0]


@pytest.mark.parametrize(('first_line', 'second_line', 'suggestion', 'reason_stage', 'expected'), [
    ('先检查仪器状态，再验', '证仪器分辨率是否正常。', '保', 'typo-discovery', []),
    ('先检查仪器状态，再确', '证仪器分辨率满足要求。', '保', 'typo-review', []),
    ('调整设备配置以保', '正仪器运行稳定。', '证', 'typo-discovery', ['证']),
    ('应调整设备配置，', '证证仪器运行稳定。', '保', 'typo-discovery', ['保']),
])
def test_claimed_corrected_word_must_result_from_the_exact_glyph_change(
        tmp_path, monkeypatch, first_line, second_line, suggestion, reason_stage, expected):
    ir = wrapped_native_ir(tmp_path, [first_line, second_line, '随后保证设备在允许温度内运行。'])

    def respond(_messages, *, response_contract):
        usage = {'input_tokens': 1, 'output_tokens': 1}
        reason = f'此处应为“保证”的“{suggestion}”' if response_contract == reason_stage else '固定词语用字'
        if response_contract == 'typo-review':
            return {'accepted': True, 'reason': reason}, usage
        return {'errors': [{'original': second_line[0], 'corrected': suggestion,
                            'context': second_line, 'reason': reason}]}, usage

    monkeypatch.setattr(lint, 'request_json', respond)
    result = lint.run_typo_rule_from_ir(ir, max_workers=1)
    assert result['execution_status'] == 'completed'
    assert [finding['suggestion'] for finding in result['findings']] == expected


@pytest.mark.parametrize(('previous', 'quote', 'original', 'corrected', 'reason', 'accept'), [
    ('有关单位将制定规范。该标', '准将为安全评估提供依据。', '将', '则',
     '“准将”为军衔名称，此处应为“准则”的误写，属于同音字误用。', False),
    ('有关单位将制定规范。该标', '准将为安全评估提供依剧。', '剧', '据',
     '依据的“据”误写为“剧”。', True),
])
def test_verifier_compares_the_actual_single_character_edit_without_discovery_reason(
        tmp_path, monkeypatch, previous, quote, original, corrected, reason, accept):
    ir = wrapped_native_ir(tmp_path, [previous, quote])
    original_sentence = '该标' + quote.replace(original, f'【{original}】', 1)
    revised_sentence = original_sentence.replace(f'【{original}】', f'【{corrected}】', 1)
    reviewed = []

    def respond(messages, *, response_contract):
        usage = {'input_tokens': 1, 'output_tokens': 1}
        if response_contract == 'typo-discovery':
            return {'errors': [{'original': original, 'corrected': corrected,
                                'context': quote, 'reason': reason}]}, usage
        assert response_contract == 'typo-review'
        prompt = messages[0]['content']
        reviewed.append(prompt)
        if not accept and revised_sentence in prompt and reason not in prompt:
            return {'accepted': False, 'reason': '标准是完整词语，将是表示未来的副词。'}, usage
        return {'accepted': True, 'reason': reason}, usage

    monkeypatch.setattr(lint, 'request_json', respond)
    result = lint.run_typo_rule_from_ir(ir, max_workers=1)
    assert result['execution_status'] == 'completed'
    assert [finding['suggestion'] for finding in result['findings']] == ([corrected] if accept else [])
    prompt, = reviewed
    assert original_sentence in prompt
    assert revised_sentence in prompt
    assert reason not in prompt


@pytest.mark.parametrize('has_glyph_geometry', [True, False])
def test_true_typo_keeps_full_line_and_exact_changed_glyph(tmp_path, monkeypatch, has_glyph_geometry):
    quote = '作到按时核验所有采集记录。'
    ir = wrapped_native_ir(tmp_path, ['团队此前重视各方协作。', '记录原工作后，务必 作 到按时核验所有采集记录。'])
    line = next(line for line in ir['layout']['pages'][0]['lines'] if '按时核验' in line['text'])
    expected_glyph = [char for char in line['chars'] if char['text'] == '作'][-1]
    if not has_glyph_geometry:
        del line['chars']

    def respond(messages, *, response_contract):
        usage = {'input_tokens': 1, 'output_tokens': 1}
        if response_contract == 'typo-review':
            accepted = '团队此前重视各方协作。' in messages[0]['content'] and '务必【作】到' in messages[0]['content']
            return {'accepted': accepted, 'reason': '做某事的做是动词'}, usage
        return {'errors': [{'original': '作到', 'corrected': '做到', 'context': quote,
                            'reason': '此处表示达到要求'}]}, usage

    monkeypatch.setattr(lint, 'request_json', respond)
    result = lint.run_typo_rule_from_ir(ir, max_workers=1)
    assert result['execution_status'] == 'completed'
    finding, = result['findings']
    assert finding['suggestion'] == '做'
    location = finding['location']
    line_rect, = location['rects']
    assert [line_rect[key] for key in ('x1', 'y1', 'x2', 'y2')] == line['bbox']
    assert location['bounding_rect'] == line_rect
    assert finding['anchors'][0]['location'] == location
    assert finding['evidence'][0]['quote'] == quote
    if has_glyph_geometry:
        glyph_rect, = location['character_rects']
        assert [glyph_rect[key] for key in ('x1', 'y1', 'x2', 'y2')] == expected_glyph['bbox']
        assert (glyph_rect['page_number'], glyph_rect['width'], glyph_rect['height']) == (1, 850, 800)
    else:
        assert 'character_rects' not in location
