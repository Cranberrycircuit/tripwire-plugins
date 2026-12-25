"""Cosmos Devil: Pulse, for AI Dungeon.

A Tripwire plugin (needs Tripwire 4.1). Pick AI Dungeon creators; when one of them publishes a scenario,
Pulse saves a copy of what a signed-in player gets (description, opening, Plot Essentials, Author's Note,
AI Instructions, Story Cards, thumbnail) and sends it to Discord as a file.

How the login works: Tripwire never sees it. A small helper script runs in your own browser, on the
AI Dungeon tab where you're already signed in, like a friend with a library card: Tripwire hands over a
list ("anything new from these three?"), the friend looks with their own card and brings back the pages.
Your password and session stay in the browser. The price: the AI Dungeon tab has to be open.

The helper only reads. It knows five questions (who am I, who follows me, is there such a user, what did they publish,
what's in this scenario) and has no way to post, edit, like or delete anything.
"""

import json
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import core as C
from core import Alert, http_get_bytes
from tools.common import FollowTool, ts

MANIFEST = {
    "id": "pulse",
    "name": "Pulse",
    "devil": "Cosmos Devil",
    "version": "1.0",
    "author": "Cranberrycircuit",
    "description": "New AI Dungeon scenarios from creators you pick, sent to Discord as a file. Reads through your own signed-in browser tab.",
    "tripwire": "4.1",
    "sites": ["discord.com", "discordapp.com", "images.aidungeon.com"],
    "color": "#e0559b",
    "changes": "First release.",
}

SITE = "https://play.aidungeon.com"
ID_OK = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
NAME_OK = re.compile(r"^[^\s/\\?#@]{1,60}$")
LIST_SIZE = 100          # how many of a creator's newest scenarios the helper asks for
QUIET_AFTER = 200        # seconds without a word from the helper before it counts as away
MAX_TRIES = 5
KEEP_TRYING = 2 * 86400  # a file Discord didn't take is retried for two days
LIBRARY = Path(C.__file__).resolve().parent / "pulse"   # every copy is kept here too


def scenario_url(sid: str) -> str:
    return f"{SITE}/scenario/{sid}"


def text(v) -> str:
    return v.strip() if isinstance(v, str) else ""


def cut(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n - 1].rsplit(" ", 1)[0] + "…"


def instructions(raw) -> str:
    """AI Instructions arrive as plain text or as {type, scenario, custom}."""
    if isinstance(raw, dict):
        order = ("custom", "scenario") if raw.get("type") == "custom" else ("scenario", "custom")
        return next((text(raw.get(k)) for k in order if text(raw.get(k))), "")
    return text(raw)


def safe_name(s: str, fallback: str) -> str:
    """A file name Windows accepts too."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .")[:70].strip(" .")
    if not s or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", s):
        return fallback
    return s


def write_up(sc: dict, listing: dict) -> str:
    """The scenario as one readable file."""
    st = sc.get("state") if isinstance(sc.get("state"), dict) else {}
    get = lambda k: sc.get(k) if sc.get(k) not in (None, "") else listing.get(k)
    who = text((sc.get("user") or {}).get("username")) or text((listing.get("user") or {}).get("username"))
    out = [f"# {text(get('title')) or 'Untitled'}", "",
           f"- Creator: {who}", f"- Link: {scenario_url(sc['shortId'])}",
           f"- Rating: {text(listing.get('contentRating')) or 'not given'}",
           f"- Tags: {', '.join(str(t) for t in get('tags') or []) or 'none'}",
           f"- Thumbnail: {text(get('image')) or 'none'}",
           f"- Copied: {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC", ""]

    def part(name: str, body: str):
        out.extend([f"## {name}", "", body or "(empty)", ""])

    part("Description", text(get("description")))
    if text(sc.get("advancedDescription")):
        part("Full description", text(sc["advancedDescription"]))
    part("Opening (prompt)", text(st.get("prompt")))
    part("Plot Essentials", text(st.get("plotEssentials")))
    part("Author's Note", text(st.get("authorsNote")))
    part("AI Instructions", instructions(st.get("instructions")))
    if text(st.get("storySummary")):
        part("Story Summary", text(st["storySummary"]))
    cards = [c for c in st.get("storyCards") or [] if isinstance(c, dict)]
    out.extend([f"## Story Cards ({len(cards)})", ""])
    for c in cards:
        kind = text(c.get("type"))
        out.append(f"### {text(c.get('title')) or 'Untitled card'}" + (f" [{kind}]" if kind else ""))
        out.append("")
        if text(c.get("keys")):
            out.extend([f"Triggers: {text(c['keys'])}", ""])
        out.extend([text(c.get("value")) or "(empty)", ""])
        if text(c.get("description")):
            out.extend([f"Notes: {text(c['description'])}", ""])
    return "\n".join(out).rstrip() + "\n"


def post_file(hook: str, content: str, files: list[tuple[str, bytes, str]]) -> None:
    """A webhook message with attachments. Tripwire's own sender only does cards, so this builds the
    parcel by hand: one form part per file, plus the message itself."""
    mark = "tripwire" + secrets.token_hex(12)
    body = bytearray()

    def add(head: str, data: bytes):
        body.extend(f"--{mark}\r\nContent-Disposition: form-data; {head}\r\n\r\n".encode())
        body.extend(data + b"\r\n")

    add('name="payload_json"\r\nContent-Type: application/json',
        json.dumps({"username": "Tripwire", "content": content[:1900], "allowed_mentions": {"parse": []}}).encode())
    for i, (name, data, kind) in enumerate(files):
        add(f'name="files[{i}]"; filename="{name}"\r\nContent-Type: {kind}', data)
    body.extend(f"--{mark}--\r\n".encode())
    req = urllib.request.Request(hook, data=bytes(body), method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={mark}",
                                          "User-Agent": C.USER_AGENT})
    C._open(req, 60)   # Tripwire's own opener: it holds this plugin to its list of sites


class Pulse(FollowTool):
    id = "pulse"
    name = "Pulse"
    devil = "Cosmos Devil"
    color = "#e0559b"
    blurb = "New AI Dungeon scenarios from the creators you pick, sent as a file."
    icon = '<path d="M2.5 12h4l2.5-7 5 14 2.5-7h5"/>'
    defaults = {"interval_minutes": 15, "follows": [], "mature": True, "unrated": True, "send_image": True,
                "pair_code": ""}

    def __init__(self, core):
        super().__init__(core)
        self.busy = threading.RLock()
        self.started = time.time()
        self.heard = 0.0        # when the helper last spoke
        self.due = True         # a round is wanted (the timer or "Check now" asked)
        self.lease = 0.0        # one tab does the round; the others rest until this moment
        self.trouble = ""       # what the helper said went wrong
        if not self.cfg.get("pair_code"):
            self.cfg["pair_code"] = secrets.token_urlsafe(18)

    # ------------------------------------------------------------ small helpers
    @property
    def courier_code(self) -> str:
        return self.cfg.get("pair_code", "")

    @property
    def me(self) -> dict:
        return self.state.setdefault("@me", {})

    @property
    def want(self) -> list[dict]:
        """Scenarios whose contents still have to be fetched."""
        return self.state.setdefault("@want", [])

    @property
    def unsent(self) -> list[dict]:
        """Files saved here that Discord hasn't got yet."""
        return self.state.setdefault("@unsent", [])

    @staticmethod
    def fkey(f: dict) -> str:
        return str(f["id"]).lower()

    def here(self) -> bool:
        return time.time() - self.heard < QUIET_AFTER

    # ------------------------------------------------------------ picking creators
    def suggestions(self) -> list[tuple[str, str]]:
        """(name, why), the creators you follow first, then the people who follow you."""
        out, seen = [], {self.fkey(f) for f in self.follows} | {text(self.me.get("username")).lower()}
        for names, why in ((self.me.get("following"), "you follow them"), (self.me.get("followers"), "follows you")):
            for n in names or []:
                if n.lower() not in seen:
                    seen.add(n.lower())
                    out.append((n, why))
        return out

    @staticmethod
    def clean_name(s: str) -> str:
        s = str(s).strip()
        m = re.search(r"aidungeon\.com/(?:profile|user)/([^/?#\s]+)", s)
        s = urllib.request.unquote(m.group(1)) if m else s.lstrip("@")
        return s if NAME_OK.match(s) else ""

    def search(self, q: str) -> list[dict]:
        name = self.clean_name(q)
        if not name:
            return []
        hits = [{"id": n, "name": n, "extra": why} for n, why in self.suggestions() if name.lower() in n.lower()][:8]
        if not any(h["id"].lower() == name.lower() for h in hits):
            hits.append({"id": name, "name": name, "extra": "exact username"})
        return hits

    def make_follow(self, body: dict) -> dict:
        name = self.clean_name(body.get("id") or body.get("q") or "")
        if not name:
            raise ValueError("that doesn't look like an AI Dungeon username")
        return {"id": name, "name": name, "image": ""}

    def action(self, name, body, query):
        if name == "helper.user.js":
            return {"_file": HELPER.encode(), "_name": "pulse.user.js", "_type": "text/javascript"}
        if name == "watch_many":
            asked = str(body.get("names", "")).strip()
            if asked.lower() == "following":
                names = [n for n, why in self.suggestions() if why == "you follow them"]
                if not names:
                    return {"error": "nobody left to add (or the helper hasn't connected yet)"}
            else:
                names = [self.clean_name(n) for n in asked.split(",")]
            have, added = {self.fkey(f) for f in self.follows}, 0
            for n in names:
                if n and n.lower() not in have:
                    self.follows.append({"id": n, "name": n, "image": ""})
                    have.add(n.lower())
                    added += 1
            self.core.config.save()
            self.core.check_soon(self.id)
            return {"ok": True, "added": added}
        if name == "copy_one":
            m = re.search(r"/scenario/([A-Za-z0-9_-]{3,64})", str(body.get("link", "")))
            if not m:
                return {"error": "paste a link like play.aidungeon.com/scenario/..."}
            with self.busy:
                if not any(w["id"] == m.group(1) for w in self.want):
                    self.want.append({"id": m.group(1), "tries": 0, "asked": True, "listing": {}})
                self.due = True
            return {"ok": True, "note": "on it: the file arrives in a minute or so" if self.here() else
                    "noted: it's fetched as soon as your AI Dungeon tab is open"}
        return super().action(name, body, query)

    # ------------------------------------------------------------ the timer's part
    def check(self) -> list:
        """The timer doesn't visit AI Dungeon itself. It rings the bell; the helper hears it within a minute."""
        self.due = True
        if (self.follows or self.want) and not self.here() and time.time() - self.started > QUIET_AFTER:
            self.warn("the helper is quiet: open play.aidungeon.com in the browser that has it, signed in"
                      if self.me.get("username") else "not connected yet: see the setup steps on this tab")
        elif self.trouble:
            self.warn(self.trouble)
        self.send_waiting()
        return []

    # ------------------------------------------------------------ the helper's part
    def courier(self, msg: dict) -> dict:
        """One message from the helper. It says what it found, and hears what to do next."""
        with self.busy:
            self.heard = time.time()
            what = msg.get("do")
            if what == "hello":
                return self.on_hello()
            if what == "me":
                self.on_me(msg)
            elif what == "list":
                self.on_list(msg)
            elif what == "scenario":
                alert = self.on_scenario(msg)
                if alert:
                    self.core.deliver([alert])
                    self.core.state.count_alerts(self.id, 1)
                    self.send_waiting()
            elif what == "trouble":
                self.trouble = cut(text(msg.get("why")), 200)
                self.log(f"helper: {self.trouble}")
                self.lease = 0
            elif what == "done":
                self.lease = 0
                self.trouble = ""
            return {"ok": True, "want": [w["id"] for w in self.want][:20]}

    def on_hello(self) -> dict:
        now = time.time()
        off = not self.cfg.get("enabled", True) or self.core.config.core.get("paused")
        if off or not self.due or now < self.lease:
            return {"rest": True}
        self.due, self.lease = False, now + 600
        ratings = ["Everyone", "Teen"] + (["Mature"] if self.cfg["mature"] else []) + (["Unrated"] if self.cfg["unrated"] else [])
        return {"rest": False, "creators": [f["id"] for f in self.follows], "ratings": ratings, "size": LIST_SIZE,
                "me": now - self.me.get("at", 0) > 6 * 3600, "want": [w["id"] for w in self.want][:20]}

    def on_me(self, m: dict) -> None:
        names = lambda k: [n for n in m.get(k) or [] if isinstance(n, str) and NAME_OK.match(n)][:3000]
        self.me.update(username=cut(text(m.get("username")), 60), following=names("following"),
                       followers=names("followers"), count=max(0, int(m.get("count") or 0)),
                       more=bool(m.get("more")), at=int(time.time()))
        self.log(f"signed in as {self.me['username']}, {self.me['count']:,}{'+' if self.me['more'] else ''} followers")

    def on_list(self, m: dict) -> None:
        f = next((x for x in self.follows if self.fkey(x) == str(m.get("user", "")).lower()), None)
        if not f:
            return
        st = self.state.setdefault(self.fkey(f), {})
        if m.get("missing"):
            if not st.get("missing"):
                self.log(f"no AI Dungeon user called {f['id']}")
            st["missing"] = True
            return
        st.pop("missing", None)
        items = [i for i in m.get("items") or [] if isinstance(i, dict) and ID_OK.match(str(i.get("shortId", "")))]
        st["latest"] = [{"id": i["shortId"], "title": cut(text(i.get("title")), 150), "image": text(i.get("image")),
                         "about": cut(text(i.get("description")), 260), "rating": text(i.get("contentRating")),
                         "at": ts(i.get("createdAt"))} for i in items[:4]]
        st["checked"] = int(time.time())
        ids = [i["shortId"] for i in items]
        seen = st.get("seen")
        if seen is None:        # first look: note what's on the shelf, announce nothing
            st["seen"] = ids
            self.log(f"{f['name']}: {len(ids)} scenario(s) already out, watching for the next")
            return
        known = set(seen)
        new = [i for i in items if i["shortId"] not in known]
        if len(items) >= LIST_SIZE and known & set(ids):
            # A full page: when the creator deletes one, an old scenario slides in at the bottom.
            # Unknown ones below the last known one are that, not news.
            last = max(n for n, x in enumerate(ids) if x in known)
            new = [i for i in new if ids.index(i["shortId"]) < last]
        waiting = {w["id"] for w in self.want}
        for i in reversed(new):   # oldest first, so Discord shows them in order
            if i["shortId"] not in waiting:
                self.want.append({"id": i["shortId"], "tries": 0, "listing": {
                    k: i.get(k) for k in ("title", "description", "image", "contentRating", "tags", "user")}})
                self.log(f"new scenario: {f['name']}: {text(i.get('title'))}")
        st["seen"] = (ids + [x for x in seen if x not in set(ids)])[:3000]

    def on_scenario(self, m: dict) -> Alert | None:
        w = next((x for x in self.want if x["id"] == m.get("id")), None)
        if not w:
            return None
        sc, listing = m.get("data"), w.get("listing") or {}
        if not isinstance(sc, dict) or not sc:
            w["tries"] += 1
            self.log(f"couldn't read scenario {w['id']} ({cut(text(m.get('error')) or 'no answer', 160)}), try {w['tries']} of {MAX_TRIES}")
            if w["tries"] < MAX_TRIES:
                return None
            self.want.remove(w)
            if w.get("asked"):
                return None
            return self.card(w["id"], {}, listing, note="Its contents couldn't be read, so there's no file for this one.")
        self.want.remove(w)
        sc = {**sc, "shortId": w["id"]}
        who = text((sc.get("user") or {}).get("username")) or text((listing.get("user") or {}).get("username")) or "unknown"
        title = text(sc.get("title")) or text(listing.get("title")) or "Untitled"
        folder = LIBRARY / safe_name(who, "unknown")
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{safe_name(title, 'scenario')} ({w['id']}).md"
        path.write_text(write_up(sc, listing), encoding="utf-8")
        self.unsent.append({"file": path.relative_to(LIBRARY).as_posix(), "title": title, "who": who,
                            "image": text(sc.get("image")) or text(listing.get("image")), "at": int(time.time())})
        return self.card(w["id"], sc, listing)

    def card(self, sid: str, sc: dict, listing: dict, note: str = "") -> Alert:
        st = sc.get("state") if isinstance(sc.get("state"), dict) else {}
        pick = lambda k: text(sc.get(k)) or text(listing.get(k))
        who = text((sc.get("user") or {}).get("username")) or text((listing.get("user") or {}).get("username")) or "AI Dungeon"
        title, img = pick("title") or "Untitled", pick("image")
        img = img if img.startswith("https://") else ""
        has = lambda v: "yes" if v else "empty"
        embed = {"author": {"name": who[:200]}, "title": title[:250], "url": scenario_url(sid), "color": 0xE0559B,
                 "description": "\n\n".join(x for x in (cut(pick("description"), 900), note) if x)}
        if img:
            embed["image"] = {"url": img}
        if sc:
            embed["fields"] = [
                {"name": "Rating", "value": text(listing.get("contentRating")) or "not given", "inline": True},
                {"name": "Story Cards", "value": str(len(st.get("storyCards") or [])), "inline": True},
                {"name": "Plot Essentials", "value": has(text(st.get("plotEssentials"))), "inline": True},
                {"name": "Author's Note", "value": has(text(st.get("authorsNote"))), "inline": True},
                {"name": "AI Instructions", "value": has(instructions(st.get("instructions"))), "inline": True}]
        return Alert(self.id, embed, title=f"{who}: {title}"[:200], body=cut(pick("description"), 180) or "New AI Dungeon scenario",
                     image=img, url=scenario_url(sid))

    # ------------------------------------------------------------ files to Discord
    def send_waiting(self) -> None:
        """Post every saved file Discord hasn't got yet. One that fails stays on the list for the next check."""
        with self.busy:
            hook = self.core.hook_for(self.id)
            for u in list(self.unsent):
                path = LIBRARY / u["file"]
                if not path.exists() or time.time() - u["at"] > KEEP_TRYING:
                    self.unsent.remove(u)
                    self.log(f"gave up sending {u['title']} (the copy {'is in pulse/' + u['file'] if path.exists() else 'was deleted'})")
                    continue
                if not hook:
                    return self.warn("no webhook set, so files are only saved in the pulse folder")
                ascii_name = re.sub(r"[^A-Za-z0-9 ._()-]", "", path.stem).strip(" .") or "scenario"
                files = [(ascii_name + ".md", path.read_bytes(), "text/markdown; charset=utf-8")]
                pic = self.thumbnail(u["image"]) if self.cfg["send_image"] else None
                try:
                    post_file(hook, f"**{cut(u['title'], 200)}** by {u['who']}", files + ([pic] if pic else []))
                except urllib.error.HTTPError as e:
                    if e.code in (400, 413):
                        self.unsent.remove(u)
                        self.warn(f"Discord refused the file for {u['title']} ({e.code}); the copy is in pulse/{u['file']}")
                        continue
                    return self.warn(f"file for {u['title']} not sent yet (Discord said {e.code}), trying again next check")
                except Exception as e:
                    return self.warn(f"file for {u['title']} not sent yet ({e.__class__.__name__}), trying again next check")
                self.unsent.remove(u)
                self.log(f"sent the file for {u['title']}")

    def thumbnail(self, url: str) -> tuple[str, bytes, str] | None:
        """The picture itself, when it's on AI Dungeon's own image host. Elsewhere the card still shows it."""
        try:
            if not url.startswith("https://images.aidungeon.com/"):
                return None
            data = http_get_bytes(url)
        except Exception as e:
            self.log(f"thumbnail didn't download ({e}); the card links it instead")
            return None
        for head, end, kind in ((b"\x89PNG", "png", "image/png"), (b"\xff\xd8", "jpg", "image/jpeg"),
                                (b"RIFF", "webp", "image/webp"), (b"GIF8", "gif", "image/gif")):
            if data.startswith(head) and len(data) < 7_000_000:
                return f"thumbnail.{end}", data, kind
        return None

    # ------------------------------------------------------------ its tab
    def cfg_public(self) -> dict:
        return {k: v for k, v in super().cfg_public().items() if k != "pair_code"}  # shown in the setup steps only

    def ui(self) -> dict:
        items, follows, me = [], [], self.me
        for f in self.follows:
            key = self.fkey(f)
            st = self.state.get(key) or {}
            latest = st.get("latest") or []
            follows.append({"key": key, "name": f["name"], "image": (latest[0]["image"] if latest else ""),
                            "url": f"{SITE}/profile/{f['id']}",
                            "sub": "no user with that name" if st.get("missing") else
                            f"{len(st.get('seen') or [])} scenarios seen" if st.get("checked") else "waiting for the first look"})
            items += [{"key": f"{key}:{x['id']}", "follow": key, "title": x["title"] or "Untitled", "url": scenario_url(x["id"]),
                       "image": x["image"], "who": f["name"], "label": "AI Dungeon", "line": x["rating"],
                       "about": x["about"], "at": x["at"]} for x in latest]
        items.sort(key=lambda i: -(i.get("at") or 0))
        here, known = self.here(), bool(me.get("username"))
        if not known:
            items.insert(0, {"key": "setup", "title": "Get the helper script", "url": "/api/tools/pulse/helper.user.js",
                             "image": "", "label": "Set up once", "line": "Then paste the code from the note below"})
            note = ("Setup: 1) install Tampermonkey in your browser. 2) Open “Get the helper script” above and press Install. "
                    "3) Open play.aidungeon.com signed in; it asks for this code once: " + self.courier_code)
        else:
            n = f"{me.get('count', 0):,}{'+' if me.get('more') else ''}"
            note = f"Signed in as {me['username']} · {n} followers · " + (
                "helper connected" if here else "helper is away: keep an AI Dungeon tab open") + \
                (f" · {len(self.unsent)} file(s) waiting for Discord" if self.unsent else "") + \
                f" · code for another browser: {self.courier_code}"
        tips = [n for n, _ in self.suggestions()][:12]
        return {
            "board": {
                "spot_title": "Latest scenarios", "items": items[:40], "tiles": "wide", "note": note,
                "empty": "Pick a creator below. The first look is quiet; after that every new scenario is copied and sent.",
                "find": {"title": "Watch a creator", "placeholder": "AI Dungeon username or profile link", "button": "Watch"},
                "follow_title": "Watching", "follows": follows,
                "forms": [
                    {"id": "watch_many", "title": "Suggested creators", "button": "Watch them",
                     "fields": [{"key": "names", "label": "Names with commas, or the word: following"}],
                     "hint": ("Suggestions: " + ", ".join(tips) + ". " if tips else "Suggestions show up once the helper connects. ") +
                             "Type “following” to add everyone you follow."},
                    {"id": "copy_one", "title": "Copy one now", "button": "Copy it",
                     "fields": [{"key": "link", "label": "Scenario link"}],
                     "hint": "Fetches one scenario that's already out. Also a quick way to test that everything works."}],
                "options": [{"key": "mature", "label": "Include Mature", "type": "bool"},
                            {"key": "unrated", "label": "Include Unrated", "type": "bool"},
                            {"key": "send_image", "label": "Attach the thumbnail too", "type": "bool"},
                            {"key": "interval_minutes", "label": "Check every (min)", "type": "number", "min": 5}],
                "stats": [[me.get("count", 0), "your followers"], [len(self.follows), "creators watched"]],
            },
            "home": {"stat": me.get("count", 0) if known else len(self.follows),
                     "label": "AI Dungeon followers" if known else "creators watched"},
        }


# The helper, handed out at /api/tools/pulse/helper.user.js. It holds no secret: it asks for the code once.
HELPER = r"""// ==UserScript==
// @name         Tripwire Pulse helper
// @namespace    tripwire
// @version      1.0
// @description  Lets Tripwire's Pulse see new AI Dungeon scenarios through your own signed-in tab. Read-only.
// @match        https://play.aidungeon.com/*
// @grant        GM_xmlhttpRequest
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_registerMenuCommand
// @connect      127.0.0.1
// @connect      localhost
// @noframes
// @run-at       document-idle
// ==/UserScript==
(() => {
  'use strict';
  const API = 'https://api.aidungeon.com/graphql';
  const PAUSE = 1500;                         // between questions: a person browsing, not a flood
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  let home = GM_getValue('home', 'http://127.0.0.1:8787'), code = GM_getValue('code', '');

  function setup() {
    const h = prompt('Where does Tripwire run?', home); if (h === null) return;
    const c = prompt('Paste the code from Tripwire’s Pulse tab', code); if (c === null) return;
    home = h.trim().replace(/\/+$/, ''); code = c.trim();
    GM_setValue('home', home); GM_setValue('code', code);
  }
  GM_registerMenuCommand('Connect to Tripwire', setup);

  // ---- to Tripwire
  const tell = msg => new Promise((ok, no) => GM_xmlhttpRequest({
    method: 'POST', url: home + '/api/tools/pulse/courier', data: JSON.stringify(msg), timeout: 60000,
    headers: { 'Content-Type': 'application/json', 'X-Tripwire-Courier': code },
    onload: r => { if (r.status !== 200) return no(new Error('Tripwire said ' + r.status)); try { ok(JSON.parse(r.responseText)); } catch (e) { no(e); } },
    onerror: () => no(new Error('Tripwire isn’t running')), ontimeout: () => no(new Error('Tripwire is slow')) }));

  // ---- to AI Dungeon, as you: the page's own sign-in, which never leaves this browser
  const session = () => new Promise(ok => {
    let req; try { req = indexedDB.open('firebaseLocalStorageDb'); } catch { return ok(null); }
    req.onerror = () => ok(null);
    req.onupgradeneeded = () => req.transaction.abort();      // not there yet: don't create it
    req.onsuccess = () => {
      const db = req.result, end = v => { db.close(); ok(v); };
      if (!db.objectStoreNames.contains('firebaseLocalStorage')) return end(null);
      const all = db.transaction('firebaseLocalStorage').objectStore('firebaseLocalStorage').getAll();
      all.onerror = () => end(null);
      all.onsuccess = () => {
        const t = (all.result || []).map(x => x?.value?.stsTokenManager).find(x => x?.accessToken);
        end(t ? { token: t.accessToken, until: +t.expirationTime || 0 } : null);
      };
    };
  });

  async function ask(name, query, variables) {
    const s = await session();
    if (!s) throw Object.assign(new Error('you’re not signed in to AI Dungeon in this browser'), { stop: true });
    if (s.until && s.until < Date.now() + 5000) throw Object.assign(new Error('the AI Dungeon sign-in went stale; reload its tab'), { stop: true, stale: true });
    const r = await fetch(API, { method: 'POST', headers: { 'Content-Type': 'application/json', 'x-gql-operation-name': name, Authorization: 'firebase ' + s.token },
      body: JSON.stringify({ operationName: name, query, variables }) });
    if (r.status === 429 || r.status === 401 || r.status === 403) throw Object.assign(new Error('AI Dungeon said ' + r.status), { stop: true });
    const j = await r.json().catch(() => ({}));
    if (j.errors?.length) throw new Error(j.errors.map(e => e.message).join('; ').slice(0, 300));
    if (!r.ok) throw new Error('AI Dungeon said ' + r.status);
    return j.data || {};
  }

  // ---- the only five questions it knows (all reading)
  const Q_ME = `query UserContextGetUser { user { id username followingUsernames } }`;
  const Q_FOLLOWERS = `query PulseFollowers($offset: Int) { user { id followers(limit: 100, offset: $offset) { id title } } }`;
  const Q_LIST = `query SearchMyContent($input: SearchInput!) { search(input: $input) { items {
    shortId title description image createdAt deletedAt contentRating tags user { username } } } }`;
  const Q_ONE = `query GetScenarioDetails($shortId: String, $viewPublished: Boolean) { scenario(shortId: $shortId, viewPublished: $viewPublished) {
    shortId title description advancedDescription image tags user { username }
    state(viewPublished: $viewPublished) { prompt plotEssentials authorsNote instructions storySummary
      storyCards { title type keys value description } } } }`;
  const Q_USER = `query GetPublicUser($username: String) { user(username: $username) { id username } }`;

  async function whoAmI() {
    const u = (await ask('UserContextGetUser', Q_ME, {})).user;
    if (!u) throw Object.assign(new Error('you’re not signed in to AI Dungeon in this browser'), { stop: true });
    const followers = new Map(); let more = false;
    for (let page = 0; ; page++) {            // there's no total to ask for, so count the pages (up to 3,000 people)
      if (page === 30) { more = true; break; }
      await sleep(PAUSE);
      const got = (await ask('PulseFollowers', Q_FOLLOWERS, { offset: page * 100 })).user?.followers || [], had = followers.size;
      got.forEach(f => followers.set(f.id, f.title));
      if (got.length < 100 || followers.size === had) break;
    }
    await tell({ do: 'me', username: u.username, following: u.followingUsernames || [], followers: [...followers.values()], count: followers.size, more });
  }

  async function round(job) {
    if (job.me) { try { await whoAmI(); } catch (e) { if (e.stop) throw e; await tell({ do: 'trouble', why: 'couldn’t read your followers: ' + e.message }); } }
    let want = job.want || [], bad = '';
    for (const user of job.creators || []) {
      await sleep(PAUSE);
      try {
        const d = await ask('SearchMyContent', Q_LIST, { input: { username: user, profileSurface: true, published: true, contentType: 'scenario',
          sortOrder: 'newest', limit: job.size, offset: 0, contentRatingFilters: job.ratings } });
        if (!d.search) throw new Error('no list came back');
        const items = (d.search.items || []).filter(i => i?.shortId && !i.deletedAt);
        let missing = false;
        if (!items.length) {                    // nothing published, or nobody by that name?
          await sleep(PAUSE);
          try { missing = !(await ask('GetPublicUser', Q_USER, { username: user })).user; } catch (e) { if (e.stop) throw e; missing = /not found/i.test(e.message); }
        }
        want = (await tell({ do: 'list', user, items, missing })).want || want;
      } catch (e) { if (e.stop) throw e; bad = user + ': ' + e.message; }
    }
    for (const id of want) {
      await sleep(PAUSE);
      let data = null, error = '';
      try { data = (await ask('GetScenarioDetails', Q_ONE, { shortId: id, viewPublished: true })).scenario; } catch (e) { if (e.stop) throw e; error = e.message; }
      await tell({ do: 'scenario', id, data, error });
    }
    if (bad) await tell({ do: 'trouble', why: bad }); else await tell({ do: 'done' });
  }

  // A stale sign-in is renewed by the page itself when it loads. Only ever reload a tab you aren't looking at or typing in.
  function freshen() {
    const last = +sessionStorage.getItem('pulse-reload') || 0;
    const typing = [...document.querySelectorAll('textarea,input[type=text],[contenteditable=true]')].some(x => (x.value ?? x.textContent ?? '').trim());
    if (document.hidden && !typing && Date.now() - last > 30 * 60e3) { sessionStorage.setItem('pulse-reload', Date.now()); location.reload(); }
  }

  (async () => {
    if (!code && !GM_getValue('asked', false)) { GM_setValue('asked', true); setup(); }
    for (;;) {
      if (code) try {
        const job = await tell({ do: 'hello' });
        if (!job.rest) try { await round(job); } catch (e) { await tell({ do: 'trouble', why: e.message }); if (e.stale) freshen(); }
      } catch (e) { console.info('[Pulse]', e.message); }
      await sleep(60e3);
    }
  })();
})();
"""
