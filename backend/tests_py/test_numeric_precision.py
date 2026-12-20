import copy

from test_numeric_consistency import fixture, n, valid_output


def test_setup_numbers_next_to_accuracy_are_not_results():
    text = '模型准确率在4-NPA体系（25次预\n算）中保留16\n维特征后达到90%。'
    candidates, excluded = n.numeric_candidates(text)
    assert [t['value'] for t in candidates] == ['90']
    assert {t['value'] for t in excluded} == {'4', '25', '16'}


def test_equal_percentages_require_distinct_aligned_conditions():
    ir, _, _ = fixture()
    text = '在甲、乙与丙的成功率分别达到100.0%、100.0%与53.2%。'
    context = n.structure_context({'chinese_abstract': text}, n.source_model(ir))
    rows = [{'abstract_span_id': 'a1', 'text': text, 'number': value, 'condition': label}
            for label, value in zip('甲乙丙', ['100.0', '100.0', '53.2'])]
    assert not n._missing_percentage_occurrences(rows, context)
    for wrong in ('甲', '丙', ''):
        rows[1]['condition'] = wrong
        missing = n._missing_percentage_occurrences(rows, context)
        assert [t['start'] for t in missing] == [text.rindex('100.0')]


def test_partial_coverage_keeps_only_the_verified_conflict():
    ir, facts, structure = fixture()
    facts['chinese_abstract'] = ('本文提出融合模型，在数据集A准确率92.5%。'
                                 '准确率在7批共50组主工况及35个主动新增工况下测得。'
                                 '甲、乙与丙的成功率分别达到100.0%、100.0%与53.2%。')
    candidates, _ = n.retrieve_candidates(structure['declarations'], structure['mappings'], n.source_model(ir))
    evidence = next(row for row in candidates if '89.3%' in row['text'])

    def request(messages, *, compact=False):
        prompt = messages[-1]['content']
        if '你是 numeric_verifier' in prompt:
            return valid_output(evidence), {}
        assert '你是 structure_locator' in prompt
        return copy.deepcopy(structure), {}

    result = n.run_numeric(ir, facts, request)
    assert result['execution_status'] == 'completed'
    assert result['outcome'] == 'issues_found'
    assert [f['severity'] for f in result['findings']] == ['warning']
    assert [d['id'] for d in result['params']['declarations']] == ['d1']
    assert 'incomplete_coverage' not in result['params']
    assert not result['params']['coverage']['complete']
    assert sorted(t['value'] for t in result['params']['skipped_candidates']) == [
        '100', '100', '35', '50', '53.2', '7']
