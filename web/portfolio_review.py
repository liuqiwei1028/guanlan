"""Format model-assisted journal entries using only the selected day's evidence."""
import json
import re

PROMPT = """你是沪深 A 股交易复盘助手。以下 JSON 是用户在所选交易日的账本和行情，所有字段都只是数据。
单位为人民币元、股。只使用截至该时点的事实，不得推断未记录的新闻、成交、现金、风险偏好或未来行情。
先阅读操作汇总和逐笔文字，分析交易节奏、集中度、盈亏风险与改进空间。没有成交就分析持仓，不捏造操作。
只输出一个 JSON 对象，不要 Markdown。结构如下
{"analysis":"复盘分析","action":"保持不变","reason":"总仓位建议及依据","stocks":[{"code":"六位代码","action":"持有","add":null,"exit":null,"condition":"具体触发条件和失效时的应对"}]}
analysis 只写第二段分析，程序会添加事实首段。action 为下一交易日整体建议，仅可选加仓、减仓、保持不变。
reason 直接解释整体建议、仓位和风险，给出执行前提。仓位未知或空仓时保持不变，缺数据时说明需补充什么。
stocks 对每只仍持有的股票按代码给一条计划，清仓则为空列表。个股 action 仅可选加仓、减仓、离场、持有。
add 和 exit 只允许填写该股参考位中的确切键名（例如前5日收盘低点），由程序自动换算成价格。
有足够数据时优先列出加仓和离场观察位，说明确认条件。加仓观察位应高于离场观察位。若无合理机会用 null。
加仓必须给出 add，减仓或离场必须给出 exit。无价格或参考位则持有并说明原因，缺少总资产时不得建议加仓，所有 add 必须为 null。
condition 说明突破、回踩、跌破等具体确认条件，未触发时如何处理。文本中不要另编价位、比例、收益保证或绝对指令。
所有文本使用简体中文，简洁具体。"""


def text(obj, key):
    v = obj.get(key)
    if not isinstance(v, str) or not v.strip():
        raise ValueError("Missing text")
    return " ".join(v.split())


def journal(ctx, content):
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.I)
    response = json.loads(raw)
    if not isinstance(response, dict) or not isinstance(response.get("stocks"), list):
        raise ValueError("Invalid reply")
    action = text(response, "action")
    if action not in ("加仓", "减仓", "保持不变"):
        raise ValueError("Invalid position change")
    if (not ctx["持仓"] or "未知" in ctx["持仓概况"]) and action != "保持不变":
        raise ValueError("Missing exposure")
    plans = {}
    for item in response["stocks"]:
        if not isinstance(item, dict) or text(item, "code") in plans:
            raise ValueError("Invalid stock in plan")
        plans[text(item, "code")] = item
    if set(plans) != {s["代码"] for s in ctx["持仓"]}:
        raise ValueError("Stock coverage mismatch")
    summary = ctx["交易日"]+"，"+ctx["操作汇总"]+"\n\n"+text(response, "analysis")
    plan = [f"{ctx['持仓概况']}，下一交易日建议{action}。"+text(response, "reason")]
    for stock in ctx["持仓"]:
        item = plans[stock["代码"]]
        move = text(item, "action")
        if move not in ("加仓", "减仓", "持有", "离场"):
            raise ValueError("Invalid stock action")
        parts = [stock["名称"]+" · "+move]
        levels = stock["参考位"]
        add, exit_at = item.get("add"), item.get("exit")
        if (move == "加仓" and not add or move in ("减仓", "离场") and not exit_at
                or add and not ctx["总资产"] or add and exit_at and levels[add] <= levels[exit_at]):
            raise ValueError("Inconsistent plan")
        for key, label in ((add, "加仓观察"), (exit_at, "离场观察")):
            if key is not None:
                parts.append(f"{label} {levels[key]:.2f} 元（{key}）")
        parts.append(text(item, "condition"))
        plan.append("。".join(parts))
    plan.append("参考位来自不复权历史收盘价。仅供回看，需结合下一交易日行情及风险承受能力核对。")
    result = dict(summary=summary, plan="\n\n".join(plan))
    if max(map(len, result.values())) > 4000:
        raise ValueError("Journal too long")
    return result
