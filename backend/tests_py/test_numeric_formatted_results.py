"""Regression cases for formatted sample sizes and classification scores."""
import pytest

import numeric_consistency as n


@pytest.mark.parametrize(('text','values'), [
    ('基于45,228 个应用样本构建实验数据，形成包含5,745 个正样本和5,745 个良性样本的平衡数据集。', ['45228','5745','5745']),
    ('双盲复核得到 Cohen’s 𝜅系数为0.993。', ['0.993']),
    ('在1.0B 训练预算下，宏平均F1 值为0.987，F1 下降0.007；对照组为0.579和0.591。', ['0.987','0.007','0.579','0.591']),
    ('Macro-F1 was 0.987 and Cohen\'s kappa was 0.993.', ['0.987','0.993']),
    ('采用 F1Model、Cohen2024 和数据集编号45,228。', []),
])
def test_candidate_values_are_source_backed(text, values):
    candidates, _ = n.numeric_candidates(text)
    assert [c['value'] for c in candidates] == values
    for c in candidates:
        assert n.numeric_values(text[c['start']:c['end']]) == {c['value']}


def test_grouped_value_preserves_exact_source_and_rejects_partial_matches():
    text = '共45,228个样本和5,745个对照。'
    assert n.numeric_values(text) == {'45228','5745'}
    for number in ['45228','45,228']:
        target = n.verification_target({'text':text,'number':number})
        assert [s['text'] for s in target['source_numbers']] == ['45,228']
    for fragment in ['45','228']:
        with pytest.raises(n.ContractError):
            n.verification_target({'text':text,'number':fragment})
    assert n.numeric_values('取值为0.579,0.591或1, 2。') == {'0.579','0.591','1','2'}

@pytest.mark.parametrize(('metric', 'declaration', 'source'), [
    ('正样本数量', '选取2,481个阳性样本', '从原始集合中选取2,481个阳性样本。'),
    ('样本数量', '基于12,384个实际应用', '在全部12,384 个移动应用上进行分组。'),
    ('良性样本数量', '选取2,481个良性样本', '从良性应用池选取2,481 个应用作为负样本。'),
    ('sample count', '2,481 positive samples', 'We selected 2,481 positive samples.'),
])
def test_sample_count_evidence_outranks_a_number_in_an_unrelated_context(metric, declaration, source):
    claim = {'metric': metric, 'number': '2481' if '2,481' in declaration else '12384', 'text': declaration}
    def signals(text):
        return n.retrieval_signals(claim, {'text': text, 'block_type': 'Paragraph'})
    _, matched = signals(source)
    assert 'sample_count' in [s['kind'] for s in matched]
    # A contradictory population must still reach the verifier.
    changed = source.replace('2,481', '2,491').replace('12,384', '12,394')
    assert signals(source)[0] > signals(changed)[0] > signals('记录编号为' + claim['number'] + '。')[0]
    assert 'sample_count' not in [s['kind'] for s in signals('用时2,481毫秒，见样本编号。')[1]]
