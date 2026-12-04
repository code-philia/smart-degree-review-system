import numeric_consistency as n
import pytest

from test_numeric_native_range_locator import ranged_source


@pytest.mark.parametrize('native, expected', [
    ('On untreated steel, the egg left a scaly layer (RR = 5).', True),
    ('On untreated steel, the egg left a scaly layer (RR = 3).', True),
    ('On coated steel, the egg left a scaly layer (RR = 5).', False),
    ('On untreated steel, the selected protocol sets the threshold (RR = 5).', False),
])
def test_recover_rating_comparison_from_same_experiment(native, expected):
    structure, _, model, _ = ranged_source('same_measure')
    abstract = '研究采用脱模评级（RR）。完整组观察到RR = 2，涂层试验观察到RR = 4，仍优于裸钢（RR = 5）。'
    context = n.structure_context({'chinese_abstract': abstract}, model)
    span = context['abstract_spans'][1]
    structure['contributions'] = [{'id': 'c1', 'abstract_span_id': span['id'], 'text': span['text']}]
    structure['declarations'] = [{'id': 'd1', 'contribution_id': 'c1', 'abstract_span_id': span['id'],
                                  'number': '4', 'unit': 'level', 'metric': '脱模评级', 'condition': '',
                                  'comparison': 'absolute', 'text': '涂层试验观察到RR = 4'}]
    structure['mappings'] = [{'declaration_id': 'd1', 'chapter_id': 'ch',
                               'experiment_section_ids': ['target'], 'evidence': []}]
    structure['declarations'].insert(0, {**structure['declarations'][0], 'id': 'd2',
                                       'number': '2', 'text': '完整组观察到RR = 2'})
    structure['mappings'].insert(0, {**structure['mappings'][0], 'declaration_id': 'd2',
                                    'experiment_section_ids': ['exp']})
    model['sections']['target']['title'] = '3.1 涂层实验结果'
    candidate = next(block for block in model['blocks'] if block['block_id'] == 'target-result')
    candidate['text'] = native

    recovered = n._recover_native_rating_comparisons(structure, context, model)

    assert bool(recovered) is expected
    if expected:
        declaration = structure['declarations'][-1]
        mapping = structure['mappings'][-1]
        assert declaration['number'] == '5'
        assert declaration['condition'] == '裸钢'
        assert declaration['unit'] == 'level'
        assert mapping['experiment_section_ids'] == ['target']
        assert mapping['evidence'][0]['quote'] == native


def test_rating_scale_and_exposure_cannot_become_scored_results():
    _, _, model, _ = ranged_source('same_measure')
    abstract = ('按文献的1～5级脱模评级（RR）进行试验。'
                '涂层在100次循环内均为RR = 1。100次和200次磨耗后为RR = 4。'
                '对照试验证实涂层耐磨次数可达100次。')
    context = n.structure_context({'chinese_abstract': abstract}, model)
    spans = context['abstract_spans']
    observed = {(row['abstract_span_id'], row['value']) for row in context['numeric_candidates']
                if row.get('role') != 'comparison_condition'}
    assert observed == {(spans[1]['id'], '1'), (spans[2]['id'], '4'), (spans[3]['id'], '100')}
    fake = {'id': 'fake', 'abstract_span_id': spans[1]['id'], 'number': '100',
            'metric': '脱模评级', 'unit': '级', 'text': spans[1]['text']}
    score = {**fake, 'id': 'real', 'number': '1'}
    raw = {'declarations': [fake, score], 'mappings': [{'declaration_id': did} for did in ('fake', 'real')]}
    result, audit = n.prune_non_numeric_declarations(raw, context)
    assert result['declarations'] == [score]
    assert audit[0]['reason'] == 'explicit_rating_context'
