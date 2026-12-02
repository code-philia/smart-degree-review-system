import json


def conflict_answer(messages, options, *, source, targets, target_id, reason, source_quote=None):
    """Model a second reading of the complete target abstract using fixture-owned evidence."""
    assert options == {'response_contract': 'abstract-counterpart', 'target_count': len(targets)}
    packet = json.loads(messages[0]['content'].split('\n')[-1])
    assert packet == {'source_sentence': source, 'target_sentences': targets}
    return dict(relation='contradiction', source_quote=source_quote or source, reason=reason,
                evidence=[dict(target_id=target_id, quote=targets[target_id - 1])])
