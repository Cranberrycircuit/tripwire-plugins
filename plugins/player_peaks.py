"""Ghost Devil: Steam player peaks.

A Tripwire V4 plugin. Follow a Steam game and the Ghost Devil counts how many people are playing it
right now. It pings when the game beats its own record (the highest count it has seen since you
followed), by a margin you choose, so a slow climb doesn't ping every hour. Handy for spotting a big
update, a free weekend or a comeback.
"""

import time

from core import Alert, http_get_json
from tools.common import FollowTool

MANIFEST = {
    "id": "player_peaks",
    "name": "Player Peaks",
    "devil": "Ghost Devil",
    "version": "1.0",
    "author": "Cranberrycircuit",
    "description": "Pings when a Steam game you follow hits a new player-count record.",
    "tripwire": "4",
    "sites": ["api.steampowered.com", "store.steampowered.com"],
    "color": "#7fb7be",
    "changes": "First release.",
}

ART = "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{}/header.jpg"


def n(x: int) -> str:
    return f"{x:,}"


class PlayerPeaks(FollowTool):
    id = "player_peaks"
    name = "Player Peaks"
    devil = "Ghost Devil"
    color = "#7fb7be"
    blurb = "A new player-count record for a Steam game you follow."
    icon = '<path d="M6 20V11a6 6 0 0 1 12 0v9l-2-1.5-2 1.5-2-1.5-2 1.5-2-1.5z"/><circle cx="10" cy="11" r="1"/><circle cx="14" cy="11" r="1"/>'
    defaults = {"interval_minutes": 60, "follows": [], "margin_percent": 10, "min_players": 500}

    def search(self, q):
        q = q.strip()
        if q.isdigit():
            return [{"id": q, "name": f"App {q}", "image": ART.format(q), "extra": "by app ID"}]
        d = http_get_json("https://store.steampowered.com/api/storesearch/", {"term": q, "cc": "us", "l": "english"})
        return [{"id": str(i["id"]), "name": i["name"], "image": i.get("tiny_image", ""), "extra": ""}
                for i in (d.get("items") or [])[:8]]

    def subjects(self):  # joins the game's V3 timeline
        return [{"key": f"steam:{f['id']}", "name": f["name"], "kind": "game", "image": ART.format(f["id"])}
                for f in self.follows if str(f["id"]).isdigit()]

    def check(self):
        alerts = []
        margin = max(0, float(self.cfg["margin_percent"])) / 100
        floor = max(0, int(self.cfg["min_players"]))
        for f in self.follows:
            gid = str(f["id"])
            try:
                d = http_get_json("https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/",
                                  {"appid": gid})
                now = int(d["response"]["player_count"])
            except Exception as e:
                self.warn(f"{f['name']}: player count didn't load ({e})")
                continue
            st = self.state.setdefault(gid, {})
            peak = st.get("peak")
            if peak is None:  # first look: note the room, don't announce it
                st.update(peak=now, peak_at=int(time.time()))
            elif now > peak * (1 + margin) and now >= floor:
                was = peak
                st.update(peak=now, peak_at=int(time.time()))
                url = f"https://store.steampowered.com/app/{gid}/"
                alerts.append(Alert(self.id, {"title": f"New player record: {f['name']}", "url": url,
                                                "description": f"**{n(now)}** playing right now. The record was {n(was)}.",
                                                "image": {"url": ART.format(gid)}},
                                    title=f"New record: {f['name']}",
                                    body=f"{n(now)} playing right now (record was {n(was)})",
                                    url=url, image=ART.format(gid), subject=f"steam:{gid}", event="peak",
                                    note=f"Player record: {n(now)}"))
            elif now > peak:
                st.update(peak=now, peak_at=int(time.time()))  # a small new high: remembered quietly
            st["now"], st["now_at"] = now, int(time.time())
            self.pause()
        return alerts

    def ui(self):
        items = []  # drawn from what's remembered, so a restart or a reinstall shows the last counts at once
        for f in self.follows:
            gid, st = str(f["id"]), self.state.get(str(f["id"])) or {}
            if st.get("now") is not None:
                items.append({"key": gid, "follow": gid, "title": f["name"], "url": f"https://store.steampowered.com/app/{gid}/",
                              "image": ART.format(gid), "big": n(st["now"]), "small": "playing now",
                              "line": f"Record since you followed: {n(st['peak'])}", "at": st.get("peak_at")})
        return {"board": {"spot_title": "Playing right now", "items": items, "tiles": "wide",
                          "empty": "Follow a Steam game below (a name or its app ID).",
                          "find": {"placeholder": "Steam game name or app ID", "button": "Follow"},
                          "follows": [{"key": str(f["id"]), "name": f["name"], "image": f.get("image", ""),
                                       "sub": (f"record {n(self.state.get(str(f['id']), {}).get('peak', 0))}"
                                               if self.state.get(str(f["id"]), {}).get("peak") is not None else "")}
                                      for f in self.follows],
                          "options": [{"key": "margin_percent", "label": "Ping when the record is beaten by (%)", "type": "number", "min": 0},
                                      {"key": "min_players", "label": "Only for games with at least (players)", "type": "number", "min": 0},
                                      {"key": "interval_minutes", "label": "Check every (min)", "type": "number", "min": 15}]},
                "home": {"stat": len(self.follows), "label": "games counted"}}
