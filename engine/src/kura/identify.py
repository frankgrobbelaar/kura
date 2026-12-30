"""Identifying the library: which anime, and which episode, every video is.

The scan's third stage. Files are grouped and looked up on AniList; with the owner's TMDB key the
same show or film is found on TMDB, whose episode lists say where each file sits and what's
missing. What AniList's search can't find by a file's name, TMDB's is asked for too, and AniList
for the names TMDB gives what it finds; what AniList doesn't list at all is TMDB's alone, a title
with no AniList entry. A season called by its own name ("Pokemon Advanced Challenge") is found by
the names TMDB gives the show's seasons. A series' special its show's list doesn't name the way
the file does is looked up by its own name, as an OVA or special of its own, and the files that
hold one between them ("… - Part 1", "… - Part 2") together. kura/core/identify.py and
kura/core/placing.py decide, this module asks the services and keeps the answers. A file Kura
isn't sure about waits for the owner, and files the owner placed by hand (pinned) are never
identified again.
"""

import json
import logging
import re
import sqlite3
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import PurePath, PureWindowsPath
from typing import Literal

from kura import credentials
from kura.anilist import AniList
from kura.cache import Cache
from kura.config import DataPaths
from kura.core.catalog import Anime, Episode, Film, Hit, Show, TitleKind, TmdbRef, tmdb_only
from kura.core.folders import list_number
from kura.core.franchise import STORY
from kura.core.gaps import has_aired
from kura.core.identify import (
    CLEAR,
    FILM_LENGTH,
    LONG_SHOW,
    SURE,
    FileFacts,
    Group,
    Guess,
    a_part_of,
    any_length,
    are_all_of,
    as_a_shows,
    as_long_as,
    as_season,
    base_title,
    by_its_folder,
    films_of,
    group_files,
    guesses,
    in_parts,
    less_sure,
    maybe_an_episode,
    merged,
    names,
    names_on_anilist,
    of_shows,
    respelled,
    searches,
    season_words,
    sure_of,
    through_tmdb,
    tmdb_alone,
    tmdb_fit,
    unless_parts,
    whole_name,
)
from kura.core.identify import pick_hit as pick_tmdb
from kura.core.listed import Listed, title_words
from kura.core.names import (
    Kind,
    ParsedName,
    counted_as,
    parse_name,
    pieces_of_one,
    told_in_parts,
)
from kura.core.own_titles import Told, by_titles, told_by_titles
from kura.core.pieces import File, Story, last_piece, pieces_of
from kura.core.placing import (
    How,
    Placement,
    as_numbered,
    counted_on,
    goes_on_from,
    in_season,
    is_season,
    lists_special,
    place,
    run_on,
    same_day,
    show_episodes,
)
from kura.core.seasons import (
    a_number,
    have_names,
    season_called,
    seasons_called,
    shows_named_first,
)
from kura.core.words import after_name, normalize, short_for, with_year
from kura.titles import show_of
from kura.tmdb import Tmdb
from kura.web import Send, WebError

log = logging.getLogger(__name__)

AIRING_EVERY = timedelta(hours=1)  # how often a show still airing has its episode list refreshed
FINISHED_EVERY = timedelta(days=7)  # and a finished one
_SHOWN_GUESSES = 3  # how many guesses the review screen offers
_PART_OF = ("PARENT", "SIDE_STORY")  # how AniList ties an OVA or special to its show
_HITS = 8  # how many entries a search of AniList brings
_TYPED_HITS = 25  # and one for a name the owner typed: they look through them
_TMDB_TRIES = 3  # how many of the ways a name reads TMDB is asked for
_TMDB_HITS = 3  # of what TMDB finds for each, the best this many are looked at
_SHOWS_HITS = 5  # and of what it finds for the start of a name, whose show may be named longer
_TMDB_FIT = 40  # what fits the files less well than this isn't asked of AniList
_ITS_NAME = 0.95  # how alike a series' name and its specials' group's are
_LISTED = 90  # how sure a series is whose list on TMDB has a group's specials by their names
_BY_TITLES = 90  # and one whose episodes have the files' own titles
_A_FILMS_SHOW = 50  # and at the most one whose folder a film is in, behind the films it may be


@dataclass(frozen=True)
class Identified:
    sure: int  # files placed without asking
    unsure: int  # files waiting for the owner
    note: str | None  # what couldn't be done this time, in words


class UnplacedError(ValueError):
    """The owner's choice for a file Kura can't place as an episode: it needs the number."""


@dataclass(frozen=True)
class Placed:
    """What the owner's choice did."""

    placed: int  # files placed as chosen
    waiting: int  # files that didn't fit it, waiting for the owner now


@dataclass(frozen=True)
class Spot:
    """Where a video is in a show's list."""

    season: int
    episode: int
    last: int | None  # the last episode, for a file that holds several
    part: int | None = None  # which piece of it the owner said it is


@dataclass(frozen=True)
class Listing:
    """A show's own list for the owner to pick a file's episode from."""

    episodes: tuple[Episode, ...]  # none when there's no list: a film, an anime Kura has no list of
    covered: frozenset[tuple[int, int]]  # those the library's other videos hold: (season, number)
    upcoming: frozenset[tuple[int, int]]  # and those still to air
    at: Spot | None  # where the file sits in it, or else where its name puts it
    # It's matched to this guess already: `at` is its place (none for an extra of the show's).
    sits: bool = False


@dataclass(frozen=True)
class _Home:
    """Where an entry's files go: a title, with its TMDB show when it has one."""

    title_id: int
    show: Show | None = None
    film: bool = False  # the title is a film: a file is the whole of it
    specials: bool = False  # the show's specials hold the entry: an OVA or special, in season 0
    chosen: bool = False  # the owner says the files are the entry's


@dataclass(frozen=True)
class _Said:
    """What the owner says of their file besides its number, picked from its show's own list."""

    last: int | None = None  # the last episode, when it holds several that follow each other
    part: int | None = None  # which piece of its one episode it is
    other: int | None = None  # the file that holds the other piece, of two
    extra: bool = False  # a special that's none of the list, whatever its name says


@dataclass(frozen=True)
class _Settled:
    """What a file surely is, and where it goes."""

    best: Guess
    home: _Home
    ranked: list[Guess]
    where: Placement | None = None  # None for a film


@dataclass(frozen=True)
class _Theirs:
    """Files that go by titles of their own as those of the show they may be of, with the guesses
    for it."""

    group: Group
    ranked: list[Guess]
    surely: bool  # the show lists them so


class _Missed:
    """What AniList or TMDB couldn't be asked about in a scan, for the next one to look up. One
    failed lookup may be about that name alone, and holds up no other; two in a row mean the
    service is away."""

    def __init__(self) -> None:
        self.note: str | None = None  # the last failure, in words
        # What a service refused, with the guesses there are: the owner may know it meanwhile.
        self.refused: list[tuple[Group, list[Guess]]] = []
        self.times = 0  # lookups that failed
        self._in_a_row = 0

    @property
    def away(self) -> bool:
        return self._in_a_row > 1

    def add(self, group: Group, ranked: list[Guess], error: WebError) -> None:
        """Notes a failed lookup of a group, with the guesses there are."""
        log.warning("%s couldn't be looked up: %s", group.query, error)
        self.note = f"Titles wait for the next scan: {error.service} couldn't be asked ({error})"
        self.times += 1
        self._in_a_row += 1
        if self.away:
            self.refused.clear()
        elif error.status is not None:
            self.refused.append((group, ranked))

    def answered(self) -> None:
        self._in_a_row = 0


class Identifier:
    def __init__(
        self,
        paths: DataPaths,
        transport: Send,
        *,
        now: Callable[[], datetime],
        anilist: AniList | None = None,
    ) -> None:
        """`anilist` is the engine's one AniList client, whose limit every lookup shares."""
        self._paths = paths
        self._transport = transport
        self._now = now
        cache = Cache(paths.cache)
        self._anilist = anilist or AniList(transport, cache=cache)
        self._cache = cache
        self._shows: dict[int, Show | None] = {}  # TMDB's, by id, while a scan looks at them

    def run(
        self,
        conn: sqlite3.Connection,
        *,
        stop: Callable[[], bool] = lambda: False,
        looking_at: Callable[[str], None] = lambda _: None,
    ) -> Identified | None:
        """Identifies every file still to identify. None when `stop` asked to stop."""
        try:
            self._choose_again(conn)
        except WebError as error:  # they're placed again at the next scan
            log.warning("The owner's choices couldn't be placed again: %s", error)
        try:
            self._link_unlinked(conn)
        except WebError as error:  # the franchises form at the next scan
            log.warning("AniList couldn't say how entries relate: %s", error)
        files, others = _to_identify(conn)
        stamp = self._now().isoformat()
        _mark_unlookable(conn, others, stamp)
        tmdb = self._tmdb()

        self._shows.clear()
        found: list[tuple[Group, list[Guess]]] = []
        missed = _Missed()
        for group in group_files(files):
            if stop():
                return None
            looking_at(group.query)
            try:
                found.append(self._identified(conn, group, tmdb))
            except WebError as error:
                missed.add(group, [], error)
                if missed.away:
                    # The rest wait: a special's show may be among those still to look up.
                    found = [each for each in found if _stands_alone(*each)]
                    break
            else:
                missed.answered()
        else:
            found = self._pieces_together(conn, found, tmdb, missed)
        if tmdb is None:
            found = unless_parts(found)

        sure = unsure = 0
        missed.answered()
        # Series first, so the specials and OVAs after them find their show already there.
        found.sort(key=lambda item: _series_last(item[1]))
        for group, ranked in found:
            if stop():
                return None
            looking_at(group.query)
            times = missed.times
            try:
                placed, waiting = self._settle(conn, group, ranked, tmdb, missed)
            except WebError as error:
                missed.add(group, ranked, error)
            else:
                sure, unsure = sure + placed, unsure + waiting
            if missed.away:
                break
            if missed.times == times:
                missed.answered()
        unsure += sum(_mark_refused(conn, group, ranked) for group, ranked in missed.refused)
        return Identified(sure, unsure, missed.note)

    def _identified(
        self, conn: sqlite3.Connection, group: Group, tmdb: Tmdb | None
    ) -> tuple[Group, list[Guess]]:
        """A group and its guesses. Files that go by titles of their own may be a show's
        (`_of_its_show`, `_after_its_show`): it's asked before they're looked up as what they're
        called, or after when something says they're a film. A film whose name says nothing of the
        folder it's in is looked up by the folder's, and sure when it's as long ("Akira
        (1988)\\title_t00"). While nothing is sure, a group's name may be a show's with a season's
        after it ("Pokemon Advanced Challenge"): then it's looked up again as that season. A
        series' specials say which series theirs is (`_by_its_list`), and its episodes' own titles
        do when nothing else does (`_told_by_titles`)."""
        early = not group.movie or maybe_an_episode(group)
        theirs = self._of_its_show(conn, group, tmdb) if early else None
        if theirs and theirs.surely:
            return theirs.group, theirs.ranked
        ranked = self._look_up(group, tmdb)
        if tmdb is not None and group.specials:
            ranked = self._by_its_list(conn, group, ranked, tmdb)
        best = sure_of(group, ranked)
        if theirs and group.own_named and not (best and _named_after(best.anime, theirs)):
            # A special in a show's folder is hardly another's, whatever that's called.
            return theirs.group, merged(theirs.ranked, less_sure(ranked, SURE - CLEAR))
        if (best is None or best.anime.episodes != 1) and (told := self._in_parts(group, tmdb)):
            return told
        if best is not None:
            part = tmdb is None and a_part_of(group, best.anime)
            return (self._by_part_name(group, best.anime, tmdb) if part else None) or (
                group,
                ranked,
            )
        if named := by_its_folder(group):
            again = self._look_up(named, tmdb)
            best = sure_of(named, again)
            if best is not None and not group.beside and as_long_as(named, best.anime):
                return named, again
            ranked = merged(ranked, less_sure(again, SURE))
        if not early:
            theirs = self._of_its_show(conn, group, tmdb)
            if theirs and theirs.surely:
                return theirs.group, theirs.ranked
        if tmdb is None:
            return _or_theirs(*self._by_folder_alone(group, ranked, tmdb), theirs)
        if group.movie or group.own_named:
            return self._after_its_show(conn, group, tmdb) or _or_theirs(group, ranked, theirs)
        if season := self._as_a_season(conn, group, tmdb):
            again = self._look_up(season, tmdb)
            if sure_of(season, again) is not None:
                return season, again
        if group.inside:
            read, ranked = self._as_a_part(conn, group, ranked, tmdb)
        else:
            read, ranked = self._by_folder_alone(group, ranked, tmdb)
        if sure_of(read, ranked) is None and (
            told := self._told_by_titles(conn, group, ranked, tmdb)
        ):
            return group, told
        return _or_theirs(read, ranked, theirs)

    def _of_its_show(
        self, conn: sqlite3.Connection, group: Group, tmdb: Tmdb | None
    ) -> _Theirs | None:
        """The show that files called by titles of their own are of, among those they may be
        (core/identify.py's `of_shows`): surely the one that TMDB lists them so for, and else the
        first there is, a guess. None when none of them is surely a show's name."""
        found: _Theirs | None = None
        for its in of_shows(group):
            alone = group.movie or group.own_named  # a special may be as long as any
            ranked = self._look_up(any_length(its) if alone else its, tmdb)
            if tmdb is not None and its.specials:
                ranked = self._by_its_list(conn, its, ranked, tmdb)
            best = sure_of(its, ranked)
            show = self._show_of(conn, best.anime, tmdb) if best and tmdb is not None else None
            if best is None or (show is None and best.anime.kind is not TitleKind.SERIES):
                continue
            theirs = _Theirs(its, ranked, show is not None and _lists(show, its.files))
            if theirs.surely:
                return theirs
            found = found or theirs
        return found

    def _told_by_titles(
        self, conn: sqlite3.Connection, group: Group, ranked: Sequence[Guess], tmdb: Tmdb
    ) -> list[Guess]:
        """The one of a group's guesses whose show's episodes have its files' own titles, sure: a
        show goes by more names than AniList and TMDB have ("Pokemon Kanto - S01E05 - Showdown in
        Pewter City"). Empty when none has, or more than one show."""
        if not any(facts.parsed.episode_title for facts in group.files):
            return []
        found: dict[int, Guess] = {}
        for guess in ranked[:_SHOWN_GUESSES]:
            series = guess.anime.kind is TitleKind.SERIES
            show = self._show_of(conn, guess.anime, tmdb) if series else None
            if show is not None and show.id not in found and told_by_titles(group.files, show):
                said = (*guess.reasons, "Its episodes have the files' titles")
                found[show.id] = replace(guess, confidence=_BY_TITLES, reasons=said)
        return list(found.values()) if len(found) == 1 else []

    def _show_of(self, conn: sqlite3.Connection, anime: Anime, tmdb: Tmdb) -> Show | None:
        """The show TMDB has for a series, with its lists; None when it has none."""
        if anime.tmdb is not None:
            media, number = anime.tmdb
            return self._show(conn, tmdb, number) if media == "tv" else None
        hit = _find(tmdb, anime, "tv")
        return self._show(conn, tmdb, hit.id) if hit is not None else None

    def _by_folder_alone(
        self, group: Group, ranked: list[Guess], tmdb: Tmdb | None
    ) -> tuple[Group, list[Guess]]:
        """A part of a show nothing is surely called as, by its folder's name alone: the folder
        above it may be no show's ("Kids\\02 - Naruto\\05", "Kids\\86\\05")."""
        if group.season_name is None:
            return group, ranked
        alone = replace(group, query=group.season_name, season_name=None)
        again = self._look_up(alone, tmdb)
        return (alone, again) if sure_of(alone, again) is not None else (group, ranked)

    def _as_a_part(
        self, conn: sqlite3.Connection, group: Group, ranked: list[Guess], tmdb: Tmdb
    ) -> tuple[Group, list[Guess]]:
        """Episodes in a folder no anime is surely called as, in another's ("Pokemon\\Kanto\\05"):
        they may be a part of that show, by a name nobody lists. The show is sure when the files
        say they're its own (`_of_its_own`), and else one more guess for the owner."""
        show_name, part_name = group.inside or "", group.query
        files = tuple(
            replace(
                facts,
                parsed=replace(
                    facts.parsed, folder_title=show_name, season_name=part_name, inside=None
                ),
            )
            for facts in group.files
        )
        part = Group(show_name, group.year, False, files, season_name=part_name)
        found = self._look_up(part, tmdb)
        best = sure_of(part, found)
        if best is None or best.anime.kind is not TitleKind.SERIES:
            return group, ranked
        hit = _find(tmdb, best.anime, "tv")
        show = self._show(conn, tmdb, hit.id) if hit is not None else None
        other = any(  # an anime that isn't the show's may be called so
            each.anime.id != best.anime.id and not _starts_with(each.anime.title, best.anime)
            for each in ranked[:1]
        )
        if show is not None and _of_its_own(conn, part, show, tmdb.season_names(show.id), other):
            return part, found
        most = ranked[0].confidence if ranked else SURE  # its own name says more
        return group, merged(ranked, less_sure(found, most))

    def _after_its_show(
        self, conn: sqlite3.Connection, group: Group, tmdb: Tmdb
    ) -> tuple[Group, list[Guess]] | None:
        """A file nothing is called as that is an episode or a special, by its own title, of the
        show its name starts with: "Pokemon.Mewtwo.Returns.2000.DVDRip"."""
        whole = whole_name(group, group.files[0].parsed)
        seen: set[int] = set()
        for name in shows_named_first(whole):
            for hit in tmdb.search("tv", name)[:_SHOWS_HITS]:
                named = after_name(whole, hit.title)
                if not named or not hit.animation or hit.id in seen:
                    continue
                seen.add(hit.id)
                series = as_a_shows(group, hit.title)
                show = self._show(conn, tmdb, hit.id)
                if show is None or not _lists(show, series.files):
                    continue
                ranked = self._look_up(any_length(series), tmdb)  # its title says which it is
                if sure_of(series, ranked) is not None:
                    return series, ranked
        return None

    def _by_its_list(
        self, conn: sqlite3.Connection, group: Group, ranked: list[Guess], tmdb: Tmdb
    ) -> list[Guess]:
        """The guesses for specials with names of their own, the series first that they're named
        for when its list on TMDB has any of them: an OVA can have the same name ("Pokemon" is
        what some call Pokémon Origins)."""
        best = sure_of(group, ranked)
        own = [facts.parsed.episode_title for facts in group.files if facts.parsed.episode_title]
        if not own or (best is not None and best.anime.kind is TitleKind.SERIES):
            return ranked
        for guess in ranked:
            if guess.anime.kind is not TitleKind.SERIES or guess.alike < _ITS_NAME:
                continue
            hit = _find(tmdb, guess.anime, "tv")
            show = self._show(conn, tmdb, hit.id) if hit is not None else None
            if show is None:
                continue
            listed = Listed(show.season(0), (show.title, show.original_title))
            if any(listed.named(title, special=True) for title in own):
                said = (*guess.reasons, "TMDB lists its specials")
                others = [each for each in ranked if each is not guess]
                return [
                    replace(guess, confidence=max(guess.confidence, _LISTED), reasons=said),
                    *(replace(e, confidence=min(e.confidence, SURE - 1)) for e in others),
                ]
        return ranked

    def _in_parts(self, group: Group, tmdb: Tmdb | None) -> tuple[Group, list[Guess]] | None:
        """A film's or an OVA's parts that nothing is called as, which are a short series'
        episodes (core/identify.py's `in_parts`): "Golden Boy - Part 2". Not while a film has that
        name too, and of that year when the files give one, unless they say they're no film's."""
        if (series := in_parts(group)) is None:
            return None
        ranked = self._look_up(series, tmdb)
        best = sure_of(series, ranked)
        if best is None or not are_all_of(series, best.anime):
            return None
        for each in self._anilist.search(series.query, _HITS) if group.movie else []:
            film = each.kind is TitleKind.MOVIE
            named = any(after_name(title, series.query) == "" for title in each.titles)
            if film and named and (None in (series.year, each.year) or series.year == each.year):
                return None
        return series, ranked

    def _pieces_together(
        self,
        conn: sqlite3.Connection,
        found: list[tuple[Group, list[Guess]]],
        tmdb: Tmdb | None,
        missed: _Missed,
    ) -> list[tuple[Group, list[Guess]]]:
        """What was found, with the films nothing was sure of that are named for one story and a
        piece of it each ("Pokemon - The Legend of Thunder - Part 1" to "Part 3") looked up as
        one. A film's parts can be films of their own, so that's tried first."""
        stories: dict[tuple[PurePath, str], list[tuple[Group, str]]] = defaultdict(list)
        for group, ranked in found:
            cut = last_piece(group.query) if group.movie else None
            if cut and cut[0] and sure_of(group, ranked) is None:
                stories[(group.files[0].path.parent, normalize(cut[0]))].append((group, cut[0]))
        for held in stories.values():
            files = [facts for group, _ in held for facts in group.files]
            if len({facts.parsed.piece for facts in files} - {None}) < 2:
                continue
            first, name = held[0]
            aka = tuple(
                way[0] for group, _ in held for each in group.aka if (way := last_piece(each))
            )
            whole = replace(first, query=name, files=tuple(files), aka=aka)
            parts = [group for group, _ in held]
            others = [each for each in found if not any(each[0] is part for part in parts)]
            try:
                together, ranked = self._identified(conn, whole, tmdb)
            except WebError as error:
                missed.add(whole, [], error)
                found = others
                continue
            if sure_of(together, ranked) is not None:
                found = [*others, (together, ranked)]
        return found

    def _show(self, conn: sqlite3.Connection, tmdb: Tmdb, show_id: int) -> Show | None:
        """A show's list: as the library has it, or else as TMDB does."""
        if show_id not in self._shows:
            row = conn.execute(
                "SELECT id FROM titles WHERE tmdb_type = 'tv' AND tmdb_id = ?", (show_id,)
            ).fetchone()
            self._shows[show_id] = show_of(conn, row["id"]) if row else tmdb.show(show_id)
        return self._shows[show_id]

    def _as_a_season(self, conn: sqlite3.Connection, group: Group, tmdb: Tmdb) -> Group | None:
        """A group as the season its name gives by the season's own: the show is the one on TMDB
        whose folder its folder is in, or whose name its own starts with, and the season the one
        TMDB calls so. None when there's no such show, or it has no such season with the files'
        numbers."""
        for name in [group.inside] if group.inside else shows_named_first(group.query):
            hits = [hit for hit in tmdb.search("tv", name)[:_SHOWS_HITS] if hit.animation]
            for hit in sorted(hits, key=lambda hit: len(hit.title), reverse=True):
                shows = (hit.title, hit.original_title)
                said = season_words(group, *shows)
                number = season_called(said, tmdb.season_names(hit.id), *shows) if said else None
                show = self._show(conn, tmdb, hit.id) if number else None
                if said and number and show is not None:
                    season = _as_called(conn, group, show, number, said, hit.title)
                    if season is not None:
                        return season
        return None

    def _look_up(self, group: Group, tmdb: Tmdb | None = None, *, hits: int = _HITS) -> list[Guess]:
        """AniList's entries for a group, as guesses. A film is looked for among its series'
        films first, one answer for all of them, which leaves some out: it's one of them only by
        its own name, or by its count and year. Then by its own names, the other ways they read
        after its first (core/identify.py's `searches`), as a series is, until one is sure. When
        nothing at all is found, the name may be one AniList writes otherwise ("Dragonball GT"):
        what its first word finds says how ("Dragon Ball"), and the name is asked for that way.
        Or the show it starts with is a guess at least ("Pokemon Kanto").
        While nothing is sure still, TMDB is asked too (`_through_tmdb`). `hits` is how many
        entries a search brings."""
        series = films_of(group)
        films = self._anilist.films(series) if series else []
        entries: dict[int, Anime] = {}
        ranked = guesses(group, [], films)
        if sure_of(group, ranked) is not None:
            return ranked
        for text in searches(group):
            for entry in self._anilist.search(text, hits):
                entries.setdefault(entry.id, entry)
            ranked = guesses(group, list(entries.values()), films)
            if sure_of(group, ranked) is not None:
                return ranked
        first, *rest = group.query.split()
        begun = self._anilist.search(first) if rest and not ranked else []
        if again := respelled(group.query, begun):
            ranked = guesses(group, self._anilist.search(again))
        if tmdb is not None and sure_of(group, ranked) is None:
            known = [*entries.values(), *films]
            ranked = merged(ranked, self._through_tmdb(group, tmdb, known))
        if not ranked:
            starts = [each for each in begun if _starts_with(group.query, each)]
            ranked = less_sure(guesses(group, starts), SURE)
        return ranked

    def _through_tmdb(self, group: Group, tmdb: Tmdb, known: Sequence[Anime]) -> list[Guess]:
        """Guesses from what TMDB finds by a group's name, which AniList's search didn't: TMDB
        knows names in more languages and spellings. Each show or film that fits the files well
        enough (by its own names, or else by the other names TMDB knows it by) is asked of AniList
        by TMDB's names for it, unless it's among the entries `known` already, and AniList's
        entries are guesses no surer than that fit; when none of them is that show or film or goes
        by its name, AniList doesn't list it, and an animated one is a guess of TMDB's own
        (core/identify.py's `tmdb_alone`)."""
        media: tuple[Literal["tv", "movie"], ...] = ("movie",) if group.movie else ("tv",)
        if all(facts.parsed.kind is Kind.SPECIAL for facts in group.files):
            media = ("tv", "movie")  # TMDB has a special as its show's, or as a film
        found: list[Guess] = []
        for text in names(group)[:_TMDB_TRIES]:
            for kind in media:
                for rank, hit in enumerate(tmdb.search(kind, text)[:_TMDB_HITS]):
                    fit = tmdb_fit(group, hit, rank)
                    others: list[str] = []
                    if fit < SURE and rank == 0:  # the name may be one of its others
                        others = tmdb.alternative_titles(hit.media, hit.id)
                        fit = tmdb_fit(group, hit, rank, others)
                    if fit < _TMDB_FIT:
                        continue
                    if itself := [each for each in known if pick_tmdb(each, [hit])]:
                        found = merged(found, through_tmdb(group, hit, fit, itself))
                        if sure_of(group, found) is not None:
                            return found
                        continue
                    entries: dict[int, Anime] = {}
                    for name in names_on_anilist(hit):
                        for entry in self._anilist.search(name):
                            entries.setdefault(entry.id, entry)
                        found = merged(found, through_tmdb(group, hit, fit, [*entries.values()]))
                        if sure_of(group, found) is not None:
                            return found
                    listed = list(entries.values())
                    found = merged(found, tmdb_alone(group, hit, fit, listed, others))
                    if sure_of(group, found) is not None:
                        return found
        return found

    def choose(
        self,
        conn: sqlite3.Connection,
        file_id: int,
        chosen: int | TmdbRef,
        as_kind: Kind,
        *,
        also: Sequence[int] = (),
        episode: int | None = None,
        season: int | None = None,
        last: int | None = None,
        part: int | None = None,
        other: int | None = None,
        extra: bool = False,
    ) -> int:
        """The owner's choice: this file, and the others that are the same anime (`also`), are
        this AniList entry (`chosen`, its number) or this show or film only TMDB knows (TMDB's
        kind and number), as episodes, a film, or specials. `episode` is the file's number when
        its name has none Kura can use, and `season` the season the owner says it's in: then the
        file goes there, among the title's seasons (`_in_season`), and so do those of `also` whose
        names say no season of their own, each by its own number. It's pinned, so no rescan undoes
        it. Returns how many files it placed; one of `also` that Kura can't place keeps waiting. A
        special Kura can't number still belongs to its show (an extra, say).

        Picked from the show's own list, the file can hold more or less than one episode: `last`
        is the last of several that follow `episode`, and `part` which piece of its one episode it
        is, with `other` the file that holds the other piece of two. `extra` says a special is
        none of the show's list, whatever its name says.

        Raises UnplacedError when the file is an episode Kura can't place, LookupError when AniList
        or TMDB has no such entry (or TMDB has no key), and WebError when a service can't be asked
        right now.
        """
        if part not in (1, 2) or other == file_id:
            other = None  # the other piece of two
        ids = [file_id, *(another for another in also if another not in (file_id, other))]
        kinds = dict.fromkeys(ids, as_kind)
        said = _Said(last, part, other, extra)
        return self._place(
            conn, file_id, chosen, kinds, episode, season, alike=True, said=said
        ).placed

    def look(
        self,
        conn: sqlite3.Connection,
        file_id: int,
        chosen: int | TmdbRef,
        as_kind: Kind,
        *,
        also: Sequence[int] = (),
    ) -> Listing:
        """A guess's show as its own list has it, for the owner to pick the file's episode from:
        every episode and special, which of them the library's other videos hold, and where this
        file is among them: where it sits, when it's matched to this very guess already, or else
        where `choose` would put it by its name, with the same `also`. Nothing is saved: a guess
        only looked at leaves no title behind. No list for a film, or an anime Kura has no list of.

        Raises LookupError and WebError as `choose` does."""
        row = conn.execute(
            """SELECT title_id, anilist_id, season, episode, episode_end, part FROM files
               WHERE id = ? AND gone_at IS NULL""",
            (file_id,),
        ).fetchone()
        seen = self._seen(conn, chosen) if row is not None and as_kind is not Kind.MOVIE else None
        show = seen[1].show if seen is not None else None
        if row is None or seen is None or show is None:
            return Listing((), frozenset(), frozenset(), None)
        entry, home = seen
        others = [
            spot
            for other, *spot in conn.execute(
                """SELECT id, season, episode, episode_end FROM files
                   WHERE title_id = ? AND gone_at IS NULL AND season IS NOT NULL
                     AND episode IS NOT NULL""",
                (home.title_id,),
            )
            if other != file_id
        ]
        covered = frozenset(
            (season, number)
            for season, first, end in others
            for number in range(first, (end or first) + 1)
        )
        today = self._now().date()
        upcoming = frozenset(
            (each.season, each.number) for each in show.episodes if not has_aired(show, each, today)
        )
        # Another anime the same show holds (a later series of a long one) is another choice.
        matched = row["anilist_id"] == (chosen if isinstance(chosen, int) else None)
        if row["title_id"] != home.title_id or not matched:
            at = self._by_its_name(conn, file_id, entry, home, as_kind, also)
            return Listing(show.episodes, covered, upcoming, at)
        at = None  # an extra of the show's is none of its list
        if row["season"] is not None and row["episode"] is not None:
            at = Spot(row["season"], row["episode"], row["episode_end"], row["part"])
        return Listing(show.episodes, covered, upcoming, at, sits=True)

    def _by_its_name(
        self,
        conn: sqlite3.Connection,
        file_id: int,
        entry: Anime,
        home: _Home,
        as_kind: Kind,
        also: Sequence[int],
    ) -> Spot | None:
        """Where the owner's choice would put a file by its name, with the others it's made
        for: none when its name doesn't say."""
        ids = [file_id, *(other for other in also if other != file_id)]
        kinds = dict.fromkeys(ids, as_kind)
        try:
            placing, _ = self._worked_out(conn, file_id, entry, home, kinds, None, None, alike=True)
        except UnplacedError:
            return None
        where = next((where for facts, where, _ in placing if facts.id == file_id), None)
        return Spot(where.season, where.episode, where.last) if where else None

    def rematch(
        self,
        conn: sqlite3.Connection,
        title_id: int,
        file_id: int,
        chosen: int | TmdbRef,
        as_kind: Kind,
        *,
        episode: int | None = None,
        season: int | None = None,
    ) -> Placed:
        """The owner's new match for a whole title, chosen for one of its files (`file_id`, its
        first episode as kura/review.py shows it): every file of the title is this AniList entry
        (or TMDB's show or film, as `choose` takes it).
        The files of that file's kind become `as_kind`; the others keep theirs, so a series'
        specials stay specials. A file that doesn't fit the entry waits for the owner. `episode`
        and `season` are that one file's, as `choose` takes them: the others go by their names.

        Raises LookupError when the file isn't the title's, and otherwise as `choose` does.
        """
        rows = conn.execute(
            """SELECT f.id, f.season, t.kind FROM files AS f
               JOIN titles AS t ON t.id = f.title_id
               WHERE f.title_id = ? AND f.gone_at IS NULL""",
            (title_id,),
        ).fetchall()
        now = {row["id"]: _kind_of(row) for row in rows}
        if file_id not in now:
            raise LookupError("That file isn't one of the title's.")
        shown = now[file_id]
        kept = {other for other, kind in now.items() if kind is not shown}
        kinds = {file_id: as_kind} | {
            other: kind if other in kept else as_kind for other, kind in now.items()
        }
        return self._place(conn, file_id, chosen, kinds, episode, season, kept=kept)

    def _place(
        self,
        conn: sqlite3.Connection,
        file_id: int,
        chosen: int | TmdbRef,
        kinds: dict[int, Kind],
        episode: int | None,
        season: int | None,
        *,
        kept: Collection[int] = (),
        alike: bool = False,
        said: _Said | None = None,
    ) -> Placed:
        """Places the files (`kinds`, the owner's file first) in the entry chosen, pinned, as
        `_worked_out` says, with what else the owner `said` of their file: its piece, and the file
        that holds its other one, which goes where it does."""
        said = said or _Said()
        entry, home = self._chosen(conn, chosen)
        placing, unfit = self._worked_out(
            conn, file_id, entry, home, kinds, episode, season, kept=kept, alike=alike, said=said
        )
        own = next((where for facts, where, _ in placing if facts.id == file_id), None)
        pieces: dict[int, int] = {}
        if own is not None and said.part is not None:  # a piece is one of an episode's
            pieces[file_id] = said.part
            if said.other is not None and (others := _facts(conn, [said.other])):
                placing.append((others[0], own, kinds[file_id]))
                pieces[said.other] = 3 - said.part
        stamp = self._now().isoformat()
        with conn:
            for facts, where, as_kind in placing:
                conn.execute(
                    """UPDATE files SET title_id = ?, anilist_id = ?, season = ?, episode = ?,
                              episode_end = ?, part = ?, matched = 'sure', confidence = 100,
                              pinned = 1, identified_at = ?
                       WHERE id = ?""",
                    (
                        home.title_id,
                        entry.anilist_id,
                        where.season if where else (0 if as_kind is Kind.SPECIAL else None),
                        where.episode if where else None,
                        where.last if where else None,
                        pieces.get(facts.id),
                        stamp,
                        facts.id,
                    ),
                )
            for unplaced in unfit:  # one placed before (in a title changed whole) waits now
                conn.execute(
                    """UPDATE files SET title_id = NULL, season = NULL, episode = NULL,
                              episode_end = NULL, part = NULL, matched = 'unsure', pinned = 0,
                              identified_at = ?
                       WHERE id = ? AND matched = 'sure'""",
                    (stamp, unplaced),
                )
        return Placed(len(placing), len(unfit))

    def _worked_out(
        self,
        conn: sqlite3.Connection,
        file_id: int,
        entry: Anime,
        home: _Home,
        kinds: dict[int, Kind],
        episode: int | None,
        season: int | None,
        *,
        kept: Collection[int] = (),
        alike: bool = False,
        said: _Said | None = None,
    ) -> tuple[list[tuple[FileFacts, Placement | None, Kind]], list[int]]:
        """Where the files (`kinds`, the owner's file first) go in the entry chosen, each with its
        kind, and those that don't fit it; nothing is written. An episode Kura can't place keeps
        waiting, or waits now; so does a file that keeps its own kind (`kept`, in a whole title's
        change) and doesn't fit. With `alike`, the others are files that only look the same: those
        that can't be the entry chosen (`_going_along`), or that Kura can't place surely, keep
        waiting. The season the owner gives goes for those whose names say none of their own, and
        the number for the other pieces of a special. What they `said` of their file counts over
        its name: the last of the episodes it holds, or that it's an extra, none of the list."""
        said = said or _Said()
        film = home.film or entry.kind is TitleKind.MOVIE or kinds[file_id] is Kind.MOVIE
        files = [_as_chosen(facts, entry, kinds[facts.id]) for facts in _facts(conn, list(kinds))]
        if alike:
            files = _going_along(files, file_id, entry, home, film=film)
        first = next((facts.parsed for facts in files if facts.id == file_id), None)
        if episode is not None:
            files = [
                _numbered(facts, episode, kinds[file_id], said.last)
                if facts.id == file_id
                else facts
                for facts in files
            ]
        read, by_names = {facts.id: facts for facts in files}, Told({})
        lost, clashing = set[int](), set[int]()
        if not film:
            in_seasons, lost = self._in_their_seasons(conn, files, entry, home)
            read = {facts.id: facts for facts in in_seasons}
            by_names = _places(conn, in_seasons, entry, home, lost)
            if alike:
                clashing = _clashes(in_seasons, by_names, home.show)
        seasons = {
            facts.id: _season_told(facts, file_id, kinds[facts.id], season, alike=alike)
            for facts in files
        }
        numbers = {at: read[at].parsed.episode for at, told in seasons.items() if told is not None}
        together = {number for number in numbers.values() if number is not None}
        placing: list[tuple[FileFacts, Placement | None, Kind]] = []
        unfit: list[int] = []
        for facts in files:
            as_kind, its, own = kinds[facts.id], read[facts.id], facts.id == file_id
            numbered = own and episode is not None
            if episode is not None and alike and not own and facts.id not in by_names.titled:
                numbered = first is not None and pieces_of_one(first, facts.parsed)
                its = _numbered(its, episode, as_kind) if numbered else its
            parsed = its.parsed
            told = seasons[facts.id]
            if film or (facts.id in clashing and not own) or (own and said.extra):
                where = None
            elif told is not None:
                where = _in_season(parsed, entry, home, told, together)
            elif numbered and home.show is None:  # AniList's own number, whatever its season
                counted = replace(parsed, season=None, folder_season=None)
                where = _by_anilist_number(counted, entry, chosen=True)
            elif numbered and facts.id in lost:
                where = None
            elif numbered:
                where = _placement(parsed, entry, home, facts.minutes)
            else:
                where = by_names.places[facts.id]
            has_to_fit = as_kind is Kind.EPISODE or facts.id in kept or (alike and not own)
            if where is None and has_to_fit and not film:
                if own:
                    unsaid, keyless = facts.id in lost, self._tmdb() is None
                    raise UnplacedError(
                        _which_on_anilist(entry, parsed, told, unsaid=unsaid, keyless=keyless)
                        if home.show is None
                        else _which_episode(home.show, parsed.episode, told, unsaid=unsaid)
                    )
                unfit.append(facts.id)
                continue
            placing.append((facts, where, as_kind))
        return placing, unfit

    def _in_their_seasons(
        self, conn: sqlite3.Connection, files: list[FileFacts], entry: Anime, home: _Home
    ) -> tuple[list[FileFacts], set[int]]:
        """Files the owner chose a show for, read as a scan reads them: in the season their names
        or folders call by its own name ("Orange Islands"). And those of them whose numbers don't
        say where in the show they are, unless the entry is a later part of it, where they count
        from its first."""
        show = home.show
        if home.specials:
            return files, set()
        tmdb = self._tmdb()
        names = tmdb.season_names(show.id) if tmdb is not None and show is not None else {}
        read = {facts.id: facts for facts in files}
        lost: set[int] = set()
        for whole in group_files(files):
            for group in _by_their_folders(whole, show, names):
                if (season := _as_its_season(conn, group, show, names)) is not None:
                    read |= {facts.id: facts for facts in season.files}
                elif a_part_of(group, entry) and _begins_with(entry, show):
                    lost |= _not_counted_on(conn, group, entry, show, names)
        return list(read.values()), lost

    def _chosen(self, conn: sqlite3.Connection, chosen: int | TmdbRef) -> tuple[Anime, _Home]:
        """The entry the owner chose, and its title, made or refreshed: an AniList entry by its
        number, or a show or film only TMDB knows, by TMDB's kind and number. Raises LookupError
        when there's no such entry, or no TMDB key to look one up with."""
        tmdb = self._tmdb()
        if isinstance(chosen, int):
            entry = self._anilist.entry(chosen)
            if entry is None:
                raise LookupError(f"AniList has no entry {chosen}.")
            return entry, replace(self._title_for(conn, entry, tmdb), chosen=True)
        if tmdb is None:
            raise LookupError("TMDB isn't connected: add your key in Settings to choose this.")
        media, number = chosen
        if media == "movie":
            film = tmdb.film(number)
            if film is None:
                raise LookupError("TMDB doesn't have that film any more.")
            names = (film.title, film.original_title)
            entry = tmdb_only(media, number, names, film.released, film.poster, film.minutes)
            saved = save_film(conn, film, TitleKind.MOVIE, None, self._now())
            return entry, _Home(saved, film=True)
        show = tmdb.show(number)
        if show is None:
            raise LookupError("TMDB doesn't have that show any more.")
        names = (show.title, show.original_title)
        entry = tmdb_only(media, number, names, show.first_aired, show.poster)
        return entry, _Home(save_show(conn, show, TitleKind.SERIES, None, self._now()), show)

    def _seen(self, conn: sqlite3.Connection, chosen: int | TmdbRef) -> tuple[Anime, _Home] | None:
        """The entry a guess is, and where its files would go, as `_chosen` finds them, with
        nothing saved: the library's title when it has one, or the show as TMDB has it (title 0:
        the library holds none of it yet). None for a film, and for an anime Kura would only know
        from AniList's count. Raises LookupError as `_chosen` does."""
        tmdb = self._tmdb()
        if isinstance(chosen, int):
            entry = self._anilist.entry(chosen)
            if entry is None:
                raise LookupError(f"AniList has no entry {chosen}.")
            home = self._seen_home(conn, entry, tmdb)
            return (entry, replace(home, chosen=True)) if home and not home.film else None
        if tmdb is None:
            raise LookupError("TMDB isn't connected: add your key in Settings to choose this.")
        media, number = chosen
        if media == "movie":
            return None
        home = self._seen_show(conn, tmdb, number)
        if home is None or home.show is None:
            raise LookupError("TMDB doesn't have that show any more.")
        names = (home.show.title, home.show.original_title)
        return tmdb_only(media, number, names, home.show.first_aired, home.show.poster), home

    def _seen_home(self, conn: sqlite3.Connection, entry: Anime, tmdb: Tmdb | None) -> _Home | None:
        """Where an AniList entry's files would go, as `_title_for` finds it, nothing saved."""
        if tmdb is None:
            return _known_home(conn, entry) or _held_from_anilist(conn, entry)
        if entry.kind in (TitleKind.OVA, TitleKind.SPECIAL):
            parent = _parent_show(conn, entry)
            if parent is not None:
                return parent
        hit = self._on_tmdb(conn, tmdb, entry)
        if hit is not None and hit.media == "movie":
            return _Home(0, film=True)
        found = self._seen_show(conn, tmdb, hit.id) if hit is not None else None
        return found or _held_from_anilist(conn, entry)

    def _seen_show(self, conn: sqlite3.Connection, tmdb: Tmdb, number: int) -> _Home | None:
        """A TMDB show as the library has it, or as TMDB does when its list there is due again
        (as `_tmdb_title` asks then) or the library holds none of it."""
        row = conn.execute(
            "SELECT * FROM titles WHERE tmdb_type = 'tv' AND tmdb_id = ?", (number,)
        ).fetchone()
        if row is not None and not due(row, self._now()):
            return _Home(row["id"], show_of(conn, row["id"]))
        found = tmdb.show(number)
        return _Home(row["id"] if row is not None else 0, found) if found is not None else None

    def keep(self, conn: sqlite3.Connection, file_id: int) -> bool:
        """The owner says a video's match is right as it is: it stays where it is, pinned as
        their own choice, so no rescan undoes it. False when the library holds no such video with
        a match."""
        with conn:
            kept = conn.execute(
                """UPDATE files SET matched = 'sure', confidence = 100, pinned = 1,
                          identified_at = ?
                   WHERE id = ? AND title_id IS NOT NULL AND gone_at IS NULL""",
                (self._now().isoformat(), file_id),
            ).rowcount
        return kept == 1

    def ignore(self, conn: sqlite3.Connection, file_id: int) -> None:
        """The owner says it isn't anime: Kura leaves it out, and no rescan asks again."""
        with conn:
            conn.execute(
                """UPDATE files SET title_id = NULL, season = NULL, episode = NULL,
                          episode_end = NULL, part = NULL, matched = 'ignored', pinned = 1,
                          identified_at = ?
                   WHERE id = ?""",
                (self._now().isoformat(), file_id),
            )

    def unignore(self, conn: sqlite3.Connection, file_id: int) -> None:
        """The owner takes back "not anime": the file waits for a match again, and the next scan
        looks it up afresh."""
        with conn:
            conn.execute(
                """UPDATE files SET matched = 'none', pinned = 0, identified_at = NULL
                   WHERE id = ? AND matched = 'ignored'""",
                (file_id,),
            )

    def search(
        self, conn: sqlite3.Connection, file_id: int, text: str, kind: Kind | None = None
    ) -> list[Guess]:
        """What there is by a name the owner typed, for them to pick from: all that AniList finds,
        however little it's like the file, scored as what they say the file is (`kind`). A year
        after the name is read as one too ("Akira 1988"). While none is sure, the name is looked
        up as a file's is, TMDB asked too, and as one of its show's seasons ("Pokemon Orange
        Islands", or "Orange Islands" for a file in Pokemon's folder). With TMDB away, what
        AniList has is all there is."""
        facts, typed = _facts(conn, [file_id]), text.strip()
        if not facts or not typed:
            return []
        if kind is not None:
            facts = [replace(each, parsed=replace(each.parsed, kind=kind)) for each in facts]
        parsed, tmdb = facts[0].parsed, self._tmdb()
        inside = next((group.inside for group in group_files(facts)), None)
        movie = parsed.kind is Kind.MOVIE
        group = Group(typed, parsed.year, movie, tuple(facts), inside=inside, dated=parsed.dated)
        found = self._called(group)
        name, year = with_year(typed)
        if year is not None:
            group = replace(group, query=name, year=year, aka=(typed,))
            found = merged(found, self._called(group))
        if sure_of(group, found) is not None:
            return found
        try:
            return self._searched(conn, group, found, tmdb)
        except WebError as error:
            log.warning("%s couldn't be asked about %s: %s", error.service, typed, error)
            return self._searched(conn, group, found, None)

    def _searched(
        self, conn: sqlite3.Connection, group: Group, found: list[Guess], tmdb: Tmdb | None
    ) -> list[Guess]:
        """What `search` found, with what a name's lookup brings besides."""
        found = merged(found, self._look_up(group, tmdb, hits=_TYPED_HITS))
        if tmdb is not None and not group.movie and sure_of(group, found) is None:
            season = self._as_a_season(conn, group, tmdb)
            found = merged(found, self._look_up(season, tmdb)) if season else found
        return found

    def _called(self, group: Group) -> list[Guess]:
        """AniList's entries by exactly a group's name, all of them guesses; for a film every
        film it finds by it too, as a series' films are more than one search brings."""
        entries = self._anilist.search(group.query, _TYPED_HITS)
        films = self._anilist.films(group.query) if group.movie else []
        return guesses(group, entries, films, least=0)

    def _choose_again(self, conn: sqlite3.Connection) -> None:
        """The owner's choices made before Kura had TMDB's lists, placed again by them (see
        identify_again), with the same anime and kind, and the numbers and the piece they gave
        where its name says otherwise. One that doesn't fit them waits for the owner again."""
        rows = conn.execute(
            """SELECT f.id, f.path, f.duration, f.anilist_id, f.season, f.episode,
                      f.episode_end, f.part, t.kind
               FROM files AS f JOIN titles AS t ON t.id = f.title_id
               WHERE f.pinned = 1 AND f.identified_at IS NULL AND f.matched = 'sure'
                 AND f.gone_at IS NULL AND f.anilist_id IS NOT NULL"""
        ).fetchall()
        for row in rows:
            kind = _kind_of(row)
            named = _known(row).parsed
            theirs = (row["episode"], row["episode_end"]) != (named.episode, named.episode_end)
            try:
                self.choose(
                    conn,
                    row["id"],
                    row["anilist_id"],
                    kind,
                    episode=row["episode"] if theirs else None,
                    last=row["episode_end"] if theirs else None,
                    part=row["part"],
                )
            except UnplacedError, LookupError:
                with conn:
                    conn.execute(
                        """UPDATE files SET title_id = NULL, season = NULL, episode = NULL,
                                  episode_end = NULL, part = NULL, matched = 'unsure', pinned = 0,
                                  identified_at = ?
                           WHERE id = ?""",
                        (self._now().isoformat(), row["id"]),
                    )

    def _link_unlinked(self, conn: sqlite3.Connection) -> None:
        """The entries files are matched to that Kura has no links of (matched before it kept
        how AniList relates them), linked now so their franchises form. An entry related to no
        other anime is asked about again, from the cache while that lasts."""
        rows = conn.execute(
            """SELECT DISTINCT anilist_id FROM files
               WHERE anilist_id IS NOT NULL AND gone_at IS NULL
                 AND anilist_id NOT IN (SELECT anilist_id FROM anilist_links)"""
        ).fetchall()
        for row in rows:
            if entry := self._anilist.entry(row["anilist_id"]):
                save_links(conn, entry)

    def _tmdb(self) -> Tmdb | None:
        key = credentials.load(self._paths, "tmdb")
        return Tmdb(key, self._transport, cache=self._cache) if key else None

    def _settle(
        self,
        conn: sqlite3.Connection,
        group: Group,
        ranked: list[Guess],
        tmdb: Tmdb | None,
        missed: _Missed,
    ) -> tuple[int, int]:
        """Matches one group's files, or leaves them for the owner. Returns (sure, unsure). A
        special that can't be looked up by its own name just now holds up none of the others: it's
        `missed` alone."""
        best = sure_of(group, ranked)
        home: _Home | None = None
        if best is not None:
            with suppress(LookupError):  # TMDB lost the show or film only it knew
                home = self._title_for(conn, best.anime, tmdb)
        if best is None or home is None:
            return self._write(conn, group, ranked, self._by_own_names(conn, group, None, {}, tmdb))
        entry = best.anime
        if home.film or entry.kind is TitleKind.MOVIE:  # a file is the whole title, or a part of it
            settled = {facts.id: _Settled(best, home, ranked) for facts in group.files}
            return self._write(conn, group, ranked, settled)
        lost: set[int] = set()  # episodes of a part of the show, and nothing says which part
        if home.show is None or not home.specials:
            names = tmdb.season_names(home.show.id) if tmdb and home.show else {}
            parts = _by_their_folders(group, home.show, names)
            if len(parts) > 1:
                settled_apart = [self._settle(conn, part, ranked, tmdb, missed) for part in parts]
                return sum(sure for sure, _ in settled_apart), sum(
                    not_ for _, not_ in settled_apart
                )
            [group] = parts
            if (season := _as_its_season(conn, group, home.show, names)) is not None:
                group = season
            elif a_part_of(group, entry):
                if apart := self._by_part_name(group, entry, tmdb):
                    return self._settle(conn, *apart, tmdb, missed)
                if _begins_with(entry, home.show):
                    lost = _not_counted_on(conn, group, entry, home.show, names)
        told = _places(conn, group.files, entry, home, lost)
        clashing = _clashes(group.files, told, home.show)
        settled = {
            facts.id: _Settled(best, home, ranked, where)
            for facts in group.files
            if (where := told.places[facts.id]) is not None and facts.id not in clashing
        }
        asked = [
            facts
            for facts in group.files
            if facts.id not in clashing and (facts.id not in settled or facts.id in told.doubtful)
        ]
        specials = replace(group, files=tuple(asked))
        try:
            settled |= self._by_own_names(conn, specials, entry, settled, tmdb)
        except WebError as error:
            missed.add(specials, ranked, error)
            group = replace(group, files=tuple(f for f in group.files if f not in asked))
        return self._write(conn, group, ranked, settled)

    def _write(
        self,
        conn: sqlite3.Connection,
        group: Group,
        ranked: list[Guess],
        settled: Mapping[int, _Settled],
    ) -> tuple[int, int]:
        """A group's files put where they go (`settled`, by their id), and the rest left for the
        owner with the group's guesses. Returns (sure, unsure)."""
        stamp = self._now().isoformat()
        with conn:
            for facts in group.files:
                if found := settled.get(facts.id):
                    _place(conn, facts, found, stamp)
                else:
                    _mark_unsure(conn, [facts], ranked, stamp)
        sure = sum(facts.id in settled for facts in group.files)
        return sure, len(group.files) - sure

    def _by_part_name(
        self, group: Group, show: Anime, tmdb: Tmdb | None
    ) -> tuple[Group, list[Guess]] | None:
        """A folder listed among a show's parts that is an anime of its own ("Naruto\\02 -
        Shippuden"), with its guesses. None when it's the show's."""
        if group.season_name is None:
            return None
        named = f"{group.query}: {group.season_name}"
        apart = replace(group, query=named, season_name=None)
        ranked = self._look_up(apart, tmdb)
        best = sure_of(apart, ranked)
        return (apart, ranked) if best is not None and best.anime.id != show.id else None

    def _by_own_names(
        self,
        conn: sqlite3.Connection,
        group: Group,
        series: Anime | None,
        settled: Mapping[int, _Settled],
        tmdb: Tmdb | None,
    ) -> dict[int, _Settled]:
        """A series' specials (`group`) its list doesn't name the way the files do ("Special 05
        (GT) - A Hero's Legacy"), each looked up by its own name: the OVA, special or film that
        AniList (or TMDB) knows it as, sure, and where that goes (its show's specials, by the day
        it aired, or a title of its own). A number after the name ("… Part 2", "… Special 2") is
        first read as the name's, then as a piece of it or the one of its episodes the file is.
        One that lands where another file is already (`settled`) stays with neither."""
        found: dict[int, _Settled] = {}
        for numbered in (False, True):
            named: dict[str, list[FileFacts]] = defaultdict(list)
            for facts in group.files:
                if facts.id not in found and (read := _by_own_name(facts, numbered=numbered)):
                    named[normalize(read.parsed.episode_title or "")].append(read)
            for held in named.values():
                found |= self._own_name(conn, group, held, series, tmdb)
        spots: dict[tuple[int, int, int], set[str]] = defaultdict(set)
        for file_id, its in (dict(settled) | found).items():
            if its.where is not None:
                spot = (its.home.title_id, its.where.season, its.where.episode)
                spots[spot].add(its.best.anime.title if file_id in found else "")
        return {
            file_id: its
            for file_id, its in found.items()
            if its.where is None
            or len(spots[(its.home.title_id, its.where.season, its.where.episode)]) == 1
        }

    def _own_name(
        self,
        conn: sqlite3.Connection,
        group: Group,
        held: Sequence[FileFacts],
        series: Anime | None,
        tmdb: Tmdb | None,
    ) -> dict[int, _Settled]:
        """The files of one special, looked up by its own name, read as the series' ("Dragon
        Ball Z: A Hero's Legacy"): a one-off, whole or in pieces, a film kept with the specials,
        or one of several episodes the files number. Which of several a file without a number is,
        its name doesn't say."""
        title = held[0].parsed.episode_title
        years = (facts.parsed.dated or facts.parsed.year for facts in held)
        year = next((year for year in years if year), None)
        named = Group(f"{group.query}: {title}", year, False, tuple(held), group.query)
        ranked = self._look_up(named, tmdb)
        best = sure_of(named, ranked)
        if best is None and (named.minutes or 0) >= FILM_LENGTH:
            film = replace(named, movie=True)
            ranked = self._look_up(film, tmdb)
            best = sure_of(film, ranked)
        if best is None or best.anime.kind is TitleKind.SERIES:
            return {}
        try:
            home = self._title_for(conn, best.anime, tmdb)
        except LookupError:  # TMDB lost the show or film only it knew, since finding it
            return {}
        entry = best.anime
        if series is not None and entry.id == series.id:
            return {}
        if home.film or entry.kind is TitleKind.MOVIE:
            return {facts.id: _Settled(best, home, ranked) for facts in held}
        found: dict[int, _Settled] = {}
        for facts in held:
            parsed, number = facts.parsed, facts.parsed.episode
            if entry.episodes == 1:
                if number is not None and number > 1 and parsed.piece is None:
                    continue  # it has no second
                parsed = replace(parsed, episode=None)
            elif number is None:
                continue
            where = _placement(parsed, entry, home, facts.minutes)
            if where is not None:
                found[facts.id] = _Settled(best, home, ranked, where)
        return found

    def _title_for(self, conn: sqlite3.Connection, entry: Anime, tmdb: Tmdb | None) -> _Home:
        """The library's title for an AniList entry, made or refreshed, with its TMDB show.
        Without a key, an entry whose files already sit in a TMDB title joins them there. A show
        or film only TMDB knows is a title of TMDB's alone: LookupError when there's no key to
        ask TMDB with, or TMDB doesn't have it any more."""
        if entry.tmdb is not None:
            if tmdb is None:
                raise LookupError("TMDB isn't connected: add your key in Settings to choose this.")
            return self._tmdb_title(conn, entry, *entry.tmdb, tmdb)
        save_links(conn, entry)
        if tmdb is None:
            return _known_home(conn, entry) or self._anilist_title(conn, entry)
        if entry.kind in (TitleKind.OVA, TitleKind.SPECIAL):
            parent = _parent_show(conn, entry)
            if parent is not None:
                return parent  # the show's specials hold it, in season 0
        hit = self._on_tmdb(conn, tmdb, entry)
        if hit is not None:
            return self._tmdb_title(conn, entry, hit.media, hit.id, tmdb)
        return self._anilist_title(conn, entry)

    def _on_tmdb(self, conn: sqlite3.Connection, tmdb: Tmdb, entry: Anime) -> Hit | None:
        """The show or film TMDB has an AniList entry as, if it has it."""
        media = "movie" if entry.kind is TitleKind.MOVIE else "tv"
        hit = _find(tmdb, entry, media)
        if hit is None and media == "tv" and entry.kind is not TitleKind.SERIES:
            return _find(tmdb, entry, "movie")  # a one-off OVA is often a film on TMDB
        if hit is None and media == "tv":
            return self._goes_on_with(conn, tmdb, entry)
        return hit

    def _goes_on_with(self, conn: sqlite3.Connection, tmdb: Tmdb, entry: Anime) -> Hit | None:
        """The TMDB show a series goes on with, when TMDB has it as the show's later seasons and
        knows it by no name of its own: "Pokémon: Black & White" is Pokémon's from season 14 on.
        It's the show its name starts with, when that calls a season so, or lists an episode on
        the series' first day."""
        if entry.start is None:
            return None
        seen: set[int] = set()
        for name in shows_named_first(entry.title):
            for hit in tmdb.search("tv", name)[:_SHOWS_HITS]:
                earlier = hit.first_aired is not None and hit.first_aired < entry.start
                if not earlier or hit.id in seen or not after_name(entry.title, hit.title):
                    continue
                seen.add(hit.id)
                called = [rest for title in entry.titles if (rest := after_name(title, hit.title))]
                names = tmdb.season_names(hit.id)
                if any(season_called(rest, names, hit.title) for rest in called):
                    return hit
                show = self._show(conn, tmdb, hit.id)
                listed = show_episodes(show) if show is not None else []
                if any(e.aired is not None and same_day(e.aired, entry.start) for e in listed):
                    return hit
        return None

    def _anilist_title(self, conn: sqlite3.Connection, entry: Anime) -> _Home:
        """The title of an entry Kura knows only from AniList. A list the library already has
        stays until it's due; a show still airing is asked about afresh, since a search answer
        can be days old."""
        row = conn.execute(
            "SELECT * FROM titles WHERE anilist_id = ? AND tmdb_id IS NULL", (entry.id,)
        ).fetchone()
        film = entry.kind is TitleKind.MOVIE
        if row is not None and not due(row, self._now()):
            return _Home(row["id"], film=film)
        if entry.airing:
            entry = self._anilist.entry(entry.id, fresh=True) or entry
        return _Home(save_anilist_title(conn, entry, self._now()), film=film)

    def _tmdb_title(
        self,
        conn: sqlite3.Connection,
        entry: Anime,
        media: Literal["tv", "movie"],
        number: int,
        tmdb: Tmdb,
    ) -> _Home:
        """The TMDB title for an entry, made or refreshed. A title only TMDB knew till now takes
        the entry's AniList number (the one it was found by is kept)."""
        if media == "movie":
            film = tmdb.film(number)
            if film is None:
                return self._without_tmdb(conn, entry)
            kind = kind_for(entry, media)
            return _Home(save_film(conn, film, kind, entry.anilist_id, self._now()), film=True)
        row = conn.execute(
            "SELECT * FROM titles WHERE tmdb_type = 'tv' AND tmdb_id = ?", (number,)
        ).fetchone()
        if row is not None and not due(row, self._now()):
            if row["anilist_id"] is None and entry.anilist_id is not None:
                with conn:
                    conn.execute(
                        "UPDATE titles SET anilist_id = ? WHERE id = ?",
                        (entry.anilist_id, row["id"]),
                    )
            return _Home(row["id"], show_of(conn, row["id"]))
        found = tmdb.show(number)
        if found is None:
            return self._without_tmdb(conn, entry)
        kind = kind_for(entry, media)
        return _Home(save_show(conn, found, kind, entry.anilist_id, self._now()), found)

    def _without_tmdb(self, conn: sqlite3.Connection, entry: Anime) -> _Home:
        """The title of an entry whose show or film TMDB doesn't have any more: AniList's own.
        One only TMDB knew has none: LookupError."""
        if entry.tmdb is not None:
            raise LookupError(f"TMDB doesn't have {entry.title} any more.")
        return self._anilist_title(conn, entry)


def save_show(
    conn: sqlite3.Connection,
    show: Show,
    kind: TitleKind,
    anilist_id: int | None,
    now: datetime,
) -> int:
    """Stores a TMDB show and its whole episode list. A title's kind is never narrowed: a show
    first found as a series stays one when its OVAs turn up."""
    with conn:
        row = conn.execute(
            f"""INSERT INTO titles (kind, name, year, released, tmdb_type, tmdb_id, anilist_id,
                                    airing, poster, backdrop, checked_at, {_ABOUT})
                VALUES (?, ?, ?, ?, 'tv', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (tmdb_type, tmdb_id) DO UPDATE SET
                    name = excluded.name, year = excluded.year, released = excluded.released,
                    airing = excluded.airing, poster = excluded.poster,
                    backdrop = excluded.backdrop, checked_at = excluded.checked_at,
                    anilist_id = COALESCE(titles.anilist_id, excluded.anilist_id),
                    kind = CASE WHEN titles.kind = 'series' THEN 'series' ELSE excluded.kind END,
                    {_ABOUT_UPDATED}
                RETURNING id""",  # noqa: S608 - only column names go in
            (
                kind.value,
                show.title,
                show.year,
                show.first_aired.isoformat() if show.first_aired else None,
                show.id,
                anilist_id,
                int(show.airing),
                show.poster,
                show.backdrop,
                now.isoformat(),
                *_about(
                    show.overview,
                    show.genres,
                    show.studio,
                    show.status,
                    show.last_aired,
                    show.minutes,
                ),
            ),
        ).fetchone()
        title_id: int = row["id"]
        conn.execute("DELETE FROM episodes WHERE title_id = ?", (title_id,))
        conn.executemany(
            "INSERT INTO episodes (title_id, season, number, name, aired, minutes, overview, still)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    title_id,
                    e.season,
                    e.number,
                    e.title,
                    e.aired.isoformat() if e.aired else None,
                    e.minutes,
                    e.overview,
                    e.still,
                )
                for e in show.episodes
            ],
        )
    return title_id


# What a title's About panel shows, as kept on its row (migration 23).
_ABOUT = "overview, genres, studio, status, ended, minutes"
_ABOUT_UPDATED = ", ".join(f"{column} = excluded.{column}" for column in _ABOUT.split(", "))


def _about(
    overview: str | None,
    genres: tuple[str, ...],
    studio: str | None,
    status: str | None,
    ended: date | None,
    minutes: int | None,
) -> tuple[str | None, str | None, str | None, str | None, str | None, int | None]:
    """A title's About columns, as stored."""
    return (
        overview,
        json.dumps(list(genres), ensure_ascii=False) if genres else None,
        studio,
        status,
        ended.isoformat() if ended else None,
        minutes,
    )


def save_film(
    conn: sqlite3.Connection, film: Film, kind: TitleKind, anilist_id: int | None, now: datetime
) -> int:
    """Stores a TMDB film, as identifying finds it or a weekly look again brings it up to date.
    The AniList entry it was found by is kept, and what that entry calls it (`kind`: an OVA or a
    special is often a film on TMDB); one found on TMDB alone takes `anilist_id` and its kind."""
    with conn:
        saved = conn.execute(
            f"""INSERT INTO titles (kind, name, year, released, tmdb_type, tmdb_id, anilist_id,
                                    poster, backdrop, checked_at, {_ABOUT})
                VALUES (?, ?, ?, ?, 'movie', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (tmdb_type, tmdb_id) DO UPDATE SET
                    name = excluded.name, year = excluded.year, released = excluded.released,
                    poster = excluded.poster, backdrop = excluded.backdrop,
                    checked_at = excluded.checked_at,
                    kind = CASE WHEN excluded.anilist_id IS NOT NULL
                                 AND (titles.anilist_id IS NULL
                                      OR titles.anilist_id = excluded.anilist_id)
                                THEN excluded.kind ELSE titles.kind END,
                    anilist_id = COALESCE(titles.anilist_id, excluded.anilist_id),
                    {_ABOUT_UPDATED}
                RETURNING id""",  # noqa: S608 - only column names go in
            (
                kind.value,
                film.title,
                film.year,
                film.released.isoformat() if film.released else None,
                film.id,
                anilist_id,
                film.poster,
                film.backdrop,
                now.isoformat(),
                *_about(film.overview, film.genres, film.studio, film.status, None, film.minutes),
            ),
        ).fetchone()
    title_id: int = saved["id"]
    return title_id


def save_anilist_title(conn: sqlite3.Connection, entry: Anime, now: datetime) -> int:
    """A title known only from AniList (no TMDB key, or TMDB doesn't have it): its episodes are
    the ones aired so far, numbered 1 to N as AniList counts them. AniList doesn't date them."""
    kind = entry.kind or TitleKind.SERIES
    with conn:
        row = conn.execute(
            f"""INSERT INTO titles (kind, name, year, released, anilist_id, airing, poster,
                                    backdrop, checked_at, {_ABOUT})
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (anilist_id) WHERE tmdb_id IS NULL DO UPDATE SET
                    name = excluded.name, year = excluded.year, released = excluded.released,
                    airing = excluded.airing, poster = excluded.poster,
                    backdrop = excluded.backdrop, checked_at = excluded.checked_at,
                    {_ABOUT_UPDATED}
                RETURNING id""",  # noqa: S608 - only column names go in
            (
                kind.value,
                entry.title,
                entry.year,
                entry.start.isoformat() if entry.start else None,
                entry.id,
                int(entry.airing),
                entry.cover,
                entry.banner,
                now.isoformat(),
                *_about(
                    entry.description,
                    entry.genres,
                    entry.studio,
                    entry.standing,
                    entry.end,
                    entry.minutes,
                ),
            ),
        ).fetchone()
        title_id: int = row["id"]
        aired = _aired(entry)
        if kind is not TitleKind.MOVIE and aired is not None:
            conn.execute("DELETE FROM episodes WHERE title_id = ?", (title_id,))
            conn.executemany(
                "INSERT INTO episodes (title_id, season, number) VALUES (?, 1, ?)",
                [(title_id, number) for number in range(1, aired + 1)],
            )
    return title_id


def _aired(entry: Anime) -> int | None:
    """How many of an entry's episodes have aired, or None when AniList can't say just now
    (the list Kura has stays as it is)."""
    if not entry.airing:
        return entry.episodes
    return entry.next_episode - 1 if entry.next_episode else None


def save_links(conn: sqlite3.Connection, entry: Anime) -> None:
    """Remembers how AniList relates an entry to others: what ties a franchise together
    (kura/core/franchise.py)."""
    with conn:
        write_links(conn, entry)


def write_links(conn: sqlite3.Connection, entry: Anime) -> None:
    """`save_links`, within the caller's transaction. An entry of a series that a show of the
    library's holds as seasons of its own is one of that show's too."""
    links = [(related.id, related.relation) for related in entry.related]
    links += [(show, "PARENT") for show in _shows_of_its_series(conn, entry)]
    conn.execute("DELETE FROM anilist_links WHERE anilist_id = ?", (entry.id,))
    conn.executemany(
        """INSERT OR IGNORE INTO anilist_links (anilist_id, related_id, relation)
           VALUES (?, ?, ?)""",
        [(entry.id, *link) for link in links],
    )


def _shows_of_its_series(conn: sqlite3.Connection, entry: Anime) -> list[int]:
    """The library's shows, by the entries they were found by, that hold a series AniList ties an
    entry to: "Pokémon: The Rise of Darkrai" is of Pokémon Diamond and Pearl, which TMDB has as
    Pokémon's from season 10 on. Its name starts with such a show's, and its first day is one of
    the show's episodes'."""
    shows = conn.execute(
        """SELECT id, name, anilist_id FROM titles
           WHERE tmdb_type = 'tv' AND kind = 'series' AND anilist_id IS NOT NULL
             AND anilist_id != ?""",
        (entry.id,),
    ).fetchall()
    found: list[int] = []
    for related in entry.related:
        day = related.start
        if related.kind is not TitleKind.SERIES or related.relation not in STORY or day is None:
            continue
        for row in shows:
            show = show_of(conn, row["id"]) if after_name(related.title, row["name"]) else None
            listed = show_episodes(show) if show is not None else ()
            if any(each.aired is not None and same_day(each.aired, day) for each in listed):
                found.append(row["anilist_id"])
    return found


def identify_again(conn: sqlite3.Connection) -> int:
    """With a TMDB key just added: every file matched on AniList alone is identified again by
    the next scan, so it lands in TMDB's seasons (the owner's own choices keep their anime), and
    so is every one that waits for a match, which TMDB may know. Returns how many files that
    is."""
    with conn:
        return conn.execute(
            """UPDATE files SET identified_at = NULL
               WHERE gone_at IS NULL
                 AND (matched IN ('unsure', 'none')
                      OR (matched = 'sure'
                          AND title_id IN (SELECT id FROM titles WHERE tmdb_id IS NULL)))"""
        ).rowcount


def _known_home(conn: sqlite3.Connection, entry: Anime) -> _Home | None:
    """The TMDB title an entry's files already sit in, with the episode list Kura kept."""
    row = conn.execute(
        """SELECT * FROM titles
           WHERE tmdb_id IS NOT NULL
             AND (anilist_id = ? OR id IN (SELECT title_id FROM files WHERE anilist_id = ?))
           ORDER BY id LIMIT 1""",
        (entry.id, entry.id),
    ).fetchone()
    if row is None:
        return None
    if row["tmdb_type"] == "movie":
        return _Home(row["id"], film=True)
    part = entry.kind in (TitleKind.OVA, TitleKind.SPECIAL) and row["kind"] == "series"
    return _Home(row["id"], show_of(conn, row["id"]), specials=part)


def _held_from_anilist(conn: sqlite3.Connection, entry: Anime) -> _Home | None:
    """The title the library keeps for an entry from AniList alone, with its count as a list."""
    row = conn.execute(
        "SELECT id FROM titles WHERE anilist_id = ? AND tmdb_id IS NULL", (entry.id,)
    ).fetchone()
    if row is None:
        return None
    return _Home(row["id"], show_of(conn, row["id"]), film=entry.kind is TitleKind.MOVIE)


def _parent_show(conn: sqlite3.Connection, entry: Anime) -> _Home | None:
    """The TMDB show an OVA or special is part of, when the library has it and the show's
    specials (season 0) list it: on the day it first aired, for a series AniList ties it to, or
    by its name, for the show that starts with: "Pokémon: Hoopa—The Mischief Pokémon" is TMDB's
    Pokémon's, and AniList ties it to one of the series that show holds. Otherwise it's a title of
    its own."""
    for related in entry.related:
        if related.kind is not TitleKind.SERIES or related.relation not in _PART_OF:
            continue
        row = conn.execute(
            """SELECT id FROM titles WHERE tmdb_type = 'tv'
                 AND (anilist_id = ? OR id IN (SELECT title_id FROM files WHERE anilist_id = ?))
               ORDER BY id LIMIT 1""",
            (related.id, related.id),
        ).fetchone()
        if row is None or entry.start is None:
            continue
        show = show_of(conn, row["id"])
        if show is not None and lists_special(show, entry.start):
            return _Home(row["id"], show, specials=True)
    rows = conn.execute(
        "SELECT id, name FROM titles WHERE tmdb_type = 'tv' AND kind = 'series'"
    ).fetchall()
    names = entry.titles if entry.episodes == 1 else [f"{title} 1" for title in entry.titles]
    for row in rows:
        if not any(after_name(name, row["name"]) for name in names):
            continue
        show = show_of(conn, row["id"])
        if show is None:
            continue
        listed = Listed(show.season(0), (show.title, show.original_title))
        if any(listed.named(name, special=True) for name in names):
            return _Home(row["id"], show, specials=True)
    return None


def _lists(show: Show, files: Sequence[FileFacts]) -> bool:
    """Whether a show lists every one of some files by its own title: at its own number, where it
    has one, and as a special, of the year its name gives, where it can't be an episode."""
    numbered = {
        facts.id: place(facts.parsed, show, minutes=facts.minutes)
        for facts in files
        if facts.parsed.episode is not None
    }
    told = by_titles(files, numbered, show)
    aired = {(each.season, each.number): each.aired for each in show.episodes}
    for facts in files:
        where, year = told.places.get(facts.id), facts.parsed.dated
        if where is None or facts.id not in told.titled:
            return False
        if facts.id in numbered:
            if where != numbered[facts.id]:
                return False
            continue
        day = aired.get((where.season, where.episode))
        if facts.parsed.kind is Kind.SPECIAL and where.season != 0:
            return False
        if year and day and abs(day.year - year) > 1:
            return False
    return True


def _named_after(anime: Anime, theirs: _Theirs) -> bool:
    """Whether an anime goes by the name of the show that files may be of, or starts with it."""
    show = theirs.group.query
    return any(after_name(title, show) is not None for title in anime.titles)


def _or_theirs(
    group: Group, ranked: list[Guess], theirs: _Theirs | None
) -> tuple[Group, list[Guess]]:
    """A group and its guesses, or while none is sure the show it may be of as well: surely that
    one's when the group goes by its name in short, and else one more guess, behind the films a
    film may be."""
    if theirs is None or sure_of(group, ranked) is not None:
        return group, ranked
    if short_for(group.query, theirs.group.query):
        return theirs.group, theirs.ranked
    [best, *_] = theirs.ranked
    film = group.movie and not maybe_an_episode(group)
    most = min(best.confidence, _A_FILMS_SHOW if film else SURE - 1)
    called = normalize(group.query) == normalize(theirs.group.query)
    said = best.reasons if called else ("It's in this series' folder",)
    return group, merged(ranked, [replace(best, confidence=most, reasons=said)])


def _kind_of(row: sqlite3.Row) -> Kind:
    """What a placed file is now, from its record and its title's (`season` and `kind`): a film,
    a special (season 0), or an episode."""
    if row["kind"] == "movie" or row["season"] is None:
        return Kind.MOVIE
    return Kind.SPECIAL if row["season"] == 0 else Kind.EPISODE


def _placement(
    parsed: ParsedName, entry: Anime, home: _Home, minutes: float | None = None
) -> Placement | None:
    """Where a file of `entry`, this long, sits in its title, or None when Kura can't tell
    surely."""
    if home.specials and home.show is not None:
        return place(replace(parsed, kind=Kind.SPECIAL), home.show, entry, minutes)
    itself = entry.kind in (TitleKind.OVA, TitleKind.SPECIAL)  # the title is the OVA or special
    if itself and parsed.kind is not Kind.EPISODE:
        parsed = replace(parsed, kind=Kind.EPISODE)
    if parsed.kind is Kind.EPISODE and parsed.episode is None and entry.episodes == 1:
        parsed = replace(parsed, episode=1)  # a one-off: its only episode
    if home.show is not None:
        return place(parsed, home.show, None if itself else entry, minutes)
    return _by_anilist_number(parsed, entry, chosen=home.chosen)


def _places(
    conn: sqlite3.Connection,
    files: Sequence[FileFacts],
    entry: Anime,
    home: _Home,
    lost: Collection[int] = (),
) -> Told:
    """Where files of `entry` sit in its title, by their numbers and their own titles: those tell
    together with every video of the title in the same folders, the ones placed before too, so a
    file identified on its own goes as they did. `lost` are the files whose numbers say nothing."""

    def by_number(facts: FileFacts) -> Placement | None:
        if facts.id in lost:
            return None
        return _placement(facts.parsed, entry, home, facts.minutes)

    if home.specials:
        return Told({facts.id: by_number(facts) for facts in files})
    ids = {facts.id for facts in files}
    every = [*files, *(facts for facts in _beside(conn, files, home) if facts.id not in ids)]
    read = as_numbered(every, home.show)
    every = [replace(facts, parsed=read.get(facts.id, facts.parsed)) for facts in every]
    if home.show is None:
        return Told({facts.id: by_number(facts) for facts in every if facts.id in ids})
    told = by_titles(every, {facts.id: by_number(facts) for facts in every}, home.show)
    places = {file_id: told.places[file_id] for file_id in ids}
    return Told(places, told.titled & ids, told.doubtful & ids)


def _beside(conn: sqlite3.Connection, files: Iterable[FileFacts], home: _Home) -> list[FileFacts]:
    """The title's videos in the folders of these files, by their names, and in the season
    folders beside theirs ("[Group] Show (S01-S07)\\Show Season 02"): a release counts them all
    one way. Only the title's: other shows' share a library's folder."""
    releases = {
        facts.path.parent if facts.parsed.folder_season is None else facts.path.parent.parent
        for facts in files
    }
    found: dict[int, FileFacts] = {}
    for release in releases:
        inside = str(release).rstrip("\\/") + "\\"
        rows = conn.execute(
            """SELECT id, path, duration FROM files
               WHERE gone_at IS NULL AND title_id = ? AND lower(substr(path, 1, ?)) = lower(?)""",
            (home.title_id, len(inside), inside),
        ).fetchall()
        for row in rows:
            path = PureWindowsPath(row["path"])
            above = {str(folder).casefold() for folder in (path.parent, path.parent.parent)}
            if str(release).casefold() in above:
                found[row["id"]] = _known(row)
    return list(found.values())


def _known(row: sqlite3.Row) -> FileFacts:
    """A file as its record has it: what its name says, and how long it is."""
    path = PureWindowsPath(row["path"])
    minutes = row["duration"] / 60 if row["duration"] else None
    return FileFacts(row["id"], path, _read(path, minutes), minutes)


@lru_cache(maxsize=4096)
def _read(path: PureWindowsPath, minutes: float | None) -> ParsedName:
    """A file's name, read once: each of a show's groups looks at the files beside its own."""
    return parse_name(path, minutes)


def _by_their_folders(group: Group, show: Show | None, names: Mapping[int, str]) -> list[Group]:
    """A group as one for each folder that's called as a season of its show and says nothing of
    the show ("Orange Islands\\Pokemon - 05"), by the seasons' own names (`names`), and one for the
    files that aren't in any."""
    if show is None or group.season_name or not names:
        return [group]
    shows = (show.title, show.original_title)
    parts: dict[str | None, list[FileFacts]] = defaultdict(list)
    for facts in group.files:
        folder = facts.parsed.folder_title
        apart = folder and _season(facts.parsed) is None and a_number(folder) is None
        called = apart and folder and seasons_called(folder, names, *shows)
        parts[folder if called else None].append(facts)
    return [
        replace(group, files=tuple(files), season_name=folder) for folder, files in parts.items()
    ]


def _as_its_season(
    conn: sqlite3.Connection, group: Group, show: Show | None, names: Mapping[int, str]
) -> Group | None:
    """A group as the season of its show it's named for, by the season's own name as TMDB gives it
    (`names`), or its number: "Pokemon\\02 - Orange Islands", "Pokemon\\2". None when it names
    none, its files say their season themselves, or their numbers run past the season's: then they
    count on through the show."""
    if show is None or all(_season(facts.parsed) is not None for facts in group.files):
        return None
    shows = (show.title, show.original_title)
    said = season_words(group, *shows)
    season = season_called(said, names, *shows) if said else None
    return _as_called(conn, group, show, season, said) if said and season else None


def _as_called(
    conn: sqlite3.Connection,
    group: Group,
    show: Show,
    season: int,
    said: str,
    title: str | None = None,
) -> Group | None:
    """A group as the season of a show it's called (`said`), by its files' numbers, which are the
    season's; or, called by the season's own name and not its number, a whole series', that
    starts with it and goes on into the seasons after it ("Pokemon Black & White - 085"). With
    `title`, it's looked up by the show's. None when they're neither."""
    numbers = _numbers_with(conn, group)
    if _fits(numbers, show, season):
        return as_season(group, season, title)
    if a_number(said) is None and goes_on_from(numbers, show, season):
        return as_season(group, season, title, goes_on=True)
    return None


def _numbers_with(conn: sqlite3.Connection, group: Group) -> set[int]:
    """The numbers of a group's files that give no season, and of those kept with them under the
    same name."""
    folders = {facts.path.parent for facts in group.files}
    titles = {normalize(facts.parsed.title or "") for facts in group.files}
    return {
        number
        for facts in _in_parts(conn, group.files)
        if facts.path.parent in folders
        and normalize(facts.parsed.title or "") in titles
        and facts.parsed.kind is Kind.EPISODE
        and _season(facts.parsed) is None
        and (number := facts.parsed.episode_end or facts.parsed.episode) is not None
    }


def _fits(numbers: Collection[int], show: Show, season: int) -> bool:
    """Whether numbers can be those of one of a show's seasons: from 1 in it, or counted through
    the show."""
    before = sum(1 for episode in show_episodes(show) if episode.season < season)
    size = len(show.season(season))
    return any(all(first < number <= first + size for number in numbers) for first in (0, before))


def _not_counted_on(
    conn: sqlite3.Connection,
    group: Group,
    entry: Anime,
    show: Show | None,
    names: Mapping[int, str],
) -> set[int]:
    """The episodes named for a show's parts whose numbers don't say where in the show they are
    (see counted_on), told by every video in their folders and the ones beside them. A folder
    that only may be a part's, by its name ("Pokemon\\Kanto\\Pokemon - 05"), counts as one when
    the show's seasons have names of their own (`names`), and without the show's list when AniList
    has it as one long entry, or it's a later part by its number ("Overlord\\2")."""
    files, number = group.files, a_number(group.season_name or "")
    if show is not None:
        named = have_names(names, show.title, show.original_title)
    else:
        named = (number or 0) > 1 or (number is None and (entry.episodes or 0) >= LONG_SHOW)
    listed = any(list_number(facts.path.parent.name) is not None for facts in files)
    if group.season_name and not (listed or named):
        return set()
    counted = counted_on(_in_parts(conn, files), show, names)
    return {
        facts.id
        for facts in files
        if facts.parsed.kind is Kind.EPISODE and _season(facts.parsed) is None
    } - counted


def _in_parts(conn: sqlite3.Connection, files: Sequence[FileFacts]) -> list[FileFacts]:
    """Files with every other video in their folders and the ones beside those."""
    known = {facts.id: facts for facts in files}
    for folder in {facts.path.parent.parent for facts in files}:
        inside = str(folder).rstrip("\\/") + "\\"
        rows = conn.execute(
            """SELECT id, path, duration FROM files
               WHERE gone_at IS NULL AND lower(substr(path, 1, ?)) = lower(?)""",
            (len(inside), inside),
        ).fetchall()
        for row in rows:
            within = PureWindowsPath(row["path"]).parent.parent
            if str(within).casefold() == str(folder).casefold() and row["id"] not in known:
                known[row["id"]] = _known(row)
    return list(known.values())


def _of_its_own(
    conn: sqlite3.Connection, part: Group, show: Show, names: Mapping[int, str], other: bool
) -> bool:
    """Whether files in a folder of a show's are its episodes, whatever the folder is called: by
    their own titles, or, unless an`other` anime may be called so, by numbers that count through
    the show, in a folder with a word of a season's name ("Johto\\125", by `names`) or on from
    the folders beside it."""
    if by_titles(part.files, {}, show).titled:
        return True
    if other:
        return False
    given = [facts.parsed for facts in part.files if _season(facts.parsed) is not None]
    if len(given) == len(part.files):  # "Pokemon\\Hoenn (Season 6)"
        return all(place(parsed, show) is not None for parsed in given)
    beside, ids = _in_parts(conn, part.files), {facts.id for facts in part.files}
    called = seasons_called(part.season_name or "", names, show.title, show.original_title)
    return ids <= (counted_on(beside, show, names) if called else run_on(beside))


def _begins_with(entry: Anime, show: Show | None) -> bool:
    """Whether an entry's first episode is its show's, as far as is known. A later part AniList
    keeps apart ("Pokémon Journeys") has numbers of its own, that count from its first."""
    if show is None or entry.start is None or show.first_aired is None:
        return True
    return same_day(entry.start, show.first_aired)


def _as_chosen(facts: FileFacts, entry: Anime, kind: Kind) -> FileFacts:
    """A file as the kind the owner says it is: a film's part ("Golden Boy - Part 2") as an episode
    of the series called so is its second."""
    told = told_in_parts(facts.parsed, facts.path.stem) if kind is Kind.EPISODE else None
    called = told.best_title if told else None
    if told and called and any(after_name(called, title) == "" for title in entry.titles):
        return replace(facts, parsed=replace(told, kind=kind))
    return replace(facts, parsed=replace(facts.parsed, kind=kind))


def _going_along(
    files: list[FileFacts], file_id: int, entry: Anime, home: _Home, *, film: bool
) -> list[FileFacts]:
    """Of files that look the same, those one choice can be for, made for `file_id`: a show's list
    says where each goes, but a film or a one-off special is that one file, with any other pieces
    of it, and one of several episodes the files counted as that one is. On AniList alone, where a
    show's seasons are entries of their own, it's for its own season's files."""
    first = next((facts.parsed for facts in files if facts.id == file_id), None)
    if first is None:
        return []
    if film or entry.episodes == 1:
        return [f for f in files if f.id == file_id or pieces_of_one(first, f.parsed)]
    if entry.kind in (TitleKind.OVA, TitleKind.SPECIAL):
        return [f for f in files if f.id == file_id or counted_as(f.parsed) == counted_as(first)]
    if home.show is None:
        return [facts for facts in files if _season(facts.parsed) == _season(first)]
    return files


def _numbered(facts: FileFacts, episode: int, kind: Kind, last: int | None = None) -> FileFacts:
    """A file with the number the owner gives it, and the last of those it holds when they say it
    holds several: a special's is one of season 0's."""
    parsed = replace(facts.parsed, episode=episode, episode_end=last)
    if kind is Kind.SPECIAL:
        parsed = replace(parsed, season=0)
    return replace(facts, parsed=parsed)


def _season_told(
    facts: FileFacts, file_id: int, as_kind: Kind, season: int | None, *, alike: bool
) -> int | None:
    """The season the owner gives a file: theirs, and with `alike` the others' whose names (and
    folders) say none of their own. Only an episode has one: a special's is 0."""
    if season is None or as_kind is not Kind.EPISODE:
        return None
    if facts.id == file_id:
        return season
    own = facts.parsed.season is not None or facts.parsed.folder_season is not None
    return season if alike and not own else None


def _in_season(
    parsed: ParsedName, entry: Anime, home: _Home, season: int, together: Collection[int]
) -> Placement | None:
    """Where an episode goes that the owner says is in `season`: there in the title's show, as
    the files numbered `together` are (see in_season), or in the entry, when it's that season's
    (see _by_anilist_number)."""
    if home.show is not None:
        return in_season(parsed, home.show, season, together)
    said = replace(parsed, season=season, folder_season=None)
    return _by_anilist_number(said, entry, chosen=True)


def _later_season(entry: Anime) -> bool:
    """Whether an AniList entry is a later season of a series: one with a series before it."""
    return any(
        related.relation == "PREQUEL" and related.kind is TitleKind.SERIES
        for related in entry.related
    )


def _which_on_anilist(
    entry: Anime, parsed: ParsedName, season: int | None, *, unsaid: bool, keyless: bool
) -> str:
    """What to ask the owner about a file Kura can't place in an anime it knows from AniList alone
    (`keyless`: with no TMDB key), in the `season` they gave or else its name's. `unsaid`: its
    number is one of a part's of the anime, and nothing says which part."""
    if parsed.episode is None:
        return _NO_EPISODE
    later = season or _season(parsed) or 1
    if later > 1 and not is_season(entry, later):
        if (entry.episodes or 0) >= LONG_SHOW:
            return (
                f"Which episode of {entry.title} is it, counted from its first? Kura knows it from"
                f" AniList alone, which doesn't say where its season {later} begins."
                + (" TMDB does: add your key in Settings." if keyless else "")
            )
        if not _later_season(entry):
            return (
                f"Which season is it? Kura knows {entry.title} from AniList alone, where each"
                f" season is an anime of its own: search for its season {later} and choose that."
            )
    if season is None and unsaid:
        return f"Which episode of {entry.title} is it? Its number may be its part's own."
    return f"Which episode is it? {entry.title} has no episode {parsed.episode}."


_NO_EPISODE = "Which episode is it? Kura can't tell from its name."


def _which_episode(show: Show, number: int | None, season: int | None, *, unsaid: bool) -> str:
    """What to ask the owner about a file Kura can't place in a show as their choice says.
    `unsaid`: its number is one of a part's of the show, and nothing says which part."""
    if number is None:
        return _NO_EPISODE
    if season is None and unsaid:
        return f"Which season is it? {show.title} has {_seasons(show.seasons)}."
    if season is None:
        return f"Which episode is it? {show.title} has no episode {number}."
    held = show.season(season)
    if not held:
        return f"Which season is it? {show.title} has {_seasons(show.seasons)}."
    count = "1 episode" if len(held) == 1 else f"{len(held)} episodes"
    return f"Which episode is it? Season {season} of {show.title} has {count}."


def _seasons(numbers: Sequence[int]) -> str:
    """A show's seasons in words: "seasons 1 to 9", "only season 1"."""
    if not numbers:
        return "no seasons listed yet"
    if len(numbers) == 1:
        return f"only season {numbers[0]}"
    if list(numbers) == list(range(numbers[0], numbers[-1] + 1)):
        return f"seasons {numbers[0]} to {numbers[-1]}"
    *rest, last = (str(number) for number in numbers)
    return f"seasons {', '.join(rest)} and {last}"


def _find(tmdb: Tmdb, entry: Anime, media: str) -> Hit | None:
    """The TMDB show or film for an entry, searched by its name without the season or part."""
    kind = "movie" if media == "movie" else "tv"
    tried: set[str] = set()
    for name in (entry.title, *entry.titles[:2]):
        query = base_title(name)
        if query.casefold() in tried:
            continue
        tried.add(query.casefold())
        year = entry.year if kind == "movie" else None
        picked = pick_tmdb(entry, tmdb.search(kind, query, year))
        if picked is not None:
            return picked[0]
    return None


def kind_for(entry: Anime, media: Literal["tv", "movie"]) -> TitleKind:
    """What the title for an entry is called: an OVA or a special where AniList says so, however
    TMDB keeps it (a one-off is often a film there), else a film or a series, as TMDB has it."""
    if entry.kind is TitleKind.OVA or entry.kind is TitleKind.SPECIAL:
        return entry.kind
    return TitleKind.MOVIE if media == "movie" else TitleKind.SERIES


def due(row: sqlite3.Row, now: datetime) -> bool:
    """Whether a show's episode list is old enough to ask TMDB again."""
    checked = row["checked_at"]
    if checked is None:
        return True
    every = AIRING_EVERY if row["airing"] else FINISHED_EVERY
    return now - datetime.fromisoformat(checked) >= every


def _by_anilist_number(parsed: ParsedName, entry: Anime, *, chosen: bool) -> Placement | None:
    """Without TMDB, a file sits at its own number among the entry's episodes. On AniList each
    season is an entry: one of a later season's is only in the entry called so, or in a later one
    the owner chose. A long show's seasons are in one, which doesn't say where they begin."""
    number, season = parsed.episode, _season(parsed) or 1
    if number is None or parsed.kind is not Kind.EPISODE or number < 1:
        return None
    if season > 1 and not is_season(entry, season):
        long = (entry.episodes or 0) >= LONG_SHOW
        if long or not (chosen and _later_season(entry)):
            return None
    last = parsed.episode_end
    if entry.episodes and number > entry.episodes:
        return None
    if last is not None and not number < last <= (entry.episodes or last):
        last = None
    return Placement(1, number, last, How.NUMBERED)


def _by_own_name(facts: FileFacts, *, numbered: bool) -> FileFacts | None:
    """A series' special read by its own name alone: the release's count of its specials
    ("Special 05", or "03" in a specials folder) says nothing of the entry's. With `numbered`,
    the number the name ends with is no part of it: "Mega Evolution Special 2" is the second
    "Mega Evolution Special". None for a file without such a name, or such a number."""
    title, number = facts.parsed.episode_title or "", None
    if numbered:
        cut = last_piece(title, counted=True)
        if cut is None and (last := _LAST_NUMBER.search(title)):
            cut = title[: last.start()], int(last["number"])
        if cut is None:
            return None
        title, number = cut
    if facts.parsed.kind is not Kind.SPECIAL or not title_words(title):
        return None
    parsed = replace(
        facts.parsed,
        season=None,
        folder_season=None,
        episode=number,
        episode_end=None,
        episode_title=title,
    )
    return replace(facts, parsed=parsed)


_LAST_NUMBER = re.compile(r"(?<=[^\W\d_])\s+(?P<number>\d{1,2})$")


def _clashes(files: Sequence[FileFacts], told: Told, show: Show | None) -> set[int]:
    """Files placed on the same episode though their own numbers differ: one of them is placed
    wrongly, so neither is trusted. Copies of one episode carry the same numbers, and stay, and
    so do the copies two folders number their own ways, when their own titles say what they are,
    and the pieces of an episode in several files."""
    stories = {
        (e.season, e.number): Story(e.title, e.minutes, special=e.season == 0)
        for e in (show.episodes if show is not None else ())
    }
    by_spot: dict[tuple[int, int], list[FileFacts]] = defaultdict(list)
    for facts in files:
        where = told.places.get(facts.id)
        if where is not None:
            by_spot[(where.season, where.episode)].append(facts)
    clashing: set[int] = set()
    for spot, together in by_spot.items():
        there = {facts.id: File(facts.path, facts.minutes) for facts in together}
        pieces = pieces_of(there, stories.get(spot) or Story(special=spot[0] == 0))
        by_piece: dict[int | None, list[FileFacts]] = defaultdict(list)
        for facts in together:
            by_piece[pieces.get(facts.id)].append(facts)
        for same in by_piece.values():
            untitled = [facts for facts in same if facts.id not in told.titled]
            folders = {facts.path.parent for facts in same}
            for held in (untitled, *([f for f in same if f.path.parent == at] for at in folders)):
                if len({_its_numbers(facts.parsed, spot) for facts in held}) > 1:
                    clashing.update(facts.id for facts in held)
    return clashing


def _its_numbers(
    parsed: ParsedName, spot: tuple[int, int]
) -> tuple[int | None, int | None, int | None]:
    """The season, the number and the part a name gives, for a file placed at `spot`. One that
    gives no season gives the spot's when its number is that one's: "Dragon Ball Z - 05"."""
    season = _season(parsed)
    if season is None and parsed.episode == spot[1]:
        season = spot[0]
    return season, parsed.episode, parsed.part


def _season(parsed: ParsedName) -> int | None:
    """A file's season, from its name or else its folder ("Season 01/05.mkv")."""
    return parsed.season if parsed.season is not None else parsed.folder_season


def _facts(conn: sqlite3.Connection, file_ids: Sequence[int]) -> list[FileFacts]:
    """What Kura knows about these files, whatever their state."""
    marks = ",".join("?" * len(file_ids))
    rows = conn.execute(
        f"SELECT id, path, duration FROM files WHERE id IN ({marks}) AND gone_at IS NULL",  # noqa: S608 - only question marks
        tuple(file_ids),
    ).fetchall()
    return [_known(row) for row in rows]


def _to_identify(conn: sqlite3.Connection) -> tuple[list[FileFacts], list[tuple[int, Kind]]]:
    """Files read and not yet identified (the owner's own choices excepted): the ones to look up,
    and the extras and disc files that can't be."""
    rows = conn.execute(
        """SELECT id, path, duration FROM files
           WHERE gone_at IS NULL AND probed_at IS NOT NULL AND identified_at IS NULL
             AND pinned = 0
           ORDER BY path"""
    ).fetchall()
    files: list[FileFacts] = []
    others: list[tuple[int, Kind]] = []
    for facts in map(_known, rows):
        if facts.parsed.kind in (Kind.EXTRA, Kind.DVD) or not facts.parsed.best_title:
            others.append((facts.id, facts.parsed.kind))
        else:
            files.append(facts)
    return files, others


def _mark_unlookable(
    conn: sqlite3.Connection, others: Iterable[tuple[int, Kind]], stamp: str
) -> None:
    with conn:
        conn.executemany(
            """UPDATE files SET title_id = NULL, season = NULL, episode = NULL,
                      episode_end = NULL, part = NULL, matched = ?, confidence = NULL,
                      guesses = NULL, identified_at = ?
               WHERE id = ?""",
            [
                ("extra" if kind is Kind.EXTRA else "none", stamp, file_id)
                for file_id, kind in others
            ],
        )


def _place(conn: sqlite3.Connection, facts: FileFacts, found: _Settled, stamp: str) -> None:
    """A file matched surely: its title, entry and place there (none for a film). Part of the
    caller's transaction."""
    where = found.where
    conn.execute(
        """UPDATE files SET title_id = ?, anilist_id = ?, season = ?, episode = ?,
                  episode_end = ?, part = NULL, matched = 'sure', confidence = ?, guesses = ?,
                  identified_at = ?
           WHERE id = ? AND pinned = 0""",
        (
            found.home.title_id,
            found.best.anime.anilist_id,
            where.season if where else None,
            where.episode if where else None,
            where.last if where else None,
            found.best.confidence,
            _guesses_json(found.ranked),
            stamp,
            facts.id,
        ),
    )


def _mark_unsure(
    conn: sqlite3.Connection, files: Iterable[FileFacts], ranked: list[Guess], stamp: str
) -> None:
    """Files left for the owner, with the guesses. Part of the caller's transaction."""
    state = "unsure" if ranked else "none"
    conn.executemany(
        """UPDATE files SET title_id = NULL, season = NULL, episode = NULL, episode_end = NULL,
                  part = NULL, matched = ?, confidence = ?, guesses = ?, identified_at = ?
           WHERE id = ? AND pinned = 0""",
        [
            (state, ranked[0].confidence if ranked else None, _guesses_json(ranked), stamp, f.id)
            for f in files
        ],
    )


def _mark_refused(conn: sqlite3.Connection, group: Group, ranked: list[Guess]) -> int:
    """Files a service refused to look up: the next scan asks again. Until then those without a
    match wait for the owner too. Returns how many do."""
    waiting = ("unsure" if ranked else "none", ranked[0].confidence if ranked else None)
    with conn:
        return conn.executemany(
            """UPDATE files SET matched = ?, confidence = ?, guesses = ?
               WHERE id = ? AND matched IS NULL""",
            [(*waiting, _guesses_json(ranked), facts.id) for facts in group.files],
        ).rowcount


def _guesses_json(ranked: list[Guess]) -> str:
    return json.dumps([_saved(guess) for guess in ranked[:_SHOWN_GUESSES]])


def _saved(guess: Guess) -> dict[str, object]:
    """A guess as the review screen shows it (api/review.py's Guess)."""
    entry = guess.anime
    media, number = entry.tmdb or (None, None)  # a show or film only TMDB knows
    return {
        "anilistId": entry.anilist_id,
        "tmdbType": media,
        "tmdbId": number,
        "title": entry.title,
        "kind": entry.kind.value if entry.kind else None,
        "year": entry.year,
        "episodes": entry.episodes,
        "minutes": entry.minutes,
        "cover": entry.cover,
        "confidence": guess.confidence,
        "reasons": list(guess.reasons),
    }


def _starts_with(name: str, entry: Anime) -> bool:
    """Whether a name is one of an entry's with more after it: "Pokemon Kanto" is Pokémon's."""
    return any(after_name(name, title) for title in entry.titles)


def _stands_alone(group: Group, ranked: list[Guess]) -> bool:
    """Whether a group is surely a series or a film: an OVA or a special may be its show's, which
    has to be in the library first."""
    best = sure_of(group, ranked)
    return best is not None and best.anime.kind in (TitleKind.SERIES, TitleKind.MOVIE)


def _series_last(ranked: list[Guess]) -> int:
    """Sort key: series first (0), everything else after (1)."""
    best = ranked[0].anime.kind if ranked else None
    return 0 if best is TitleKind.SERIES else 1
