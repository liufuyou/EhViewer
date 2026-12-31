#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""针对生成器与同步脚本里那些「纯函数」的回归测试。

只测不依赖网络、不依赖当前日期的逻辑。跑法：
    python -m unittest discover -s scripts -p "test_*.py"
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


render = load("render")
sync = load("sync_releases")
policy = load("check_workflow_policy")
stale = load("stale_check")


class TestStatus(unittest.TestCase):
    ANCHOR = date(2026, 11, 21)

    def status(self, released, **kw):
        v = {"id": "x", "group": "recommended", "name": "X", "platform": "Android"}
        if released is not None:
            v["released"] = released
        v.update(kw)
        return render.effective_status(v, self.ANCHOR, 60, 180)

    def test_boundaries(self):
        # 正好 60 天仍是活跃，61 天落进「更新较少」
        self.assertEqual(self.status(date(2026, 9, 22)), "active")
        self.assertEqual(self.status(date(2026, 9, 21)), "low")
        self.assertEqual(self.status(date(2026, 5, 25)), "low")
        self.assertEqual(self.status(date(2026, 5, 24)), "dormant")

    def test_manual_status_wins(self):
        self.assertEqual(self.status(date(2020, 1, 1), status="archived"), "archived")
        self.assertEqual(self.status(None, status="taken_down"), "taken_down")

    def test_released_after_anchor_is_active_not_crash(self):
        # 自动同步写入的新版本可能晚于 last_checked：不能崩，按活跃算
        self.assertEqual(self.status(date(2026, 12, 20)), "active")


class TestFormatting(unittest.TestCase):
    def test_fmt_version(self):
        self.assertEqual(render.fmt_version("v1.8.14"), "1.8.14")
        self.assertEqual(render.fmt_version("V2.0.2.7"), "2.0.2.7")
        self.assertEqual(render.fmt_version(None), "—")

    def test_cell_escapes_pipe(self):
        self.assertEqual(render.cell("a|b"), "a\\|b")
        self.assertEqual(render.cell(""), "—")

    def test_display_name(self):
        v = {"name": "EhViewer SXJ", "nickname_zh": "新绿 E", "nickname_en": "New Green E"}
        self.assertEqual(render.display_name(v, "zh"), "EhViewer SXJ（新绿 E）")
        self.assertEqual(render.display_name(v, "en"), "EhViewer SXJ (New Green E)")


class TestSecuritySignals(unittest.TestCase):
    def hits(self, text):
        return sync.security_signals(text)[1]

    def test_rce_word_boundary(self):
        for s in ("source code cleanup", "resource loading", "Force refresh", "commerce-free"):
            self.assertEqual(self.hits(s), [], f"{s!r} 不该被判为安全问题")

    def test_real_signal_still_detected(self):
        self.assertIn("rce", self.hits("Fixes a remote RCE in the parser"))
        self.assertIn("security", self.hits("Security fix for login"))
        self.assertIn("漏洞", self.hits("修复一个漏洞"))

    def test_cve(self):
        cves, hits = sync.security_signals("Patches CVE-2026-12345")
        self.assertEqual(cves, ["CVE-2026-12345"])
        self.assertIn("cve-", hits)


class TestSummary(unittest.TestCase):
    def test_strips_html_and_pipes(self):
        s = sync.one_line_summary("<script>alert(1)</script> fix | crash")
        self.assertNotIn("<", s)
        self.assertNotIn("|", s)

    def test_skips_badges_and_separators(self):
        body = "[![build](x)](y)\n---\n\nActual note here"
        self.assertEqual(sync.one_line_summary(body), "Actual note here")

    def test_truncates(self):
        long = "a" * 200
        self.assertTrue(sync.one_line_summary(long).endswith("…"))


class TestVersionCompare(unittest.TestCase):
    def test_numeric_order(self):
        self.assertTrue(sync.is_newer("2.0.2.10", "2.0.2.7"))
        self.assertTrue(sync.is_newer("1.8.14", "1.8.9"))
        self.assertFalse(sync.is_newer("1.8.14", "v1.8.14"))

    def test_trailing_zero(self):
        self.assertFalse(sync.is_newer("1.9.0", "1.9"))
        self.assertTrue(sync.is_newer("1.9.0", "1.8.9"))


class TestYamlLineEditing(unittest.TestCase):
    SAMPLE = [
        "variants:",
        "  - id: a",
        "    name: A",
        "    version: 1.0.0",
        "    released: 2026-01-01",
        "  - id: b",
        "    name: B",
    ]

    def test_set_field_inserts_in_order(self):
        lines = list(self.SAMPLE)
        self.assertTrue(sync.set_field(lines, "a", "latest_summary", "hello"))
        self.assertIn("    released: 2026-01-01", lines)
        self.assertIn("    latest_summary: hello", lines)
        self.assertTrue(lines.index("    latest_summary: hello") > lines.index("    released: 2026-01-01"))

    def test_set_field_idempotent(self):
        lines = list(self.SAMPLE)
        sync.set_field(lines, "a", "version", "2.0.0")
        self.assertFalse(sync.set_field(lines, "a", "version", "2.0.0"))
        self.assertEqual(lines.count("    version: 2.0.0"), 1)

    def test_del_field(self):
        lines = list(self.SAMPLE)
        sync.set_field(lines, "a", "security_level", "suspected")
        self.assertTrue(sync.del_field(lines, "a", "security_level"))
        self.assertFalse(sync.del_field(lines, "a", "security_level"))
        self.assertNotIn("    security_level: suspected", lines)
        # 不该动到别的变体
        self.assertIn("  - id: b", lines)

    def test_field_update_only_hits_target_variant(self):
        lines = list(self.SAMPLE)
        sync.set_field(lines, "b", "version", "9.9.9")
        self.assertIn("    version: 1.0.0", lines)
        self.assertIn("    version: 9.9.9", lines)


class TestPolicyGuard(unittest.TestCase):
    def check(self, text):
        tmp = ROOT / "scripts" / "_tmp_policy_test.yml"
        tmp.write_text(text, encoding="utf-8")
        try:
            return policy.check_file(tmp)
        finally:
            tmp.unlink(missing_ok=True)

    def good(self, extra=""):
        return (
            "name: t\n"
            "on:\n"
            "  push:\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  x:\n"
            "    steps:\n"
            "      - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4.4.0\n"
            + extra
        )

    def test_good_file_passes(self):
        self.assertEqual(self.check(self.good()), [])

    def test_inline_on_catches_trigger(self):
        text = (
            "name: t\n"
            "on: [push, pull_request_target]\n"
            "permissions:\n"
            "  contents: read\n"
        )
        self.assertTrue(any("R1" in p for p in self.check(text)))

    def test_any_indent_catches_trigger(self):
        text = self.good("        pull_request_target: {}\n")
        self.assertTrue(any("R1" in p for p in self.check(text)))

    def test_pinned_required(self):
        text = self.good("      - uses: actions/checkout@v4\n")
        self.assertTrue(any("R4" in p for p in self.check(text)))


class TestValidate(unittest.TestCase):
    """构造一份最小清单，验证 validate 的关键规则。"""

    def base(self, **over):
        data = {
            "meta": {
                "last_checked": date(2026, 11, 21),
                "active_within_days": 60,
                "dormant_after_days": 180,
            },
            "groups": [{"id": "recommended", "zh": "推荐", "en": "Recommended"}],
            "variants": [
                {
                    "id": "a",
                    "group": "recommended",
                    "name": "A",
                    "platform": "Android",
                    "version": "1.0.0",
                    "released": date(2026, 11, 1),
                    "url": "https://github.com/o/r/releases",
                }
            ],
        }
        data.update(over)
        return data

    def test_valid_passes(self):
        render.validate(self.base())

    def test_released_after_last_checked_allowed(self):
        # 自动同步会写入晚于 last_checked 的 released，不该被拦
        d = self.base()
        d["variants"][0]["released"] = date.today()
        render.validate(d)

    def test_future_released_rejected(self):
        d = self.base()
        d["variants"][0]["released"] = date(2999, 1, 1)
        with self.assertRaises(SystemExit):
            render.validate(d)

    def test_duplicate_id_rejected(self):
        d = self.base()
        d["variants"].append(dict(d["variants"][0]))
        with self.assertRaises(SystemExit):
            render.validate(d)

    def test_bad_platform_bucket_rejected(self):
        d = self.base()
        d["variants"][0]["platforms"] = ["android", "toaster"]
        with self.assertRaises(SystemExit):
            render.validate(d)


class TestStaleCheck(unittest.TestCase):
    """核对日期过期检查：阈值口径必须和 render 的提示一致。"""

    def data(self, checked, limit=45, released=None):
        meta = {"last_checked": checked}
        if limit is not None:
            meta["stale_after_days"] = limit
        variants = [{"id": "a", "name": "A", "released": released}] if released else []
        return {"meta": meta, "variants": variants}

    def test_boundary_matches_warn_anchor(self):
        # 正好 45 天不算过期，第 46 天才算
        r = stale.evaluate(self.data(date(2026, 11, 21)), date(2027, 1, 5))
        self.assertEqual(r["age_days"], 45)
        self.assertFalse(r["stale"])
        r = stale.evaluate(self.data(date(2026, 11, 21)), date(2027, 1, 6))
        self.assertEqual(r["age_days"], 46)
        self.assertTrue(r["stale"])
        self.assertEqual(r["overdue_days"], 1)

    def test_default_limit_when_missing(self):
        r = stale.evaluate(self.data(date(2026, 11, 21), limit=None), date(2027, 1, 6))
        self.assertEqual(r["stale_after_days"], 45)
        self.assertTrue(r["stale"])

    def test_ahead_versions_listed(self):
        d = self.data(date(2026, 11, 21), released=date(2026, 12, 20))
        r = stale.evaluate(d, date(2027, 1, 6))
        self.assertEqual([x["id"] for x in r["ahead"]], ["a"])
        md = stale.markdown_report(r)
        self.assertIn("`a`", md)
        self.assertIn("2026-12-20", md)

    def test_bad_input_rejected(self):
        with self.assertRaises(ValueError):
            stale.evaluate({"meta": {"last_checked": "not-a-date"}, "variants": []}, date(2027, 1, 6))
        with self.assertRaises(ValueError):
            stale.evaluate({"meta": {"last_checked": date(2026, 11, 21), "stale_after_days": 0}}, date(2027, 1, 6))
        with self.assertRaises(ValueError):
            stale.evaluate({"variants": []}, date(2027, 1, 6))

    def test_markdown_has_action_steps(self):
        r = stale.evaluate(self.data(date(2026, 11, 21)), date(2027, 1, 6))
        md = stale.markdown_report(r)
        self.assertIn("2026-11-21", md)
        self.assertIn("meta.last_checked", md)
        self.assertIn("scripts/render.py", md)

    def test_cli_exit_codes(self):
        import contextlib
        import io

        sink = io.StringIO()
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            self.assertEqual(stale.main(["--today", "2026-11-21"]), 0)
            self.assertEqual(stale.main(["--today", "2027-01-06"]), 1)
            self.assertEqual(stale.main(["--today", "oops"]), 2)


class TestGeneratedPage(unittest.TestCase):
    def test_page_has_guide_and_security_note(self):
        html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="guide"', html)
        self.assertIn('"securityNote"', html)
        self.assertIn('"safety"', html)

    def test_page_json_is_escaped(self):
        html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("</script>", html.split("<script>const DATA = ", 1)[1].split(";</script>", 1)[0])


if __name__ == "__main__":
    unittest.main()
