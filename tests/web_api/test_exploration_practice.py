from fractions import Fraction
import pytest
from types import SimpleNamespace

from web_api.exploration import Explorations, ExplorationError


def registry(matrix=((1, 1, 1, 0), (0, 1, 0, 1))):
    service = Explorations()
    result = SimpleNamespace(initial_augmented_matrix=tuple(tuple(Fraction(v) for v in row) for row in matrix), status="invertible")
    job = SimpleNamespace(id='job', state='succeeded', kind='inverse', result=result)
    return service, service.create(job)['id']


def test_practice_preview_hides_answers_and_checks_every_affected_cell():
    service, branch_id = registry()
    op = {'kind': 'replace', 'target': 0, 'source': 1, 'factor': '-1'}
    goal = service.practice_preview(branch_id, 0, op)
    assert set(goal) == {'token', 'revision', 'operation', 'description', 'affectedRows', 'columnCount', 'noProgress'}
    assert goal['affectedRows'] == [0] and goal['columnCount'] == 4
    assert 'after' not in goal and 'before' not in goal

    wrong = service.practice_submit(branch_id, 0, goal['token'], [['1', '0', '0', '-1']])
    assert wrong['correct'] is False
    assert {(item['row'], item['column']) for item in wrong['diagnostics']} == {(0, 2)}
    assert service.state(branch_id)['revision'] == 0

    # A wrong answer preserves the token for correction and a right answer applies once.
    right = service.practice_submit(branch_id, 0, goal['token'], [['1', '0', '1', '-1']])
    assert right['correct'] is True
    assert right['state']['matrix'] == [['1', '0', '1', '-1'], ['0', '1', '0', '1']]
    assert right['state']['revision'] == 1
    with pytest.raises(ExplorationError) as caught:
        service.practice_submit(branch_id, 0, goal['token'], [['1', '0', '1', '-1']])
    assert caught.value.code == 'stale_preview'


def test_practice_swap_requires_both_full_rows_and_progressive_hint_reveal():
    service, branch_id = registry()
    goal = service.practice_preview(branch_id, 0, {'kind': 'swap', 'target': 0, 'source': 1, 'factor': None})
    first = service.practice_hint(branch_id, 0, goal['token'], 1)
    second = service.practice_hint(branch_id, 0, goal['token'], 2)
    assert first['level'] == 1 and 'arithmetic' not in first
    assert second['level'] == 2 and 'arithmetic' not in second
    reveal = service.practice_hint(branch_id, 0, goal['token'], 3)
    assert reveal['level'] == 3 and len(reveal['arithmetic']) == 2
    assert reveal['arithmetic'][0]['cells'] == ['R2, column 1: 0', 'R2, column 2: 1', 'R2, column 3: 0', 'R2, column 4: 1']
    with pytest.raises(ExplorationError) as caught:
        service.practice_submit(branch_id, 0, goal['token'], [['0', '1', '0', '1']])
    assert caught.value.code == 'invalid_answers'
    answer = service.practice_submit(branch_id, 0, goal['token'], [['0', '1', '0', '1'], ['1', '1', '1', '0']])
    assert answer['correct'] and answer['state']['revision'] == 1



def test_one_by_one_scale_checks_identity_entry_and_reveals_only_on_level_three():
    service, branch_id = registry(((3, 1),))
    goal = service.practice_preview(branch_id, 0, {'kind': 'scale', 'target': 0, 'source': None, 'factor': '1/3'})
    assert goal['affectedRows'] == [0] and goal['columnCount'] == 2
    assert set(service.practice_hint(branch_id, 0, goal['token'], 2)) == {'level', 'text'}
    wrong = service.practice_submit(branch_id, 0, goal['token'], [['1', '1']])
    assert {(item['column'], item['category']) for item in wrong['diagnostics']} == {(1, 'identity_block_unchanged')}
    assert service.state(branch_id)['revision'] == 0
    exact_reveal = service.practice_hint(branch_id, 0, goal['token'], 3)
    assert exact_reveal['arithmetic'][0]['cells'] == ['1/3 × 3 = 1', '1/3 × 1 = 1/3']
    assert service.practice_submit(branch_id, 0, goal['token'], [['1', '1/3']])['correct']

def test_correct_no_op_practice_is_accepted_but_reports_no_progress():
    service, branch_id = registry(((2, 1),))
    explore_preview = service.preview(branch_id, 0, {'kind': 'scale', 'target': 0, 'source': None, 'factor': '1'})
    assert explore_preview['noProgress'] is True
    goal = service.practice_preview(branch_id, 0, {'kind': 'scale', 'target': 0, 'source': None, 'factor': '1'})
    assert goal['noProgress'] is True
    result = service.practice_submit(branch_id, 0, goal['token'], [['2', '1']])
    assert result['correct'] is True
    assert result['noProgress'] is True
    assert result['state']['revision'] == 1
    assert result['state']['complete'] is False

