"""跨班续签：已开工停泵占位、同回路封锁与换单建议。

交班预览在续签时携带上一班已签发的工作。已开工的停泵继续占用本班额度，
其所在回路（group）不再派出新的停泵；已签发未开工的单据默认保留准备，
模型重算后仅以建议形式提示风险升高的候补泵，不自动改派。
"""
from dataclasses import dataclass, replace

from ..sensor_ledger.service import required_text

IN_PROGRESS = 'in_progress'
ISSUED_NOT_STARTED = 'issued_not_started'
CARRY_STATUSES = (IN_PROGRESS, ISSUED_NOT_STARTED)
# 无监督模型没有误差区间时，换单至少需要越过的稳定裕度（分）。
DEFAULT_MARGIN = 0.05


@dataclass(frozen=True)
class WorkCarry:
    ticket: str
    group: str
    status: str
    receipt: str | None
    units: int


def decode_carry(source):
    if not isinstance(source, dict):
        raise ValueError('续签工作必须是对象')
    ticket = required_text(source, 'ticket')
    group = required_text(source, 'group')
    status = source.get('status')
    if status not in CARRY_STATUSES:
        raise ValueError('续签状态只能是已开工或已签发未开工')
    receipt = source.get('receipt')
    if receipt is not None and (not isinstance(receipt, str) or not receipt.strip() or len(receipt) > 80):
        raise ValueError('原凭证格式无效')
    receipt = receipt.strip() if isinstance(receipt, str) else None
    if status == ISSUED_NOT_STARTED and not receipt:
        raise ValueError('已签发未开工单据必须携带原凭证')
    units = source.get('units', 1)
    if type(units) is not int or units < 1:
        raise ValueError('续签占用名额须为正整数')
    return WorkCarry(ticket, group, status, receipt, units)


def load_carried(payload, pending):
    """解析并校验续签工作；pending 为本班待处理记录（Record）。"""
    raw = payload.get('carried_work')
    if raw is None:
        return ()
    if not isinstance(raw, list) or not raw:
        raise ValueError('续签工作列表无效')
    carried = tuple(decode_carry(item) for item in raw)
    if len({item.ticket for item in carried}) != len(carried):
        raise ValueError('同一单据不能重复续签')
    seen_groups = set()
    for item in carried:
        if item.status == IN_PROGRESS:
            if item.group in seen_groups:
                raise ValueError(f'回路 {item.group} 已有停泵在施，不能重复占用')
            seen_groups.add(item.group)
    indexed = {row.ticket: row for row in pending}
    for item in carried:
        row = indexed.get(item.ticket)
        if row is None:
            raise ValueError(f'续签单据 {item.ticket} 不在本班待处理证据内')
        if row.group != item.group:
            raise ValueError(f'续签单据 {item.ticket} 的回路与当前证据不一致')
    return carried


def margin_for(slack):
    """无监督 novelty 模型没有误差区间，使用固定稳定裕度。"""
    if slack is None:
        return DEFAULT_MARGIN
    return max(DEFAULT_MARGIN, float(slack))


def renew_plan(records, model, capacity, limit, slack, carried):
    """施加跨班约束后的续签预案，返回（预案行, 建议, 占用明细, overhead）。"""
    from .service import build_candidates, plan_candidates

    carried = tuple(carried)
    if not carried:
        raise ValueError('续签预览需要至少一项跨班工作')
    committed_units = sum(item.units for item in carried)
    locked_units = sum(item.units for item in carried if item.status == IN_PROGRESS)
    if committed_units > capacity:
        raise ValueError('本班额度不足以容纳跨班续签工作')
    locked_groups = {item.group for item in carried if item.status == IN_PROGRESS}
    carried_map = {item.ticket: item for item in carried}

    candidates = build_candidates(records, model, limit, slack)
    pool, reserved = [], {}
    for candidate in candidates:
        item = carried_map.get(candidate.ticket)
        if item is not None:
            if candidate.held:
                raise ValueError(f'续签单据 {candidate.ticket} 当前为复核状态（{candidate.held}），不能继续占用名额')
            if not candidate.eligible:
                raise ValueError(f'续签单据 {candidate.ticket} 已不具备派单条件')
            if item.status == ISSUED_NOT_STARTED:
                # 已签未开工单预留名额，不参与按分数重排，避免被高分候补挤掉。
                reserved[candidate.ticket] = candidate
                continue
        if candidate.group in locked_groups and item is None:
            # 同回路已有停泵在施：封锁本回路其余单据，排程不再派泵。
            candidate = replace(
                candidate,
                held=candidate.held or '同回路已有停泵在施，本班不再派泵')
        pool.append(candidate)

    # 已开工锁占与未开工预留都先扣除，剩余容量才用于新派单。
    result, overhead = plan_candidates(pool, capacity - committed_units)
    output = list(result)
    for item in carried:
        if item.status != ISSUED_NOT_STARTED:
            continue
        candidate = reserved[item.ticket]
        output.append({'ticket': candidate.ticket, 'zone': candidate.zone,
                       'group': candidate.group, 'status': '续派',
                       'prediction': candidate.value, 'score': candidate.score,
                       'requested': candidate.requested, 'units': item.units,
                       'reason': '上一班已签发未开工，保留既有准备',
                       'readings': list(candidate.raw), 'route': candidate.route,
                       'carry': 'issued_not_started'})
    for row in output:
        item = carried_map.get(row['ticket'])
        if item is not None and item.status == IN_PROGRESS:
            row.update(units=item.units, status='续做',
                       reason='上一班已开工停泵，继续占用本班名额',
                       carry='in_progress')

    total = sum(row['units'] for row in output)
    if total > capacity:
        raise RuntimeError('续签预案超出本班额度')
    for row in output:
        if row['group'] in locked_groups and row['units'] and row.get('carry') != 'in_progress':
            raise RuntimeError('同回路重复派泵')
    output.sort(key=lambda row: (-row['score'], row['ticket']))
    advice = build_advice(output, carried, limit, margin_for(slack),
                          locked_groups, capacity)
    occupancy = {'locked': locked_units, 'committed': committed_units,
                 'available_for_new': capacity - committed_units,
                 'locked_groups': sorted(locked_groups)}
    return output, advice, occupancy, overhead


def build_advice(rows, carried, limit, margin, locked_groups, capacity):
    """只对『已签发未开工』单据给出换单建议；已开工单据不可撤回。"""
    by_ticket = {row['ticket']: row for row in rows}
    carried_tickets = {item.ticket for item in carried}
    protected_groups = {item.group for item in carried}
    spare = capacity - sum(row['units'] for row in rows if row['units'])
    alternates = sorted(
        (row for row in rows
         if row['ticket'] not in carried_tickets and not row.get('carry')
         and row['group'] not in locked_groups
         and row['units'] == 0 and row['requested'] > 0 and row['status'] != '复核'
         and row['score'] >= limit),
        key=lambda row: (-row['score'], row['ticket']))
    items = []
    for item in carried:
        current = by_ticket[item.ticket]
        if item.status == IN_PROGRESS:
            items.append({'ticket': item.ticket, 'group': item.group,
                          'action': '保留',
                          'basis': '已开工停泵不可撤回，继续占用本班名额',
                          'score': current['score'], 'alternate': None,
                          'score_gain': None, 'threshold': limit, 'margin': margin})
            continue
        candidate = next((row for row in alternates
                          if row['group'] != item.group
                          and row['group'] not in protected_groups), None)
        gain = round(candidate['score'] - current['score'], 6) if candidate else None
        if candidate and gain is not None and gain > margin and candidate['score'] >= limit:
            items.append({'ticket': item.ticket, 'group': item.group,
                          'action': '建议换出',
                          'basis': (f"候补泵 {candidate['ticket']} 重算分数 {candidate['score']:.6f} "
                                    f"高于现单 {current['score']:.6f}，超出稳定裕度 {margin:g} 分"
                                    f"且越过阈值 {limit:g}"),
                          'score': current['score'],
                          'alternate': {'ticket': candidate['ticket'],
                                        'group': candidate['group'],
                                        'score': candidate['score'],
                                        'reason': candidate['route']},
                          'score_gain': gain, 'threshold': limit, 'margin': margin,
                          'spare_capacity': spare})
        else:
            reason = ('无满足阈值与稳定裕度的候补泵' if candidate is None else
                      f"最高候补 {candidate['ticket']} 分数 {candidate['score']:.6f}，"
                      f"领先 {gain:.6f} 未超过稳定裕度 {margin:g}，保留避免频繁改派")
            items.append({'ticket': item.ticket, 'group': item.group,
                          'action': '保留', 'basis': reason,
                          'score': current['score'],
                          'alternate': candidate['ticket'] if candidate else None,
                          'score_gain': gain, 'threshold': limit, 'margin': margin})
    return {'threshold': limit, 'margin': margin, 'spare_capacity': spare,
            'locked_groups': sorted(locked_groups), 'items': items}
