import pytest

import numeric_consistency as n
from test_numeric_consistency import fixture


@pytest.mark.parametrize(('original', 'covered'), [
    ('On steel, chlorosilane (D) had contact-angle hysteresis around 50°. Gel coating (E) had hysteresis '
     'approximately 40°. The methods are named route D and route E.', True),
    ('On steel, chlorosilane (D) had contact-angle hysteresis around 50°. Gel coating (E) had hysteresis '
     'approximately 47°. The methods are named route D and route E.', True),
    ('On steel, chlorosilane (D) had contact-angle hysteresis around 50°. Gel coating (E) had a rolling angle of '
     '40°. The methods are named route D and route E.', False),
    ('On glass, chlorosilane (D) had contact-angle hysteresis around 50°. Gel coating (E) had hysteresis '
     'approximately 40°. The methods are named route D and route E.', False),
])
def test_native_ordered_angle_binds_the_uncovered_result_to_its_own_named_route(original, covered):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'fixture-native'}
    title = '4.2 润湿性实验结果'
    model['sections']['wetting'] = {'section_id': 'wetting', 'parent_id': 'exp', 'page': 17, 'title': title,
                                    'heading_line_ids': ['wetting-line'], 'heading_node_id': 'wetting-heading'}
    model['pages'][17] = {'lines': [{'id': 'wetting-line', 'text': title}]}
    model['blocks'].append({
        'block_id': 'wetting-p', 'source_node_id': 'wetting-p', 'section_id': 'wetting', 'page': 17,
        'block_type': 'Paragraph', 'text': original, 'provenance': [
            {'kind': 'source', 'source_id': 'pdf', 'page_index': 16, 'bbox': [10, 80, 250, 100]},
        ],
    })
    abstract = '氯硅烷涂层（路线D）和凝胶涂层（路线E）在钢上的滞后角分别约为50°和40°。'
    context = n.structure_context({'chinese_abstract': abstract}, model)
    source_declaration = {'id': 'd1', 'abstract_span_id': 'a1', 'contribution_id': 'c1',
                          'metric': '滞后角', 'unit': '°', 'number': '50', 'text': abstract,
                          'comparison': 'absolute', 'condition': '在钢上'}
    complete = {'contributions': [{'id': 'c1', 'abstract_span_id': 'a1', 'text': abstract}],
                'declarations': [source_declaration], 'mappings': [
                    {'declaration_id': 'd1', 'chapter_id': 'ch', 'experiment_section_ids': ['exp']},
                ], 'preconditions': [{'id': key, 'passed': True, 'reason': '存在真实实验', 'suggestion': ''}
                                     for key in sorted(n.CONDITIONS)]}

    actions = n._recover_native_ordered_angles(complete, context, model, None)

    assert bool(actions) == covered
    assert complete['declarations'][0] == source_declaration
    if covered:
        restored = complete['declarations'][1]
        assert restored['number'] == '40' and restored['condition'] == '路线E'
        mapping = complete['mappings'][1]
        assert mapping['experiment_section_ids'] == ['wetting']
        assert original == mapping['evidence'][0]['quote']
