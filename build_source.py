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

# Apps that track a nightly/prerelease build instead of the latest stable
# release. Maps bundleIdentifier -> (owner, repo, tag, asset filename).
# The version is read from the downloaded IPA itself, because the nightly
# tag ("nightly") carries no version number — and the IPA is exactly what
# SideStore verifies against, so the two can never drift apart.
NIGHTLY_APPS = {
    "com.kdt.livecontainer": ("LiveContainer", "LiveContainer", "nightly", "LiveContainer.ipa"),
}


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


def store_neutral(name):
    """Same as strip_version, but AltStore/SideStore/GitHub store markers
    are treated as the same slot, so a SideStore build matches the shape
    of an AltStore build of the same app."""
    return re.sub(r"altstore|sidestore|github", "store", strip_version(name))


def pick_asset(assets, current_asset):
    """Pick the .ipa that follows the original choice.
    1. Same filename shape as the currently used asset (version stripped,
       store markers treated as the same slot); when several shapes match,
       take the SideStore build: Tina uses SideStore.
    2. If the old asset was the plain build and the new release splits it
       into per-store builds, take the SideStore one.
    3. Otherwise the most similar name, when it is clearly the best match.
    """
    import difflib
    ipas = [a for a in assets if a["name"].lower().endswith(".ipa")]
    if not ipas:
        return None, "release has no .ipa asset"
    if len(ipas) == 1:
        return ipas[0], None
    want = store_neutral(current_asset or "")
    matches = [a for a in ipas if store_neutral(a["name"]) == want]
    if matches:
        side = [a for a in matches if "sidestore" in a["name"].lower()]
        return (side[0] if side else matches[0]), None
    side = [a for a in ipas if "sidestore" in a["name"].lower()]
    if len(side) == 1:
        return side[0], None
    scored = sorted(
        ((difflib.SequenceMatcher(None, want, store_neutral(a["name"])).ratio(), a)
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


def read_ipa_version(data):
    """Read CFBundleShortVersionString from IPA bytes. Returns version string or None."""
    import io
    import plistlib
    import zipfile
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [n for n in z.namelist() if n.endswith(".app/Info.plist")]
            if not names:
                return None
            info = plistlib.loads(z.read(names[0]))
            return info.get("CFBundleShortVersionString")
    except Exception:
        return None


def download(url):
    """Download bytes from a URL (no auth). Returns bytes or None."""
    req = urllib.request.Request(url, method="GET")
    req.add_header("User-Agent", "ucoooa-source-updater")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()
    except Exception:
        return None


def update_nightly_app(app, owner, repo, tag, asset_name):
    """Update an app that tracks a nightly release. Returns (changed, reason)."""
    status, rel = gh_get(f"/repos/{owner}/{repo}/releases/tags/{tag}")
    if status != 200:
        return False, f"github api {status}"
    url = latest_download_url(app)
    data = download(url)
    if data is None:
        return False, f"failed to download {url}"
    version = read_ipa_version(data)
    if not version:
        return False, "could not read version from downloaded IPA"
    new_version, _ = parse_version(version)
    if new_version is None:
        return False, f"unparsable IPA version {version!r}"
    current, _ = parse_version((app.get("versions") or [{}])[0].get("version"))
    if current is not None and new_version <= current:
        return False, "already latest"
    prev = (app.get("versions") or [{}])[0]
    body = (rel.get("body") or "").strip()
    entry = {
        "version": version,
        "date": rel.get("published_at"),
        "localizedDescription": body[:4000] if body else prev.get("localizedDescription"),
        "downloadURL": url,
        "size": len(data),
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
    return True, f"{prev.get('version')} -> {entry['version']} (nightly)"


def update_app(app):
    """Returns (changed, reason). Mutates app in place on change."""
    nightly = NIGHTLY_APPS.get(app.get("bundleIdentifier") or "")
    if nightly:
        return update_nightly_app(app, *nightly)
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
    # URL-decode: upstream URLs sometimes percent-encode '+' as %2B, so
    # compare against the real asset name to avoid switching to the same file.
    from urllib.parse import unquote
    current_asset = unquote(url.rsplit("/", 1)[-1]) if "/" in url else ""
    asset, err = pick_asset(rel.get("assets") or [], current_asset)
    if asset is None:
        return False, err
    if current is not None and tag_version <= current:
        # Same version, but the picked file may have changed (e.g. the
        # original used an AltStore build and this source now wants the
        # SideStore build): swap the file in place, no new version entry.
        if tag_version == current and asset["name"] != current_asset:
            prev = (app.get("versions") or [{}])[0]
            new_url = re.sub(r"/releases/download/[^/]+/[^/]+$",
                             f"/releases/download/{rel['tag_name']}/{asset['name']}", url)
            prev["downloadURL"] = new_url
            prev["size"] = asset["size"]
            app["downloadURL"] = new_url
            app["size"] = asset["size"]
            return True, f"same version {prev.get('version')}, file switched to {asset['name']}"
        return False, "already latest"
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
    data["description"] = "ucoooa 自行维护的 SideStore 订阅源（AltStore 格式）：每个应用直接从其 GitHub 仓库的最新 release 拉取，有多个商店分包时取 SideStore 版，不再依赖其他订阅源。每天自动检查更新。"
    data["website"] = "https://github.com/ucoooa/Sidestore-source"
    data["iconURL"] = "https://raw.githubusercontent.com/ucoooa/Sidestore-source/main/icon.jpg"
    order = ["name", "identifier", "subtitle", "description", "iconURL", "website", "apps", "news"]
    ordered = {k: data[k] for k in order if k in data}
    ordered.update({k: v for k, v in data.items() if k not in order})
    data = ordered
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
