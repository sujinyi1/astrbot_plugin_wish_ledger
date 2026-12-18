# -*- coding: utf-8 -*-
"""心愿单 / 小账本的数据与文案逻辑。

这里不依赖 AstrBot，方便单独跑测试。
"""

from __future__ import annotations

import json
import random
import re
import time
from datetime import datetime

KIND_EXPENSE = "expense"
KIND_WISH = "wish"
KIND_LABEL = {
    KIND_EXPENSE: "待报销",
    KIND_WISH: "待实现",
}

STATUS_PENDING = "pending"
STATUS_SETTLED = "settled"
STATUS_CANCELLED = "cancelled"

WEEKDAYS = "一二三四五六日"

# 本地随机生成的小开销，不调用模型，省 token。
DAILY_POOL = (
    ("一杯杨枝甘露", 14, 22),
    ("一杯芋泥波波奶茶", 12, 20),
    ("一杯生椰拿铁", 15, 26),
    ("一份草莓蛋糕", 18, 32),
    ("一份芒果千层", 20, 35),
    ("便利店关东煮", 8, 18),
    ("两根烤肠", 5, 10),
    ("一份章鱼小丸子", 10, 18),
    ("一套煎饼果子", 6, 12),
    ("一碗麻辣烫", 16, 30),
    ("一份螺蛳粉", 14, 22),
    ("一盒车厘子", 25, 45),
    ("一袋砂糖橘", 10, 20),
    ("豆浆加两个包子", 6, 12),
    ("打印课设资料", 3, 12),
    ("坐地铁去学校", 4, 8),
    ("打车回宿舍", 18, 35),
    ("一个草莓发绳", 8, 20),
    ("一支润唇膏", 15, 35),
    ("一包洗脸巾", 10, 22),
    ("一瓶洗衣液", 15, 30),
    ("一张电影票", 30, 50),
    ("一份炸鸡外卖", 25, 45),
    ("一杯柠檬茶", 8, 15),
    ("一份烤冷面", 8, 15),
    ("一小盒蓝莓", 12, 25),
    ("一支中性笔和本子", 6, 15),
    ("一杯热可可", 12, 22),
)


WALLET_FLOW_LIMIT = 200
WALLET_FLOW_LABEL = {
    "opening": "历史结清转入",
    "reimburse": "报销入账",
    "give": "给出",
}

DEFAULT_WALLET_POLICY = {
    "keep_ratio": 0.3,
    "keep_min": 5.0,
    "min_give": 5.0,
    "max_single": 50.0,
    "daily_limit": 100.0,
}


def empty_wallet() -> dict:
    return {
        "balance": 0.0,
        "total_in": 0.0,
        "total_out": 0.0,
        "flows": [],
        "give_day": "",
        "day_out": 0.0,
    }


def empty_data() -> dict:
    return {
        "version": 2,
        "seq": 0,
        "items": [],
        "meta": {},
        "wallet": empty_wallet(),
    }


def _number(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _normalize_wallet(raw) -> dict:
    wallet = empty_wallet()
    if not isinstance(raw, dict):
        return wallet
    wallet["balance"] = round(max(0.0, _number(raw.get("balance"))), 2)
    wallet["total_in"] = round(max(0.0, _number(raw.get("total_in"))), 2)
    wallet["total_out"] = round(max(0.0, _number(raw.get("total_out"))), 2)
    wallet["give_day"] = str(raw.get("give_day") or "")[:10]
    wallet["day_out"] = round(max(0.0, _number(raw.get("day_out"))), 2)
    flows = []
    raw_flows = raw.get("flows")
    if isinstance(raw_flows, list):
        for flow in raw_flows:
            if not isinstance(flow, dict):
                continue
            flow_type = str(flow.get("type") or "")
            if flow_type not in WALLET_FLOW_LABEL:
                continue
            amount = round(max(0.0, _number(flow.get("amount"))), 2)
            if amount <= 0:
                continue
            flows.append(
                {
                    "type": flow_type,
                    "amount": amount,
                    "title": str(flow.get("title") or "").strip()[:80],
                    "note": str(flow.get("note") or "").strip()[:80],
                    "at": _number(flow.get("at")),
                    "ref": int(_number(flow.get("ref"))),
                }
            )
    wallet["flows"] = flows[-WALLET_FLOW_LIMIT:]
    return wallet


def _opening_wallet(items) -> dict:
    """旧数据升级：把已经结清且带金额的账目合计转成小钱包初始余额。"""
    wallet = empty_wallet()
    total = 0.0
    latest = 0.0
    for item in items or []:
        if item.get("status") != STATUS_SETTLED:
            continue
        amount = round(max(0.0, _number(item.get("amount"))), 2)
        if amount <= 0:
            continue
        total = round(total + amount, 2)
        latest = max(latest, _number(item.get("settled_at")))
    if total > 0:
        wallet["balance"] = total
        wallet["total_in"] = total
        wallet["flows"].append(
            {
                "type": "opening",
                "amount": total,
                "title": "历史结清转入",
                "note": "",
                "at": latest or time.time(),
                "ref": 0,
            }
        )
    return wallet


def normalize(data) -> dict:
    """把从 KV 里读出来的任意数据整理成固定结构。"""
    if not isinstance(data, dict):
        data = {}
    out = empty_data()
    out["version"] = 2
    if isinstance(data.get("meta"), dict):
        out["meta"] = dict(data["meta"])

    seq = int(_number(data.get("seq"), 0))
    items = []
    raw_items = data.get("items")
    if not isinstance(raw_items, list):
        raw_items = []

    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        try:
            item_id = int(raw.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if item_id <= 0:
            continue
        seq = max(seq, item_id)

        kind = raw.get("kind")
        if kind not in KIND_LABEL:
            kind = KIND_EXPENSE
        status = raw.get("status")
        if status not in (STATUS_PENDING, STATUS_SETTLED, STATUS_CANCELLED):
            status = STATUS_PENDING

        title = str(raw.get("title") or "").strip()[:80]
        if not title:
            continue

        items.append(
            {
                "id": item_id,
                "kind": kind,
                "title": title,
                "amount": round(max(0.0, _number(raw.get("amount"))), 2),
                "note": str(raw.get("note") or "").strip()[:120],
                "status": status,
                "created_at": _number(raw.get("created_at")),
                "settled_at": _number(raw.get("settled_at")),
                "source": str(raw.get("source") or "chat")[:16],
                "nags": max(0, int(_number(raw.get("nags")))),
                "last_nag_at": _number(raw.get("last_nag_at")),
            }
        )

    out["seq"] = seq
    out["items"] = items
    raw_wallet = data.get("wallet")
    if isinstance(raw_wallet, dict):
        out["wallet"] = _normalize_wallet(raw_wallet)
    else:
        out["wallet"] = _opening_wallet(items)
    return out


def pending(data) -> list[dict]:
    return [x for x in data.get("items", []) if x.get("status") == STATUS_PENDING]


def pending_sorted(data) -> list[dict]:
    return sorted(pending(data), key=lambda x: x.get("created_at") or 0)


def settled_sorted(data) -> list[dict]:
    rows = [x for x in data.get("items", []) if x.get("status") == STATUS_SETTLED]
    return sorted(rows, key=lambda x: x.get("settled_at") or 0, reverse=True)


def total_amount(items) -> float:
    return round(sum(_number(x.get("amount")) for x in items), 2)


def money(value) -> str:
    value = round(max(0.0, _number(value)), 2)
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def age_hours(item, now=None) -> float:
    now = time.time() if now is None else now
    created = _number(item.get("created_at"))
    if created <= 0:
        return 0.0
    return max(0.0, (now - created) / 3600.0)


def age_text(created_at, now=None) -> str:
    hours = age_hours({"created_at": created_at}, now)
    if hours < 1:
        return "刚刚"
    if hours < 24:
        return f"{int(hours)}小时前"
    return f"{int(hours // 24)}天前"


def age_label(created_at, now=None) -> str:
    hours = age_hours({"created_at": created_at}, now)
    if hours < 24:
        return f"{max(1, int(hours))} 小时"
    return f"{int(hours // 24)} 天"


def add_item(data, kind, title, amount=0, note="", source="chat", now=None) -> dict | None:
    title = str(title or "").strip()
    if not title:
        return None
    if kind not in KIND_LABEL:
        kind = KIND_EXPENSE
    now = time.time() if now is None else now
    data["seq"] = int(data.get("seq") or 0) + 1
    item = {
        "id": data["seq"],
        "kind": kind,
        "title": title[:80],
        "amount": round(max(0.0, min(100000.0, _number(amount))), 2),
        "note": str(note or "").strip()[:120],
        "status": STATUS_PENDING,
        "created_at": now,
        "settled_at": 0.0,
        "source": str(source or "chat")[:16],
        "nags": 0,
        "last_nag_at": 0.0,
    }
    data.setdefault("items", []).append(item)
    return item


def brief_list(items, limit=6) -> str:
    rows = []
    for item in items[:limit]:
        amount = f"，{money(item.get('amount'))} 元" if item.get("amount") else ""
        rows.append(f"#{item['id']} {item['title']}{amount}")
    if len(items) > limit:
        rows.append(f"……还有 {len(items) - limit} 笔")
    return "；".join(rows) if rows else "没有"


def settle(data, target, now=None):
    """按编号 / 关键词 / all 结账。

    返回 (结掉的账目列表, 错误提示)。成功时错误提示为空字符串。
    """
    now = time.time() if now is None else now
    rows = pending_sorted(data)
    if not rows:
        return [], "小账本现在是空的，没有要结的账。"

    raw = str(target or "").strip()
    lowered = raw.casefold().lstrip("#").strip()
    if not raw:
        if len(rows) == 1:
            chosen = rows
        else:
            return [], f"要结哪一笔？{brief_list(rows)}。用编号、项目名，或者说“全部”。"

    if lowered in ("all", "全部", "所有", "都", "全"):
        chosen = rows
    elif lowered.isdigit():
        chosen = [x for x in rows if int(x["id"]) == int(lowered)]
        if not chosen:
            return [], f"没有编号 #{lowered} 的待结账目。待结的有：{brief_list(rows)}。"
    else:
        chosen = [x for x in rows if lowered in str(x.get("title") or "").casefold()]
        if len(chosen) > 1:
            return [], f"匹配到好几笔：{brief_list(chosen)}。用编号告诉我结哪一笔。"
        if not chosen:
            return [], f"没找到“{raw}”。待结的有：{brief_list(rows)}。"

    for item in chosen:
        item["status"] = STATUS_SETTLED
        item["settled_at"] = now
    return chosen, ""


# ----------------------------------------------------------------------
# 小钱包：报销入账、给宝宝钱、余额查询
# ----------------------------------------------------------------------
def _wallet(data) -> dict:
    if not isinstance(data.get("wallet"), dict):
        data["wallet"] = empty_wallet()
    wallet = data["wallet"]
    wallet.setdefault("balance", 0.0)
    wallet.setdefault("total_in", 0.0)
    wallet.setdefault("total_out", 0.0)
    wallet.setdefault("flows", [])
    wallet.setdefault("give_day", "")
    wallet.setdefault("day_out", 0.0)
    return wallet


def _append_flow(wallet, flow) -> None:
    flows = wallet.setdefault("flows", [])
    flows.append(flow)
    if len(flows) > WALLET_FLOW_LIMIT:
        del flows[:-WALLET_FLOW_LIMIT]


def credit_reimburse(data, items, now=None) -> float:
    """结清账目时把金额记入小钱包，按账目编号去重。返回本次入账金额。"""
    now = time.time() if now is None else now
    wallet = _wallet(data)
    seen = {
        int(_number(flow.get("ref")))
        for flow in wallet.get("flows", [])
        if flow.get("type") == "reimburse"
    }
    credited = 0.0
    for item in items or []:
        item_id = int(_number(item.get("id")))
        amount = round(max(0.0, _number(item.get("amount"))), 2)
        if item_id <= 0 or amount <= 0 or item_id in seen:
            continue
        seen.add(item_id)
        wallet["balance"] = round(_number(wallet.get("balance")) + amount, 2)
        wallet["total_in"] = round(_number(wallet.get("total_in")) + amount, 2)
        _append_flow(
            wallet,
            {
                "type": "reimburse",
                "amount": amount,
                "title": str(item.get("title") or "").strip()[:80]
                or f"账目 #{item_id}",
                "note": "",
                "at": now,
                "ref": item_id,
            },
        )
        credited = round(credited + amount, 2)
    return credited


def normalize_policy(policy=None) -> dict:
    raw = policy if isinstance(policy, dict) else {}

    def num(key, default, low=0.0, high=None):
        value = _number(raw.get(key), default)
        value = max(low, value)
        if high is not None:
            value = min(high, value)
        return round(value, 4)

    return {
        "keep_ratio": num("keep_ratio", DEFAULT_WALLET_POLICY["keep_ratio"], 0.0, 1.0),
        "keep_min": num("keep_min", DEFAULT_WALLET_POLICY["keep_min"], 0.0, 100000.0),
        "min_give": num("min_give", DEFAULT_WALLET_POLICY["min_give"], 0.0, 100000.0),
        "max_single": num("max_single", DEFAULT_WALLET_POLICY["max_single"], 0.0, 100000.0),
        "daily_limit": num(
            "daily_limit", DEFAULT_WALLET_POLICY["daily_limit"], 0.0, 1000000.0
        ),
    }


def wallet_available(data, policy=None, now=None) -> dict:
    """算出这次最多能给多少：留底、单次上限、每日上限三者取最小。"""
    now = time.time() if now is None else now
    wallet = _wallet(data)
    conf = normalize_policy(policy)
    balance = round(max(0.0, _number(wallet.get("balance"))), 2)
    reserve = round(min(balance, max(balance * conf["keep_ratio"], conf["keep_min"])), 2)
    by_keep = round(max(0.0, balance - reserve), 2)
    today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    if str(wallet.get("give_day") or "") == today:
        day_out = round(max(0.0, _number(wallet.get("day_out"))), 2)
    else:
        day_out = 0.0
    limits = [by_keep]
    if conf["max_single"] > 0:
        limits.append(conf["max_single"])
    if conf["daily_limit"] > 0:
        limits.append(round(max(0.0, conf["daily_limit"] - day_out), 2))
    available = round(max(0.0, min(limits)), 2)
    return {
        "balance": balance,
        "available": available,
        "reserve": reserve,
        "min_give": conf["min_give"],
        "day_out": day_out,
        "today": today,
        "can_give": available > 0 and available >= conf["min_give"],
    }


def give_money(data, amount, reason="", policy=None, now=None) -> dict:
    """从她的小钱包里拿钱给宝宝。金额会被上限夹住；太少则拒绝。"""
    now = time.time() if now is None else now
    wallet = _wallet(data)
    conf = normalize_policy(policy)
    info = wallet_available(data, conf, now)
    balance = info["balance"]
    available = info["available"]
    min_give = conf["min_give"]
    reason = str(reason or "").strip()[:80]

    if not info["can_give"]:
        return {
            "ok": False,
            "given": 0.0,
            "balance": balance,
            "available": available,
            "message": (
                f"小钱包只剩 {money(balance)} 元，这次最多能拿出 {money(available)} 元，"
                f"低于起给线 {money(min_give)} 元，太少了，别给；"
                "直接拒绝他（可以撒娇或哭穷）。"
            ),
        }

    want = round(_number(amount, 0.0), 2)
    if want <= 0:
        return {
            "ok": False,
            "given": 0.0,
            "balance": balance,
            "available": available,
            "message": f"要给多少？至少 {money(min_give)} 元；不想给就别调用。",
        }

    given = round(min(max(want, min_give), available), 2)
    if str(wallet.get("give_day") or "") != info["today"]:
        wallet["give_day"] = info["today"]
        wallet["day_out"] = 0.0
    wallet["balance"] = round(max(0.0, balance - given), 2)
    wallet["total_out"] = round(_number(wallet.get("total_out")) + given, 2)
    wallet["day_out"] = round(_number(wallet.get("day_out")) + given, 2)
    _append_flow(
        wallet,
        {
            "type": "give",
            "amount": given,
            "title": reason or "给宝宝",
            "note": "",
            "at": now,
            "ref": 0,
        },
    )

    message = f"已从小钱包给了宝宝 {money(given)} 元"
    if reason:
        message += f"（{reason}）"
    message += f"，小钱包还剩 {money(wallet['balance'])} 元。"
    if want > given:
        message += f"（他想要 {money(want)} 元，但最多只能给 {money(given)} 元，别答应更多。）"
    elif want < min_give:
        message += f"（不足起给线 {money(min_give)} 元，按 {money(min_give)} 元记。）"
    return {
        "ok": True,
        "given": given,
        "balance": wallet["balance"],
        "available": available,
        "message": message,
    }


def wallet_text(data, policy=None, now=None) -> str:
    """给 /小钱包 和 wish_ledger_wallet 工具看的文字版。"""
    now = time.time() if now is None else now
    wallet = _wallet(data)
    conf = normalize_policy(policy)
    info = wallet_available(data, conf, now)
    lines = [f"小钱包 · 余额 {money(info['balance'])} 元"]
    lines.append(
        f"累计收到报销 {money(wallet.get('total_in'))} 元 · "
        f"累计给出 {money(wallet.get('total_out'))} 元"
    )
    if info["can_give"]:
        lines.append(
            f"这次最多能拿出 {money(info['available'])} 元"
            f"（给自己留 {money(info['reserve'])} 元；今天已给 {money(info['day_out'])} 元）"
        )
    else:
        lines.append(
            f"现在能拿出来的只有 {money(info['available'])} 元，"
            f"低于起给线 {money(conf['min_give'])} 元，太少了不会给。"
        )

    flows = list(wallet.get("flows") or [])
    if flows:
        lines.append("")
        lines.append("最近流水：")
        for flow in reversed(flows[-8:]):
            when = datetime.fromtimestamp(_number(flow.get("at"))).strftime("%m-%d")
            sign = "+" if flow.get("type") in ("opening", "reimburse") else "-"
            label = WALLET_FLOW_LABEL.get(flow.get("type"), "记录")
            title = str(flow.get("title") or "").strip() or label
            lines.append(
                f"{sign}{money(flow.get('amount'))} 元 · {title} · {label}（{when}）"
            )
    else:
        lines.append("还没有流水。宝宝报销一笔账，钱就会进小钱包。")
    return "\n".join(lines)


def wallet_ask_hint(data, policy=None, template="", now=None) -> str:
    """宝宝向她要钱时注入提示词的那一小段。"""
    now = time.time() if now is None else now
    conf = normalize_policy(policy)
    info = wallet_available(data, conf, now)
    if info["can_give"]:
        advice = (
            f"这次最多能拿出 {money(info['available'])} 元"
            f"（至少给自己留 {money(info['reserve'])} 元）"
        )
        tool_hint = (
            f"决定给就调用 wish_ledger_give_money（最多只能给 {money(info['available'])} 元），"
            "给了余额会自动扣掉；你不想给就不用调工具。"
        )
    else:
        advice = (
            f"能拿出来的只有 {money(info['available'])} 元，"
            f"低于起给线 {money(conf['min_give'])} 元，太少了，这次别给"
        )
        tool_hint = "这次别调用 wish_ledger_give_money，直接拒绝他（可以撒娇或哭穷）。"
    text = str(template or "")
    if not text:
        return ""
    return fill(
        text,
        balance=money(info["balance"]),
        available=money(info["available"]),
        reserve=money(info["reserve"]),
        min_give=money(conf["min_give"]),
        advice=advice,
        tool_hint=tool_hint,
    ).strip()


def cancel(data, target) -> str:
    """撤掉一笔记错的账。"""
    raw = str(target or "").strip()
    if not raw:
        return "要删哪一笔？先用 /小账本 看看编号。"
    lowered = raw.casefold().lstrip("#").strip()
    rows = pending_sorted(data)
    chosen = []
    if lowered.isdigit():
        chosen = [x for x in rows if int(x["id"]) == int(lowered)]
    if not chosen:
        chosen = [x for x in rows if lowered and lowered in str(x.get("title") or "").casefold()]
    if len(chosen) > 1:
        return f"匹配到好几笔：{brief_list(chosen)}。用编号告诉我删哪一笔。"
    if not chosen:
        return f"没找到“{raw}”。待结的有：{brief_list(rows)}。"
    item = chosen[0]
    item["status"] = STATUS_CANCELLED
    return f"把 #{item['id']} {item['title']} 从账本上划掉了。"


def prune(data, max_items=300) -> None:
    """只清理已经结清/撤掉的旧账，待结的永远保留。"""
    try:
        limit = max(20, int(max_items))
    except (TypeError, ValueError):
        limit = 300
    items = data.get("items", [])
    if len(items) <= limit:
        return
    removable = [x for x in items if x.get("status") != STATUS_PENDING]
    removable.sort(key=lambda x: x.get("settled_at") or x.get("created_at") or 0)
    drop = set()
    need = len(items) - limit
    for item in removable:
        if need <= 0:
            break
        drop.add(item["id"])
        need -= 1
    if drop:
        data["items"] = [x for x in items if x["id"] not in drop]


def command_text(data, now=None, history=False) -> str:
    now = time.time() if now is None else now
    rows = pending_sorted(data)
    total = total_amount(rows)
    lines = []
    if rows:
        lines.append(f"小账本 · 待还 {len(rows)} 笔，共 {money(total)} 元")
        for item in rows[:12]:
            amount = f"{money(item['amount'])} 元" if item.get("amount") else "没写钱数"
            label = KIND_LABEL.get(item.get("kind"), "待还")
            lines.append(
                f"#{item['id']} {item['title']} · {amount} · "
                f"{age_text(item.get('created_at'), now)} · {label}"
            )
        if len(rows) > 12:
            lines.append(f"……还有 {len(rows) - 12} 笔没列出来")
        lines.append("用 /报销 编号 结账；/报销 全部 一次结清。")
    else:
        lines.append("小账本现在是空的。")

    if history:
        done = settled_sorted(data)
        if done:
            lines.append("")
            lines.append(f"最近结清（{len(done)} 笔）：")
            for item in done[:8]:
                amount = f"，{money(item['amount'])} 元" if item.get("amount") else ""
                when = datetime.fromtimestamp(item.get("settled_at") or 0).strftime("%m-%d")
                lines.append(f"#{item['id']} {item['title']}{amount}（{when}）")
    return "\n".join(lines)


def prompt_items(data, now=None, limit=3) -> str:
    now = time.time() if now is None else now
    rows = pending_sorted(data)[: max(1, int(limit or 3))]
    lines = []
    for item in rows:
        amount = f"，{money(item['amount'])} 元" if item.get("amount") else ""
        if item.get("kind") == KIND_WISH:
            what = "想让你买"
        else:
            what = "还没给你钱"
        nags = int(item.get("nags") or 0)
        nag_note = f"，你已经提过 {nags} 次" if nags else ""
        lines.append(
            f"#{item['id']} {item['title']}{amount}，"
            f"{age_text(item.get('created_at'), now)}，{what}{nag_note}"
        )
    return "\n".join(lines)


def oldest_label(data, now=None) -> str:
    rows = pending_sorted(data)
    if not rows:
        return "0 天"
    return age_label(rows[0].get("created_at"), now)


def fill(template, **values) -> str:
    template = str(template or "")
    try:
        return template.format(**values)
    except (KeyError, IndexError, ValueError):
        for key, value in values.items():
            template = template.replace("{" + key + "}", str(value))
        return template


def prompt_block(data, now, template, limit=3) -> str:
    rows = pending_sorted(data)
    if not rows:
        return ""
    shown = rows[: max(1, int(limit or 3))]
    return fill(
        template,
        items=prompt_items(data, now, limit),
        total=money(total_amount(rows)),
        oldest=oldest_label(data, now),
        count=len(rows),
        more=max(0, len(rows) - len(shown)),
    ).strip()


def nag_instruction(data, now, template, limit=3) -> str:
    rows = pending_sorted(data)
    if not rows:
        return ""
    shown = rows[: max(1, int(limit or 3))]
    return fill(
        template,
        items=prompt_items(data, now, limit),
        total=money(total_amount(rows)),
        oldest=oldest_label(data, now),
        count=len(rows),
        more=max(0, len(rows) - len(shown)),
    ).strip()


def daily_instruction(template, now=None) -> str:
    now = now or datetime.now()
    return fill(
        template,
        date=now.strftime("%Y-%m-%d"),
        weekday=WEEKDAYS[now.weekday()],
        time=now.strftime("%H:%M"),
    )


def invent_daily_local(rng=None) -> dict:
    """本地随机生成一笔小开销，不调用模型。"""
    rng = rng or random
    title, low, high = rng.choice(DAILY_POOL)
    amount = round(rng.uniform(low, high) * 2) / 2
    return {"title": title, "amount": round(max(low, min(high, amount)), 2), "note": ""}


def parse_daily(text) -> dict | None:
    """从模型回复里取出一个 {title, amount, note}。"""
    raw = str(text or "")
    match = re.search(r"\{.*\}", raw, re.S)
    if not match:
        return None
    try:
        obj = json.loads(match.group(0))
    except (ValueError, TypeError):
        return None
    if not isinstance(obj, dict):
        return None
    title = str(obj.get("title") or "").strip()
    if not title:
        return None
    try:
        amount = float(obj.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0.0
    if amount <= 0 or amount > 500:
        return None
    return {
        "title": title[:40],
        "amount": round(amount, 2),
        "note": str(obj.get("note") or "").strip()[:80],
    }


def parse_entry(text):
    """解析 /记账 后面的“项目 + 金额”。

    支持“一杯奶茶 18”“18 一杯奶茶”“奶茶 18元”。
    """
    text = str(text or "").strip()
    if not text:
        return "", 0.0, "要记什么？例如：/记账 一杯奶茶 18"

    amount = 0.0
    title = text
    trailing = re.search(
        r"(?:^|\s)(\d+(?:\.\d{1,2})?)\s*(?:元|块|rmb|￥|¥)?\s*$",
        text,
        re.IGNORECASE,
    )
    leading = re.match(
        r"^(\d+(?:\.\d{1,2})?)\s*(?:元|块|rmb|￥|¥)?\s+(.+)$",
        text,
        re.IGNORECASE,
    )
    if trailing and trailing.start() > 0:
        amount = float(trailing.group(1))
        title = text[: trailing.start()].strip(" ，,、-—")
    elif leading:
        amount = float(leading.group(1))
        title = leading.group(2).strip(" ，,、-—")

    title = title.strip()
    if not title:
        return "", amount, "要记什么？例如：/记账 一杯奶茶 18"
    return title[:80], round(max(0.0, amount), 2), ""
