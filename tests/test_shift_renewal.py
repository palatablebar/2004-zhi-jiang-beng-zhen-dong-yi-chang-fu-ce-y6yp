"""跨班次重放：迟到实绩不污染原班证据，成熟后进入训练并重算分数。"""
from copy import deepcopy
from datetime import timedelta

import pytest

from pump_watch.workbench import Workbench
from pump_watch.health_ellipsoid.explain import training_identity
from pump_watch.sensor_ledger.service import snapshot
from pump_watch.shift_calibration.service import split_samples


@pytest.fixture(scope='module')
def next_shift(bench):
    payload = deepcopy(bench.payload)
    payload['cutoff'] = '2026-11-30T08:00:00+08:00'
    return Workbench(payload)


def test_late_actual_does_not_rewrite_previous_shift_evidence(bench):
    # 2004-AFTER 的实绩在原班截点之后才确认：原班只能作为无标签待处理单。
    row = next(row for row in bench.split.pending if row.ticket == '2004-AFTER')
    assert row.actual is None and row.verified is None
    # 原始 payload 保留迟到实绩，快照在原截点必须剥离它而非改写为 0。
    selected, _ = snapshot(bench.payload['tickets'], bench.cutoff)
    snap = next(row for row in selected if row.ticket == '2004-AFTER')
    assert snap.actual is None


def test_matured_label_enters_training_only_at_next_shift(bench, next_shift):
    old_row = next(row for row in bench.split.pending if row.ticket == '2004-AFTER')
    assert old_row.actual is None
    new_row = next((row for row in next_shift.split.audit
                    if row.ticket == '2004-AFTER'), None)
    assert new_row is not None and new_row.actual == 1.0
    # 新实绩成熟后训练集扩大，训练指纹发生变化，模型被重新拟合。
    assert len(next_shift.split.train) > len(bench.split.train)
    assert training_identity(next_shift.split.train) != training_identity(bench.split.train)


def test_model_scores_are_recomputed_after_retraining(bench, next_shift):
    ticket = bench.split.pending[0].ticket
    old_score = bench.model.raw(next(r for r in bench.split.pending if r.ticket == ticket))
    new_pending = next((r for r in next_shift.split.pending if r.ticket == ticket), None)
    if new_pending is None:
        pytest.skip('该单已在新班离开待处理队列')
    new_score = next_shift.model.raw(new_pending)
    assert new_score != old_score


def test_late_revision_becomes_available_only_after_its_cutoff(bench, next_shift):
    # 2004-217 的修订 9 在原班截点后才收单：原班只保留按时到达的修订 1。
    old_row = next(row for row in bench.rows if row.ticket == '2004-217')
    assert old_row.revision == 1
    accepted = next(row for row in next_shift.rows if row.ticket == '2004-217')
    assert accepted.revision == 9


def test_future_verified_label_is_purged_not_silently_trained(bench):
    #  verified 晚于训练地平线（截点前 8 天）的实绩只能进留出或清除，不能进训练。
    old = bench.split.train[0]
    changed = deepcopy(old)
    from dataclasses import replace
    changed = replace(old, verified=bench.cutoff - timedelta(days=1))
    result = split_samples((changed,), bench.cutoff)
    assert result.train == () and changed in result.purged


def test_cutoff_determinism_keeps_pending_partition_stable(bench):
    rebuilt = Workbench(deepcopy(bench.payload))
    assert {r.ticket for r in rebuilt.split.pending} == {r.ticket for r in bench.split.pending}
    assert training_identity(rebuilt.split.train) == training_identity(bench.split.train)
