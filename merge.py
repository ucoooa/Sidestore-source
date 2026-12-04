#!/usr/bin/env python3
"""Merge two AltStore source JSONs into one deduplicated source.

Sources:
  1. https://raw.githubusercontent.com/ucuw/rules/refs/heads/main/apps.json
  2. https://raw.githubusercontent.com/bebound/AltGallery/refs/heads/master/all-apps-proxy.json

Dedupe key: bundleIdentifier. When an app appears in both sources, merge
their `versions` lists (dedupe by version+date, newest first) and fill the
top-level version fields from the newest version entry.
"""
import json
import urllib.request

SOURCES = [
    "https://raw.githubusercontent.com/ucuw/rules/refs/heads/main/apps.json",
    "https://raw.githubusercontent.com/bebound/AltGallery/refs/heads/master/all-apps-proxy.json",
]

OUT_PATH = "apps.json"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "ucoooa-altstore-merge/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def newest_first(versions):
    seen = {}
    for v in versions or []:
        seen[(v.get("version"), v.get("date"))] = v
    return sorted(seen.values(), key=lambda v: v.get("date") or "", reverse=True)


def normalize(app):
    """Fill top-level version fields from versions[0] when missing."""
    versions = newest_first(app.get("versions"))
    app["versions"] = versions
    if versions:
        latest = versions[0]
        app.setdefault("version", latest.get("version"))
        app.setdefault("versionDate", latest.get("date"))
        app.setdefault("versionDescription", latest.get("localizedDescription"))
        app.setdefault("downloadURL", latest.get("downloadURL"))
        app.setdefault("size", latest.get("size"))
        app.setdefault("minOSVersion", latest.get("minOSVersion"))
    return app


def merge(sources):
    merged = {}
    order = []
    news = []
    for src in sources:
        for app in src.get("apps", []):
            bid = app.get("bundleIdentifier")
            if not bid:
                continue
            app = normalize(json.loads(json.dumps(app)))  # deep copy
            if bid in merged:
                existing = merged[bid]
                existing["versions"] = newest_first(
                    existing.get("versions", []) + app.get("versions", [])
                )
                normalize(existing)
            else:
                merged[bid] = app
                order.append(bid)
        news.extend(src.get("news") or [])
    apps = [merged[bid] for bid in order]
    return {
        "name": "Merged Source",
        "identifier": "com.ucoooa.merged.source",
        "subtitle": "ucuw/rules + AltGallery 去重合并",
        "description": "由 ucuw/rules 的 apps.json 与 AltGallery 的 all-apps-proxy.json 去重合并而成，按 bundleIdentifier 去重，同一应用保留最新版本。每天自动更新。",
        "website": "https://github.com/ucoooa/altstore-sources",
        "apps": apps,
        "news": news,
    }


def main():
    sources = [fetch(url) for url in SOURCES]
    data = merge(sources)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    counts = [len(s.get("apps", [])) for s in sources]
    print(f"sources: {counts} -> merged: {len(data['apps'])} apps, {len(data['news'])} news")


if __name__ == "__main__":
    main()
