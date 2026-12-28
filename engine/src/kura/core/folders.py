"""What a video's folders say of it: its show, the season with the season's own name, and whether
a folder holds a show's films or specials.

People keep a show in many ways: "Pokemon (1997)\\Season 01 - Indigo League", "Pokemon Season 01",
"Pokemon\\02 - Orange Islands", "Pokemon\\Movies". What a folder doesn't clearly say is left out:
a wrong season puts a video in another's place, one not known waits for the owner.
"""

import re
from dataclasses import dataclass, replace
from pathlib import PurePath
from typing import Literal

from kura.core.scene import (
    a_year,
    bare,
    half_width,
    read_scene,
    seasons_in_digits,
    spaced,
    without_ids,
    without_release_words,
    year_last,
)
from kura.core.words import normalize

type Held = Literal["films", "specials"]


@dataclass(frozen=True)
class Folders:
    """What a video's folders say of it."""

    title: str | None = None  # the show's or the film's
    year: int | None = None
    season: int | None = None  # from a "Season 03" or "Specials" folder
    season_name: str | None = None  # the season's own ("Season 01 - Indigo League"), or a part's
    part: int | None = None  # "Season 3 Part 2": a part numbered from 1 again
    holds: Held | None = None  # what a folder of a show's films or specials holds
    films_of: str | None = None  # the show whose films a folder of films may hold
    inside: str | None = None  # the show whose folder this one, of a title of its own, is in
    in_films: bool = False  # its folder is in one of films, a library's or a show's
    disc: int | None = None  # "Disc 2": one disc of what the folder above it holds


# Not a show's name: "Season 2", "Season 1 Extras", "S02", "Specials".
_A_SEASONS = re.compile(
    r"^(?:seasons?[\s._-]*\d.*|s(?:eries)?\s*\d{1,3}|specials?)$", re.IGNORECASE
)
# A season's folder: "Season 02", "S02", "Series 2", "2nd Season"; its show before that ("Kimetsu
# no Yaiba S2"), or its own name after it ("Season 01 - Indigo League").
_SEASON = re.compile(
    r"^(?:(?P<show>.+?)[\s._-]+)??"
    r"(?:(?P<word>season|series|s)[\s._-]*(?P<number>\d{1,3})"
    r"|(?P<nth>\d{1,2})(?:st|nd|rd|th)[\s._-]+season)"
    r"(?P<rest>(?:[\s._:(\[–-].*)?)$",
    re.IGNORECASE,
)
_SEASON_AFTER = re.compile(r"season|series|(?<![a-z])s[\s._-]*\d", re.IGNORECASE)
_SPECIALS_FOLDER = re.compile(r"^specials?$", re.IGNORECASE)
_PART = re.compile(r"^(?:part|pt|cour)[\s._-]*(?P<part>\d)\b(?P<rest>.*)$", re.IGNORECASE)
# What follows a season's number in a folder that isn't one season's: more seasons ("Season 1 and
# 2"), or something that isn't its episodes.
_NOT_ONE_SEASON = re.compile(
    r"^(?:\d|[+&,~]|(?:to|through|thru|and|with|plus|incl|including)\b)"
    r"|\bseasons?\s*\d|\bs\d{1,2}\b",
    re.IGNORECASE,
)
# A disc of a season: "Season 2 Disc 1", "Season 2 (DVD 3)", "S2 D1", "Season 2 Volume 1".
_A_DISC = re.compile(
    r"(?<![a-z])(?:(?:cd|dis[ck]|dvd|vol(?:ume)?\.?|box(?:[\s._-]*set)?)[\s._-]*|b?d)\d{1,2}(?!\d|p)",
    re.IGNORECASE,
)
# One disc of a film, a season or a show, at the end of its folder's name: "Disc 2", "Akira (1988)
# CD1". "DVD5" and "DVD9" say what kind of disc it was.
_DISC = re.compile(
    r"[\s._(\[-]*\b(?P<kind>cd|dis[ck]|dvd(?![59][)\]]?$))[\s._-]?(?P<number>\d{1,2})[)\]]?$",
    re.IGNORECASE,
)
_NOT_EPISODES = re.compile(
    r"(?:extras?|bonus(?:es)?|featurettes?|trailers?|menus?|samples?|creditless|commentar(?:y|ies)"
    r"|nc[\s-]?(?:ops?|eds?)|openings?|endings?|specials?|ovas?|oads?|onas?|movies?|films?|subs"
    r"|subtitles)",
    re.IGNORECASE,
)
# Several seasons in one folder, from the first on: "Season 1-5", "S01-S04", "Season 1 and 2".
_SEASONS_FROM_1 = re.compile(
    r"^(?:seasons?|s)[\s._-]*0*1\s*(?:[-–~&+,]|to\b|through\b|thru\b|and\b)\s*(?:seasons?|s)?"
    r"[\s._-]*\d{1,2}$",
    re.IGNORECASE,
)
_SEASON_RANGE = re.compile(  # a folder of a show's seasons: "Attack on Titan S01-S04"
    r"[\s._-]+(?:s|seasons?[\s._-]*)\d{1,2}\s*(?:-|–|to|through|thru)\s*(?:s|seasons?[\s._-]*)?"
    r"\d{1,2}$",
    re.IGNORECASE,
)
# A folder of a show's films, specials or OVAs: "My Hero Academia Movies", "3. TV Specials", "OVA".
_KIND_FOLDER = re.compile(
    r"^(?:(?P<title>.+?)[\s._-]+)?(?:(?P<films>movies|films|(?:movie|film)s?\s+"
    r"(?:collection|pack|box\s*set)|(?:duo|tri|quadri|tetra)logy)|specials|ovas?|oads?|onas?)(?:\s+\d{1,2}\s*-\s*\d{1,2})?$",
    re.IGNORECASE,
)
# What a folder holds beside its show or its season: "Toradora! + OVA", "Season 1 & Movies".
_AND_MORE = re.compile(
    r"\s*(?:[+&,]|\b(?:and|with|plus|incl|including)\b\.?)\s*"
    r"(?:the\s+)?(?:movies?|films?|specials?|ovas?|oads?|onas?|extras?)$",
    re.IGNORECASE,
)
# A release's tags around a folder's name: "[Anime Time] Show (Other Name) (S01-S07) [BD] [1080p]".
# A tag at the end goes when it holds a release's words or a number, never a name's own brackets
# ("Fate stay night [Unlimited Blade Works]").
_LEADING_TAGS = re.compile(r"^(?:\s*\[[^\]]*\])+\s*")
_TRAILING_TAG = re.compile(r"\s*[\[(](?P<inside>[^\[\]()]*)[\])]\s*$")
_RELEASE_TAG = re.compile(
    r"\d|\b(?:bd|blu-?ray|web|dvd|dual|multi|audio|aac|flac|eng|english|subs?|subbed|dub|dubbed"
    r"|raw|batch|complete|uncensored|uncut|remux|hevc|avc|tv)\b",
    re.IGNORECASE,
)
# A season in a folder's brackets: "Attack on Titan (Season 2)", "[S2]", "(2nd Season)".
_SEASON_TAG = re.compile(
    r"^(?:(?:season|series|s)[\s._-]*0*(?P<season>\d{1,2})|(?P<nth>\d{1,2})(?:st|nd|rd|th)\s+season)$",
    re.IGNORECASE,
)
# "Cowboy Bebop - The Complete Series", "Cowboy Bebop Complete", "Pokemon Collection", "Pokemon TV
# Series", "Pokemon All Episodes".
_COMPLETE = re.compile(
    r"[\s._-]+(?:the[\s._-]+)?(?:"
    r"complete(?:[\s._-]+(?:(?:tv|anime)[\s._-]+)?(?:series|collection|box[\s._-]*set|set|pack))?"
    r"|(?:full|entire|whole)[\s._-]+(?:(?:tv|anime)[\s._-]+)?(?:series|collection|show)"
    r"|(?:tv|anime)[\s._-]+(?:series|show)|all[\s._-]+(?:seasons|episodes))$"
    r"|(?<!movie)(?<!movies)(?<!film)(?<!films)[\s._-]+(?:collection|box[\s._-]*set)$",
    re.IGNORECASE,
)
_YEAR = re.compile(r"(?:19|20)\d{2}")
# The years a show ran, from the first: "Pokemon (1997-2023)", "One Piece (1999-)".
_YEARS = re.compile(
    r"[(\[]\s*(?P<first>(?:19|20)\d{2})\s*[-–]\s*(?:(?:19|20)?\d{2}|present|ongoing|now)?\s*[)\]]",
    re.IGNORECASE,
)
_ARTICLES = frozenset({"the", "a", "an"})
# A list's number before a folder's name: "2a. Movies", "02 - Orange Islands".
_LIST_NUMBER = re.compile(r"^(?P<number>\d{1,2})[a-z]?(?P<mark>\.\s+|\s*[-–)]\s+)", re.IGNORECASE)

# A folder in a show's that says how its files are kept, and nothing of what they are: "Old
# rips", "Watched", "All Episodes", "001-050".
_KEPT = re.compile(
    r"(?:(?:old|new|my|watched|unwatched|seen|to watch|original|converted|re-?encoded|sorted"
    r"|unsorted|rips?|encodes?|cop(?:y|ies)|backups?|files|videos?|episodes?|the|all|full|entire"
    r"|whole|complete|tv|anime|series|show|seasons|hd|sd|(?:480|576|720|1080|2160)p?)\b\s*)+"
    r"|\d+\s*[-–]\s*\d+"
)
# A folder in a show's called by a number and no more: its second season, or a disc of it.
_A_NUMBER = re.compile(r"\d{1,2}")

# Folders that say where files are kept, not which show they are.
_GENERAL_FOLDERS = frozenset(
    {
        "anime",
        "animes",
        "anime series",
        "anime shows",
        "anime tv",
        "tv",
        "tv shows",
        "tv series",
        "shows",
        "series",
        "movies",
        "films",
        "downloads",
        "download",
        "completed",
        "complete",
        "torrents",
        "incoming",
        "unsorted",
        "videos",
        "video",
        "my videos",
        "media",
        "library",
        "4k",
        "uhd",
        "hd",
        "1080p",
        "720p",
        "bluray",
        "blu-ray",
        "dvd",
        "dvds",
        "rips",
        "backups",
        "new folder",
        "extras",
        "extra",
        "bonus",
        "featurettes",
        "misc",
        "other",
        "others",
        "temp",
        "tmp",
        "ova",
        "ovas",
        "oad",
        "oads",
        "ona",
        "onas",
        "omake",
    }
)


# Folders of series, which a library's folder of films may hold: "Movies\\TV Shows\\Pokemon".
_SERIES_FOLDERS = frozenset(
    {"tv", "tv shows", "tv series", "shows", "series", "anime series", "anime shows", "anime tv"}
)
_SOMETHING_ELSE = frozenset(  # than its episodes, when they're in a show's folder
    {"extras", "extra", "bonus", "featurettes", "omake", "misc", "other", "others"}
)


@dataclass(frozen=True)
class _Season:
    """A season's folder, by its name."""

    number: int | None  # None for a disc of one: its files may count from 1 again
    name: str | None = None  # the season's own
    part: int | None = None
    show: str | None = None  # the show, when it names it
    year: int | None = None


@dataclass(frozen=True)
class _Kind:
    """A folder of a show's films or specials, by its name."""

    holds: Held | None  # None for both
    show: str | None = None
    year: int | None = None
    library: bool = False  # called "Movies" and no more: a library's own, or the show's above


def read_folders(path: PurePath) -> Folders:
    """What the folders of the video at `path` say of it.

    A season's folder takes its show from the folder above, unless it names one ("My Hero
    Academia Season 02"), which then counts over a release's folder above. A folder of films or
    specials ("My Hero Academia Movies", "OVA") is passed over for the one above, as a season's
    is, its own first words the show only when that one names none: they needn't be a show's
    ("Anime Movies"). A release counts its films and OVAs its own way, so it's no season 0."""
    folder = path.parent
    name = seasons_in_digits(half_width(folder.name))  # empty at the top of a drive
    if disc := _DISC.search(name):
        return _on_a_disc(path, name, disc)
    above, above_year = _show(folder.parent)
    if season := _season(name, under_a_show=above is not None):
        if season.show is not None:
            title, year = season.show, season.year or above_year
        else:
            title, year = above, above_year
        # "Pokemon\\Indigo League (Season 1)": the show, or the season's own name in its show's.
        inside = above if above and normalize(above) != normalize(title or "") else None
        return Folders(title, year, season.number, season.name, season.part, inside=inside)
    if above is not None and (part := _by_number(folder)):
        return Folders(above, above_year, season_name=part)
    if kind := _kind_folder(name):
        if kind.library:
            return Folders(holds=kind.holds, films_of=above)
        title, year = (above, above_year) if above is not None else (kind.show, kind.year)
        if title is not None and not _a_name(title):
            title, year = None, None  # "TV Specials", "The OVA": no show's name
        if kind.holds == "films":  # the year is the show's, not its films'
            return Folders(title, holds=kind.holds, films_of=title)
        return Folders(title, year, holds=kind.holds)
    if _SEASONS_FROM_1.match(bare(name)):
        return Folders(above, above_year)  # numbered on from its first season
    inside, in_films = _whose(folder.parent) or above, _in_films(folder)
    if listed := _listed(name, None if in_films else above, above_year, inside):
        return replace(listed, in_films=in_films)
    if above is not None and only_kept(name):
        return Folders(above, above_year, in_films=in_films)
    title, year = _show(folder)
    if title is None and in_films:
        return Folders(holds="films")  # "Movies\\1080p"
    return Folders(title, year, inside=inside, in_films=in_films)


def _on_a_disc(path: PurePath, name: str, disc: re.Match[str]) -> Folders:
    """What a folder of one disc says of its videos ("Season 1\\Disc 2", "Akira (1988) CD2"), from
    what it's a disc of. A film's is a piece of it. Each disc's files may count from 1 again, so a
    season's gives no number, and it's named apart from the others."""
    before = name[: disc.start()]  # "Akira (1988)", or nothing: what the folder above it is
    whole = read_folders(path.parent.parent / before / path.name)
    apart = not before and (whole.season is not None or whole.season_name)
    called = f"{path.parent.parent.name} {name}" if apart else name
    number = int(disc["number"])
    if whole.in_films or whole.holds == "films" or disc["kind"].casefold() == "cd":
        return replace(whole, disc=number)
    if whole.season == 0 or whole.holds == "specials":
        return replace(whole, season=None, holds="specials", disc=number)
    return replace(whole, season=None, season_name=called, part=None, disc=number)


def _in_films(folder: PurePath) -> bool:
    """Whether a folder is in one of films, a library's or a show's, however deep:
    "Movies\\Akira (1988)", "Movies\\Pokemon\\Pokemon 3"."""
    for each in (folder, *folder.parents):
        name = half_width(each.name)
        if (kind := _kind_folder(name)) is not None and kind.holds == "films":
            return True
        if (folder_name(name)[0] or "").casefold() in _SERIES_FOLDERS:
            return False
    return False


def _by_number(folder: PurePath) -> str | None:
    """The number a folder in a show's is called by, and no more ("Pokemon\\2"). Among films it's
    a film's own."""
    name = folder_name(half_width(folder.name))[0]
    return name if name and _A_NUMBER.fullmatch(name) and not _in_films(folder) else None


def only_kept(name: str) -> bool:
    """Whether a folder in a show's says only how its files are kept: "DVD", "Old rips", "Dual
    Audio". One of extras or the like holds something else."""
    words = (folder_name(name)[0] or "").casefold()
    if words in _GENERAL_FOLDERS:
        return words not in _SOMETHING_ELSE
    return not without_release_words(words) or _KEPT.fullmatch(words) is not None


def season_of_folder(folder: str) -> int | None:
    """The season a folder's name alone gives: "Season 02", "S02" or "Season_02" is 2, "Season 01
    - Indigo League" is 1, "Specials" is 0. None for any other folder, a season's that names its
    show too ("Attack on Titan Season 2") among them."""
    season = _season(half_width(folder), under_a_show=False)
    return season.number if season is not None and season.show is None else None


def is_season_folder(folder: PurePath) -> bool:
    """Whether a folder is a season's (or the specials') inside its show's: "Season 02",
    "Specials", and "S01 Indigo League", which could be a title of its own anywhere else. "2"
    could be one anywhere, so it isn't."""
    above, _ = _show(folder.parent)
    season = _season(half_width(folder.name), under_a_show=above is not None)
    return season is not None and season.show is None


def list_number(folder: str) -> int | None:
    """The number a folder has in a list of its show's: "02 - Orange Islands" is the second."""
    found = _LIST_NUMBER.match(half_width(folder))
    return int(found["number"]) if found else None


def folder_name(name: str) -> tuple[str | None, int | None, int | None]:
    """A folder's name without a release's tags around it ("[Anime Time] Boku No Hero Academia
    (My Hero Academia) (S01-S07+Movies+OVAs) [BD]" is "Boku No Hero Academia (My Hero
    Academia)"), and the year and the season its tags give: "Dragon Ball Z (1989)" is Dragon Ball
    Z of 1989, "Attack on Titan (Season 2)" its season 2, and so is a release's
    "Attack.on.Titan.S02E01-E12.1080p". A name all in brackets is the name ("[Oshi no Ko]")."""
    cleaned, year, season = year_last(without_ids(name)), None, None
    scene = read_scene(cleaned)
    if scene is not None and (scene.title or scene.coded):
        cleaned, year, season = scene.title or "", scene.year, scene.season
    while True:
        if (tag := _TRAILING_TAG.search(cleaned)) and _RELEASE_TAG.search(tag["inside"]):
            inside = tag["inside"].strip()
            if year is None and _YEAR.fullmatch(inside):
                year = a_year(int(inside))
            if season is None and (found := _SEASON_TAG.match(inside)):
                season = int(found["season"] or found["nth"])
            cleaned = cleaned[: tag.start()]
        elif (more := _COMPLETE.search(cleaned) or _SEASON_RANGE.search(cleaned)) and more.start():
            cleaned = cleaned[: more.start()]
        else:
            break
    cleaned = bare(_LEADING_TAGS.sub("", cleaned)) or bare(re.sub(r"[\[\]()]", " ", cleaned))
    return spaced(cleaned) or None, year, season  # "Cowboy.Bebop.S02"


def _show(folder: PurePath) -> tuple[str | None, int | None]:
    """The show or film a folder names, and its year: the first of the years a show ran
    ("Pokemon (1997-2023)"). Nothing for a folder that says where files are kept ("Downloads"),
    and for a season's or a show's films'."""
    name = seasons_in_digits(half_width(folder.name))
    title, year, _ = folder_name(name)
    if title is None or title.casefold() in _GENERAL_FOLDERS or _A_SEASONS.match(title):
        return None, None
    if (kind := _kind_folder(name)) is not None and kind.holds != "specials":
        return None, None
    while (more := _AND_MORE.search(title)) and more.start():
        # "Toradora! + OVA" is Toradora!, and more; "Pokemon S01-S25 + Movies" Pokemon.
        left, own_year, _ = folder_name(title[: more.start()])
        title, year = left or title[: more.start()], year or own_year
    if year is None and (ran := _YEARS.search(name)):
        year = a_year(int(ran["first"]))
    return title, year


def _season(name: str, *, under_a_show: bool) -> _Season | None:
    """A season's folder by its name, or None for any other. The season's own name may follow
    its number: "Season 01 - Indigo League", and "S01 Indigo League" where a show's folder is
    above it or its show's name before it, as "S4 League" is a title. A folder that holds more
    than one season's episodes is none ("Season 1 and 2", "Season 1 Extras"); its films or OVAs
    beside them don't count ("Season 1 + OVA"). A disc's gives no number, only its own name, as
    each disc's files may count from 1 again ("Season 2 Disc 1")."""
    if (disc := _A_DISC.search(name)) and disc.start():
        whole = _season(name[: disc.start()].rstrip(" ._-(["), under_a_show=under_a_show)
        return whole and replace(whole, number=None, name=name, part=None)
    title, year, tagged = folder_name(seasons_in_digits(name))
    if tagged is not None:
        # "Attack on Titan (Season 2)", "(Season 2)"
        return _Season(tagged, show=title, year=_shows_year(name, tagged, year))
    if title is None:
        return None
    if _SPECIALS_FOLDER.match(title):
        return _Season(0)
    if (more := _AND_MORE.search(title)) and more.start():
        title = title[: more.start()]
    if not (found := _SEASON.match(title)):
        return None
    rest = _after_season(found["rest"])
    number = found["number"] or found["nth"]
    if rest is None:
        return _Season(0) if int(number) == 0 else None  # "Season 00 - Specials"
    show, show_year, _ = folder_name(found["show"]) if found["show"] else (None, None, None)
    if show and not _a_name(show):
        show = None  # "The Second Season", "TV Season 2"
    own, part = rest
    word = (found["word"] or "season").casefold()
    if own and word != "season":
        # "S4 League", "Series 7 The Contenders": titles, but for where they are.
        marked = number.startswith("0") or re.match(r"\s*[-–:]", found["rest"])
        if not (show or under_a_show) or (word == "series" and not marked):
            return None
    year = show_year or (_shows_year(name, int(number), year) if show else None)
    return _Season(int(number), own, part, show, year)


def _shows_year(name: str, season: int, year: int | None) -> int | None:
    """The year a season's folder gives its show. One after a later season is the season's own:
    "Pokemon Season 02 (1999)" and "Pokemon.S02.1999.DVDRip", but not "Pokemon (1997)
    Season 02"."""
    if year is None or season <= 1 or _SEASON_AFTER.search(name[name.rfind(str(year)) + 4 :]):
        return year
    return None


def _after_season(rest: str) -> tuple[str | None, int | None] | None:
    """The season's own name and its part, from what follows the season's number in its folder's
    name: " - Indigo League" is a name, " Part 2" a part, " Complete" a release's word. None when
    the folder isn't one season's episodes."""
    if _NOT_ONE_SEASON.match(re.sub(r"^[\s._]*[-–~]\s*(?=\d)", "", rest.strip(" ._"))):
        return None  # "Season 1-3", "Season 1 to 5"
    own = rest.strip(" ._-–:")
    if own.startswith(("(", "[")) and own.endswith((")", "]")):
        own = own[1:-1].strip()
    own, part = without_release_words(own), None
    if found := _PART.match(own):
        own, part = found["rest"].strip(" ._-–:"), int(found["part"])
    if not own:
        return None, part
    if _NOT_ONE_SEASON.search(own) or _NOT_EPISODES.fullmatch(own):
        return None
    return own, part


def _kind_folder(name: str) -> _Kind | None:
    """A folder of a show's films or specials: what it holds, and the show its name gives, if it
    gives one. "My Hero Academia Movies" holds films, "OVA" specials, and so does a release's
    "2a. Movies". "Toradora! + OVA" holds the show as well: it's none of these."""
    title, year, _ = folder_name(name)
    if title is None:
        return None
    listed = _LIST_NUMBER.match(title)
    if listed:
        title = title[listed.end() :]  # "3. TV Specials": the release's order
    held: set[Held] = set()
    while found := _KIND_FOLDER.match(title):
        held.add("films" if found["films"] else "specials")
        title = (found["title"] or "").strip(" ._-–")
        if not (more := re.search(r"\s*(?:[+&,]|\b(?:and|with|plus)\b)$", title)):
            break
        title = title[: more.start()]  # "Movies & OVAs", "My Hero Academia Movies + OVAs"
        if not _KIND_FOLDER.match(title):
            return None  # "Clannad and Specials"
    if not held:
        return None
    title = re.sub(r"(?:^|\s+)the$", "", title, flags=re.IGNORECASE)
    show, show_year, _ = folder_name(title) if title else (None, None, None)
    if show is not None and season_of_folder(show) is not None:
        show = None  # "Season 1 Specials"
    films = held == {"films"}
    return _Kind(
        holds="films" if films else "specials" if held == {"specials"} else None,
        show=show,
        year=show_year or year,
        library=films and show is None and not listed,
    )


def _whose(folder: PurePath) -> str | None:
    """The show whose films or specials a folder holds: "Pokemon\\Movies", "Pokemon Movies"."""
    kind = _kind_folder(half_width(folder.name))
    if kind is None:
        return None
    show = _show(folder.parent)[0] or kind.show
    return show if show is not None and _a_name(show) else None


def _listed(
    name: str, above: str | None, above_year: int | None, inside: str | None
) -> Folders | None:
    """A folder numbered in a list. Under a show's, it's a part of the show with a name of its
    own ("Pokemon\\02 - Orange Islands"), unless its name has the show's in it or a year: then
    it's a title of its own ("Dragon Ball\\02 - Dragon Ball Z"), as it is among a show's films
    ("Pokemon\\Movies\\1 - Mewtwo Strikes Back"). Anywhere else only a number that can't be a
    title's own goes: "01 - Naruto" is Naruto, "86 - Eighty Six" stays."""
    found = _LIST_NUMBER.match(name)
    if found is None:
        return None
    title, year, _ = folder_name(name[found.end() :])
    if title is None or not re.search(r"[^\W\d_]", title):
        return None
    if above is not None and year is None and above.casefold() not in title.casefold():
        return Folders(above, above_year, season_name=title)
    if inside is None and not found["number"].startswith("0") and "." not in found["mark"]:
        return None
    return Folders(title, year, inside=inside)


def _a_name(words: str) -> bool:
    """Whether a folder's words can be a show's name: not a library's ("TV") nor an article."""
    return words.casefold() not in _GENERAL_FOLDERS | _ARTICLES
