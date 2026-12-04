import json

import numeric_consistency as n
import pytest
from test_numeric_consistency import fixture


@pytest.mark.parametrize(('optimization', 'recipe', 'mapped_pages'), [
    ('比较不同摩尔比后，最优摩尔比的Cu-Zn-CAT样品表现更好。', '制备Cu-Zn-CAT试样。', [17]),
    ('相比其它催化样品，Cu-Zn-CAT的选择性更高，说明适宜的Cu掺杂量改善性能。',
     '其中Cu-Zn-CAT对应x=1，Cu/Zn 质量比为5 wt%。', [17, 15]),
    ('相比其它催化样品，Cu-Ni-CAT的选择性更高，说明适宜的Cu掺杂量改善性能。',
     '其中Cu-Zn-CAT对应x=1，Cu/Zn 质量比为5 wt%。', []),
    ('在Cu-Zn-CAT样品实验中测得效率为5 wt%。',
     '其中Cu-Zn-CAT对应x=1，Cu/Zn 质量比为5 wt%。', []),
    ('据前人研究，最优摩尔比的Cu-Zn-CAT样品在比较后表现更好。',
     '其中Cu-Zn-CAT对应x=1，Cu/Zn 质量比为5 wt%。', []),
])
def test_optimum_mass_composition_recovery_uses_own_native_comparison(optimization, recipe, mapped_pages):
    ir, _, _ = fixture()
    model = n.source_model(ir)
    model['navigation'] = {'version': 'native-pdf'}
    for sid, title, text, page in (
        ('prep', '4.1 催化材料制备', recipe, 15),
        ('tested', '4.2 催化性能对比实验', optimization, 17),
    ):
        model['sections'][sid] = {'section_id': sid, 'parent_id': 'ch', 'page': page,
                                  'title': title, 'heading_line_ids': [sid + '-line'],
                                  'heading_node_id': sid + '-heading'}
        model['pages'][page] = {'lines': [{'id': sid + '-line', 'text': title}]}
        for name, kind, content in [('heading', 'Heading', title), ('body', 'Paragraph', text)]:
            node = sid + '-' + name
            model['blocks'].append({'block_id': node, 'source_node_id': node, 'section_id': sid,
                                    'page': page, 'block_type': kind, 'text': content, 'provenance': [
                                        {'kind': 'source', 'source_id': 'pdf', 'page_index': page - 1,
                                         'bbox': [10, 80, 250, 100]},
                                    ]})
    context = n.structure_context({'chinese_abstract': '本文制备Cu-Zn系列样品，最佳Cu/Zn质量比为5 wt%。'}, model)
    initial = {'contributions': [], 'declarations': [], 'mappings': [], 'preconditions': [
        {'id': field, 'passed': True, 'reason': '存在真实实验', 'suggestion': ''} for field in sorted(n.CONDITIONS)]}
    prep_alias = next(alias for alias, sid in context['section_aliases'].items() if sid == 'prep')

    def call(prompt, *, compact):
        packet = json.loads(prompt.split('\n输入：\n', 1)[1])
        if 'evidence_lookup' in packet:
            return {'claims': []}
        return {'claims': [
            {'candidate_id': row['candidate_id'], 'contribution_span_id': row['abstract_span_id'],
             'metric': 'Cu/Zn质量比', 'unit': 'wt%', 'comparison': '最佳',
             'experiment_section_ids': [prep_alias]}
            for row in packet['targets']
        ]}

    recovered, _ = n._recover_uncovered_structure(initial, model, context,
                                                   n._uncovered_structure_candidates([], context), call, None,
                                                   counterpart_abstract=None, whole_body=True)
    assert [entry['page'] for mapping in recovered['mappings'] for entry in mapping['evidence']] == mapped_pages
    if mapped_pages:
        assert recovered['mappings'][0]['experiment_section_ids'] == ['tested']
        assert recovered['declarations'][0]['number'] == '5'
        assert n.validate_structure(recovered, context, model)
