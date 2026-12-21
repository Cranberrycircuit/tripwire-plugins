"""Ghost Devil. Watch FitGirl's release RSS feed with Tripwire 2.1 or newer.

Drop this file in plugins/ and restart. Only the category feed is requested.
Search, watchlist matching and alert selection all happen locally.
"""


from __future__ import annotations

import html
import re
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from core import Alert, http_get_text
from tools.common import FollowTool

MANIFEST = {
    "id": "fitgirl",
    "name": "Repacks",
    "devil": "Fitgirl Devil",
    "version": "0.1",
    "author": "you",
    "description": "What it watches, in one line.",
    "tripwire": "4",
    # every website it talks to. While it runs, Tripwire's web helpers refuse any other.
    "sites": ["fitgirl-repacks.site"],
    "color": "#8e4ec6",
}


FEED = "https://fitgirl-repacks.site/category/lossless-repack/feed/"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
MAX_PAGES = 3
KEEP = 30
POST = re.compile(r"https?://fitgirl-repacks\.site/([A-Za-z0-9_%~-]+)/?")
COVER = re.compile(r"""<img\b[^>]*?\bsrc=["'](https://i\d+\.imageban\.ru/out/[\w/-]+\.(?:jpg|jpeg|png|webp))["']""", re.I)
SIZE = re.compile(r"\b(Original|Repack) Size:\s*((?:from\s+)?[\d.,]+(?:\s*[/~-]\s*[\d.,]+)*\s*[KMGT]B)\b", re.I)
EDITION = re.compile(r"(?:\s+[–—-]\s+|,\s+)(?=(?:v\.?\s*\d|build\b|update\b|rev\.?\s*\d))|\s+\+\s+(?=\d+\s*DLC|bonus|all DLC)", re.I)


def words(s: str) -> str:
    """Keep word boundaries so e.g. 'Hades' won't match 'Shades'."""
    text = unicodedata.normalize("NFKD", s.casefold().replace("™", "").replace("&", " and "))
    text = "".join(c for c in text if not unicodedata.combining(c) and c not in "'’®")
    return re.sub(r"[\W_]+", " ", text).strip()


def parse_post(item: ET.Element) -> dict | None:
    link = POST.fullmatch((item.findtext("link") or "").strip())
    title = " ".join(html.unescape(item.findtext("title") or "").split())
    categories = [c.text.strip() for c in item.findall("category") if c.text]
    if not link or not title or "Lossless Repack" not in categories:
        return None
    try:
        date = parsedate_to_datetime(item.findtext("pubDate") or "")
        at = int(date.timestamp())
    except (ValueError, TypeError, OverflowError, OSError):
        return None
    # Only take structured facts from the header. Never render the feed's HTML.
    content = (item.findtext(CONTENT) or item.findtext("description") or "")[:5000]
    header = re.split(r"Download Mirrors|Repack Features", content, maxsplit=1, flags=re.I)[0]
    text = " ".join(html.unescape(re.sub("<[^>]*>", " ", header)).split())
    number = re.match(r"#(\d+)", text)
    updated = bool(re.match(r"#\d+\s+(?:[A-Z0-9-]+\s+){0,3}Updated\b", text, re.I))
    cover = COVER.search(header)
    sizes = {k.lower(): v for k, v in SIZE.findall(text)}
    parts = EDITION.split(title, maxsplit=1)
    guid = re.search(r"[?&]p=(\d+)\b", item.findtext("guid") or "")
    return {
        "key": "post:" + guid[1] if guid else "slug:" + link[1],
        "title": parts[0][:200], "detail": parts[1][:140] if len(parts) > 1 else "",
        "url": f"https://fitgirl-repacks.site/{link[1]}/", "at": at, "updated": updated,
        "number": number[1] if number else "", "image": cover[1] if cover else "",
        "size": sizes.get("repack", ""), "original": sizes.get("original", ""),
        "genres": [c[:32] for c in categories if c not in ("Lossless Repack", "2D", "3D")][:3],
    }


def read_page(page: int) -> list[dict]:
    xml = http_get_text(FEED, {"paged": page} if page > 1 else None)
    if "<!DOCTYPE" in xml:
        raise ValueError("FitGirl returned a web page instead of a release feed")
    try:
        root = ET.fromstring(xml.lstrip("\ufeff \r\n\t"))
    except ET.ParseError as exc:
        raise ValueError("Could not read FitGirl's RSS feed") from exc
    posts = [p for item in root.findall("./channel/item") if (p := parse_post(item))]
    if not posts:
        raise ValueError("No valid releases in the FitGirl feed. Keeping the last good list.")
    return posts


class FitGirl(FollowTool):
    id = "fitgirl"
    name = "FitGirl Repacks"
    devil = "Ghost Devil"
    color = "#b69aff"
    icon = ('<path d="M4 20.5V11a8 8 0 1 1 16 0v9.5l-4-2.8-4 2.8-4-2.8z"/>'
            '<path d="M9 10v2m6-2v2" stroke-width="2.5"/>')
    blurb = "New and updated repacks, with release dates and sizes."
    defaults = {"interval_minutes": 60, "follows": [], "alert_all": False,
                "include_updates": True, "follow_steam": False}

    def __init__(self, core):
        super().__init__(core)
        self._poll = threading.Lock()

    def search(self, q: str) -> list[dict]:
        # A prospective game doesn't need to be in the feed yet.
        name = " ".join(q.split())
        if not words(name) or len(name) > 200:
            return []
        return [{"id": words(name), "name": name, "extra": "Watch this title or phrase"}]

    def make_follow(self, body: dict) -> dict:
        choices = self.search(str(body.get("name") or ""))
        if not choices:
            raise ValueError("Enter a title or phrase of up to 200 characters")
        return {"id": choices[0]["id"], "name": choices[0]["name"]}

    def action(self, name, body, query):
        if name == "settings":
            self.apply_settings(body, interval_minutes=(15, 10080))
            self.core.config.save()
            if "interval_minutes" in body or body.get("auto_check") or body.get("enabled"):
                self.core.check_soon(self.id)
            return {"ok": True}
        if name == "remove":
            # The feed cache belongs to the tool, never to a single followed phrase.
            self.cfg["follows"] = [f for f in self.follows if self.fkey(f) != body["key"]]
            self.core.config.save()
            return {"ok": True}
        return super().action(name, body, query)

    def watches(self) -> dict[str, str]:
        out = {words(f["name"]): "Following" for f in self.follows}
        if self.cfg["follow_steam"]:
            for tid, key, label in (("price_watcher", "games", "Price Watcher"), ("radar", "follows", "Radar")):
                tool = self.core.tools.get(tid)
                if tool:
                    for game in tool.cfg.get(key, []):
                        if phrase := words(game.get("name") or ""):
                            out.setdefault(phrase, label)
        return out

    @staticmethod
    def matches(post: dict, watches: dict) -> list[str]:
        title = " " + words(post["title"]) + " "
        return [phrase for phrase in watches if phrase and f" {phrase} " in title]

    def check(self) -> list[Alert]:
        with self._poll:
            return self._check()

    def _check(self) -> list[Alert]:
        old = self.state.get("recent", [])
        latest = old[0]["at"] if old else 0
        recent = {p["key"]: p for p in old}
        incoming = {}
        for page in range(1, MAX_PAGES + 1):
            batch = read_page(page)
            for p in batch:
                if p["key"] not in incoming or p["at"] > incoming[p["key"]]["at"]:
                    incoming[p["key"]] = p
            if not latest or min(p["at"] for p in batch) <= latest:
                break
        else:
            self.warn("More than three feed pages since the last check. Some older releases may be missing.")

        watches, cfg = self.watches(), self.cfg
        alerts = []
        for p in sorted(incoming.values(), key=lambda x: x["at"], reverse=True):
            previous = recent.get(p["key"])
            if previous and previous["at"] > p["at"]:
                continue
            # A republished game can keep the same WordPress ID and URL.
            if previous and (previous["updated"] or previous["at"] < p["at"]):
                p["updated"] = True
            recent[p["key"]] = p
            if not latest or p["at"] < latest or (previous and previous["at"] == p["at"]):
                continue
            if p["updated"] and not cfg["include_updates"]:
                continue
            if cfg["alert_all"] or self.matches(p, watches):
                alerts.append(self.alert(p))
                self.log(f"{'updated' if p['updated'] else 'new'} repack: {p['title']}")
        # Remember *all* releases, even muted ones. Changing options won't replay them.
        self.state.update(recent=sorted(recent.values(), key=lambda x: x["at"], reverse=True)[:KEEP],
                          checked=int(time.time()))
        self.log(f"{len(incoming)} releases checked · " + (f"{len(alerts)} alerts" if latest else "first check, silent"))
        return alerts

    def alert(self, p: dict) -> Alert:
        kind = "Updated repack" if p["updated"] else "New repack"
        sizes = [f"Repack {p['size']}" if p["size"] else "", f"Original {p['original']}" if p["original"] else ""]
        body = " · ".join(filter(None, [p["detail"], *sizes])) or kind
        embed = {"author": {"name": f"FitGirl · {kind}"}, "title": p["title"], "url": p["url"],
                 "description": body[:280], "color": int(self.color[1:], 16)}
        if p["image"]:
            embed["thumbnail"] = {"url": p["image"]}
        return Alert(self.id, embed, title=f"FitGirl · {kind}: {p['title']}", body=body,
                     image=p["image"], url=p["url"])

    def ui(self) -> dict:
        watches = self.watches()
        items, hits = [], {}
        for p in self.state.get("recent", []):
            matches = self.matches(p, watches)
            for term in matches:
                hits.setdefault(term, []).append(p)
            kind = "Updated" if p["updated"] else "New"
            stamp = time.strftime("%d %b", time.localtime(p["at"]))
            source = watches[matches[0]] if matches else ""
            label = " · ".join(filter(None, [kind + " repack", "#" + p["number"] if p["number"] else "", stamp]))
            items.append({
                "key": p["key"], "url": p["url"], "title": p["title"], "at": p["at"],
                "image": p["image"], "tall": True, "label": label, "line": p["detail"] or "FitGirl Repacks",
                "pill": f"{kind} · {stamp}", "big": p["size"],
                "small": f"Original size {p['original']}" if p["original"] else "",
                "about": " · ".join(p["genres"]), "chips": [source] if source else [],
                "filters": ["all", "updates" if p["updated"] else "new"] + (["matches"] if matches else []),
                "quick_follow": not matches,
            })
        follows = []
        for f in self.follows:
            found = hits.get(words(f["name"]), [])
            follows.append({"key": self.fkey(f), "name": f["name"], "image": found[0]["image"] if found else "",
                            "sub": f"{len(found)} in recent releases" if found else "Waiting for a match"})
        matched = sum("matches" in i["filters"] for i in items)
        updated = sum("updates" in i["filters"] for i in items)
        scope = "all games" if self.cfg["alert_all"] else "watched titles only"
        what = "New and updated repacks" if self.cfg["include_updates"] else "New repacks"
        note = f"{what} will trigger alerts for {scope}." if watches or self.cfg["alert_all"] else (
            "Alerts are quiet. Follow a title below or turn on alerts for all games.")
        return {
            "board": {
                "spot_title": "Recent repacks", "items": items, "tiles": "tall",
                "filters": [
                    {"key": "all", "label": f"All · {len(items)}"},
                    {"key": "new", "label": f"New · {len(items) - updated}", "empty": "No new games in recent releases."},
                    {"key": "updates", "label": f"Updated · {updated}", "empty": "No updated repacks in recent releases."},
                    {"key": "matches", "label": f"Matches · {matched}",
                     "empty": "No recent matches. You can follow a game below even before it comes out."},
                ],
                "empty": "Press Check now to load the latest repacks. The first check is silent.",
                "updated": self.state.get("checked"), "note": note,
                "find": {"title": "Watch a title or series", "placeholder": "Game or phrase, e.g. Persona 4",
                         "button": "Follow", "free_text": True},
                "follow_title": "Watchlist", "follows": follows,
                "options": [
                    {"key": "follow_steam", "label": "Also match Price Watcher and Radar", "type": "bool"},
                    {"key": "alert_all", "label": "Alert me for all games", "type": "bool"},
                    {"key": "include_updates", "label": "Include updated repacks in alerts", "type": "bool"},
                    {"key": "interval_minutes", "label": "Check every (min)", "type": "number", "min": 15},
                ],
                "stats": [[len(items) - updated, "new repacks"], [updated, "updates"],
                          [len(watches), "titles watched"], [matched, "matches"]],
            },
            "home": {"stat": matched if watches else len(items),
                     "label": ("watchlist match" if matched == 1 else "watchlist matches") if watches else "recent repacks"},
        }
