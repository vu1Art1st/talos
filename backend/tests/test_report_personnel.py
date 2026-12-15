"""新报告参测人员生成规则单测。"""
import random
from types import SimpleNamespace

from app.services.report_personnel import (
    AUTO_TESTER_FALLBACK_POOL,
    AUTO_TESTER_LEAD,
    build_auto_author,
    build_auto_testers,
)


def _plan(*names: str):
    return SimpleNamespace(
        testers=[SimpleNamespace(realname=name, username=f"u_{i}") for i, name in enumerate(names)]
    )


def test_auto_testers_no_plan_fills_three_distinct():
    names = build_auto_testers(None, rng=random.Random(7))
    assert names[0] == AUTO_TESTER_LEAD
    assert len(names) == 3
    assert len(set(names)) == 3
    assert set(names[1:]) <= set(AUTO_TESTER_FALLBACK_POOL)


def test_auto_testers_follow_claim_order_and_truncate():
    names = build_auto_testers(_plan("邢博宇", "许宁安", "薛田泽", "刘子帅"))
    assert names == ["邢博宇", "许宁安", "薛田泽"]


def test_auto_testers_exclude_lead_and_fill_from_remaining_pool():
    names = build_auto_testers(_plan("薛田泽"), rng=random.Random(1))
    assert names[0] == "邢博宇"
    assert names[1] == "薛田泽"
    assert names[2] in {"刘子帅", "许宁安"}
    assert len(set(names)) == 3


def test_auto_author_joins_with_chinese_enumeration_comma():
    assert build_auto_author(_plan("刘子帅", "许宁安")) == "邢博宇、刘子帅、许宁安"
