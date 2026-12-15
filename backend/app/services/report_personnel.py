"""新报告参测人员自动生成规则。

仅用于本次改动后由系统创建的报告；历史报告和 Word 导入报告不经过此服务。
"""
from __future__ import annotations

import random
import secrets

from app.models import TestingPlan, User

AUTO_TESTER_LEAD = "邢博宇"
AUTO_TESTER_FALLBACK_POOL = ("薛田泽", "刘子帅", "许宁安")
AUTO_TESTER_LIMIT = 3


def _user_name(user: User) -> str:
    return (user.realname or user.username or "").strip()


def build_auto_testers(
    plan: TestingPlan | None,
    *,
    rng: random.Random | None = None,
) -> list[str]:
    """生成固定三人的参测人员：邢博宇 → 认领者 → 候选池随机补齐。"""
    names = [AUTO_TESTER_LEAD]
    if plan is not None:
        for user in plan.testers:
            name = _user_name(user)
            if name and name not in names:
                names.append(name)
            if len(names) >= AUTO_TESTER_LIMIT:
                break

    if len(names) < AUTO_TESTER_LIMIT:
        candidates = [name for name in AUTO_TESTER_FALLBACK_POOL if name not in names]
        needed = min(AUTO_TESTER_LIMIT - len(names), len(candidates))
        chooser = rng or secrets.SystemRandom()
        names.extend(chooser.sample(candidates, needed))
    return names[:AUTO_TESTER_LIMIT]


def build_auto_author(
    plan: TestingPlan | None,
    *,
    rng: random.Random | None = None,
) -> str:
    """生成写入 ``Report.author`` 的三人名单。"""
    return "、".join(build_auto_testers(plan, rng=rng))
