"""Where a file sits in a TMDB show: which season and episode, numbered the way Plex shows them.

Releases number episodes in three ways, and all of them land in TMDB's seasons:

- by season: "S02E05", or "05" in a "Season 02" folder, or "205" there: both numbers in one;
- straight through: "Dragon Ball Z - 150" is the 150th episode, wherever TMDB's seasons break,
  even in a season's folder ("Season 02/My Hero Academia - 14", after season 1's 13);
- per AniList entry: "Attack on Titan Season 3 Part 2 - 03" is the third episode of a part that
  TMDB folds into its season 3, found by the part's first air date. An entry can also hold several
  of TMDB's seasons, and a file go by them ("Pokemon XY - S18E05") or by the entry's own ("Pokemon
  Advanced - S02E05" is Pokémon's season 7).

What the files' own titles say is weighed in after that (kura/core/own_titles.py). Specials and
OVAs go to season 0 by the date they first aired, or by their own name ("Dragon Ball Z - Special 06
- The History of Trunks"): a file can hold several of them, or be a piece of one. Anything Kura
can't place surely is left for the owner to review.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from enum import StrEnum
from pathlib import PurePath
from statistics import median

from kura.core.catalog import Anime, Episode, Show, TitleKind
from kura.core.folders import list_number
from kura.core.identify import A_RUN, FILM_LENGTH, FileFacts, gives_both, similarity
from kura.core.listed import Listed, of_year
from kura.core.names import Kind, ParsedName
from kura.core.seasons import beside_its_show, seasons_called
from kura.core.words import after_name, normalize

_SAME_DAY = timedelta(days=3)  # air dates differ by time zone and listing, never by much more
_SAME_NAME = 0.85  # how alike a file's own name and a special's must be, at the least


class How(StrEnum):
    NUMBERED = "numbered"  # by its season and episode numbers
    STRAIGHT = "straight"  # its number counted through every season
    BY_DATE = "by date"  # from its AniList entry's first air date
    BY_NAME = "by name"  # by its own title, among the show's episodes or specials


@dataclass(frozen=True)
class Placement:
    season: int
    episode: int
    last: int | None  # the last episode, for a file that holds several
    how: How


def place(
    parsed: ParsedName, show: Show, entry: Anime | None = None, minutes: float | None = None
) -> Placement | None:
    """The file's season and episode in `show`, or None when Kura can't tell surely.

    `entry` is the AniList entry the file matched, which may be one part of the show, and
    `minutes` how long the file is: one as long as a film isn't the episode a number alone gives.
    """
    found = _by_number_or_name(parsed, show, entry, minutes)
    if found is None or found.season == 0 or _season_of(parsed) is not None:
        return found
    return None if _a_films_length(minutes, show, found) else found


def _by_number_or_name(
    parsed: ParsedName, show: Show, entry: Anime | None, minutes: float | None
) -> Placement | None:
    number = parsed.episode
    if parsed.kind is Kind.SPECIAL or parsed.season == 0 or parsed.folder_season == 0:
        return _special(parsed, show, entry, minutes)
    if number is None or parsed.kind is not Kind.EPISODE:
        return None
    numbered = show_episodes(show)
    season = _season_of(parsed)
    if parsed.goes_on and season is not None:
        return _on_from(numbered, season, parsed)
    start = _start_of(entry, numbered)
    if start and entry and (found := _in_a_part(parsed, number, season, entry, start, numbered)):
        return found
    if by_season := _by_season(numbered, season, number, parsed.episode_end):
        return by_season
    # Counted straight through, from the show's first episode: on into a later season (a pack
    # with every season in one "Season 1" folder, "S3 - 49" counted on from season 2), never back
    # into an earlier one. "S10E05" while TMDB lists nine seasons isn't season 1's fifth, whose
    # file would look like its copy: it waits.
    found = at_index(numbered, number - 1, parsed, How.STRAIGHT)
    if found is not None and season is not None and found.season < season:
        return None
    return found


def _season_of(parsed: ParsedName) -> int | None:
    return parsed.season if parsed.season is not None else parsed.folder_season


def _a_films_length(minutes: float | None, show: Show, where: Placement) -> bool:
    """Whether a file is as long as a film and far longer than the episode it would be, by the
    list's own length for that one, or else what its episodes usually have: "Pokemon\\Pokemon 2"
    of 81 minutes is the second film. A double-length episode, or one that holds several, isn't."""
    if not minutes or minutes < FILM_LENGTH or where.last is not None:
        return False
    lengths = {(e.season, e.number): e.minutes for e in show.episodes if e.season and e.minutes}
    usual = median(lengths.values()) if lengths else show.minutes
    expected = lengths.get((where.season, where.episode), usual)
    return expected is not None and minutes > expected * _FAR_LONGER


_FAR_LONGER = 2.5  # times an episode's length


def _in_a_part(
    parsed: ParsedName,
    number: int,
    season: int | None,
    entry: Anime,
    start: int,
    numbered: list[Episode],
) -> Placement | None:
    """A file of a later part of the show, by the part's own numbers: they count on from its
    first episode (at `start`), past its last too, into the parts after it. One that gives a
    season goes by that: the show's, or the part's own second or third ("Pokemon Advanced -
    S02E05"). A part called as the season is ("Season 3") has its numbers. None when they fit
    none of it, as numbers counted through the show do."""
    if number < 1 or not entry.episodes:
        return None
    seasons = list(dict.fromkeys(e.season for e in numbered[start : start + entry.episodes]))
    if season is not None and parsed.part is None and not is_season(entry, season):
        if season not in seasons and 1 < season <= len(seasons):
            season = seasons[season - 1]
        if season in seasons or season > len(seasons):
            found = _by_season(numbered, season, number, parsed.episode_end)
            if found is not None:
                return found
    on_past = season is None and not start < number <= start + entry.episodes
    if number > entry.episodes and not on_past:
        return None
    return at_index(numbered, start + number - 1, parsed, How.BY_DATE)


def is_season(entry: Anime, season: int) -> bool:
    """Whether an entry is called as this season: "Attack on Titan Season 3", "3rd Season"."""
    return any(
        int(found[1] or found[2]) == season
        for title in entry.titles
        if (found := _SEASON_NUMBER.search(title))
    )


_SEASON_NUMBER = re.compile(r"\bseason\s*(\d+)\b|\b(\d+)(?:st|nd|rd|th)\s+season\b", re.IGNORECASE)


def _by_season(
    numbered: list[Episode], season: int | None, number: int, last: int | None
) -> Placement | None:
    """An episode by its season's number and its own, when the season has as many."""
    count = sum(1 for episode in numbered if episode.season == season)
    if season is None or not 1 <= number <= count:
        return None
    if last is not None and not number < last <= count:
        last = None
    return Placement(season, number, last, How.NUMBERED)


def _on_from(numbered: Sequence[Episode], season: int, parsed: ParsedName) -> Placement | None:
    """An episode counted from a season's first on, into the seasons after it."""
    before = sum(1 for episode in numbered if episode.season < season)
    return at_index(numbered, before + (parsed.episode or 0) - 1, parsed, How.STRAIGHT)


def goes_on_from(numbers: Collection[int], show: Show, season: int) -> bool:
    """Whether the numbers of files said to be a season's count from its first episode on into the
    seasons after it, as those of a series do that TMDB has as several seasons of a longer show:
    "The Johto Journeys\\001" to "\\158", of a season of 41. They start in the season and end well
    past it, by more than lists of it differ, and not so late that they may be the show's own
    count."""
    if not numbers:
        return False
    episodes = show_episodes(show)
    before = sum(1 for episode in episodes if episode.season < season)
    size = len(show.season(season))
    first, last = min(numbers), max(numbers)
    starts = first <= size and first + _LISTS_DIFFER <= before
    return starts and size + _LISTS_DIFFER <= last <= len(episodes) - before


_LISTS_DIFFER = 5  # episodes: few releases count a season's by as many more or fewer than TMDB


def in_season(
    parsed: ParsedName, show: Show, season: int, together: Collection[int] = ()
) -> Placement | None:
    """Where an episode goes that the owner says is in `season` of the show: its number there, as
    the show lists the season, or else its number counted through the show when that lands in the
    season ("Dragon Ball Z - 080" is season 3's sixth). Whatever season its name or its AniList
    entry's first day would give, the owner's word counts. `together` are the numbers of all the
    files they say it of: those count one way, from the season's first on into the next ones too
    (goes_on_from). None when the season doesn't hold it."""
    number = parsed.episode
    if number is None:
        return None
    if goes_on_from(together, show, season):
        return _on_from(show_episodes(show), season, parsed)
    listed = {episode.number for episode in show.season(season)}
    if number in listed:
        last = parsed.episode_end
        if last is not None and not (number < last and last in listed):
            last = None
        return Placement(season, number, last, How.NUMBERED)
    if not listed.isdisjoint(together):
        return None  # the others' numbers are the season's own
    found = at_index(show_episodes(show), number - 1, parsed, How.STRAIGHT)
    return found if found is not None and found.season == season else None


def as_numbered(files: Iterable[FileFacts], show: Show | None) -> dict[int, ParsedName]:
    """The files (by id) whose numbers read otherwise than one alone says, and how they read,
    told by all of a folder's: the ones that count straight through the show have no season
    (numbered_through), the ones that give both their numbers in one have both, and parts beside
    episodes have none. AniList alone has no list of seasons to tell the first by."""
    every = [facts for facts in files if not facts.parsed.goes_on]  # those are read already
    read = _parts_beside_episodes(every)
    read |= _both_in_one((facts for facts in every if facts.id not in read), show)
    if show is None:
        return read
    through = numbered_through((facts for facts in every if facts.id not in read), show)
    return read | {
        facts.id: replace(facts.parsed, folder_season=None)
        for facts in every
        if facts.id in through
    }


def _parts_beside_episodes(files: Iterable[FileFacts]) -> dict[int, ParsedName]:
    """The files numbered by their part alone ("Season 1\\Part 2") in a folder whose others have
    numbers of their own, read without it: they're parts of something else."""
    folders: dict[PurePath, list[FileFacts]] = defaultdict(list)
    for facts in files:
        if facts.parsed.kind is Kind.EPISODE and facts.parsed.episode is not None:
            folders[facts.path.parent].append(facts)
    return {
        facts.id: replace(facts.parsed, episode=None)
        for held in folders.values()
        if not all(facts.parsed.by_part for facts in held)
        for facts in held
        if facts.parsed.by_part
    }


def _both_in_one(files: Iterable[FileFacts], show: Show | None) -> dict[int, ParsedName]:
    """The files whose numbers give their season and their episode in one: "Season 1\\101 -
    Title" is season 1's first, and "Season 12\\1205" season 12's fifth. "105" may be the show's
    105th as well, so a folder's files tell together: each one's has to fit its season, and
    outside a season's folder nothing else may fit them (`gives_both`). Without a list of the
    show's, a season's folder tells by its own first episodes."""
    size = Counter(episode.season for episode in show_episodes(show)) if show else None
    folders: dict[tuple[PurePath, int | None], list[FileFacts]] = defaultdict(list)
    for facts in files:
        parsed = facts.parsed
        if parsed.kind is Kind.EPISODE and parsed.season is None and parsed.episode:
            folders[(facts.path.parent, parsed.folder_season)].append(facts)
    read: dict[int, ParsedName] = {}
    for (_, season), held in folders.items():
        numbers = {number for facts in held if (number := facts.parsed.episode)}
        its_own = {number // 100 for number in numbers} == {season}
        if size and not all(1 <= number % 100 <= size[number // 100] for number in numbers):
            continue
        if season is None:
            told = gives_both(numbers)
        elif size is None:
            told = its_own and season * 100 + 1 in numbers and len(numbers) >= A_RUN
        else:
            before = sum(size[each] for each in size if each < season)
            straight = all(before < number <= before + size[season] for number in numbers)
            told = its_own and not straight
        if told:
            read.update({facts.id: _split(facts.parsed) for facts in held})
    return read


def _split(parsed: ParsedName) -> ParsedName:
    """A name whose number gives its season and its episode in one, with both."""
    season, episode = divmod(parsed.episode or 0, 100)
    end = divmod(parsed.episode_end, 100) if parsed.episode_end else (None, None)
    return replace(
        parsed, season=season, episode=episode, episode_end=end[1] if end[0] == season else None
    )


def numbered_through(files: Iterable[FileFacts], show: Show) -> set[int]:
    """The files (by id) in a season's folder that count straight through the show, not from 1
    in each season: "Season 02/My Hero Academia - 14" after season 1's 13 is season 2's first.
    One number can't tell, so a folder's files tell together: theirs start past the seasons
    before it and run on past its own. Numbers that would fit either way (14 to 25 in season 2's
    folder) go as the release's other seasons beside it do, and keep their season when those
    don't tell. A name that says its season ("S02E14") goes by it."""
    numbered = show_episodes(show)
    folders: dict[tuple[PurePath, int], dict[int, int]] = defaultdict(dict)
    for facts in files:
        parsed = facts.parsed
        number, season = parsed.episode, parsed.folder_season
        if parsed.kind is Kind.EPISODE and parsed.season is None and number and season:
            folders[(facts.path.parent, season)][facts.id] = number
    told: dict[tuple[PurePath, int], bool | None] = {}  # None: either way
    for (folder, season), numbers in folders.items():
        before = sum(1 for episode in numbered if episode.season < season)
        own = sum(1 for episode in numbered if episode.season == season)
        if not before:
            continue  # season 1's numbers are the same either way, and tell nothing
        first, last = min(numbers.values()), max(numbers.values())
        if first <= before:
            told[(folder, season)] = False  # from 1 in its season
        else:
            told[(folder, season)] = True if last > own else None
    straight: set[int] = set()
    for (folder, season), says in told.items():
        if says is None:
            beside = {
                other_says
                for (other, _), other_says in told.items()
                if other != folder and other.parent == folder.parent
            }
            says = True in beside and False not in beside
        if says:
            straight.update(folders[(folder, season)])
    return straight


def counted_on(files: Iterable[FileFacts], show: Show | None, names: Mapping[int, str]) -> set[int]:
    """The files (by id) that count straight on through their show, of those named for its parts
    and no season ("One Piece\\Alabasta - 062"): many a release counts each part from 1 again,
    and then nothing says which episode "Pokemon\\Johto\\05" is. `names` are the seasons' own.

    A folder's numbers count on when it's the first in its list ("01 - Kanto"), or when they start
    past as many episodes as its part has, among the show's of the seasons it's called as
    ("Johto\\125"). So do those of folders beside each other that are all apart, and go on from
    one another; a show of one season, whose parts are short, needs no more than that. Without a
    list (`show`), only the folders tell."""
    numbered = show_episodes(show) if show is not None else []
    shows = (show.title, show.original_title) if show is not None else ()
    counted: set[int] = set()
    for part in _parts(files):
        first = part.files[0].parsed
        said = beside_its_show(first.best_title or "", shows, first.inside, first.season_name)
        called = seasons_called(said or "", names, *shows)
        its_own = [at for at, each in enumerate(numbered, start=1) if each.season in called]
        one_season = show is not None and len(show.seasons) == 1
        if list_number(part.folder.name) == 1 or _counts_on(part, its_own, one_season=one_season):
            counted.update(facts.id for facts in part.files)
    return counted


def run_on(files: Iterable[FileFacts]) -> set[int]:
    """The files (by id) in folders beside each other in a show's whose numbers run on from one
    folder to the next, each number in one of them: "Kanto\\001" to "082", "Johto\\083" on. They
    count through the show, whatever the folders are called."""
    return {
        facts.id
        for part in _parts(files)
        if part.apart
        and any(part.first == high + 1 or low == part.last + 1 for low, high in part.beside)
        for facts in part.files
    }


@dataclass(frozen=True)
class _Part:
    """A folder's episodes, by the numbers their names give."""

    folder: PurePath
    files: tuple[FileFacts, ...]
    first: int  # the lowest of its numbers
    last: int  # and the highest
    beside: tuple[tuple[int, int], ...]  # those of the show's other folders beside it

    @property
    def apart(self) -> bool:
        """Whether no other folder has numbers among this one's."""
        return all(self.last < low or high < self.first for low, high in self.beside)


def _parts(files: Iterable[FileFacts]) -> list[_Part]:
    """Files' folders, each show's in one apart, with their numbers."""
    folders: dict[tuple[PurePath, str], list[FileFacts]] = defaultdict(list)
    for facts in files:
        parsed = facts.parsed
        if parsed.kind is Kind.EPISODE and parsed.episode is not None:
            show = normalize(parsed.inside or parsed.best_title or "")
            folders[(facts.path.parent, show)].append(facts)
    spans: dict[tuple[PurePath, str], tuple[int, int]] = {}
    for key, held in folders.items():
        numbers = [facts.parsed.episode or 0 for facts in held]
        spans[key] = min(numbers), max(numbers)
    return [
        _Part(
            folder,
            tuple(held),
            *spans[(folder, show)],
            beside=tuple(
                span
                for (at, of), span in spans.items()
                if at != folder and at.parent == folder.parent and of == show
            ),
        )
        for (folder, show), held in folders.items()
    ]


def _counts_on(part: _Part, its_own: Sequence[int], *, one_season: bool) -> bool:
    """Whether a folder's numbers count on through the show, by where the episodes of the seasons
    it's called as are in it (`its_own`, none when no season is called so), and the numbers of the
    folders beside it."""
    first, last = part.first, part.last
    if its_own and (its_own[0] == 1 or last < its_own[0] or its_own[-1] < first):
        return its_own[0] == 1
    if first > (len(its_own) or _A_PART):
        return True
    if one_season:
        return part.apart or first > last - first + 1
    every = ((first, last), *part.beside)
    ends = {high for _, high in every}
    goes_on = any(low > _A_PART or low - 1 in ends for low, _ in every)
    return bool(part.beside) and part.apart and goes_on


_A_PART = 26  # episodes: most parts of a show have no more


def show_episodes(show: Show) -> list[Episode]:
    """The show's numbered episodes, season 1 onwards, in order: what straight-through numbers
    count along."""
    return [episode for episode in show.episodes if episode.season > 0]


def at_index(
    numbered: Sequence[Episode], index: int, parsed: ParsedName, how: How
) -> Placement | None:
    """The episode at this place in a show's list (`show_episodes`), counted from 0, with as many
    after it as the file holds. None past either end."""
    if not 0 <= index < len(numbered):
        return None
    first = numbered[index]
    last = None
    if parsed.episode is not None and parsed.episode_end is not None:
        end = index + parsed.episode_end - parsed.episode
        # Several episodes in one file stay in one season, as Plex names them.
        if index < end < len(numbered) and numbered[end].season == first.season:
            last = numbered[end].number
    return Placement(first.season, first.number, last, how)


def _start_of(entry: Anime | None, numbered: list[Episode]) -> int | None:
    """Where an AniList entry begins among the show's episodes, by its first air date."""
    if entry is None or entry.start is None or entry.kind not in (TitleKind.SERIES, None):
        return None
    for index, episode in enumerate(numbered):
        if episode.aired is not None and same_day(episode.aired, entry.start):
            return index
    return None


def lists_special(show: Show, day: date) -> bool:
    """Whether the show's specials (season 0) hold one that first aired on this day."""
    return any(
        episode.aired is not None and same_day(episode.aired, day) for episode in show.season(0)
    )


def _special(
    parsed: ParsedName, show: Show, entry: Anime | None, minutes: float | None
) -> Placement | None:
    specials = show.season(0)
    if not specials:
        return None
    numbered = _numbered_special(parsed, specials)
    if parsed.season == 0 and numbered:
        return numbered  # named the Plex way: "S00E03", "S00E03-E04"
    listed = Listed(specials, (show.title, show.original_title))
    # An OVA or special entry is the special that first aired on its day, or has its name. A
    # series says nothing about which of its specials a file is.
    if entry is not None and entry.kind not in (TitleKind.SERIES, None):
        found = _by_its_entry(parsed, listed, entry, minutes)
        if found is not None:
            return found
    # "Dragon Ball Z - Special 06 - The History of Trunks": the release's own count says nothing
    # of TMDB's, but the name does.
    own, year = parsed.episode_title, parsed.dated
    named = listed.named(own, special=True, year=year) if own else None
    if named is not None:
        return _held(parsed, listed, named.at, named.last, minutes, How.BY_NAME)
    if parsed.folder_season != 0:
        return None
    titles = entry.titles if entry is not None else ()
    own = _its_names_own(parsed, (show.title, show.original_title or "", *titles))
    return None if own else numbered  # "03" in a "Specials" folder


def _its_names_own(parsed: ParsedName, shows: Iterable[str]) -> bool:
    """Whether the number of a video in a folder of specials ends its own name ("Commentary 2"),
    and so may count anything. After its show's name, by any of `shows`, it counts the show's
    specials: "Pocket Monsters Special 2"."""
    own = _NUMBER_LAST.fullmatch(parsed.episode_title or "")
    if own is None or int(own["number"]) != parsed.episode:
        return False
    after = (after_name(own["name"], show) for show in shows)
    return not any(rest is not None and _A_SPECIALS_WORD.fullmatch(rest) for rest in after)


_NUMBER_LAST = re.compile(r"(?P<name>.*?)\s*(?P<number>\d{1,4})")
_A_SPECIALS_WORD = re.compile(r"\W*(?:sp|specials?|ova|oad|ona|psa)?\W*", re.IGNORECASE)


def _numbered_special(parsed: ParsedName, specials: Sequence[Episode]) -> Placement | None:
    """A special by the number its name gives, with the ones after it the file holds: as many as
    the show lists. One with no number is the only one its show has, if any, unless its name gives
    another year."""
    numbers = {special.number for special in specials}
    number, last = parsed.episode, parsed.episode_end
    if number is None and len(numbers) == 1 and parsed.episode_title is None:
        number = min(numbers) if of_year(specials[0], parsed.dated) else None
    if number not in numbers:
        return None
    if last is not None and not (number < last and numbers.issuperset(range(number, last + 1))):
        last = None
    return Placement(0, number, last, How.NUMBERED)


def _by_its_entry(
    parsed: ParsedName, listed: Listed, entry: Anime, minutes: float | None
) -> Placement | None:
    """Where a file of an OVA's or a special's entry goes among its show's specials. A one-off is
    the special from its day, whatever a release numbers it ("Special 05"), or the one with its
    name. One of several episodes goes by the entry's name and the file's number ("Mega Evolution
    Special 2"), or is as many on from the first one's day as its number says."""
    specials = listed.episodes
    on_its_day = [
        at
        for at, special in enumerate(specials)
        if entry.start and special.aired and same_day(special.aired, entry.start)
    ]
    if entry.episodes == 1:
        parsed = replace(parsed, episode=None, episode_end=None)
        called = {(found.at, found.last) for name in entry.titles if (found := listed.named(name))}
        for first, last in called if len(called) == 1 else ():
            if not on_its_day or any(first <= at <= last for at in on_its_day):
                return _held(parsed, listed, first, last, minutes, How.BY_NAME)
        if not on_its_day:
            return None
        return _held(parsed, listed, *listed.story(on_its_day[0]), minutes, How.BY_DATE)
    number = parsed.episode or 1
    if entry.episodes and number > entry.episodes:
        return None
    called = {
        found.at
        for name in entry.titles
        if (found := listed.named(f"{name} {number}")) and found.at == found.last
    }
    if len(called) == 1:
        return at_index(specials, called.pop(), parsed, How.BY_NAME)
    if not on_its_day:
        return None
    at = on_its_day[0]
    if number > 1:
        at = listed.part(at, number) or at + number - 1
    if not 0 <= at < len(specials) or not _while_it_aired(specials[at], entry):
        return None
    return at_index(specials, at, parsed, How.BY_DATE)


def _while_it_aired(special: Episode, entry: Anime) -> bool:
    """Whether a special first aired from an entry's first day to its last, as its episodes did."""
    if special.aired is None:
        return True
    began = entry.start is None or special.aired >= entry.start - _SAME_DAY
    return began and (entry.end is None or special.aired <= entry.end + _SAME_DAY)


def _held(
    parsed: ParsedName,
    listed: Listed,
    first: int,
    last: int,
    minutes: float | None,
    how: How,
) -> Placement | None:
    """Where a file of a special goes (its place in the list `first`, and `last` the same), or of
    a story the list has in parts: the one its name says it is ("Part 2"), or all of them, in a
    file as long as they are. None for a shorter one that says no part."""
    if last > first and parsed.piece is None:
        if listed.holds(first, last, minutes) is False:
            return None
        begins, ends = listed.episodes[first], listed.episodes[last]
        return Placement(begins.season, begins.number, ends.number, how)
    if last > first and parsed.piece is not None:
        first += parsed.piece - 1
        if first > last:
            return None
    return at_index(listed.episodes, first, parsed, how)


def fits_special(names: Iterable[str], special: Episode) -> bool:
    """Whether one of an entry's names is this special's, with or without its show's before it:
    "Dragon Ball Z: Plan to Eradicate the Saiyans" fits both of TMDB's "Plan to Eradicate the
    Saiyans (1)" and "(2)"."""
    if not special.title:
        return False
    theirs = _part_number(_plain(special.title))
    return any(
        similarity(_part_number(_plain(part)), theirs) >= _SAME_NAME
        for name in names
        for part in dict.fromkeys((name, name.split(": ", 1)[-1]))
    )


_ANY_SPECIAL = re.compile(r"\b(?:tv\s+)?specials?\b|\bova\b|\boad\b", re.IGNORECASE)


def _plain(name: str) -> str:
    """A special's name without the words any special could carry ("Special", "OVA")."""
    return _ANY_SPECIAL.sub(" ", name).strip() or name


_PART = re.compile(r"\bpart\s*(\d+)(?:\s*of\s*\d+)?\b", re.IGNORECASE)


def _part_number(name: str) -> str:
    return _PART.sub(r"\1", name)


def same_day(a: date, b: date) -> bool:
    """Whether two listings' days are the same air date: they differ by a few days at most."""
    return abs(a - b) <= _SAME_DAY
