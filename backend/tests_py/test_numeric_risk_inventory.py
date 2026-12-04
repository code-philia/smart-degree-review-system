import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import numeric_consistency as numeric


RISK_IDENTIFICATION = (
    '本研究采用工作风险分解法，拆解企业供应链5大环节、44个\n'
    '最小作业单元与6大类风险，经交叉识别后形成包含57项核心风险的标准化清单。'
)


def test_risk_inventory_admits_only_the_observed_count_and_preserves_source_offsets():
    admitted, excluded = numeric.numeric_candidates(RISK_IDENTIFICATION)
    assert [(row['value'], row['unit'], RISK_IDENTIFICATION[row['start']:row['end']])
            for row in admitted] == [('57', '项', '57')]
    assert {(row['value'], row['reason']) for row in excluded} == {
        (value, 'method_decomposition_scope') for value in ('5', '44', '6')
    }


def test_risk_locator_drops_proven_setup_rows_and_keeps_the_result():
    admitted, excluded = numeric.numeric_candidates(RISK_IDENTIFICATION)
    source = numeric.abstract_spans(RISK_IDENTIFICATION)[0]
    context = {'abstract': RISK_IDENTIFICATION, 'abstract_spans': [source],
               'numeric_candidates': admitted, 'excluded_numeric_tokens': excluded}
    declarations = [
        {'id': row_id, 'abstract_span_id': source['id'], 'number': value, 'unit': unit,
         'metric': metric, 'text': source['text'], 'condition': ''}
        for row_id, value, unit, metric in (
            ('d1', '5', '个', '环节数'), ('d2', '44', '个', '最小作业单元数'),
            ('d3', '6', '类', '风险类别数'), ('d4', '57', '项', '核心风险项数'),
            ('d5', '44', '个', '事故数量'),
        )
    ]
    structure = {'declarations': declarations,
                 'mappings': [{'declaration_id': row['id']} for row in declarations]}
    result, removals = numeric.prune_non_numeric_declarations(structure, context)
    assert [row['id'] for row in result['declarations']] == ['d4', 'd5']
    assert [row['declaration_id'] for row in result['mappings']] == ['d4', 'd5']
    assert {row['declaration_id'] for row in removals} == {'d1', 'd2', 'd3'}
    assert len(structure['declarations']) == 5


def test_hypothetical_risk_inventory_is_not_an_observed_count():
    assert not numeric.numeric_candidates('预计经交叉识别后形成包含57项核心风险的标准化清单。')[0]
    assert not numeric.numeric_candidates('预计，经交叉识别后形成包含57项核心风险的标准化清单。')[0]
