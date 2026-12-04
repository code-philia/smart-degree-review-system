"""An explicit scaled simulation count is a single source-backed quantity."""
import pytest

import numeric_consistency as n
from test_numeric_consistency import fixture


@pytest.mark.parametrize('source, expected, written', [
    ('以5 万次蒙特卡洛模拟复核。', '50000', '5 万次'),
    ('模拟次数5\n万次，随机种子固定。', '50000', '5\n万次'),
    ('比较3千次随机抽样。', '3000', '3千次'),
])
def test_scaling_simulation_runs_preserves_exact_pdf_source(source, expected, written):
    candidates, excluded = n.numeric_candidates(source)
    assert n.numeric_values(source) == {expected}
    assert [(row['value'], row['unit']) for row in candidates] == [(expected, '次')]
    candidate, = candidates
    assert candidate['source_text'] == source[candidate['start']:candidate['end']] == written
    assert excluded == []


def test_simulation_count_scaling_does_not_rewrite_other_counts_or_results():
    text = '模拟预测后，累计记录5 万次用户点击，按期率达到87.7%。'
    assert n.numeric_values(text) == {'5', '87.7'}
    candidates, _ = n.numeric_candidates(text)
    assert {candidate['value'] for candidate in candidates} == {'87.7'}
    assert n.numeric_values('模型结果提高5 倍。') == {'5'}


def test_scaled_count_accepts_the_equivalent_declaration_and_rejects_bare_five():
    ir, _, structure = fixture()
    model = n.source_model(ir)
    source = '以5 万次蒙特卡洛模拟复核'
    context = n.structure_context({'chinese_abstract': '本文提出融合模型。' + source + '。'}, model)
    declaration = structure['declarations'][0]
    declaration.update(text=source, abstract_span_id='a2', metric='模拟次数', number='50000',
                       unit='次', condition='蒙特卡洛模拟')
    assert n.validate_structure(structure, context, model)
    declaration['number'] = '5'
    with pytest.raises(n.ContractError, match='numeric value not grounded'):
        n.validate_structure(structure, context, model)


def test_verifier_target_includes_the_actual_scaled_quantity_source_range():
    text = '本文以5 万次蒙特卡洛模拟复核。'
    target = n.verification_target({'number': '50000', 'text': text, 'unit': '次'})
    start = text.index('5')
    assert target['source_numbers'] == [{'text': '5 万次', 'start': start, 'end': start + 4}]


@pytest.mark.parametrize('projected', ['拟采用', '下一阶段拟进行'])
def test_retrieval_prefers_native_reported_run_count_in_the_mapped_chapter(projected):
    def paragraph(source_id, section, page, text, *, native=True):
        return {
            'block_id': source_id, 'source_node_id': source_id, 'section_id': section,
            'block_type': 'Paragraph', 'page': page, 'text': text,
            'provenance': [{'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1,
                            'bbox': [10, 10, 150, 30]}] if native else [],
        }

    sections = {
        'main': {'title': '第四章 应用验证', 'parent_id': None},
        'trial': {'title': '4.1 数据对照', 'parent_id': 'main'},
        'monte-carlo': {'title': '4.2 应用效果分析', 'parent_id': 'main'},
        'other': {'title': '第五章 其他实验', 'parent_id': None},
        'other-trial': {'title': '5.1 其他实验', 'parent_id': 'other'},
    }
    model = {
        'sections': {sid: {**section, 'section_id': sid} for sid, section in sections.items()}, 'blocks': [
            paragraph('wrong-count', 'trial', 57, '蒙特卡洛模拟次数4 万次，随机种子固定。'),
            paragraph('hypothesis', 'trial', 59, projected + '5 万次蒙特卡洛模拟，等待验证。'),
            paragraph('derived-only', 'trial', 60, '模拟次数5 万次。', native=False),
            paragraph('body-witness', 'monte-carlo', 78, '模拟次数5 万次，随机种子固定。'),
            paragraph('foreign-chapter', 'other-trial', 98, '模拟次数5 万次，随机种子固定。'),
        ], 'tables': [],
    }
    declaration = {'id': 'd1', 'metric': '蒙特卡洛模拟次数', 'number': '50000',
                   'unit': '次', 'text': '本文以5 万次蒙特卡洛模拟复核。'}
    mapping = {'declaration_id': 'd1', 'chapter_id': 'main',
               'experiment_section_ids': ['trial', 'monte-carlo'],
               'contribution_scope': {'version': 'source-grounded-child-methods/1.0',
                                      'experiment_section_ids': ['other-trial']}}
    candidates, _ = n.retrieve_candidates([declaration], [mapping], model, top_k=1)
    assert [row['source_node_id'] for row in candidates if row['is_primary']] == ['body-witness']
    assert [row['source_node_id'] for row in candidates if any(
        signal['kind'] == 'reported_simulation_run_count' for signal in row['matched_signals'])
    ] == ['body-witness']
