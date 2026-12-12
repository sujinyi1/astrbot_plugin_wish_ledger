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
