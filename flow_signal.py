"""VIP volume/price pressure markers calculated solely from visible OHLCV history."""
from datetime import date
from math import isfinite


def _number(v):
    return type(v) in (int, float) and 0 <= v <= 1e18 and isfinite(v)


def evaluate(rows):
    # Only public K-line values are required, no ticker or user portfolio.
    if not isinstance(rows, list) or not 1 <= len(rows) <= 128:
        raise ValueError("无效的 K 线数量")
    parsed = []
    last = ""
    for row in rows:
        if not isinstance(row, list) or len(row) != 5:
            raise ValueError("无效的 K 线结构")
        day, high, low, close, volume = row
        if not isinstance(day, str) or len(day) != 10 or date.fromisoformat(day).isoformat() != day or day <= last:
            raise ValueError("K 线日期无效或乱序")
        if not all(_number(x) for x in (high, low, close)) or not 0 < low <= close <= high:
            raise ValueError("无效的价格区间")
        if volume is not None and not _number(volume):
            raise ValueError("无效的成交量")
        # High == low (e.g. an all-day locked limit) lacks directional evidence.
        location = (2*close-high-low)/(high-low) if high > low else 0
        parsed.append((day, close, volume, location))
        last = day

    points = []
    prev = 0
    for i in range(10, len(parsed)):
        window = parsed[i-10:i+1]
        if not all(p[2] for p in window):
            prev = 0
            continue
        stamp, close, volume, location = window[-1]
        flow = sum(v*m for _,_,v,m in window[-5:]) / sum(p[2] for p in window[-5:])
        ratio = volume * 10 / sum(p[2] for p in window[:-1])
        side = 1 if flow >= .1 else -1 if flow <= -.1 else 0
        if prev * flow <= 0:
            prev = 0
        signal = None
        if (side and prev != side and ratio >= 1 and side*location > 0
                and side*(close-window[-2][1]) > 0):
            signal = "B" if side == 1 else "S"
            prev = side
        points.append(dict(time=stamp, value=round(flow,4), ratio=round(ratio,3), signal=signal))
    return dict(points=points)
