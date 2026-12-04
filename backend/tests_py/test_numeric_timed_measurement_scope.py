from decimal import Decimal

import pytest

from numeric_statistical_evidence import timed_group_result_scope


@pytest.mark.parametrize('goal,group,hours', [('34.0', 'C', 3), ('26.0', 'B', 3), ('34.5', None, None)])
def test_timed_result_keeps_its_own_group_and_stated_exposure(goal, group, hours):
    statement = ('在180\n°C 花生油中加热3 h 后，路线B 的滞后仅由23.2°增至26.0°，'
                 '而路线C 由5.9°增至\n34.0°，1 h 后即超过目标值。')
    declaration = {'number': goal, 'unit': '°', 'metric': 'contact angle hysteresis after oil exposure',
                   'condition': 'route C, after 1 h in peanut oil at 180 °C', 'source_context': statement}
    scope = timed_group_result_scope(declaration)
    if group is None:
        assert scope is None
    else:
        assert scope['group'] == group
        assert scope['hours'] == Decimal(hours)
        assert '3 h 后' in scope['condition']
        assert '1 h' not in scope['condition']
