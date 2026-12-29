"""Working out which anime each video is: grouping files that look like the same anime, scoring
AniList's entries against them, and picking the same show or film on TMDB. What AniList's search
can't find by a name, TMDB's may: its shows and films are scored against the files too, and
AniList's entries for them are guesses no surer than that. One AniList doesn't list at all is a
guess of TMDB's own.

A series' films share its name, so a film goes by its own: with or without the series' before it,
by its year, and by its length. Its series' films are scored all together, and as they're named
much alike, as long as each other and a year apart, a name that's only nearly a film's is that
film's by its own year alone, never by the year next to it.

Every guess gets a confidence from 0 to 100 and the reasons for it, in the words the review screen
shows. Kura accepts a guess on its own only when it's sure; the rest wait for the owner.
"""

import itertools
import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from difflib import SequenceMatcher
from pathlib import PurePath

from kura.core.catalog import Anime, Hit, TitleKind, tmdb_only
from kura.core.names import Kind, ParsedName, numbered_twice, of_how_many, told_in_parts
from kura.core.seasons import beside_its_show
from kura.core.words import (
    ROMAN,
    after_name,
    before_name,
    both_names,
    normalize,
    numbered,
    short_for,
)

SURE = 75  # a guess at least this confident is taken without asking
WORTH_SHOWING = 15  # guesses below this aren't shown on the review screen
CLEAR = 10  # how far ahead of another film of nearly its name a film must be to be taken so
FILM_LENGTH = 40  # minutes: a special this long is filed among the films as often as not
FILMS_NAME = 0.9  # how alike a film's name has to be to be taken by it alone


@dataclass(frozen=True)
class FileFacts:
    """What Kura knows about one video before identifying it."""

    id: int
    path: PurePath
    parsed: ParsedName
    minutes: float | None  # its length, once ffprobe has read it


@dataclass(frozen=True)
class Group:
    """Files that look like the same anime, looked up together."""

    query: str  # the name to search for: "Dragon Ball Z"
    year: int | None
    movie: bool  # every file looks like a film
    files: tuple[FileFacts, ...]
    series: str | None = None  # a numbered film's series, whose name its own follows
    aka: tuple[str, ...] = ()  # the other ways a film's name reads
    inside: str | None = None  # the show whose folder it's in: a film's series, a season's show
    season_name: str | None = None  # its season's own name, where no number says which it is
    dated: int | None = None  # the year most of its files give after their numbers: a hint
    beside: bool = False  # a film whose own file is in the same folder: this may be anything

    @property
    def longest_episode(self) -> int | None:
        """The highest number its files give: in its season, when a number gives both ("Season
        3\\312")."""
        known: list[int] = []
        for parsed in (f.parsed for f in self._episodes):
            if (number := parsed.episode_end or parsed.episode) is not None:
                both = parsed.season is None and number // 100 == parsed.folder_season
                known.append(number % 100 if both and number % 100 else number)
        return max(known) if known else None

    @property
    def unseasoned(self) -> set[int]:
        """The numbers of its episodes that no season goes with."""
        return {
            parsed.episode
            for parsed in (f.parsed for f in self._episodes)
            if parsed.episode and _season(parsed) is None
        }

    @property
    def minutes(self) -> float | None:
        """How long an episode is, or a film: one in pieces (CD1, CD2), as a special may be too,
        is as long as they are together."""
        pieces = {f.parsed.piece: f.minutes for f in self.files if f.parsed.piece and f.minutes}
        if (self.movie or self.series) and len(pieces) > 1:
            return sum(pieces.values())
        lengths = [f.minutes / _held(f.parsed) for f in self._episodes if f.minutes]
        return statistics.median(lengths) if lengths else None

    @property
    def _episodes(self) -> Sequence[FileFacts]:
        """The files that say how many episodes a series has, and how long they are: not its
        specials, which have numbers and lengths of their own. All of them when none is one."""
        return [f for f in self.files if f.parsed.kind is Kind.EPISODE] or self.files

    @property
    def specials(self) -> bool:
        """Whether every file is a special."""
        return all(f.parsed.kind is Kind.SPECIAL for f in self.files)

    @property
    def in_pieces(self) -> bool:
        """Whether its files are pieces of one film."""
        return self.movie and len({f.parsed.piece for f in self.files} - {None}) > 1

    @property
    def ripped(self) -> bool:
        """Whether a disc ripper named the files, which are a film as one of the disc's titles."""
        return self.movie and any(f.parsed.ripped is not None for f in self.files)

    @property
    def season_zero(self) -> bool:
        """Whether every file is in its show's season 0, as media server apps number specials."""
        return all(f.parsed.season == 0 or f.parsed.folder_season == 0 for f in self.files)

    @property
    def own_named(self) -> bool:
        """Whether its files are specials that go by names that may be all their own: "Mega
        Evolution Special", in the folder of its show."""
        return all(_own_named(f.parsed) for f in self.files)

    @property
    def of_a_show(self) -> bool:
        """Whether the group's name is its files' show's, and not an OVA's or a special's own:
        each is in the show's season 0, or has a title of its own after the show's name."""
        return all(
            f.parsed.season == 0 or f.parsed.folder_season == 0 or f.parsed.episode_title
            for f in self.files
        )


@dataclass(frozen=True)
class Guess:
    anime: Anime
    confidence: int  # 0 to 100
    reasons: tuple[str, ...]  # "Title matches", "1989 fits", …
    alike: float = 0.0  # how alike the entry's names and the files' are, 0 to 1


@dataclass(frozen=True)
class _Key:
    """What files have in common to be looked up together."""

    name: str  # normalized
    part: str | None
    movie: bool
    year: int | None
    season_name: str  # normalized; empty when a number says which season it is, or nothing does
    folder: str  # normalized: the one that says what the file is, or whose (_told_by)
    rest: str  # normalized: what a film's name goes on with after its year
    inside: str  # normalized: the show whose folder an unnamed file's is in ("Bonus Round\\01")
    ripped: int | None  # which of a disc's titles it is, as the film is only one of them


def group_files(files: Iterable[FileFacts]) -> list[Group]:
    """Files that look like the same anime, by their title (from the name or the folder), by
    whether they're films, by the year their names give, as a remake takes its name again, and by
    part: "Season 3 Part 2" numbers its episodes from 1 again, so it is looked up on its own, and
    so is a season with a name and no number ("Pokemon\\02 - Orange Islands"). A series' files
    without a year go with the one year its other files give; beside two (a series and its
    remake), they're looked up alone. Files without any title can't be looked up, so they're
    left out."""
    grouped: dict[_Key, list[FileFacts]] = {}
    names: dict[_Key, Counter[str]] = {}
    told = by_their_folders_show(told_apart(files))
    films = {facts.path.parent for facts in told if _its_folders_film(facts.parsed)}
    for facts in told:
        parsed = facts.parsed
        title = parsed.best_title
        if not title or parsed.kind in (Kind.EXTRA, Kind.DVD):
            continue
        movie = parsed.kind is Kind.MOVIE
        season_name = parsed.season_name if not movie and _season(parsed) is None else None
        called = normalize(season_name or "")
        folder = f"{normalize(told)} {parsed.folder_year}" if (told := _told_by(parsed)) else ""
        rest = normalize(parsed.episode_title or "") if movie else ""
        inside = normalize(parsed.inside or "") if parsed.title is None else ""
        part, ripped = _part_words(parsed), parsed.ripped
        key = _Key(normalize(title), part, movie, parsed.year, called, folder, rest, inside, ripped)
        grouped.setdefault(key, []).append(facts)
        names.setdefault(key, Counter())[title] += 1
    for key in [key for key in grouped if key.year is None and not key.movie]:
        dated = [o for o in grouped if o.year is not None and replace(o, year=None) == key]
        if len(dated) == 1:  # "Fruits Basket S02E03" beside "Fruits Basket (2019)"
            grouped[dated[0]] += grouped.pop(key)
            names[dated[0]] += names.pop(key)
    groups: list[Group] = []
    for key, members in grouped.items():
        title = names[key].most_common(1)[0][0]  # the spelling most files use
        shows = (_films_show(f.parsed) if key.movie else f.parsed.inside for f in members)
        groups.append(
            Group(
                query=f"{title} {key.part}" if key.part else title,
                year=key.year,
                movie=key.movie,
                files=tuple(members),
                series=_most(f.parsed.series for f in members),
                aka=tuple(_unique(way for f in members for way in f.parsed.aka)),
                inside=_most(shows),
                season_name=_most(f.parsed.season_name for f in members)
                if key.season_name
                else None,
                dated=_dated(members),
                beside=key.movie and all(f.path.parent in films for f in members),
            )
        )
    return sorted(
        groups,
        key=lambda group: (
            group.query.casefold(),
            group.movie,
            group.season_name or "",
            group.year or 0,
        ),
    )


def by_their_folders_show(files: Iterable[FileFacts]) -> list[FileFacts]:
    """Files with those of a season's folder that are called by their own titles, each another
    ("Cowboy Bebop\\Season 1\\Asteroid Blues - 01"), as episodes of the folder's show. Beside
    others that go by the show's name, and among specials, only a code says that they are:
    "Quiz 2" may be anything."""
    told = list(files)
    seasons: dict[PurePath, list[int]] = defaultdict(list)
    by_code: set[PurePath] = set()  # the folders where only a code says so
    for at, facts in enumerate(told):
        parsed, folder = facts.parsed, facts.path.parent
        if own_title_first(parsed) is not None:
            seasons[folder].append(at)
        elif parsed.kind is Kind.EPISODE:
            by_code.add(folder)
        if parsed.folder_season == 0:
            by_code.add(folder)
    for folder, those in seasons.items():
        held = [at for at in those if told[at].parsed.season is not None or folder not in by_code]
        titles = {normalize(told[at].parsed.title or "") for at in held}
        numbers = {told[at].parsed.episode for at in held}
        if len(titles) >= _SEVERAL and len(titles) * 2 > len(numbers):
            for at in held:
                told[at] = replace(told[at], parsed=as_its_shows(told[at].parsed))
    return told


_SEVERAL = 3  # names: a season's files called three ways are called by their own titles


def _own_named(parsed: ParsedName) -> bool:
    return parsed.kind is Kind.SPECIAL and bool(parsed.aka) and parsed.episode_title is None


def own_title_first(parsed: ParsedName) -> str | None:
    """The own title of an episode in a season's folder whose name has it where a show's is: what
    it says before its number, without its show's name after it. None when that is its show's
    name, or the folder isn't a season's."""
    title, show = parsed.title, parsed.folder_title
    in_season = parsed.folder_season is not None or parsed.season_name
    if not (title and show and in_season and parsed.kind in (Kind.EPISODE, Kind.SPECIAL)):
        return None
    names = both_names(show)
    if parsed.episode is None or any(after_name(title, name) is not None for name in names):
        return None
    return next((own for name in names if (own := before_name(title, name))), title)


def as_its_shows(parsed: ParsedName) -> ParsedName:
    """An episode called by its own title (`own_title_first`), as one of its folder's show."""
    return replace(parsed, title=None, episode_title=own_title_first(parsed))


def told_apart(files: Iterable[FileFacts]) -> list[FileFacts]:
    """Files whose names give two numbers, "Naruto - 02 - Episode 5", with the first as the
    episode's where a show's files say so together: each has its own, and the two go up in step.
    Otherwise it stays the season's, as it is when several share it."""
    told = list(files)
    shows: dict[str, dict[int, set[int]]] = {}
    twice: dict[int, tuple[str, int]] = {}
    for at, facts in enumerate(told):
        episode = facts.parsed.episode
        if episode is not None and (found := numbered_twice(facts.path, facts.parsed)):
            twice[at] = found
            shows.setdefault(normalize(found[0]), {}).setdefault(found[1], set()).add(episode)
    for at, (show, number) in twice.items():
        if _in_step(shows[normalize(show)]):
            parsed = told[at].parsed
            own = f"Episode {parsed.episode}"
            parsed = replace(parsed, title=show, episode=number, episode_title=own)
            told[at] = replace(told[at], parsed=parsed)
    return told


def _in_step(numbers: dict[int, set[int]]) -> bool:
    """Whether the first of two numbers counts a show's episodes, by the second ones each comes
    with: alone it does when both are the same."""
    pairs = [(first, *seconds) for first, seconds in sorted(numbers.items())]
    if any(len(pair) > 2 for pair in pairs):
        return False
    if len(pairs) == 1:
        return pairs[0][0] == pairs[0][1]
    steps = [(b[0] - a[0]) == (b[1] - a[1]) for a, b in itertools.pairwise(pairs)]
    return sum(steps) * 2 > len(steps)


def _dated(files: Sequence[FileFacts]) -> int | None:
    """The year most of a group's files give after their numbers: "Fruits Basket - 05 (2019)".
    Years that differ are the episodes' own, and one file's may be its title's."""
    year = _most(facts.parsed.dated for facts in files)
    return year if sum(f.parsed.dated == year for f in files) * 2 > len(files) else None


def gives_both(numbers: Collection[int]) -> bool:
    """Whether the numbers no season goes with give theirs too, as older releases number a series
    ("205" is season 2's fifth): several seasons', each from its first episode on. Any others may
    be the show's own count."""
    seasons: dict[int, set[int]] = defaultdict(set)
    for number in numbers:
        seasons[number // 100].add(number % 100)
    several = len(seasons) > 1 and 0 not in seasons
    return several and all(
        0 not in held and 1 in held and len(held) >= A_RUN for held in seasons.values()
    )


A_RUN = 3  # files of a season: fewer may be the show's 101st and 201st


def _held(parsed: ParsedName) -> int:
    """How many episodes a file holds, as its name says."""
    if parsed.episode is None or parsed.episode_end is None:
        return 1
    return 1 + max(parsed.episode_end - parsed.episode, 0)


def _told_by(parsed: ParsedName) -> str | None:
    """The folder a film goes by, its own with its year, when its file's name says nothing of it:
    a disc's title, or a release's short name ("Akira (1988)\\title_t00"). And the one of a
    special that goes by its own name: any show may have a "New Year Special"."""
    folder = parsed.folder_title
    if _own_named(parsed):
        return folder
    if parsed.kind is not Kind.MOVIE or folder is None or parsed.folder_year is None:
        return None
    said = normalize(parsed.title or folder).split()
    return None if set(said) & set(normalize(folder).split()) else folder


def _its_folders_film(parsed: ParsedName) -> bool:
    """Whether a file is the film its folder is named for, with its year, by its own name too."""
    named = parsed.kind is Kind.MOVIE and parsed.folder_year is not None and parsed.ripped is None
    return named and _told_by(parsed) is None


def of_shows(group: Group) -> list[Group]:
    """The files of a group that go by titles of their own, as those of each show they may be of,
    to ask in turn: the one their name gives before its year ("Pokemon (1997) - Mewtwo
    Returns"), the one whose folder they're in ("Pokemon\\Mega Evolution Special"), and the one
    that folder is in. Episodes do so in a season's folder alone. None for files that go by their
    show's name."""
    first = group.files[0].parsed
    if not (group.movie or group.own_named):
        its = _by_its_seasons_folder(group)
        return [its] if its else []
    shows = [(first.folder_title, first.folder_year), (group.inside, None)]
    if group.movie and first.episode_title:
        shows.insert(0, (group.query, group.year))
    asked: dict[str, Group] = {}
    for show, year in shows:
        if show and normalize(show) not in asked:
            asked[normalize(show)] = as_a_shows(group, show, year)
    return list(asked.values())


def _by_its_seasons_folder(group: Group) -> Group | None:
    """Episodes in a season's folder that go by another name than its show's, by the show's:
    "Cowboy Bebop\\Season 1\\Asteroid Blues - S01E01", or in short "…\\Season 1\\cb.s01e01"."""
    first = group.files[0].parsed
    if first.folder_title is None:
        return None
    if any(own_title_first(facts.parsed) is None for facts in group.files):
        return None
    files = tuple(replace(facts, parsed=as_its_shows(facts.parsed)) for facts in group.files)
    return Group(first.folder_title, first.folder_year, False, files, inside=first.inside)


def as_a_shows(group: Group, show: str, year: int | None = None) -> Group:
    """Files that go by titles of their own, as a show's (`show`, of this `year`): a film as an
    episode or a special, by its name, and only a special when it can't be an episode."""
    kind = Kind.SPECIAL if group.own_named or not maybe_an_episode(group) else Kind.EPISODE
    files: list[FileFacts] = []
    for facts in group.files:
        parsed = facts.parsed
        its = replace(parsed, kind=kind, title=None, aka=())
        if group.movie:
            its = replace(its, dated=None if parsed.episode_title else parsed.year)
        if group.movie or not short_for(parsed.title or "", show):  # "CB Special 2": a number
            whole = parsed.episode_title or whole_name(group, parsed)
            its = replace(its, episode=None, episode_title=after_name(whole, show) or whole)
        files.append(replace(facts, parsed=its))
    return Group(show, year, False, tuple(files))


def maybe_an_episode(group: Group) -> bool:
    """Whether files read as a film may as well be an episode: shorter than one, and of no year
    but their show's."""
    its_year = None if group.files[0].parsed.episode_title else group.year
    return its_year is None and (group.minutes or FILM_LENGTH) < FILM_LENGTH


def whole_name(group: Group, parsed: ParsedName) -> str:
    """All that a file read as a film or a special is called: "Mega Evolution Special"."""
    return parsed.aka[0] if group.own_named else group.query


def any_length(group: Group) -> Group:
    """A group to look up whatever its files' lengths say: a special may be as long as any."""
    files = tuple(replace(facts, minutes=None) for facts in group.files)
    return replace(group, files=files)


def in_parts(group: Group) -> Group | None:
    """A film's parts as the episodes of the series they may be of, by its name: "Golden Boy - Part
    2" as the second of "Golden Boy"."""
    files: list[FileFacts] = []
    for facts in group.files:
        if (told := told_in_parts(facts.parsed, facts.path.stem)) is None:
            return None
        files.append(replace(facts, parsed=told))
    first = files[0].parsed
    if first.best_title is None:
        return None
    its_folders = normalize(first.best_title) == normalize(first.folder_title or "")
    year = first.year or (first.folder_year if its_folders else None)
    return Group(first.best_title, year, False, tuple(files), inside=first.inside)


def are_all_of(group: Group, entry: Anime) -> bool:
    """Whether the parts files say they are (`in_parts`) are an entry's episodes: as many as their
    names say there are ("2 of 6"), or else those of a short one with no other season, as long as
    the files. A special's parts are no series' episodes."""
    episodes = entry.episodes or 0
    others = {TitleKind.MOVIE, TitleKind.SERIES} if group.specials else {TitleKind.MOVIE}
    if entry.kind in others or max(f.parsed.episode or 0 for f in group.files) > episodes:
        return False
    fits = None
    if group.minutes and entry.minutes:
        fits = abs(group.minutes - entry.minutes) <= entry.minutes * 0.25
    said = {of_how_many(facts.path.stem) for facts in group.files}
    if said == {None}:
        alone = not any(each.relation in ("PREQUEL", "SEQUEL") for each in entry.related)
        return fits is True and alone and episodes <= _A_SHORT_SERIES
    return fits is not False and said == {episodes}


_A_SHORT_SERIES = 13  # episodes at most


def by_its_folder(group: Group) -> Group | None:
    """A film whose name says nothing of the folder it's in, by the folder's name and year. It
    may be something else of the film's, so only its length makes it sure (`as_long_as`), and
    nothing does `beside` the film itself."""
    first = group.files[0].parsed
    folder = _told_by(first)
    if folder is None or not group.movie:
        return None
    return Group(folder, first.folder_year, True, group.files, inside=first.inside)


def as_long_as(group: Group, entry: Anime) -> bool:
    """Whether files are as long as an entry, or nearly: a disc may run a little faster, and a cut
    be a little longer."""
    minutes, expected = group.minutes, entry.minutes
    if not minutes or not expected:
        return False
    return abs(minutes - expected) <= max(3, expected * 0.1)


def as_season(
    group: Group, number: int, show: str | None = None, *, goes_on: bool = False
) -> Group:
    """A group as one season of its show: its files whose names give no season are in that one, or
    counted from its first on into the seasons after it (`goes_on`). With `show`, it's looked up
    by the show's name, not by the season's; the year a later season gives is its own, not the
    show's."""
    files = tuple(
        replace(facts, parsed=replace(facts.parsed, folder_season=number, goes_on=goes_on))
        if facts.parsed.kind is Kind.EPISODE and _season(facts.parsed) is None
        else facts
        for facts in group.files
    )
    if show is None:
        return replace(group, files=files, season_name=None)
    year, dated = (group.year, group.dated) if number == 1 else (None, None)
    return Group(show, year, group.movie, files, dated=dated)


def season_words(group: Group, *shows: str) -> str | None:
    """What a group's name says of its season beside its show's (see beside_its_show)."""
    return beside_its_show(group.query, shows, group.inside, group.season_name)


def a_part_of(group: Group, entry: Anime) -> bool:
    """Whether a group is named for one part of the show it was matched with, by the show's name
    and the part's: "Pokemon\\Orange Islands", or AniList's "Pokémon: The Johto Journeys" for all
    of Pokémon. Its numbers may count from 1 again in each part, so they alone say little."""
    if group.season_name:
        return not _another_name(group, group.season_name, entry)
    said, theirs = normalize(group.query), {normalize(title) for title in entry.titles}
    if group.inside and normalize(group.inside) in theirs and said not in theirs:
        return True
    long = (entry.episodes or 0) >= LONG_SHOW and said in theirs
    return long and any(after_name(group.query, title) for title in entry.titles)


LONG_SHOW = 100  # episodes: AniList keeps shows this long as one entry, whatever their parts


def _another_name(group: Group, part: str, entry: Anime) -> bool:
    """Whether the name of a part is all of its show's, a longer one or another: "Demon Slayer
    Kimetsu no Yaiba\\Demon Slayer - 05". A long show's longer names are its parts' own."""
    ways = [part]
    if (entry.episodes or 0) < LONG_SHOW:
        ways.append(f"{group.query} {part}")
    return any(similarity(way, title) >= _NAMESAKE for way in ways for title in entry.titles)


def _most[T](values: Iterable[T | None]) -> T | None:
    """What most files say, of those that say anything."""
    counted = Counter(value for value in values if value)
    return counted.most_common(1)[0][0] if counted else None


def _films_show(parsed: ParsedName) -> str | None:
    """The series a film is one of, as its name or its folders say: "Pokemon" for one in
    "Pokemon\\Movies". A folder called as the film is, is the film's own."""
    if show := parsed.series or parsed.inside:
        return show
    own, folder = parsed.best_title or "", parsed.folder_title
    return folder if folder and normalize(folder) != normalize(own) else None


def _season(parsed: ParsedName) -> int | None:
    return parsed.season if parsed.season is not None else parsed.folder_season


def names(group: Group) -> list[str]:
    """The ways a group's name reads, to score what's found against: its name; each of two names
    when it gives one in brackets after the other ("Kimetsu no Yaiba (Demon Slayer)"); and for a
    numbered film ("Dragon Ball Z: Battle of Gods, UNCut", or a series' special looked up by its
    own name) also its name up to a comma and its own name alone, with the series' initials
    written out: "DB Super BROLY" among Dragon Ball Z's films is "Dragon Ball Super BROLY". Last
    come the other ways a film's name reads, and the name after the show's whose folder it's in:
    "Indigo League" in Pokemon's is "Pokemon: Indigo League"."""
    texts = [*both_names(group.query)]
    own = group.query.removeprefix(f"{group.series}: ") if group.series else group.query
    if group.series and own != group.query:
        first = own.split(",")[0].strip()
        texts += [f"{group.series} {first}", own, first]
        texts += [text for part in (own, first) if (text := spelled_out(part, group.series))]
    texts += group.aka
    if group.inside and after_name(group.query, group.inside) is None:
        texts.append(f"{group.inside}: {group.query}")
    return _unique(texts)


def searches(group: Group) -> list[str]:
    """What to ask AniList for a group, in turn while nothing it finds is sure: the ways its name
    reads (`names`), first of all with the year that may be a film's name's own: "Pokemon 2000"
    is of 1999. AniList finds nothing for a name with a word none of an entry's names has, such as
    a release's own "UNCut" or "DB" for Dragon Ball."""
    return sorted(names(group), key=lambda text: not _ends_with_its_year(group, text))


def _ends_with_its_year(group: Group, text: str) -> bool:
    return group.movie and group.year is not None and text.endswith(f" {group.year}")


def films_of(group: Group) -> str | None:
    """The series whose films a film is one of, to ask AniList for all of them at once: one
    answer may do for a whole folder, and finds a film whose name a search wouldn't. None for a
    film that says no series, and for episodes."""
    return (group.series or group.inside) if group.movie else None


def spelled_out(text: str, series: str) -> str | None:
    """`text` with the series' initials at its start written out: "DB Super BROLY" in Dragon
    Ball Z is "Dragon Ball Super BROLY", "DBZ Kai" "Dragon Ball Z Kai". None without them."""
    first, _, rest = text.partition(" ")
    words = series.split()
    if not (first.isalpha() and first.isupper() and 2 <= len(first) <= len(words)):
        return None
    if first != "".join(word[0] for word in words[: len(first)]).upper():
        return None
    return " ".join([*words[: len(first)], rest]).strip()


def _unique(texts: Iterable[str]) -> list[str]:
    unique: dict[str, str] = {}
    for text in texts:
        if words := normalize(text):  # each asked once, and nothing asked for no name
            unique.setdefault(words, text)
    return list(unique.values())


def respelled(text: str, entries: Sequence[Anime]) -> str | None:
    """`text` with a word that the entries' names write as two written their way: "Dragonball
    GT" is "dragon ball gt" beside an entry called "Dragon Ball". None when nothing changes."""
    split: dict[str, str] = {}
    for entry in entries:
        for title in entry.titles:
            for first, second in itertools.pairwise(normalize(title).split()):
                split.setdefault(first + second, f"{first} {second}")
    words = normalize(text).split()
    put = [split.get(word, word) for word in words]
    return " ".join(put) if put != words else None


def _part_words(parsed: ParsedName) -> str | None:
    """ "Season 3 Part 2" for a file from a later part, else None."""
    if parsed.part is None or parsed.part < 2:
        return None
    season = parsed.season if parsed.season is not None else parsed.folder_season
    return f"Season {season} Part {parsed.part}" if season else f"Part {parsed.part}"


def guesses(
    group: Group,
    entries: Sequence[Anime],
    others: Sequence[Anime] = (),
    *,
    least: int = WORTH_SHOWING,
) -> list[Guess]:
    """AniList's entries as guesses for a group, most confident first: those a search for its
    name found, best first, and `others` found beside them, such as its series' films, one of
    which is sure by its own name, or by its count and year, and no less. Each is scored with the
    rest beside it: a season's sequels among them count for files numbered straight through the
    show. One less sure than `least` is left out."""
    known = {entry.id for entry in entries}
    beside = [entry for entry in others if entry.id not in known]
    every = [*entries, *beside]
    found = [_guess(group, entry, rank, every) for rank, entry in enumerate(entries)]
    found += [_guess(group, entry, None, every, beside=True) for entry in beside]
    found.sort(key=lambda guess: guess.confidence, reverse=True)
    return [guess for guess in found if guess.confidence >= least]


def sure_of(group: Group, ranked: Sequence[Guess]) -> Guess | None:
    """The guess Kura takes without asking, if any: the best (`ranked` comes most confident
    first) when it's SURE or more. A film has to be clearly ahead too, of another of its name,
    and without a year of one whose name is nearly the same: "Mewtwo Strikes Back" and "Mewtwo
    Strikes Back - Evolution". One named by its count alone has to be ahead of any."""
    if not ranked or ranked[0].confidence < SURE:
        return None
    best, *others = ranked
    if group.movie:
        near = _SAME_NAME if group.year else _NEARLY_ITS_NAME
        if _COUNTED.fullmatch(group.query):
            near = 1.0  # what else its name is like, says nothing
        for other in others:
            if best.alike - other.alike <= near and best.confidence - other.confidence < CLEAR:
                return None
    return best


_SAME_NAME = 0.02  # names this alike are the same name, as far as telling films apart goes
_NEARLY_ITS_NAME = 0.15


def less_sure(ranked: Sequence[Guess], than: int) -> list[Guess]:
    """Guesses for the owner to look at, however well they fit."""
    return [replace(each, confidence=min(each.confidence, than - 1)) for each in ranked]


def unless_parts(found: Sequence[tuple[Group, list[Guess]]]) -> list[tuple[Group, list[Guess]]]:
    """Groups and their guesses, told by AniList alone. It has several seasons of a long anime in
    one entry, and doesn't say so: groups named otherwise that are all surely that one, and
    number their episodes alike ("Pokemon Journeys - 01", "Pokemon Master Journeys - 01"), are as
    likely its seasons, each counted from 1, as copies of each other. None of them is sure, nor
    is one with the same number in many folders. The show's own files stay sure beside a folder
    named for a part of it, which says so (`season_name`)."""
    long: dict[int, list[int]] = defaultdict(list)
    for at, (group, ranked) in enumerate(found):
        best = sure_of(group, ranked)
        if best and best.anime.kind is TitleKind.SERIES:
            episodes = best.anime.episodes
            if episodes is None or episodes >= _SEVERAL_SEASONS:
                long[best.anime.id].append(at)
    parts: set[int] = set()
    for together in long.values():
        parts |= {at for at in together if _in_many_folders(found[at][0])}
        for one, other in itertools.combinations(together, 2):
            ours, theirs = found[one][0], found[other][0]
            if (ours.season_name is None) != (theirs.season_name is None):
                continue
            alike = _whole_name(ours) == _whole_name(theirs)
            if not alike and _numbers_held(ours) & _numbers_held(theirs):
                parts |= {one, other}
    return [
        (group, less_sure(ranked, SURE)) if at in parts else (group, ranked)
        for at, (group, ranked) in enumerate(found)
    ]


_SEVERAL_SEASONS = 60  # episodes: a longer entry of AniList's is more than one season elsewhere
_MANY_FOLDERS = 3


def _whole_name(group: Group) -> str:
    return normalize(f"{group.query} {group.season_name or ''}")


def _numbers_held(group: Group) -> set[tuple[int, int]]:
    """The episodes a group's files give, by the season in their names (the first without one)."""
    held = [facts.parsed for facts in group.files if facts.parsed.kind is Kind.EPISODE]
    return {(_season(each) or 1, each.episode) for each in held if each.episode is not None}


def _in_many_folders(group: Group) -> bool:
    folders: dict[tuple[int, int], set[str]] = defaultdict(set)
    for facts in group.files:
        for number in _numbers_held(replace(group, files=(facts,))):
            folders[number].add(facts.path.parent.name.casefold())
    return any(len(names) >= _MANY_FOLDERS for names in folders.values())


def merged(*rankings: Sequence[Guess]) -> list[Guess]:
    """Guesses from several lookups as one ranking, most confident first: each entry once, at its
    surest."""
    best: dict[int, Guess] = {}
    for ranking in rankings:
        for guess in ranking:
            known = best.get(guess.anime.id)
            if known is None or guess.confidence > known.confidence:
                best[guess.anime.id] = guess
    return sorted(best.values(), key=lambda guess: guess.confidence, reverse=True)


def tmdb_fit(group: Group, hit: Hit, rank: int, aliases: Sequence[str] = ()) -> int:
    """How well a show or film TMDB found fits a group's files, from 0 to 100: its names (and the
    other names TMDB knows it by, `aliases`) against the ways the files' name reads, its year,
    whether it's a film as they are, and whether it's Japanese animation."""
    known = [title for title in (hit.title, hit.original_title, *aliases) if title]
    name = _alike(group, known)
    score = name * 70
    if _year_fits(group, hit.year, known):
        score += 15
    elif group.year and hit.year:
        score += 5 if abs(group.year - hit.year) == 1 else -25
    # TMDB has a special as its show's, or as a film of its own.
    score += 10 if group.specials or (hit.media == "movie") == group.movie else -20
    score += 8 if hit.animation else -15
    score += 7 if hit.japanese else -5
    score += 5 if rank == 0 else 0
    if _anothers_name(group, name, hit.year, known):
        score = min(score, SURE - 1)  # as an entry of AniList's
    if _of_another_number(group, known):
        score = min(score, SURE - 1)
    if _counted_otherwise(group, hit.year, known):
        score = min(score - 20, SURE - 1)
    return max(0, min(100, round(score)))


def names_on_anilist(hit: Hit) -> list[str]:
    """What to ask AniList for a show or film TMDB found, in turn: its names, and for a film the
    shorter ways they read, as AniList finds nothing for a name longer than its own: "Pokémon
    4Ever" of "Pokémon 4Ever: Celebi - Voice of the Forest", and its own name alone. Its series'
    name alone would find the series."""
    names = [hit.title, hit.original_title]
    if hit.media == "movie":
        ends = [found.start() for found in _BETWEEN.finditer(hit.title)]
        shorter = [hit.title[:end] for end in reversed(ends)]
        names += [each for each in shorter if _BETWEEN.search(each) or re.search(r"\d", each)]
        names += _BETWEEN.split(hit.title)[1:][-1:]
        # "劇場版ポケットモンスター ミュウツーの逆襲": the film's name comes last.
        names += _JAPANESE_LAST.findall(hit.original_title)
    return _unique(names)


_JAPANESE_LAST = re.compile(r"\s([^\x00-\x7f]{3,})$")


def through_tmdb(group: Group, hit: Hit, fit: int, entries: Sequence[Anime]) -> list[Guess]:
    """AniList's entries for a show or film TMDB found by a group's name, as guesses: scored as if
    the files bore TMDB's names for it, and no surer than it fits them (`fit`)."""
    said = f"TMDB knows it as {hit.title}"
    found: list[Guess] = []
    for title in dict.fromkeys((hit.title, hit.original_title)):
        named = replace(group, query=title, series=None, aka=(), inside=None)
        found = merged(found, guesses(named, entries))
    capped = [
        replace(guess, confidence=min(guess.confidence, fit), reasons=(said, *guess.reasons))
        for guess in found
    ]
    return [guess for guess in capped if guess.confidence >= WORTH_SHOWING]


def tmdb_alone(
    group: Group,
    hit: Hit,
    fit: int,
    entries: Sequence[Anime],
    aliases: Sequence[str] = (),
) -> list[Guess]:
    """A show or film TMDB found by a group's name that AniList doesn't list (The Red Turtle, a
    co-production of Studio Ghibli's), as a guess of its own: scored as AniList's entries are, by
    every name TMDB knows it by (`aliases` its others), and no surer than it fits the files.

    Only animation, and only when none of AniList's `entries` for TMDB's names is it or goes by
    its name: AniList's namesake is the one an anime library means. Its episode count and length
    can't be checked as an entry's are, so without a year that fits it waits for the owner."""
    known = (hit.title, hit.original_title, *aliases)
    if not hit.animation or any(
        pick_hit(entry, [hit]) or name_fit(known, entry.titles, main_part=False) >= _NAMESAKE
        for entry in entries
    ):
        return []
    entry = tmdb_only(hit.media, hit.id, known, hit.first_aired, hit.poster)
    scored = _guess(group, entry, rank=None)  # TMDB's own rank is in `fit`
    ceiling = fit if _year_fits(group, hit.year, known) else min(fit, SURE - 1)
    guess = replace(
        scored,
        confidence=min(scored.confidence, ceiling),
        reasons=("Only TMDB knows it", *scored.reasons),
    )
    return [guess] if guess.confidence >= WORTH_SHOWING else []


_NAMESAKE = 0.9  # an AniList entry whose name is this alike goes by TMDB's find's name


def _guess(
    group: Group,
    entry: Anime,
    rank: int | None,
    found: Sequence[Anime] = (),
    *,
    beside: bool = False,
) -> Guess:
    """One entry scored against a group's files. `rank` is its place among what a search found,
    None for one found otherwise, and `found` all that was. `beside` says no search for the
    files' name found it: it's one of their series' films, listed all together."""
    name = _alike(group, entry.titles)
    score = name * 70
    reasons: list[str] = ["Title matches" if name >= 0.95 else f"Title {round(name * 100)}% alike"]
    # A series' specials came after it began, and are as many and as long as they are.
    its_specials = group.specials and (entry.kind is TitleKind.SERIES or group.season_zero)

    if _year_fits(group, entry.year, entry.titles):
        score += 15
        reasons.append(f"{group.year or group.dated} fits")
    elif group.year and entry.year:
        if abs(group.year - entry.year) == 1:
            score += 5
        elif not (its_specials and group.year > entry.year):
            score -= 25
            reasons.append(f"From {entry.year}, not {group.year}")

    score += _kind_fit(group, entry, reasons)

    longest = group.longest_episode
    if longest is not None and entry.episodes and not group.movie and not its_specials:
        run, goes_on = _run(entry, found)
        if longest <= entry.episodes:
            score += 10
            reasons.append(
                f"{_episodes(entry.episodes)} {'fits' if entry.episodes == 1 else 'fit'}"
            )
        # Files numbered on through its later seasons fit it, but no better than they'd fit a
        # remake whose seasons hold as many: nothing's added, nothing's taken away.
        elif longest <= run:
            reasons.append(f"{_episodes(run)} with its later seasons fit")
        elif goes_on:
            reasons.append("Its later seasons may hold the rest")  # past what AniList found
        elif not entry.airing and not gives_both(group.unseasoned):
            score -= 20
            reasons.append(f"Only {_episodes(entry.episodes)}, files go up to {longest}")

    minutes = group.minutes
    if minutes and entry.minutes and not its_specials:
        score += _length_fit(minutes, entry.minutes, film=group.movie, reasons=reasons)

    if rank == 0:
        score += 5  # AniList ranked it first
    if _anothers_name(group, name, entry.year, entry.titles, beside=beside):
        score = min(score, SURE - 1)
    if group.ripped and not as_long_as(group, entry):
        score = min(score, SURE - 1)  # a disc's other titles are ripped under the film's name too
    if group.in_pieces and group.year is None and not as_long_as(group, entry):
        score = min(score, SURE - 1)  # a series of the film's name may be told in parts
    if _of_another_number(group, entry.titles):
        score = min(score, SURE - 1)
    if _counted_otherwise(group, entry.year, entry.titles):
        score = min(score - 20, SURE - 1)
    return Guess(entry, max(0, min(100, round(score))), tuple(reasons), name)


def _anothers_name(
    group: Group, alike: float, year: int | None, titles: Sequence[str], *, beside: bool = False
) -> bool:
    """Whether a film's name may as well be another's of its series, which are named much alike,
    as long as each other and a year apart: it's only nearly a title's (`alike`), and no year
    that is the title's tells them apart. A year one off doesn't: "The Power of Us" of 2018 isn't
    "I Choose You!" of 2017. Nor does the year of a film no search for the name found (`beside`,
    one of its series' films), unless the name is its count: the one meant may not be among
    them, and a release may give the year it came out abroad, which is the next one's."""
    if not group.movie or alike >= FILMS_NAME:
        return False
    if group.year is None or not _year_fits(group, year, titles):
        return True
    return beside and not _COUNTED.fullmatch(group.query)


def _of_another_number(group: Group, titles: Sequence[str]) -> bool:
    """Whether a series' name ends in a number that the closest of a title's names hasn't:
    "Pokemon 2" is neither "Pokemon" nor "Pokemon (2019)", but may be the first one's season. A
    part's number doesn't count, as AniList may call the part by a name."""
    if group.movie or group.series or _A_PARTS.search(normalize(group.query)):
        return False
    *before, last = numbered(group.query).split() or [""]
    if not before or not last.isdecimal() or len(last) > _MOST_DIGITS:
        return False
    fits = [
        (similarity(group.query, title), int(last) in map(int, _DIGITS.findall(numbered(title))))
        for title in titles
    ]
    return bool(fits) and not max(fits)[1]


def _counted_otherwise(group: Group, year: int | None, titles: Sequence[str]) -> bool:
    """Whether a film named by its place in its series and its year ("Pokemon Movie 3 (2000)") is
    another than the one of these names and this year. Releases count a series' films in ways of
    their own, and give the year one came out abroad, so the two have to agree: its year, and its
    count, if any of the names has one."""
    found = _COUNTED.fullmatch(group.query) if group.movie and group.year else None
    if found is None:
        return False
    words = {word for title in titles for word in normalize(title).split()}
    counts = {int(word) for word in words if word.isdecimal() and len(word) < len("2000")}
    counts |= {at for at, word in enumerate(ROMAN, start=1) if len(word) > 1 and word in words}
    if counts and int(found["count"]) not in counts:
        return True
    return bool(found["word"]) and not _year_fits(group, year, titles)


_COUNTED = re.compile(
    r".*?\S\s+(?:(?:the\s+)?(?P<word>movie|film)\s+)?(?P<count>\d{1,2})", re.IGNORECASE
)
_A_PARTS = re.compile(r"\bpart \d+$")
_MOST_DIGITS = 3  # of a number that isn't a year


def _year_fits(group: Group, year: int | None, titles: Iterable[str]) -> bool:
    """Whether a group's year is the one a title is from (`year`), or for a film one in its name:
    "Pokémon the Movie 2000" is from 1999, "2001: A Space Odyssey" from 1968."""
    ours = group.year or group.dated
    if ours is None or year is None:
        return False
    named = group.movie and any(str(ours) in normalize(each).split() for each in titles)
    return ours == year or named


def _length_fit(minutes: float, expected: int, *, film: bool, reasons: list[str]) -> float:
    """How well a length fits the entry's. An episode's varies around its show's, and near enough
    is all it says. A film's is its own: the closer the better, though a disc may run a little
    faster, a cut differ, and an older film bring the short it was shown with."""
    off = minutes - expected
    fits, not_it = f"{round(minutes)} min fits", f"{round(minutes)} min, not {expected}"
    if not film:
        near = abs(off) <= max(3, expected * 0.25)
        reasons.append(fits if near else not_it)
        return 5 if near else -15
    if abs(off) <= max(2, expected * 0.02):
        reasons.append(fits)
        return 10
    if abs(off) <= max(3, expected * 0.1):
        reasons.append(fits)
        return 5
    reasons.append(not_it)
    return 0 if abs(off) <= expected * 0.25 or 0 < off <= _A_SHORT else -15


_A_SHORT = 30  # minutes at most of a short shown before a film


def _run(entry: Anime, found: Sequence[Anime]) -> tuple[int, bool]:
    """How many episodes a series and the seasons after it have together, as far as the entries
    found (`found`) know them, and whether more follow that they don't: AniList keeps every
    season apart, a release can number the whole show straight through ("My Hero Academia -
    159"). A season with several sequels goes on with the first to air."""
    known = {each.id: each for each in found}
    total, at, seen = 0, entry, {entry.id}
    while True:
        if at.episodes is None:
            return total, True  # still airing, or its count not known yet
        total += at.episodes
        sequels = sorted(
            (
                related
                for related in at.related
                if related.relation == "SEQUEL"
                and related.kind is TitleKind.SERIES
                and related.id not in seen
            ),
            key=lambda related: related.start or date.max,
        )
        if not sequels:
            return total, False
        following = known.get(sequels[0].id)
        if following is None:
            return total, True
        at = following
        seen.add(at.id)


def _kind_fit(group: Group, entry: Anime, reasons: list[str]) -> float:
    if entry.kind is None:
        return -10
    if group.movie:
        if entry.kind is TitleKind.MOVIE:
            reasons.append("A film, like the file")
            return 10
        if entry.kind is TitleKind.SERIES:
            return -30
        # An OVA or special is named as a film is, and either may be short.
        short = (group.minutes or FILM_LENGTH) < FILM_LENGTH
        return 0 if short or (entry.minutes or 0) >= FILM_LENGTH else -10
    if entry.kind is TitleKind.MOVIE:
        return -40
    if entry.kind in (TitleKind.OVA, TitleKind.SPECIAL):
        # Season 0 is a series': an OVA in it is looked up by its own name.
        return (-5 if group.season_zero else 10) if group.specials else -10
    return -5 if group.specials and not group.of_a_show else 5


def pick_hit(entry: Anime, found: Sequence[Hit]) -> tuple[Hit, int] | None:
    """The TMDB show or film that is `entry`, and how sure Kura is, or None when none fits.

    A later season or part on AniList is the same show on TMDB, so names are compared without
    "Season 3 Part 2", and the show may have started before the entry did, unless its name says
    when: "Fruits Basket (2019)" isn't the one of 2001. A film of another year is the entry by
    its name alone: its series' film of the year before, or after, is named much alike.
    """
    names = {base_title(title) for title in entry.titles} | set(entry.titles)
    named = [_ITS_YEAR.search(_SEASON_WORDS.sub("", title)) for title in entry.titles]
    began = {int(year[1]) for year in named if year}
    best: tuple[Hit, int] | None = None
    for rank, hit in enumerate(found):
        if began and hit.year and all(abs(hit.year - year) > 1 for year in began):
            continue
        name = max(
            similarity(own, theirs) for own in names for theirs in (hit.title, hit.original_title)
        )
        another_years = bool(entry.year and hit.year and hit.year != entry.year)
        if hit.media == "movie" and name < FILMS_NAME and another_years:
            continue  # "The Power of Us" of 2018 isn't "I Choose You!" of 2017
        score = name * 70
        if entry.year and hit.year:
            if hit.year == entry.year:
                score += 15
            elif hit.year < entry.year and hit.media == "tv":
                score += 5  # the show began with an earlier season
            elif abs(hit.year - entry.year) > 1:
                score -= 20
        score += 8 if hit.animation else -15
        score += 7 if hit.japanese else -5
        score += 5 if rank == 0 else 0
        confidence = max(0, min(100, round(score)))
        if best is None or confidence > best[1]:
            best = (hit, confidence)
    return best if best and best[1] >= _TMDB_SURE else None


_TMDB_SURE = 60

# "Season 3 Part 2", "2nd Season", "Part 2", "Cour 2", "The Final Season", "Final Chapters".
_SEASON_WORDS = re.compile(
    r"[\s:\-]*(?:\b(?:season|series)\s*\d+\b.*|\b\d+(?:st|nd|rd|th)\s+season\b.*|\bpart\s*\d+\b.*"
    r"|\bcour\s*\d+\b.*|\b(?:the\s+)?final\s+(?:season|chapters?)\b.*)$",
    re.IGNORECASE,
)


_ITS_YEAR = re.compile(r"\s*\(((?:19|20)\d{2})\)$")


def base_title(title: str) -> str:
    """The show's name without the season or part, or the year that tells it from its namesake:
    "Attack on Titan Season 3 Part 2" is "Attack on Titan", and "Fruits Basket (2019)" is
    "Fruits Basket"."""
    stripped = _ITS_YEAR.sub("", _SEASON_WORDS.sub("", title)).strip(" :-")
    return stripped or title


def _alike(group: Group, titles: Sequence[str]) -> float:
    """How alike a group's name and a title's names are, the closest two, from 0 to 1. A film,
    and a series' special looked up by its own name, goes by its own name too."""
    if group.movie or group.series:
        return max(_film_fit(names(group), titles), _own_name_fit(names(group), titles))
    return name_fit(names(group), titles)


def _own_name_fit(texts: Sequence[str], titles: Sequence[str]) -> float:
    """How well a film's own name fits a title's, whatever says its series before it: "Pokemon -
    The First Movie - Mewtwo Strikes Back" and "Mewtwo Strikes Back" are both "Pocket Monsters
    the Movie: Mewtwo Strikes Back". What comes before it has to be the title's too. A title the
    file's name only starts with ("Pokemon Heroes - Latios and Latias") is less sure: "Ghost in
    the Shell" isn't its sequel."""
    whole = {told for title in titles if (told := _told(title))}
    own = {told for title in titles for told in _own_names(title)}
    known = {word for title in titles for word in normalize(title).split()} | _FILMS_WORDS
    best = 0.0
    for text in texts:
        said = _told(text)
        for name in own | whole:
            if said != name and not said.endswith(f" {name}"):
                continue
            before = said.removesuffix(name).split()
            if all(word in known or word.isdecimal() for word in before):
                return _OWN_NAME
        parts = _BETWEEN.split(text)
        if any(_told(" ".join(parts[:count])) in whole for count in range(1, len(parts))):
            best = _FIRST_PART
    return best


_OWN_NAME = 0.95
_FIRST_PART = 0.8
_BETWEEN = re.compile(r"\s*[:\u2014\u2013~]\s*|\s+-\s+")  # what parts a series' name from a film's
_FILMS_WORDS = frozenset({"movie", "film", "gekijouban", "first", "second", "third"})
_LOOSE = frozenset({"the", "a", "an"})
# What follows a series' name and is no film's own: "The Movie", "Movie 3", "The First Movie",
# "Part 1", "Special Edition".
_ANY_FILMS = re.compile(
    r"(?:the |a )?(?:(?:first|second|third|fourth|fifth|last|new|final|special|\d+(?:st|nd|rd|th)?)"
    r" ?)?(?:movie|film|gekijouban|special|ova|part|chapter|season|episode|edition|version"
    r"|collection|trilogy)?(?: ?(?:\d+|[ivx]+))?"
)


def _told(name: str) -> str:
    """A name as it's told, whatever articles it has: "The Voice of the Forest"."""
    return " ".join(word for word in normalize(name).split() if word not in _LOOSE)


def _own_names(title: str) -> list[str]:
    """What a title says after its series' name, from each of its parts on: "Mewtwo Strikes Back"
    of "Pokémon: The First Movie - Mewtwo Strikes Back"."""
    parts = [normalize(part) for part in _BETWEEN.split(title)]
    ends = (" ".join(parts[at:]).strip() for at in range(1, len(parts)))
    return [_told(end) for end in ends if len(end) >= _SHORTEST and not _ANY_FILMS.fullmatch(end)]


_SHORTEST = 5  # letters of a film's own name: "Broly"


def _film_fit(texts: Sequence[str], titles: Sequence[str]) -> float:
    """How alike a film's names (`texts`) and a title's are, the closest two. A series' films have
    names much alike, and the number tells them apart: "Kizumonogatari II" is
    "Kizumonogatari 2" and never "Kizumonogatari 3"."""
    best = 0.0
    for title in map(numbered, titles):
        for text in map(numbered, texts):
            alike = similarity(text, title)
            best = max(best, alike if _of_one_number(text, title) else min(alike, _ANOTHERS))
    return best


def _of_one_number(text: str, title: str) -> bool:
    """Whether a film's name can be a title's, by the numbers they have. A shelf's own count may
    come before the film's name: "Pokemon 3 Spell of the Unown"."""
    ours, theirs = _DIGITS.findall(text), _DIGITS.findall(title)
    return ours == theirs or (not theirs and not text[-1:].isdecimal())


_ANOTHERS = 0.8
_DIGITS = re.compile(r"\d+")


def name_fit(texts: Sequence[str], titles: Sequence[str], *, main_part: bool = True) -> float:
    """How alike the files' names (`texts`) and a show's (`titles`) are, the closest two. A name
    that is a title's main part, before its subtitle, is nearly the title: "Demon Slayer" is
    "Demon Slayer: Kimetsu no Yaiba" at least `_MAIN_PART` alike, more the closer the rest. Not
    for a film (`main_part` False): a series' films share its name before theirs, so a film
    named for its series alone is any of them."""
    best = 0.0
    for title in titles:
        main = normalize(title.split(":", 1)[0]) if main_part and ":" in title else ""
        for text in texts:
            alike = similarity(text, title)
            if len(main) > 3 and main == normalize(text):  # not "Re" of "Re:ZERO"
                alike = _MAIN_PART + (1 - _MAIN_PART) * alike
            best = max(best, alike)
    return best


_MAIN_PART = 0.75


def similarity(a: str, b: str) -> float:
    """How alike two names are, from 0 to 1. One name's words all inside the other's count too:
    "Bebop" is in "Cowboy Bebop", though less than the full name."""
    left, right = normalize(a), normalize(b)
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    ratio = SequenceMatcher(None, left, right).ratio()
    words_left, words_right = set(left.split()), set(right.split())
    shorter, longer = sorted((words_left, words_right), key=len)
    contained = 0.9 * len(shorter) / len(longer) if shorter <= longer else 0.0
    return max(ratio, contained)


def _episodes(count: int) -> str:
    return f"{count} episode" if count == 1 else f"{count} episodes"
