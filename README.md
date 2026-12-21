# tripwire-plugins

The plugin catalog for **Tripwire V4**. Tripwire's **Market** tab reads [`index.json`](index.json) from this repo and offers every plugin in it.

Think of it as a shop's shelf list: `index.json` says what's on the shelf, what each item is, and its fingerprint. The plugins themselves sit in [`plugins/`](plugins).

## Plugins

| Devil | Job | Talks to |
|---|---|---|
| **Fox Devil** | GitHub Releases: pings when a project you follow publishes a release | `api.github.com` |
| **Ghost Devil** | Player Peaks: pings when a Steam game you follow hits a new player-count record | `api.steampowered.com`, `store.steampowered.com` |

## How a plugin is put together

A plugin is **one Python file** named after its id (`plugins/<id>.py`). At its top sits a `MANIFEST`:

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

Below it is a normal Tripwire tool class (see Tripwire's README, section *Plugins*, for every field a tab can draw).

**Why the manifest is plain values only.** Tripwire reads it *without running the file*, like reading a parcel's label without opening the parcel. That's how the Market can show you who made a plugin and which sites it will contact before you decide to install it.

**Why `sites` matters.** While a plugin runs, Tripwire's web helpers refuse any site that isn't on its list (a delivery driver with a list of addresses). It's a seatbelt, not a cage: Python code could open its own connection, so only install plugins from people you trust.

## Publishing a plugin (or a new version)

1. Put the file in `plugins/` (or update it) and **raise its `version`**.
2. Run `python build_index.py`. It reads every manifest and writes `index.json` with each file's SHA-256 fingerprint.
3. Commit the plugin and `index.json` **together**, and push.

`python build_index.py --check` tells you whether `index.json` is up to date.

Tripwire's Market tab can do steps 1 and 2 for you: **Package** on a plugin you made puts the file and an updated `index.json` in Tripwire's `publish/` folder, ready to upload here.

**The fingerprint is a wax seal.** Tripwire downloads the file, works out its fingerprint and compares it with `index.json`. If even one byte differs, the file is thrown away. Two things follow:

* Change a plugin without re-running `build_index.py`, and installs fail with *fingerprint mismatch*. That's the seal doing its job.
* GitHub's raw file links are cached for up to about 5 minutes. Right after a push, Tripwire may see the new `index.json` and the old file (or the other way round). Wait a few minutes and try again.

`.gitattributes` keeps line endings exactly as committed on every computer (Windows would otherwise swap them, and the fingerprint would change).

## Adding this catalog to Tripwire

It's there by default. To add another catalog, paste its repo link (`github.com/owner/repo`) or its `index.json` link in **Market → Catalogs**. Tripwire only ever offers plugins from catalogs you added.
