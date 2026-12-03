
import os
import json
import base64
import random
import time
import itertools
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime
from zoneinfo import ZoneInfo

# ==========================================
# MY DAILY DRIVE GBR
# ==========================================

PLAYLIST_ID = "3YCAv0YwxpsbRZwkqqktpQ"
TIMEZONE = "America/Monterrey"
TARGET_MINUTES = 90
MARKET = "MX"

KNOWN_TRACKS = 9
NEW_TRACKS = 3

FAVORITE_SHOWS = [
    "5zTJWoWFOpbxCceO9UsBQV",
    "6k4CrfSSvdPqqjc1P5Zp4e",
    "6EWZSaPIMuBUEE8S84EbpT",
    "49v6HAsVRvlklTnHvSd7Zh",
    "2yqb6pdGBnPImzRGr8JEfm",
    "3rMNdyuGNv78L07EQnJjiu",
    "2xV7Vx7NQgAC8vMt2vZNnE",
    "2nAf8IDQG1sPEwAKdG2DyM",
    "3a36uQneX1imRuopaknUqw",
    "0NXF3nHMLWO7qEdaUsp99b",
]

NEWS_KEYWORDS = [
    "noticias", "news", "universal",
    "espresso matutino",
    "estrategia del día",
    "actualidad", "morning news",
    "daily news"
]

DISCOVERY_TOPICS = [
    "ciencia",
    "historia",
    "psicologia",
    "finanzas personales",
    "bienestar",
    "science",
    "history",
    "psychology",
    "books",
    "literatura"
]

NOW = datetime.now(ZoneInfo(TIMEZONE))
TODAY = NOW.date().isoformat()
WEEKEND = NOW.weekday() >= 5

MODE = os.getenv("MODE", "preview").lower()

# ==========================================
# SPOTIFY AUTHENTICATION
# ==========================================

def authenticate():
    client_id = os.environ["SPOTIFY_CLIENT_ID"]
    client_secret = os.environ["SPOTIFY_CLIENT_SECRET"]
    refresh_token = os.environ["SPOTIFY_REFRESH_TOKEN"]

    credentials = base64.b64encode(
        f"{client_id}:{client_secret}".encode()
    ).decode()

    data = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "refresh_token": refresh_token
    }).encode()

    request = urllib.request.Request(
        "https://accounts.spotify.com/api/token",
        data=data,
        headers={
            "Authorization": "Basic " + credentials,
            "Content-Type": "application/x-www-form-urlencoded"
        }
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        tokens = json.load(response)

    if tokens.get("refresh_token", refresh_token) != refresh_token:
        raise SystemExit(
            "Refresh token rotated. Reauthorization required."
        )

    print("Spotify authentication: SUCCESS")
    return tokens["access_token"]

TOKEN = authenticate()

# ==========================================
# SPOTIFY API
# ==========================================

def api(path, params=None, method="GET", body=None):
    url = "https://api.spotify.com/v1" + path

    if params:
        url += "?" + urllib.parse.urlencode(params)

    data = json.dumps(body).encode() if body is not None else None

    for attempt in range(3):
        request = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Authorization": "Bearer " + TOKEN,
                "Content-Type": "application/json"
            }
        )

        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                content = response.read()
                return json.loads(content) if content else {}

        except urllib.error.HTTPError as error:
            if error.code == 429 and attempt < 2:
                delay = int(error.headers.get("Retry-After", "5"))
                if delay > 60:
                    raise RuntimeError("Spotify rate limit reached.")
                time.sleep(delay)
                continue

            print(f"API request failed: HTTP {error.code}")
            raise

    raise RuntimeError("Spotify request failed.")

def pages(path, params=None, max_pages=1):
    params = dict(params or {})
    limit = params.get("limit", 50)
    output = []

    for page in range(max_pages):
        params["offset"] = page * limit
        result = api(path, params)
        output.extend(result.get("items", []))

        if not result.get("next"):
            break

    return output

def unique(items):
    result = {}

    for item in items:
        if not isinstance(item, dict):
            continue

        if (
            item.get("uri")
            and item.get("duration_ms", 0) > 0
            and item.get("is_playable") is not False
            and not item.get("is_local", False)
            and not item.get("restrictions")
        ):
            result[item["uri"]] = item

    return list(result.values())

def minutes(item):
    return item.get("duration_ms", 0) / 60000

def playlist_items():
    rows = pages(
        f"/playlists/{PLAYLIST_ID}/items",
        {
            "limit": 50,
            "additional_types": "track,episode"
        },
        max_pages=2
    )

    result = []

    for row in rows:
        item = row.get("item")

        if not isinstance(item, dict):
            item = row.get("track")

        if isinstance(item, dict) and item.get("uri"):
            result.append(item)

    return result

# ==========================================
# KNOWN MUSIC
# ==========================================

def known_music():
    tracks = []

    for period in [
        "short_term",
        "medium_term",
        "long_term"
    ]:
        tracks.extend(api(
            "/me/top/tracks",
            {"limit": 50, "time_range": period}
        ).get("items", []))

    saved = pages(
        "/me/tracks",
        {"limit": 50},
        max_pages=20
    )

    for entry in saved:
        tracks.append(entry.get("track"))

    recent = api(
        "/me/player/recently-played",
        {"limit": 50}
    ).get("items", [])

    for entry in recent:
        tracks.append(entry.get("track"))

    return unique(tracks)

# ==========================================
# MUSIC DISCOVERY
# ==========================================

def discover_music(known):
    artists = api(
        "/me/top/artists",
        {"limit": 30, "time_range": "medium_term"}
    ).get("items", [])

    random.shuffle(artists)

    known_uris = {track["uri"] for track in known}

    known_names = {
        (
            track.get("name", "").casefold(),
            (track.get("artists") or [{}])[0]
            .get("name", "").casefold()
        )
        for track in known
    }

    discovered = []

    for artist in artists[:20]:
        name = artist.get("name", "")

        if not name:
            continue

        result = api("/search", {
            "q": f'artist:"{name}"',
            "type": "track",
            "market": MARKET,
            "limit": 10,
            "offset": random.choice([0, 10, 20])
        })

        for track in result.get("tracks", {}).get("items", []):
            key = (
                track.get("name", "").casefold(),
                (track.get("artists") or [{}])[0]
                .get("name", "").casefold()
            )

            if (
                track.get("uri") not in known_uris
                and key not in known_names
            ):
                discovered.append(track)

    return unique(discovered)

# ==========================================
# PODCAST SELECTION
# ==========================================

def is_news(name):
    name = name.casefold()
    return any(word in name for word in NEWS_KEYWORDS)

def latest_episode(show_id, show_name, favorite=True):
    result = api(
        f"/shows/{show_id}/episodes",
        {"market": MARKET, "limit": 10}
    )

    episodes = unique(result.get("items", []))

    if not episodes:
        return None

    episodes.sort(
        key=lambda ep: ep.get("release_date", ""),
        reverse=True
    )

    news = is_news(show_name)

    if news:
        episodes = episodes[:1]

        if not WEEKEND:
            episodes = [
                ep for ep in episodes
                if ep.get("release_date") == TODAY
            ]

    for episode in episodes:
        resume = episode.get("resume_point") or {}

        if resume.get("fully_played", False):
            continue

        episode["_show_id"] = show_id
        episode["_show_name"] = show_name
        episode["_news"] = news
        episode["_favorite"] = favorite

        return episode

    return None

def favorite_podcasts():
    episodes = []

    for show_id in FAVORITE_SHOWS:
        try:
            show = api(
                f"/shows/{show_id}",
                {"market": MARKET}
            )

            episode = latest_episode(
                show_id,
                show.get("name", ""),
                favorite=True
            )

            if episode:
                episodes.append(episode)

        except urllib.error.HTTPError:
            print("A favorite podcast could not be retrieved.")

    return episodes

def discover_podcasts():
    topics = DISCOVERY_TOPICS.copy()
    random.shuffle(topics)

    episodes = []
    visited = set(FAVORITE_SHOWS)

    for topic in topics[:4]:
        result = api("/search", {
            "q": topic,
            "type": "show",
            "market": MARKET,
            "limit": 10
        })

        shows = result.get("shows", {}).get("items", [])
        shows = [show for show in shows if show]
        random.shuffle(shows)

        for show in shows[:5]:
            show_id = show.get("id")

            if not show_id or show_id in visited:
                continue

            visited.add(show_id)

            if is_news(show.get("name", "")):
                continue

            try:
                episode = latest_episode(
                    show_id,
                    show.get("name", ""),
                    favorite=False
                )

                if episode:
                    episodes.append(episode)

            except urllib.error.HTTPError:
                continue

    return episodes

# ==========================================
# BUILD DAILY DRIVE
# ==========================================

def select_podcasts(favorites, discoveries, music_minutes, previous):
    news = [ep for ep in favorites if ep["_news"]]
    regular = [ep for ep in favorites if not ep["_news"]]

    first_options = news or regular

    candidates = []

    for first in first_options:
        other = [
            ep for ep in favorites
            if ep["_show_id"] != first["_show_id"]
        ]

        for pair in itertools.combinations(other, 2):
            for discovery in discoveries:
                selected = [first, *pair, discovery]

                if len({ep["_show_id"] for ep in selected}) != 4:
                    continue

                total = music_minutes + sum(
                    minutes(ep) for ep in selected
                )

                repeats = sum(
                    ep["uri"] in previous for ep in selected
                )

                score = abs(TARGET_MINUTES - total)
                score += repeats * 25

                if WEEKEND:
                    score += sum(
                        ep["_news"] for ep in pair
                    ) * 15

                candidates.append((score, selected))

    if not candidates:
        raise RuntimeError(
            "Not enough different podcasts. Playlist unchanged."
        )

    candidates.sort(key=lambda pair: pair[0])

    return candidates[0][1]

def build_playlist(current):
    known = known_music()
    discovered = discover_music(known)

    previous = {item["uri"] for item in current}

    def choose(pool, count):
        fresh = [
            item for item in pool
            if item["uri"] not in previous
        ]

        old = [
            item for item in pool
            if item["uri"] in previous
        ]

        random.shuffle(fresh)
        random.shuffle(old)

        if len(fresh) + len(old) < count:
            raise RuntimeError(
                "Not enough music. Playlist unchanged."
            )

        return (fresh + old)[:count]

    familiar = choose(known, KNOWN_TRACKS)
    new = choose(discovered, NEW_TRACKS)

    music_minutes = sum(
        minutes(track) for track in familiar + new
    )

    favorites = favorite_podcasts()
    discoveries = discover_podcasts()

    podcasts = select_podcasts(
        favorites,
        discoveries,
        music_minutes,
        previous
    )

    playlist = [podcasts[0]]

    for index in range(3):
        block = familiar[index * 3:index * 3 + 3]
        block = block + [new[index]]

        random.shuffle(block)

        playlist.extend(block)
        playlist.append(podcasts[index + 1])

    return playlist

# ==========================================
# REFRESH PODCASTS ONLY
# ==========================================

def refresh_podcasts(current):
    if not current:
        raise RuntimeError(
            "Generate the full playlist first."
        )

    updated = []

    for item in current:
        if item.get("type") != "episode":
            updated.append(item)
            continue

        show = item.get("show") or {}

        if not show.get("id"):
            details = api(
                f"/episodes/{item['id']}",
                {"market": MARKET}
            )

            show = details.get("show") or {}

        if not show.get("id"):
            updated.append(item)
            continue

        resume = item.get("resume_point") or {}

        if resume.get("resume_position_ms", 0) > 0:
            updated.append(item)
            continue

        newest = latest_episode(
            show["id"],
            show.get("name", ""),
            favorite=show["id"] in FAVORITE_SHOWS
        )

        if (
            newest
            and newest.get("release_date", "")
            > item.get("release_date", "")
        ):
            updated.append(newest)
        else:
            updated.append(item)

    return updated

# ==========================================
# VALIDATE AND SAVE
# ==========================================

def validate(playlist):
    if len(playlist) != 16:
        raise RuntimeError("Expected 16 playlist items.")

    expected = [
        "episode" if index % 5 == 0 else "track"
        for index in range(16)
    ]

    actual = [item.get("type") for item in playlist]

    if actual != expected:
        raise RuntimeError("Invalid playlist structure.")

    uris = [item["uri"] for item in playlist]

    if len(set(uris)) != len(uris):
        raise RuntimeError("Duplicate playlist items.")

def main():
    if MODE not in {"preview", "full", "refresh"}:
        raise RuntimeError("Invalid execution mode.")

    current = playlist_items()

    if MODE == "refresh":
        playlist = refresh_podcasts(current)
    else:
        playlist = build_playlist(current)

    validate(playlist)

    duration = sum(minutes(item) for item in playlist)

    print("\nMY DAILY DRIVE GBR")
    print(f"Mode: {MODE}")
    print("Music tracks: 12")
    print("Podcast episodes: 4")
    print(f"Total duration: {duration:.1f} minutes")
    print(f"Target duration: {TARGET_MINUTES} minutes")

    if MODE == "preview":
        print("PREVIEW ONLY. No playlist changes made.")
        return

    uris = [item["uri"] for item in playlist]

    if uris == [item["uri"] for item in current]:
        print("No updates needed.")
        return

    api(
        f"/playlists/{PLAYLIST_ID}/items",
        method="PUT",
        body={"uris": uris}
    )

    print("PLAYLIST UPDATED SUCCESSFULLY")

if __name__ == "__main__":
    main()
