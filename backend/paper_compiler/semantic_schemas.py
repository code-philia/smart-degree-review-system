"""Structured response formats for the campus semantic checks."""


def _object(**properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties),
            'additionalProperties': False}


def _array(items):
    return {'type': 'array', 'items': items}


def _alignment_rows(source_count, target_count):
    source_id = {'type': 'integer', 'enum': list(range(1, source_count + 1))}
    target_id = {'type': 'integer', 'enum': list(range(1, target_count + 1))}
    status = {'type': 'string', 'enum': ['matched', 'partial', 'missing', 'conflict']}
    return _array(_object(source_id=source_id, target_ids=_array(target_id), status=status))


def campus_response_format(contract, *, alignment_counts=None, target_count=None):
    text = {'type': 'string'}
    if contract == 'typo-discovery':
        schema = _object(errors=_array(_object(original=text, corrected=text, context=text, reason=text)))
    elif contract == 'typo-review':
        schema = _object(accepted={'type': 'boolean'}, reason=text)
    elif contract == 'typo-fields':
        schema = {'type': 'object', 'anyOf': [
            _object(accepted={'type': 'boolean', 'enum': [False]}, reason=text),
            _object(accepted={'type': 'boolean', 'enum': [True]}, original=text, corrected=text, reason=text),
        ]}
    elif contract == 'abstract-counterpart' and type(target_count) is int and target_count > 0:
        evidence = _object(target_id={'type': 'integer', 'enum': list(range(1, target_count + 1))}, quote=text)
        schema = _object(relation={'type': 'string', 'enum': ['covered', 'contradiction', 'missing', 'uncertain']},
                         source_quote=text, evidence=_array(evidence), reason=text)
    elif (contract == 'abstract-alignment' and isinstance(alignment_counts, (tuple, list))
          and len(alignment_counts) == 2 and all(type(n) is int and n > 0 for n in alignment_counts)):
        chinese_count, english_count = alignment_counts
        schema = _object(from_chinese=_alignment_rows(chinese_count, english_count),
                         from_english=_alignment_rows(english_count, chinese_count))
    else:
        return {'type': 'json_object'}
    return {'type': 'json_schema', 'json_schema': {
        'name': contract.replace('-', '_'), 'strict': True, 'schema': schema}}
