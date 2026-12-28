"""A show's episodes told by their own titles, whatever numbers a release gives them."""

from datetime import date
from pathlib import PureWindowsPath

import pytest

from kura.core.catalog import Show, show
from kura.core.identify import FileFacts
from kura.core.names import parse_name
from kura.core.own_titles import Told, by_titles, told_by_titles
from kura.core.placing import How, Placement, place
from tests.tmdb_data import tv_details

TITLES = {
    (1, 1): "Pokémon - I Choose You!",
    (1, 2): "Pokémon Emergency!",
    (1, 3): "Ash Catches a Pokémon",
    (1, 4): "Challenge of the Samurai",
    (1, 5): "Showdown in Pewter City",
    (1, 6): "Clefairy and the Moon Stone",
    (1, 7): "The Water Flowers of Cerulean City",
    (1, 8): "The Path to the Pokémon League",
    (1, 9): "The School of Hard Knocks",
    (1, 10): "The Problem with Paras",
    (2, 1): "The Kidnapped Riolu (1)",
    (2, 2): "The Kidnapped Riolu (2)",
    (2, 3): "Old Rivals",
    (2, 5): "Old Rivals",
    (0, 1): "Holiday Hi-Jynx",
    (0, 2): "Snow Way Out!",
}


def listed(
    titles: dict[tuple[int, int], str], seasons: tuple[int, ...] = (10, 6), specials: int = 2
) -> Show:
    first = date(1997, 4, 1)
    found = show(
        tv_details(60572, "Pokémon", seasons, first_aired=first, specials=specials, titles=titles)
    )
    assert found is not None
    return found


POKEMON = listed(TITLES)


def told(
    names: list[str],
    where: Show = POKEMON,
    *,
    folder: str = "Season 1",
    minutes: float = 24.0,
) -> tuple[list[tuple[int, int] | None], Told]:
    """Where files in "Pokemon\\Season 1" go, in their order, and which titles say so."""
    paths = [PureWindowsPath(rf"D:\Anime\Pokemon\{folder}\{name}.mkv") for name in names]
    files = [FileFacts(at, path, parse_name(path), minutes) for at, path in enumerate(paths)]
    found = by_titles(files, {f.id: place(f.parsed, where) for f in files}, where)
    places = [found.places[f.id] for f in files]
    return [(p.season, p.episode) if p else None for p in places], found


def known(*names: str, where: Show = POKEMON) -> bool:
    """Whether files whose names call the show otherwise are the show's by their titles."""
    paths = [PureWindowsPath(rf"D:\Anime\Kanto\Kanto - {name}.mkv") for name in names]
    files = [FileFacts(at, path, parse_name(path), 24.0) for at, path in enumerate(paths)]
    return told_by_titles(files, where)


def test_a_show_is_known_by_several_of_its_episodes_titles_whatever_their_numbers():
    assert known(
        "01 - Pokemon I Choose You", "03 - Challenge of the Samurai", "04 - Showdown in Pewter City"
    )
    # Not by a few of many: those may be any show's.
    assert not known(
        "01 - Pokemon I Choose You",
        "03 - Challenge of the Samurai",
        "04 - Showdown in Pewter City",
        "05 - Low Tide",
        "06 - High Water",
        "07 - The Long Night",
        "08 - Home Again",
    )
    assert not known("S01E05", "S01E06")


def test_a_show_is_known_by_one_title_that_says_enough_at_its_own_number():
    assert known("S01E05 - Showdown in Pewter City")
    assert not known("S01E06 - Showdown in Pewter City")
    assert not known("S01E01 - Pilot", where=listed({(1, 1): "Pilot"}))  # many shows have one


def test_a_title_the_list_has_once_counts_over_the_number():
    # The release leaves out the third episode, and numbers the rest on.
    where, found = told(
        ["S01E02 - Pokemon Emergency", "S01E03 - Challenge of the Samurai", "S01E05"]
    )

    assert where == [(1, 2), (1, 4), (1, 6)]
    assert found.titled == {0, 1}
    assert found.places[1] == Placement(1, 4, None, How.BY_NAME)


@pytest.mark.parametrize(
    "title",
    [
        "Showdown in Pewter City",
        "The Showdown In Pewter-City!",
        "Showdown in Pewter Citty",  # misspelt
        "Showdown in Pewter City Banned Episode",  # and what a release adds
        "Nibi Gym no Tatakai (Showdown in Pewter City)",
    ],
)
def test_a_title_written_a_little_otherwise_is_the_same(title: str):
    assert told([f"S01E09 - {title}"])[0] == [(1, 5)]


@pytest.mark.parametrize(
    "title",
    [
        "Nibi Gym no Tatakai",  # its Japanese name, which the list doesn't have
        "Old Rivals",  # two episodes' name
        "Episode 5",
        "Part 2",
    ],
)
def test_a_title_that_names_no_one_episode_leaves_the_number(title: str):
    where, found = told([f"S01E09 - {title}"])

    assert (where, found.titled) == ([(1, 9)], frozenset())


def test_the_shows_name_may_be_left_out_of_a_title():
    assert told(["S01E09 - Emergency!"])[0] == [(1, 2)]


@pytest.mark.parametrize("part", ["Part 2", "Pt. 2", "(2)", "Part Two", "Part II", "Part 2 of 2"])
def test_a_two_part_story_goes_by_its_part(part: str):
    assert told([f"S01E09 - The Kidnapped Riolu {part}"])[0] == [(2, 2)]


def test_untitled_files_go_as_the_ones_around_them():
    where, _ = told(
        [
            "S01E01 - Pokemon Emergency",  # one on
            "S01E02",
            "S01E03 - Samurai no Chousen",
            "S01E04 - Showdown in Pewter City",
            "S01E05",  # between one on and two on: which one is missing, nothing says
            "S01E06 - The Path to the Pokemon League",
            "S01E07",  # after the last: as that
        ]
    )

    assert where == [(1, 2), (1, 3), (1, 4), (1, 5), None, (1, 8), (1, 9)]


def test_numbers_past_the_season_go_on_where_titles_say_they_do():
    # The release's second season goes on into TMDB's third.
    where, _ = told(
        [
            "S02E06",
            "S02E07 - Lights, Camera, Quack-tion",
            "S02E08",
            "S02E09 - Go West Young Meowth",
            "S02E10",
        ],
        listed(
            {(3, 1): "Lights, Camera, Quack-tion!", (3, 3): "Go West, Young Meowth!"}, (10, 6, 5)
        ),
    )

    assert where == [(2, 6), (3, 1), (3, 2), (3, 3), (3, 4)]


def test_a_number_past_the_season_waits_when_no_title_says_it_goes_on():
    assert told(["S02E01 - The Kidnapped Riolu Part 1", "S02E07"])[0] == [(2, 1), None]


def test_a_file_with_no_number_goes_by_its_title():
    assert told(["Clefairy and the Moon Stone", "Some Other Story"])[0] == [(1, 6), None]


def test_several_episodes_in_one_file_go_by_the_first_ones_title():
    where, found = told(["S01E02-E03 - Ash Catches a Pokemon + Challenge of the Samurai"])

    assert where == [(1, 3)]
    assert found.places[0] == Placement(1, 3, 4, How.BY_NAME)


def test_a_special_counted_as_an_episode_goes_to_the_specials_and_back():
    assert told(["S01E09 - Holiday Hi-Jynx"])[0] == [(0, 1)]
    assert told(["S00E02 - The School of Hard Knocks"])[0] == [(1, 9)]
    assert told(["S00E02 - Snow Way Out"])[0] == [(0, 2)]


def test_a_story_in_one_file_is_all_of_its_parts():
    where, found = told(["S01E09 - The Kidnapped Riolu"], minutes=46.0)

    assert where == [(2, 1)]
    assert found.places[0] == Placement(2, 1, 2, How.BY_NAME)


def test_a_file_too_short_for_the_whole_story_is_the_part_its_number_says():
    assert told(["S02E02 - The Kidnapped Riolu"], folder="Season 2")[0] == [(2, 2)]
    assert told(["S00E09 - The Kidnapped Riolu"], folder="Specials")[0] == [None]


def test_files_named_for_one_story_are_its_parts_in_order():
    where, _ = told(["S00E07 - The Kidnapped Riolu", "S00E08 - The Kidnapped Riolu"])

    assert where == [(2, 1), (2, 2)]


SPECIALS = listed(
    {
        (0, 1): "Holiday Hi-Jynx",
        (0, 2): "Snow Way Out!",
        (0, 3): "Mewtwo Returns",
        (0, 4): "The Legend of Thunder!",
    },
    specials=4,
)


def test_specials_a_release_counts_its_own_way_say_nothing_by_their_numbers():
    # Two of its numbers are others' on the list: the third's says nothing either.
    names = ["S00E01 - Mewtwo Returns", "S00E02 - The Legend of Thunder", "S00E04 - Extra Scenes"]
    where, found = told(names, SPECIALS, folder="Specials")

    assert where == [(0, 3), (0, 4), None]
    assert found.doubtful == frozenset()


def test_a_special_the_list_calls_otherwise_is_one_to_look_at_again():
    where, found = told(["S00E02 - Extra Scenes", "S00E03"], SPECIALS, folder="Specials")

    assert where == [(0, 2), (0, 3)]  # by their numbers, for all anything says
    assert found.doubtful == {0}


def test_a_file_dated_otherwise_than_its_numbers_episode_waits_unless_its_title_agrees():
    # Two shorts beside the show's episodes, by a list's numbers and the years they're from.
    where, _ = told(
        ["01 - Pikachu's Vacation (1998)", "02 - Pokemon Emergency (1998)", "03 (1998)"],
    )
    assert where == [None, (1, 2), (1, 3)]

    where, _ = told(["01 - The First Partner (1997)"])
    assert where == [(1, 1)]


def test_a_list_without_titles_leaves_the_numbers():
    where, found = told(["S01E05 - Showdown in Pewter City"], listed({}))

    assert (where, found.titled) == ([(1, 5)], frozenset())
