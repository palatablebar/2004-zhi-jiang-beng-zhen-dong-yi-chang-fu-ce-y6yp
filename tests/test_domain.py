from dataclasses import replace
from pump_watch.settings import SPEC
from pump_watch.inspection_rounds.allocation import choose
from pump_watch.inspection_rounds.business import evaluate
from pump_watch.inspection_rounds.service import Candidate


def candidate(ticket, group, score, units=1, route='普通', held=None, raw=(0,0,0,0), zone=None):
    return Candidate(ticket, group, zone or SPEC['zones'][0], .5, raw, score, units, route, held, None)


def test_field_rule_with_known_readings(bench):
    record = bench.split.pending[0]
    assert evaluate(record,(.7,.7,.2,.2),2.2,1.25,0)[3] == '低负荷停机边缘'


def test_domain_allocation_with_exact_expected_tasks():
    rows = [candidate('a','g', 4), candidate('b','g', 3), candidate('c','h', 2)]
    assert choose(rows, 3) == {'a':1,'c':1}
    assert choose(list(reversed(rows)), 3) == {'a':1,'c':1}
