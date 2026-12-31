#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查 meta.last_checked 是否该重新核对了。

核对日期不会自动更新，也不该被删掉——过期本身就是「该人工看一遍了」的信号。
maintenance workflow 跑这个脚本，过期时退出码非 0，据此开一条 issue 提醒。

用法:
    python scripts/stale_check.py                      人看的单行
    python scripts/stale_check.py --markdown           输出 issue 正文用的 Markdown
    python scripts/stale_check.py --json               机器可读
    python scripts/stale_check.py --today 2027-01-01   覆盖「今天」，测试用

退出码:
    0 未过期
    1 已过期（严格大于 stale_after_days，与 render.py 的提示同一口径）
    2 清单读不了或字段不合法
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA = ROOT / "data" / "versions.yaml"
DEFAULT_STALE_DAYS = 45


def parse_date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def evaluate(data: dict, today: date) -> dict:
    """算核对日龄。返回的字段都是 JSON 友好的基本类型。

    过期判定与 render.py 的 warn_anchor 保持一致：严格大于阈值才算过期，
    所以正好第 45 天不提醒，第 46 天才提醒。
    """
    meta = data.get("meta") if isinstance(data, dict) else None
    if not isinstance(meta, dict):
        raise ValueError("清单缺少 meta 段")

    anchor = parse_date(meta.get("last_checked"))
    if anchor is None:
        raise ValueError(f"meta.last_checked 不是合法日期：{meta.get('last_checked')!r}")

    raw_limit = meta.get("stale_after_days")
    if raw_limit is None:
        limit = DEFAULT_STALE_DAYS
    else:
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            raise ValueError(f"meta.stale_after_days 必须是整数：{raw_limit!r}")
        if limit <= 0:
            raise ValueError("meta.stale_after_days 必须大于 0")

    days = (today - anchor).days
    overdue = days - limit

    # 自动同步会写入晚于 last_checked 的 released，这不是错误；
    # 但在提醒里列出来，人工核对时能顺手确认这些新版本。
    ahead = []
    for v in data.get("variants") or []:
        if not isinstance(v, dict):
            continue
        released = parse_date(v.get("released"))
        if released and released > anchor:
            ahead.append(
                {
                    "id": v.get("id") or "",
                    "name": v.get("name") or "",
                    "released": released.isoformat(),
                }
            )

    return {
        "last_checked": anchor.isoformat(),
        "today": today.isoformat(),
        "age_days": days,
        "stale_after_days": limit,
        "stale": days > limit,
        "overdue_days": max(0, overdue),
        "ahead": ahead,
    }


def plain_line(result: dict) -> str:
    if result["stale"]:
        return (
            f"已过期：meta.last_checked 是 {result['last_checked']}，"
            f"距今 {result['age_days']} 天，超过 {result['stale_after_days']} 天阈值 "
            f"{result['overdue_days']} 天，请重新核对。"
        )
    left = result["stale_after_days"] - result["age_days"]
    return (
        f"未过期：meta.last_checked 是 {result['last_checked']}，"
        f"距今 {result['age_days']} 天，阈值 {result['stale_after_days']} 天，"
        f"还可再等 {left} 天。"
    )


def markdown_report(result: dict) -> str:
    out: list[str] = []
    if not result["stale"]:
        out.append(
            f"清单核对日期正常：`meta.last_checked` 为 `{result['last_checked']}`，"
            f"距今 {result['age_days']} 天，阈值 {result['stale_after_days']} 天。"
        )
        return "\n".join(out)

    out.append(
        f"清单的「最后核对」停在 `{result['last_checked']}`，"
        f"距今 {result['age_days']} 天，超过阈值 {result['stale_after_days']} 天 "
        f"{result['overdue_days']} 天。"
    )
    out.append("")
    out.append("核对日期过期后，表格里的状态、版本号和链接可能已经不准了，需要人工过一遍。")

    ahead = result.get("ahead") or []
    if ahead:
        out.append("")
        out.append(
            f"**这些条目在核对日之后有发布记录**（自动同步写入，不是错误，核对时顺手确认）："
        )
        out.append("")
        for item in ahead:
            name = f"{item['name']}（`{item['id']}`）" if item.get("name") else f"`{item['id']}`"
            out.append(f"- {name} · `{item['released']}`")

    out.append("")
    out.append("**怎么处理**")
    out.append("")
    out.append("1. 逐个打开 `data/versions.yaml` 里各条目的链接，确认版本、状态、链接是否还成立")
    out.append("2. 把 `meta.last_checked` 改成核对当天的日期")
    out.append("3. 运行 `python scripts/render.py`，连同 `README.md`、`README.en.md`、`docs/index.html` 一起提交")
    out.append("4. 核对完成后关掉这条 issue")
    out.append("")
    out.append(
        f"> 提醒频率：阈值 `stale_after_days` 为 {result['stale_after_days']} 天，"
        "在 `data/versions.yaml` 的 `meta` 段修改。"
    )
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="检查清单的核对日期是否过期")
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA, help="清单路径")
    ap.add_argument("--markdown", action="store_true", help="输出 issue 正文用的 Markdown")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--today", help="覆盖今天的日期（YYYY-MM-DD），调试与测试用")
    args = ap.parse_args(argv)

    today = date.today()
    if args.today:
        parsed = parse_date(args.today)
        if parsed is None:
            print(f"--today 不是合法日期：{args.today!r}", file=sys.stderr)
            return 2
        today = parsed

    try:
        data = yaml.safe_load(args.data.read_text(encoding="utf-8"))
        result = evaluate(data, today)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        message = str(exc)
        print(f"无法检查核对日期：{message}", file=sys.stderr)
        if args.json:
            print(json.dumps({"error": message}, ensure_ascii=False, indent=2))
        elif args.markdown:
            print(
                "自动检查核对日期失败：" + message + "\n\n"
                "请检查 `data/versions.yaml` 的 `meta` 段是否完整、日期格式是否为 `YYYY-MM-DD`。"
            )
        return 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.markdown:
        print(markdown_report(result))
    else:
        print(plain_line(result))

    return 1 if result["stale"] else 0


if __name__ == "__main__":
    sys.exit(main())
