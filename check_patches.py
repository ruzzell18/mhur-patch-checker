"""
MHUR balance patch checker.

Checks https://ultrarumble.com/patches for new data updates and posts each new
one to a Discord channel through a webhook.

- The webhook URL comes from the DISCORD_WEBHOOK_URL secret (never stored in code).
- Patches already seen are remembered in seen_patches.txt.
- On the very first run it only records the patches that already exist and
  posts nothing, so the channel isn't flooded with old updates.
- Updates marked "No changes" are skipped unless POST_NO_CHANGE_UPDATES is "true".
- Posts never ping anyone (@everyone, @here and role mentions are blocked).
"""

import html
import json
import os
import re
import sys
import urllib.request

SITE = "https://ultrarumble.com"
PATCHES_URL = SITE + "/patches"
SEEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seen_patches.txt")
USER_AGENT = "FLASH-Discord-Patch-Checker/1.0 (+https://github.com)"

CARD_RE = re.compile(r'<a class="pn-card" href="(/patch/(\d+))">(.*?)</a>', re.S)
TITLE_RE = re.compile(r"<b>(.*?)</b>", re.S)
DATE_RE = re.compile(r'<time datetime="([^"]+)"[^>]*>(.*?)</time>', re.S)
TAG_RE = re.compile(r'<i class="pn-tag pn-tag-([a-z0-9_-]+)">(.*?)</i>', re.S)
IMG_ALT_RE = re.compile(r'<img[^>]*alt="([^"]*)"[^>]*>')
NAMES_RE = re.compile(r'<span class="pn-card-names">(.*?)(?:<span hidden>|</span>)', re.S)
TAG_STRIP_RE = re.compile(r"<[^>]+>")


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def clean(text):
    return html.unescape(TAG_STRIP_RE.sub("", text)).strip()


def parse_patches(page):
    patches = []
    for path, pid, body in CARD_RE.findall(page):
        title_m = TITLE_RE.search(body)
        date_m = DATE_RE.search(body)
        tags = []
        no_changes = False
        for kind, inner in TAG_RE.findall(body):
            alt_m = IMG_ALT_RE.search(inner)
            label = alt_m.group(1) if alt_m else ""
            value = clean(inner)
            if kind == "none":
                no_changes = True
            tags.append({"kind": kind, "label": label, "value": value})
        names_m = NAMES_RE.search(body)
        patches.append({
            "id": pid,
            "url": SITE + path,
            "title": clean(title_m.group(1)) if title_m else "New data update",
            "iso": date_m.group(1) if date_m else None,
            "date": clean(date_m.group(2)) if date_m else "",
            "tags": tags,
            "no_changes": no_changes,
            "names": clean(names_m.group(1)) if names_m else "",
        })
    return patches


def load_seen():
    if not os.path.exists(SEEN_FILE):
        return None
    with open(SEEN_FILE, encoding="utf-8") as f:
        return {line.strip() for line in f if line.strip()}


def save_seen(ids):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        for pid in sorted(ids, key=int, reverse=True):
            f.write(pid + "\n")


def build_embed(p):
    lines = []
    for t in p["tags"]:
        if t["kind"] == "buff":
            lines.append(f"🟢 **{t['value']}** buffs")
        elif t["kind"] == "nerf":
            lines.append(f"🔴 **{t['value']}** nerfs")
        elif t["kind"] == "none":
            lines.append("No balance changes")
        else:
            text = " ".join(x for x in (t["label"], t["value"]) if x) or t["kind"]
            lines.append(f"✨ {text}")
    if p["names"]:
        names = p["names"]
        if len(names) > 900:
            names = names[:900].rsplit("·", 1)[0].strip() + " …"
        lines.append(f"\n**Characters changed:** {names}")
    lines.append(f"\n[Read the full patch notes]({p['url']})")

    embed = {
        "title": f"⚡ {p['title']}",
        "url": p["url"],
        "description": "\n".join(lines),
        "color": 0xF2B21B,
        "footer": {"text": "ultrarumble.com patch notes" + (f" • {p['date']}" if p["date"] else "")},
    }
    if p["iso"]:
        embed["timestamp"] = p["iso"]
    return embed


def post(webhook, p):
    payload = {
        "username": "MHUR Balance Changes",
        "embeds": [build_embed(p)],
        "allowed_mentions": {"parse": []},
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        webhook,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        if resp.status >= 300:
            raise RuntimeError(f"Discord returned HTTP {resp.status}")


def main():
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    post_empty = os.environ.get("POST_NO_CHANGE_UPDATES", "false").lower() == "true"

    patches = parse_patches(fetch(PATCHES_URL))
    if not patches:
        print("No patches found on the page; the site layout may have changed.")
        sys.exit(1)

    seen = load_seen()
    current_ids = {p["id"] for p in patches}

    if seen is None:
        save_seen(current_ids)
        print(f"First run: recorded {len(current_ids)} existing patches, posted nothing.")
        return

    new = [p for p in patches if p["id"] not in seen]
    new.sort(key=lambda p: int(p["id"]))  # oldest first

    if not new:
        print("No new patches.")
        return

    if not webhook:
        print("DISCORD_WEBHOOK_URL is not set; cannot post.")
        sys.exit(1)

    for p in new:
        if p["no_changes"] and not post_empty:
            print(f"Skipping (no changes): {p['title']}")
        else:
            post(webhook, p)
            print(f"Posted: {p['title']}")
        seen.add(p["id"])
        save_seen(seen)


if __name__ == "__main__":
    main()
