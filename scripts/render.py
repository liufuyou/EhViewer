#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 data/versions.yaml 生成 README.md、README.en.md 与 docs/index.html。

改版本只动 data/versions.yaml。这三份都是产物，手改会在下次生成时被覆盖。

用法:
    python scripts/render.py           生成
    python scripts/render.py --check   只校验是否与清单一致

改完把生成物一起提交。只交 yaml 不交生成物，CI 会判为不一致。

约定:
    - version 照抄 Release 标签，不要自己改格式，渲染时才统一去掉前导 v
    - released 填 Release 发布时间，不是仓库最后提交时间
    - group 必须是 groups 里定义过的 id，章节顺序就是 groups 的顺序
    - variants 的书写顺序就是表格行序，不自动排序
    - 分组写 collapsed: true 立即收起；写 collapse_after: YYYY-MM-DD 则到该日期才收起
    - meta.last_checked 是人工核对日：状态分档以它为准，README 顶部也印这个日期；
      它不会自动过期，也不该被删掉——过期日期本身就是「该重新核对了」的信号
    - 自动同步可能写入晚于 last_checked 的 released，这是正常的，渲染只提示不拦
    - 推上去之后 CI 会跑 --check，手改 README 会直接失败
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import quote

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit(
        "缺少依赖 pyyaml。请先运行：\n"
        "    python -m pip install -r scripts/requirements.txt"
    )

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "versions.yaml"
REPO = "liufuyou/EhViewer"
# Pages 用户站固定是 <owner>.github.io/<repo>/，只有域名部分小写
PAGES_OWNER, PAGES_REPO = REPO.split("/")
PAGES_URL = f"https://{PAGES_OWNER.lower()}.github.io/{PAGES_REPO}/"

# 生成物里的溯源水印。看不见，但整站被扒走改名后仍是原始出处的证据：
# 数据指纹只取自 data/versions.yaml，不掺生成时间，否则每次提交都会变。
SOURCE_URL = f"https://github.com/{REPO}"


def data_fingerprint() -> str:
    return hashlib.sha256(DATA.read_bytes()).hexdigest()[:16]


def watermark() -> str:
    return (
        f"<!-- source: {SOURCE_URL} | canonical: {PAGES_URL} "
        f"| data-fingerprint: {data_fingerprint()} -->"
    )

STATUS_LABEL = {
    "active": ("活跃", "Active"),
    "low": ("更新较少", "Less active"),
    "dormant": ("停更", "Dormant"),
    "taken_down": ("已下架", "Taken down"),
    "archived": ("已归档", "Archived"),
}

# 只有下架/归档需要手写，其余按发布日期算
MANUAL_STATUS = ("taken_down", "archived")


def parse_date(value) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def effective_status(variant: dict, anchor: date, active_days: int, dormant_days: int) -> str:
    """显式状态（仅下架/归档）优先；否则按发布日期分三档。"""
    explicit = variant.get("status")
    if explicit in MANUAL_STATUS:
        return explicit
    released = parse_date(variant.get("released"))
    if released is None:
        return "active"
    age = (anchor - released).days
    if age <= active_days:
        return "active"
    if age <= dormant_days:
        return "low"
    return "dormant"


def cell(text: str | None) -> str:
    if text is None or text == "":
        return "—"
    return str(text).replace("|", "\\|")


def fmt_version(value) -> str:
    """统一版本号写法：去掉 tag 里的前导 v，清单里照抄原文即可。"""
    if value is None or value == "":
        return "—"
    return re.sub(r"^[vV](?=\d)", "", str(value).strip())


def display_name(variant: dict, lang: str) -> str:
    name = (variant.get("name_en") or variant["name"]) if lang == "en" else variant["name"]
    nickname = variant.get("nickname_zh") if lang == "zh" else variant.get("nickname_en")
    if nickname:
        name = f"{name}（{nickname}）" if lang == "zh" else f"{name} ({nickname})"
    return name


def version_cell(variant: dict, lang: str) -> str:
    base = cell(fmt_version(variant.get("version")))
    if variant.get("security_level"):
        base = f"⚠️ {base}"
    pre = variant.get("prerelease") or {}
    pre_version = pre.get("version")
    if pre_version:
        tag = "预发布" if lang == "zh" else "pre-release"
        base = f"{base}<br><sub>{tag} {fmt_version(pre_version)}</sub>"
    return base


def render_security(variants: list[dict], lang: str) -> list[str]:
    items = [v for v in variants if v.get("security_level")]
    if not items:
        return []

    confirmed = [v for v in items if v["security_level"] == "confirmed"]
    title = "## ⚠️ 安全提示" if lang == "zh" else "## ⚠️ Security notice"
    out = [title, ""]
    if lang == "zh":
        out.append(
            "下列版本在上游发布了安全公告，或在发布说明中提及安全修复。"
            "**在确认影响范围之前，不建议向他人推荐这些版本。**"
        )
    else:
        out.append(
            "The versions below have either a published upstream security advisory or "
            "security-related fixes in their release notes. "
            "**Do not recommend them until the impact is confirmed.**"
        )
    out.append("")
    for v in items:
        tag = ("已确认" if v["security_level"] == "confirmed" else "疑似") if lang == "zh" \
            else ("confirmed" if v["security_level"] == "confirmed" else "suspected")
        if lang == "en":
            note = v.get("security_note_en") or v.get("security_note") or ""
            out.append(f"- **{display_name(v, lang)} {fmt_version(v.get('version'))}** ({tag}) — {note}")
        else:
            note = v.get("security_note") or v.get("security_note_en") or ""
            out.append(f"- **{display_name(v, lang)} {fmt_version(v.get('version'))}**（{tag}）— {note}")
    out.append("")
    if confirmed and lang == "zh":
        out.append("> 带「已确认」的条目已由上游发布 GHSA 公告，建议优先升级或在说明中标注风险。")
        out.append("")
    out.append("")
    return out


def render_table(variants: list[dict], lang: str, anchor: date, active_days: int, dormant_days: int) -> list[str]:
    if lang == "zh":
        head = "| 版本 | 平台 | 状态 | 最新版本 | 发布日期 | 获取 |"
    else:
        head = "| Variant | Platform | Status | Latest | Released | Get |"
    lines = [head, "| --- | --- | --- | --- | --- | --- |"]

    for v in variants:
        status = effective_status(v, anchor, active_days, dormant_days)
        label = STATUS_LABEL[status][0 if lang == "zh" else 1]
        name = display_name(v, lang)

        note = v.get("zh_note") if lang == "zh" else v.get("en_note")
        platform = v.get("platform", "")
        # 双语的 platform 取对应一侧
        if " / " in platform:
            zh_part, en_part = platform.split(" / ", 1)
            platform = zh_part if lang == "zh" else en_part

        if status == "taken_down":
            name = f"~~{name}~~"
            version = version_cell(v, lang)
            released = cell(v.get("released"))
            link = "—"
        else:
            version = version_cell(v, lang)
            released = cell(v.get("released"))
            url = v.get("url")
            if url:
                is_release = "/releases" in url
                if lang == "zh":
                    link = f"[{'下载' if is_release else '项目'}]({url})"
                else:
                    link = f"[{'Download' if is_release else 'Project'}]({url})"
            else:
                link = "—"

        name_cell = f"{name}<br><sub>{note}</sub>" if note else name

        row = f"| {name_cell} | {cell(platform)} | {label} | {version} | {released} | {link} |"
        lines.append(row)

    return lines


def render_bullets(items: list[dict], lang: str, heading: str, numbered: bool) -> list[str]:
    if not items:
        return []
    out = [heading, ""]
    for i, item in enumerate(items, 1):
        text = item.get("zh") if lang == "zh" else item.get("en")
        if not text:
            sys.exit(f"正文条目缺少 {lang} 文案：{item}")
        out.append(f"{i}. {text}" if numbered else f"- {text}")
    out.append("")
    return out


def render_faq(items: list[dict], lang: str) -> list[str]:
    if not items:
        return []
    out = ["## 常见问题" if lang == "zh" else "## FAQ", ""]
    for item in items:
        q = item.get("zh_q") if lang == "zh" else item.get("en_q")
        a = item.get("zh_a") if lang == "zh" else item.get("en_a")
        if not q or not a:
            sys.exit(f"FAQ 条目缺少 {lang} 的问题或答案：{item}")
        out.append(f"**{q}**")
        out.append("")
        out.append(a)
        out.append("")
    return out


def build(lang: str, data: dict) -> str:
    meta = data["meta"]
    anchor = parse_date(meta["last_checked"])
    active_days = int(meta.get("active_within_days", 60))
    dormant_days = int(meta.get("dormant_after_days", 180))
    groups = {g["id"]: g for g in data["groups"]}
    variants = data["variants"]

    by_group: dict[str, list[dict]] = {gid: [] for gid in groups}
    for v in variants:
        by_group[v["group"]].append(v)

    available = sum(
        1 for v in variants if effective_status(v, anchor, active_days, dormant_days) in ("active", "low")
    )
    gone = len(variants) - available
    checked = anchor.isoformat()

    out: list[str] = []

    out.append("<h1 align=\"center\">EhViewer</h1>")
    out.append("")
    if lang == "zh":
        out.append('<p align="center"><b>简体中文</b> · <a href="./README.en.md">English</a></p>')
    else:
        out.append('<p align="center"><a href="./README.md">简体中文</a> · <b>English</b></p>')
    out.append("")

    # 「最近更新」由 shields.io 实时取数。
    # 徽标和求星文案放同一个 <p> 里，靠 <br> 换行：分成两段会被 GitHub 的段间距拉开 ~16px。
    # 文案本身也是链接——GitHub 没有能直接完成 star 的 GET 地址，能做的只是少让用户找。
    label = quote("最近更新" if lang == "zh" else "updated")
    repo_url = f"https://github.com/{REPO}"
    cta = "⭐️star 支持，感谢！" if lang == "zh" else "⭐️ star for support, thank you!"
    out.append(
        f'<p align="center">'
        f'<a target="_blank" href="{repo_url}">'
        f'<img alt="stars" src="https://img.shields.io/github/stars/{REPO}?style=flat&logo=github"></a> '
        f'<img alt="last commit" src="https://img.shields.io/github/last-commit/{REPO}?label={label}"> '
        f'<img alt="available" src="https://img.shields.io/badge/available-{available}-brightgreen">'
        f'<br><a target="_blank" href="{repo_url}">{cta}</a>'
        f"</p>"
    )
    out.append("")

    if lang == "zh":
        out.append(
            "<p align=\"center\">EhViewer 是一个 E-Hentai 阅读器合集，提供目前仍然可用的版本，"
            "覆盖 Android、iOS、鸿蒙，以及 Windows / macOS / Linux 桌面端。</p>"
        )
    else:
        out.append(
            "<p align=\"center\">A curated index of E-Hentai viewers that are still available, "
            "covering Android, iOS, HarmonyOS, and Windows / macOS / Linux desktops.</p>"
        )
    out.append("")

    # 最后核对日期是人工填的，必须始终印在 README 上。
    # 「过期就把这行删掉」会让读者失去唯一的时效信号，所以这里永远输出。
    if lang == "zh":
        out.append(f"最后核对 `{checked}` · 可用 {available} 个 · 已停更或下架 {gone} 个")
    else:
        out.append(f"Last checked `{checked}` · {available} available · {gone} dormant / archived")
    out.append("")

    # 单页与 README 同源，位置跟着 Pages 走。
    # 这段只讲清「表格在手机上要横滑」和「单页多给什么」。
    # 用 GitHub 的提示框让它脱离正文：普通段落和加粗都试过，手机读者还是会直接去横滑表格。
    if lang == "zh":
        out.append("> [!TIP]")
        out.append(
            f"> **手机上表格要左右滑。** 用[单页版]({PAGES_URL})："
            "一个版本一张卡，下载按钮就在卡上，还能按平台和状态筛。"
        )
    else:
        out.append("> [!TIP]")
        out.append(
            f"> **On a phone the tables scroll sideways.** Use the [single page]({PAGES_URL}): "
            "one card per build, with its download button, filterable by platform and status."
        )
    out.append("")

    out.extend(render_security(variants, lang))

    for gid, group in groups.items():
        items = by_group.get(gid, [])
        if not items:
            continue
        title = group["zh"] if lang == "zh" else group["en"]
        intro = group.get("zh_intro") if lang == "zh" else group.get("en_intro")

        # collapsed 直接收起；collapse_after 以「最后核对日」为界收起。两者都没写就一直展开。
        # 用 anchor（清单里的日期）而不是 today()：否则同一天里生成的产物会随日期漂移，
        # 到了 collapse_after 那天 yaml 没改，CI 的 --check 也会突然失败。
        # 折叠时不出 ## 标题，否则目录里会留一条点了也展不开的锚点。
        raw_col = group.get("collapse_after")
        if raw_col:
            col_date = raw_col if isinstance(raw_col, date) else date.fromisoformat(str(raw_col))
            collapsed = group.get("collapsed") is True or anchor >= col_date
        else:
            collapsed = group.get("collapsed") is True
        if collapsed:
            head = f"{title}（{len(items)} 个）" if lang == "zh" else f"{title} ({len(items)})"
            out.append("<details>")
            out.append(f"<summary>{head}</summary>")
            out.append("")
            if intro:
                out.append(f"> {intro}")
                out.append("")
            out.extend(render_table(items, lang, anchor, active_days, dormant_days))
            out.append("")
            out.append("</details>")
            out.append("")
            continue

        out.append(f"## {title}")
        out.append("")
        if intro:
            out.append(f"> {intro}")
            out.append("")
        out.extend(render_table(items, lang, anchor, active_days, dormant_days))
        out.append("")

    # 「该选哪个」来自清单的 which / which_note，单页复用同一份文案
    which = data.get("which") or []
    if which:
        out.append("## 该选哪个" if lang == "zh" else "## Which one")
        out.append("")
        for item in which:
            label = item.get("label_zh") if lang == "zh" else item.get("label_en")
            value = item.get("zh") if lang == "zh" else item.get("en")
            sep = "：" if lang == "zh" else ": "
            out.append(f"- **{label}**{sep}{value}")
        out.append("")
    which_note = (data.get("which_note") or {}).get(lang)
    if which_note:
        out.append(f"**{which_note}**")
        out.append("")

    out.extend(render_bullets(data.get("safety") or [], lang,
                              "## 下载安全" if lang == "zh" else "## Download safety", numbered=True))

    out.extend(render_faq(data.get("faq") or [], lang))

    if lang == "zh":
        out.append("## 免责声明")
        out.append("")
        out.append(
            "本项目仅做链接索引，不托管、不修改、也不再分发任何应用程序。"
            "所有 App 的版权归各自作者所有，使用风险自负，请遵守所在地法律法规。"
        )
        out.append("")
        out.append("## 许可")
        out.append("")
        out.append(
            "本仓库内容按 [CC BY-NC-SA 4.0](./LICENSE) 授权：可以复制、分发、修改，"
            "但**必须署名、不得用于商业目的、修改版须使用相同许可证**。"
        )
        out.append("")
        out.append(
            "`5c584b9` 及之前的提交仍按 GPL-3.0 发布，该授权不可撤销。"
            "授权范围与历史说明见 [NOTICE.md](./NOTICE.md)。"
        )
        out.append("")
        out.append("## 参考与致谢")
        out.append("")
        out.append("- [E-Hentai](https://e-hentai.org)（部分地区需要自备网络环境）")
        out.append("- 感谢 Cloudflare 对本项目的帮助")
        out.append("- 感谢所有仍在维护这些客户端的作者")
        out.append("- 维护与变更：[贡献说明](./CONTRIBUTING.md) · [变更记录](./CHANGELOG.md)")
        out.append("")
        out.append("> 无论何时何地，都没有人有权力要求其他人不断为爱发电。")
    else:
        out.append("## Disclaimer")
        out.append("")
        out.append(
            "This project is a link index only. It does not host, modify, or redistribute any application. "
            "All apps belong to their respective authors; use at your own risk and follow your local laws."
        )
        out.append("")
        out.append("## License")
        out.append("")
        out.append(
            "The content of this repository is licensed under [CC BY-NC-SA 4.0](./LICENSE): "
            "you may copy, redistribute and adapt it, provided you **give appropriate credit, "
            "do not use it for commercial purposes, and license your adaptation under the same terms**."
        )
        out.append("")
        out.append(
            "Commits up to `5c584b9` remain published under GPL-3.0, which cannot be revoked. "
            "See [NOTICE.md](./NOTICE.md) for scope and history."
        )
        out.append("")
        out.append("## Credits")
        out.append("")
        out.append("- [E-Hentai](https://e-hentai.org) (a working network setup may be required in some regions)")
        out.append("- Thanks to Cloudflare for supporting this project")
        out.append("- Thanks to everyone still maintaining these clients")
        out.append("- Maintenance: [Contributing](./CONTRIBUTING.md) · [Changelog](./CHANGELOG.md)")
        out.append("")
        out.append("> Nobody is entitled to demand unpaid work from others, ever.")

    out.append("")
    out.append(
        f'<a href="https://star-history.com/#{REPO}&Date">'
        f'<img src="https://api.star-history.com/svg?repos={REPO}&type=Date&legend=top-left" '
        f'alt="star history" width="620"></a>'
    )
    return "\n".join(out)


# ---------------- 单页（GitHub Pages）----------------
# 与 README 同源、同一次生成。手改 docs/index.html 会被 --check 拦下。

PAGE = ROOT / "docs" / "index.html"

# 筛选用的平台归类。platform 是给人看的字符串（"Android 9+"、"全平台 / All platforms"），
# 这里按关键词归桶，以后改清单写法也不用动筛选逻辑。
PLATFORM_KEYS = (
    ("android", ("android",)),
    ("ios", ("ios", "ipados")),
    ("harmony", ("harmony",)),
    ("desktop", ("windows", "macos", "linux", "all platforms")),
)


def split_platform(raw: str) -> tuple[str, str]:
    """platform 可能是「中文 / English」，取对应一侧。"""
    if " / " in raw:
        zh, en = raw.split(" / ", 1)
        return zh, en
    return raw, raw


def page_payload(data: dict) -> dict:
    meta = data["meta"]
    anchor = parse_date(meta["last_checked"])
    active_days = int(meta.get("active_within_days", 60))
    dormant_days = int(meta.get("dormant_after_days", 180))

    variants = []
    for v in data["variants"]:
        raw = str(v.get("platform") or "")
        zh_platform, en_platform = split_platform(raw)
        low = raw.lower()
        url = v.get("url") or ""
        pre = (v.get("prerelease") or {}).get("version")
        explicit_platforms = v.get("platforms")
        if explicit_platforms:
            platforms = [str(p) for p in explicit_platforms]
        elif "all platforms" in low:
            platforms = ["android", "ios", "desktop"]
        else:
            platforms = [k for k, words in PLATFORM_KEYS if any(w in low for w in words)]
        variants.append(
            {
                "id": v["id"],
                "group": v["group"],
                "name": display_name(v, "zh"),
                "nameEn": display_name(v, "en"),
                "status": effective_status(v, anchor, active_days, dormant_days),
                "platform": raw,
                "platformZh": zh_platform.strip(),
                "platformEn": en_platform.strip(),
                "platforms": platforms,
                "version": fmt_version(v.get("version")),
                "released": str(v.get("released") or ""),
                "url": url,
                "kind": "download" if "/releases" in url else "project",
                "note": v.get("zh_note") or "",
                "noteEn": v.get("en_note") or "",
                "pre": fmt_version(pre) if pre else "",
                "security": v.get("security_level") or "",
                "securityNote": v.get("security_note") or "",
                "securityNoteEn": v.get("security_note_en") or "",
            }
        )

    available = sum(1 for x in variants if x["status"] in ("active", "low"))
    gone = len(variants) - available
    checked = anchor.isoformat()

    status_zh = {key: STATUS_LABEL[key][0] for key in STATUS_LABEL}
    status_en = {key: STATUS_LABEL[key][1] for key in STATUS_LABEL}

    return {
        "repo": f"https://github.com/{REPO}",
        "groups": [
            {
                "id": g["id"],
                "zh": g["zh"],
                "en": g["en"],
                "zhIntro": g.get("zh_intro") or "",
                "enIntro": g.get("en_intro") or "",
                "collapsed": g.get("collapsed") is True,
            }
            for g in data["groups"]
        ],
        "variants": variants,
        "safety": [
            {"zh": item.get("zh") or "", "en": item.get("en") or ""}
            for item in (data.get("safety") or [])
        ],
        "which": [
            {
                "labelZh": item.get("label_zh") or "",
                "labelEn": item.get("label_en") or "",
                "zh": item.get("zh") or "",
                "en": item.get("en") or "",
            }
            for item in (data.get("which") or [])
        ],
        "whichNote": {
            "zh": (data.get("which_note") or {}).get("zh") or "",
            "en": (data.get("which_note") or {}).get("en") or "",
        },
        "faq": [
            {
                "zhQ": item.get("zh_q") or "",
                "enQ": item.get("en_q") or "",
                "zhA": item.get("zh_a") or "",
                "enA": item.get("en_a") or "",
            }
            for item in (data.get("faq") or [])
        ],
        "i18n": {
            "zh": {
                "toggle": "English",
                "sub": "版本索引",
                "lede": "仍在维护的 EhViewer 各分支。按平台和状态筛，点「下载」去官方发布页。",
                "search": "搜名称、备注或平台",
                "all": "全部",
                "allStatus": "全部状态",
                "avail": "还能用",
                "empty": "没有匹配的条目，换个条件试试",
                "download": "下载",
                "project": "项目",
                "pre": "预发布",
                "security": "安全提示",
                "generated": "本页由 data/versions.yaml 生成，请勿手改",
                "disclaimer": "本站仅做链接索引，不托管、不分发任何安装包。使用风险自负，请遵守所在地法律法规。",
                "source": f"唯一发布地址是 {PAGES_URL.replace('https://', '')}，其他站点若内容与本站相同，均非本项目运营。",
                "checked": f"最后核对 {checked} · 可用 {available} 个 · 已停更或下架 {gone} 个",
                "platformLabel": "平台",
                "statusLabel": "状态",
                "clear": "清除筛选",
                "count": "{n} / {all} 个",
                "countAll": "{all} 个版本",
                "collapsedSummary": "展开查看 {n} 个条目",
                "whichTitle": "该选哪个",
                "safetyTitle": "下载安全",
                "faqTitle": "常见问题",
                "status": status_zh,
            },
            "en": {
                "toggle": "简体中文",
                "sub": "builds",
                "lede": "EhViewer forks that are still maintained. Filter by platform and status; "
                        "“Download” goes to the official release page.",
                "search": "Search name, note or platform",
                "all": "All",
                "allStatus": "Any status",
                "avail": "Usable",
                "empty": "Nothing matches. Try another filter.",
                "download": "Download",
                "project": "Project",
                "pre": "pre-release",
                "security": "security notice",
                "generated": "Generated from data/versions.yaml — do not edit by hand",
                "disclaimer": "This site is a link index only. No package is hosted or redistributed here. "
                              "Use at your own risk and follow your local laws.",
                "source": f"The canonical address is {PAGES_URL.replace('https://', '')}. "
                          "Any other site with identical content is not operated by this project.",
                "checked": f"Last checked {checked} · {available} available · {gone} dormant / archived",
                "platformLabel": "Platform",
                "statusLabel": "Status",
                "clear": "Clear filters",
                "count": "{n} of {all}",
                "countAll": "{all} builds",
                "collapsedSummary": "Show {n} entries",
                "whichTitle": "Which one",
                "safetyTitle": "Download safety",
                "faqTitle": "FAQ",
                "status": status_en,
            },
        },
    }


def build_page(data: dict) -> str:
    blob = json.dumps(page_payload(data), ensure_ascii=False, indent=1)
    # 备注里若出现 </script> 会提前闭合，转义掉
    blob = blob.replace("</", "<\\/")
    # 先替换常量再塞数据，免得数据里恰好出现占位符被误伤
    html = PAGE_TEMPLATE.replace("__REPO__", REPO).replace("__PAGES_URL__", PAGES_URL)
    html = html.replace("__DATA__", blob)
    # 溯源水印放在 </body> 前，是注释，不影响任何渲染
    return html.replace("</body>", f"{watermark()}\n</body>", 1)


PAGE_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>EhViewer · 版本索引</title>
<meta name="description" content="仍在维护的 EhViewer 各分支：Android、iOS、鸿蒙与桌面端，按平台和状态筛，点「下载」去官方发布页。">
<link rel="canonical" href="__PAGES_URL__">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%232563eb'/%3E%3Ctext x='16' y='22.5' font-family='system-ui,sans-serif' font-size='17' font-weight='700' fill='%23fff' text-anchor='middle'%3EE%3C/text%3E%3C/svg%3E">
<meta name="theme-color" content="#ffffff" media="(prefers-color-scheme:light)">
<meta name="theme-color" content="#0b0b0c" media="(prefers-color-scheme:dark)">
<meta property="og:type" content="website">
<meta property="og:site_name" content="EhViewer 版本索引">
<meta property="og:title" content="EhViewer · 版本索引">
<meta property="og:description" content="仍在维护的 EhViewer 各分支，按平台和状态筛，直接跳官方发布页。">
<meta property="og:url" content="__PAGES_URL__">
<meta property="og:image" content="https://opengraph.githubassets.com/1/__REPO__">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="EhViewer · 版本索引">
<meta name="twitter:description" content="仍在维护的 EhViewer 各分支，按平台和状态筛，直接跳官方发布页。">
<style>
:root{
  --bg:#ffffff;--fg:#18181b;--muted:#71717a;--line:#e4e4e7;--card:#fafafa;
  --accent:#2563eb;--ok:#047857;--warn:#b45309;--dim:#6b6b74;
}
@media (prefers-color-scheme:dark){
  :root{--bg:#0b0b0c;--fg:#e8e8ea;--muted:#a1a1aa;--line:#27272a;--card:#141416;
        --accent:#60a5fa;--ok:#34d399;--warn:#fbbf24;--dim:#8a8a94;}
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
  font:15px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
  -webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility}
.wrap{max-width:900px;margin:0 auto;padding:0 20px}
header{padding:34px 0 22px;border-bottom:1px solid var(--line)}
.bar{display:flex;align-items:center;justify-content:space-between;gap:12px}
h1{font-size:20px;margin:0;letter-spacing:-.01em;font-weight:650}
h1 .thin{color:var(--muted);font-weight:400;margin-left:6px;font-size:17px}
.ghost{font:inherit;font-size:13px;padding:5px 12px;border-radius:999px;border:1px solid var(--line);
  background:transparent;color:var(--muted);cursor:pointer}
.ghost:hover{color:var(--fg);border-color:var(--muted)}
.lede{margin:12px 0 0;color:var(--muted);font-size:14px;max-width:56ch}
.meta{margin:8px 0 0;color:var(--dim);font-size:12.5px;font-variant-numeric:tabular-nums}
.controls{padding:18px 0 4px}
input[type=search]{width:100%;padding:10px 13px;border-radius:10px;border:1px solid var(--line);
  background:var(--card);color:var(--fg);font:inherit;font-size:14px}
input[type=search]::placeholder{color:var(--dim)}
input[type=search]:focus{outline:2px solid var(--accent);outline-offset:1px;border-color:transparent}
.chips{display:flex;flex-wrap:wrap;gap:7px;margin-top:10px}
.chip{font:inherit;font-size:12.5px;padding:4px 11px;border-radius:999px;border:1px solid var(--line);
  background:transparent;color:var(--muted);cursor:pointer;line-height:1.5}
.chip:hover{color:var(--fg)}
.chip[aria-pressed=true]{background:var(--fg);color:var(--bg);border-color:var(--fg)}
.results{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:16px 0 0;
  font-size:12.5px;color:var(--dim);font-variant-numeric:tabular-nums}
.results .ghost{font-size:12px;padding:3px 10px}
section h2{font-size:13.5px;letter-spacing:.01em;color:var(--muted);margin:26px 0 10px;font-weight:650}
html[lang="en"] section h2{font-size:12px;letter-spacing:.08em;text-transform:uppercase}
.intro{color:var(--dim);font-size:12.5px;margin:-4px 0 10px}
.cards{display:grid;gap:10px;grid-template-columns:1fr}
@media (min-width:760px){.cards{grid-template-columns:repeat(2,minmax(0,1fr))}}
.card{border:1px solid var(--line);background:var(--card);border-radius:12px;padding:14px 16px}
.card:target,.card.target{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}
.top{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}
.name{font-weight:600;font-size:15px;line-height:1.45}
.gone .name{color:var(--muted);text-decoration:line-through}
.sub{color:var(--muted);font-size:12.5px;margin-top:5px;font-variant-numeric:tabular-nums;
  display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.note{margin:9px 0 0;font-size:13.5px;color:var(--fg);opacity:.92}
.foot{display:flex;align-items:center;gap:10px;margin-top:11px;flex-wrap:wrap}
.btn{font-size:12.5px;padding:4px 12px;border-radius:8px;border:1px solid var(--line);
  color:var(--fg);text-decoration:none;background:var(--bg)}
.btn:hover{border-color:var(--accent);color:var(--accent)}
.pre{font-size:12px;color:var(--dim)}
.warnline{margin:9px 0 0;font-size:13px;color:var(--warn);line-height:1.55}
.pill{font-size:12px;padding:2px 9px;border-radius:999px;border:1px solid currentColor;
  white-space:nowrap;flex:none;line-height:1.6}
.pill.active{color:var(--ok)}
.pill.low{color:var(--warn)}
.pill.dormant{color:var(--dim)}
.pill.taken_down,.pill.archived{color:var(--muted)}
.empty{color:var(--muted);text-align:center;padding:48px 0;font-size:14px}
section summary{cursor:pointer;color:var(--muted);font-size:13px;font-weight:600;
  padding:8px 12px;border:1px solid var(--line);border-radius:10px;background:var(--card);
  list-style:none;display:flex;align-items:center;width:fit-content}
section summary::-webkit-details-marker{display:none}
section summary::before{content:'▸';color:var(--dim);margin-right:8px;transition:transform .15s}
details[open] summary::before{transform:rotate(90deg)}
section summary:hover{color:var(--fg);border-color:var(--muted)}
details .cards{margin-top:10px}
.guide{margin-top:34px;padding-top:4px;border-top:1px solid var(--line)}
.guide h2{font-size:13.5px;letter-spacing:.01em;color:var(--muted);margin:22px 0 8px;font-weight:650}
html[lang="en"] .guide h2{font-size:12px;letter-spacing:.08em;text-transform:uppercase}
.which,.safety{margin:0;padding-left:18px;font-size:13.5px;color:var(--fg)}
.which li,.safety li{margin:4px 0}
.whichNote{margin:10px 0 0;font-size:13px;color:var(--muted)}
.faq{margin:0;font-size:13.5px;color:var(--fg)}
.faq .q{font-weight:600;margin:12px 0 2px}
.faq .q:first-child{margin-top:0}
.faq .a{margin:0;opacity:.92}
footer{margin-top:30px;border-top:1px solid var(--line);padding:18px 0 44px;
  color:var(--dim);font-size:12.5px}
footer p{margin:0 0 6px}
/* 溯源声明是正经信息，跟页脚正文同字号同色，别做成隐蔽的小字 */
footer .src{margin-top:12px}
footer a{color:var(--muted);text-decoration:none;border-bottom:1px solid var(--line)}
footer a:hover{color:var(--fg)}
@media (max-width:520px){
  header{padding-top:26px}
  .card{padding:12px 14px}
  .controls{padding-top:14px}
}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="bar">
      <h1>EhViewer<span class="thin" data-t="sub">版本索引</span></h1>
      <button id="lang" class="ghost" type="button"></button>
    </div>
    <p class="lede" data-t="lede"></p>
    <p class="meta" id="meta"></p>
  </header>

  <div class="controls">
    <input id="q" type="search" autocomplete="off" spellcheck="false" aria-label="搜名称、备注或平台">
    <div class="chips" id="pf" role="group" aria-label="平台"></div>
    <div class="chips" id="sf" role="group" aria-label="状态"></div>
    <div class="results">
      <span id="count" role="status" aria-live="polite"></span>
      <button id="clear" class="ghost" type="button" hidden></button>
    </div>
  </div>

  <main id="list"></main>
  <p id="empty" class="empty" hidden></p>

  <section id="guide" class="guide" hidden>
    <h2 id="whichTitle"></h2>
    <ul id="whichList" class="which"></ul>
    <p id="whichNote" class="whichNote"></p>
    <h2 id="safetyTitle"></h2>
    <ol id="safetyList" class="safety"></ol>
    <h2 id="faqTitle"></h2>
    <div id="faqList" class="faq"></div>
  </section>

  <footer>
    <p data-t="disclaimer"></p>
    <p><a id="repo" href="" target="_blank" rel="noopener">GitHub</a> · <span data-t="generated"></span></p>
    <p class="src" data-t="source"></p>
  </footer>
</div>

<script>const DATA = __DATA__;</script>
<script>
const T = DATA.i18n;
const PLATFORMS = ['all', 'android', 'ios', 'harmony', 'desktop'];
const STATUSES = ['all', 'avail', 'active', 'low', 'dormant', 'archived', 'taken_down'];
const $ = s => document.querySelector(s);

// 初始状态从地址栏读，筛完可以直接把链接发出去；非法值一律回落到 all
const init = new URLSearchParams(location.search);
let lang = 'zh';
let q = (init.get('q') || '').trim().toLowerCase();
let pf = PLATFORMS.indexOf(init.get('p')) >= 0 ? init.get('p') : 'all';
let sf = STATUSES.indexOf(init.get('s')) >= 0 ? init.get('s') : 'all';

function esc(s){
  return String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
}
// 正文里有 **加粗** 和 `代码`，先转义再还原这两种最简单的行内标记
function md(s){
  return esc(s).replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').replace(/`([^`]+)`/g, '<code>$1</code>');
}
function t(k){ return T[lang][k]; }

function matches(v){
  if (pf !== 'all' && v.platforms.indexOf(pf) < 0) return false;
  if (sf === 'avail'){
    if (v.status !== 'active' && v.status !== 'low') return false;
  } else if (sf !== 'all' && v.status !== sf){
    return false;
  }
  if (!q) return true;
  const hay = [v.name, v.nameEn, v.note, v.noteEn, v.platform].join(' ').toLowerCase();
  return hay.indexOf(q) >= 0;
}

function card(v){
  const gone = v.status === 'taken_down';
  const name = lang === 'zh' ? v.name : v.nameEn;
  const note = lang === 'zh' ? v.note : v.noteEn;
  const plat = lang === 'zh' ? v.platformZh : v.platformEn;
  const bits = [plat, v.version, v.released].filter(x => x && x !== '—').map(esc).join(' · ');
  const pre = v.pre ? '<span class="pre">' + esc(t('pre')) + ' ' + esc(v.pre) + '</span>' : '';
  const link = v.url && !gone
    ? '<a class="btn" href="' + esc(v.url) + '" target="_blank" rel="noopener">' + esc(t(v.kind)) + '</a>'
    : '';
  const secNote = lang === 'zh' ? (v.securityNote || v.securityNoteEn || '') : (v.securityNoteEn || v.securityNote || '');
  const sec = v.security
    ? '<p class="warnline">⚠️ ' + esc(t('security')) + (secNote ? '：' + esc(secNote) : '') + '</p>'
    : '';
  return '<article class="card' + (gone ? ' gone' : '') + '" id="' + esc(v.id) + '">'
    + '<div class="top"><div class="name">' + esc(name) + '</div>'
    + '<span class="pill ' + esc(v.status) + '">' + esc(t('status')[v.status] || v.status) + '</span></div>'
    + '<div class="sub">' + bits + '</div>'
    + (note ? '<p class="note">' + esc(note) + '</p>' : '')
    + sec
    + (pre || link ? '<div class="foot">' + pre + link + '</div>' : '')
    + '</article>';
}

function renderList(){
  const out = [];
  let shown = 0;
  // 折叠组只在无任何筛选时折叠；一旦搜索或筛选，就展开成普通列表，保证命中可见
  const filtersActive = q || pf !== 'all' || sf !== 'all';
  DATA.groups.forEach(function(g){
    const all = DATA.variants.filter(v => v.group === g.id);
    const items = all.filter(v => matches(v));
    if (!items.length) return;
    shown += items.length;
    out.push('<section><h2>' + esc(lang === 'zh' ? g.zh : g.en) + '</h2>');
    const intro = lang === 'zh' ? g.zhIntro : g.enIntro;
    if (intro) out.push('<p class="intro">' + esc(intro) + '</p>');
    const folded = g.collapsed && !filtersActive;
    if (folded) {
      out.push('<details><summary>'
        + esc(t('collapsedSummary').replace('{n}', all.length))
        + '</summary><div class="cards">');
    } else {
      out.push('<div class="cards">');
    }
    items.forEach(v => out.push(card(v)));
    out.push('</div>');
    if (folded) out.push('</details>');
    out.push('</section>');
  });
  $('#list').innerHTML = out.join('');
  $('#empty').hidden = shown > 0;

  const all = DATA.variants.length;
  $('#count').textContent = shown === all
    ? t('countAll').replace('{all}', all)
    : t('count').replace('{n}', shown).replace('{all}', all);
  $('#clear').hidden = !(q || pf !== 'all' || sf !== 'all');
  syncURL();
}

function renderGuide(){
  const which = DATA.which || [];
  const safety = DATA.safety || [];
  const faq = DATA.faq || [];
  const host = $('#guide');
  if (!which.length && !safety.length && !faq.length) { host.hidden = true; return; }
  host.hidden = false;
  $('#whichTitle').textContent = t('whichTitle');
  $('#safetyTitle').textContent = t('safetyTitle');
  $('#faqTitle').textContent = t('faqTitle');
  $('#whichList').innerHTML = which.map(function(it){
    const label = lang === 'zh' ? it.labelZh : it.labelEn;
    const val = lang === 'zh' ? it.zh : it.en;
    return '<li><b>' + esc(label) + '</b>' + (lang === 'zh' ? '：' : ': ') + esc(val) + '</li>';
  }).join('');
  const wn = (DATA.whichNote || {})[lang] || '';
  $('#whichNote').textContent = wn;
  $('#whichNote').hidden = !wn;
  $('#safetyList').innerHTML = safety.map(function(it){
    return '<li>' + md(lang === 'zh' ? it.zh : it.en) + '</li>';
  }).join('');
  $('#safetyList').hidden = !safety.length;
  $('#faqList').innerHTML = faq.map(function(it){
    const q = lang === 'zh' ? it.zhQ : it.enQ;
    const a = lang === 'zh' ? it.zhA : it.enA;
    return '<div class="q">' + esc(q) + '</div><p class="a">' + md(a) + '</p>';
  }).join('');
  $('#faqTitle').hidden = !faq.length;
  $('#faqList').hidden = !faq.length;
}

function syncURL(){
  const p = new URLSearchParams();
  if (pf !== 'all') p.set('p', pf);
  if (sf !== 'all') p.set('s', sf);
  if (q) p.set('q', q);
  const qs = p.toString();
  try {
    // 末尾拼回 hash，否则筛一次就把 #sxj 冲掉了
    history.replaceState(null, '', (qs ? '?' + qs : location.pathname) + location.hash);
  } catch (e) { /* file:// 下部分浏览器不让改地址栏，忽略 */ }
}

function chips(host, items, cur, pick){
  host.innerHTML = items.map(function(it){
    return '<button type="button" class="chip" data-k="' + it[0] + '" aria-pressed="'
      + (it[0] === cur) + '">' + esc(it[1]) + '</button>';
  }).join('');
  host.onclick = function(e){
    const b = e.target.closest('.chip');
    if (!b) return;
    pick(b.dataset.k);
  };
}

function paintChips(){
  chips($('#pf'), [
    ['all', t('all')],
    ['android', 'Android'],
    ['ios', 'iOS'],
    ['harmony', lang === 'zh' ? '鸿蒙' : 'HarmonyOS'],
    ['desktop', lang === 'zh' ? '桌面端' : 'Desktop']
  ], pf, function(k){ pf = k; paintChips(); renderList(); });

  chips($('#sf'), [
    ['all', t('allStatus')],
    ['avail', t('avail')],
    ['active', t('status').active],
    ['low', t('status').low],
    ['dormant', t('status').dormant],
    ['archived', t('status').archived],
    ['taken_down', t('status').taken_down]
  ], sf, function(k){ sf = k; paintChips(); renderList(); });
}

function paintTexts(){
  document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
  document.title = lang === 'zh' ? 'EhViewer · 版本索引' : 'EhViewer · builds';
  document.querySelectorAll('[data-t]').forEach(function(n){ n.textContent = t(n.dataset.t); });
  $('#lang').textContent = t('toggle');
  $('#meta').textContent = t('checked');
  $('#q').placeholder = t('search');
  $('#q').setAttribute('aria-label', t('search'));
  $('#pf').setAttribute('aria-label', t('platformLabel'));
  $('#sf').setAttribute('aria-label', t('statusLabel'));
  $('#clear').textContent = t('clear');
  $('#empty').textContent = t('empty');
  $('#repo').href = DATA.repo;
}

function rerender(){
  paintTexts();
  paintChips();
  renderList();
  renderGuide();
}

// 卡片是脚本插进去的，浏览器解析 HTML 时这些 id 还不存在，不会自动定位，得自己补一次
function jumpToHash(){
  let id = '';
  try {
    id = decodeURIComponent(location.hash.slice(1));
  } catch (e) {
    return;  // 畸形编码（如 #%E0%A4）不能让整个脚本停下
  }
  if (!id) return;
  const el = document.getElementById(id);
  if (!el) return;  // 被当前筛选挡住了就什么也不做，不动用户自己选的筛选
  // 目标卡在折叠区里时先展开，否则定位不到可视位置
  const det = el.closest('details');
  if (det && !det.open) det.open = true;
  el.classList.add('target');
  el.scrollIntoView({block: 'center'});
}

$('#q').addEventListener('input', function(e){
  q = e.target.value.trim().toLowerCase();
  renderList();
});
$('#lang').addEventListener('click', function(){
  lang = lang === 'zh' ? 'en' : 'zh';
  rerender();
});
$('#clear').addEventListener('click', function(){
  q = ''; pf = 'all'; sf = 'all';
  $('#q').value = '';
  rerender();
  $('#q').focus();
});

$('#q').value = q;
rerender();
jumpToHash();
window.addEventListener('hashchange', jumpToHash);
</script>
</body>
</html>
"""


def validate(data: dict) -> None:
    required = {"meta", "groups", "variants"}
    missing = required - set(data)
    if missing:
        sys.exit(f"versions.yaml 缺少字段：{', '.join(sorted(missing))}")

    meta = data["meta"]
    active_days = int(meta.get("active_within_days", 60))
    dormant_days = int(meta.get("dormant_after_days", 180))
    if active_days >= dormant_days:
        sys.exit(
            f"meta.active_within_days（{active_days}）必须小于 dormant_after_days（{dormant_days}），"
            "否则「更新较少」这一档永远取不到。"
        )

    # 核对日期必须是合法日期
    if parse_date(meta.get("last_checked")) is None:
        sys.exit(f"meta.last_checked 不是合法日期：{meta.get('last_checked')!r}")

    stale_after = meta.get("stale_after_days")
    if stale_after is not None:
        try:
            stale_after = int(stale_after)
        except (TypeError, ValueError):
            sys.exit(f"meta.stale_after_days 必须是整数：{stale_after!r}")
        if stale_after <= 0:
            sys.exit("meta.stale_after_days 必须大于 0")

    group_ids = {g["id"] for g in data["groups"]}
    anchor = parse_date(meta["last_checked"])
    required_fields = ("id", "group", "name", "platform")
    seen_ids: set[str] = set()

    for v in data["variants"]:
        for field in required_fields:
            if not v.get(field):
                sys.exit(f"变体 {v.get('id') or v} 缺少必填字段：{field}")

        # 裸写的 1.10 会被 YAML 当成浮点数 1.1，版本号必须带引号写成字符串
        if "version" in v and not isinstance(v["version"], str):
            sys.exit(
                f"变体 {v['id']} 的 version 必须是字符串，当前为 "
                f"{type(v['version']).__name__}：{v['version']!r}；请给版本号加引号"
            )

        if v["id"] in seen_ids:
            sys.exit(f"变体 id 重复：{v['id']}（每条清单项必须有唯一 id）")
        seen_ids.add(v["id"])

        if v["group"] not in group_ids:
            sys.exit(f"变体 {v['id']} 的 group '{v['group']}' 未在 groups 中定义")

        status = v.get("status")
        if status is not None and status not in MANUAL_STATUS:
            hint = "活跃程度由 released 自动计算，不要手写" if status in ("active", "low", "dormant") \
                else "status 只能是 taken_down 或 archived"
            sys.exit(f"变体 {v['id']} 的 status 取值非法：{status!r}（{hint}）")

        if status not in MANUAL_STATUS and not v.get("url"):
            sys.exit(f"变体 {v['id']} 缺少 url")

        if status not in MANUAL_STATUS and not v.get("released"):
            sys.exit(f"变体 {v['id']} 缺少 released（否则无法计算状态）；已下架/归档的条目请显式写 status")

        released = parse_date(v.get("released"))
        # 只能拦「未来日期」这种明显写错的。自动同步会把上游刚发的版本写进来，
        # 那个日期晚于人工核对日是正常的，不能拿 last_checked 当上界，否则同步链路会自锁。
        if released and released > date.today():
            sys.exit(
                f"变体 {v['id']} 的 released（{released}）晚于今天（{date.today()}），"
                "发布日期不可能是未来，请核对。"
            )

        pre = v.get("prerelease")
        if pre is not None:
            if not isinstance(pre, dict) or not pre.get("version") or not pre.get("released"):
                sys.exit(f"变体 {v['id']} 的 prerelease 必须同时提供 version 与 released")
            if not isinstance(pre["version"], str):
                sys.exit(f"变体 {v['id']} 的 prerelease.version 必须是字符串，请给版本号加引号")
            pre_released = parse_date(pre["released"])
            if pre_released and pre_released > date.today():
                sys.exit(f"变体 {v['id']} 的 prerelease.released 晚于今天，请核对")

        # 安全标记必须写原因
        level = v.get("security_level")
        if level is not None:
            if level not in ("confirmed", "suspected"):
                sys.exit(
                    f"变体 {v['id']} 的 security_level 必须是 confirmed 或 suspected，当前为 {level!r}"
                )
            if not (v.get("security_note") or "").strip():
                sys.exit(f"变体 {v['id']} 标了 security_level，就必须提供 security_note")

    for item in data.get("safety") or []:
        if not item.get("zh") or not item.get("en"):
            sys.exit(f"下载安全的每一条都必须是完整的双语：{item}")
    for item in data.get("faq") or []:
        if not all(item.get(k) for k in ("zh_q", "en_q", "zh_a", "en_a")):
            sys.exit(f"FAQ 的每一条都必须有 zh/en 的问题与答案：{item}")
    for item in data.get("which") or []:
        if not all(item.get(k) for k in ("label_zh", "label_en", "zh", "en")):
            sys.exit(f"「该选哪个」的每一条都必须有 label_zh / label_en / zh / en：{item}")
    which_note = data.get("which_note")
    if which_note is not None:
        if not isinstance(which_note, dict) or not which_note.get("zh") or not which_note.get("en"):
            sys.exit("which_note 必须同时提供 zh 与 en")

    # 显式 platforms 只能写筛选器认得的桶，写错了筛选会静默漏条目
    known_platforms = {key for key, _ in PLATFORM_KEYS}
    for v in data["variants"]:
        if "platforms" not in v:
            continue
        value = v["platforms"]
        if not isinstance(value, list) or not value:
            sys.exit(f"变体 {v['id']} 的 platforms 必须是非空列表")
        bad = [p for p in value if p not in known_platforms]
        if bad:
            sys.exit(
                f"变体 {v['id']} 的 platforms 含未知取值：{bad}；"
                f"可选：{sorted(known_platforms)}"
            )


def warn_group_drift(data: dict) -> None:
    """分组和状态对不上时提示一句。"""
    meta = data["meta"]
    anchor = parse_date(meta["last_checked"])
    active_days = int(meta.get("active_within_days", 60))
    dormant_days = int(meta.get("dormant_after_days", 180))

    for v in data["variants"]:
        status = effective_status(v, anchor, active_days, dormant_days)
        if v["group"] == "dormant" and status in ("active", "low"):
            print(f"提示：{v['id']} 放在「已停更」分组，但最近发过版（{v.get('released')}），考虑移回上面的分组。", file=sys.stderr)
        if v["group"] not in ("dormant", "archived") and status == "dormant":
            print(f"提示：{v['id']} 已超过 {dormant_days} 天没发版，考虑移入「已停更」分组。", file=sys.stderr)


def warn_anchor(data: dict) -> None:
    """最后核对日太旧、或有条目发布日期晚于它时提示一句（只走 stderr，不影响生成物）。"""
    meta = data["meta"]
    anchor = parse_date(meta["last_checked"])
    if anchor is None:
        return
    stale_after = int(meta.get("stale_after_days", 45) or 45)
    age = (date.today() - anchor).days
    if age > stale_after:
        print(
            f"提示：meta.last_checked 是 {anchor}，距今 {age} 天，超过 {stale_after} 天。"
            "核对后请把它改成今天，README 与单页顶部的日期会跟着更新。",
            file=sys.stderr,
        )
    ahead = [v["id"] for v in data["variants"] if (parse_date(v.get("released")) or anchor) > anchor]
    if ahead:
        print(
            "提示：这些条目的发布日期晚于 meta.last_checked：" + "、".join(ahead) +
            "。自动同步写入的新版本就是这样，核对后把 last_checked 推到今天即可。",
            file=sys.stderr,
        )


# note 写得像广告时提示一句。只提示不拦：这些词有合理用法，机器判不了。
NOTE_RISK_PHRASES = ("最接近", "最好", "最强", "最全", "最勤", "唯一", "第一",
                     "保证", "绝对", "一定会", "几天内", "必备", "神器", "强烈推荐")
NOTE_MAX_ZH = 20
NOTE_MAX_EN = 70


def note_width(text: str) -> float:
    """按显示宽度算长度：一个汉字算 1，半角字符算 0.5。"""
    return sum(1 if ord(c) > 0x2E80 else 0.5 for c in text)


def warn_note_style(data: dict) -> None:
    """备注只该写差异。写得像广告、太长，或和状态对不上时各提示一句。"""
    meta = data["meta"]
    anchor = parse_date(meta["last_checked"])
    active_days = int(meta.get("active_within_days", 60))
    dormant_days = int(meta.get("dormant_after_days", 180))

    for v in data["variants"]:
        # 归档条目要解释为什么不能用，长一点正常，不参与长度检查
        if v["group"] == "archived":
            continue
        zh = (v.get("zh_note") or "").strip()
        en = (v.get("en_note") or "").strip()
        width = note_width(zh)
        if width > NOTE_MAX_ZH:
            print(f"提示：{v['id']} 的 zh_note 宽约 {width:g} 字，超过 {NOTE_MAX_ZH}——多半在堆细节，砍到只留差异。", file=sys.stderr)
        if len(en) > NOTE_MAX_EN:
            print(f"提示：{v['id']} 的 en_note 有 {len(en)} 字符，超过 {NOTE_MAX_EN}。", file=sys.stderr)
        hits = [p for p in NOTE_RISK_PHRASES if p in zh]
        if hits:
            print(f"提示：{v['id']} 的 zh_note 含「{'、'.join(hits)}」，确认不是在替用户下判断。", file=sys.stderr)
        if re.search(r"\d+\.\d+", zh):
            print(f"提示：{v['id']} 的 zh_note 写了版本号。版本号只该放在 version 字段，写两处早晚不同步。", file=sys.stderr)
        if any(w in zh for w in ("更新快", "更新勤", "节奏快")):
            if effective_status(v, anchor, active_days, dormant_days) != "active":
                print(f"提示：{v['id']} 的 note 说更新快，但状态已经不是活跃，两边对不上。", file=sys.stderr)


def main(argv: list[str]) -> int:
    if not DATA.exists():
        sys.exit(f"找不到数据文件：{DATA}")

    check_only = "--check" in argv
    data = yaml.safe_load(DATA.read_text(encoding="utf-8"))
    validate(data)
    warn_anchor(data)
    warn_group_drift(data)
    warn_note_style(data)

    stale: list[str] = []
    targets = [
        # 两份 README 末尾各贴一枚溯源水印；注释不可见，正文不受影响
        (ROOT / "README.md", build("zh", data) + "\n" + watermark()),
        (ROOT / "README.en.md", build("en", data) + "\n" + watermark()),
        (PAGE, build_page(data)),
    ]

    for path, content in targets:
        name = path.relative_to(ROOT).as_posix()
        if not content.endswith("\n"):
            content += "\n"
        if check_only:
            current = path.read_text(encoding="utf-8").replace("\r\n", "\n") if path.exists() else ""
            if current != content:
                stale.append(name)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        # 不指定会在 Windows 上写出 CRLF
        path.write_text(content, encoding="utf-8", newline="\n")
        print(f"已生成 {name}")

    if check_only:
        if stale:
            print(f"{'、'.join(stale)} 与 data/versions.yaml 不一致，请运行 python scripts/render.py 重新生成。")
            return 1
        print("生成物与清单一致（README ×2 + 单页）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
