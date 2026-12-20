"""Read the public dashboard's paired daily observations as a single snapshot."""
from datetime import date, datetime
import math


URL = "https://dul30984-cpu.github.io/hs300-vs-2ndbond/"
DATA_URL = URL + "data.json"
BASE = "2004-12-31"
LABELS = {"cal": "网站重建 · 标定 Wind", "core": "网站重建 · 原始口径"}


def validate(data, today):
    """Reject a broken feed before it can replace the last complete snapshot."""
    if not isinstance(data, dict):
        raise ValueError("网站数据格式异常")
    keys = ("dates", "hs300", "bond_cal", "bond_core")
    if any(not isinstance(data.get(k), list) for k in keys):
        raise ValueError("网站数据缺列")
    days = data["dates"]
    if len(days)<2 or not all(len(data[k]) == len(days) for k in keys):
        raise ValueError("网站指数序列长度不一致")
    if days[0] != BASE:
        raise ValueError("网站基日发生变化")
    previous = ""
    for day in days:
        parsed = date.fromisoformat(day)
        if parsed.isoformat() != day or day <= previous or parsed > today or parsed.weekday() >= 5:
            raise ValueError("网站交易日异常")
        previous = day
    for k in keys[1:]:
        if data[k][0] != 1000 or any(type(v) not in (float, int) or not math.isfinite(v) or v <= 0 for v in data[k]):
            raise ValueError("网站指数点位无效")
    meta = data.get("meta") or {}
    if not isinstance(meta, dict) or meta.get("hs300_last", days[-1]) != days[-1]:
        raise ValueError("网站日期与实际数据不符")
    generated = meta.get("generated_at", "")
    if generated:
        generated = datetime.strptime(generated, "%Y-%m-%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")
    # The anchor metadata describes the provider's calibration method. Use the
    # actual published levels even when the anchor and reconstructed data differ.
    return {**{k:data[k] for k in keys}, "meta":{"generated_at":generated}}


def supersedes(new, old):
    if not old:
        return True
    if new["dates"][-1] < old["dates"][-1] or not set(old["dates"]).issubset(new["dates"]):
        return False
    prior = old["meta"].get("generated_at")
    current = new["meta"].get("generated_at")
    return not (prior and current and current < prior)


def levels(snapshot, mode):
    dates = snapshot["dates"]
    equity = {d:[v,0] for d,v in zip(dates, snapshot["hs300"])}
    debt = dict(zip(dates, snapshot["bond_"+mode]))
    return equity, debt
