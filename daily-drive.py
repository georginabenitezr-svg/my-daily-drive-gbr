
import os
import json
import base64
import random
import time
import hashlib
import itertools
import subprocess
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

UNIVERSAL = "5zTJWoWFOpbxCceO9UsBQV"  # TU DÍA CON EL UNIVERSAL
BLOOMBERG = "0NXF3nHMLWO7qEdaUsp99b"  # La Estrategia del Día México
COTORRISA = "3a36uQneX1imRuopaknUqw"  # La Cotorrisa
HISTORY_REF = "refs/heads/daily-drive-history"
SURPRISE_TOLERANCE_MINUTES = 10

FAVORITE_SHOWS = {
    UNIVERSAL,
    "6k4CrfSSvdPqqjc1P5Zp4e",
    "6EWZSaPIMuBUEE8S84EbpT",
    "49v6HAsVRvlklTnHvSd7Zh",
    "2yqb6pdGBnPImzRGr8JEfm",
    "3rMNdyuGNv78L07EQnJjiu",
    "2xV7Vx7NQgAC8vMt2vZNnE",
    "2nAf8IDQG1sPEwAKdG2DyM",
    COTORRISA,
    BLOOMBERG,
}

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

TOKEN = None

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

def show_episodes(show_id):
    offset = 0
    while True:
        result = api(
            f"/shows/{show_id}/episodes",
            {"market": MARKET, "limit": 50, "offset": offset}
        )
        for episode in unique(result.get("items", [])):
            yield episode
        if not result.get("next"):
            break
        offset += 50


def latest_news(show_id):
    episodes = show_episodes(show_id)
    return max(
        itertools.islice(episodes, 10),
        key=lambda ep: ep.get("release_date", ""),
        default=None
    )


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


def fresh_episodes(show_id, seen):
    for episode in show_episodes(show_id):
        if fingerprint(episode["uri"]) in seen:
            continue
        if (episode.get("resume_point") or {}).get("fully_played"):
            continue
        yield episode


def discover_podcasts(seen, previous_show):
    topics = DISCOVERY_TOPICS.copy()
    random.shuffle(topics)
    visited = set(FAVORITE_SHOWS)
    discoveries = []

    for topic in topics:
        result = api("/search", {
            "q": topic,
            "type": "show",
            "market": MARKET,
            "limit": 10
        })
        shows = [show for show in result.get("shows", {}).get("items", []) if show]
        random.shuffle(shows)

        for show in shows:
            show_id = show.get("id")
            if (
                not show_id or show_id in visited
                or fingerprint(show_id) == previous_show
                or is_news(show.get("name", ""))
            ):
                continue
            visited.add(show_id)

            try:
                episode = next(fresh_episodes(show_id, seen), None)
            except urllib.error.HTTPError as error:
                if error.code in (403, 404):
                    continue
                raise

            if episode:
                discoveries.append((show_id, episode))
                if len(discoveries) == 10:
                    return discoveries

    return discoveries


def select_podcasts(music_minutes, seen, previous_show):
    universal = latest_news(UNIVERSAL)
    bloomberg = latest_news(BLOOMBERG)
    if not universal or not bloomberg:
        raise RuntimeError("A required news podcast has no playable episode.")

    cotorrisa = list(itertools.islice(fresh_episodes(COTORRISA, seen), 50))
    if not cotorrisa:
        raise RuntimeError("No unused La Cotorrisa episodes are available.")

    discoveries = discover_podcasts(seen, previous_show)
    if not discoveries:
        raise RuntimeError("No eligible surprise podcast was found.")

    remaining = TARGET_MINUTES - music_minutes - minutes(universal) - minutes(bloomberg)
    options = []
    for show_id, discovery in discoveries:
        combined_target = remaining - minutes(discovery)
        distances = [abs(combined_target - minutes(episode)) for episode in cotorrisa]
        best_distance = min(distances)
        closest = random.choice([
            episode for episode, distance in zip(cotorrisa, distances)
            if distance == best_distance
        ])
        options.append((best_distance, show_id, closest, discovery))

    best_distance = min(option[0] for option in options)
    _, show_id, comedy, surprise = random.choice([
        option for option in options
        if option[0] <= best_distance + SURPRISE_TOLERANCE_MINUTES
    ])
    return [universal, bloomberg, comedy, surprise], show_id


def build_playlist(current, seen, previous_show):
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

    podcasts, show_id = select_podcasts(music_minutes, seen, previous_show)

    playlist = [podcasts[0]]

    for index in range(3):
        block = familiar[index * 3:index * 3 + 3]
        block = block + [new[index]]

        random.shuffle(block)

        playlist.extend(block)
        playlist.append(podcasts[index + 1])

    return playlist, show_id

# ==========================================
# REFRESH PODCASTS ONLY
# ==========================================

def episode_show_id(item):
    show = item.get("show") or {}
    if not show.get("id") and item.get("id"):
        show = api(
            f"/episodes/{item['id']}", {"market": MARKET}
        ).get("show") or {}
    return show.get("id")


def refresh_podcasts(current):
    updated = current.copy()
    for index, expected_show in ((0, UNIVERSAL), (5, BLOOMBERG)):
        item = current[index]
        if episode_show_id(item) != expected_show:
            print("Run a full update to switch to the new podcast lineup.")
            return current

        resume = item.get("resume_point") or {}
        if resume.get("resume_position_ms", 0) > 0:
            continue

        newest = latest_news(expected_show)
        if (
            newest
            and newest.get("release_date", "") > item.get("release_date", "")
            and (WEEKEND or newest.get("release_date") == TODAY)
        ):
            updated[index] = newest

    return updated


# ==========================================
# PERSISTENT PODCAST HISTORY
# ==========================================

def git(*args, input_text=None):
    return subprocess.run(
        ["git", *args], input=input_text, text=True, check=True,
        stdout=subprocess.PIPE
    ).stdout.strip()


def load_history():
    remote = git("ls-remote", "origin", HISTORY_REF)
    if not remote:
        return None, set(), None

    git("fetch", "--no-tags", "origin", HISTORY_REF)
    parent = git("rev-parse", "FETCH_HEAD")
    history = json.loads(git("show", f"{parent}:podcast-history.json"))
    return parent, set(history["episodes"]), history["last_surprise_show"]


def save_history(parent, seen, surprise_show):
    # The repository is public. Store fingerprints only, with no Spotify credentials.
    contents = json.dumps({
        "episodes": sorted(seen),
        "last_surprise_show": fingerprint(surprise_show)
    }, indent=2) + "\n"
    blob = git("hash-object", "-w", "--stdin", input_text=contents)
    tree = git(
        "mktree", input_text=f"100644 blob {blob}\tpodcast-history.json\n"
    )
    parents = ["-p", parent] if parent else []
    commit = git(
        "-c", "user.name=github-actions[bot]",
        "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit-tree", tree, *parents, "-m", "Record Daily Drive podcast history"
    )
    git("push", "origin", f"{commit}:{HISTORY_REF}")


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
    global TOKEN

    if MODE not in {"preview", "full", "refresh"}:
        raise RuntimeError("Invalid execution mode.")

    TOKEN = authenticate()
    current = playlist_items()

    if MODE == "refresh":
        validate(current)
        playlist = refresh_podcasts(current)
    else:
        parent, seen, previous_show = load_history()
        seen.update(
            fingerprint(item["uri"]) for item in current
            if item["uri"].startswith("spotify:episode:")
        )
        if not previous_show and len(current) == 16 and current[-1].get("type") == "episode":
            show_id = episode_show_id(current[-1])
            if show_id:
                previous_show = fingerprint(show_id)
        playlist, surprise_show = build_playlist(current, seen, previous_show)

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

    if MODE == "full":
        seen.update(fingerprint(episode["uri"]) for episode in playlist[::5])
        # Reserve episodes before publishing. A failed or ambiguous Spotify write
        # must never permit a later run to select those same episodes.
        save_history(parent, seen, surprise_show)

    api(
        f"/playlists/{PLAYLIST_ID}/items",
        method="PUT",
        body={"uris": uris}
    )

    print("PLAYLIST UPDATED SUCCESSFULLY")

if __name__ == "__main__":
    main()
