"""Reading what a video's folders say of it: its show, its season with the season's own name, and
a folder of a show's films or specials."""

from pathlib import PureWindowsPath

import pytest

from kura.core.folders import Folders, is_season_folder, list_number, read_folders, season_of_folder
from kura.core.names import ParsedName, parse_name


def parsed(path: str) -> ParsedName:
    return parse_name(PureWindowsPath(path))


def folders_of(folder: str) -> Folders:
    return read_folders(PureWindowsPath("D:/Anime") / folder / "05.mkv")


class TestNamedSeasonFolders:
    """A season's folder with the season's own name after its number: "Season 01 - Indigo
    League"."""

    @pytest.mark.parametrize(
        ("folder", "season", "name"),
        [
            ("Season 01 - Indigo League", 1, "Indigo League"),
            ("Season 1 (Indigo League)", 1, "Indigo League"),
            ("Season 1 Indigo League", 1, "Indigo League"),
            ("Season 1 - Indigo League [480p]", 1, "Indigo League"),
            ("S01 Indigo League", 1, "Indigo League"),
            ("S1 - Indigo League", 1, "Indigo League"),
            ("S2 Orange Islands", 2, "Orange Islands"),
            ("S10 Diamond and Pearl", 10, "Diamond and Pearl"),
            ("Series 1 - Indigo League", 1, "Indigo League"),
            ("Pokemon Season 14 - Black & White", 14, "Black & White"),
            ("Pokemon - Season 14 - Black & White", 14, "Black & White"),
            ("Pokemon S06 Advanced", 6, "Advanced"),
            ("Pokemon Season 01 Indigo League Complete 480p DVDRip", 1, "Indigo League"),
            ("Pokemon Season One", 1, None),
            ("Series Two - Orange Islands", 2, "Orange Islands"),
            ("Season 1 Complete", 1, None),
            ("Season 1 [Dual Audio]", 1, None),
            ("Season 1 Dual Audio", 1, None),
            ("Season 1 + OVA", 1, None),
            ("Season 1 & Movies", 1, None),
            ("Season 00 - Specials", 0, None),
        ],
    )
    def test_its_number_and_its_name(self, folder: str, season: int, name: str | None):
        result = parsed(rf"D:\Anime\Pokemon\{folder}\05.mkv")

        assert (result.folder_title, result.folder_season, result.season_name) == (
            "Pokemon",
            season,
            name,
        )
        assert result.episode == 5

    def test_a_season_folder_that_names_its_show_too_needs_none_above(self):
        result = parsed(r"D:\Anime\Pokemon Season 07 Advanced Challenge\05.mkv")

        assert (result.folder_title, result.folder_season, result.season_name) == (
            "Pokemon",
            7,
            "Advanced Challenge",
        )

    @pytest.mark.parametrize(
        ("folder", "season", "part"),
        [("Season 3 Part 2", 3, 2), ("Attack on Titan Season 3 Part 2", 3, 2), ("S3 Part 2", 3, 2)],
    )
    def test_a_season_folders_part(self, folder: str, season: int, part: int):
        result = parsed(rf"D:\Anime\Attack on Titan\{folder}\05.mkv")

        assert (result.folder_title, result.folder_season, result.part, result.episode) == (
            "Attack on Titan",
            season,
            part,
            5,
        )

    @pytest.mark.parametrize(
        "folder",
        [
            "Season 1 and 2",
            "Season 1 to 5",
            "Season 1-3",
            "Season 1 - Season 3",
            "Season 2 & 3",
            "Season 1 Extras",
        ],
    )
    def test_a_folder_that_holds_more_than_a_season_is_none(self, folder: str):
        assert parsed(rf"D:\Anime\Pokemon\{folder}\05.mkv").folder_season is None

    @pytest.mark.parametrize("folder", ["S4 League", "Series 7 - The Contenders"])
    def test_a_title_that_starts_like_a_season_is_a_title(self, folder: str):
        # With no show's folder above it, it's a show of its own.
        result = parsed(rf"D:\Anime\{folder}\05.mkv")

        assert (result.folder_title, result.folder_season) == (folder, None)

    @pytest.mark.parametrize(
        ("folder", "season"),
        [
            ("Season 01 - Indigo League", 1),
            ("Season 2 (Orange Islands)", 2),
            ("Season 00 - Specials", 0),
            ("S01 Indigo League", None),  # only its place under a show's folder tells
            ("Season 2 Disc 1", None),  # its files may count from 1 again
        ],
    )
    def test_the_season_a_folders_name_alone_gives(self, folder: str, season: int | None):
        assert season_of_folder(folder) == season

    @pytest.mark.parametrize(
        ("folder", "title", "inside"),
        [
            (r"Pokemon\Indigo League (Season 1)", "Indigo League", "Pokemon"),
            (r"Pokemon\Indigo League [S01] [480p]", "Indigo League", "Pokemon"),
            (r"Pokemon\Indigo League - Season 1", "Indigo League", "Pokemon"),
            (r"Pokemon\Pokemon Indigo League (Season 1)", "Pokemon Indigo League", "Pokemon"),
            (r"Pokemon\Pokemon (Season 1)", "Pokemon", None),
            (r"My shows\Pokemon (Season 1)", "Pokemon", "My shows"),
            ("Indigo League (Season 1)", "Indigo League", None),
        ],
    )
    def test_a_name_before_its_number_is_its_shows_or_its_own(
        self, folder: str, title: str, inside: str | None
    ):
        # Which it is, a lookup tells: the folder above may be the show's, or anything.
        found = folders_of(folder)

        assert (found.title, found.season, found.inside) == (title, 1, inside)


class TestAShowsFolder:
    @pytest.mark.parametrize(
        ("folder", "title", "year"),
        [
            ("Pokemon (1997)", "Pokemon", 1997),
            ("Pokemon (1997-2023)", "Pokemon", 1997),  # it began in the first
            ("Pokemon Complete Series (1997-2023) [480p]", "Pokemon", 1997),
            ("Pokemon - The Complete Series", "Pokemon", None),
            ("Pokemon Seasons 1 to 25", "Pokemon", None),
            ("Toradora! & OVA", "Toradora!", None),
            ("Naruto Shippuden with Movies", "Naruto Shippuden", None),
            ("Pokemon S01-S25 + Movies", "Pokemon", None),
            ("Pokemon (1997) S01-S25 + Movies & Specials", "Pokemon", 1997),
            ("Cowboy.Bebop.1080p.BluRay.x264-GRP", "Cowboy Bebop", None),
        ],
    )
    def test_its_name_and_the_year_it_began(self, folder: str, title: str, year: int | None):
        found = folders_of(folder)

        assert (found.title, found.year, found.season) == (title, year, None)

    @pytest.mark.parametrize(
        "folder", ["Pokemon.S01.480p.DVDRip.x264-GRP", "Pokemon.S01E01-E82.480p.DVDRip.x264-GRP"]
    )
    def test_a_releases_folder_of_a_season(self, folder: str):
        found = folders_of(folder)

        assert (found.title, found.season) == ("Pokemon", 1)


class TestFoldersInAShows:
    """Folders in a show's own that are no season's by their names."""

    @pytest.mark.parametrize(
        "folder",
        [
            "DVD",
            "1080p",
            "DVDRip",
            "Dual Audio",
            "Old rips",
            "New encodes",
            "Watched",
            "All Episodes",
            "The Complete Series",
            "001-050",
        ],
    )
    def test_one_that_says_only_how_files_are_kept_is_passed_over(self, folder: str):
        assert folders_of(rf"Pokemon (1997)\{folder}") == Folders("Pokemon", 1997)

    @pytest.mark.parametrize("folder", ["Kanto", "New Adventures", "Extras", "Other"])
    def test_one_that_may_hold_something_else_isnt(self, folder: str):
        found = folders_of(rf"Pokemon\{folder}")

        assert (found.title != "Pokemon", found.inside) == (True, "Pokemon")


class TestSeasonsYears:
    """A year in a season's folder: the show's, or that season's own."""

    @pytest.mark.parametrize(
        ("folder", "season", "year"),
        [
            ("Pokemon Season 01 (1997)", 1, 1997),
            ("Pokemon (1997) Season 02", 2, 1997),
            (r"Pokemon (1997)\Season 02 (1999)", 2, 1997),
            ("Pokemon Season 02 (1999)", 2, None),
            (r"Pokemon\Pokemon Season 2 (1999)", 2, None),
            ("Pokemon.S02.1999.DVDRip.x264-GRP", 2, None),
            ("Pokemon (Season 2) (1999)", 2, None),
        ],
    )
    def test_a_year_after_a_later_season_is_that_seasons(
        self, folder: str, season: int, year: int | None
    ):
        found = folders_of(folder)

        assert (found.title, found.season, found.year) == ("Pokemon", season, year)


class TestDiscs:
    @pytest.mark.parametrize(
        "folder",
        [
            r"Pokemon\Season 2 Disc 1",
            r"Pokemon\Season 2 (Disc 1)",
            r"Pokemon\Season 2 [DVD 3]",
            r"Pokemon\Season 2 - BD1",
            r"Pokemon\Season 2 Volume 1",
            r"Pokemon\Season 2 Box Set 1",
            r"Pokemon\S2 D1",
            r"Pokemon\S2D1",
            r"Pokemon\Pokemon Season 2 (1999) Disc 1",
            "Pokemon Season 2 Disc 1",
            "Pokemon.S02.D01.DVDRip",
        ],
    )
    def test_a_seasons_disc_is_a_part_of_the_show_that_may_count_from_1_again(self, folder: str):
        found = folders_of(folder)

        # "03" is on each of them: which of the season's episodes it is, nothing says.
        assert (found.title, found.season) == ("Pokemon", None)
        assert found.season_name == folder.rsplit("\\")[-1]

    @pytest.mark.parametrize(
        "folder", ["Season 2 DVD 480p", "Season 2 BD 1080p", "Season 2 [BD]", "Season 2 DVDRip"]
    )
    def test_how_a_season_was_ripped_is_no_disc(self, folder: str):
        found = folders_of(rf"Pokemon\{folder}")

        assert (found.title, found.season, found.season_name) == ("Pokemon", 2, None)


class TestNumberedFolders:
    """Folders in a list: "Pokemon\\02 - Orange Islands"."""

    def test_under_a_shows_folder_its_a_part_of_the_show_with_a_name_of_its_own(self):
        found = folders_of(r"Pokemon (1997)\02 - Orange Islands")

        assert (found.title, found.year, found.season, found.season_name) == (
            "Pokemon",
            1997,
            None,  # the list's number isn't a season's
            "Orange Islands",
        )
        assert list_number("02 - Orange Islands") == 2

    @pytest.mark.parametrize(
        ("folder", "number"),
        [("2", "2"), ("02", "02"), ("2 [480p]", "2"), ("2 (1999)", "2"), ("25", "25")],
    )
    def test_a_number_alone_under_a_shows_folder_names_a_part_of_it(self, folder: str, number: str):
        # Its second season, or its second disc: the show's list tells (seasons.py).
        found = folders_of(rf"Pokemon (1997)\{folder}")

        assert (found.title, found.year, found.season, found.season_name) == (
            "Pokemon",
            1997,
            None,
            number,
        )

    @pytest.mark.parametrize("folder", [r"Movies\Pokemon\2", r"Pokemon\1999", "2", r"Pokemon\2.5"])
    def test_a_number_that_may_be_something_else_doesnt(self, folder: str):
        assert folders_of(folder).season_name is None

    @pytest.mark.parametrize("folder", ["Orange Islands", "Pokemon Orange Islands"])
    def test_a_folder_in_a_shows_says_whose_it_is_in(self, folder: str):
        found = folders_of(rf"Pokemon\{folder}")

        assert (found.title, found.inside, found.season_name) == (folder, "Pokemon", None)
        assert parsed(rf"D:\Anime\Pokemon\{folder}\05.mkv").inside == "Pokemon"

    @pytest.mark.parametrize(
        ("folder", "title", "year"),
        [
            (r"Dragon Ball\02 - Dragon Ball Z", "Dragon Ball Z", None),
            (r"Pokemon\01 - Mewtwo Strikes Back (1998)", "Mewtwo Strikes Back", 1998),
            ("01 - Naruto", "Naruto", None),
            ("1. Naruto", "Naruto", None),
            ("86 - Eighty Six", "86 - Eighty Six", None),
        ],
    )
    def test_a_title_of_its_own_loses_the_lists_number(
        self, folder: str, title: str, year: int | None
    ):
        found = folders_of(folder)

        assert (found.title, found.year, found.season_name) == (title, year, None)


class TestFoldersInAFolderOfFilms:
    @pytest.mark.parametrize(
        ("folder", "title", "year"),
        [
            (r"Movies\Akira (1988)", "Akira", 1988),
            (r"Movies\Pokemon", "Pokemon", None),
            (r"Movies\Pokemon\Pokemon 3 (2000)", "Pokemon 3", 2000),
            (r"Movies\Pokemon Collection", "Pokemon", None),
            (r"Movies\Studio Ghibli\Castle in the Sky", "Castle in the Sky", None),
            (r"Pokemon\Movies\Pokemon 3 (2000)", "Pokemon 3", 2000),
        ],
    )
    def test_its_known_to_be_among_films(self, folder: str, title: str, year: int | None):
        found = folders_of(folder)

        assert (found.title, found.year, found.in_films) == (title, year, True)

    @pytest.mark.parametrize(
        "folder", ["Pokemon", r"Movies\TV Shows\Pokemon", r"Pokemon\Season 1", "Akira (1988)"]
    )
    def test_no_other_is(self, folder: str):
        assert not folders_of(folder).in_films

    def test_one_that_says_only_how_films_are_kept_holds_a_librarys(self):
        found = folders_of(r"Movies\1080p")

        assert (found.title, found.holds, found.films_of) == (None, "films", None)


class TestFoldersOfFilmsAndSpecials:
    @pytest.mark.parametrize(
        ("folder", "title", "films_of"),
        [
            ("Movies", None, None),
            (r"Pokemon (1997)\Movies", None, "Pokemon"),
            (r"Pokemon (1997)\Pokemon Movies (1998-2020)", "Pokemon", "Pokemon"),
            ("Pokemon Movies 1-23", "Pokemon", "Pokemon"),
            ("Pokemon Movie Collection", "Pokemon", "Pokemon"),
        ],
    )
    def test_films_and_whose_they_may_be(
        self, folder: str, title: str | None, films_of: str | None
    ):
        found = folders_of(folder)

        assert (found.holds, found.title, found.films_of) == ("films", title, films_of)
        assert found.year is None  # a show's year isn't its films'

    @pytest.mark.parametrize(
        "folder",
        [
            r"Pokemon\Pokemon Specials",
            r"Pokemon\OVA",
            r"Pokemon\OVAs & Specials",
            r"Pokemon\Season 1 Specials",
        ],
    )
    def test_specials_are_their_shows(self, folder: str):
        found = folders_of(folder)

        assert (found.holds, found.title, found.season) == ("specials", "Pokemon", None)

    def test_films_and_specials_together_are_neither(self):
        found = folders_of(r"Pokemon\Movies & Specials")

        assert (found.holds, found.title) == (None, "Pokemon")


@pytest.mark.parametrize(
    ("folder", "season"),
    [
        (r"Pokemon\Season 02", True),
        (r"Pokemon\Specials", True),
        (r"Pokemon\Season 01 - Indigo League", True),
        (r"Pokemon\S01 Indigo League", True),
        (r"Pokemon\Season 2 Disc 1", True),
        (r"Kids\86", False),
        ("S4 League", False),
        ("Pokemon Season 02", False),  # it names its show: the show's folder isn't above it
        ("Pokemon", False),
    ],
)
def test_a_seasons_folder_is_inside_its_shows(folder: str, season: bool):
    assert is_season_folder(PureWindowsPath("D:/Anime") / folder) is season


@pytest.mark.parametrize(
    ("folder", "season", "name"),
    [
        ("First Season", 1, None),
        ("The Second Season", 2, None),
        ("Third Season - High Water", 3, "High Water"),
        ("Quiet Hours Second Season", 2, None),
        ("Quiet Hours (Third Season)", 3, None),
        ("Second Series", 2, None),
        ("Staffel 2", 2, None),
        ("2. Staffel", 2, None),
        ("Saison 01 - High Water", 1, "High Water"),
        ("1ère saison", 1, None),
        ("Temporada 3", 3, None),
        ("2ª Temporada", 2, None),
        ("Stagione 4", 4, None),
        ("Seizoen 2", 2, None),
        ("Säsong 2", 2, None),
    ],
)
def test_a_season_in_words_or_another_language_is_that_season(
    folder: str, season: int, name: str | None
):
    found = folders_of(rf"Quiet Hours\{folder}")

    assert (found.title, found.season, found.season_name) == ("Quiet Hours", season, name)
    assert is_season_folder(PureWindowsPath("D:/Videos/Quiet Hours") / folder) is (
        "Quiet Hours" not in folder
    )


class TestDiscsFolders:
    """A folder for each disc of what the folder above it holds."""

    @pytest.mark.parametrize("disc", ["Disc 2", "Disk 2", "disc_2", "DVD2", "DVD 2"])
    def test_a_seasons_disc_is_of_no_number_as_its_files_may_count_from_1_again(self, disc: str):
        found = folders_of(rf"Quiet Hours (2015)\Season 1\{disc}")

        assert (found.title, found.year) == ("Quiet Hours", 2015)
        assert (found.season, found.season_name) == (None, f"Season 1 {disc}")

    def test_a_shows_disc_is_named_apart_from_its_others(self):
        found = folders_of(r"Quiet Hours (2015)\Disc 2")

        assert (found.title, found.year, found.season_name) == ("Quiet Hours", 2015, "Disc 2")

    def test_a_disc_of_specials_gives_no_numbers_of_the_shows(self):
        found = folders_of(r"Quiet Hours\Specials\Disc 1")

        assert (found.title, found.season, found.holds) == ("Quiet Hours", None, "specials")

    @pytest.mark.parametrize(
        "folder", [r"Movies\Starfall (2008)\Disc 2", r"Starfall (2008)\CD2", r"Starfall.2008\CD2"]
    )
    def test_a_films_disc_is_its_films(self, folder: str):
        found = folders_of(folder)

        assert (found.title, found.year, found.season_name) == ("Starfall", 2008, None)
        assert found.disc == 2
