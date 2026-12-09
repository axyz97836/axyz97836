import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from xml.sax.saxutils import escape

API_URL = "https://api.github.com/graphql"
QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""


def fetch_contributions(username: str, token: str) -> list[dict]:
    end_time = datetime.now(timezone.utc)
    start_time = end_time - timedelta(days=365)
    payload = json.dumps(
        {
            "query": QUERY,
            "variables": {
                "login": username,
                "from": start_time.isoformat().replace("+00:00", "Z"),
                "to": end_time.isoformat().replace("+00:00", "Z"),
            },
        }
    ).encode("utf-8")
    request = Request(
        API_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "github-profile-contribution-chart",
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"GitHub GraphQL request failed: {exc}") from exc

    if data.get("errors"):
        messages = "; ".join(
            item.get("message", "Unknown GraphQL error")
            for item in data["errors"]
        )
        raise RuntimeError(f"GitHub GraphQL returned an error: {messages}")

    user = (data.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user '{username}' was not found.")

    weeks = user["contributionsCollection"]["contributionCalendar"]["weeks"]
    return weeks[-52:]


def build_svg(username: str, weeks: list[dict]) -> str:
    width, height = 1000, 300
    left, right, top, bottom = 62, 28, 72, 48
    plot_width = width - left - right
    plot_height = height - top - bottom

    weekly_totals = []
    week_dates = []
    for week in weeks:
        days = week.get("contributionDays", [])
        weekly_totals.append(sum(day.get("contributionCount", 0) for day in days))
        week_dates.append(date.fromisoformat(days[0]["date"]) if days else None)

    maximum = max(weekly_totals, default=0)
    scale_max = max(4, ((maximum + 3) // 4) * 4)
    bar_step = plot_width / max(1, len(weekly_totals))
    bar_width = max(3, bar_step * 0.62)
    total = sum(weekly_totals)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(username)} contribution activity over the last 52 weeks">',
        '<defs><linearGradient id="bar" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#2dd4bf"/><stop offset="100%" stop-color="#2563eb"/></linearGradient></defs>',
        '<rect width="100%" height="100%" rx="14" fill="#0d1117"/>',
        '<text x="32" y="36" fill="#f0f6fc" font-family="Arial, sans-serif" font-size="20" font-weight="700">Contribution Activity</text>',
        f'<text x="{width - 32}" y="36" text-anchor="end" fill="#8b949e" font-family="Arial, sans-serif" font-size="13">{total:,} contributions · last 52 weeks</text>',
    ]

    for tick in range(5):
        value = round(scale_max * tick / 4)
        y = top + plot_height - (plot_height * tick / 4)
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" stroke="#30363d" stroke-width="1" />'
        )
        parts.append(
            f'<text x="{left - 12}" y="{y + 4:.1f}" text-anchor="end" fill="#8b949e" font-family="Arial, sans-serif" font-size="11">{value}</text>'
        )

    for index, value in enumerate(weekly_totals):
        x = left + index * bar_step + (bar_step - bar_width) / 2
        bar_height = (value / scale_max) * plot_height if scale_max else 0
        y = top + plot_height - bar_height
        parts.append(
            f'<rect x="{x:.2f}" y="{y:.2f}" width="{bar_width:.2f}" height="{max(1, bar_height):.2f}" rx="2" fill="url(#bar)" opacity="0.92"><title>{value} contributions</title></rect>'
        )

        current = week_dates[index]
        previous = week_dates[index - 1] if index > 0 else None
        if current and (previous is None or current.month != previous.month):
            label = current.strftime("%b")
            parts.append(
                f'<text x="{left + index * bar_step:.1f}" y="{height - 18}" fill="#8b949e" font-family="Arial, sans-serif" font-size="11">{label}</text>'
            )

    parts.extend(
        [
            f'<text x="{left}" y="{height - 18}" fill="#8b949e" font-family="Arial, sans-serif" font-size="11">52 weeks ago</text>',
            f'<text x="{width - right}" y="{height - 18}" text-anchor="end" fill="#8b949e" font-family="Arial, sans-serif" font-size="11">Today</text>',
            f'<text x="{width - 32}" y="{height - 5}" text-anchor="end" fill="#6e7681" font-family="Arial, sans-serif" font-size="9">Updated daily from GitHub · @{escape(username)}</text>',
            "</svg>",
        ]
    )
    return "\n".join(parts)


def main() -> int:
    username = os.environ.get("GITHUB_USERNAME", "").strip()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not username or not token:
        print("GITHUB_USERNAME and GITHUB_TOKEN are required.", file=sys.stderr)
        return 1

    try:
        weeks = fetch_contributions(username, token)
        svg = build_svg(username, weeks)
    except (RuntimeError, KeyError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    output = Path("profile/contributions.svg")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(svg, encoding="utf-8")
    print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
