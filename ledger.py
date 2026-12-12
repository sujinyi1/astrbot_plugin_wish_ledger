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


def empty_data() -> dict:
    return {"version": 1, "seq": 0, "items": [], "meta": {}}


def _number(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def normalize(data) -> dict:
    """把从 KV 里读出来的任意数据整理成固定结构。"""
    if not isinstance(data, dict):
        data = {}
    out = empty_data()
    out["version"] = 1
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
