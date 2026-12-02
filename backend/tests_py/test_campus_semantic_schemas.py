import pytest


def response_schema(contract, **kwargs):
    from paper_compiler.semantic_schemas import campus_response_format

    response_format = campus_response_format(contract, **kwargs)
    assert response_format['type'] == 'json_schema'
    settings = response_format['json_schema']
    assert settings['strict'] is True and settings['name']
    return settings['schema']


def closed_object(schema, *fields):
    assert schema['type'] == 'object' and schema['additionalProperties'] is False
    assert set(schema['properties']) == set(schema['required']) == set(fields)
    return schema['properties']


def test_discovery_requires_each_candidate_field_and_keeps_deletion_proposals():
    discovery = closed_object(response_schema('typo-discovery'), 'errors')
    assert discovery['errors']['type'] == 'array'
    fields = closed_object(discovery['errors']['items'], 'original', 'corrected', 'context', 'reason')
    assert all(item == {'type': 'string'} for item in fields.values())


def test_review_requires_boolean_decision_and_reason():
    review = closed_object(response_schema('typo-review'), 'accepted', 'reason')
    assert review == {'accepted': {'type': 'boolean'}, 'reason': {'type': 'string'}}


def test_rejected_fields_need_only_a_reason_and_accepted_fields_require_the_correction():
    alternatives = response_schema('typo-fields')['anyOf']
    branches = {branch['properties']['accepted']['enum'][0]: branch for branch in alternatives}
    assert len(alternatives) == 2 and set(branches) == {False, True}
    for accepted, keys in [(False, ('accepted', 'reason')),
                           (True, ('accepted', 'reason', 'original', 'corrected'))]:
        fields = closed_object(branches[accepted], *keys)
        assert fields['accepted'] == {'type': 'boolean', 'enum': [accepted]}
        assert all(fields[key] == {'type': 'string'} for key in set(keys) - {'accepted'})


def test_alignment_ids_use_the_corresponding_side_of_unequal_length_abstracts():
    directions = closed_object(response_schema('abstract-alignment', alignment_counts=(2, 3)),
                               'from_chinese', 'from_english')
    for name, sources, targets in [('from_chinese', [1, 2], [1, 2, 3]),
                                   ('from_english', [1, 2, 3], [1, 2])]:
        assert directions[name]['type'] == 'array'
        row = closed_object(directions[name]['items'], 'source_id', 'target_ids', 'status')
        assert row['source_id'] == {'type': 'integer', 'enum': sources}
        assert row['target_ids'] == {'type': 'array', 'items': {'type': 'integer', 'enum': targets}}
        assert row['status']['type'] == 'string'
        assert set(row['status']['enum']) == {'matched', 'partial', 'missing', 'conflict'}


@pytest.mark.parametrize('contract, counts', [(None, None), ('unknown', (2, 1)),
                                              ('abstract-alignment', None), ('abstract-alignment', (0, 1))])
def test_other_calls_and_missing_sentence_domains_keep_json_object_mode(contract, counts):
    from paper_compiler.semantic_schemas import campus_response_format

    assert campus_response_format(contract, alignment_counts=counts) == {'type': 'json_object'}


def test_counterpart_evidence_ids_are_limited_to_the_target_abstract():
    fields = closed_object(response_schema('abstract-counterpart', target_count=3),
                           'relation', 'source_quote', 'evidence', 'reason')
    evidence = closed_object(fields['evidence']['items'], 'target_id', 'quote')
    assert evidence['target_id'] == {'type': 'integer', 'enum': [1, 2, 3]}
