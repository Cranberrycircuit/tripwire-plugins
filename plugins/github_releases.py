"""Fox Devil: new releases of the GitHub projects you follow.

A Tripwire V4 plugin. Install it from the Market tab; a "Fox" tab appears with no restart.
Follow a project as owner/name (python/cpython) or paste its github.com link.
"""

from core import Alert, http_get_json
from tools.common import FollowTool

MANIFEST = {
    "id": "github_releases",
    "name": "GitHub Releases",
    "devil": "Fox Devil",
    "version": "1.0",
    "author": "Cranberrycircuit",
    "description": "Pings when a GitHub project you follow publishes a new release.",
    "tripwire": "4",
    "sites": ["api.github.com"],
    "color": "#f28c28",
    "changes": "First release.",
}


class GitHubReleases(FollowTool):
    id = "github_releases"            # unique, lowercase; also its section name in config.toml
    name = "GitHub Releases"          # the plain job, shown small
    devil = "Fox Devil"               # the big name on its tab
    color = "#f28c28"
    blurb = "New releases of the GitHub projects you follow."
    icon = '<circle cx="12" cy="12" r="8.5"/><path d="M9 17v-3.5c0-1 .4-1.6 1-2-2.5-.3-4-1.3-4-4a3 3 0 0 1 .8-2.1 2.8 2.8 0 0 1 .1-2s.8-.3 2.6 1a9 9 0 0 1 5 0c1.8-1.3 2.6-1 2.6-1a2.8 2.8 0 0 1 .1 2A3 3 0 0 1 18 7.5c0 2.7-1.5 3.7-4 4 .6.4 1 1 1 2V17"/>'
    defaults = {"interval_minutes": 360, "follows": []}

    def search(self, q):
        q = q.strip().removeprefix("https://github.com/").strip("/")
        if q.count("/") != 1:
            return []
        try:
            r = http_get_json(f"https://api.github.com/repos/{q}")
        except Exception:
            return []
        return [{"id": r["full_name"], "name": r["full_name"], "image": r["owner"]["avatar_url"], "extra": r.get("description") or ""}]

    def check(self):
        alerts = []
        for f in self.follows:
            try:
                rels = http_get_json(f"https://api.github.com/repos/{f['id']}/releases", {"per_page": 5})
            except Exception as e:
                self.warn(f"{f['name']}: {e}")   # shows on the tool's health light
                continue
            self.items[f["id"]] = [{"key": f"{f['id']}:{r['id']}", "follow": f["id"], "title": r["name"] or r["tag_name"],
                                    "url": r["html_url"], "image": f["image"], "label": f["name"], "line": r["tag_name"],
                                    "at": None} for r in rels]
            new = self.fresh(f["id"], [str(x["id"]) for x in rels])   # silent the first time
            for r in rels:
                if str(r["id"]) in new:
                    alerts.append(Alert(self.id, {"title": f"{f['name']} {r['tag_name']}", "url": r["html_url"]},
                                        title=f"{f['name']} {r['tag_name']}", body=r["name"] or "New release", url=r["html_url"]))
        return alerts

    def ui(self):
        items = [i for f in self.follows for i in self.items.get(f["id"], [])]
        return {"board": {"spot_title": "Latest releases", "items": items, "tiles": "text",
                          "empty": "Follow a project below (owner/name).",
                          "find": {"placeholder": "owner/name, e.g. python/cpython", "button": "Follow"},
                          "follows": [{"key": f["id"], "name": f["name"], "image": f["image"], "sub": ""} for f in self.follows],
                          "options": [{"key": "interval_minutes", "label": "Check every (min)", "type": "number", "min": 30}]},
                "home": {"stat": len(self.follows), "label": "projects followed"}}
