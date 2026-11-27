"""Render a Simkl stats signature banner (banner.png) for forum use.

Env vars:
  SIMKL_CLIENT_ID  - Simkl developer client_id (required unless MOCK=1)
  SIMKL_REFRESH_TOKEN - AUTH V2 refresh token (preferred; exchanged each run)
  SIMKL_TOKEN      - user access token (alternative; expires after 7 days)
  SIMKL_USER_ID    - numeric Simkl user id
  MOCK=1           - render with sample data, no network
"""
import io
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "banner.png"
HISTORY = ROOT / "history.json"
MAX_POSTERS = 5

W, H = 700, 150
BG = (30, 33, 39)
BORDER = (58, 63, 72)
TEXT = (230, 230, 230)
SUB = (196, 201, 209)
MUTED = (138, 146, 158)
ACCENT = (79, 195, 176)
POSTER_EMPTY = (52, 57, 67)

API = "https://api.simkl.com"
APP = {"app-name": "simkl-banner", "app-version": "1.0"}
UA = {"User-Agent": "simkl-banner/1.0"}


def font(weight, size):
    candidates = {
        "regular": ["/usr/share/fonts/opentype/inter/Inter-Regular.otf",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
        "medium": ["/usr/share/fonts/opentype/inter/Inter-Medium.otf",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
        "bold": ["/usr/share/fonts/opentype/inter/Inter-Bold.otf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    }[weight]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def fmt_total(mins):
    days, rem = divmod(int(mins), 1440)
    hours = rem // 60
    return f"{days:,}d {hours}h" if days else f"{hours}h {rem % 60}m"


def fmt_week(mins):
    h, m = divmod(int(mins), 60)
    return f"{h}h {m}m" if h else f"{m}m"


def access_token(client_id):
    refresh = os.environ.get("SIMKL_REFRESH_TOKEN")
    if not refresh:
        return os.environ.get("SIMKL_TOKEN")
    import requests
    r = requests.post(f"{API}/oauth2/token", headers=UA, timeout=30, data={
        "grant_type": "refresh_token", "client_id": client_id, "refresh_token": refresh})
    if not r.ok:
        sys.exit(f"Token refresh failed: {r.status_code} {r.text[:200]}")
    return r.json()["access_token"]


def fetch_data(client_id, user_id, token=None):
    import requests
    params = {"client_id": client_id, **APP}
    headers = dict(UA)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    s = requests.get(f"{API}/users/{user_id}/stats", params=params, headers=headers, timeout=60)
    s.raise_for_status()
    stats = s.json()
    recent = None
    r = requests.get(f"{API}/users/recently-watched-background/{user_id}",
                     params=params, headers=headers, timeout=30)
    if r.ok and r.text.strip():
        try:
            recent = r.json()
        except ValueError:
            recent = None
    return stats, recent


def recent_from_history(client_id, token):
    """Last watched titles from the user's library, newest first."""
    import requests
    from datetime import datetime, timedelta, timezone
    params = {"client_id": client_id, **APP}
    headers = {**UA, "Authorization": f"Bearer {token}"}
    for days in (30, 365, None):
        q = dict(params)
        if days:
            q["date_from"] = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        r = requests.get(f"{API}/sync/all-items/all/all", params=q, headers=headers, timeout=120)
        if not r.ok:
            print(f"all-items failed: {r.status_code} {r.text[:200]}")
            return []
        data = r.json() or {}
        items = []
        for bucket, key in (("movies", "movie"), ("shows", "show"), ("anime", "show")):
            for e in data.get(bucket) or []:
                block = e.get(key) or {}
                if e.get("last_watched_at") and block.get("poster"):
                    items.append({"id": (block.get("ids") or {}).get("simkl"), "title": block.get("title"),
                                  "poster": block["poster"], "at": e["last_watched_at"]})
        items.sort(key=lambda i: i["at"], reverse=True)
        if len(items) >= MAX_POSTERS or days is None:
            return items
    return items


def update_history(recent, watched=None):
    hist = []
    if HISTORY.exists():
        try:
            hist = json.loads(HISTORY.read_text(encoding="utf-8"))
        except ValueError:
            hist = []
    if watched:
        hist = watched + [h for h in hist if h.get("id") not in {w["id"] for w in watched}]
    elif recent and recent.get("poster"):
        item = {"id": recent.get("id"), "title": recent.get("title"), "poster": recent["poster"]}
        hist = [h for h in hist if h.get("id") != item["id"]]
        hist.insert(0, item)
    hist = hist[:MAX_POSTERS]
    HISTORY.write_text(json.dumps(hist, indent=2, ensure_ascii=False), encoding="utf-8")
    return hist


def load_poster(key, size):
    import requests
    for suffix in ("_m.jpg", "_0.jpg"):
        try:
            r = requests.get(f"https://simkl.net/posters/{key}{suffix}", headers=UA, timeout=30)
            if r.ok:
                img = Image.open(io.BytesIO(r.content)).convert("RGB")
                return cover(img, size)
        except Exception:
            continue
    return None


def cover(img, size):
    tw, th = size
    scale = max(tw / img.width, th / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left = (img.width - tw) // 2
    top = (img.height - th) // 2
    return img.crop((left, top, left + tw, top + th))


def rounded_paste(base, img, xy, radius=4):
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius, fill=255)
    base.paste(img, xy, mask)


def summarize(stats):
    def g(*keys):
        d = stats
        for k in keys:
            d = (d or {}).get(k)
        return d or 0

    tv = g("tv", "completed", "count") + g("tv", "watching", "count")
    anime = g("anime", "completed", "count") + g("anime", "watching", "count")
    movies = g("movies", "completed", "count")
    eps = sum(g(kind, st, "watched_episodes_count")
              for kind in ("tv", "anime")
              for st in ("watching", "completed", "hold", "dropped", "plantowatch"))
    return {
        "total": fmt_total(g("total_mins")),
        "counts": f"{tv:,} TV  ·  {anime:,} anime  ·  {movies:,} movies",
        "eps": f"{eps:,} episodes watched",
        "week": f"This week: {fmt_week(g('watched_last_week', 'total_mins'))}",
    }


def render(summary, posters):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, W - 1, H - 1), 6, outline=BORDER, width=1)

    x = 20
    logo_path = ROOT / "logo.png"
    if logo_path.exists():
        logo = Image.open(logo_path).convert("RGBA")
        logo = logo.resize((round(logo.width * 20 / logo.height), 20), Image.LANCZOS)
        img.paste(logo, (x, 12), logo)
    else:
        d.text((x, 14), "SIMKL", font=font("bold", 17), fill=TEXT, spacing=0)
    d.text((x, 36), summary["total"], font=font("medium", 28), fill=ACCENT)
    d.text((x, 69), "total watched", font=font("regular", 11), fill=MUTED)
    d.text((x, 89), summary["counts"], font=font("regular", 12), fill=SUB)
    d.text((x, 106), summary["eps"], font=font("regular", 12), fill=SUB)
    d.text((x, 123), summary["week"], font=font("regular", 12), fill=SUB)

    div_x = 300
    d.line((div_x, 20, div_x, H - 20), fill=BORDER, width=1)

    px = div_x + 20
    d.text((px, 14), "Recently watched", font=font("regular", 11), fill=MUTED)
    pw, ph, gap = 64, 96, 10
    py = 34
    for i in range(MAX_POSTERS):
        bx = px + i * (pw + gap)
        p = posters[i] if i < len(posters) else None
        if p is not None:
            rounded_paste(img, p, (bx, py))
        else:
            d.rounded_rectangle((bx, py, bx + pw - 1, py + ph - 1), 4, fill=POSTER_EMPTY)
    return img


def main():
    if os.environ.get("MOCK") == "1":
        stats = json.loads((ROOT / "mock_stats.json").read_text())
        summary = summarize(stats)
        colors = [(120, 60, 60), (60, 90, 130), (70, 120, 80), (130, 110, 50), (90, 70, 130)]
        posters = [Image.new("RGB", (64, 96), c) for c in colors[:3]]
    else:
        client_id = os.environ.get("SIMKL_CLIENT_ID")
        user_id = os.environ.get("SIMKL_USER_ID")
        if not client_id or not user_id:
            sys.exit("SIMKL_CLIENT_ID and SIMKL_USER_ID must be set")
        token = access_token(client_id)
        stats, recent = fetch_data(client_id, user_id, token)
        summary = summarize(stats)
        watched = recent_from_history(client_id, token) if token else []
        hist = update_history(recent, watched[:MAX_POSTERS])
        posters = [load_poster(h["poster"], (64, 96)) for h in hist]
    render(summary, posters).save(OUT, optimize=True)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
