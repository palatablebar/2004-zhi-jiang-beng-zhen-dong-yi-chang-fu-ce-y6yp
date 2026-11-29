"""跨班续签：占位、同回路封锁、换单建议与输入校验。"""
import pytest

from pump_watch.workbench import Workbench
from pump_watch.inspection_rounds.handover import (
    IN_PROGRESS, ISSUED_NOT_STARTED, load_carried, renew_plan, margin_for)


def in_progress(ticket, group, units=1):
    return {'ticket': ticket, 'group': group, 'status': IN_PROGRESS, 'units': units}


def issued(ticket, group, receipt='fp-prev', units=1):
    return {'ticket': ticket, 'group': group, 'status': ISSUED_NOT_STARTED,
            'receipt': receipt, 'units': units}


def test_in_progress_pump_keeps_quota_and_blocks_same_group(bench):
    # 2004-227（组合-11）上一班已开工；同回路 2004-228 不得再派停泵。
    plan, fingerprint = bench.renew([in_progress('2004-227', '组合-11')])
    assert len(fingerprint) == 64
    active = next(row for row in plan['rows'] if row['ticket'] == '2004-227')
    assert active['status'] == '续做' and active['units'] == 1
    assert active['carry'] == 'in_progress'
    mate = next(row for row in plan['rows'] if row['ticket'] == '2004-228')
    assert mate['units'] == 0 and mate['status'] == '复核'
    assert '同回路' in mate['reason']
    occupancy = plan['renewal']['occupancy']
    assert occupancy['locked'] == 1 and occupancy['locked_groups'] == ['组合-11']
    assert plan['allocated'] <= plan['capacity']


def test_locked_group_never_receives_second_pump_under_any_capacity(bench):
    for capacity in (1, 3, 5, 9):
        plan, _ = bench.renew([in_progress('2004-227', '组合-11')], capacity=capacity)
        units_in_group = [row for row in plan['rows']
                          if row['group'] == '组合-11' and row['units']]
        assert [row['ticket'] for row in units_in_group] == ['2004-227']
        assert plan['allocated'] <= capacity


def test_issued_not_started_is_reserved_against_score_reranking(bench):
    # 携带分数较低的已签未开工单 2004-223，容量只够它自己：高分候补不得挤占。
    plan, _ = bench.renew([issued('2004-223', '组合-9')], capacity=1)
    kept = next(row for row in plan['rows'] if row['ticket'] == '2004-223')
    assert kept['status'] == '续派' and kept['units'] == 1
    assert plan['allocated'] == 1
    assert all(row['units'] == 0 for row in plan['rows'] if row['ticket'] != '2004-223')


def test_swap_advice_only_surfaces_after_margin_breach(bench):
    # 默认阈值与默认额度下，候补 2004-229 仅差 0.0006 分：保留，避免频繁改派。
    plan, _ = bench.renew([issued('2004-223', '组合-9')])
    item = plan['renewal']['advice']['items'][0]
    assert item['action'] == '保留' and item['alternate'] == '2004-229'
    assert item['score_gain'] <= item['margin']
    assert '频繁改派' in item['basis']

    # 阈值放宽后候补 2004-206 领先越过裕度：只出建议，预案仍保留原单。
    plan, _ = bench.renew([issued('2004-223', '组合-9')], capacity=3, limit=1.0)
    item = plan['renewal']['advice']['items'][0]
    assert item['action'] == '建议换出'
    assert item['alternate']['ticket'] == '2004-206'
    assert item['score_gain'] > item['margin']
    kept = next(row for row in plan['rows'] if row['ticket'] == '2004-223')
    assert kept['units'] == 1 and kept['status'] == '续派'


def test_advice_is_explicit_about_basis_and_threshold(bench):
    plan, _ = bench.renew([in_progress('2004-227', '组合-11'),
                           issued('2004-223', '组合-9')])
    advice = plan['renewal']['advice']
    assert advice['threshold'] == 1.25 and advice['margin'] == margin_for(bench.slack)
    by_ticket = {item['ticket']: item for item in advice['items']}
    assert by_ticket['2004-227']['action'] == '保留'
    assert by_ticket['2004-227']['alternate'] is None
    assert '不可撤回' in by_ticket['2004-227']['basis']
    assert all(item['basis'] for item in advice['items'])


def test_capacity_smaller_than_carried_work_is_rejected(bench):
    with pytest.raises(ValueError, match='额度不足'):
        bench.renew([in_progress('2004-227', '组合-11'),
                     issued('2004-223', '组合-9')], capacity=1)


def test_unknown_or_held_ticket_cannot_be_carried(bench):
    with pytest.raises(ValueError, match='不在本班待处理证据'):
        bench.renew([in_progress('2004-999', '组合-11')])
    # 2004-235 是低负荷复核单，不能续签占位。
    with pytest.raises(ValueError, match='复核状态'):
        bench.renew([in_progress('2004-235', '组合-15')])


def test_two_in_progress_pumps_in_same_group_are_rejected(bench):
    carried = [in_progress('2004-227', '组合-11'),
               issued('2004-228', '组合-11')]
    # 同回路一张已开工 + 一张未开工：未开工单所在回路已被在施泵封锁。
    with pytest.raises(ValueError):
        bench.renew(carried)


def test_issued_not_started_requires_receipt(bench):
    bad = {'ticket': '2004-223', 'group': '组合-9', 'status': ISSUED_NOT_STARTED}
    with pytest.raises(ValueError, match='原凭证'):
        load_carried({'carried_work': [bad]}, bench.split.pending)


def test_duplicate_carried_ticket_is_rejected(bench):
    with pytest.raises(ValueError, match='重复续签'):
        bench.renew([in_progress('2004-227', '组合-11'),
                     issued('2004-227', '组合-11')])


def test_renew_plan_needs_carried_work(bench):
    with pytest.raises(ValueError, match='至少一项'):
        renew_plan(bench.split.pending, bench.model, 5, 1.25, bench.slack, ())


def test_renew_fingerprint_covers_carried_work(bench):
    _, first = bench.renew([in_progress('2004-227', '组合-11')])
    _, second = bench.renew([in_progress('2004-245', '组合-20')])
    assert first != second
    # 同一携带输入可复现同一指纹。
    _, again = bench.renew([in_progress('2004-227', '组合-11')])
    assert first == again
