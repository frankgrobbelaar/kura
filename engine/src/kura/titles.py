"""The library's titles as the screens and reports see them: each anime or film with its kind,
release date and files, and for a series, its seasons and what's missing (kura/core/gaps.py).
"""

import json
import sqlite3
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import PureWindowsPath
from typing import Literal

from kura.core.about import About, Said
from kura.core.about import about as about_from
from kura.core.catalog import Episode, Show, Status, TitleKind
from kura.core.franchise import Link, own_links
from kura.core.franchise import franchises as group_franchises
from kura.core.gaps import Gaps, find_gaps
from kura.core.media import MediaInfo, media_from_ffprobe
from kura.core.pieces import File, Story, pieces_of
from kura.core.standard import Decision, Method, Standard, decide

type Order = Literal["released", "name", "added", "missing"]
type State = Literal["ready", "to convert", "broken", "missing", "upcoming"]


@dataclass(frozen=True)
class Franchise:
    """Titles AniList ties together by story (kura/core/franchise.py). A title on its own is a
    franchise of one."""

    id: int  # its lead's: the first series to air, or else the first title
    name: str  # its lead's
    titles: tuple[Title, ...]  # in the order asked for

    @property
    def released(self) -> date | None:
        dated = [t.released for t in self.titles if t.released]
        return min(dated) if dated else None


@dataclass(frozen=True)
class EpisodeStatus:
    """One episode of a title and how it stands: at the standard (ready), still to convert,
    broken (it couldn't be read), missing, or still to air. Status by shape on screen."""

    episode: Episode
    state: State
    file_id: int | None
    problem: str | None  # why a broken file couldn't be read
    media: MediaInfo | None
    decision: Decision | None  # what converting it to the standard takes


@dataclass(frozen=True)
class Title:
    id: int
    kind: TitleKind
    film: bool  # one video, with no episodes: a film, or an OVA or special TMDB keeps as one
    name: str
    year: int | None
    released: date | None  # the first episode, or the film's release
    airing: bool
    poster: str | None  # TMDB's image path, or AniList's cover address
    tmdb: str | None  # "tv/12971", "movie/11299"
    anilist_id: int | None
    files: int  # videos in the library
    added: str | None  # when the first of them was found
    gaps: Gaps | None  # None for a film, or a title without an episode list

    @property
    def listed(self) -> TitleKind:
        """The kind a title is listed and counted with, which is the folder it's filed under
        (kura/core/naming.py): what comes in episodes is with the series, whatever it's called
        (an OVA or a special TMDB keeps as a show is under `TV`), and one video is among its own
        kind."""
        return self.kind if self.film else TitleKind.SERIES


def titles(conn: sqlite3.Connection, today: date, order: Order = "released") -> list[Title]:
    """Every title the library holds a video of, in the order asked for."""
    rows = conn.execute(
        """SELECT t.*, COUNT(f.id) AS files, MIN(f.found_at) AS added
           FROM titles AS t JOIN files AS f ON f.title_id = t.id AND f.gone_at IS NULL
           GROUP BY t.id"""
    ).fetchall()
    return sort_titles([_title(conn, row, today) for row in rows], order)


def title(conn: sqlite3.Connection, title_id: int, today: date) -> Title | None:
    row = conn.execute(
        """SELECT t.*, COUNT(f.id) AS files, MIN(f.found_at) AS added
           FROM titles AS t LEFT JOIN files AS f ON f.title_id = t.id AND f.gone_at IS NULL
           WHERE t.id = ? GROUP BY t.id""",
        (title_id,),
    ).fetchone()
    return _title(conn, row, today) if row is not None else None


def sort_titles(found: Sequence[Title], order: Order) -> list[Title]:
    """Release date (oldest first, undated last) is the default everywhere; then name, newest
    added first, or most missing first. Ties go by name."""
    by_name = sorted(found, key=lambda t: (t.name.casefold(), t.year or 0))
    match order:
        case "released":
            return sorted(by_name, key=lambda t: (t.released is None, t.released or date.max))
        case "name":
            return by_name
        case "added":
            return sorted(by_name, key=lambda t: t.added or "", reverse=True)
        case "missing":
            return sorted(by_name, key=lambda t: len(t.gaps.missing) if t.gaps else 0, reverse=True)


def franchises(conn: sqlite3.Connection, today: date, order: Order = "released") -> list[Franchise]:
    """Every franchise the library holds a video of, in the order asked for, each with its titles
    in that order too."""
    found = titles(conn, today, "released")  # so a franchise's first series leads it
    held = entries(conn)
    by_id = {t.id: t for t in found}
    tying = own_links(links(conn), set[int]().union(*held.values()))
    grouped = group_franchises({t.id: held.get(t.id, set()) for t in found}, tying)
    made = [_franchise([by_id[title_id] for title_id in group], order) for group in grouped]
    return sort_franchises(made, order)


def entries(conn: sqlite3.Connection) -> dict[int, set[int]]:
    """The AniList entries of each title the library holds a video of: the one it was found by,
    and the ones its videos matched."""
    found: dict[int, set[int]] = {
        row["id"]: {row["anilist_id"]} if row["anilist_id"] else set()
        for row in conn.execute(
            """SELECT id, anilist_id FROM titles AS t
               WHERE EXISTS (SELECT 1 FROM files AS f
                             WHERE f.title_id = t.id AND f.gone_at IS NULL)"""
        )
    }
    for row in conn.execute(
        """SELECT DISTINCT title_id, anilist_id FROM files
           WHERE gone_at IS NULL AND title_id IS NOT NULL AND anilist_id IS NOT NULL"""
    ):
        found.setdefault(row["title_id"], set()).add(row["anilist_id"])
    return found


def links(conn: sqlite3.Connection) -> list[Link]:
    """How AniList relates every entry Kura knows to others."""
    return [
        Link(row["anilist_id"], row["related_id"], row["relation"])
        for row in conn.execute("SELECT * FROM anilist_links")
    ]


def franchise_of(
    conn: sqlite3.Connection, title_id: int, today: date, order: Order = "released"
) -> Franchise | None:
    """The franchise a title belongs to, found by any of its titles."""
    return next(
        (f for f in franchises(conn, today, order) if any(t.id == title_id for t in f.titles)),
        None,
    )


def sort_franchises(found: Sequence[Franchise], order: Order) -> list[Franchise]:
    """As titles sort (sort_titles): by first release, name, newest added or most missing."""
    by_name = sorted(found, key=lambda f: f.name.casefold())
    match order:
        case "released":
            return sorted(by_name, key=lambda f: (f.released is None, f.released or date.max))
        case "name":
            return by_name
        case "added":
            return sorted(by_name, key=lambda f: max(t.added or "" for t in f.titles), reverse=True)
        case "missing":
            return sorted(
                by_name,
                key=lambda f: sum(len(t.gaps.missing) for t in f.titles if t.gaps),
                reverse=True,
            )


def _franchise(members: list[Title], order: Order) -> Franchise:
    """Led by its first series; without one, by the first title that comes in episodes (an OVA or
    a special TMDB keeps as a show), which is listed as a series is; else by its first title."""
    in_episodes = [t for t in members if t.listed is TitleKind.SERIES]
    lead = next((t for t in in_episodes if t.kind is TitleKind.SERIES), (in_episodes or members)[0])
    return Franchise(lead.id, lead.name, tuple(sort_titles(members, order)))


def show_of(conn: sqlite3.Connection, title_id: int) -> Show | None:
    """A title's episode list as a show, whether it came from TMDB or from AniList's count."""
    row = conn.execute("SELECT * FROM titles WHERE id = ?", (title_id,)).fetchone()
    if row is None or row["kind"] == "movie":
        return None
    episodes = tuple(
        Episode(e["season"], e["number"], e["name"], _day(e["aired"]), e["minutes"])
        for e in conn.execute(
            "SELECT * FROM episodes WHERE title_id = ? ORDER BY season, number", (title_id,)
        )
    )
    if not episodes:
        return None
    return Show(
        id=row["tmdb_id"] or 0,
        title=row["name"],
        original_title=row["name"],
        first_aired=_day(row["released"]),
        # AniList's list holds only the episodes aired so far, undated (save_anilist_title):
        # none of them is still to come.
        airing=bool(row["airing"]) and row["tmdb_id"] is not None,
        poster=row["poster_choice"] or row["poster"],
        episodes=episodes,
    )


def episode_statuses(
    conn: sqlite3.Connection, title_id: int, show: Show, standard: Standard, today: date
) -> list[EpisodeStatus]:
    """Every episode of the show, specials (season 0) included, with how it stands."""
    covering: dict[tuple[int, int], list[sqlite3.Row]] = defaultdict(list)
    for file in conn.execute(
        """SELECT id, season, episode, episode_end, problem, probe FROM files
           WHERE title_id = ? AND gone_at IS NULL AND season IS NOT NULL
             AND episode IS NOT NULL
           ORDER BY problem IS NOT NULL, id""",  # a copy that plays counts first
        (title_id,),
    ):
        for number in range(file["episode"], (file["episode_end"] or file["episode"]) + 1):
            covering[(file["season"], number)].append(file)
    parts = pieces(conn, title_id)
    gaps = find_gaps(show, held(conn, title_id), today)
    upcoming = set(gaps.upcoming)
    found: list[EpisodeStatus] = []
    for episode in show.episodes:
        files = _whole(covering.get((episode.season, episode.number), []), parts)
        if not files:
            state: State = "upcoming" if episode in upcoming else "missing"
            found.append(EpisodeStatus(episode, state, None, None, None, None))
            continue
        standing = [_standing(episode, file, standard) for file in files]
        found.append(max(standing, key=lambda status: _WORSE.index(status.state)))
    return found


_WORSE: tuple[State, ...] = ("ready", "to convert", "broken")


def _whole(files: Sequence[sqlite3.Row], parts: Mapping[int, int]) -> list[sqlite3.Row]:
    """The files that make an episode whole: the first of its copies that hold all of it, or the
    first copy of each of its pieces (`parts`), in their order, when they alone play."""
    whole = [file for file in files if file["id"] not in parts]
    first: dict[int, sqlite3.Row] = {}
    for file in files:
        if file["id"] in parts:
            first.setdefault(parts[file["id"]], file)
    pieces = [first[piece] for piece in sorted(first)]
    if not whole:
        return pieces
    together = len(first) > 1 and set(first) == set(range(1, len(first) + 1))
    if _broken(whole[0]) and together and not any(_broken(file) for file in pieces):
        return pieces
    return whole[:1]


def _broken(file: sqlite3.Row) -> bool:
    return bool(file["problem"]) or not file["probe"]


def _standing(episode: Episode, file: sqlite3.Row, standard: Standard) -> EpisodeStatus:
    """How an episode stands by one of its files."""
    if _broken(file):
        return EpisodeStatus(episode, "broken", file["id"], file["problem"], None, None)
    media = media_from_ffprobe(json.loads(file["probe"]))
    decision = decide(media, standard)
    state: State = "ready" if decision.method is Method.RENAME else "to convert"
    return EpisodeStatus(episode, state, file["id"], None, media, decision)


def pieces(conn: sqlite3.Connection, title_id: int | None = None) -> dict[int, int]:
    """Which piece of its episode or film each video is, by its file's id, for the ones that are
    a piece ("Part 1", "CD2"; kura/core/pieces.py): a title's, or the whole library's. The owner's
    word for one (`files.part`, said on "Which anime is this?") counts over its name."""
    rows = conn.execute(
        """SELECT f.id, f.path, f.duration, f.size, f.title_id, f.season, f.episode, f.episode_end,
                  f.part, t.name, t.kind, t.tmdb_type, t.minutes,
                  e.name AS episode_name, e.minutes AS episode_minutes
           FROM files AS f JOIN titles AS t ON t.id = f.title_id
           LEFT JOIN episodes AS e
             ON e.title_id = f.title_id AND e.season = f.season AND e.number = f.episode
           WHERE f.gone_at IS NULL AND (:title IS NULL OR f.title_id = :title)""",
        {"title": title_id},
    ).fetchall()
    held: dict[tuple[object, ...], list[sqlite3.Row]] = defaultdict(list)
    for row in rows:
        if is_film(row):
            held[(row["title_id"],)].append(row)
        elif row["season"] is not None and row["episode"] is not None:
            held[tuple(row[key] for key in _SPOT)].append(row)
    found: dict[int, int] = {}
    for files in held.values():
        found |= pieces_of({row["id"]: _file(row) for row in files}, story_of(files[0]))
    return found | {row["id"]: row["part"] for row in rows if row["part"]}


_SPOT = ("title_id", "season", "episode", "episode_end")


def is_film(row: sqlite3.Row) -> bool:
    """Whether a row's title (its kind and its `tmdb_type`) is a film, or one video as a film is:
    an OVA or a special TMDB keeps among its films, which has no episodes."""
    return row["kind"] == "movie" or row["tmdb_type"] == "movie"


def story_of(row: sqlite3.Row) -> Story:
    """What a video's title lists it as holding: its film, or its episode (`episode_name` and
    `episode_minutes`), as long as the title's usually are where it has no length of its own."""
    if is_film(row):
        return Story(row["name"], row["minutes"], film=True)
    special = row["season"] == 0 or row["kind"] in ("ova", "special")
    minutes = row["episode_minutes"] or (None if row["season"] == 0 else row["minutes"])
    episodes = (row["episode_end"] or row["episode"]) - row["episode"] + 1
    return Story(row["episode_name"], minutes and minutes * episodes, special=special)


def _file(row: sqlite3.Row) -> File:
    minutes = row["duration"] / 60 if row["duration"] else None
    return File(PureWindowsPath(row["path"]), minutes, row["size"])


def held(conn: sqlite3.Connection, title_id: int) -> list[tuple[int, int, int | None]]:
    """Where each of a title's videos sits: (season, episode, last episode or None)."""
    rows = conn.execute(
        """SELECT season, episode, episode_end FROM files
           WHERE title_id = ? AND gone_at IS NULL AND season IS NOT NULL
             AND episode IS NOT NULL""",
        (title_id,),
    )
    return [(row["season"], row["episode"], row["episode_end"]) for row in rows]


def _title(conn: sqlite3.Connection, row: sqlite3.Row, today: date) -> Title:
    show = show_of(conn, row["id"])
    return Title(
        id=row["id"],
        kind=TitleKind(row["kind"]),
        film=is_film(row),
        name=row["name"],
        year=row["year"],
        released=_day(row["released"]),
        airing=bool(row["airing"]),
        poster=row["poster_choice"] or row["poster"],
        tmdb=f"{row['tmdb_type']}/{row['tmdb_id']}" if row["tmdb_id"] else None,
        anilist_id=row["anilist_id"],
        files=row["files"],
        added=row["added"],
        gaps=find_gaps(show, held(conn, row["id"]), today) if show else None,
    )


def about(conn: sqlite3.Connection, title_id: int) -> About | None:
    """A title's About panel (kura/core/about.py): what its own row says, and what AniList says
    of its entry once Kura has asked. None for a title Kura doesn't have."""
    row = conn.execute("SELECT * FROM titles WHERE id = ?", (title_id,)).fetchone()
    if row is None:
        return None
    entry = (
        conn.execute("SELECT * FROM anilist_entries WHERE id = ?", (row["anilist_id"],)).fetchone()
        if row["anilist_id"] is not None
        else None
    )
    minutes = [
        each["minutes"]
        for each in conn.execute(
            "SELECT minutes FROM episodes WHERE title_id = ? AND season > 0", (title_id,)
        )
    ]
    own = Said(
        overview=row["overview"],
        genres=tuple(json.loads(row["genres"] or "[]")),
        studio=row["studio"],
        status=row["status"],
        started=_day(row["released"]),
        ended=None if is_film(row) else _day(row["ended"]),
        minutes=row["minutes"],
    )
    said = _said(entry) if entry is not None else None
    if said is not None and is_film(row):
        said = replace(said, ended=None)  # a film comes out once
    return about_from(own, said, minutes)


def _said(entry: sqlite3.Row) -> Said:
    """What AniList says of an entry, as kept (kura/franchises.py)."""
    standing: dict[str, Status] = {
        "FINISHED": "finished",
        "RELEASING": "airing",
        "NOT_YET_RELEASED": "coming",
        "CANCELLED": "cancelled",
        "HIATUS": "paused",
    }
    return Said(
        overview=entry["description"],
        genres=tuple(json.loads(entry["genres"] or "[]")),
        studio=entry["studio"],
        status=standing.get(entry["status"] or ""),
        started=_day(entry["started"]),
        ended=_day(entry["ended"]),
        minutes=entry["minutes"],
    )


def _day(text: str | None) -> date | None:
    return date.fromisoformat(text[:10]) if text else None
