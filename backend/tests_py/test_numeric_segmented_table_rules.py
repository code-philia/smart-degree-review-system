"""Native table rulings painted once per cell must retain the comparison columns."""
import pytest

from test_numeric_native_tables import _fixture, _recover, _text


def _segmented_comparison(tmp_path, *, caption=True, complete=True):
    def draw(page):
        label = 'Table 2 Theory and experiment comparison' if caption else 'Measured over all specimens'
        _text(page, 49, 93, label)
        for y in (105, 137, 216):
            for left, right in ((48, 84), (85, 121), (122, 158), (159, 195)):
                page.draw_rect((left, y, right, y + .5), color=None, fill=(0, 0, 0))
        for x, heading in ((53, 'Mode'), (88, 'Theory'), (124, 'Test'), (163, 'Error')):
            _text(page, x, 122, heading, size=8)
        for y, values in ((151, ('1', '20251', '19752', '2.53%')),
                          (166, ('2', '17380', '17464', '-0.48%')),
                          (181, ('3', '10320', '10000', '3.20%')),
                          (196, ('4', '-', '29528', '-'))):
            for x, value in zip((53, 88, 124, 163), values):
                if complete or (y, x) != (181, 163):
                    _text(page, x, y, value, size=8)

    path, model = _fixture(tmp_path, draw)
    tables, _ = _recover(path, model)
    return [t for t in tables if t['strategy'] == 'native_rules']


def test_captioned_segmented_rules_ground_all_theory_experiment_rows(tmp_path):
    native = _segmented_comparison(tmp_path)
    assert len(native) == 1
    table, = native
    assert table['caption'] == 'Table 2 Theory and experiment comparison'
    assert table['section_id'] == 'experiment'
    assert table['reliability'] == 'reliable'
    assert table['native_cells_grounded'] is True
    assert table['native_header_paths'] == [['Mode'], ['Theory'], ['Test'], ['Error']]
    assert table['matrix'][1:] == [
        ['1', '20251', '19752', '2.53%'],
        ['2', '17380', '17464', '-0.48%'],
        ['3', '10320', '10000', '3.20%'],
        ['4', '-', '29528', '-'],
    ]


@pytest.mark.parametrize('caption,complete', [(False, True), (True, False)])
def test_segmented_rules_need_bound_caption_and_complete_result_cells(tmp_path, caption, complete):
    assert not _segmented_comparison(tmp_path, caption=caption, complete=complete)
