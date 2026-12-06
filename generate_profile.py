#!/usr/bin/env python3
"""
Cosmic profile renderer for github.com/ayushpatil5408.

    python3 scripts/generate_profile.py

Pulls live GitHub telemetry (profile, repos, languages, commit history and the
public contribution calendar), then writes six self-contained animated SVGs
into assets/ and rebuilds README.md around them:

    assets/hero-banner.svg        animated cosmic hero + portrait
    assets/about-showcase.svg     holographic pass + featured repositories
    assets/stats-dashboard.svg    KPI bento, daily spline, cumulative commits, rings
    assets/neural-commits.svg     52-week heatmap with a sweeping scanner beam
    assets/tech-arsenal.svg       categorised stack matrix
    assets/footer.svg            connect pills + sign-off

Everything is native SVG: SMIL <animate>/<animateTransform> plus CSS @keyframes,
so it animates inside a README <img> where HTML and JS are stripped. The portrait
is embedded as a base64 data URI, so no external image can ever 404.

Set GITHUB_TOKEN (or GH_TOKEN) to raise the API rate limit; the script degrades
gracefully to whatever public data it can read.
"""

from __future__ import annotations

import base64
import datetime as dt
import io
import json
import math
import os
import random
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import requests
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
LOGIN = "ayushpatil5408"
DISPLAY_NAME = "Ayush Ulhas Patil"
API = "https://api.github.com"

# --------------------------------------------------------------------------- #
# palette
# --------------------------------------------------------------------------- #
BG = "#090714"
CARD = "#130F26"
VIOLET = "#8B5CF6"
PURPLE = "#A855F7"
CYAN = "#38BDF8"
PINK = "#E879F9"
TEXT = "#EDE9FE"
MUTED = "#A79FD0"
DIM = "#6C639A"
SANS = "Inter, 'Segoe UI', 'Helvetica Neue', Arial, sans-serif"
MONO = "'SFMono-Regular', 'JetBrains Mono', ui-monospace, Consolas, monospace"

CSS = """
.tw{animation:tw 4.2s ease-in-out infinite}
.tw2{animation:tw 6.6s ease-in-out infinite}
.tw3{animation:tw 9.1s ease-in-out infinite}
.pulse{animation:pl 2.4s ease-in-out infinite}
.soft{animation:pl 5.5s ease-in-out infinite}
@keyframes tw{0%,100%{opacity:.18}50%{opacity:.95}}
@keyframes pl{0%,100%{opacity:.32}50%{opacity:1}}
"""

WARNINGS: list[str] = []

# --------------------------------------------------------------------------- #
# primitives
# --------------------------------------------------------------------------- #
def esc(value: object) -> str:
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


_NARROW = set("iljtfr.,:;'!|()[]")
_WIDE = set("mwMW@%")


def text_width(s: str, size: float, mono: bool = False, ls: float = 0.0) -> float:
    if mono:
        return len(s) * size * 0.72 + max(len(s) - 1, 0) * ls
    total = 0.0
    for ch in s:
        if ch in _NARROW:
            total += 0.30
        elif ch in _WIDE:
            total += 0.86
        elif ch.isupper():
            total += 0.66
        elif ch.isdigit():
            total += 0.58
        elif ch == " ":
            total += 0.27
        else:
            total += 0.52
    return total * size + max(len(s) - 1, 0) * ls


def txt(
    x: float,
    y: float,
    s: str,
    size: float = 13,
    fill: str = TEXT,
    weight: int = 400,
    anchor: str = "start",
    mono: bool = False,
    ls: float = 0.0,
    opacity: float = 1.0,
    extra: str = "",
) -> str:
    attrs = [
        f'x="{x:.1f}"',
        f'y="{y:.1f}"',
        f'font-family="{MONO if mono else SANS}"',
        f'font-size="{size}"',
        f'font-weight="{weight}"',
        f'fill="{fill}"',
        f'text-anchor="{anchor}"',
    ]
    if ls:
        attrs.append(f'letter-spacing="{ls}"')
    if opacity != 1.0:
        attrs.append(f'opacity="{opacity}"')
    if extra:
        attrs.append(extra)
    return f"<text {' '.join(attrs)}>{esc(s)}</text>"


def rec(
    x: float,
    y: float,
    w: float,
    h: float,
    r: float = 18,
    fill: str = CARD,
    stroke: str = "url(#cardStroke)",
    sw: float = 1.1,
    extra: str = "",
) -> str:
    return (
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}" {extra}/>'
    )


def pill(
    x: float,
    y: float,
    w: float,
    h: float,
    fill: str = "#1B1533",
    stroke: str = "#3A2E63",
    r: float | None = None,
) -> str:
    return (
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
        f'rx="{h / 2 if r is None else r}" fill="{fill}" stroke="{stroke}" stroke-width="1"/>'
    )


def avatar_uri(size: int) -> str:
    src = ASSETS / "avatar_clean.png"
    if not src.exists():
        WARNINGS.append("assets/avatar_clean.png missing - run scripts/prepare_avatar.py")
        return ""
    img = Image.open(src).convert("RGBA").resize((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def starfield(w: int, h: int, count: int, seed: int, bottom: int | None = None) -> str:
    rnd = random.Random(seed)
    out = []
    colours = ["#FFFFFF", "#DDD6FE", "#BAE6FD", "#F5D0FE"]
    for i in range(count):
        x = rnd.uniform(6, w - 6)
        y = rnd.uniform(6, (bottom or h) - 6)
        r = rnd.uniform(0.5, 1.7)
        dur = rnd.uniform(2.6, 8.0)
        begin = rnd.uniform(0, 6)
        cls = ["tw", "tw2", "tw3"][i % 3]
        out.append(
            f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r:.1f}" fill="{rnd.choice(colours)}" '
            f'class="{cls}" style="animation-delay:{begin:.1f}s"/>'
        )
    for i in range(max(3, count // 14)):
        x = rnd.uniform(30, w - 30)
        y = rnd.uniform(20, (bottom or h) - 20)
        out.append(
            f'<circle cx="{x:.0f}" cy="{y:.0f}" r="2.1" fill="#C4B5FD" opacity=".8" '
            f'filter="url(#glowS)"><animate attributeName="opacity" '
            f'values=".15;.95;.15" dur="{rnd.uniform(3, 7):.1f}s" '
            f'begin="{rnd.uniform(0, 4):.1f}s" repeatCount="indefinite"/></circle>'
        )
    return "".join(out)


def sine_curve(x0: float, x1: float, base: float, amp: float, period: float) -> str:
    pts = []
    x = x0
    while x <= x1:
        y = base + amp * math.sin((x - x0) / period * 2 * math.pi) + 0.35 * amp * math.sin(
            (x - x0) / (period * 0.37) * 2 * math.pi + 1.1
        )
        pts.append((x, y))
        x += 8
    return "M" + " L".join(f"{px:.1f},{py:.1f}" for px, py in pts)


def smooth(points: list[tuple[float, float]]) -> str:
    if not points:
        return ""
    if len(points) == 1:
        return f"M{points[0][0]:.1f},{points[0][1]:.1f}"
    d = [f"M{points[0][0]:.1f},{points[0][1]:.1f}"]
    for i in range(1, len(points) - 1):
        cx = (points[i][0] + points[i + 1][0]) / 2
        cy = (points[i][1] + points[i + 1][1]) / 2
        d.append(f"Q{points[i][0]:.1f},{points[i][1]:.1f} {cx:.1f},{cy:.1f}")
    d.append(f"L{points[-1][0]:.1f},{points[-1][1]:.1f}")
    return " ".join(d)


def icon_star(x: float, y: float, size: float, fill: str) -> str:
    s = size / 2
    pts = []
    for k in range(10):
        ang = -math.pi / 2 + k * math.pi / 5
        rad = s if k % 2 == 0 else s * 0.44
        pts.append(f"{x + rad * math.cos(ang):.1f},{y + rad * math.sin(ang):.1f}")
    return f'<polygon points="{" ".join(pts)}" fill="{fill}"/>'


def icon_fork(x: float, y: float, size: float, fill: str) -> str:
    s = size / 2
    return (
        f'<g fill="none" stroke="{fill}" stroke-width="1.3" stroke-linecap="round">'
        f'<path d="M{x - s * 0.7:.1f},{y - s:.1f} L{x - s * 0.7:.1f},{y - s * 0.2:.1f} '
        f'Q{x - s * 0.7:.1f},{y + s * 0.5:.1f} {x:.1f},{y + s * 0.5:.1f} '
        f'Q{x + s * 0.7:.1f},{y + s * 0.5:.1f} {x + s * 0.7:.1f},{y - s * 0.2:.1f} '
        f'L{x + s * 0.7:.1f},{y - s:.1f}"/></g>'
        f'<circle cx="{x - s * 0.7:.1f}" cy="{y - s:.1f}" r="1.5" fill="{fill}"/>'
        f'<circle cx="{x + s * 0.7:.1f}" cy="{y - s:.1f}" r="1.5" fill="{fill}"/>'
        f'<circle cx="{x:.1f}" cy="{y + s * 0.9:.1f}" r="1.6" fill="{fill}"/>'
    )


def defs_common(glow_scale: str = "8") -> str:
    return f"""<defs>
<linearGradient id="bg" x1="0" y1="0" x2="0.9" y2="1">
<stop offset="0" stop-color="#090714"/><stop offset=".55" stop-color="#0C0A1E"/><stop offset="1" stop-color="#1E1145"/>
</linearGradient>
<radialGradient id="nebV"><stop offset="0" stop-color="#8B5CF6" stop-opacity=".40"/>
<stop offset=".55" stop-color="#6D28D9" stop-opacity=".14"/><stop offset="1" stop-color="#6D28D9" stop-opacity="0"/></radialGradient>
<radialGradient id="nebC"><stop offset="0" stop-color="#38BDF8" stop-opacity=".28"/>
<stop offset="1" stop-color="#38BDF8" stop-opacity="0"/></radialGradient>
<radialGradient id="nebP"><stop offset="0" stop-color="#E879F9" stop-opacity=".22"/>
<stop offset="1" stop-color="#E879F9" stop-opacity="0"/></radialGradient>
<linearGradient id="nameGrad" x1="0" y1="0" x2="1" y2="0">
<stop offset="0" stop-color="#FFFFFF"/><stop offset=".42" stop-color="#D8CCFF"/>
<stop offset=".78" stop-color="#38BDF8"/><stop offset="1" stop-color="#A855F7"/>
<animate attributeName="x1" values="-0.6;0.8" dur="14s" repeatCount="indefinite"/>
<animate attributeName="x2" values="0.3;1.7" dur="14s" repeatCount="indefinite"/>
</linearGradient>
<linearGradient id="cardStroke" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#8B5CF6" stop-opacity=".85"/>
<stop offset=".5" stop-color="#4C3A86" stop-opacity=".38"/>
<stop offset="1" stop-color="#38BDF8" stop-opacity=".6"/>
</linearGradient>
<linearGradient id="cvLine" x1="0" y1="0" x2="1" y2="0">
<stop offset="0" stop-color="#38BDF8" stop-opacity=".1"/>
<stop offset=".35" stop-color="#38BDF8"/><stop offset=".7" stop-color="#8B5CF6"/>
<stop offset="1" stop-color="#A855F7" stop-opacity=".15"/>
</linearGradient>
<linearGradient id="areaFill" x1="0" y1="0" x2="0" y2="1">
<stop offset="0" stop-color="#A855F7" stop-opacity=".55"/>
<stop offset=".6" stop-color="#8B5CF6" stop-opacity=".16"/>
<stop offset="1" stop-color="#8B5CF6" stop-opacity="0"/>
</linearGradient>
<linearGradient id="scanGrad" x1="0" y1="0" x2="1" y2="0">
<stop offset="0" stop-color="#38BDF8" stop-opacity="0"/>
<stop offset=".55" stop-color="#A855F7" stop-opacity=".30"/>
<stop offset="1" stop-color="#E879F9" stop-opacity=".70"/>
</linearGradient>
<linearGradient id="hair" x1="0" y1="0" x2="1" y2="0">
<stop offset="0" stop-color="#8B5CF6" stop-opacity="0"/>
<stop offset=".5" stop-color="#8B5CF6" stop-opacity=".55"/>
<stop offset="1" stop-color="#38BDF8" stop-opacity="0"/>
</linearGradient>
<linearGradient id="shimmer" x1="0" y1="0" x2="1" y2="0">
<stop offset="0" stop-color="#FFFFFF" stop-opacity="0"/>
<stop offset=".5" stop-color="#FFFFFF" stop-opacity=".5"/>
<stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/>
</linearGradient>
<linearGradient id="barGrad" x1="0" y1="0" x2="1" y2="0">
<stop offset="0" stop-color="#38BDF8"/><stop offset=".55" stop-color="#8B5CF6"/><stop offset="1" stop-color="#E879F9"/>
</linearGradient>
<filter id="glowS" x="-70%" y="-70%" width="240%" height="240%">
<feGaussianBlur stdDeviation="3.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<filter id="glowM" x="-60%" y="-60%" width="220%" height="220%">
<feGaussianBlur stdDeviation="{glow_scale}" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<filter id="glowL" x="-80%" y="-80%" width="260%" height="260%">
<feGaussianBlur stdDeviation="22"/></filter>
<filter id="grain"><feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="7"/>
<feColorMatrix type="saturate" values="0"/><feComponentTransfer><feFuncA type="linear" slope="0.05"/></feComponentTransfer></filter>
<style><![CDATA[{CSS}]]></style>
</defs>"""


# --------------------------------------------------------------------------- #
# data
# --------------------------------------------------------------------------- #
@dataclass
class Data:
    login: str = LOGIN
    name: str = DISPLAY_NAME
    followers: int = 0
    public_repos: int = 0
    total_stars: int = 0
    commits: int = 0
    ytd: int = 0
    year: int = dt.date.today().year
    longest_streak: int = 0
    current_streak: int = 0
    active_days: int = 0
    days: list[tuple[dt.date, int]] = field(default_factory=list)
    levels: list[int] = field(default_factory=list)
    languages: dict[str, int] = field(default_factory=dict)
    repo_commits: dict[str, int] = field(default_factory=dict)
    weekly: dict[str, list[int]] = field(default_factory=dict)
    stars: dict[str, int] = field(default_factory=dict)
    forks: dict[str, int] = field(default_factory=dict)
    live: bool = False

    @property
    def total_contributions(self) -> int:
        return sum(c for _, c in self.days)


CACHE = ROOT / ".cache" / "telemetry.json"


def _load_cache() -> dict:
    """Last known-good telemetry, so a rate limit never renders zeros."""
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - cache is optional
        return {}


def _save_cache(patch: dict) -> None:
    if not patch:
        return
    cache = _load_cache()
    cache.update({k: v for k, v in patch.items() if v})
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        WARNINGS.append(f"cache write failed: {exc}")


def _session() -> requests.Session:
    s = requests.Session()
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    s.headers.update(
        {
            "User-Agent": f"{LOGIN}-profile-renderer",
            "Accept": "application/vnd.github+json",
        }
    )
    if token:
        s.headers["Authorization"] = f"Bearer {token}"
    return s


def fetch_contributions(session: requests.Session) -> tuple[list[tuple[dt.date, int]], list[int]]:
    """Public contribution calendar (counts live in each cell's tooltip)."""
    url = f"https://github.com/users/{LOGIN}/contributions"
    r = session.get(url, timeout=30, headers={"Accept": "text/html"})
    r.raise_for_status()
    html = r.text
    dates = re.findall(r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*data-level="(\d)"', html)
    tips = re.findall(
        r'<tool-tip[^>]*for="contribution-day-component-[\d-]+"[^>]*>(.*?)</tool-tip>', html
    )
    counts: list[int] = []
    for tip in tips:
        m = re.match(r"(\d+)", tip.strip())
        counts.append(int(m.group(1)) if m else 0)
    if not dates:
        raise ValueError("no contribution cells in calendar html")
    if len(counts) != len(dates):
        counts = [0] * len(dates)
    # the calendar table is emitted row-major (all Sundays, then all Mondays...),
    # so the DOM order is NOT chronological - sort it before laying out weeks
    rows = sorted(
        ((dt.date.fromisoformat(d), c, int(lvl))
         for (d, lvl), c in zip(dates, counts)),
        key=lambda r: r[0],
    )
    return [(d, c) for d, c, _ in rows], [lvl for _, _, lvl in rows]


def fetch_graphql_commits(session: requests.Session) -> int | None:
    """Exact commit-contribution count, only with a token."""
    if "Authorization" not in session.headers:
        return None
    query = (
        "query($login:String!){user(login:$login){"
        "contributionsCollection{totalCommitContributions}}}"
    )
    try:
        r = session.post(
            "https://api.github.com/graphql",
            json={"query": query, "variables": {"login": LOGIN}},
            timeout=30,
        )
        r.raise_for_status()
        return int(r.json()["data"]["user"]["contributionsCollection"]["totalCommitContributions"])
    except Exception as exc:  # noqa: BLE001 - optional enrichment
        WARNINGS.append(f"graphql commit count unavailable: {exc}")
        return None


def fetch_all() -> Data:
    data = Data()
    session = _session()

    try:
        r = session.get(f"{API}/users/{LOGIN}", timeout=30)
        r.raise_for_status()
        u = r.json()
        data.followers = int(u.get("followers") or 0)
        data.public_repos = int(u.get("public_repos") or 0)
        data.live = True
    except Exception as exc:  # noqa: BLE001
        WARNINGS.append(f"user api failed: {exc}")

    repos: list[dict] = []
    try:
        r = session.get(f"{API}/users/{LOGIN}/repos?per_page=100&sort=pushed", timeout=30)
        r.raise_for_status()
        repos = r.json()
    except Exception as exc:  # noqa: BLE001
        WARNINGS.append(f"repos api failed: {exc}")

    for repo in repos:
        name = repo.get("name", "")
        if name.lower() == LOGIN.lower():
            continue
        data.stars[name] = int(repo.get("stargazers_count") or 0)
        data.forks[name] = int(repo.get("forks_count") or 0)
        data.total_stars += data.stars[name]

        try:
            lr = session.get(f"{API}/repos/{LOGIN}/{name}/languages", timeout=30)
            if lr.ok:
                for lang, size in lr.json().items():
                    data.languages[lang] = data.languages.get(lang, 0) + int(size)
        except Exception:  # noqa: BLE001
            pass

        try:
            cr = session.get(
                f"{API}/repos/{LOGIN}/{name}/commits?per_page=100&author={LOGIN}", timeout=30
            )
            if cr.ok:
                items = cr.json()
                if isinstance(items, list):
                    data.repo_commits[name] = len(items)
                    buckets = [0] * 12
                    today = dt.date.today()
                    for it in items:
                        raw = (it.get("commit") or {}).get("author", {}).get("date")
                        if not raw:
                            continue
                        day = dt.date.fromisoformat(raw[:10])
                        weeks_ago = (today - day).days // 7
                        if 0 <= weeks_ago < 12:
                            buckets[11 - weeks_ago] += 1
                    data.weekly[name] = buckets
        except Exception:  # noqa: BLE001
            pass

    try:
        data.days, data.levels = fetch_contributions(session)
    except Exception as exc:  # noqa: BLE001
        WARNINGS.append(f"contributions calendar failed: {exc}")
        today = dt.date.today()
        data.days = [(today - dt.timedelta(days=364 - i), 0) for i in range(365)]
        data.levels = [0] * 365

    counts = [c for _, c in data.days]
    data.active_days = sum(1 for c in counts if c > 0)
    data.ytd = sum(c for d, c in data.days if d.year == data.year)
    best = run = 0
    for c in counts:
        run = run + 1 if c > 0 else 0
        best = max(best, run)
    data.longest_streak = best
    tail = 0
    for c in reversed(counts):
        if c <= 0:
            break
        tail += 1
    data.current_streak = tail

    # ---- fall back to cached telemetry for anything the API did not deliver
    cache = _load_cache()
    if not data.public_repos:
        data.public_repos = int(cache.get("public_repos") or 0)
    if not data.followers:
        data.followers = int(cache.get("followers") or 0)
    if not data.stars:
        data.stars = dict(cache.get("stars") or {})
        data.forks = dict(cache.get("forks") or {})
        data.total_stars = sum(data.stars.values())
    if not data.languages:
        data.languages = dict(cache.get("languages") or {})
    if not sum(data.repo_commits.values()):
        data.repo_commits = dict(cache.get("repo_commits") or {})
        data.weekly = dict(cache.get("weekly") or {})

    exact = fetch_graphql_commits(session)
    data.commits = (
        exact
        if exact is not None
        else (sum(data.repo_commits.values()) or int(cache.get("commits") or 0))
    )

    _save_cache(
        {
            "public_repos": data.public_repos,
            "followers": data.followers,
            "stars": data.stars,
            "forks": data.forks,
            "languages": data.languages,
            "repo_commits": data.repo_commits,
            "weekly": data.weekly,
            "commits": data.commits,
        }
    )
    return data


# --------------------------------------------------------------------------- #
# 1. hero
# --------------------------------------------------------------------------- #
def build_hero(data: Data) -> tuple[int, int, str]:
    W, H = 1200, 430
    d = defs_common("7")
    body = [
        f'<rect width="{W}" height="{H}" fill="url(#bg)"/>',
        '<g opacity=".55">',
        '<circle cx="1000" cy="190" r="330" fill="url(#nebV)"/>',
        f'<circle cx="250" cy="430" r="300" fill="url(#nebC)"/>',
        f'<circle cx="620" cy="80" r="240" fill="url(#nebP)" opacity=".55"/>',
        "</g>",
    ]

    # faint coordinate grid
    grid = []
    for gx in range(0, W + 1, 60):
        grid.append(f'<line x1="{gx}" y1="0" x2="{gx}" y2="{H}" stroke="#2A2350" stroke-opacity=".28"/>')
    for gy in range(0, H + 1, 60):
        grid.append(f'<line x1="0" y1="{gy}" x2="{W}" y2="{gy}" stroke="#2A2350" stroke-opacity=".28"/>')
    body.append(f'<g>{"".join(grid)}</g>')
    body.append(starfield(W, H, 78, 11, bottom=380))

    # constellation curve along the bottom
    curve = sine_curve(-20, W + 20, 372, 26, 210)
    body.append(
        f'<path d="{curve}" fill="none" stroke="url(#cvLine)" stroke-width="1.2" opacity=".28"/>'
    )
    body.append(
        f'<path d="{curve}" fill="none" stroke="url(#cvLine)" stroke-width="1.9" '
        f'opacity=".95" stroke-dasharray="3400" stroke-dashoffset="0">'
        f'<animate attributeName="stroke-dashoffset" values="3400;0;0" keyTimes="0;.62;1" '
        f'dur="9s" repeatCount="indefinite"/></path>'
    )
    for i in range(9):
        cx = 90 + i * 130
        cy = 372 + 26 * math.sin((cx + 20) / 210 * 2 * math.pi) + 0.35 * 26 * math.sin(
            (cx + 20) / 77.7 * 2 * math.pi + 1.1
        )
        body.append(
            f'<circle cx="{cx}" cy="{cy:.1f}" r="2.6" fill="#DDD6FE" filter="url(#glowS)">'
            f'<animate attributeName="opacity" values=".2;1;.2" dur="4.4s" '
            f'begin="{i * 0.35:.2f}s" repeatCount="indefinite"/></circle>'
        )

    # eyebrow
    body.append(f'<line x1="64" y1="104" x2="102" y2="104" stroke="{CYAN}" stroke-width="1.6" opacity=".9"/>')
    body.append(f'<circle cx="110" cy="104" r="3" fill="{CYAN}"/>')
    body.append(txt(124, 109, "HI, I'M", 12, CYAN, 600, mono=True, ls=5.5, opacity=0.95))

    # display name
    body.append(
        txt(60, 186, data.name, 60, "url(#nameGrad)", 800, extra='filter="url(#glowM)"')
    )

    # subtitle pills
    labels = ["FULL-STACK DEV", "OFFLINE-FIRST AI", "RF & SECURITY"]
    x = 64.0
    for label in labels:
        w = text_width(label, 10.5, mono=True) + 38
        body.append(pill(x, 214, w, 30, fill="#151029", stroke="#3B2F66"))
        body.append(txt(x + 19, 233, label, 10.5, "#CFC6F7", 600, mono=True, ls=1.0))
        x += w + 12

    # typing tagline
    tagline = "Architecting offline-first AI, RF proximity systems & zero-trust tools."
    body.append(
        f'<clipPath id="typeClip"><rect x="64" y="276" width="0" height="26">'
        f'<animate attributeName="width" values="0;724;724;0" keyTimes="0;.30;.92;1" '
        f'dur="10s" repeatCount="indefinite"/></rect></clipPath>'
    )
    body.append(
        f'<g clip-path="url(#typeClip)">{txt(64, 295, tagline, 14, "#C9BFF2", 400, mono=True)}</g>'
    )
    body.append(
        f'<rect y="277" width="2" height="20" fill="{CYAN}" opacity=".9">'
        f'<animate attributeName="x" values="64;724;724;64" keyTimes="0;.30;.92;1" '
        f'dur="10s" repeatCount="indefinite"/>'
        f'<animate attributeName="opacity" values="1;1;0;0;1" keyTimes="0;.4;.5;.9;1" '
        f'dur="1.1s" repeatCount="indefinite"/></rect>'
    )
    body.append(
        txt(
            64,
            330,
            "B.TECH CSE  ·  ITM KHARGHAR  ·  MAHARASHTRA, INDIA",
            10,
            DIM,
            500,
            mono=True,
            ls=2.2,
        )
    )

    # portrait
    body.append(f'<circle cx="982" cy="212" r="196" fill="url(#nebV)" opacity=".9"/>')
    body.append(
        '<g transform="translate(982 212)">'
        '<circle r="164" fill="none" stroke="#8B5CF6" stroke-opacity=".38" '
        'stroke-width="1" stroke-dasharray="3 7">'
        '<animateTransform attributeName="transform" type="rotate" from="0" to="360" '
        'dur="46s" repeatCount="indefinite"/></circle>'
        '<circle r="182" fill="none" stroke="#38BDF8" stroke-opacity=".22" '
        'stroke-width="1" stroke-dasharray="1 11">'
        '<animateTransform attributeName="transform" type="rotate" from="360" to="0" '
        'dur="60s" repeatCount="indefinite"/></circle></g>'
    )
    uri = avatar_uri(340)
    if uri:
        body.append(
            f'<image href="{uri}" x="812" y="42" width="340" height="340" '
            f'preserveAspectRatio="xMidYMid meet"/>'
        )
    # floating sparkles around the portrait
    for i, (sx, sy, r) in enumerate(
        [(800, 118, 2.2), (1170, 160, 1.8), (852, 372, 2.0), (1146, 330, 2.4)]
    ):
        body.append(
            f'<circle cx="{sx}" cy="{sy}" r="{r}" fill="#E9D5FF" filter="url(#glowS)">'
            f'<animate attributeName="opacity" values=".15;1;.15" dur="{3.6 + i:.1f}s" '
            f'repeatCount="indefinite"/></circle>'
        )
    body.append(
        '<g>'
        f'<circle cx="820" cy="372" r="1.6" fill="{CYAN}"/>'
        f'<circle cx="1160" cy="372" r="1.6" fill="{PURPLE}"/></g>'
    )
    return W, H, d + "".join(body)


# --------------------------------------------------------------------------- #
# 2. about showcase
# --------------------------------------------------------------------------- #
PROJECTS = [
    {
        "title": "Devdutt.exe",
        "sub": "VAJRA AI",
        "tag": "OFFLINE AI ENGINE",
        "desc": "4-tier hardware-adaptive offline Android AI engine: Gemini Nano, SmolLM2 and "
        "Qwen3-0.6B through llama.cpp.",
        "lang": "Kotlin",
        "colour": "#A97BFF",
    },
    {
        "title": "AuraRadar",
        "sub": "PROXIMITY OSINT",
        "tag": "RF TELEMETRY",
        "desc": "Tactical React Native / Expo proximity and OSINT telemetry HUD with hardware "
        "noise filtering, FastAPI and a Sherlock engine.",
        "lang": "TypeScript",
        "colour": CYAN,
    },
    {
        "title": "Android Protective Shield",
        "sub": "ON-DEVICE DEFENCE",
        "tag": "ZERO-TRUST",
        "desc": "100% on-device scam defence: +140 prefix blocking, OTP isolation and offline "
        "voice-deepfake detection.",
        "lang": "Kotlin",
        "colour": PINK,
    },
]


def wrap_words(s: str, max_chars: int) -> list[str]:
    words, lines, line = s.split(), [], ""
    for word in words:
        candidate = f"{line} {word}".strip()
        if len(candidate) <= max_chars or not line:
            line = candidate
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def build_about(data: Data) -> tuple[int, int, str]:
    W, H = 1200, 690
    d = defs_common("6")
    body = [
        f'<rect width="{W}" height="{H}" fill="url(#bg)"/>',
        '<circle cx="180" cy="120" r="280" fill="url(#nebV)" opacity=".7"/>',
        '<circle cx="1050" cy="600" r="320" fill="url(#nebC)" opacity=".45"/>',
        starfield(W, H, 40, 23),
    ]

    # ---- section header with circuit rules
    body.append(f'<line x1="80" y1="58" x2="470" y2="58" stroke="url(#hair)" stroke-width="1.2"/>')
    body.append(f'<line x1="730" y1="58" x2="1120" y2="58" stroke="url(#hair)" stroke-width="1.2"/>')
    for nx in (470, 730):
        body.append(f'<circle cx="{nx}" cy="58" r="3" fill="{CYAN}" opacity=".85"/>')
        body.append(f'<circle cx="{nx}" cy="58" r="7" fill="none" stroke="{CYAN}" stroke-opacity=".35"/>')
    body.append(txt(600, 66, "✦  ABOUT  ✦", 21, "url(#nameGrad)", 700, anchor="middle", ls=5))
    body.append(
        txt(
            600,
            92,
            "FULL-STACK & OFFLINE-FIRST AI DEVELOPER  ·  MAHARASHTRA, INDIA",
            9.5,
            DIM,
            500,
            anchor="middle",
            mono=True,
            ls=1.6,
        )
    )

    # ---- holographic pass card
    cx0, cy0, cw, ch = 48, 116, 392, 512
    body.append(f'<clipPath id="passClip"><rect x="{cx0}" y="{cy0}" width="{cw}" height="{ch}" rx="24"/></clipPath>')
    body.append(rec(cx0, cy0, cw, ch, 24, fill="#110D22"))
    body.append(
        f'<g clip-path="url(#passClip)">'
        f'<rect y="{cy0}" width="{cw}" height="1" fill="url(#barGrad)" opacity=".8"/>'
        f'<g transform="skewX(-16)"><rect x="-260" y="{cy0}" width="70" height="{ch}" '
        f'fill="url(#shimmer)" opacity=".13">'
        f'<animateTransform attributeName="transform" type="translate" '
        f'values="0 0;760 0" dur="8s" repeatCount="indefinite"/></rect></g>'
        f'<circle cx="{cx0 + cw}" cy="{cy0}" r="150" fill="url(#nebV)" opacity=".55"/></g>'
    )
    body.append(
        txt(cx0 + 24, cy0 + 34, "HOLOGRAPHIC PASS", 9, CYAN, 700, mono=True, ls=2.4)
    )
    body.append(
        txt(cx0 + cw - 24, cy0 + 34, "0x5408", 9, DIM, 600, anchor="end", mono=True, ls=1.5)
    )
    body.append(
        f'<line x1="{cx0 + 24}" y1="{cy0 + 48}" x2="{cx0 + cw - 24}" y2="{cy0 + 48}" '
        f'stroke="#3A2E63" stroke-width="1" opacity=".8"/>'
    )

    ax, ay, ar = cx0 + cw / 2, cy0 + 152, 62
    body.append(f'<circle cx="{ax}" cy="{ay}" r="{ar + 16}" fill="url(#nebV)" opacity=".8"/>')
    body.append(
        f'<g transform="translate({ax} {ay})">'
        f'<circle r="{ar + 8}" fill="none" stroke="#8B5CF6" stroke-opacity=".45" '
        f'stroke-width="1" stroke-dasharray="2 6">'
        f'<animateTransform attributeName="transform" type="rotate" from="0" to="360" dur="34s" '
        f'repeatCount="indefinite"/></circle>'
        f'<circle r="{ar + 14}" fill="none" stroke="#38BDF8" stroke-opacity=".25" stroke-width="1"/>'
        f"</g>"
    )
    uri = avatar_uri(132)
    if uri:
        body.append(f'<clipPath id="passAvatar"><circle cx="{ax}" cy="{ay}" r="{ar}"/></clipPath>')
        body.append(
            f'<image href="{uri}" x="{ax - ar}" y="{ay - ar}" width="{ar * 2}" height="{ar * 2}" '
            f'clip-path="url(#passAvatar)"/>'
        )
    body.append(
        f'<circle cx="{ax}" cy="{ay}" r="{ar}" fill="none" stroke="{VIOLET}" stroke-opacity=".55" stroke-width="1.4"/>'
    )

    body.append(txt(ax, cy0 + 250, "AYUSH PATIL", 21, "url(#nameGrad)", 700, anchor="middle", ls=3.4))
    role = "B.Tech CSE · Offline AI & Systems"
    rw = text_width(role, 10, mono=True) + 28
    body.append(pill(ax - rw / 2, cy0 + 266, rw, 26, fill="#1A1332", stroke="#43357A"))
    body.append(txt(ax, cy0 + 283, role, 10, "#CBC2F2", 500, anchor="middle", mono=True, ls=0.6))

    body.append(
        f'<g><circle cx="{ax - 56}" cy="{cy0 + 320}" r="2.6" fill="{CYAN}"/>'
        + txt(ax - 44, cy0 + 324, "Maharashtra, India", 11.5, MUTED, 500)
        + "</g>"
    )

    status = "BUILDING VAJRA AI"
    sw = text_width(status, 9.5, mono=True) + 40
    body.append(pill(ax - sw / 2, cy0 + 344, sw, 28, fill="#1B1030", stroke="#5B3E8F"))
    body.append(
        f'<circle cx="{ax - sw / 2 + 18}" cy="{cy0 + 358}" r="3.6" fill="#4ADE80" class="pulse"/>'
    )
    body.append(
        txt(ax - sw / 2 + 30, cy0 + 362, status, 9.5, "#D7CDF8", 600, mono=True, ls=1.4)
    )

    # barcode + id footer
    bar_y = cy0 + 404
    body.append(
        f'<line x1="{cx0 + 24}" y1="{bar_y - 16}" x2="{cx0 + cw - 24}" y2="{bar_y - 16}" '
        f'stroke="#3A2E63" stroke-width="1" opacity=".65"/>'
    )
    rnd = random.Random(5)
    bx = cx0 + 28
    while bx < cx0 + cw - 32:
        bw = rnd.choice([1.5, 2, 3, 4.5, 2, 1.5])
        body.append(
            f'<rect x="{bx:.1f}" y="{bar_y}" width="{bw}" height="26" fill="#C9BFF2" '
            f'opacity="{rnd.choice([0.75, 0.4, 0.85, 0.55])}"/>'
        )
        bx += bw + rnd.choice([2, 3, 4])
    body.append(
        txt(cx0 + 24, cy0 + 456, "ID · AYUSH ULHAS PATIL · VERIFIED", 8.4, DIM, 500, mono=True, ls=1.3)
    )
    body.append(
        txt(cx0 + cw - 24, cy0 + 456, "SCAN ↗", 8.4, CYAN, 600, anchor="end", mono=True, ls=1.3)
    )
    body.append(
        txt(cx0 + 24, cy0 + 478, "github.com/ayushpatil5408", 9, "#8F86BE", 500, mono=True)
    )

    # ---- right column
    x = 472
    body.append(txt(x, 158, "MY PROJECTS  ·  GITHUB.COM/AYUSHPATIL5408", 9.5, CYAN, 700, mono=True, ls=1.8))
    body.append(txt(x, 204, "From idea to production.", 33, "url(#nameGrad)", 700))

    body.append(txt(x + 690, 200, f"{data.total_stars} STARS · {data.public_repos} REPOS", 9, DIM,
                    600, anchor="end", mono=True, ls=1.2))

    for i, proj in enumerate(PROJECTS):
        py = 228 + i * 138
        stars = data.stars.get(proj["title"], 0)
        forks = data.forks.get(proj["title"], 0)
        body.append(
            f'<g><animateTransform attributeName="transform" type="translate" '
            f'values="0 0;0 -3;0 0" dur="{7 + i:.1f}s" begin="{i * 0.6:.1f}s" '
            f'repeatCount="indefinite"/>'
            + rec(x, py, 690, 124, 18, fill="#120E24")
            + f'<rect x="{x}" y="{py}" width="3" height="124" rx="1.5" fill="{proj["colour"]}" opacity=".8"/>'
            + txt(x + 24, py + 34, proj["title"], 17, TEXT, 700)
            + txt(x + 24, py + 52, proj["sub"], 8.6, proj["colour"], 600, mono=True, ls=1.6)
        )
        tag_w = text_width(proj["tag"], 8.2, mono=True) + 20
        body.append(pill(x + 660 - tag_w, py + 18, tag_w, 22, fill="#181129", stroke="#3B2F66"))
        body.append(
            txt(x + 660 - tag_w / 2, py + 33, proj["tag"], 8.2, "#B3A9DA", 600,
                anchor="middle", mono=True, ls=1.2)
        )
        body.append(
            f'<path d="M{x + 660},{py + 26} l10,-10 M{x + 662},{py + 16} h8 v8" '
            f'stroke="{CYAN}" stroke-width="1.6" fill="none" opacity=".9"/>'
        )
        lines = wrap_words(proj["desc"], 96)[:2]
        for j, line in enumerate(lines):
            body.append(txt(x + 24, py + 74 + j * 17, line, 12.2, MUTED, 400))
        my = py + 110
        body.append(f'<circle cx="{x + 28}" cy="{my - 3.5}" r="3.6" fill="{proj["colour"]}"/>')
        body.append(txt(x + 38, my, proj["lang"], 10, "#BDB4E4", 500))
        body.append(icon_star(x + 132, my - 3.5, 9, "#8F86BE"))
        body.append(txt(x + 141, my, str(stars), 9.6, "#9C93C4", 600, mono=True))
        body.append(icon_fork(x + 176, my - 3.5, 9, "#8F86BE"))
        body.append(txt(x + 185, my, str(forks), 9.6, "#9C93C4", 600, mono=True))
        if stars == 0 and forks == 0:
            body.append(
                txt(x + 660, my, "PRIVATE BETA", 8, "#7A6FA8", 600, anchor="end", mono=True, ls=1.2)
            )
        body.append("</g>")

    return W, H, d + "".join(body)


# --------------------------------------------------------------------------- #
# 3. stats dashboard
# --------------------------------------------------------------------------- #
def kpi_card(x: float, y: float, label: str, value: str, note: str,
             spark: list[int] | None, colour: str) -> str:
    out = [rec(x, y, 268, 112, 18, fill="#120E24")]
    out.append(f'<rect x="{x}" y="{y}" width="268" height="1.2" fill="url(#barGrad)" opacity=".7"/>')
    out.append(txt(x + 20, y + 30, label, 9, DIM, 700, mono=True, ls=1.7))
    out.append(txt(x + 20, y + 80, value, 34, "url(#nameGrad)", 800))
    out.append(txt(x + 20, y + 98, note, 8.8, "#857BAF", 500, mono=True))

    if not spark:
        return "".join(out)
    vals = spark[-7:] or [0]
    if len(vals) == 1:
        vals = vals * 2
    top = max(vals) or 1
    pts = []
    for i, v in enumerate(vals):
        px = x + 176 + i * (72 / max(len(vals) - 1, 1))
        py = y + 88 - (v / top) * 44
        pts.append((px, py))
    path = "M" + " L".join(f"{px:.1f},{py:.1f}" for px, py in pts)
    out.append(
        f'<path d="{path}" fill="none" stroke="{colour}" stroke-width="1.6" '
        f'opacity=".85"><animate attributeName="opacity" values=".45;.95;.45" '
        f'dur="4.5s" repeatCount="indefinite"/></path>'
    )
    out.append(f'<circle cx="{pts[-1][0]:.1f}" cy="{pts[-1][1]:.1f}" r="2.4" fill="{colour}"/>')
    return "".join(out)


def ring_chart(cx: float, cy: float, r: float, sw: float,
               segments: list[tuple[float, str]]) -> str:
    circ = 2 * math.pi * r
    out = [
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="#231A3E" stroke-width="{sw}"/>'
    ]
    start = 0.0
    for i, (frac, colour) in enumerate(segments):
        if frac <= 0:
            continue
        ln = max(frac * circ - 2.6, 0.6)
        out.append(
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{colour}" '
            f'stroke-width="{sw}" stroke-linecap="round" '
            f'stroke-dasharray="{ln:.2f} {circ - ln:.2f}" '
            f'stroke-dashoffset="{-start:.2f}" transform="rotate(-90 {cx} {cy})">'
            f'<animate attributeName="stroke-dasharray" '
            f'values="0 {circ:.2f};{ln:.2f} {circ - ln:.2f}" dur="1.7s" '
            f'begin="{0.2 + i * 0.12:.2f}s" fill="freeze"/></circle>'
        )
        start += frac * circ
    return "".join(out)


def build_stats(data: Data) -> tuple[int, int, str]:
    W, H = 1200, 820
    d = defs_common("8")
    body = [
        f'<rect width="{W}" height="{H}" fill="url(#bg)"/>',
        '<circle cx="120" cy="200" r="300" fill="url(#nebV)" opacity=".6"/>',
        '<circle cx="1080" cy="700" r="330" fill="url(#nebC)" opacity=".4"/>',
        starfield(W, H, 45, 31),
        txt(600, 56, "GitHub Stats & Graphs", 29, "url(#nameGrad)", 700, anchor="middle"),
        txt(600, 80, "LIVE FROM THE GITHUB API  ·  REFRESHED EVERY 12 HOURS", 9,
            DIM, 600, anchor="middle", mono=True, ls=2),
    ]

    daily = [c for _, c in data.days]
    weekly = [sum(daily[i * 7: (i + 1) * 7]) for i in range(52)]
    active_weeks = [sum(1 for c in daily[i * 7: (i + 1) * 7] if c > 0) for i in range(52)]
    kpis = [
        ("TOTAL COMMITS", f"{data.commits}", f"{data.active_days} ACTIVE DAYS",
         weekly[-7:], CYAN),
        ("PUBLIC REPOS", f"{data.public_repos}", f"{data.total_stars} STARS EARNED", None, VIOLET),
        ("LONGEST STREAK", f"{data.longest_streak}", f"CURRENT {data.current_streak}D",
         active_weeks[-7:], PURPLE),
        ("CONTRIBUTIONS", f"{data.ytd}", f"{data.year} YEAR TO DATE", weekly[-7:], PINK),
    ]
    for i, (label, value, note, spark, colour) in enumerate(kpis):
        body.append(kpi_card(40 + i * 288, 104, label, value, note, spark, colour))

    # ---- contributions per day
    ax, ay, aw, ah = 40, 236, 552, 228
    body.append(rec(ax, ay, aw, ah, 20, fill="#120E24"))
    body.append(txt(ax + 22, ay + 32, "CONTRIBUTIONS PER DAY", 9.5, CYAN, 700, mono=True, ls=1.6))
    body.append(txt(ax + 22, ay + 48, "LAST 365 DAYS", 8, DIM, 500, mono=True, ls=1.4))
    body.append(
        txt(ax + aw - 22, ay + 40, str(data.total_contributions), 26, "url(#nameGrad)", 800, anchor="end")
    )
    px0, px1 = ax + 26, ax + aw - 24
    py0, py1 = ay + 70, ay + 196
    peak = max(daily) or 1
    for k in range(4):
        gy = py0 + (py1 - py0) * k / 3
        body.append(
            f'<line x1="{px0}" y1="{gy:.1f}" x2="{px1}" y2="{gy:.1f}" stroke="#2C2350" '
            f'stroke-width="1" stroke-dasharray="3 5" opacity=".7"/>'
        )
    pts = []
    n = len(daily)
    for i, v in enumerate(daily):
        px = px0 + (px1 - px0) * (i / max(n - 1, 1))
        py = py1 - (v / peak) * (py1 - py0)
        pts.append((px, py))
    line = smooth(pts)
    area = f"{line} L{px1:.1f},{py1:.1f} L{px0:.1f},{py1:.1f} Z"
    body.append(f'<path d="{area}" fill="url(#areaFill)">'
                f'<animate attributeName="opacity" values=".55;1;.55" dur="7s" '
                f'repeatCount="indefinite"/></path>')
    body.append(
        f'<path d="{line}" fill="none" stroke="url(#barGrad)" stroke-width="2" '
        f'filter="url(#glowS)"/>'
    )
    body.append(
        f'<circle r="3" fill="#F5D0FE" filter="url(#glowS)">'
        f'<animateMotion dur="11s" repeatCount="indefinite" path="{line}"/></circle>'
    )
    body.append(txt(px0, py1 + 20, "52 WEEKS AGO", 7.6, DIM, 500, mono=True, ls=1.1))
    body.append(txt(px1, py1 + 20, "TODAY", 7.6, DIM, 500, anchor="end", mono=True, ls=1.1))

    # ---- commits by repo, cumulative
    bx = 608
    body.append(rec(bx, ay, 564, ah, 20, fill="#120E24"))
    body.append(txt(bx + 22, ay + 32, "COMMITS BY REPO · CUMULATIVE", 9.5, PURPLE, 700,
                    mono=True, ls=1.6))
    body.append(txt(bx + 22, ay + 48, "LAST 12 WEEKS", 8, DIM, 500, mono=True, ls=1.4))

    weekly = {k: v for k, v in data.weekly.items() if sum(v) > 0}
    top = sorted(weekly.items(), key=lambda kv: -sum(kv[1]))[:4]
    if len(top) < 2:
        # keep the chart legible when only one repo shipped recently
        weeks = [sum(daily[i * 7: (i + 1) * 7]) for i in range(52)][-12:]
        if any(weeks):
            top.append(("ALL ACTIVITY", weeks))
    colours = [CYAN, VIOLET, PURPLE, PINK]
    if top:
        curve_top = max(sum(v) for _, v in top) or 1
        bx0, bx1 = bx + 26, bx + 540
        by0, by1 = ay + 74, ay + 178
        for k in range(3):
            gy = by0 + (by1 - by0) * k / 2
            body.append(
                f'<line x1="{bx0}" y1="{gy:.1f}" x2="{bx1}" y2="{gy:.1f}" stroke="#2C2350" '
                f'stroke-width="1" stroke-dasharray="3 5" opacity=".6"/>'
            )
        for i, (name, buckets) in enumerate(top):
            run, pts = 0, []
            for j, v in enumerate(buckets):
                run += v
                pts.append((bx0 + (bx1 - bx0) * j / 11, by1 - (run / curve_top) * (by1 - by0)))
            path = smooth(pts)
            body.append(
                f'<path d="{path}" fill="none" stroke="{colours[i]}" stroke-width="1.8" '
                f'opacity=".9"><animate attributeName="opacity" values=".5;1;.5" '
                f'dur="{5 + i:.1f}s" repeatCount="indefinite"/></path>'
            )
            body.append(
                f'<circle cx="{pts[-1][0]:.1f}" cy="{pts[-1][1]:.1f}" r="2.6" fill="{colours[i]}"/>'
            )
        for i, (name, buckets) in enumerate(top):
            lx = bx + 26 + i * 128
            body.append(f'<circle cx="{lx}" cy="{ay + 200}" r="3.4" fill="{colours[i]}"/>')
            label = name if len(name) <= 19 else name[:18] + "…"
            body.append(txt(lx + 9, ay + 203, label, 9, "#B0A7D6", 500, mono=True))
    else:
        body.append(
            txt(bx + 26, ay + 120, "no public commit history in the last 12 weeks",
                11, MUTED, 400, mono=True)
        )

    # ---- rings
    ry = 488
    body.append(rec(40, ry, 552, 300, 20, fill="#120E24"))
    body.append(txt(62, ry + 32, "LANGUAGES I BUILD IN", 9.5, CYAN, 700, mono=True, ls=1.6))

    lang_total = sum(data.languages.values())
    lang_sorted = sorted(data.languages.items(), key=lambda kv: -kv[1])
    lang_top = lang_sorted[:5]
    lang_colours = [CYAN, VIOLET, PURPLE, PINK, "#4ADE80"]
    if lang_total == 0:
        lang_top = [("Python", 1)]
        lang_total = 1
        lang_colours = [DIM]
    segs = [(size / lang_total, lang_colours[i % len(lang_colours)])
            for i, (_, size) in enumerate(lang_top)]
    rcx, rcy, rr = 196, ry + 168, 74
    body.append(ring_chart(rcx, rcy, rr, 17, segs))
    top_lang = lang_top[0][0]
    body.append(
        txt(rcx, rcy - 2, f"{lang_top[0][1] / lang_total * 100:.0f}%", 24, TEXT, 800, anchor="middle")
    )
    body.append(txt(rcx, rcy + 18, top_lang.upper()[:12], 8, DIM, 600, anchor="middle",
                    mono=True, ls=1.4))
    for i, (lang, size) in enumerate(lang_top):
        ly = ry + 92 + i * 32
        body.append(f'<circle cx="{312}" cy="{ly - 4}" r="4" fill="{lang_colours[i % len(lang_colours)]}"/>')
        body.append(txt(324, ly, lang, 10.5, "#C6BDE8", 500))
        body.append(
            txt(560, ly, f"{size / lang_total * 100:.1f}%", 9.5, "#8F86BE", 600, anchor="end", mono=True)
        )

    body.append(rec(608, ry, 564, 300, 20, fill="#120E24"))
    body.append(txt(630, ry + 32, "WHERE THE WORK LANDED", 9.5, PURPLE, 700, mono=True, ls=1.6))
    rc_total = sum(data.repo_commits.values())
    repo_top = sorted(data.repo_commits.items(), key=lambda kv: -kv[1])[:4]
    if rc_total == 0:
        repo_top = [("no public commits", 1)]
        rc_total = 1
    repo_colours = [PURPLE, VIOLET, CYAN, PINK]
    rsegs = [(n / rc_total, repo_colours[i % 4]) for i, (_, n) in enumerate(repo_top)]
    rcx2 = 764
    body.append(ring_chart(rcx2, rcy, rr, 17, rsegs))
    body.append(txt(rcx2, rcy - 2, str(sum(data.repo_commits.values())), 24, TEXT, 800, anchor="middle"))
    body.append(txt(rcx2, rcy + 18, "COMMITS", 8, DIM, 600, anchor="middle", mono=True, ls=1.6))
    for i, (name, n) in enumerate(repo_top):
        ly = ry + 92 + i * 32
        body.append(f'<circle cx="{880}" cy="{ly - 4}" r="4" fill="{repo_colours[i % 4]}"/>')
        label = name if len(name) <= 24 else name[:23] + "…"
        body.append(txt(892, ly, label, 10.5, "#C6BDE8", 500))
        body.append(
            txt(1132, ly, f"{n / rc_total * 100:.1f}%", 9.5, "#8F86BE", 600, anchor="end", mono=True)
        )

    body.append(f'<line x1="40" y1="808" x2="1160" y2="808" stroke="url(#hair)" stroke-width="1"/>')
    return W, H, d + "".join(body)


# --------------------------------------------------------------------------- #
# 4. neural commits heatmap
# --------------------------------------------------------------------------- #
LEVEL_COLOURS = ["#16122B", "#3B2A6B", "#6D3FB0", "#A855F7", "#E879F9"]


def sunday_index(day: dt.date) -> int:
    return (day.weekday() + 1) % 7


def build_neural(data: Data) -> tuple[int, int, str]:
    W, H = 1200, 330
    d = defs_common("8")
    body = [
        f'<rect width="{W}" height="{H}" fill="url(#bg)"/>',
        '<circle cx="220" cy="60" r="280" fill="url(#nebV)" opacity=".55"/>',
        '<circle cx="1000" cy="290" r="300" fill="url(#nebP)" opacity=".35"/>',
        starfield(W, H, 34, 41),
        txt(48, 54, "Neural Commits", 27, "url(#nameGrad)", 700),
        txt(48, 80, "Activity is the heartbeat of a developer — an attention beam sweeps every day,",
            11, MUTED, 400),
        txt(48, 96, "lazy days glow low, and big pushes spike the waveform.", 11, MUTED, 400),
    ]

    days = data.days[-364:] if len(data.days) >= 364 else data.days
    levels = data.levels[-len(days):]
    cell, gap = 16, 4
    pitch = cell + gap
    offset = sunday_index(days[0][0]) if days else 0
    cols = max(1, math.ceil((len(days) + offset) / 7))
    gx, gy = 112, 152
    grid_w = cols * pitch - gap
    grid_h = 7 * pitch - gap
    if cols > 52:
        cols = 52
        grid_w = cols * pitch - gap

    body.append(
        f'<clipPath id="gridClip"><rect x="{gx - 4}" y="{gy - 4}" width="{grid_w + 8}" '
        f'height="{grid_h + 8}" rx="6"/></clipPath>'
    )
    body.append(rec(40, 138, 1120, 168, 18, fill="#0E0B1C", stroke="#2A2350", sw=1))

    # month labels
    seen: set[int] = set()
    month_names = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
    last_label_col = -99
    for i, (day, _) in enumerate(days):
        col = (i + offset) // 7
        if col >= cols or day.day != 1 or col in seen:
            continue
        seen.add(col)
        if col - last_label_col < 3:
            continue
        last_label_col = col
        body.append(
            txt(gx + col * pitch, 130, month_names[day.month - 1], 7.6, DIM, 600, mono=True, ls=1)
        )

    # day labels
    for row, name in ((1, "MON"), (3, "WED"), (5, "FRI")):
        body.append(
            txt(gx - 12, gy + row * pitch + cell - 3.5, name, 7.2, DIM, 500, anchor="end",
                mono=True, ls=0.6)
        )

    # cells
    cells = []
    for i, (day, count) in enumerate(days):
        col = (i + offset) // 7
        if col >= cols:
            continue
        row = (i + offset) % 7
        lvl = levels[i] if i < len(levels) else 0
        lvl = max(0, min(4, int(lvl)))
        cx = gx + col * pitch
        cy = gy + row * pitch
        cells.append(
            f'<rect x="{cx}" y="{cy}" width="{cell}" height="{cell}" rx="3.6" '
            f'fill="{LEVEL_COLOURS[lvl]}" stroke="#2A2350" stroke-width=".4" stroke-opacity=".5">'
            f"<title>{day.isoformat()} · {count} contribution{'s' if count != 1 else ''}</title></rect>"
        )
    body.append(f'<g clip-path="url(#gridClip)">{"".join(cells)}')

    # column illumination synced to the beam
    glow = []
    for col in range(cols):
        k = col / max(cols - 1, 1)
        begin = k * 9.0
        glow.append(
            f'<rect x="{gx + col * pitch - 1}" y="{gy - 2}" width="{cell + 2}" height="{grid_h + 4}" '
            f'rx="3" fill="#C4B5FD" opacity="0">'
            f'<animate attributeName="opacity" values="0;0;.20;0;0" '
            f'keyTimes="0;{max(k - 0.02, 0):.3f};{k:.3f};{min(k + 0.04, 1):.3f};1" '
            f'dur="9s" begin="0s" repeatCount="indefinite"/></rect>'
        )
    body.append("".join(glow))
    body.append(
        f'<rect x="{gx}" y="{gy - 4}" width="30" height="{grid_h + 8}" fill="url(#scanGrad)" opacity=".55">'
        f'<animate attributeName="x" values="{gx};{gx + grid_w - 30};{gx}" dur="9s" '
        f'repeatCount="indefinite"/></rect>'
    )
    body.append(
        f'<rect x="{gx}" y="{gy - 4}" width="1.6" height="{grid_h + 8}" fill="{CYAN}" opacity=".85">'
        f'<animate attributeName="x" values="{gx};{gx + grid_w - 2};{gx}" dur="9s" '
        f'repeatCount="indefinite"/></rect>'
    )
    body.append("</g>")

    # legend + totals
    lx = 1160 - 5 * 20 - 34
    body.append(txt(lx - 12, 326, "LESS", 7.6, DIM, 600, anchor="end", mono=True, ls=1))
    for i, colour in enumerate(LEVEL_COLOURS):
        body.append(f'<rect x="{lx + i * 20}" y="314" width="14" height="14" rx="3" fill="{colour}"/>')
    body.append(txt(lx + 5 * 20 + 4, 326, "MORE", 7.6, DIM, 600, mono=True, ls=1))
    body.append(
        txt(48, 326, f"{data.total_contributions} CONTRIBUTIONS  ·  {data.active_days} ACTIVE DAYS  ·  "
                     f"LONGEST STREAK {data.longest_streak}D", 8.6, "#8F86BE", 600, mono=True, ls=1.2)
    )
    return W, H, d + "".join(body)


# --------------------------------------------------------------------------- #
# 5. tech arsenal
# --------------------------------------------------------------------------- #
TECH = [
    ("AI & INFERENCE", CYAN, [
        "llama.cpp", "ML Kit GenAI", "Qwen3", "SmolLM2", "Gemini Nano", "Wav2Vec2",
        "SpeechBrain", "Claude Code",
    ]),
    ("LANGUAGES", VIOLET, ["Python", "TypeScript", "JavaScript", "C++", "Kotlin", "SQL"]),
    ("FRAMEWORKS", PURPLE, [
        "React", "React Native", "Expo", "FastAPI", "Node.js", "Flask", "Streamlit",
        "Supabase", "MongoDB",
    ]),
    ("DEVTOOLS", PINK, ["Git", "GitHub Actions", "Docker", "ADB", "Linux", "macOS", "VS Code"]),
]


def build_tech(data: Data) -> tuple[int, int, str]:
    W = 1200
    d = defs_common("8")
    body: list[str] = []

    # pills
    filters = ["ALL", "AI & INFERENCE", "LANGUAGES", "FRAMEWORKS", "DEVTOOLS"]
    widths = [text_width(f, 9.4, mono=True) + 38 for f in filters]
    total = sum(widths) + 10 * (len(filters) - 1)
    fx = (W - total) / 2
    for i, (label, fw) in enumerate(zip(filters, widths)):
        active = i == 0
        body.append(
            pill(fx, 96, fw, 30,
                 fill="url(#barGrad)" if active else "#151029",
                 stroke="#8B5CF6" if active else "#3B2F66")
        )
        body.append(
            txt(fx + fw / 2, 115, label, 9.4, "#0B0818" if active else "#B3A9DA", 700,
                anchor="middle", mono=True, ls=1.2)
        )
        fx += fw + 10

    y = 168.0
    rows_end = y
    for group, colour, items in TECH:
        body.append(f'<rect x="48" y="{y - 11}" width="3" height="14" rx="1.5" fill="{colour}"/>')
        body.append(txt(60, y, group, 9.6, colour, 700, mono=True, ls=2))
        body.append(
            f'<line x1="{60 + text_width(group, 9.6, mono=True, ls=2) + 14:.0f}" y1="{y - 4}" '
            f'x2="1152" y2="{y - 4}" stroke="#2A2350" stroke-width="1" opacity=".55"/>'
        )
        y += 22
        bx = 48.0
        for item in items:
            bw = text_width(item, 12) + 46
            if bx + bw > 1152:
                bx = 48.0
                y += 46
            body.append(
                f'<g><rect x="{bx}" y="{y}" width="{bw:.1f}" height="36" rx="11" '
                f'fill="#141026" stroke="#332A57" stroke-width="1"/>'
                f'<circle cx="{bx + 16}" cy="{y + 18}" r="3.2" fill="{colour}" opacity=".9"/>'
                f'<rect x="{bx}" y="{y}" width="{bw:.1f}" height="1" rx="1" fill="{colour}" opacity=".45"/>'
                + txt(bx + 27, y + 23, item, 12, "#D6CEF3", 500)
                + "</g>"
            )
            bx += bw + 8
        y += 36 + 30
        rows_end = y
    H = int(rows_end + 34)

    body = [
        f'<rect width="{W}" height="{H}" fill="url(#bg)"/>',
        '<circle cx="1050" cy="80" r="300" fill="url(#nebV)" opacity=".6"/>',
        '<circle cx="160" cy="480" r="300" fill="url(#nebC)" opacity=".35"/>',
        starfield(W, H, 40, 53),
        txt(48, 54, "AI Agents & Tools", 30, "url(#nameGrad)", 700),
        txt(48, 78, "STACK MAP  ·  EDGE INFERENCE / PRODUCT ENGINEERING / SYSTEMS", 8.8,
            DIM, 600, mono=True, ls=1.7),
    ] + body
    return W, H, d + "".join(body)


# --------------------------------------------------------------------------- #
# 6. footer
# --------------------------------------------------------------------------- #
SOCIALS = [
    ("GitHub", "github.com/ayushpatil5408", "https://github.com/ayushpatil5408"),
    ("LinkedIn", "in/ayush-ulhas-patil", "https://www.linkedin.com/in/ayush-ulhas-patil/"),
    ("X", "@PatilAyush78923", "https://x.com/PatilAyush78923"),
    ("Instagram", "@_ayush_patil__", "https://www.instagram.com/_ayush_patil__/"),
]


def build_footer(data: Data) -> tuple[int, int, str]:
    W, H = 1200, 300
    d = defs_common("8")
    body = [
        f'<rect width="{W}" height="{H}" fill="url(#bg)"/>',
        '<circle cx="600" cy="210" r="330" fill="url(#nebV)" opacity=".55"/>',
        '<circle cx="120" cy="40" r="220" fill="url(#nebC)" opacity=".3"/>',
        starfield(W, H, 42, 61),
        f'<line x1="0" y1="0" x2="{W}" y2="0" stroke="url(#hair)" stroke-width="1.4"/>',
        txt(600, 62, "CONNECT", 9.4, CYAN, 700, anchor="middle", mono=True, ls=4.4),
    ]

    widths = [text_width(label, 12.5) + 82 for label, _, _ in SOCIALS]
    total = sum(widths) + 14 * (len(SOCIALS) - 1)
    x = (W - total) / 2
    for i, ((label, handle, url), bw) in enumerate(zip(SOCIALS, widths)):
        body.append(
            f'<g><rect x="{x:.1f}" y="82" width="{bw:.1f}" height="46" rx="23" '
            f'fill="#141026" stroke="url(#cardStroke)" stroke-width="1"/>'
            f'<rect x="{x:.1f}" y="82" width="{bw:.1f}" height="46" rx="23" fill="url(#nebV)" '
            f'opacity=".12" class="soft"/>'
        )
        body.append(f'<circle cx="{x + 24:.1f}" cy="105" r="3.6" fill="{VIOLET}"/>')
        body.append(txt(x + 38, 110, label, 12.5, TEXT, 600))
        body.append(f'<path d="M{x + bw - 30:.1f},112 l8,-8 M{x + bw - 28:.1f},104 h6 v6" '
                    f'stroke="{CYAN}" stroke-width="1.4" fill="none" opacity=".8"/>')
        body.append("</g>")
        x += bw + 14

    body.append(txt(600, 178, "Stay curious.", 30, "url(#nameGrad)", 700, anchor="middle",
                    extra='filter="url(#glowM)"'))
    body.append(
        txt(600, 208, "Building offline-first intelligence — one architecture at a time.",
            13, "#C4BAE8", 400, anchor="middle")
    )
    body.append(
        txt(600, 244, f"{data.name.upper()}  ·  {data.year}  ·  RENDERED FROM LIVE GITHUB TELEMETRY",
            8, DIM, 600, anchor="middle", mono=True, ls=1.6)
    )
    body.append(
        f'<line x1="300" y1="270" x2="900" y2="270" stroke="url(#hair)" stroke-width="1" opacity=".7"/>'
    )
    return W, H, d + "".join(body)


# --------------------------------------------------------------------------- #
# write + validate
# --------------------------------------------------------------------------- #
def svg_doc(w: int, h: int, body: str, title: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        f'viewBox="0 0 {w} {h}" role="img" aria-label="{esc(title)}">\n'
        f"<title>{esc(title)}</title>\n{body}\n</svg>\n"
    )


def audit(path: Path, w: int, h: int) -> None:
    try:
        ET.parse(path)
    except ET.ParseError as exc:
        WARNINGS.append(f"{path.name}: XML parse error: {exc}")
        return
    text = path.read_text(encoding="utf-8")
    ids = set(re.findall(r'id="([^"]+)"', text))
    for ref in set(re.findall(r"url\(#([^)]+)\)", text)):
        if ref not in ids:
            WARNINGS.append(f"{path.name}: missing def id #{ref}")
    for match in re.finditer(
        r'<text ([^>]*)>([^<]*)</text>', text
    ):
        attrs, content = match.group(1), match.group(2)
        xm = re.search(r'x="([\d.]+)"', attrs)
        ym = re.search(r'y="([\d.]+)"', attrs)
        sm = re.search(r'font-size="([\d.]+)"', attrs)
        am = re.search(r'text-anchor="(\w+)"', attrs)
        lm = re.search(r'letter-spacing="([\d.-]+)"', attrs)
        fm = re.search(r'font-family="([^"]+)"', attrs)
        if not (xm and ym and sm):
            continue
        x, y, size = float(xm.group(1)), float(ym.group(1)), float(sm.group(1))
        anchor = am.group(1) if am else "start"
        ls = float(lm.group(1)) if lm else 0.0
        mono = bool(fm and "mono" in fm.group(1).lower())
        tw = text_width(content, size, mono=mono, ls=ls)
        left = x - tw / 2 if anchor == "middle" else x - tw if anchor == "end" else x
        if left < -1 or left + tw > w + 1:
            WARNINGS.append(
                f"{path.name}: text overflows x ({left:.0f}..{left + tw:.0f}): {content[:44]!r}"
            )
        if y > h - 2:
            WARNINGS.append(f"{path.name}: text below canvas (y={y:.0f}): {content[:40]!r}")


README = """<!--
  Generated by scripts/generate_profile.py — edit the script, not this file.
  Live GitHub telemetry · cosmic SVG system · #090714 / #8B5CF6 / #38BDF8
-->

<div align="center">
  <a href="https://github.com/ayushpatil5408">
    <img src="assets/hero-banner.svg" width="100%" alt="Ayush Ulhas Patil — full-stack and offline-first AI developer" />
  </a>
</div>

<div align="center">
  <a href="https://github.com/ayushpatil5408?tab=repositories">
    <img src="assets/about-showcase.svg" width="100%" alt="About Ayush Patil and featured repositories" />
  </a>
</div>

<div align="center">
  <a href="https://github.com/ayushpatil5408?tab=repositories">
    <img src="assets/stats-dashboard.svg" width="100%" alt="Live GitHub stats, languages and commit graphs" />
  </a>
</div>

<div align="center">
  <a href="https://github.com/ayushpatil5408">
    <img src="assets/neural-commits.svg" width="100%" alt="52 week contribution heatmap" />
  </a>
</div>

<div align="center">
  <a href="https://github.com/ayushpatil5408?tab=repositories">
    <img src="assets/tech-arsenal.svg" width="100%" alt="AI agents, languages, frameworks and devtools" />
  </a>
</div>

<!-- Project links point at the repo tab because Devdutt.exe / AuraRadar / Shield
     are still private. Swap in github.com/ayushpatil5408/<repo> once they ship. -->
<p align="center">
  <a href="https://github.com/ayushpatil5408?tab=repositories"><b>Devdutt.exe</b></a> ·
  <a href="https://github.com/ayushpatil5408?tab=repositories"><b>AuraRadar</b></a> ·
  <a href="https://github.com/ayushpatil5408?tab=repositories">Android Protective Shield</a>
</p>

<div align="center">
  <a href="https://github.com/ayushpatil5408">
    <img src="assets/footer.svg" width="100%" alt="Connect with Ayush Patil" />
  </a>
</div>

<p align="center">
  <a href="https://github.com/ayushpatil5408">GitHub</a> ·
  <a href="https://www.linkedin.com/in/ayush-ulhas-patil/">LinkedIn</a> ·
  <a href="https://x.com/PatilAyush78923">X</a> ·
  <a href="https://www.instagram.com/_ayush_patil__/">Instagram</a>
</p>
"""


def main() -> int:
    ASSETS.mkdir(parents=True, exist_ok=True)
    data = fetch_all()

    builds = [
        ("hero-banner.svg", build_hero, "Ayush Ulhas Patil — cosmic hero banner"),
        ("about-showcase.svg", build_about, "About Ayush Patil — holographic pass and featured repositories"),
        ("stats-dashboard.svg", build_stats, "GitHub stats dashboard"),
        ("neural-commits.svg", build_neural, "Neural commits — 52 week contribution heatmap"),
        ("tech-arsenal.svg", build_tech, "AI agents and tools matrix"),
        ("footer.svg", build_footer, "Connect with Ayush Patil"),
    ]
    for name, builder, title in builds:
        w, h, body = builder(data)
        path = ASSETS / name
        path.write_text(svg_doc(w, h, body, title), encoding="utf-8")
        audit(path, w, h)
        print(f"  wrote {path.relative_to(ROOT)}  ({path.stat().st_size / 1024:.0f} KB)")

    (ROOT / "README.md").write_text(README, encoding="utf-8")
    print("  wrote README.md")

    print(
        f"\ndata: {data.commits} commits · {data.public_repos} repos · {data.total_contributions} "
        f"contributions · {data.active_days} active days · streak {data.longest_streak}d"
    )
    if WARNINGS:
        print("\nwarnings:")
        for warning in WARNINGS:
            print(f"  - {warning}")
        hard = [w for w in WARNINGS if "overflows" in w or "parse error" in w or "missing def" in w]
        return 1 if hard else 0
    print("\nlayout audit: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
