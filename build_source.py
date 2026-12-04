#!/usr/bin/env python3
"""Build the ucoooa AltStore source by pulling each app's latest release
directly from its GitHub repo. No upstream source JSON is used.

Seed = the existing apps.json in this repo: it supplies each app's metadata
(name, bundleIdentifier, developerName, subtitle, description, iconURL,
screenshots, category, minOSVersion) and the current download asset pattern.
For every app, owner/repo is taken from its current downloadURL
(github.com/<owner>/<repo>/releases/download/<tag>/<asset>).

Auth: GITHUB_TOKEN env var when present (GitHub Actions), otherwise the
stored Muse GitHub credential via the vault surrogate.
"""
import json
import os
import re
import sys
import urllib.request
import urllib.error

APPS_PATH = "apps.json"
VERSION_RE = re.compile(r"^v?(\d+(?:\.\d+){0,3})")


def gh_get(path):
    url = f"https://api.github.com{path}"
    req = urllib.request.Request(url, method="GET")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    else:
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import add_surrogate_to_request
        add_surrogate_to_request(req, "custom.github", allowed_hosts=["api.github.com"])
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:200]


def parse_version(s):
    """Returns (comparable tuple, version string as written) or (None, None)."""
    if not s:
        return None, None
    m = VERSION_RE.match(str(s).strip())
    if not m:
        return None, None
    parts = [int(x) for x in m.group(1).split(".")]
    return tuple(parts + [0] * (4 - len(parts))), m.group(1)


def strip_version(name):
    """Remove version-like tokens so asset filenames can be matched by shape."""
    n = re.sub(r"v?\d+(?:\.\d+)+", "V", name)
    n = re.sub(r"\d+", "N", n)
    return n.lower()


def pick_asset(assets, current_asset):
    """Pick the .ipa that follows the original choice.
    1. Same filename shape as the currently used asset (version stripped).
    2. If the old asset was the plain build and the new release splits it
       into per-store builds, take the AltStore one: this is an AltStore
       source, so it follows the original's distribution channel.
    3. Otherwise the most similar name, when it is clearly the best match.
    """
    import difflib
    ipas = [a for a in assets if a["name"].lower().endswith(".ipa")]
    if not ipas:
        return None, "release has no .ipa asset"
    if len(ipas) == 1:
        return ipas[0], None
    want = strip_version(current_asset or "")
    matches = [a for a in ipas if strip_version(a["name"]) == want]
    if matches:
        return matches[0], None
    altstore = [a for a in ipas if "altstore" in a["name"].lower()]
    if len(altstore) == 1:
        return altstore[0], None
    scored = sorted(
        ((difflib.SequenceMatcher(None, want, strip_version(a["name"])).ratio(), a)
         for a in ipas),
        key=lambda t: t[0], reverse=True)
    if scored[0][0] >= 0.75 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.1):
        return scored[0][1], None
    return None, f"{len(ipas)} .ipa assets, none matches current pattern '{current_asset}'"


def latest_download_url(app):
    vs = app.get("versions") or []
    return (vs[0].get("downloadURL") if vs else "") or ""


def repo_from_url(url):
    m = re.search(r"github\.com/([^/]+)/([^/]+)/releases/download/", url)
    return (m.group(1), m.group(2)) if m else (None, None)


def update_app(app):
    """Returns (changed, reason). Mutates app in place on change."""
    url = latest_download_url(app)
    owner, repo = repo_from_url(url)
    if not owner:
        return False, "no github repo in downloadURL"
    status, rel = gh_get(f"/repos/{owner}/{repo}/releases/latest")
    if status != 200:
        return False, f"github api {status}"
    tag_version, tag_str = parse_version(rel.get("tag_name"))
    if tag_version is None:
        return False, f"unparsable tag {rel.get('tag_name')!r}"
    current, _ = parse_version((app.get("versions") or [{}])[0].get("version"))
    if current is not None and tag_version <= current:
        return False, "already latest"
    current_asset = url.rsplit("/", 1)[-1] if "/" in url else ""
    asset, err = pick_asset(rel.get("assets") or [], current_asset)
    if asset is None:
        return False, err
    body = (rel.get("body") or "").strip()
    prev = (app.get("versions") or [{}])[0]
    new_url = re.sub(r"/releases/download/[^/]+/[^/]+$",
                     f"/releases/download/{rel['tag_name']}/{asset['name']}", url)
    entry = {
        "version": tag_str,
        "date": rel.get("published_at"),
        "localizedDescription": body[:4000] if body else prev.get("localizedDescription"),
        "downloadURL": new_url,
        "size": asset["size"],
        "minOSVersion": prev.get("minOSVersion"),
    }
    if prev.get("buildVersion"):
        entry["buildVersion"] = prev.get("buildVersion")
    app["versions"] = [entry] + (app.get("versions") or [])
    app["version"] = entry["version"]
    app["versionDate"] = entry["date"]
    app["versionDescription"] = entry["localizedDescription"]
    app["downloadURL"] = entry["downloadURL"]
    app["size"] = entry["size"]
    app["minOSVersion"] = entry["minOSVersion"]
    return True, f"{prev.get('version')} -> {entry['version']}"


def main():
    with open(APPS_PATH, encoding="utf-8") as f:
        data = json.load(f)
    data["name"] = "ucoooa IPA"
    data["identifier"] = "com.ucoooa.app.source"
    data["subtitle"] = "全部应用直接从 GitHub 拉取，自行维护"
    data["description"] = "ucoooa 自行维护的 AltStore 订阅源：每个应用直接从其 GitHub 仓库的最新 release 拉取，不再依赖其他订阅源。每天自动检查更新。"
    data["website"] = "https://github.com/ucoooa/altstore-sources"
    updated, unchanged, skipped = [], [], []
    for app in data["apps"]:
        try:
            changed, reason = update_app(app)
        except Exception as e:
            skipped.append((app.get("name"), f"error: {e}"))
            continue
        if changed:
            updated.append((app.get("name"), reason))
        elif reason == "already latest":
            unchanged.append(app.get("name"))
        else:
            skipped.append((app.get("name"), reason))
    with open(APPS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"updated: {len(updated)} | unchanged: {len(unchanged)} | skipped: {len(skipped)}")
    for n, r in updated:
        print(f"  UP {n}: {r}")
    for n, r in skipped:
        print(f"  SKIP {n}: {r}")


if __name__ == "__main__":
    main()
