# tripwire-plugins

The plugin catalog for **Tripwire V4**. Tripwire's **Market** tab reads [`index.json`](index.json) from this repo and offers every plugin in it.

Some bullshit is happening here
```python
MANIFEST = {
    "id": "github_releases",          # unique, lowercase, same as the file name and the Tool's id
    "name": "GitHub Releases",        # the plain job, shown small
    "devil": "Fox Devil",             # the big name on its tab
    "version": "1.0",                 # raise it for every change, or nobody sees an Update
    "author": "Cranberrycircuit",
    "description": "One line about what it pings.",
    "tripwire": "4",                  # the oldest Tripwire it works with
    "sites": ["api.github.com"],      # every website it talks to
    "color": "#f28c28",               # optional
    "changes": "What's new in this version.",   # optional, shown on Update
}
```

