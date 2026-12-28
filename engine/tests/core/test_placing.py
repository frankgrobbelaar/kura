"""Where a file sits in a TMDB show: numbered by season, counted straight through, or by date."""

import json
from collections.abc import Collection
from dataclasses import replace
from datetime import date
from pathlib import Path, PureWindowsPath

import pytest

from kura.core.catalog import Anime, Show, TitleKind, anime_list, season_names, show
from kura.core.identify import FileFacts
from kura.core.names import Kind, ParsedName, parse_name
from kura.core.placing import (
    How,
    Placement,
    as_numbered,
    counted_on,
    goes_on_from,
    in_season,
    lists_special,
    numbered_through,
    place,
)
from tests.services import POKEMON_DETAILS
from tests.tmdb_data import DBZ_SEASONS, tv_details

ANILIST = Path(__file__).parent.parent / "data" / "anilist"


def tmdb_show(details: dict[str, object]) -> Show:
    found = show(details)
    assert found is not None
    return found


DBZ = tmdb_show(tv_details(12971, "Dragon Ball Z", DBZ_SEASONS, first_aired=date(1989, 4, 26)))

# Attack on Titan as TMDB has it: season 3 holds both of AniList's parts, the second starting
# with episode 13 on 29 April 2019.
TITAN = tmdb_show(
    tv_details(
        1429,
        "Attack on Titan",
        (25, 12, 22, 30),
        first_aired=date(2013, 4, 7),
        aired={
            (2, 1): date(2017, 4, 1),
            (3, 1): date(2018, 7, 23),
            (3, 13): date(2019, 4, 29),
            (4, 1): date(2020, 12, 7),
        },
    )
)

# Cowboy Bebop with its specials in season 0; the second first aired on 26 June 1998.
BEBOP = tmdb_show(
    tv_details(
        30991,
        "Cowboy Bebop",
        (26,),
        first_aired=date(1998, 4, 3),
        specials=3,
        special_dates=(date(1998, 4, 3), date(1998, 6, 26), date(2012, 12, 21)),
    )
)


def anilist(name: str, anime_id: int) -> Anime:
    found = anime_list(json.loads((ANILIST / f"{name}.json").read_text(encoding="utf-8")))
    return next(entry for entry in found if entry.id == anime_id)


def placed(path: str, where: Show, entry: Anime | None = None) -> Placement | None:
    return place(parse_name(PureWindowsPath(path)), where, entry)


def test_a_number_counted_straight_through_finds_its_season():
    # 39 + 35 + 33 + 32 = 139 episodes in seasons 1 to 4: episode 150 is season 5's eleventh.
    assert placed(r"D:\Anime\Dragon Ball Z\Dragon Ball Z - 150.mkv", DBZ) == Placement(
        5, 11, None, How.STRAIGHT
    )
    assert placed(r"D:\Anime\[Group] DBZ - 001 [480p].mkv", DBZ) == Placement(
        1, 1, None, How.STRAIGHT
    )
    assert placed(r"D:\Anime\Dragon Ball Z\Dragon Ball Z - 291.mkv", DBZ) == Placement(
        9, 38, None, How.STRAIGHT
    )


def test_a_number_past_the_last_episode_isnt_placed():
    assert placed(r"D:\Anime\Dragon Ball Z\Dragon Ball Z - 292.mkv", DBZ) is None


@pytest.mark.parametrize(
    "path",
    [
        # Nine seasons: a tenth's fifth episode, new or not yet on TMDB, isn't the show's fifth.
        r"D:\Anime\Dragon Ball Z - S10E05.mkv",
        r"D:\Anime\Dragon Ball Z\Season 10\05.mkv",
        # Season 4 has 32: a 33rd counted through the show would be season 1's.
        r"D:\Anime\Dragon Ball Z - S04E33.mkv",
    ],
)
def test_a_number_past_its_season_is_never_counted_back_into_an_earlier_one(path: str):
    # Placed there, the real episode of that number looks like a copy, and Tidy up would set
    # one of them aside. It waits for the owner instead.
    assert placed(path, DBZ) is None


def test_a_season_and_episode_are_taken_as_they_are():
    assert placed(r"D:\Anime\Dragon Ball Z - S04E05 - Title.mkv", DBZ) == Placement(
        4, 5, None, How.NUMBERED
    )
    assert placed(r"D:\Anime\Dragon Ball Z\Season 04\05.mkv", DBZ) == Placement(
        4, 5, None, How.NUMBERED
    )


def test_a_season_with_numbers_counted_through_the_show():
    # HorribleSubs numbered Attack on Titan's third season on from the second: 38 to 59.
    found = placed(r"D:\Anime\[HorribleSubs] Shingeki no Kyojin S3 - 49 [720p].mkv", TITAN)

    assert found == Placement(3, 12, None, How.STRAIGHT)


def test_a_later_part_numbered_from_one_again_is_placed_by_its_first_air_date():
    part_two = anilist("attack-on-titan-season-3-part-2", 104578)

    found = placed(
        r"D:\Anime\[SubsPlease] Shingeki no Kyojin S3 Part 2 - 03 (1080p).mkv", TITAN, part_two
    )

    assert found == Placement(3, 15, None, How.BY_DATE)


def test_the_first_entry_of_a_show_doesnt_shift_its_numbers():
    dbz = anilist("dragon-ball-z", 813)  # starts with the show's first episode

    found = placed(r"D:\Anime\Dragon Ball Z\Dragon Ball Z - S04E05.mkv", DBZ, dbz)

    assert found == Placement(4, 5, None, How.NUMBERED)


def test_two_episodes_in_one_file_stay_in_one_season():
    assert placed(r"D:\Anime\Dragon Ball Z - 001-002.mkv", DBZ) == Placement(1, 1, 2, How.STRAIGHT)
    # 39 and 40 straddle seasons 1 and 2: only the first is placed.
    assert placed(r"D:\Anime\Dragon Ball Z - 039-040.mkv", DBZ) == Placement(
        1, 39, None, How.STRAIGHT
    )


def test_a_special_goes_to_season_zero_by_the_date_it_first_aired():
    yoseatsume = anilist("cowboy-bebop", 4037)  # first aired 26 June 1998

    found = placed(r"D:\Anime\Cowboy Bebop\Cowboy Bebop - OVA.mkv", BEBOP, yoseatsume)

    assert found == Placement(0, 2, None, How.BY_DATE)


def test_a_special_already_numbered_keeps_its_number():
    found = placed(r"D:\Anime\Cowboy Bebop\Specials\Cowboy Bebop - 03.mkv", BEBOP)

    assert found == Placement(0, 3, None, How.NUMBERED)


def test_a_special_kura_cant_date_or_number_isnt_placed():
    assert placed(r"D:\Anime\Cowboy Bebop\Cowboy Bebop - OVA.mkv", BEBOP) is None
    assert placed(r"D:\Anime\Dragon Ball Z\Specials\Dragon Ball Z - 01.mkv", DBZ) is None


def test_films_and_extras_arent_episodes():
    assert placed(r"D:\Anime\Cowboy Bebop - The Movie (2001).mkv", BEBOP) is None
    assert placed(r"D:\Anime\Cowboy Bebop\Extras\NCOP01.mkv", BEBOP) is None


def test_a_special_named_the_plex_way_keeps_its_number_whatever_its_entry():
    yoseatsume = anilist("cowboy-bebop", 4037)  # first aired 26 June 1998, TMDB's S00E02

    found = placed(
        "D:/Anime/Cowboy Bebop (1998)/Specials/Cowboy Bebop (1998) - S00E03.mkv", BEBOP, yoseatsume
    )

    assert found == Placement(0, 3, None, How.NUMBERED)


def test_a_series_says_nothing_about_which_special_a_file_is():
    bebop = anilist("cowboy-bebop", 1)  # first aired 3 April 1998, the day TMDB's S00E01 did

    assert placed("D:/Anime/Cowboy Bebop/Cowboy Bebop - OVA.mkv", BEBOP, bebop) is None


# Dragon Ball Z with some of its specials, named as TMDB names them.
DBZ_SPECIALS = tmdb_show(
    tv_details(
        12971,
        "Dragon Ball Z",
        DBZ_SEASONS,
        first_aired=date(1989, 4, 26),
        specials=6,
        special_dates=[
            date(1990, 10, 17),
            date(1992, 7, 17),
            date(1993, 2, 24),
            date(1993, 8, 6),
            date(1993, 8, 7),
            date(2011, 12, 17),
        ],
        titles={
            (0, 1): "Bardock - The Father of Goku",
            (0, 2): "Summer Vacation Special",
            (0, 3): "The History of Trunks",
            (0, 4): "Plan to Eradicate the Saiyans (1)",
            (0, 5): "Plan to Eradicate the Saiyans (2)",
            (0, 6): "Episode of Bardock",
        },
    )
)
SPECIALS = r"D:\Anime\DRAGON BALL Z (1989-2019) - The COMPLETE Series\3. TV Specials (1990-2013)"


@pytest.mark.parametrize(
    ("name", "number"),
    [
        ("Dragon Ball Z - Special 01 - Bardock, The Father of Goku (1990 BluRay).mkv", 1),
        ("Dragon Ball Z - Special 02a - Summer Vacation aka Movie Overview (1992).mkv", 2),
        ("Dragon Ball Z - Special 06 - The History of Trunks (1995 BluRay).mkv", 3),
        ("Dragon Ball Z - OVA 01a - Plan to Eradicate The Saiyans, Part 1 of 2 (1993).mkv", 4),
        ("Dragon Ball Z - OVA 01b - Plan to Eradicate The Saiyans, Part 2 of 2 (1993).mkv", 5),
        ("Dragon Ball Z - OVA 04 - The Episode of Bardock (2011 - 1080p JAP Audio).mkv", 6),
    ],
)
def test_a_special_goes_by_its_own_name_among_the_shows_specials(name: str, number: int):
    series = anilist("dragon-ball-z", 813)

    found = placed(rf"{SPECIALS}\{name}", DBZ_SPECIALS, series)

    assert found == Placement(0, number, None, How.BY_NAME)


@pytest.mark.parametrize(
    "name",
    [
        "Dragon Ball Z - Special 02b - Summer Vacation COMMERCIALS (1992).mkv",
        "Dragon Ball Z - Special 05 (GT) - A Hero's Legacy (1997 DVDRip).mkv",
    ],
)
def test_a_special_whose_name_fits_none_of_the_shows_well_isnt_placed(name: str):
    assert placed(rf"{SPECIALS}\{name}", DBZ_SPECIALS, anilist("dragon-ball-z", 813)) is None


def test_an_entry_found_by_a_specials_own_name_goes_by_its_names_among_the_shows():
    names = ("Dragon Ball Z: Atsumare! Goku's World", "ドラゴンボールZ 集まれ!悟空ワールド")
    show_ = tmdb_show(
        tv_details(
            12971,
            "Dragon Ball Z",
            DBZ_SEASONS,
            first_aired=date(1989, 4, 26),
            specials=3,
            titles={
                (0, 1): "Bardock",
                (0, 2): "Summer Vacation Special",
                (0, 3): "Atsumare Goku World",
            },
        )
    )

    goku = replace(anilist("dragon-ball-gt", 987), title=names[0], titles=names)
    another = replace(goku, titles=("Dragon Ball Z: Something Else",))

    assert place(ParsedName(Kind.SPECIAL), show_, goku) == Placement(0, 3, None, How.BY_NAME)
    assert place(ParsedName(Kind.SPECIAL), show_, another) is None


def test_a_one_off_special_is_the_one_from_its_day_whatever_the_release_numbers_it():
    gt = tmdb_show(
        tv_details(
            888,
            "Dragon Ball GT",
            (64,),
            first_aired=date(1996, 2, 7),
            specials=2,
            special_dates=(date(1997, 3, 26), date(2023, 1, 1)),
        )
    )
    legacy = anilist("dragon-ball-gt", 987)  # one episode, first aired 26 March 1997

    found = placed(rf"{SPECIALS}\Dragon Ball Z - Special 05 (GT) - A Hero's Legacy.mkv", gt, legacy)

    assert found == Placement(0, 1, None, How.BY_DATE)


# Pokémon's specials: one story in three parts, two of one name, and one whole.
POKEMON_SPECIALS = tmdb_show(
    tv_details(
        60572,
        "Pokémon",
        (82,),
        first_aired=date(1997, 4, 1),
        specials=6,
        special_dates=(
            date(2001, 12, 30),
            date(2001, 12, 30),
            date(2001, 12, 30),
            date(2013, 10, 3),
            date(2014, 11, 6),
            date(2000, 12, 30),
        ),
        titles={
            (0, 1): "The Legend of Thunder! (1)",
            (0, 2): "The Legend of Thunder! (2)",
            (0, 3): "The Legend of Thunder! (3)",
            (0, 4): "Mega Evolution Special I",
            (0, 5): "Mega Evolution Special II",
            (0, 6): "Mewtwo Returns",
        },
    )
)


@pytest.mark.parametrize(
    ("name", "first", "last"),
    [
        ("S00E04-E05", 4, 5),
        ("S00E04-E09", 4, None),  # past the list's last: as far as it's sure
        ("S00E06", 6, None),
    ],
)
def test_several_specials_in_one_file_are_all_of_them(name: str, first: int, last: int | None):
    found = placed(rf"D:\Anime\Pokemon\Specials\Pokemon - {name}.mkv", POKEMON_SPECIALS)

    assert found == Placement(0, first, last, How.NUMBERED)


def special(
    anime_id: int, title: str, start: date, episodes: int, end: date | None = None
) -> Anime:
    """One of Pokémon's specials, as an entry of its own on AniList."""
    like = anilist("cowboy-bebop", 1)
    return replace(
        like,
        id=anime_id,
        titles=(title,),
        title=title,
        kind=TitleKind.SPECIAL,
        start=start,
        end=end or start,
        episodes=episodes,
    )


THUNDER = special(1525, "Pokémon: The Legend of Thunder!", date(2001, 12, 30), 1)
MEGA = special(
    20683, "Pokémon XY: The Strongest Mega Evolution", date(2013, 10, 3), 2, date(2014, 11, 6)
)


@pytest.mark.parametrize(
    ("name", "minutes", "expected"),
    [
        ("Pokemon - The Legend of Thunder", 69, (1, 3)),  # all of it
        ("Pokemon - The Legend of Thunder", 23, None),  # one of its parts, and it doesn't say which
        ("Pokemon - The Legend of Thunder", None, (1, 3)),
        ("Pokemon - The Legend of Thunder - Part 2", 23, (2, None)),
        ("Pokemon - The Legend of Thunder CD3", 23, (3, None)),
        ("Pokemon - The Legend of Thunder - Part 4", 23, None),
    ],
)
def test_a_one_off_the_list_has_in_parts_is_the_part_or_all_of_them(
    name: str, minutes: float | None, expected: tuple[int, int | None] | None
):
    parsed = replace(
        parse_name(PureWindowsPath(rf"D:\Anime\Pokemon\Specials\{name}.mkv")), kind=Kind.SPECIAL
    )

    found = place(parsed, POKEMON_SPECIALS, THUNDER, minutes)

    assert (found and (found.episode, found.last)) == expected


def test_an_entry_of_several_specials_goes_by_its_name_and_the_files_number():
    named = replace(MEGA, titles=("Mega Evolution Special",))
    second = parse_name(PureWindowsPath(r"D:\Anime\Downloads\Mega Evolution Special - 02.mkv"))

    assert place(replace(second, kind=Kind.SPECIAL), POKEMON_SPECIALS, named) == Placement(
        0, 5, None, How.BY_NAME
    )


@pytest.mark.parametrize(("number", "expected"), [(None, 4), (1, 4), (2, 5), (3, None)])
def test_an_entry_of_several_specials_counts_on_from_its_first_day(
    number: int | None, expected: int | None
):
    # Its third would be Mewtwo Returns, which aired before it began.
    parsed = replace(
        parse_name(PureWindowsPath(r"D:\Anime\Downloads\Strongest Mega.mkv")),
        kind=Kind.SPECIAL,
        episode=number,
    )

    found = place(parsed, POKEMON_SPECIALS, MEGA)

    assert (found.episode if found else None) == expected


def test_episode_zero_of_a_later_part_isnt_the_episode_before_it():
    part_two = anilist("attack-on-titan-season-3-part-2", 104578)

    found = placed(
        "D:/Anime/[SubsPlease] Shingeki no Kyojin S3 Part 2 - 00 (1080p).mkv", TITAN, part_two
    )

    assert found is None


def test_a_show_lists_a_special_by_the_day_it_first_aired():
    assert lists_special(BEBOP, date(1998, 6, 27))  # a day out, as listings are
    assert not lists_special(BEBOP, date(1998, 7, 10))
    assert not lists_special(DBZ, date(1989, 4, 26))  # no specials at all


# My Hero Academia's first three seasons as TMDB has them, for the owner's own pack.
HEROES = tmdb_show(
    tv_details(65930, "My Hero Academia", (13, 25, 25), first_aired=date(2016, 4, 3))
)
HEROES_PACK = r"F:\Anime\[Anime Time] Boku No Hero Academia (My Hero Academia)"


def heroes(season: int, *numbers: int, named: str = "{n:02}") -> list[FileFacts]:
    """The pack's files in its "Season 0N" folder, each with its number as its id."""
    folder = rf"{HEROES_PACK}\[Anime Time] My Hero Academia Season 0{season}"
    files: list[FileFacts] = []
    for n in numbers:
        file = PureWindowsPath(rf"{folder}\[Anime Time] My Hero Academia - {named.format(n=n)}.mkv")
        files.append(FileFacts(n, file, parse_name(file), 24.0))
    return files


def test_a_season_folder_numbered_straight_through_the_show_goes_by_its_numbers():
    # Season 02 holds episodes 14 to 38: the show's 14th is its season 2's first.
    files = heroes(2, *range(14, 39))

    straight = numbered_through(files, HEROES)

    assert straight == set(range(14, 39))
    first, last = (place(replace(files[i].parsed, folder_season=None), HEROES) for i in (0, -1))
    assert (first, last) == (
        Placement(2, 1, None, How.STRAIGHT),
        Placement(2, 25, None, How.STRAIGHT),
    )


def test_a_season_folder_numbered_from_one_keeps_its_season():
    assert numbered_through(heroes(2, *range(1, 26)), HEROES) == set()
    assert numbered_through(heroes(1, *range(1, 14)), HEROES) == set()  # the same either way


def test_a_season_folder_missing_its_first_file_still_counts_straight_through():
    # 15 to 38: past season 1's 13, and on past season 2's own 25.
    assert numbered_through(heroes(2, *range(15, 39)), HEROES) == set(range(15, 39))


@pytest.mark.parametrize("first", [14, 15])
def test_a_season_folder_whose_numbers_could_be_either_keeps_its_season(first: int):
    # 14 to 25 are season 2's own numbers as well: nothing says they count straight through.
    assert numbered_through(heroes(2, *range(first, 26)), HEROES) == set()


def test_a_releases_other_seasons_tell_how_it_numbers_one_that_could_be_either():
    files = [*heroes(2, *range(14, 21)), *heroes(3, *range(39, 46))]

    assert numbered_through(files, HEROES) == {*range(14, 21), *range(39, 46)}


def test_each_folder_tells_its_own_numbering():
    files = [*heroes(2, *range(14, 39)), *heroes(3, *range(1, 26))]

    assert numbered_through(files, HEROES) == set(range(14, 39))


def test_a_name_that_says_its_season_goes_by_it():
    files = heroes(2, *range(14, 26), named="S02E{n:02}")

    assert numbered_through(files, HEROES) == set()


@pytest.mark.parametrize(
    ("path", "minutes", "where"),
    [
        (r"D:\Anime\Cowboy Bebop\Cowboy Bebop - 02.mkv", 115, None),  # a film's length
        (r"D:\Anime\Cowboy Bebop\Cowboy Bebop - 02.mkv", 24, (1, 2)),
        (r"D:\Anime\Cowboy Bebop\Cowboy Bebop - 02.mkv", 48, (1, 2)),  # of double length
        (r"D:\Anime\Cowboy Bebop\Cowboy Bebop - 02.mkv", None, (1, 2)),
        (r"D:\Anime\Cowboy Bebop\Cowboy Bebop - 01-04.mkv", 96, (1, 1)),  # four of them
        (r"D:\Anime\Cowboy Bebop\Cowboy Bebop - S01E02.mkv", 115, (1, 2)),  # its code says so
        (r"D:\Anime\Cowboy Bebop\Season 1\02.mkv", 115, (1, 2)),  # and its folder
    ],
)
def test_a_number_alone_makes_no_episode_of_a_file_as_long_as_a_film(
    path: str, minutes: float | None, where: tuple[int, int] | None
):
    found = place(parse_name(PureWindowsPath(path)), BEBOP, None, minutes)

    assert (found and (found.season, found.episode)) == where


def test_an_episode_listed_as_long_as_a_film_can_be_one():
    long = tuple(replace(e, minutes=70 if e.number == 1 else 24) for e in BEBOP.episodes)
    show = replace(BEBOP, episodes=long)

    first = place(parse_name(PureWindowsPath(r"D:\Anime\Cowboy Bebop - 01.mkv")), show, None, 70)
    second = place(parse_name(PureWindowsPath(r"D:\Anime\Cowboy Bebop - 02.mkv")), show, None, 70)

    assert (first is not None, second) == (True, None)


def given(path: str, season: int) -> Placement | None:
    """Where a file goes in Dragon Ball Z when the owner says which season it is."""
    return in_season(parse_name(PureWindowsPath(path)), DBZ, season)


def test_the_season_the_owner_gives_holds_the_episode_by_its_number():
    assert given(r"D:\Anime\Downloads\[subs] ep08 final.mkv", 3) == Placement(
        3, 8, None, How.NUMBERED
    )
    # Whatever season its name gave: the owner's word is the one that counts.
    assert given(r"D:\Anime\Dragon Ball Z - S01E08.mkv", 3) == Placement(3, 8, None, How.NUMBERED)


def test_a_number_counted_through_the_show_goes_where_it_lands_in_the_season_given():
    # Seasons 1 and 2 hold 39 and 35: the show's 80th episode is season 3's sixth.
    assert given(r"D:\Anime\Dragon Ball Z - 080.mkv", 3) == Placement(3, 6, None, How.STRAIGHT)


def test_an_episode_the_season_given_doesnt_hold_isnt_placed():
    assert given(r"D:\Anime\Dragon Ball Z - 040.mkv", 3) is None  # the 40th is season 2's first
    assert given(r"D:\Anime\Dragon Ball Z - 05.mkv", 10) is None  # nine seasons
    assert given(r"D:\Anime\Old DVDs\VTS_01_1.VOB", 3) is None  # no number at all


def test_two_episodes_in_one_file_stay_in_the_season_given():
    assert given(r"D:\Anime\Dragon Ball Z - 08-09.mkv", 3) == Placement(3, 8, 9, How.NUMBERED)
    # Season 3 holds 33 episodes: the second isn't in it.
    assert given(r"D:\Anime\Dragon Ball Z - 33-34.mkv", 3) == Placement(3, 33, None, How.NUMBERED)


# Pokémon XY on AniList: 93 episodes from 17 October 2013. TMDB has it as seasons 3 and 4 of a
# show whose fifth, XYZ, AniList keeps apart.
KALOS = tmdb_show(
    tv_details(
        60572,
        "Pokémon",
        (60, 60, 48, 45, 47),
        first_aired=date(1997, 4, 1),
        aired={(3, 1): date(2013, 10, 17)},
    )
)


@pytest.mark.parametrize(
    ("name", "season", "episode"),
    [
        ("Pokemon XY - S04E05.mkv", 4, 5),  # the show's own season
        ("Pokemon XY - S05E05.mkv", 5, 5),  # and one after it
        ("Pokemon XY - S01E05.mkv", 3, 5),  # the part's first, and its second
        ("Pokemon XY - S02E05.mkv", 4, 5),
        ("Pokemon XY - 05.mkv", 3, 5),  # its own numbers, through its seasons and past them
        ("Pokemon XY - 50.mkv", 4, 2),
        ("Pokemon XY - 94.mkv", 5, 1),
        ("Pokemon XY - 125.mkv", 3, 5),  # counted through the show
    ],
)
def test_a_part_of_several_seasons_goes_by_its_own_and_by_the_shows(
    name: str, season: int, episode: int
):
    found = placed(rf"D:\Anime\Downloads\{name}", KALOS, anilist("pokemon", 19291))

    assert found is not None
    assert (found.season, found.episode) == (season, episode)


def test_a_part_called_as_the_season_is_has_that_seasons_numbers():
    # AniList's third season is part of TMDB's second, which has a third of its own.
    season_3 = replace(
        anilist("pokemon", 19291), title="Kalos Season 3", titles=("Kalos Season 3",), episodes=20
    )
    show_ = tmdb_show(
        tv_details(
            1,
            "Kalos",
            (25, 40, 25),
            first_aired=date(2010, 1, 1),
            aired={(2, 21): date(2013, 10, 17)},
        )
    )

    found = placed(r"D:\Anime\Kalos - S03E05.mkv", show_, season_3)

    assert found == Placement(2, 25, None, How.BY_DATE)


def in_folder(folder: str, *numbers: int, name: str = "{n}") -> list[FileFacts]:
    """Files of Dragon Ball Z in one folder, each with its number as its id."""
    paths = [(n, PureWindowsPath(rf"D:\Anime\{folder}\{name.format(n=n)}.avi")) for n in numbers]
    return [FileFacts(n, path, parse_name(path), 24.0) for n, path in paths]


def test_a_season_folders_numbers_can_give_the_season_too():
    read = as_numbered(in_folder(r"Dragon Ball Z\Season 2", 201, 202, 235), DBZ)

    found = {n: place(parsed, DBZ) for n, parsed in read.items()}
    assert found == {
        201: Placement(2, 1, None, How.NUMBERED),
        202: Placement(2, 2, None, How.NUMBERED),
        235: Placement(2, 35, None, How.NUMBERED),
    }


@pytest.mark.parametrize(
    "numbers",
    [
        (201, 236),  # its season 2 has 35
        (99, 100, 201),  # numbered on through a pack of every season
    ],
)
def test_numbers_that_dont_all_fit_the_season_are_no_season_and_episode_in_one(
    numbers: tuple[int, ...],
):
    read = as_numbered(in_folder(r"Dragon Ball Z\Season 2", *numbers), DBZ)

    assert all(parsed.season is None for parsed in read.values())


def test_a_season_whose_own_episodes_are_past_a_hundred_counts_through_the_show():
    # Season 4 holds the show's 108th to 139th.
    read = as_numbered(in_folder(r"Dragon Ball Z\Season 4", *range(108, 140)), DBZ)

    assert place(read[108], DBZ) == Placement(4, 1, None, How.STRAIGHT)


def test_without_a_seasons_folder_the_numbers_of_several_seasons_tell():
    several = in_folder("Dragon Ball Z", 101, 102, 103, 201, 202, 203, name="DBZ {n}")
    two = in_folder("Dragon Ball Z", 101, 201, name="DBZ {n}")

    read = as_numbered(several, DBZ)

    assert place(read[203], DBZ) == Placement(2, 3, None, How.NUMBERED)
    assert as_numbered(two, DBZ) == {}  # they may be the show's 101st and 201st


def test_without_a_shows_list_only_whole_seasons_tell():
    def read(folder: str, *numbers: int) -> dict[int, tuple[int | None, int | None]]:
        files = in_folder(rf"Dragon Ball Z{folder}", *numbers)
        return {n: (each.season, each.episode) for n, each in as_numbered(files, None).items()}

    assert read(r"\Season 1", 101, 102, 139) == {101: (1, 1), 102: (1, 2), 139: (1, 39)}
    assert read(r"\Season 1", 101, 102) == {}  # too few to tell
    assert read(r"\Season 1", 102, 103, 104) == {}  # may count on from the hundred before
    assert read(r"\Season 1", 99, 100, 101) == {}
    assert read("", 101, 102, 103) == {}  # may be the show's own count
    several = read("", 101, 102, 103, 201, 202, 203)
    assert (several[102], several[203]) == ((1, 2), (2, 3))


@pytest.mark.parametrize(
    ("numbers", "season", "goes_on"),
    [
        (range(1, 159), 3, True),  # seasons 3, 4 and 5, of 41, 52 and 65, as one series
        ([38, 60], 3, True),  # a few of those
        (range(1, 42), 3, False),  # the season's own
        (range(1, 44), 3, False),  # lists differ by an episode or two
        ([55, 60], 3, False),  # nothing says from where they count
        (range(1, 160), 3, False),  # more than the show has from there
        (range(119, 200), 3, False),  # the show's own count
        (range(80, 130), 2, False),  # and a release's, three behind it
        (range(1, 100), 1, False),  # from its first season that's the show's count
    ],
)
def test_numbers_that_go_on_from_a_seasons_first_into_the_next(
    numbers: Collection[int], season: int, *, goes_on: bool
):
    assert goes_on_from(numbers, POKEMON, season) is goes_on


def test_an_episode_whose_number_goes_on_from_its_seasons_first():
    def at(name: str) -> Placement | None:
        parsed = parse_name(PureWindowsPath(rf"D:\Anime\Pokemon\Johto\{name}.mkv"))
        return place(replace(parsed, folder_season=3, goes_on=True), POKEMON)

    assert at("41") == Placement(3, 41, None, How.STRAIGHT)
    assert at("42") == Placement(4, 1, None, How.STRAIGHT)
    assert at("94-95") == Placement(5, 1, 2, How.STRAIGHT)
    assert at("159") is None


def test_files_the_owner_says_are_of_a_season_are_read_one_way():
    def at(number: int, *others: int) -> Placement | None:
        path = PureWindowsPath(rf"D:\Anime\Pokemon\Johto\{number}.mkv")
        return in_season(parse_name(path), POKEMON, 3, {number, *others})

    assert at(119) == Placement(3, 1, None, How.STRAIGHT)  # counted through the show
    assert at(119, 1, 158) == Placement(5, 26, None, How.STRAIGHT)  # from its first on
    assert at(41, 1, 159) == Placement(3, 41, None, How.NUMBERED)
    assert at(159, 1, 41) is None  # more than there are from there on, and no copy of its 41st


def parts(*folders: tuple[str, range]) -> dict[int, FileFacts]:
    """Files of a show in folders of its parts, by the number they're given here."""
    paths = [
        PureWindowsPath(rf"D:\Anime\Pokemon\{folder}\{n:02} - Title.mkv")
        for folder, numbers in folders
        for n in numbers
    ]
    return {at: FileFacts(at, path, parse_name(path), 24.0) for at, path in enumerate(paths)}


POKEMON = tmdb_show(POKEMON_DETAILS)  # five seasons, from 82 episodes on
POKEMON_SEASONS = season_names(POKEMON_DETAILS)


@pytest.mark.parametrize(
    "folders",
    [
        [("Kanto", range(1, 83)), ("Orange Islands", range(83, 119))],
        [("Kanto", range(1, 13)), ("Hoenn", range(13, 25))],  # each on from the one before
        [("Kanto", range(1, 4)), ("Hoenn", range(277, 280))],
        [("Johto", range(125, 127))],  # its seasons' episodes, and more than they are
        [("Hoenn", range(277, 280))],  # past as many as most parts have
    ],
)
def test_parts_whose_numbers_count_through_the_show(folders: list[tuple[str, range]]):
    files = parts(*folders)

    assert counted_on(files.values(), POKEMON, POKEMON_SEASONS) == set(files)


@pytest.mark.parametrize(
    "folders",
    [
        [("Kanto", range(1, 4)), ("Johto", range(1, 4))],
        [("Johto", range(5, 6))],  # a few of a part's say as little as all of them
        [("Kanto", range(1, 4)), ("Hoenn", range(5, 9))],
        [("Johto", range(60, 62))],  # its two seasons' sixtieth: the show's is Indigo League's
        [("Johto", range(1, 159))],  # three seasons, and it's called as two of them
    ],
)
def test_parts_whose_numbers_may_count_from_one_dont(folders: list[tuple[str, range]]):
    files = parts(*folders)

    assert counted_on(files.values(), POKEMON, POKEMON_SEASONS) == set()


def test_the_first_part_in_a_list_counts_from_the_shows_first():
    files = parts(("01 - Kanto", range(1, 3)), ("02 - Johto", range(1, 3)))

    assert counted_on(files.values(), POKEMON, POKEMON_SEASONS) == {0, 1}


def test_a_show_of_one_season_is_counted_through_when_its_parts_numbers_are_apart():
    files = parts(("The Beginning", range(1, 4)), ("The End", range(15, 17)))

    assert counted_on(files.values(), BEBOP, {}) == set(files)


@pytest.mark.parametrize(("year", "at"), [(2015, 1), (2017, None)])
def test_a_shows_only_special_is_one_of_its_year(year: int, at: int | None):
    show_ = tmdb_show(
        tv_details(
            4103,
            "Quiet Hours",
            (6,),
            first_aired=date(2015, 9, 1),
            specials=1,
            special_dates=[date(2015, 12, 24)],
        )
    )

    found = placed(rf"D:\Videos\Quiet Hours\Specials\{year}.mkv", show_)

    assert found == (Placement(0, at, None, How.NUMBERED) if at else None)


@pytest.mark.parametrize("name", ["Commentary 2", "Credits 02", "New Year Special 2"])
def test_a_number_that_ends_a_specials_own_name_isnt_the_shows(name: str):
    assert placed(rf"D:\Anime\Pokemon\Specials\{name}.mkv", POKEMON_SPECIALS) is None


@pytest.mark.parametrize(
    "name",
    ["Pocket Monsters Special 2", "Pocket Monsters OVA 2", "Pocket Monsters 2", "OVA 2", "02"],
)
def test_one_after_any_of_the_shows_names_is(name: str):
    entry = anilist("pokemon", 527)

    found = placed(rf"D:\Anime\Pokemon\Specials\{name}.mkv", POKEMON_SPECIALS, entry)

    assert found == Placement(0, 2, None, How.NUMBERED)
