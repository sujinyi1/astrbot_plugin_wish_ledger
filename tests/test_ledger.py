# -*- coding: utf-8 -*-
"""不依赖 AstrBot 的纯逻辑测试：直接 python tests/test_ledger.py。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ledger  # noqa: E402


def _data(*items):
    data = ledger.empty_data()
    for kind, title, amount in items:
        ledger.add_item(data, kind, title, amount)
    return data


def test_settle_single_without_target():
    data = _data(("expense", "一杯奶茶", 18))
    chosen, error = ledger.settle(data, "")
    assert not error, error
    assert len(chosen) == 1
    assert ledger.pending(data) == []
    assert ledger.settled_sorted(data)[0]["title"] == "一杯奶茶"


def test_settle_multiple_without_target_asks():
    data = _data(("expense", "奶茶", 18), ("wish", "小熊挂件", 39))
    chosen, error = ledger.settle(data, "")
    assert chosen == []
    assert "要结哪一笔" in error
    assert len(ledger.pending(data)) == 2


def test_settle_all():
    data = _data(("expense", "奶茶", 18), ("wish", "小熊挂件", 39))
    chosen, error = ledger.settle(data, "全部")
    assert not error, error
    assert len(chosen) == 2
    assert ledger.pending(data) == []


def test_settle_by_keyword():
    data = _data(("expense", "奶茶", 18), ("wish", "小熊挂件", 39))
    chosen, error = ledger.settle(data, "挂件")
    assert not error, error
    assert [x["title"] for x in chosen] == ["小熊挂件"]
    assert [x["title"] for x in ledger.pending(data)] == ["奶茶"]


def test_settle_unknown_keyword():
    data = _data(("expense", "奶茶", 18))
    chosen, error = ledger.settle(data, "火锅")
    assert chosen == []
    assert "没找到" in error


def test_invent_daily_local_bounds():
    for _ in range(500):
        item = ledger.invent_daily_local()
        assert item["title"]
        assert 3 <= item["amount"] <= 60, item
        assert item["amount"] * 2 == int(item["amount"] * 2)


def test_prompt_block_fills_short_template():
    data = _data(("expense", "奶茶", 18), ("wish", "小熊挂件", 39))
    block = ledger.prompt_block(
        data,
        1_700_000_000,
        "（小账本）{items}\n共 {total} 元，{count} 笔，最久 {oldest}。",
        2,
    )
    assert "奶茶" in block
    assert "57" in block
    assert "2 笔" in block
    assert "{" not in block


def test_money_format():
    assert ledger.money(18) == "18"
    assert ledger.money(18.5) == "18.5"
    assert ledger.money(0) == "0"


def _wallet_data(balance, now=1_700_000_000):
    data = _data(("expense", "测试开销", balance))
    chosen, error = ledger.settle(data, "", now)
    assert not error, error
    assert ledger.credit_reimburse(data, chosen, now) == round(balance, 2)
    return data


def test_opening_wallet_from_v1_settled_items():
    old = {
        "version": 1,
        "seq": 4,
        "items": [
            {"id": 1, "kind": "wish", "title": "小蛋糕", "amount": 0,
             "status": "settled", "settled_at": 100},
            {"id": 2, "kind": "expense", "title": "杨枝甘露", "amount": 16,
             "status": "settled", "settled_at": 200},
            {"id": 3, "kind": "expense", "title": "芒果千层", "amount": 20.5,
             "status": "settled", "settled_at": 300},
            {"id": 4, "kind": "expense", "title": "待报销", "amount": 10,
             "status": "pending", "created_at": 400},
        ],
        "meta": {"session": "test"},
    }
    data = ledger.normalize(old)
    assert data["version"] == 2
    wallet = data["wallet"]
    assert wallet["balance"] == 36.5, wallet
    assert wallet["total_in"] == 36.5
    assert len(wallet["flows"]) == 1
    assert wallet["flows"][0]["type"] == "opening"
    assert wallet["flows"][0]["amount"] == 36.5
    assert wallet["flows"][0]["ref"] == 0
    # 再次整理不能重复转入。
    again = ledger.normalize(data)
    assert again["wallet"]["balance"] == 36.5
    assert len(again["wallet"]["flows"]) == 1


def test_settle_with_amount_credits_wallet_once():
    data = _data(("expense", "奶茶", 18), ("wish", "小熊挂件", 39),
                 ("wish", "抱抱", 0))
    chosen, error = ledger.settle(data, "全部", 1_700_000_000)
    assert not error, error
    credited = ledger.credit_reimburse(data, chosen, 1_700_000_001)
    assert credited == 57
    wallet = data["wallet"]
    assert wallet["balance"] == 57
    assert wallet["total_in"] == 57
    assert [f["type"] for f in wallet["flows"]] == ["reimburse", "reimburse"]
    assert sorted(f["ref"] for f in wallet["flows"]) == [1, 2]
    # 同一批账目不会重复入账。
    assert ledger.credit_reimburse(data, chosen, 1_700_000_002) == 0
    assert wallet["balance"] == 57


def test_wallet_limits_and_reserve():
    data = _wallet_data(65)
    info = ledger.wallet_available(data, None, 1_700_000_000)
    assert info["balance"] == 65
    assert info["reserve"] == 19.5, info
    assert info["available"] == 45.5, info
    assert info["can_give"] is True

    small = _wallet_data(12)
    info = ledger.wallet_available(small, None, 1_700_000_000)
    assert info["reserve"] == 5, info
    assert info["available"] == 7, info

    too_little = _wallet_data(6)
    info = ledger.wallet_available(too_little, None, 1_700_000_000)
    assert info["reserve"] == 5, info
    assert info["available"] == 1, info
    assert info["can_give"] is False


def test_give_money_refuses_below_min_give():
    data = _wallet_data(6)
    result = ledger.give_money(data, 5, "借他", None, 1_700_000_000)
    assert result["ok"] is False
    assert result["given"] == 0
    assert data["wallet"]["balance"] == 6
    assert data["wallet"]["flows"][-1]["type"] == "reimburse"


def test_give_money_clamps_to_available_and_records_flow():
    data = _wallet_data(65)
    result = ledger.give_money(data, 80, "借他应急", None, 1_700_000_000)
    assert result["ok"] is True
    assert result["given"] == 45.5, result
    wallet = data["wallet"]
    assert wallet["balance"] == 19.5
    assert wallet["total_out"] == 45.5
    assert wallet["day_out"] == 45.5
    flow = wallet["flows"][-1]
    assert flow["type"] == "give"
    assert flow["amount"] == 45.5
    assert flow["title"] == "借他应急"
    assert "45.5" in result["message"]


def test_give_money_small_request_rounded_up_to_min():
    data = _wallet_data(30)
    result = ledger.give_money(data, 2, "请他喝水", None, 1_700_000_000)
    assert result["ok"] is True
    assert result["given"] == 5, result
    assert data["wallet"]["balance"] == 25
    # 0 或负数不会给钱。
    zero = ledger.give_money(data, 0, "", None, 1_700_000_001)
    assert zero["ok"] is False
    assert data["wallet"]["balance"] == 25


def test_daily_limit_and_reset():
    day1 = 1_767_000_000
    day2 = day1 + 86400
    data = _wallet_data(400, day1)
    first = ledger.give_money(data, 50, "", None, day1)
    second = ledger.give_money(data, 50, "", None, day1 + 60)
    assert first["ok"] and first["given"] == 50
    assert second["ok"] and second["given"] == 50
    third = ledger.give_money(data, 50, "", None, day1 + 120)
    assert third["ok"] is False
    assert data["wallet"]["balance"] == 300
    info = ledger.wallet_available(data, None, day2)
    assert info["day_out"] == 0
    assert info["available"] == 50
    next_day = ledger.give_money(data, 50, "", None, day2)
    assert next_day["ok"] is True
    assert next_day["given"] == 50


def test_wallet_text_and_ask_hint():
    data = _wallet_data(65)
    text = ledger.wallet_text(data, None, 1_700_000_000)
    assert "余额 65 元" in text
    assert "累计收到报销 65 元" in text
    assert "最近流水" in text
    assert "报销入账" in text
    assert "45.5" in text

    template = "余额 {balance}；{advice}；{tool_hint}"
    rich = ledger.wallet_ask_hint(data, None, template, 1_700_000_000)
    assert "余额 65" in rich
    assert "45.5" in rich
    assert "wish_ledger_give_money" in rich

    poor = _wallet_data(6)
    poor_hint = ledger.wallet_ask_hint(poor, None, template, 1_700_000_000)
    assert "太少了，这次别给" in poor_hint
    assert "别调用 wish_ledger_give_money" in poor_hint
    assert "最多只能给" not in poor_hint


def test_wallet_flow_limit_keeps_balance():
    raw = ledger.empty_data()
    raw["wallet"]["balance"] = 99
    raw["wallet"]["total_in"] = 500
    raw["wallet"]["flows"] = [
        {"type": "reimburse", "amount": 1, "title": f"第{i}笔", "at": i, "ref": i}
        for i in range(1, 211)
    ]
    data = ledger.normalize(raw)
    assert data["wallet"]["balance"] == 99
    assert len(data["wallet"]["flows"]) == ledger.WALLET_FLOW_LIMIT
    assert data["wallet"]["flows"][0]["title"] == "第11笔"


if __name__ == "__main__":
    failures = 0
    for name, func in sorted(globals().items()):
        if name.startswith("test_") and callable(func):
            try:
                func()
                print("ok  ", name)
            except AssertionError as exc:
                failures += 1
                print("FAIL", name, "->", exc)
    sys.exit(1 if failures else 0)
