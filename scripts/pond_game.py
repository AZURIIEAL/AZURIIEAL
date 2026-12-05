#!/usr/bin/env python3
"""Feed the koi: the game behind the pond on this profile.

Anyone can open an issue titled "koi|feed" (the README has a link that fills it in). The
workflow in .github/workflows/feed-koi.yml then runs this script:

    python scripts/pond_game.py play      # read open koi|feed issues, update the pond
    python scripts/pond_game.py respond   # thank each feeder and close their issue
    python scripts/pond_game.py render    # redraw the SVG and scoreboard from data/pond.json

`play` handles every open koi|feed issue, not only the one that triggered the run, so feedings
that arrive while another run is busy are never lost. Every PER_KOI feedings a new koi joins
the pond, up to MAX_FISH.

Standard library and the `gh` CLI only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import koi_pond  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "data" / "pond.json"
README = ROOT / "README.md"
SVG = ROOT / "assets" / "koi-pond.svg"
OUT = Path(os.environ.get("POND_OUT", ROOT / ".pond"))  # replies and commit message, not committed
REPO = os.environ.get("GITHUB_REPOSITORY", "AZURIIEAL/AZURIIEAL")

TITLE = "koi|feed"
SEED = 7
BASE_FISH, MAX_FISH, PER_KOI = 7, 12, 10
COOLDOWN = timedelta(minutes=10)
RECENT = 8
LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
START, END = "<!-- POND:START -->", "<!-- POND:END -->"

KOI_NAMES = {
    "kohaku": "a kohaku (white, with red patches)",
    "showa": "a showa (black, red and white)",
    "yamabuki": "a yamabuki (solid gold)",
    "ogon": "an ogon (metallic orange)",
    "tancho": "a tancho (white, with a red crown)",
    "asagi": "an asagi (blue-grey back, red flanks)",
    "chagoi": "a chagoi (bronze, and the friendliest)",
    "bekko": "a bekko (white, with black spots)",
    "shiro": "a shiro utsuri (black, wrapped in white)",
}


def now() -> datetime:
    return datetime.now(timezone.utc)


def parse_time(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def ordinal(k: int) -> str:
    suffix = "th" if 10 <= k % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(k % 10, "th")
    return f"{k}{suffix}"


def fish_count(feedings: int) -> int:
    return min(MAX_FISH, BASE_FISH + feedings // PER_KOI)


def load() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"feedings": 0, "feeders": {}, "recent": [], "last_fed": {}}


def save(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


# --------------------------------------------------------------------------------------------
# Drawing


def caption(state: dict) -> str:
    if not state["recent"]:
        return "the koi are hungry · feed them from the README"
    last = state["recent"][0]["login"]
    times = "once" if state["feedings"] == 1 else f"{state['feedings']} times"
    return f"fed {times} · last by @{last}"


def scoreboard(state: dict) -> str:
    fed = state["feedings"]
    koi = fish_count(fed)
    next_koi = "the pond is full" if koi >= MAX_FISH else f"{PER_KOI - fed % PER_KOI} feedings"
    body = quote("Just press **Create**. The koi will take it from here.")
    link = f"https://github.com/{REPO}/issues/new?title={quote(TITLE, safe='')}&body={body}"

    out = [
        START,
        '<h2 align="center">🍙 Feed the koi</h2>',
        "",
        '<p align="center">The koi above are hungry. Drop some food in and they will race for it.<br>',
        "Your name goes on the board, and every "
        f"{PER_KOI} feedings a new koi joins the pond.</p>",
        "",
        f'<p align="center"><a href="{link}"><img alt="Feed the koi" '
        f'src="https://img.shields.io/badge/{quote("🍙 feed the koi")}-f97316?style=for-the-badge&labelColor=0a0a0c"></a></p>',
        "",
        '<div align="center">',
        "",
        "| 🐟 Koi in the pond | 🍙 Times fed | 👥 Feeders | ✨ Next koi joins in |",
        "| :-: | :-: | :-: | :-: |",
        f"| {koi} | {fed} | {len(state['feeders'])} | {next_koi} |",
        "",
        "</div>",
        "",
    ]
    if state["recent"]:
        out += ["<details>", "<summary><b>Recent feedings</b></summary>", "", "| # | Who | When (UTC) |", "| :-: | :-- | :-- |"]
        for r in state["recent"]:
            when = parse_time(r["at"]).strftime("%d %b %Y, %H:%M")
            out.append(f"| {r['n']} | [@{r['login']}](https://github.com/{r['login']}) | {when} |")
        out += ["", "</details>", ""]
        top = sorted(state["feeders"].items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        out += ["<details>", "<summary><b>Top feeders</b></summary>", "", "| Feedings | Who |", "| :-: | :-- |"]
        out += [f"| {c} | [@{u}](https://github.com/{u}) |" for u, c in top]
        out += ["", "</details>", ""]
    out += [
        "<details>",
        "<summary><b>How it works</b></summary>",
        "",
        "The button opens an issue titled `koi|feed`. Creating it starts a "
        "[GitHub Action](.github/workflows/feed-koi.yml) that runs "
        "[`scripts/pond_game.py`](scripts/pond_game.py): it counts your feeding, redraws the pond with "
        "[`scripts/koi_pond.py`](scripts/koi_pond.py), updates this board, and closes your issue with a thank-you. "
        "You can feed once every 10 minutes.",
        "",
        "The pond is a single animated SVG with no JavaScript, which is why it moves inside a README. "
        "Each koi is a chain of cells riding a looping path, and the food is timed from that path "
        "so a fish arrives just as it lands.",
        "",
        "</details>",
        END,
    ]
    return "\n".join(out)


def render(state: dict) -> None:
    svg = koi_pond.build(SEED, fish_count(state["feedings"]), caption=caption(state))
    SVG.write_text(svg, encoding="utf-8", newline="\n")
    text = README.read_text(encoding="utf-8")
    if START not in text or END not in text:
        raise SystemExit(f"README.md needs {START} and {END} markers")
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    README.write_text(head + scoreboard(state) + tail, encoding="utf-8", newline="\n")


# --------------------------------------------------------------------------------------------
# Game


def play() -> None:
    state = load()
    issues = json.loads(gh("api", f"repos/{REPO}/issues?state=open&per_page=100&sort=created&direction=asc"))
    replies, fed_by = [], []
    for issue in issues:
        if "pull_request" in issue or issue["title"].strip().lower() != TITLE:
            continue
        login = issue["user"]["login"]
        # A fresh issue counts from when it was opened (it may have waited behind another run).
        # An old one was reopened, so it counts from now.
        created = parse_time(issue["created_at"])
        if now() - created > timedelta(minutes=5):
            created = now()
        if issue["user"].get("type") == "Bot" or not LOGIN.match(login):
            replies.append({"number": issue["number"], "reason": "not planned",
                            "body": "Only people can feed the koi. 🐟"})
            continue
        last = state["last_fed"].get(login)
        if last and created - parse_time(last) < COOLDOWN:
            wait = COOLDOWN - (created - parse_time(last))
            mins = max(1, round(wait.total_seconds() / 60))
            replies.append({"number": issue["number"], "reason": "not planned",
                            "body": f"@{login} the koi are still full from your last feeding. "
                                    f"Try again in about {mins} minute{'s' if mins != 1 else ''}! 🐟"})
            continue

        before = fish_count(state["feedings"])
        state["feedings"] += 1
        fed = state["feedings"]
        state["feeders"][login] = state["feeders"].get(login, 0) + 1
        state["last_fed"][login] = created.isoformat()
        state["recent"] = ([{"n": fed, "login": login, "at": created.isoformat(), "issue": issue["number"]}]
                           + state["recent"])[:RECENT]
        fed_by.append(login)

        msg = [f"🍙 *Splash!* @{login}, your food is in the pond and the koi are racing for it.", "",
               f"That was feeding **#{fed}**"
               + (f", and your {ordinal(state['feeders'][login])}." if state["feeders"][login] > 1 else ".")]
        after = fish_count(fed)
        if after > before:
            variety = koi_pond.VARIETIES[(after - 1) % len(koi_pond.VARIETIES)]
            msg += ["", f"🎉 Your feeding brought a new koi into the pond: {KOI_NAMES.get(variety, variety)}!"]
        elif after < MAX_FISH:
            left = PER_KOI - fed % PER_KOI
            msg += ["", f"{left} more feeding{'s' if left != 1 else ''} until a new koi joins."]
        msg += ["", f"[Go see the pond](https://github.com/{REPO.split('/')[0]}). "
                "GitHub can take a few minutes to show the new picture."]
        replies.append({"number": issue["number"], "reason": "completed", "body": "\n".join(msg)})

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "replies.json").write_text(json.dumps(replies, indent=2), encoding="utf-8")
    if fed_by:
        save(state)
        render(state)
        who = ", ".join(dict.fromkeys(fed_by))
        (OUT / "commit.txt").write_text(f"Feed the koi: {who}\n", encoding="utf-8")
    print(f"{len(replies)} issue(s), {len(fed_by)} feeding(s); total {state['feedings']}")


def respond() -> None:
    path = OUT / "replies.json"
    if not path.exists():
        return
    for r in json.loads(path.read_text(encoding="utf-8")):
        gh("issue", "close", str(r["number"]), "--repo", REPO, "--reason", r["reason"], "--comment", r["body"])
        print(f"closed #{r['number']} ({r['reason']})")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "render"
    if cmd == "play":
        play()
    elif cmd == "respond":
        respond()
    elif cmd == "render":
        render(load())
        print(f"rendered {SVG.relative_to(ROOT)} and the README scoreboard")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
