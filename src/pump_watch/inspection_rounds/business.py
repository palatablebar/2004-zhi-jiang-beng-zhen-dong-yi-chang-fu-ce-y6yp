from math import ceil, floor
from ..settings import SPEC


def evaluate(row, signals, y, limit, slack):
    a, b, c, d = signals
    if c * d < .055:
        return y, 0, '带载重新测振', '低负荷停机边缘'
    return y, int(y >= limit), '切换备泵后点检', None
