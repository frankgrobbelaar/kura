"""Reading file names. Most examples come straight from the design boards."""

import subprocess
import sys
from pathlib import PureWindowsPath
from typing import Any

import pytest

from kura.core.names import (
    Kind,
    ParsedName,
    counted_as,
    film_part,
    parse_name,
    pieces_of_one,
)
from kura.core.words import normalize


def parsed(path: str) -> ParsedName:
    return parse_name(PureWindowsPath(path))


class TestPieces:
    """An episode, a special or a film in several files, and one of several of a name."""

    @pytest.mark.parametrize(
        ("name", "piece"),
        [
            ("Pokemon - The Legend of Thunder - Part 2", 2),
            ("Pokemon - The Legend of Thunder CD1", 1),
            ("Pokemon - S00E05b - Mewtwo Returns", 2),
            ("Pokemon - The Legend of Thunder (2 of 3)", 2),
            ("Pokemon - The Legend of Thunder (2)", None),  # a copy, as often
            ("Pokemon - Special 02", None),
        ],
    )
    def test_a_name_says_which_piece_it_is(self, name: str, piece: int | None):
        assert parsed(rf"D:\Anime\Pokemon\Specials\{name}.mkv").piece == piece

    def test_a_specials_last_number_may_be_its_own_or_the_shows(self):
        special = parsed(r"D:\Anime\Pokemon\Specials\Mega Evolution Special 2.mkv")

        assert (special.kind, special.episode) == (Kind.SPECIAL, 2)
        assert special.episode_title == "Mega Evolution Special 2"
        piece = parsed(r"D:\Anime\Pokemon\Specials\The Legend of Thunder 2 of 3.mkv")
        assert (piece.episode, piece.piece) == (None, 2)
        show = parsed(r"D:\Anime\Pokemon\Specials\Pokemon Special 2.mkv")
        assert (show.episode, show.episode_title) == (2, None)

    @pytest.mark.parametrize(
        ("one", "other", "together"),
        [
            ("Akira (1988) CD1", "Akira (1988) CD2", True),
            ("Akira (1988) CD1", "Akira (1988) CD1", False),
            ("Akira (1988) CD1", "Paprika (2006) CD2", False),
            ("Akira (1988)", "Akira (1988) CD2", False),
            ("Pokemon - S00E05a", "Pokemon - S00E05b", True),
            ("Pokemon - S00E05a", "Pokemon - S00E06b", False),
        ],
    )
    def test_which_files_are_pieces_of_one(self, one: str, other: str, together: bool):
        first, second = (parsed(rf"D:\Anime\Downloads\{name}.mkv") for name in (one, other))

        assert pieces_of_one(first, second) is together

    @pytest.mark.parametrize(
        ("name", "counted"),
        [
            ("Pokemon - Mega Evolution Special 2", "mega evolution special"),
            ("Pokemon - The Legend of Thunder - Part 2", "the legend of thunder"),
            ("Pokemon - The Legend of Thunder", "the legend of thunder"),
            ("Pokemon - S00E05", ""),  # the release's count, of whatever it is
        ],
    )
    def test_what_several_specials_of_a_release_count(self, name: str, counted: str):
        assert counted_as(parsed(rf"D:\Anime\Pokemon\Specials\{name}.mkv")) == counted


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (
            r"D:\Anime\Downloads\[Group] DBZ - 001 [480p].mkv",
            {"title": "DBZ", "episode": 1, "group": "Group", "height": 480, "folder_title": None},
        ),
        (
            r"D:\Anime\Downloads\[Hi10] Cowboy_Bebop_-_01_(BD_720p).mkv",
            {"title": "Cowboy Bebop", "episode": 1, "height": 720, "group": None},
        ),
        (r"D:\Anime\Downloads\Death Note 01.avi", {"title": "Death Note", "episode": 1}),
        (
            r"D:\Anime\Downloads\[DB] Death_Note_07 (720p).mkv",
            {"title": "Death Note", "episode": 7, "group": "DB", "height": 720},
        ),
        (r"D:\Anime\Downloads\trigun_03.mp4", {"title": "trigun", "episode": 3}),
        (
            r"D:\Anime\[SubsPlease] Frieren - 01 (1080p) [ABCD1234].mkv",
            {"title": "Frieren", "episode": 1, "group": "SubsPlease", "height": 1080},
        ),
        (
            r"D:\Anime\[Erai-raws] Dragon Ball Daima - 20 [1080p][Multiple Subtitle].mkv",
            {"title": "Dragon Ball Daima", "episode": 20, "group": "Erai-raws"},
        ),
        (
            r"D:\Anime\[Coalgirls]_Neon_Genesis_Evangelion_01_(640x480_DVD_h264)_[ABCD1234].mkv",
            {"title": "Neon Genesis Evangelion", "episode": 1, "height": 480},
        ),
        (
            r"D:\Anime\Fullmetal Alchemist Brotherhood - 01v2.mkv",
            {"title": "Fullmetal Alchemist Brotherhood", "episode": 1, "version": 2},
        ),
        (
            r"D:\Anime\Yu Yu Hakusho\Yu Yu Hakusho 112.avi",
            {"title": "Yu Yu Hakusho", "episode": 112},
        ),
        (
            r"D:\Anime\[Group] Dragon Ball GT - 64 (DVD 576p).mkv",
            {"title": "Dragon Ball GT", "episode": 64, "height": 576},
        ),
    ],
)
def test_fansub_names_with_absolute_episode_numbers(path: str, expected: dict[str, Any]):
    result = parsed(path)

    assert result.kind == Kind.EPISODE
    assert {key: getattr(result, key) for key in expected} == expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (
            r"D:\Anime\TV\Dragon Ball Z (1989)\Season 01\Dragon Ball Z (1989) - S01E05.mkv",
            {"title": "Dragon Ball Z", "year": 1989, "season": 1, "episode": 5, "folder_season": 1},
        ),
        (
            r"D:\Anime\Sailor Moon\Season 01\Sailor Moon - S01E01 - A Moon Star is Born.mkv",
            {"season": 1, "episode": 1, "episode_title": "A Moon Star is Born"},
        ),
        (
            r"D:\Anime\[HorribleSubs] One Punch Man S2 - 01 [720p].mkv",
            {"title": "One Punch Man", "season": 2, "episode": 1},
        ),
        (
            r"D:\Anime\Dragon.Ball.Super.S01E131.1080p.BluRay.x264-GROUP.mkv",
            {"title": "Dragon Ball Super", "season": 1, "episode": 131, "episode_title": None},
        ),
    ],
)
def test_season_and_episode_names(path: str, expected: dict[str, Any]):
    result = parsed(path)

    assert result.kind == Kind.EPISODE
    assert {key: getattr(result, key) for key in expected} == expected


def test_a_hunter_x_hunter_year_is_a_year_not_a_season():
    result = parsed(r"D:\Anime\[Kametsu] Hunter x Hunter (2011) - 148 [BD 1080p Hi10 FLAC].mkv")

    assert (result.title, result.year, result.season, result.episode) == (
        "Hunter x Hunter",
        2011,
        None,
        148,
    )


def test_episode_titles_are_kept():
    result = parsed(r"D:\Anime\Dragon Ball\Dragon Ball - 001 - Secret of the Dragon Balls.mkv")

    assert (result.title, result.episode, result.episode_title) == (
        "Dragon Ball",
        1,
        "Secret of the Dragon Balls",
    )


def test_a_title_with_final_in_its_episode_title_keeps_both():
    result = parsed(r"D:\Anime\Dragon Ball Z Kai - 98 - The Final Battle.mkv")

    assert (result.title, result.episode, result.episode_title) == (
        "Dragon Ball Z Kai",
        98,
        "The Final Battle",
    )


def test_two_episodes_in_one_file():
    result = parsed(r"D:\Anime\Naruto Shippuden - 01-02 [720p].mkv")

    assert (result.episode, result.episode_end) == (1, 2)


def test_a_part_number_is_kept_though_anitopy_drops_it():
    # Season 3 Part 2 numbers its episodes from 1 again, so "Part 2" decides where they go.
    result = parsed(r"D:\Anime\[SubsPlease] Shingeki no Kyojin S3 Part 2 - 03 (1080p).mkv")

    assert (result.title, result.season, result.part, result.episode) == (
        "Shingeki no Kyojin",
        3,
        2,
        3,
    )
    assert parsed(r"D:\Anime\Shingeki no Kyojin S3 - 03.mkv").part is None
    assert parsed(r"D:\Anime\Cowboy Bebop\Cowboy Bebop - Session 05 - Part of It.mkv").part is None


def test_an_episode_titled_part_2_after_its_code_is_no_part():
    # The code says where it goes; "Part 2" after it is the episode's own title, so it and a copy
    # named "S01E05" alone are the same episode.
    result = parsed(r"D:\Anime\Dragon Ball Z\Dragon Ball Z - S01E05 - Part 2.mkv")

    assert (result.season, result.part, result.episode, result.episode_title) == (
        1,
        None,
        5,
        "Part 2",
    )


def test_words_like_session_are_not_part_of_the_title():
    result = parsed(
        r"D:\Anime\Cowboy Bebop\Cowboy Bebop - Session 05 - Ballad of Fallen Angels.mkv"
    )

    assert (result.title, result.episode, result.episode_title) == (
        "Cowboy Bebop",
        5,
        "Ballad of Fallen Angels",
    )


class TestFolders:
    def test_a_bare_episode_number_takes_show_year_and_season_from_its_folders(self):
        result = parsed(r"D:\Anime\TV\Dragon Ball Z (1989)\Season 03\05.mkv")

        assert result.title is None
        assert (result.folder_title, result.year, result.folder_season, result.episode) == (
            "Dragon Ball Z",
            1989,
            3,
            5,
        )
        assert result.best_title == "Dragon Ball Z"

    def test_absolute_numbers_keep_the_season_folder_apart(self):
        result = parsed(
            r"D:\Anime\Shonen\Naruto Shippuden\Season 07\Naruto Shippuden - 143 [720p].mkv"
        )

        assert (result.title, result.season, result.folder_season, result.episode) == (
            "Naruto Shippuden",
            None,
            7,
            143,
        )
        assert result.folder_title == "Naruto Shippuden"

    def test_a_specials_folder_is_season_zero(self):
        result = parsed(
            r"D:\Anime\TV\Dragon Ball Z (1989)\Specials\Dragon Ball Z (1989) - S00E01.mkv"
        )

        assert (result.season, result.folder_season, result.kind) == (0, 0, Kind.SPECIAL)

    @pytest.mark.parametrize("folder", ["Downloads", "Anime", "TV", "Extras", "New folder"])
    def test_general_folders_are_not_titles(self, folder: str):
        assert parsed(rf"D:\{folder}\01.mkv").folder_title is None

    def test_a_file_at_the_top_of_a_drive_has_no_folder_title(self):
        assert parsed(r"D:\Trigun 01.mkv").folder_title is None


class TestKinds:
    def test_a_name_without_an_episode_number_is_a_movie(self):
        result = parsed(r"D:\Anime\Movies\Broly the Legendary Super Saiyan.avi")

        assert (result.kind, result.title, result.episode) == (
            Kind.MOVIE,
            "Broly the Legendary Super Saiyan",
            None,
        )

    def test_movie_in_the_name_marks_a_movie(self):
        result = parsed(r"D:\Anime\Downloads\Cowboy Bebop Movie.mkv")

        assert (result.kind, result.title) == (Kind.MOVIE, "Cowboy Bebop")

    def test_the_movie_goes_as_a_whole(self):
        result = parsed(r"D:\Anime\Movies\Cowboy Bebop - The Movie (2001).mkv")

        assert (result.kind, result.title, result.year) == (Kind.MOVIE, "Cowboy Bebop", 2001)

    def test_a_year_and_no_episode_is_a_movie(self):
        result = parsed(r"D:\Anime\[Group] Dragon Ball Super - Broly (2018) [1080p].mkv")

        assert (result.kind, result.title, result.year) == (
            Kind.MOVIE,
            "Dragon Ball Super - Broly",
            2018,
        )

    def test_a_movie_title_with_brackets_survives(self):
        result = parsed(r"D:\Anime\Evangelion 1.11 You Are (Not) Alone (2007).mkv")

        assert (result.kind, result.title, result.year) == (
            Kind.MOVIE,
            "Evangelion 1.11 You Are (Not) Alone",
            2007,
        )

    def test_an_ova_is_a_special(self):
        result = parsed(r"D:\Anime\Hellsing Ultimate OVA 01.mkv")

        assert (result.kind, result.title, result.episode) == (
            Kind.SPECIAL,
            "Hellsing Ultimate",
            1,
        )

    def test_a_creditless_ending_is_an_extra(self):
        result = parsed(r"D:\Anime\[Group] Hunter x Hunter - NCED01 [1080p].mkv")

        assert (result.kind, result.title) == (Kind.EXTRA, "Hunter x Hunter")

    def test_a_creditless_opening_alone_has_no_title(self):
        result = parsed(r"D:\Anime\Shonen\Extras\NCOP01.mkv")

        assert (result.kind, result.title, result.folder_title) == (Kind.EXTRA, None, None)

    def test_dvd_files_are_recognised(self):
        result = parsed(r"D:\Anime\Old DVDs\VTS_02_1.VOB")

        assert (result.kind, result.title, result.episode) == (Kind.DVD, None, None)


class TestNumberedFilmsAndSpecials:
    """A whole series' release numbers its films and specials: "Dragon Ball Z - Movie 03 - The
    Tree of Might". The number counts the release's films, so a film goes by its own name."""

    FOLDER = r"D:\Anime\DRAGON BALL Z (1989-2019) - The COMPLETE Series\2a. Movies (1989-2018)"

    @pytest.mark.parametrize(
        ("name", "title", "year"),
        [
            (
                "Dragon Ball Z - Movie 03 - The Tree of Might (1990 BluRay - 1080p TRI AUDIO).mkv",
                "Dragon Ball Z: The Tree of Might",
                1990,
            ),
            (
                "Dragon Ball Z - Movie 08 - Broly, The Legendary Super Saiyan (1993 BluRay - 1080p"
                " TRI AUDIO).mkv",
                "Dragon Ball Z: Broly, The Legendary Super Saiyan",
                1993,
            ),
            (
                "Dragon Ball Z - Movie 14b - Battle of Gods, UNCut (2013 BluRay - 1080p DUAL"
                " AUDIO).mkv",
                "Dragon Ball Z: Battle of Gods",
                2013,
            ),
            (
                "Dragon Ball Z - Movie 15a (Theatrical Cut) - Resurrection 'F' aka Frieza (2015"
                " BluRay - 1080p DUAL AUDIO).mkv",
                "Dragon Ball Z: Resurrection 'F'",
                2015,
            ),
            (
                "Dragon Ball Z - Movie 15b (Future Trunks Special Edition) - Resurrection 'F' (2016"
                " WebRip - 1080p JAP Audio).mp4",
                "Dragon Ball Z: Resurrection 'F'",
                2016,
            ),
            (
                "Dragon Ball Z - Movie 16 - DB Super BROLY, MangaUK Version (2018 BluRay - 1080p"
                " DUAL Audio).mkv",
                "Dragon Ball Z: DB Super BROLY, MangaUK Version",
                2018,
            ),
        ],
    )
    def test_a_numbered_film_goes_by_its_own_name(self, name: str, title: str, year: int):
        result = parsed(rf"{self.FOLDER}\{name}")

        assert (result.kind, result.title, result.series, result.year) == (
            Kind.MOVIE,
            title,
            "Dragon Ball Z",
            year,
        )
        assert (result.episode, result.episode_title) == (None, None)

    def test_a_film_with_no_number_has_no_series_of_its_own(self):
        result = parsed(r"D:\Anime\Movies\Cowboy Bebop - The Movie (2001).mkv")

        assert (result.title, result.series) == ("Cowboy Bebop", None)

    def test_a_numbered_special_keeps_its_series_and_its_own_name(self):
        result = parsed(
            r"D:\Anime\DRAGON BALL Z\3. TV Specials (1990-2013)\Dragon Ball Z - Special 06 - The"
            r" History of Trunks (1995 BluRay - 1080p TRI Audio).mkv"
        )

        assert (result.kind, result.title, result.episode_title, result.dated) == (
            Kind.SPECIAL,
            "Dragon Ball Z",
            "The History of Trunks",
            1995,
        )

    def test_a_public_service_announcement_is_a_special(self):
        result = parsed(
            r"D:\Anime\DRAGON BALL Z\5. PSAs (1988)\Dragon Ball - PSA 01 - Goku's Fire Brigade"
            r" (1988 - 480p JAP Audio).mp4"
        )

        assert (result.kind, result.title, result.episode, result.episode_title) == (
            Kind.SPECIAL,
            "Dragon Ball",
            1,
            "Goku's Fire Brigade",
        )

    def test_a_year_in_brackets_with_other_words_is_the_year(self):
        result = parsed(r"D:\Anime\Akira (1988 BluRay - 1080p).mkv")

        assert (result.title, result.year) == ("Akira", 1988)

    def test_a_span_of_years_is_no_year(self):
        assert parsed(r"D:\Anime\Akira (1988-2019 BluRay).mkv").year is None


class TestNamesThatNeedAMatch:
    def test_a_group_and_an_episode_but_no_title(self):
        result = parsed(r"D:\Anime\Downloads\[subs] ep03 final.mkv")

        assert (result.title, result.episode, result.group, result.best_title) == (
            None,
            3,
            "subs",
            None,
        )

    def test_a_movie_named_movie(self):
        result = parsed(r"D:\Anime\Misc\movie_final_v2.mp4")

        assert (result.kind, result.title, result.version) == (Kind.MOVIE, None, 2)

    @pytest.mark.parametrize("name", ["Ep.mkv", "Episode.mkv", "Vol.mkv"])
    def test_a_name_anitopy_trips_over_still_has_its_folders(self, name: str):
        result = parsed(rf"D:\Anime\Cowboy Bebop\{name}")

        assert (result.folder_title, result.episode) == ("Cowboy Bebop", None)


class TestCopies:
    @pytest.mark.parametrize(
        "name",
        [
            "Naruto 042 (copy).mkv",
            "Naruto 042 - Copy.mkv",
            "Naruto 042 - Copy (2).mkv",
            "Naruto 042 (2).mkv",
        ],
    )
    def test_copies_are_marked_and_still_read(self, name: str):
        result = parsed(rf"D:\Anime\Naruto\{name}")

        assert (result.title, result.episode, result.is_copy, result.group) == (
            "Naruto",
            42,
            True,
            None,
        )

    def test_kuras_own_keep_both_names_are_copies(self):
        result = parsed(
            r"D:\TV\Dragon Ball Z (1989)\Season 01\Dragon Ball Z (1989) - S01E05 (2).mkv"
        )

        assert (result.is_copy, result.season, result.episode) == (True, 1, 5)

    def test_an_ordinary_name_is_not_a_copy(self):
        assert parsed(r"D:\Anime\Death Note 01.avi").is_copy is False


def test_parsing_from_many_threads_at_once_gives_the_same_answers():
    from concurrent.futures import ThreadPoolExecutor

    paths = [
        r"D:\Anime\[Group] DBZ - 001 [480p].mkv",
        r"D:\Anime\[Kametsu] Hunter x Hunter (2011) - 148 [BD 1080p Hi10 FLAC].mkv",
    ] * 200
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(parsed, paths))

    assert {(r.title, r.episode) for r in results} == {("DBZ", 1), ("Hunter x Hunter", 148)}


@pytest.mark.parametrize(
    ("name", "own"),
    [
        ("Pokemon Special 05 - Mega Evolution Special II", "Mega Evolution Special II"),
        ("Pokemon - Special 05 - A Special Night", "A Special Night"),
        ("Pokemon SP 05 - Mewtwo Returns", "Mewtwo Returns"),
        ("Pokemon - SP 05", None),
        ("Pokemon OVA 05", None),
    ],
)
def test_a_specials_word_before_its_number_says_what_it_is(name: str, own: str | None):
    result = parsed(rf"D:\Anime\Pokemon\{name}.mkv")

    assert (result.kind, result.title, result.episode) == (Kind.SPECIAL, "Pokemon", 5)
    assert result.episode_title == own


def test_a_name_with_only_a_mark_after_its_episode_is_read_without_hanging():
    # anitopy's own search for an episode's title went round forever on these, holding the
    # lock every other name waits on. Read in a child, so a hang fails here and never holds up
    # the rest of the run.
    paths = [
        r"D:\Anime\Dragon Ball Z\Dragon Ball Z - 01 - .x.mkv",
        r"D:\Anime\Dragon Ball Z\Dragon Ball Z - S01E01 - .x.mkv",
        r"D:\Anime\Dragon Ball Z\Dragon Ball Z - 01 - .2.mkv",
        r"D:\Anime\Dragon Ball Z\Dragon Ball Z 01 - .x.x.mkv",
    ]
    code = (
        "import sys\n"
        "from pathlib import PureWindowsPath\n"
        "from kura.core.names import parse_name\n"
        "for path in sys.argv[1:]:\n"
        "    found = parse_name(PureWindowsPath(path))\n"
        "    print(found.title, found.episode)\n"
    )

    done = subprocess.run(
        [sys.executable, "-c", code, *paths],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )

    assert done.stdout.splitlines() == ["Dragon Ball Z 1"] * len(paths)


@pytest.mark.parametrize(
    ("name", "part"),
    [
        ("Akira (1988) CD1", 1),
        ("Akira.1988.cd2", 2),
        ("Akira (1988) - pt1", 1),
        ("Akira (1988) - Part 2", 2),
        ("Akira (1988) - disc 2", 2),
        ("Akira (1988) CD1 (copy)", 1),
        ("Akira (1988) (Part 2)", 2),
        ("Akira (1988) - Part 2 of 2", 2),
        ("Akira (1988) (1 of 2)", 1),
        ("akira.2of2", 2),
        ("Akira (1988)", None),
        ("Mobile Suit Gundam 0083", None),
    ],
)
def test_a_films_part_is_read_from_the_end_of_its_name(name: str, part: int | None):
    assert film_part(PureWindowsPath("D:/Anime/Movies") / f"{name}.mkv") == part


@pytest.mark.parametrize(
    ("folder", "part"),
    [
        (r"Akira (1988)\CD1", 1),
        (r"Movies\Akira (1988)\Disc 2", 2),
        ("Akira (1988) CD2", 2),
        ("Akira (1988) [DVD9]", None),
        ("Akira.1988.DVD5", None),
    ],
)
def test_or_from_the_disc_its_folder_is_of(folder: str, part: int | None):
    assert film_part(PureWindowsPath(rf"D:\Anime\{folder}\Akira.avi")) == part


@pytest.mark.parametrize("name", ["Akira (1988).cd2.avi", "Akira (1988) - disc 2.mkv"])
def test_a_films_part_isnt_part_of_its_title(name: str):
    result = parsed(rf"D:\Anime\Movies\{name}")

    assert (result.kind, result.title, result.year, result.episode) == (
        Kind.MOVIE,
        "Akira",
        1988,
        None,
    )


PACK = (
    r"F:\Anime\[Anime Time] Boku No Hero Academia (My Hero Academia) (S01-S07+Movies+OVAs) [BD]"
    r" [Dual Audio][1080p][HEVC 10bit x265][AAC][Eng Sub]"
)


class TestReleasePacks:
    """A whole show in one release: its seasons in folders named after it, its films and OVAs
    numbered and named after the show, its creditless openings beside them (the owner's own pack,
    2026-10-18, which all waited for a match)."""

    def test_a_season_folder_named_after_its_show_gives_the_season_and_the_show(self):
        season = r"[Anime Time] My Hero Academia Season 02"
        result = parsed(rf"{PACK}\{season}\[Anime Time] My Hero Academia - 14.mkv")

        assert (result.title, result.folder_title, result.folder_season, result.episode) == (
            "My Hero Academia",
            "My Hero Academia",
            2,
            14,
        )

    @pytest.mark.parametrize(
        ("folder", "season"),
        [
            ("Shingeki no Kyojin Season 3", 3),
            ("Boku no Hero Academia 2nd Season", 2),
            ("Kimetsu no Yaiba S2", 2),
            ("Kimetsu no Yaiba - Season 02 [BD 1080p]", 2),
        ],
    )
    def test_season_folders_name_their_show_in_many_ways(self, folder: str, season: int):
        result = parsed(rf"D:\Anime\{folder}\01.mkv")

        assert (result.folder_season, result.episode) == (season, 1)
        assert result.folder_title is not None
        assert "season" not in result.folder_title.casefold()

    def test_a_release_packs_folder_is_read_for_the_shows_names(self):
        result = parsed(rf"{PACK}\01.mkv")

        assert result.folder_title == "Boku No Hero Academia (My Hero Academia)"

    @pytest.mark.parametrize(
        ("folder", "title"),
        [
            ("Fate stay night [Unlimited Blade Works]", "Fate stay night [Unlimited Blade Works]"),
            ("[Oshi no Ko]", "Oshi no Ko"),
            ("Cowboy Bebop (Complete Series) [BD 1080p] [Dual Audio]", "Cowboy Bebop"),
            ("[Group]_Cowboy_Bebop_[1080p]", "Cowboy Bebop"),
        ],
    )
    def test_a_folders_brackets_go_only_when_they_hold_a_releases_words(
        self, folder: str, title: str
    ):
        assert parsed(rf"D:\Anime\{folder}\01.mkv").folder_title == title

    def test_a_folders_own_marks_stay(self):
        # Kura's own name for a title AniList writes "Re:ZERO -Starting Life in Another World-".
        show = "Re ZERO -Starting Life in Another World- (2016)"
        result = parsed(rf"D:\Anime\TV\{show}\Season 02\{show} - S02E01.mkv")

        assert (result.folder_title, result.year) == (
            "Re ZERO -Starting Life in Another World-",
            2016,
        )

    @pytest.mark.parametrize(
        "folder",
        [
            "Attack on Titan (Season 2)",
            "Attack on Titan [S2]",
            "Attack on Titan (2nd Season)",
            r"Attack on Titan\(Season 2)",
            r"Attack on Titan\Season 2 [1080p]",
        ],
    )
    def test_a_season_in_a_folders_brackets_is_its_season(self, folder: str):
        result = parsed(rf"D:\Anime\{folder}\01.mkv")

        assert (result.folder_title, result.folder_season) == ("Attack on Titan", 2)

    def test_a_folder_of_a_shows_seasons_gives_no_season(self):
        result = parsed(r"D:\Anime\Attack on Titan S01-S04\Attack on Titan - 05.mkv")

        assert (result.folder_title, result.folder_season) == ("Attack on Titan", None)

    @pytest.mark.parametrize(
        ("name", "title"),
        [
            ("[Anime Time] My Hero Academia Movie 01 - Two Heroes.mkv", "Two Heroes"),
            (
                "[Anime Time] My Hero Academia Movie 03 - World Heroes Mission.mkv",
                "World Heroes Mission",
            ),
            ("[Anime Time] My Hero Academia Movie 04 - You're Next.mkv", "You're Next"),
        ],
    )
    def test_a_numbered_film_without_a_dash_before_movie(self, name: str, title: str):
        result = parsed(rf"{PACK}\[Anime Time] My Hero Academia Movies\{name}")

        assert (result.kind, result.title, result.series) == (
            Kind.MOVIE,
            f"My Hero Academia: {title}",
            "My Hero Academia",
        )
        # The release's folder names the show, above its films' own.
        assert result.folder_title == "Boku No Hero Academia (My Hero Academia)"

    @pytest.mark.parametrize(
        ("folder", "title", "kind"),
        [
            (r"D:\Anime\Cowboy Bebop\Cowboy Bebop Specials", "Cowboy Bebop", Kind.SPECIAL),
            (r"D:\Anime\Cowboy Bebop (1998)\OVA", "Cowboy Bebop", Kind.SPECIAL),
            (r"D:\Anime\Hellsing Ultimate OVA", "Hellsing Ultimate", Kind.SPECIAL),
            (r"D:\Anime\Show (2019) - Specials", "Show", Kind.SPECIAL),
            (r"D:\Anime\TV Specials", None, Kind.SPECIAL),
            (
                r"D:\Anime\Dragon Ball Z (1989)\3. TV Specials (1990-2013)",
                "Dragon Ball Z",
                Kind.SPECIAL,
            ),
            (r"D:\Anime\Cowboy Bebop\Cowboy Bebop Movies", "Cowboy Bebop Movie 5", Kind.MOVIE),
            # Which film a bare number is in a library's folder, nothing says: it waits.
            (r"D:\Anime\Anime Movies", None, Kind.MOVIE),
        ],
    )
    def test_a_folder_of_films_or_specials_says_what_a_bare_number_in_it_is(
        self, folder: str, title: str | None, kind: Kind
    ):
        # The show is the folder above's, or the folder's own first words when there's none
        # (but not "TV" of "TV Specials"). A release counts its films and OVAs its own way, so
        # the folder is no season 0.
        result = parsed(rf"{folder}\05.mkv")

        assert (result.kind, result.best_title, result.folder_season) == (kind, title, None)

    def test_a_folder_of_specials_leaves_a_named_file_as_it_is(self):
        result = parsed(r"D:\Anime\Cowboy Bebop\Cowboy Bebop Specials\Cowboy Bebop - 05.mkv")

        assert (result.kind, result.title, result.episode) == (Kind.EPISODE, "Cowboy Bebop", 5)

    @pytest.mark.parametrize(
        "folder",
        [
            "[Anime Time] Fullmetal Alchemist Brotherhood + OVA [BD][Dual Audio][1080p]",
            "Toradora! & OVA",
            "Clannad and Specials",
            "Naruto Shippuden with Movies",
        ],
    )
    def test_a_folder_of_a_show_and_its_ovas_holds_its_episodes(self, folder: str):
        result = parsed(rf"D:\Anime\{folder}\05.mkv")

        assert (result.kind, result.episode) == (Kind.EPISODE, 5)

    @pytest.mark.parametrize(
        ("folder", "title"),
        [
            ("K S2", "K"),  # a show's name can be one letter
            ("Ys OVA", "Ys"),
            ("The OVA", None),
            ("2a. Movies (1989-2018)", None),
        ],
    )
    def test_a_folders_first_words_name_a_show_unless_they_cant(self, folder: str, title: str):
        assert parsed(rf"D:\Anime\{folder}\05.mkv").folder_title == title

    def test_a_folder_of_specials_doesnt_change_a_name_that_says_what_it_is(self):
        result = parsed(r"D:\Anime\Cowboy Bebop\Cowboy Bebop Specials\Cowboy Bebop - The Movie.mkv")

        assert result.kind is Kind.MOVIE

    @pytest.mark.parametrize(
        ("name", "title", "series"),
        [
            (
                "Cowboy Bebop: The Movie - Knockin' on Heaven's Door.mkv",
                "Cowboy Bebop: Knockin' on Heaven's Door",
                "Cowboy Bebop",
            ),
            (
                "The Movie - Knockin' on Heaven's Door.mkv",
                "The Movie - Knockin' on Heaven's Door",
                None,
            ),
        ],
    )
    def test_a_films_series_is_a_name(self, name: str, title: str, series: str | None):
        result = parsed(rf"D:\Anime\Cowboy Bebop\{name}")

        assert (result.kind, result.title, result.series) == (Kind.MOVIE, title, series)

    def test_a_film_named_after_its_series_without_a_number(self):
        result = parsed(r"D:\Anime\Kimetsu no Yaiba Movie - Mugen Ressha-hen.mkv")

        assert (result.kind, result.title, result.series) == (
            Kind.MOVIE,
            "Kimetsu no Yaiba: Mugen Ressha-hen",
            "Kimetsu no Yaiba",
        )

    @pytest.mark.parametrize(
        ("name", "own"),
        [
            (
                "[Anime Time] My Hero Academia OVA - Training of the Dead!.mkv",
                "Training of the Dead!",
            ),
            (
                "[Anime Time] My Hero Academia OVA - Rescue! Rescue Training!.mkv",
                "Rescue! Rescue Training!",
            ),
            (
                "[Anime Time] My Hero Academia OVA - Make It! Do-or-Die Survival Training, Part 1"
                ".mkv",
                "Make It! Do-or-Die Survival Training, Part 1",
            ),
            (
                "[Anime Time] My Hero Academia OVA - HLB (Hero League Baseball).mkv",
                "HLB (Hero League Baseball)",
            ),
        ],
    )
    def test_a_named_ova_is_its_shows_special_by_its_own_name(self, name: str, own: str):
        result = parsed(rf"{PACK}\OVA\{name}")

        assert (result.kind, result.title, result.episode, result.episode_title) == (
            Kind.SPECIAL,
            "My Hero Academia",
            None,
            own,
        )
        # A release counts its OVAs its own way: its "OVA" folder is no season 0.
        assert result.folder_season is None

    @pytest.mark.parametrize(
        ("name", "title", "number", "own"),
        [
            (
                "Darker than Black OVA - Kuro no Keiyakusha Gaiden - 03.mkv",
                "Darker than Black",
                3,
                "Kuro no Keiyakusha Gaiden",
            ),
            ("[Group] Cowboy Bebop OVA: Session XX - 02.mkv", "Cowboy Bebop", 2, "Session XX"),
        ],
    )
    def test_a_named_ovas_episodes_keep_their_numbers(
        self, name: str, title: str, number: int, own: str
    ):
        result = parsed(rf"D:\Anime\{name}")

        assert (result.kind, result.title, result.episode, result.episode_title) == (
            Kind.SPECIAL,
            title,
            number,
            own,
        )

    @pytest.mark.parametrize(
        "name",
        [
            "Boku no Hero Academia [SP02] NCED - 01.mkv",
            "Boku no Hero Academia S2 [SP01] NCOP - 01.mkv",
            "Boku no Hero Academia S4 NCED 1.mkv",
            "Kimetsu no Yaiba - Creditless Opening.mkv",
            "[Group] Spy x Family - NC OP 2 [1080p].mkv",
            "Cowboy Bebop - Non-Credit Opening.mkv",
        ],
    )
    def test_creditless_openings_and_endings_are_extras_however_named(self, name: str):
        assert parsed(rf"{PACK}\Extras\{name}").kind is Kind.EXTRA

    def test_an_episode_whose_title_has_credit_in_it_is_an_episode(self):
        result = parsed(r"D:\Anime\Show\Show - 01 - A Noncreditable Story.mkv")

        assert (result.kind, result.episode) == (Kind.EPISODE, 1)


class TestJapaneseNames:
    """Names in Japanese, as they come from Japanese releases and recordings: 第01話 is episode
    1, 第2期 season 2, 劇場版 a film; full-width letters and digits read as plain ones. Chinese
    subtitle groups' 第01集 and 第01话 are episodes too."""

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("鬼滅の刃 第01話.mkv", {"title": "鬼滅の刃", "episode": 1}),
            ("鬼滅の刃 第１話.mkv", {"title": "鬼滅の刃", "episode": 1}),
            (
                "葬送のフリーレン 第01話 冒険の終わり.mkv",
                {"title": "葬送のフリーレン", "episode": 1, "episode_title": "冒険の終わり"},
            ),
            ("鬼滅の刃 第2期 第05話.mkv", {"title": "鬼滅の刃", "season": 2, "episode": 5}),
            ("進撃の巨人 第二期 第三話.mkv", {"title": "進撃の巨人", "season": 2, "episode": 3}),
            (
                "[Group] 僕のヒーローアカデミア #14 (1080p).mkv",
                {"title": "僕のヒーローアカデミア", "episode": 14},
            ),
            (
                f"Re{chr(0xFF1A)}ゼロから始める異世界生活 - 01.mkv",  # a full-width colon
                {"title": "Re:ゼロから始める異世界生活", "episode": 1},
            ),
            ("我推的孩子 第01集.mp4", {"title": "我推的孩子", "episode": 1}),
            ("鬼灭之刃 第01话.mkv", {"title": "鬼灭之刃", "episode": 1}),
        ],
    )
    def test_japanese_episode_and_season_markers(self, name: str, expected: dict[str, Any]):
        result = parsed(rf"D:\Anime\{name}")

        assert result.kind is Kind.EPISODE
        assert {key: getattr(result, key) for key in expected} == expected

    @pytest.mark.parametrize(
        ("name", "title", "year"),
        [
            ("劇場版 鬼滅の刃 無限列車編.mkv", "鬼滅の刃 無限列車編", None),
            (
                "Gekijouban Kimetsu no Yaiba Mugen Ressha-hen (2020) [BD 1080p].mkv",
                "Kimetsu no Yaiba Mugen Ressha-hen",
                2020,
            ),
            (
                "Gekijouban Kimetsu no Yaiba - Mugen Ressha-hen.mkv",
                "Kimetsu no Yaiba - Mugen Ressha-hen",
                None,
            ),
            # Its official name, the series' in corner brackets.
            ("劇場版「鬼滅の刃」無限列車編.mkv", "鬼滅の刃 無限列車編", None),
        ],
    )
    def test_a_theatrical_version_is_a_film(self, name: str, title: str, year: int | None):
        result = parsed(rf"D:\Anime\{name}")

        assert (result.kind, result.title, result.year) == (Kind.MOVIE, title, year)

    def test_a_series_theatrical_films_are_numbered_films(self):
        result = parsed(r"D:\Anime\Dragon Ball Z - Gekijouban 03 - The Tree of Might.mkv")

        assert (result.kind, result.title, result.series) == (
            Kind.MOVIE,
            "Dragon Ball Z: The Tree of Might",
            "Dragon Ball Z",
        )

    def test_a_name_that_starts_with_a_groups_brackets_and_its_marks_too(self):
        result = parsed(r"D:\Anime\葬送のフリーレン\【Group】 第01話 冒険の終わり.mkv")

        assert (result.kind, result.best_title, result.episode) == (
            Kind.EPISODE,
            "葬送のフリーレン",
            1,
        )

    @pytest.mark.parametrize(
        ("name", "season", "episode"),
        [("第01話 冒険の終わり.mkv", None, 1), ("第2期 第05話 冒険の終わり.mkv", 2, 5)],
    )
    def test_a_name_that_starts_with_its_marks_takes_its_show_from_the_folder(
        self, name: str, season: int | None, episode: int
    ):
        # What follows the episode's mark is its own title, not the show's.
        result = parsed(rf"D:\Anime\葬送のフリーレン\{name}")

        assert (result.kind, result.best_title, result.season, result.episode) == (
            Kind.EPISODE,
            "葬送のフリーレン",
            season,
            episode,
        )

    @pytest.mark.parametrize(
        "name", ["[Group] 【推しの子】 - 01 [1080p].mkv", "【推しの子】 第01話.mkv"]
    )
    def test_a_title_in_lenticular_brackets_is_the_title(self, name: str):
        # anitopy reads 【】 as a group's brackets; 【推しの子】 is the show's own name.
        result = parsed(rf"D:\Anime\{name}")

        assert (result.kind, result.title, result.episode) == (Kind.EPISODE, "推しの子", 1)

    def test_lenticular_brackets_beside_a_shows_folder_are_a_groups(self):
        result = parsed(r"D:\Anime\Oshi no Ko\【MMSUB】 - 01.mkv")

        assert (result.best_title, result.episode) == ("Oshi no Ko", 1)


class TestOddNames:
    def test_a_film_named_as_its_own_folder_keeps_its_number(self):
        result = parsed(r"D:\Anime\Movies\Jujutsu Kaisen 0 (2021)\Jujutsu Kaisen 0 (2021).mkv")

        assert (result.kind, result.title, result.year, result.episode) == (
            Kind.MOVIE,
            "Jujutsu Kaisen 0",
            2021,
            None,
        )

    def test_a_film_in_a_folder_of_its_own_keeps_what_its_name_says_of_the_release(self):
        film = "Paprika (2006) [1080p]"
        result = parsed(rf"D:\Anime\Movies\{film}\{film}.mkv")

        assert (result.kind, result.title, result.year, result.height) == (
            Kind.MOVIE,
            "Paprika",
            2006,
            1080,
        )

    def test_a_numbered_film_in_a_folder_of_its_own_is_found_by_its_own_name(self):
        film = "Dragon Ball Z - Movie 03 - The Tree of Might (1990)"
        result = parsed(rf"D:\Anime\Movies\{film}\{film}.mkv")

        assert (result.kind, result.title, result.series, result.year) == (
            Kind.MOVIE,
            "Dragon Ball Z: The Tree of Might",
            "Dragon Ball Z",
            1990,
        )

    def test_a_circled_number_is_no_number(self):
        # It's a digit to Python, but not one int() reads.
        assert parsed(r"D:\Anime\Show\Show - ①.mkv").episode is None

    def test_only_full_width_letters_and_digits_are_read_as_plain(self):
        # "½" stays as it is, as AniList writes it: Ranma ½.
        assert parsed(r"D:\Anime\Ranma ½\Ranma ½ - 01.mkv").title == "Ranma ½"

    def test_a_title_ending_in_end_keeps_it(self):
        # anitopy reads "End" as a release's word, as in "- 12 END".
        result = parsed(r"D:\Anime\Seraph of the End\Seraph of the End - 01.mkv")

        assert (result.title, result.episode) == ("Seraph of the End", 1)

    def test_scene_dots_dont_stay_in_the_title_nor_release_words_in_the_episodes(self):
        result = parsed(r"D:\Anime\Spy x Family\Spy.x.Family.S01E01.1080p.WEB.h264-SENPAI.mkv")

        assert (result.title, result.season, result.episode, result.episode_title) == (
            "Spy x Family",
            1,
            1,
            None,
        )


class TestSceneNames:
    """Series and films as scene releases name them: the title ends where the episode code, the
    year or the release's own words begin."""

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            (
                "Cowboy.Bebop.S01E05.Ballad.of.Fallen.Angels.1080p.BluRay.x264-GRP.mkv",
                {"title": "Cowboy Bebop", "episode": 5, "episode_title": "Ballad of Fallen Angels"},
            ),
            (  # anitopy reads no episode in it: "A" is one of its words
                "Pokemon.S01E47.A.Chansey.Operation.1080p.WEB-DL.x264-GRP.mkv",
                {"title": "Pokemon", "episode": 47, "episode_title": "A Chansey Operation"},
            ),
            (
                "cowboy.bebop.s01e05e06.1080p.bluray.x265-grp.mkv",
                {"title": "cowboy bebop", "episode": 5, "episode_end": 6},
            ),
            (
                "Hunter.x.Hunter.2011.S01E10.720p.BluRay.x264-GRP.mkv",
                {"title": "Hunter x Hunter", "year": 2011, "episode": 10},
            ),
            ("One.Piece.S01E1071.1080p.WEB.H264-GRP.mkv", {"title": "One Piece", "episode": 1071}),
        ],
    )
    def test_an_episodes_parts(self, name: str, expected: dict[str, Any]):
        result = parsed(rf"D:\Anime\{name}")

        assert (result.kind, result.season) == (Kind.EPISODE, 1)
        assert {key: getattr(result, key) for key in expected} == expected

    @pytest.mark.parametrize(
        ("name", "title", "year"),
        [
            ("Akira.1988.1080p.BluRay.x264-GRP.mkv", "Akira", 1988),
            ("Akira.1988.REMASTERED.1080p.BluRay.x264-GRP.mkv", "Akira", 1988),
            ("Paprika.2006.German.DL.1080p.BluRay.x264-GRP.mkv", "Paprika", 2006),
            ("Paprika 2006.mkv", "Paprika", 2006),
            ("Akira (1988) Special Edition.mkv", "Akira", 1988),
            ("Akira [1080p] (1988).mkv", "Akira", 1988),
            ("Akira (1988) {imdb-tt0094625}.mkv", "Akira", 1988),
            # A year followed by another is the title's.
            ("Metropolis.2049.2001.1080p.BluRay.x264-GRP.mkv", "Metropolis 2049", 2001),
        ],
    )
    def test_a_films_title_ends_at_its_year(self, name: str, title: str, year: int):
        result = parsed(rf"D:\Anime\Movies\{name}")

        assert (result.kind, result.title, result.year) == (Kind.MOVIE, title, year)

    @pytest.mark.parametrize(
        ("name", "title", "episode"),
        [
            ("[Group] Pokemon - 0770 [480p][001D1999].mkv", "Pokemon", 770),
            ("[Group]_Pokemon_-_077_[ABCD2001].mkv", "Pokemon", 77),
            ("Pokemon - 077 (ABCD2001) [480p].mkv", "Pokemon", 77),
            ("[Group] Akira [BD 1080p][ABCD2001].mkv", "Akira", None),
        ],
    )
    def test_a_checksum_holds_no_year(self, name: str, title: str, episode: int | None):
        result = parsed(rf"D:\Anime\{name}")

        assert (result.title, result.episode, result.year) == (title, episode, None)

    def test_a_releases_folder_names_its_show_and_season(self):
        plain = parsed(r"D:\Anime\Cowboy.Bebop.S02\05.mkv")
        assert (plain.folder_title, plain.folder_season) == ("Cowboy Bebop", 2)

        result = parsed(r"D:\Anime\Cowboy.Bebop.S01.1080p.BluRay.x264-GRP\05.mkv")

        assert (result.folder_title, result.folder_season, result.episode) == (
            "Cowboy Bebop",
            1,
            5,
        )

    @pytest.mark.parametrize(
        ("name", "title"),
        [
            ("Jujutsu Kaisen 0 (2021).mkv", "Jujutsu Kaisen 0"),
            ("Jujutsu.Kaisen.0.2021.1080p.BluRay.x264-GRP.mkv", "Jujutsu Kaisen 0"),
        ],
    )
    def test_a_number_before_a_films_year_is_its_titles(self, name: str, title: str):
        result = parsed(rf"D:\Anime\Movies\{name}")

        assert (result.kind, result.title, result.year, result.episode) == (
            Kind.MOVIE,
            title,
            2021,
            None,
        )

    @pytest.mark.parametrize(
        "path",
        [
            r"D:\Anime\Naruto\Naruto - 05 (2002).mkv",
            r"D:\Anime\Naruto\Naruto 05 (2002).mkv",
            r"D:\Anime\Naruto\Season 01\Naruto 5 (2002).mkv",
        ],
    )
    def test_an_episodes_number_stays_before_a_year(self, path: str):
        result = parsed(path)

        assert (result.kind, result.title, result.episode) == (Kind.EPISODE, "Naruto", 5)


class TestYearsBesideAnEpisodesCode:
    @pytest.mark.parametrize(
        ("name", "year"),
        [
            ("Pokemon (1997) - S02E01 - Pallet Party Panic.mkv", 1997),
            ("Pokemon.1997.S02E01.DVDRip.x264-GRP.mkv", 1997),
            ("Pokemon - S02E01 - Pallet Party Panic (1999).mkv", None),
            ("Pokemon.S02E01.1999.DVDRip.x264-GRP.mkv", None),
            ("Pokemon S02E01 [1999].mkv", None),
        ],
    )
    def test_the_shows_comes_before_it_and_the_episodes_after(self, name: str, year: int | None):
        result = parsed(rf"D:\Anime\{name}")

        assert (result.title, result.season, result.episode) == ("Pokemon", 2, 1)
        assert result.year == year

    @pytest.mark.parametrize(
        "path",
        [
            "Pokemon - 105 (1999)",
            "Pokemon 105 (1999)",
            "Pokemon - 105 [1999]",
            r"Pokemon\Pokemon - 105 (1999)",
            r"Pokemon\105 (1999)",
            r"Pokemon\105 - The Fortune Hunters (1999)",
            r"Pokemon\Season 1\Pokemon - 105 - The Fortune Hunters (1999)",
        ],
    )
    def test_one_after_an_episodes_number_is_its_own_or_its_shows(self, path: str):
        result = parse_name(PureWindowsPath(rf"D:\Anime\{path}.mkv"), 24)

        assert (result.kind, result.best_title, result.episode) == (Kind.EPISODE, "Pokemon", 105)
        assert (result.year, result.dated) == (None, 1999)

    @pytest.mark.parametrize(
        ("path", "episode", "title"),
        [
            ("Pokemon - 05 - Class of 1999", 5, "Class of 1999"),
            ("Pokemon - 05 - Class of 1999 [480p]", 5, "Class of 1999"),
            (r"Pokemon\05 - Class of 1999", 5, "Class of 1999"),
            (r"Pokemon\Season 1\05 - Class of 1999", 5, "Class of 1999"),
            (r"Pokemon\Season 1\05 Class of 1999", 5, "Class of 1999"),
            (r"Pokemon\Season 1\05 - 1999", 5, "1999"),
            (r"Pokemon\Season 1\Class of 1999", None, "Class of 1999"),
        ],
    )
    def test_one_in_an_episodes_title_is_the_titles(self, path: str, episode: int, title: str):
        result = parse_name(PureWindowsPath(rf"D:\Anime\{path}.mkv"), 24)

        assert (result.kind, result.best_title) == (Kind.EPISODE, "Pokemon")
        assert (result.episode, result.episode_title) == (episode, title)
        assert (result.year, result.dated) == (None, None)

    def test_an_episode_named_by_its_title_and_its_year(self):
        path = PureWindowsPath(r"D:\Anime\Pokemon\Season 1\A Chansey Operation (1998).mkv")

        result = parse_name(path, 24)

        assert (result.kind, result.episode_title) == (Kind.EPISODE, "A Chansey Operation")
        assert (result.year, result.dated) == (None, 1998)
        assert parse_name(path, 75).kind is Kind.MOVIE

    @pytest.mark.parametrize(
        ("path", "minutes", "title", "year"),
        [
            (r"Dragon Ball Z\01 - Dead Zone (1989)", 42, "Dead Zone", 1989),
            (
                r"Pokemon\01 - Pokemon - The First Movie (1998)",
                75,
                "Pokemon - The First Movie",
                1998,
            ),
            (r"Pokemon\01 - Mewtwo Strikes Back (1998)", None, "Mewtwo Strikes Back", 1998),
            ("Jujutsu Kaisen 0 (2021)", 105, "Jujutsu Kaisen 0", 2021),
        ],
    )
    def test_a_film_in_a_list_keeps_its_year(
        self, path: str, minutes: float | None, title: str, year: int
    ):
        result = parse_name(PureWindowsPath(rf"D:\Anime\{path}.mkv"), minutes)

        assert (result.kind, result.title, result.year) == (Kind.MOVIE, title, year)

    def test_a_parts_folders_year_is_the_parts(self):
        folder = r"D:\Anime\Pokemon\Orange Islands (1999)"

        assert parsed(rf"{folder}\Pokemon - 01.mkv").year is None
        assert parsed(rf"{folder}\Pokemon (1997) - 01.mkv").year == 1997


class TestEpisodeCodes:
    """An episode code ("S01E05", "1x05") says which episode a file is, and that it's an
    episode: the words after it are the episode's own title, whatever they say."""

    @pytest.mark.parametrize(
        ("name", "season", "episode", "own"),
        [
            ("S01E01 - Asteroid Blues.mkv", 1, 1, "Asteroid Blues"),
            ("s01e05.720p.bluray.x264-grp.mkv", 1, 5, None),
            ("1x04 - Gateway Shuffle.mkv", 1, 4, "Gateway Shuffle"),
            ("Season 1 Episode 04 - Gateway Shuffle.mkv", 1, 4, "Gateway Shuffle"),
        ],
    )
    def test_a_code_alone_takes_its_show_from_its_folders(
        self, name: str, season: int, episode: int, own: str | None
    ):
        result = parsed(rf"D:\Anime\Cowboy Bebop (1998)\Season 01\{name}")

        assert (result.kind, result.title, result.best_title, result.year) == (
            Kind.EPISODE,
            None,
            "Cowboy Bebop",
            1998,
        )
        assert (result.season, result.episode, result.episode_title) == (season, episode, own)

    @pytest.mark.parametrize(
        "own", ["A Sappy Ending", "Houndoom's Special Delivery", "Movie Time!", "The Preview"]
    )
    def test_the_code_decides_the_kind_not_the_episodes_own_title(self, own: str):
        result = parsed(rf"D:\Anime\Pokemon\Season 4\Pokemon - S04E07 - {own}.mkv")

        assert (result.kind, result.title, result.episode, result.episode_title) == (
            Kind.EPISODE,
            "Pokemon",
            7,
            own,
        )

    def test_a_code_in_season_0_is_a_special_whatever_its_title(self):
        result = parsed(r"D:\Anime\Pokemon\Specials\Pokemon - S00E03 - The Movie.mkv")

        assert (result.kind, result.season, result.episode) == (Kind.SPECIAL, 0, 3)

    @pytest.mark.parametrize(
        "name", ["Hellsing Ultimate OVA S01E05.mkv", "Cowboy Bebop - S01E27 - OVA.mkv"]
    )
    def test_an_ova_with_a_code_is_still_one(self, name: str):
        assert parsed(rf"D:\Anime\{name}").kind is Kind.SPECIAL

    @pytest.mark.parametrize(
        ("codes", "last"),
        [
            ("S00E01-E03", 3),
            ("S00E01-03", 3),
            ("S00E01E02E03", 3),
            ("S00E01-S00E03", 3),
            ("S00E01 - S00E03", 3),
            ("S00E01 + S00E02", 2),
            ("S00E01+02", 2),
            ("S00E01 & S00E02", 2),
            ("S00E01.S00E02", 2),
            ("0x01-0x02", 2),
        ],
    )
    def test_several_specials_in_one_file(self, codes: str, last: int):
        result = parsed(rf"D:\Anime\Pokemon\Specials\Pokemon - {codes} - Pikachu's Vacation.mkv")

        assert (result.kind, result.title, result.season) == (Kind.SPECIAL, "Pokemon", 0)
        assert (result.episode, result.episode_end) == (1, last)
        assert result.episode_title == "Pikachu's Vacation"

    @pytest.mark.parametrize("name", ["Bleach - S01E05-1080p.mkv", "Bleach - S01E05-03.mkv"])
    def test_a_number_that_cant_be_the_last_episode_isnt(self, name: str):
        result = parsed(rf"D:\Anime\{name}")

        assert (result.season, result.episode, result.episode_end) == (1, 5, None)

    @pytest.mark.parametrize(
        "name", ["Naruto - 13.5.mkv", "Naruto - S01E13.5.mkv", "Naruto - S01E13.5 - Recap.mkv"]
    )
    def test_a_recap_between_two_episodes_is_neither(self, name: str):
        # "13.5" is the release's own number for a recap: not episode 13, whose copy it'd be.
        result = parsed(rf"D:\Anime\Naruto\{name}")

        assert (result.kind, result.title, result.season, result.episode) == (
            Kind.SPECIAL,
            "Naruto",
            None,
            None,
        )


class TestNamesThatStartWithTheirNumber:
    """ "01 - Pokémon, I Choose You!": the show's in the folders, and what follows the number is the
    episode's own title."""

    @pytest.mark.parametrize(
        ("name", "episode", "own"),
        [
            ("05 - Showdown in Pewter City.mkv", 5, "Showdown in Pewter City"),
            ("05 Showdown in Pewter City.mkv", 5, "Showdown in Pewter City"),
            ("05. Showdown in Pewter City.mkv", 5, "Showdown in Pewter City"),
            ("[Group] 05v2 - Showdown in Pewter City [480p].mkv", 5, "Showdown in Pewter City"),
            ("05.Showdown.in.Pewter.City.480p.mkv", 5, "Showdown in Pewter City"),
            ("Episode 05 - Showdown in Pewter City.mkv", 5, "Showdown in Pewter City"),
            ("Ep05 - Showdown in Pewter City.mkv", 5, "Showdown in Pewter City"),
            ("E05 Showdown in Pewter City.mkv", 5, "Showdown in Pewter City"),
            ("05 - The 100th Day.mkv", 5, "The 100th Day"),
            ("05 - A Sappy Ending.mkv", 5, "A Sappy Ending"),
            (
                "05 Pokémon Ranger! Deoxys Crisis! Part 1.mkv",
                5,
                "Pokémon Ranger! Deoxys Crisis! Part 1",
            ),
            ("105 - Showdown in Pewter City.mkv", 105, "Showdown in Pewter City"),
        ],
    )
    @pytest.mark.parametrize(
        ("folder", "season"),
        [
            (r"Pokemon\Season 01", 1),
            (r"Pokemon\Season 01 - Indigo League", 1),
            ("Pokemon", None),
        ],
    )
    def test_it_is_that_episode_of_its_folders_show(
        self, folder: str, season: int | None, name: str, episode: int, own: str
    ):
        result = parsed(rf"D:\Anime\{folder}\{name}")

        assert (result.kind, result.title, result.best_title) == (Kind.EPISODE, None, "Pokemon")
        assert (result.folder_season, result.episode, result.episode_title) == (
            season,
            episode,
            own,
        )

    @pytest.mark.parametrize(
        "name",
        [
            "01-02 - Pokemon Emergency!.mkv",
            "01+02 - Pokemon Emergency!.mkv",
            "01 & 02 - Pokemon Emergency!.mkv",
            "E01-E02 - Pokemon Emergency!.mkv",
        ],
    )
    def test_two_numbers_are_two_episodes(self, name: str):
        result = parsed(rf"D:\Anime\Pokemon\Season 01\{name}")

        assert (result.kind, result.title, result.best_title) == (Kind.EPISODE, None, "Pokemon")
        assert (result.episode, result.episode_end) == (1, 2)
        assert result.episode_title == "Pokemon Emergency!"

    @pytest.mark.parametrize("name", ["SP 01 - Mewtwo Returns.mkv", "SP01 - Mewtwo Returns.mkv"])
    def test_a_specials_word_before_its_number_is_no_title(self, name: str):
        result = parsed(rf"D:\Anime\Pokemon\Specials\{name}")

        assert (result.kind, result.best_title) == (Kind.SPECIAL, "Pokemon")
        assert (result.episode, result.episode_title) == (1, "Mewtwo Returns")

    @pytest.mark.parametrize("folder", ["Specials", "Season 00", "Pokemon Specials"])
    def test_in_a_folder_of_specials_it_is_a_special(self, folder: str):
        result = parsed(rf"D:\Anime\Pokemon\{folder}\02 - Mewtwo Returns.mkv")

        assert (result.kind, result.best_title) == (Kind.SPECIAL, "Pokemon")
        assert (result.episode, result.episode_title) == (2, "Mewtwo Returns")

    @pytest.mark.parametrize(
        ("path", "title", "episode"),
        [
            (r"D:\Anime\86\Season 1\86 - 01.mkv", "86", 1),
            (r"D:\Anime\91 Days\91 Days - 03.mkv", "91 Days", 3),
            (r"D:\Anime\Ninety-One Days\Season 1\91 Days - 03.mkv", "91 Days", 3),
            (r"D:\Anime\07-Ghost\07-Ghost - 05.mkv", "07-Ghost", 5),
            (r"D:\Anime\3-gatsu no Lion\Season 1\3-gatsu no Lion - 05.mkv", "3-gatsu no Lion", 5),
        ],
    )
    def test_a_show_whose_name_starts_with_a_number_keeps_it(
        self, path: str, title: str, episode: int
    ):
        result = parsed(path)

        assert (result.kind, result.title, result.episode) == (Kind.EPISODE, title, episode)

    @pytest.mark.parametrize(
        ("name", "kind"),
        [("01 - NCOP.mkv", Kind.EXTRA), ("02 - Creditless Ending.mkv", Kind.EXTRA)],
    )
    def test_an_opening_so_numbered_is_an_extra(self, name: str, kind: Kind):
        assert parsed(rf"D:\Anime\Pokemon\Season 01\{name}").kind is kind


class TestNamesWithoutANumber:
    """A file in a season's or the specials' folder named by its own title alone."""

    def test_in_a_seasons_folder_it_is_an_episode_by_its_title(self):
        result = parsed(r"D:\Anime\Pokemon\Season 01\Showdown in Pewter City.mkv")

        assert (result.kind, result.best_title, result.folder_season) == (
            Kind.EPISODE,
            "Pokemon",
            1,
        )
        assert (result.episode, result.episode_title) == (None, "Showdown in Pewter City")

    @pytest.mark.parametrize(
        "name",
        [
            "Mewtwo Returns.mkv",
            "Pokemon - Mewtwo Returns.mkv",
            "Pokemon Mewtwo Returns (2000).mkv",
            "Pokemon.Mewtwo.Returns.2000.480p.DVDRip.x264-GRP.mkv",
        ],
    )
    @pytest.mark.parametrize("folder", ["Specials", "Pokemon Specials", "OVA"])
    def test_in_a_folder_of_specials_it_is_a_special_by_its_name(self, folder: str, name: str):
        result = parsed(rf"D:\Anime\Pokemon\{folder}\{name}")

        assert (result.kind, result.best_title) == (Kind.SPECIAL, "Pokemon")
        assert (result.episode, result.episode_title) == (None, "Mewtwo Returns")

    @pytest.mark.parametrize(
        ("name", "own"),
        [
            ("The Legend of Thunder - Part 1.mkv", "The Legend of Thunder - Part 1"),
            ("The Legend of Thunder - Part 1 of 3.mkv", "The Legend of Thunder - Part 1"),
            ("The Legend of Thunder (Part 1).mkv", "The Legend of Thunder (Part 1)"),
            ("The Legend of Thunder (Part 1 of 3).mkv", "The Legend of Thunder (Part 1)"),
            ("The Legend of Thunder (1).mkv", "The Legend of Thunder (1)"),
            ("The Legend of Thunder (2).mkv", "The Legend of Thunder (2)"),
        ],
    )
    def test_a_special_in_several_files_keeps_which_one_it_is(self, name: str, own: str):
        result = parsed(rf"D:\Anime\Pokemon\Specials\{name}")

        assert (result.kind, result.best_title) == (Kind.SPECIAL, "Pokemon")
        assert (result.episode, result.episode_title) == (None, own)

    def test_without_a_shows_folder_above_it_keeps_its_name(self):
        result = parsed(r"D:\Anime\Specials\Mewtwo Returns.mkv")

        assert (result.kind, result.title, result.episode_title) == (
            Kind.SPECIAL,
            "Mewtwo Returns",
            None,
        )

    def test_a_film_in_a_seasons_folder_is_a_film(self):
        result = parsed(r"D:\Anime\Pokemon\Season 02\Pokemon - The Movie 2000 (1999).mkv")

        assert (result.kind, result.year) == (Kind.MOVIE, 1999)


class TestFilmNames:
    """A long series' films, as people name them."""

    @pytest.mark.parametrize(
        ("name", "title", "aka"),
        [
            (
                "Pokemon - The First Movie - Mewtwo Strikes Back (1998).mkv",
                "Pokemon - The First Movie - Mewtwo Strikes Back",
                {"Pokemon - The First Movie"},
            ),
            ("Pokemon The First Movie (1998).mkv", "Pokemon The First Movie", set[str]()),
            (
                "Pokemon - The Movie 2000 (1999).mkv",
                "Pokemon - The Movie 2000",
                set[str](),
            ),
            (
                "Pokemon - The Movie 2000 - The Power of One (1999).mkv",
                "Pokemon - The Movie 2000 - The Power of One",
                {"Pokemon - The Movie 2000"},
            ),
            ("Pokemon 3 - The Movie (2000).mkv", "Pokemon 3 - The Movie", {"Pokemon 3"}),
            (
                "Pokemon 3 The Movie - Spell of the Unown (2000).mkv",
                "Pokemon 3 The Movie - Spell of the Unown",
                {"Pokemon 3 The Movie"},
            ),
            (
                "Pokemon 4Ever - Celebi - Voice of the Forest (2001).mkv",
                "Pokemon 4Ever - Celebi - Voice of the Forest",
                {"Pokemon 4Ever - Celebi", "Pokemon 4Ever"},
            ),
            (
                "Pokemon the Movie - White - Victini and Zekrom (2011).mkv",
                "Pokemon: White - Victini and Zekrom",
                {"Pokemon the Movie - White - Victini and Zekrom"},
            ),
            (
                "Pokemon Movie 14a - White - Victini and Zekrom.mkv",
                "Pokemon: White - Victini and Zekrom",
                {"Pokemon Movie 14a - White - Victini and Zekrom"},
            ),
            (
                "Pokemon Movie 03 - 3 - The Movie.mkv",
                "Pokemon: 3 - The Movie",
                {"Pokemon Movie 03 - 3 - The Movie"},
            ),
            ("Pokemon - M05 - Heroes.mkv", "Pokemon: Heroes", {"Pokemon - Movie 05 - Heroes"}),
            (
                "Pokemon Movie 4 4Ever - Celebi.mkv",
                "Pokemon Movie 4 4Ever - Celebi",
                {"Pokemon: 4Ever - Celebi", "Pokemon Movie 4", "Pokemon Movie 4 4Ever"},
            ),
            ("Cowboy Bebop - The Movie (2001).mkv", "Cowboy Bebop", {"Cowboy Bebop - The Movie"}),
            ("Cowboy Bebop Movie.mkv", "Cowboy Bebop", {"Cowboy Bebop Movie"}),
        ],
    )
    def test_a_films_ways_of_being_named(self, name: str, title: str, aka: set[str]):
        result = parsed(rf"D:\Anime\Movies\{name}")

        assert (result.kind, result.title, result.episode) == (Kind.MOVIE, title, None)
        assert set(result.aka) == aka

    def test_the_movie_2000_reads_both_ways_without_a_year_after_it(self):
        # Its name, or The Movie of 2000 ("Cowboy Bebop - The Movie 2001").
        result = parsed(r"D:\Anime\Movies\Pokemon - The Movie 2000.mkv")

        assert (result.kind, result.title, result.year) == (Kind.MOVIE, "Pokemon", 2000)
        assert "Pokemon - The Movie 2000" in result.aka

    def test_a_year_that_ends_a_films_name_may_be_its_names(self):
        result = parsed(r"D:\Anime\Movies\Pokemon 2000.mkv")

        assert (result.kind, result.title, result.year) == (Kind.MOVIE, "Pokemon", 2000)
        assert result.aka == ("Pokemon 2000",)
        assert parsed(r"D:\Anime\Movies\Pokemon (2000).mkv").aka == ()

    @pytest.mark.parametrize(
        "name",
        [
            "01 - Pokemon - The First Movie (1998).mkv",
            "1. Pokemon - The First Movie (1998).mkv",
            "01 Pokemon - The First Movie (1998).mkv",
        ],
    )
    @pytest.mark.parametrize("folder", ["Pokemon Movies", r"Pokemon\Movies", "Movies"])
    def test_a_lists_number_before_a_film_goes(self, folder: str, name: str):
        result = parsed(rf"D:\Anime\{folder}\{name}")

        assert (result.kind, result.title, result.year, result.episode) == (
            Kind.MOVIE,
            "Pokemon - The First Movie",
            1998,
            None,
        )

    @pytest.mark.parametrize("folder", [r"Pokemon\Specials", r"Pokemon\Season 00", "Pokemon"])
    def test_a_number_before_the_movie_is_the_films_wherever_it_is(self, folder: str):
        result = parsed(rf"D:\Anime\{folder}\Pokemon 3 - The Movie (2000).mkv")

        assert (result.kind, result.title, result.year, result.episode) == (
            Kind.MOVIE,
            "Pokemon 3 - The Movie",
            2000,
            None,
        )
        fifth = parsed(rf"D:\Anime\{folder}\Pokemon - 05 - The Movie.mkv")
        assert (fifth.kind is Kind.MOVIE, fifth.episode) == (False, 5)

    @pytest.mark.parametrize(
        ("name", "title"),
        [
            ("Pokemon - The First Movie (1998)", "Pokemon - The First Movie"),
            ("Pokemon Movie 03 - Spell of the Unown", "Pokemon: Spell of the Unown"),
            # It says which film it is, and that's no special's own name.
            ("The Movie 2000", "Pokemon The Movie 2000"),
            ("The Movie 2000 (1999)", "Pokemon The Movie 2000"),
            ("Pokemon The Movie 2000 (1999)", "Pokemon The Movie 2000"),
            ("Movie 1", "Pokemon Movie 1"),
        ],
    )
    def test_a_film_kept_with_its_shows_specials_is_a_film(self, name: str, title: str):
        result = parsed(rf"D:\Anime\Pokemon\Specials\{name}.mkv")

        assert (result.kind, result.title, result.episode) == (Kind.MOVIE, title, None)
        # A special about one, or whose own name has the word, is a special.
        special = parsed(r"D:\Anime\Pokemon\Specials\Pokemon Movie Special.mkv")
        named = parsed(r"D:\Anime\Pokemon\Specials\Movie Night With Pikachu.mkv")
        assert (special.kind, named.kind) == (Kind.SPECIAL, Kind.SPECIAL)

    def test_a_number_and_a_name_with_no_dash_between(self):
        result = parsed(r"D:\Anime\Movies\Pokemon Movie 02 The Power of One.mkv")

        assert (result.kind, result.title) == (Kind.MOVIE, "Pokemon Movie 2 The Power of One")
        assert set(result.aka) == {"Pokemon: The Power of One", "Pokemon Movie 2"}

    @pytest.mark.parametrize(
        "name",
        [
            "Movie 01 - Mewtwo Strikes Back.mkv",
            "M01 - Mewtwo Strikes Back.mkv",
            "01 - Mewtwo Strikes Back.mkv",
        ],
    )
    @pytest.mark.parametrize("folder", ["Pokemon Movies", r"Pokemon\Movies"])
    def test_a_films_own_name_in_a_shows_folder_of_films(self, folder: str, name: str):
        # The folders' show is another way it reads, and only that: they needn't name one.
        result = parsed(rf"D:\Anime\{folder}\{name}")

        assert (result.kind, result.title) == (Kind.MOVIE, "Mewtwo Strikes Back")
        assert "Pokemon: Mewtwo Strikes Back" in result.aka

    @pytest.mark.parametrize("folder", [r"Pokemon\Movies", "Pokemon Movies", "Pokemon"])
    @pytest.mark.parametrize(
        ("name", "title"),
        [
            ("Movie 1.mkv", "Pokemon Movie 1"),
            ("1 - The First Movie.mkv", "Pokemon The First Movie"),
            ("The First Movie.mkv", "Pokemon The First Movie"),
            ("Movie 02 - The Movie 2000.mkv", "Pokemon The Movie 2000"),
            ("3 - The Movie.mkv", "Pokemon 3 - The Movie"),  # its own number, and no list's
        ],
    )
    def test_a_film_told_only_by_its_place_among_a_shows_bears_the_shows_name(
        self, folder: str, name: str, title: str
    ):
        result = parsed(rf"D:\Anime\{folder}\{name}")

        assert (result.kind, result.title, result.episode) == (Kind.MOVIE, title, None)

    @pytest.mark.parametrize(
        "folder",
        [
            r"Movies\Pokemon 3 (2000)",
            r"Movies\Pokemon 3",
            r"Movies\Pokemon\Pokemon 3 (2000)",
            r"Pokemon\Movies\Pokemon 3 (2000)",
            r"Pokemon\Pokemon 3 (2000)",
            "Pokemon 3 (2000)",
        ],
    )
    @pytest.mark.parametrize(
        "name",
        [
            "Pokemon 3.mkv",
            "Pokemon 3 [1080p].mkv",
            "[Group] Pokemon 3 [1080p].mkv",
            "Pokemon.3.1080p.BluRay.x264-GRP.mkv",
        ],
    )
    def test_a_film_named_as_the_folder_its_in_keeps_its_number(self, folder: str, name: str):
        result = parsed(rf"D:\Anime\{folder}\{name}")

        assert (result.kind, result.title, result.episode) == (Kind.MOVIE, "Pokemon 3", None)
        assert result.year == (2000 if "2000" in folder else None)

    @pytest.mark.parametrize("name", ["Pokemon 2000.mkv", "Pokemon.2000.1080p.BluRay.x264.mkv"])
    def test_a_film_with_a_year_in_its_name_is_from_the_one_its_folder_gives(self, name: str):
        result = parsed(rf"D:\Anime\Movies\Pokemon 2000 (1999)\{name}")

        assert (result.kind, result.title, result.year) == (Kind.MOVIE, "Pokemon 2000", 1999)

    @pytest.mark.parametrize(
        ("name", "title"),
        [
            ("Pokemon 2.mkv", "Pokemon 2"),
            ("Pokemon - 02.mkv", "Pokemon Movie 2"),
            ("Pokemon 02.mkv", "Pokemon Movie 2"),
            ("2.mkv", "Pokemon Movie 2"),
            ("02 - The Power of One.mkv", "The Power of One"),
            ("2. The Power of One.mkv", "The Power of One"),
        ],
    )
    @pytest.mark.parametrize(
        "folder", [r"Movies\Pokemon", r"Movies\Anime\Pokemon", r"Movies\Pokemon Collection"]
    )
    def test_a_number_among_a_librarys_films_is_a_films(self, folder: str, name: str, title: str):
        path = PureWindowsPath(rf"D:\Anime\{folder}\{name}")

        for minutes in (81.0, None):
            result = parse_name(path, minutes)
            assert (result.kind, result.title, result.episode) == (Kind.MOVIE, title, None)
            assert result.folder_title == "Pokemon"
        # A series kept among them has its numbers.
        assert (parse_name(path, 24.0).kind, parse_name(path, 24.0).episode) == (Kind.EPISODE, 2)

    def test_a_series_kept_among_a_librarys_films_stays_one(self):
        coded = parsed(r"D:\Anime\Movies\Pokemon\Pokemon - S01E02.mkv")
        seasons = parsed(r"D:\Anime\Movies\Pokemon\Season 1\02 - Pokemon Emergency!.mkv")
        shows = parsed(r"D:\Movies\TV Shows\Pokemon\Pokemon - 02.mkv")
        loose = parsed(r"D:\Movies\TV Shows\Pokemon - 02.mkv")
        assert (loose.kind, loose.episode) == (Kind.EPISODE, 2)

        assert [each.kind for each in (coded, seasons, shows)] == [Kind.EPISODE] * 3

    @pytest.mark.parametrize("folder", [r"Pokemon\Movies", "Pokemon Movies"])
    def test_a_shows_film_with_only_a_number_is_asked_for_by_it(self, folder: str):
        result = parsed(rf"D:\Anime\{folder}\03.mkv")

        assert (result.kind, result.title, result.inside) == (
            Kind.MOVIE,
            "Pokemon Movie 3",
            "Pokemon",
        )

    def test_a_trilogys_films_are_films(self):
        result = parsed(r"D:\Anime\Kizumonogatari Trilogy\Kizumonogatari 2.mkv")

        assert (result.kind, result.title) == (Kind.MOVIE, "Kizumonogatari 2")

    def test_a_films_own_number_after_an_m_stays_in_a_librarys_folder_of_films(self):
        assert parsed(r"D:\Anime\Movies\M3 - The Dark Metal.mkv").title == "M3 - The Dark Metal"
        assert parsed(r"D:\Anime\Movies\Pokemon\M03 - Spell of the Unown.mkv").title == (
            "Spell of the Unown"
        )

    @pytest.mark.parametrize(
        ("path", "title", "year", "ripped"),
        [
            (r"Movies\Pokemon Heroes (2002)\Pokemon Heroes_t00.mkv", "Pokemon Heroes", 2002, 0),
            (r"Movies\Pokemon Heroes (2002)\POKEMON_HEROES_t01.mkv", "Pokemon Heroes", 2002, 1),
            (r"Movies\Pokemon 3 (2000)\Pokemon 3_t02.mkv", "Pokemon 3", 2000, 2),
            (r"Rips\Pokemon Heroes_t00.mkv", "Pokemon Heroes", None, 0),
            (r"Movies\Akira (1988)\title_t00.mkv", "title", None, 0),
        ],
    )
    def test_a_disc_rippers_count_after_a_films_name_is_no_part_of_it(
        self, path: str, title: str, year: int | None, ripped: int
    ):
        result = parsed(rf"D:\Anime\{path}")

        assert (result.kind, result.title, result.year) == (Kind.MOVIE, title, year)
        assert result.ripped == ripped

    @pytest.mark.parametrize(
        "name",
        [
            "Cowboy Bebop Disc 1_t03.mkv",
            "Cowboy Bebop Disc 1.mkv",
            "Cowboy Bebop - Disk 2.mkv",
            "Cowboy Bebop DVD 1.mkv",
            "Cowboy Bebop - DVD2.mkv",
            "Cowboy Bebop CD 1.mkv",
            "DVD 1.mkv",
            "Disc 2.mkv",
            "CD 2.mkv",
        ],
    )
    def test_the_disc_an_episode_is_from_isnt_its_number(self, name: str):
        # Every title of the disc would be the first episode, and all but one copies of it.
        result = parsed(rf"D:\Anime\Cowboy Bebop\Season 1\{name}")

        assert (result.kind, result.episode, result.ripped) == (Kind.EPISODE, None, None)

    @pytest.mark.parametrize(
        "name",
        [
            "(1998) Mewtwo Strikes Back.mkv",
            "[1998] Mewtwo Strikes Back.mkv",
            "1998 - Mewtwo Strikes Back.mkv",
            "1998 - Mewtwo Strikes Back [1080p].mkv",
        ],
    )
    @pytest.mark.parametrize("folder", ["Pokemon Movies", r"Pokemon\Movies", "Pokemon"])
    def test_a_film_listed_by_its_year(self, folder: str, name: str):
        result = parsed(rf"D:\Anime\{folder}\{name}")

        assert (result.kind, result.title, result.year, result.episode) == (
            Kind.MOVIE,
            "Mewtwo Strikes Back",
            1998,
            None,
        )

    def test_a_title_that_starts_with_a_year_reads_both_ways(self):
        assert "2001 - A Space Odyssey" in parsed(r"D:\Movies\2001 - A Space Odyssey.mkv").aka
        dated = parsed(r"D:\Movies\2001 - A Space Odyssey (1968).mkv")
        assert (dated.title, dated.year) == ("2001 - A Space Odyssey", 1968)

    @pytest.mark.parametrize(
        "folder",
        [
            r"Pokemon\Movies\Mewtwo Strikes Back (1998)",
            r"Pokemon\Movies\1 - Mewtwo Strikes Back (1998)",
            r"Pokemon Movies\01 - Mewtwo Strikes Back (1998)",
            r"Pokemon\Mewtwo Strikes Back (1998)",
        ],
    )
    @pytest.mark.parametrize("name", ["Mewtwo Strikes Back.mkv", "Mewtwo Strikes Back (1998).mkv"])
    def test_a_films_own_folder_in_its_shows(self, folder: str, name: str):
        result = parsed(rf"D:\Anime\{folder}\{name}")

        assert (result.kind, result.title, result.year) == (
            Kind.MOVIE,
            "Mewtwo Strikes Back",
            1998,
        )
        assert "Pokemon: Mewtwo Strikes Back" in result.aka

    @pytest.mark.parametrize("name", ["12 Kingdoms.mkv", "009 Re-Cyborg (2012).mkv"])
    def test_a_films_name_that_starts_with_a_number_keeps_it(self, name: str):
        result = parsed(rf"D:\Anime\Movies\{name}")

        assert result.title == name.removesuffix(".mkv").removesuffix(" (2012)")

    @pytest.mark.parametrize(
        ("folder", "name"),
        [
            ("Pokemon Movies", "Pokemon Movie 03.mkv"),
            ("Pokemon Movies", "Pokemon - Movie 3.mkv"),
            ("Pokemon", "Pokemon Movie 3.mkv"),
        ],
    )
    def test_a_film_with_only_a_number_is_no_episode(self, folder: str, name: str):
        result = parsed(rf"D:\Anime\{folder}\{name}")

        assert result.kind is Kind.MOVIE
        assert normalize(result.title or "") == "pokemon movie 3"

    def test_a_number_after_a_films_title_in_a_folder_of_films_is_its_own(self):
        result = parsed(r"D:\Anime\Movies\Kizumonogatari 2.mkv")

        assert (result.kind, result.title, result.episode) == (Kind.MOVIE, "Kizumonogatari 2", None)

    def test_an_episode_kept_in_a_folder_of_films_is_an_episode(self):
        result = parsed(r"D:\Anime\Movies\Cowboy Bebop - 05.mkv")

        assert (result.kind, result.title, result.episode) == (Kind.EPISODE, "Cowboy Bebop", 5)

    @pytest.mark.parametrize(
        "name", ["Pokemon Movie Night - 05.mkv", "Pokemon Movie Night 05 [1080p].mkv"]
    )
    def test_a_shows_name_with_movie_in_it_is_a_shows(self, name: str):
        result = parsed(rf"D:\Anime\{name}")

        assert (result.kind, result.title, result.episode) == (
            Kind.EPISODE,
            "Pokemon Movie Night",
            5,
        )

    @pytest.mark.parametrize(
        ("name", "title"),
        [
            ("Akira (1988)-trailer.mkv", "Akira"),
            ("Akira.1988.1080p.BluRay.x264-GRP-sample.mkv", "Akira"),
            ("Cowboy.Bebop.S01E05.1080p.BluRay.x264-GRP-sample.mkv", "Cowboy Bebop"),
            ("cowboy.bebop.s01e05-sample.mkv", "cowboy bebop"),
        ],
    )
    def test_a_releases_sample_or_trailer_is_an_extra_never_a_copy(self, name: str, title: str):
        result = parsed(rf"D:\Anime\{name}")

        assert (result.kind, result.title) == (Kind.EXTRA, title)
        assert parsed(rf"D:\Anime\Akira\Sample\{name}").kind is Kind.EXTRA

    def test_an_episodes_own_title_can_end_in_sample(self):
        result = parsed(r"D:\Anime\Pokemon\Season 1\Pokemon - S01E05 - Blood Sample.mkv")

        assert (result.kind, result.episode_title) == (Kind.EPISODE, "Blood Sample")

    def test_an_episode_whose_title_has_movie_in_it_is_an_episode(self):
        result = parsed(r"D:\Anime\Cowboy Bebop\Cowboy Bebop - 12 - Movie Night.mkv")

        assert (result.kind, result.episode, result.episode_title) == (
            Kind.EPISODE,
            12,
            "Movie Night",
        )

    @pytest.mark.parametrize(
        ("path", "part"),
        [
            (r"Pokemon\Orange Islands\Pokemon - 05.mkv", "Orange Islands"),
            (r"Pokemon\Pokemon Orange Islands\Pokemon - 05.mkv", "Orange Islands"),
            (r"Pokemon\Pokemon 02\Pokemon - 05.mkv", "02"),
            (r"Pokemon\02\Pokemon - 05.mkv", "02"),
            (r"Pokemon\Orange Islands\Digimon - 05.mkv", None),  # another show's file
        ],
    )
    def test_a_file_named_for_its_show_is_of_the_part_its_folder_is_named_for(
        self, path: str, part: str | None
    ):
        result = parsed(rf"D:\Anime\{path}")

        assert (result.kind, result.episode, result.season_name) == (Kind.EPISODE, 5, part)
        assert result.inside == (None if part else "Pokemon")

    @pytest.mark.parametrize(
        ("folder", "part"),
        [
            ("Pokemon Orange Islands", "Orange Islands"),
            ("Pokemon - Orange Islands (1999) [480p]", "Orange Islands"),
            ("Pokemon 2", "2"),
            ("Pokemon XY English Dub", "XY"),
            ("Pokemon", None),
            ("Pokemon (1997)", None),
            ("Pokemon English Dub", None),
            ("Pokemon TV Series", None),
            ("Pokemon The Complete Series", None),
            ("Pokemon All Episodes", None),
            ("Pokemon Full Series 720", None),
            ("Orange Islands", None),  # it may be anything: the show's list tells
        ],
    )
    def test_a_folder_on_its_own_named_for_a_part_of_its_files_show(
        self, folder: str, part: str | None
    ):
        result = parsed(rf"D:\Anime\{folder}\Pokemon - 05.mkv")

        assert (result.kind, result.episode, result.season_name) == (Kind.EPISODE, 5, part)
        assert result.best_title == "Pokemon"

    @pytest.mark.parametrize("folder", ["TV Series", "All Episodes", "The Complete Series"])
    def test_a_folder_of_the_whole_show_is_no_part_of_it(self, folder: str):
        for name in ("Pokemon - 05", "05"):
            result = parsed(rf"D:\Anime\Pokemon\{folder}\{name}.mkv")

            assert (result.best_title, result.episode) == ("Pokemon", 5)
            assert (result.season_name, result.inside) == (None, None)

    @pytest.mark.parametrize(
        ("path", "episode", "title"),
        [
            # A number that could be a year, and one with commas.
            (r"Season 19\1902 - Love Strikes!.mkv", 1902, "Love Strikes!"),
            (r"Season 21\10,000,000 Reasons to Fight!.mkv", None, "10,000,000 Reasons to Fight!"),
            (
                r"Season 21\Pokemon - S21E11 - 10,000,000 Reasons to Fight!.mkv",
                11,
                "10,000,000 Reasons to Fight!",
            ),
            # Words an opening's or an ending's name has.
            (r"Season 04\A Sappy Ending.mkv", None, "A Sappy Ending"),
        ],
    )
    def test_an_episodes_own_title_is_read_whole(self, path: str, episode: int | None, title: str):
        result = parsed(rf"D:\Anime\Pokemon\{path}")

        assert (result.kind, result.episode, result.episode_title) == (
            Kind.EPISODE,
            episode,
            title,
        )

    @pytest.mark.parametrize("name", ["Ending 2.mkv", "First Ending.mkv", "Pokemon - Ending.mkv"])
    def test_an_ending_in_a_seasons_folder_is_an_extra(self, name: str):
        assert parsed(rf"D:\Anime\Pokemon\Season 04\{name}").kind is Kind.EXTRA

    def test_a_film_keeps_the_commas_in_its_number(self):
        result = parsed(r"D:\Anime\Movies\20,000 Leagues Under the Sea (1995).mkv")

        assert (result.kind, result.title) == (Kind.MOVIE, "20,000 Leagues Under the Sea")


class TestCountedByWindows:
    """Files Windows renamed together: "Quiet Hours (1)", "Quiet Hours (2)" and on."""

    @pytest.mark.parametrize(
        "name",
        [
            "Quiet Hours ({})",
            "Season 1 ({})",
            "Quiet Hours Season 1 ({})",
            "Quiet Hours - Season 1 ({})",
            "S01 ({})",
        ],
    )
    @pytest.mark.parametrize("number", [1, 2, 14])
    def test_in_a_seasons_folder_the_count_is_the_episode(self, name: str, number: int):
        result = parsed(rf"D:\Videos\Quiet Hours\Season 1\{name.format(number)}.mkv")

        assert (result.kind, result.best_title) == (Kind.EPISODE, "Quiet Hours")
        assert (result.episode, result.folder_season) == (number, 1)
        assert not result.is_copy

    def test_in_a_shows_folder_only_files_shorter_than_a_film_are_counted(self):
        path = PureWindowsPath(r"D:\Videos\Quiet Hours\Quiet Hours (2).mkv")

        episode, film, unknown = (parse_name(path, minutes) for minutes in (45, 104, None))

        assert (episode.kind, episode.episode, episode.is_copy) == (Kind.EPISODE, 2, False)
        assert (film.kind, film.episode, film.is_copy) == (Kind.MOVIE, None, True)
        assert (unknown.kind, unknown.is_copy) == (Kind.MOVIE, True)

    @pytest.mark.parametrize("number", [1, 2])
    def test_after_an_episode_or_a_film_its_a_copys(self, number: int):
        episode = parsed(rf"D:\Videos\Quiet Hours\Season 1\Quiet Hours - S01E05 ({number}).mkv")
        film = parsed(rf"D:\Videos\Movies\Paper Kites ({number}).mkv")

        assert (episode.episode, episode.is_copy) == (5, True)
        assert (film.kind, film.title, film.is_copy) == (Kind.MOVIE, "Paper Kites", True)


class TestNumbersBesideATitle:
    """An episode's number written close to its title, or beside another number."""

    @pytest.mark.parametrize(
        ("name", "number", "title"),
        [
            ("01-The Night Train", 1, "The Night Train"),
            ("E12-The Night Train", 12, "The Night Train"),
            ("Episode 3-The Night Train", 3, "The Night Train"),
            ("01 Episode 1", 1, "Episode 1"),
            ("01_Episode_1", 1, "Episode 1"),
            ("15 The Long Crossing 1", 15, "The Long Crossing 1"),
            ("15_The_Long_Crossing_1", 15, "The Long Crossing 1"),
        ],
    )
    def test_it_is_the_episodes_in_a_seasons_folder(self, name: str, number: int, title: str):
        result = parsed(rf"D:\Videos\Quiet Hours\Season 3\{name}.mkv")

        assert (result.kind, result.best_title, result.folder_season) == (
            Kind.EPISODE,
            "Quiet Hours",
            3,
        )
        assert (result.episode, result.episode_title) == (number, title)

    def test_among_films_a_number_and_a_dash_are_the_films_own(self):
        assert parsed(r"D:\Videos\Movies\24-Hour Harbour (2009).mkv").title == "24-Hour Harbour"

    @pytest.mark.parametrize(
        ("name", "number"),
        [
            ("Quiet Hours 101 - Episode 1", 101),
            ("Quiet Hours - 014 - Episode 2", 14),
            ("Season 1\\Quiet Hours - 02 - Episode 2", 2),
            ("Season 1\\Quiet Hours - 12 - Episode 2", 12),
        ],
    )
    def test_the_first_of_two_is_the_files_where_tmdb_has_only_a_number_for_a_title(
        self, name: str, number: int
    ):
        result = parsed(rf"D:\Videos\Quiet Hours\{name}.mkv")

        assert (result.kind, result.title, result.episode) == (Kind.EPISODE, "Quiet Hours", number)

    @pytest.mark.parametrize("number", [1, 2])
    def test_a_storys_part_in_brackets_is_no_episodes_number(self, number: int):
        alone = parsed(rf"D:\Videos\Quiet Hours\Season 3\The Long Crossing ({number}).mkv")
        numbered = parsed(
            rf"D:\Videos\Quiet Hours\Quiet Hours 315 - The Long Crossing ({number}).mkv"
        )

        title = f"The Long Crossing ({number})"
        assert (alone.kind, alone.episode, alone.episode_title) == (Kind.EPISODE, None, title)
        assert (numbered.title, numbered.episode, numbered.episode_title) == (
            "Quiet Hours",
            315,
            title,
        )


class TestSeasonsInWords:
    @pytest.mark.parametrize(
        ("name", "season", "episode", "own"),
        [
            ("Quiet Hours Season Three Episode 4 Low Tide", 3, 4, "Low Tide"),
            ("Quiet Hours - Season Two - Episode Five - Low Tide", 2, 5, "Low Tide"),
            ("Quiet Hours Season Two - 05", 2, 5, None),
            ("Quiet Hours Staffel 2 Folge 5", 2, 5, None),
            ("Quiet Hours - Saison 2 Épisode 5 - Low Tide", 2, 5, "Low Tide"),
            ("Quiet Hours - S01E05 - The First Season", 1, 5, "The First Season"),
        ],
    )
    def test_theyre_read_as_their_numbers(
        self, name: str, season: int, episode: int, own: str | None
    ):
        result = parsed(rf"D:\Videos\{name}.mkv")

        assert (result.kind, result.title) == (Kind.EPISODE, "Quiet Hours")
        assert (result.season, result.episode, result.episode_title) == (season, episode, own)


class TestTwoEpisodesInAFile:
    @pytest.mark.parametrize(
        "name",
        [
            "Quiet Hours 1x01x02",
            "Quiet Hours - 1x01x02 - Low Tide",
            "Episode 1 & 2",
            "Episode 1 and 2",
            "Episodes 1 + 2",
            "Quiet Hours - Episode 1 & 2",
            "Season 1 Episode 1 & 2",
        ],
    )
    def test_both_are_read(self, name: str):
        result = parsed(rf"D:\Videos\Quiet Hours\Season 1\{name}.mkv")

        assert (result.kind, result.best_title) == (Kind.EPISODE, "Quiet Hours")
        assert (result.episode, result.episode_end) == (1, 2)


class TestFilmsOnDiscs:
    """An old rip of a film in several files, in a folder each or named "1 of 2"."""

    @pytest.mark.parametrize(
        "path",
        [
            r"Starfall (2008)\CD2\Starfall",
            r"Starfall (2008)\CD2\Starfall (2008)",
            r"Movies\Starfall (2008)\Disc 2\Starfall",
            r"Starfall (2008)\Disc 2\Starfall (2008)",
            r"Downloads\Starfall.2008.DVDRip.XviD-GRP\CD2\starfall-cd2",
            r"Movies\Starfall (2008) (2 of 2)",
            r"Starfall (2008)\Starfall (2 of 2)",
            r"Movies\Starfall (2008) 2 of 2",
            r"Movies\Starfall (2008)\2 of 2",
            r"Movies\Starfall (2008)\Part 2",
            r"Starfall (2008)\Part 2 of 2",
            r"Starfall (2008)\pt2",
        ],
    )
    def test_each_is_that_piece_of_the_film(self, path: str):
        result = parse_name(PureWindowsPath(rf"D:\Videos\{path}.avi"), 60)

        assert (result.kind, normalize(result.best_title or "")) == (Kind.MOVIE, "starfall")
        assert (result.year, result.piece) == (2008, 2)


class TestSeriesToldInParts:
    """A short series whose episodes are its parts: "1of6", "Part 1"."""

    @pytest.mark.parametrize(
        ("path", "number", "own"),
        [
            ("Quiet.Hours.1of6.The.Frost.Fair.HDTV.x264-GRP", 1, "The Frost Fair"),
            ("Quiet.Hours.03of26.HDTV.x264-GRP", 3, None),
            ("Quiet Hours (2 of 6)", 2, None),
            ("Quiet Hours (2015) (2 of 6)", 2, None),
            ("Quiet Hours - Part 2 of 6 - The Frost Fair", 2, "The Frost Fair"),
            ("Quiet Hours Episode 2 of 6", 2, None),
            ("Quiet Hours - Ep. 2 of 3 - The Frost Fair", 2, "The Frost Fair"),
            (r"Quiet Hours (2015)\2 of 6", 2, None),
            (r"Quiet Hours\2of6 The Frost Fair", 2, "The Frost Fair"),
            (r"Quiet Hours\Season 1\Part 2", 2, "Part 2"),
            (r"Quiet Hours\Season 1\Quiet Hours Part 2", 2, "Part 2"),
            (r"Quiet Hours\Season 1\Part 2 - The Frost Fair", 2, "The Frost Fair"),
        ],
    )
    def test_the_part_is_the_episodes_number(self, path: str, number: int, own: str | None):
        result = parsed(rf"D:\Videos\{path}.mkv")

        assert (result.kind, result.best_title) == (Kind.EPISODE, "Quiet Hours")
        assert (result.episode, result.episode_title, result.piece) == (number, own, None)

    @pytest.mark.parametrize(
        ("path", "kind"),
        [
            (r"Movies\Starfall (2008) (1 of 4)", Kind.MOVIE),
            (r"Movies\Starfall (2008)\1 of 4", Kind.MOVIE),
            (r"Quiet Hours\Specials\The Night Train (1 of 4)", Kind.SPECIAL),
            (r"Quiet Hours\The Night Train Special (1 of 4)", Kind.SPECIAL),
            ("Quiet Hours - S01E05 - The Long Night (1 of 4)", Kind.EPISODE),
            ("Quiet Hours - 05 - The Long Night (1 of 4)", Kind.EPISODE),
        ],
    )
    def test_but_a_films_a_specials_or_an_episodes_is_a_piece_of_it(self, path: str, kind: Kind):
        result = parsed(rf"D:\Videos\{path}.mkv")

        assert (result.kind, result.piece) == (kind, 1)
        assert result.episode != 1

    @pytest.mark.parametrize(
        "name",
        [
            "Northern.Lights.2004.Part.1.720p.WEB-DL.x264-GRP",
            "Northern.Lights.2004.CD1.DVDRip.XviD-GRP",
            "Northern Lights (2004) CD1 [DVDRip]",
        ],
    )
    def test_a_release_says_its_part_before_its_own_words(self, name: str):
        result = parsed(rf"D:\Videos\{name}.mkv")

        assert (result.kind, result.title, result.year) == (Kind.MOVIE, "Northern Lights", 2004)
        assert (result.piece, result.episode) == (1, None)

    @pytest.mark.parametrize(
        "path",
        [
            "[Group] Golden Boy OVA - Part 2 [DVD]",
            "[Group] Golden Boy OVA Part 2 [DVD]",
            "Golden.Boy.OVA.Part.2.DVDRip.x264-GRP",
            r"Golden Boy\OVA\Part 2",
            r"Golden Boy OVA\Golden Boy OVA - Part 2",
        ],
    )
    def test_an_ovas_part_is_a_piece_until_its_known_to_have_as_many(self, path: str):
        result = parsed(rf"D:\Videos\{path}.mkv")

        assert (result.kind, result.best_title) == (Kind.SPECIAL, "Golden Boy")
        assert (result.piece, result.episode) == (2, None)


@pytest.mark.parametrize(
    ("name", "title", "year"),
    [
        ("1995 - 12 Harbours", "12 Harbours", 1995),
        ("2014 - 2046 Miles", "2046 Miles", 2014),
        ("(1995) 12 Harbours", "12 Harbours", 1995),
    ],
)
def test_a_film_listed_by_its_year_may_start_with_a_number(name: str, title: str, year: int):
    result = parsed(rf"D:\Videos\Movies\{name}.mkv")

    assert (result.kind, result.title, result.year) == (Kind.MOVIE, title, year)


class TestSpecialsByTheirOwnNames:
    """A special called by a name of its own that ends with the word."""

    @pytest.mark.parametrize(
        ("name", "title", "whole"),
        [
            ("Winter Vacation Special", "Winter Vacation", "Winter Vacation Special"),
            ("Winter Vacation Special (2000)", "Winter Vacation", "Winter Vacation Special"),
            ("Mewtwo.Returns.Special.720p.WEB-DL.x264-GRP", "Mewtwo Returns", None),
            ("Mega Evolution Special 2", "Mega Evolution", "Mega Evolution Special 2"),
        ],
    )
    def test_all_of_a_name_that_isnt_its_shows_may_be_the_specials(
        self, name: str, title: str, whole: str | None
    ):
        result = parsed(rf"D:\Anime\Pokemon\{name}.mkv")

        assert (result.kind, result.title) == (Kind.SPECIAL, title)
        assert result.aka == (whole or f"{title} Special",)

    def test_after_its_shows_name_the_rest_is_its_own(self):
        result = parsed(r"D:\Anime\Pokemon\Pokemon Special.mkv")

        assert (result.kind, result.title, result.aka) == (Kind.SPECIAL, "Pokemon", ())

    @pytest.mark.parametrize(
        "name",
        [
            "2000 Winter Vacation Special",
            "2000 - Winter Vacation Special",
            "Pokemon 2000 Winter Vacation Special",
            "Pokemon - 2000 Winter Vacation Special",
            "Pokemon.2000.Winter.Vacation.Special.480p.DVDRip.x264-GRP",
        ],
    )
    def test_the_year_before_a_specials_name_is_its_own(self, name: str):
        result = parsed(rf"D:\Anime\Pokemon\{name}.mkv")

        assert (result.episode, result.year or result.dated) == (None, 2000)
        assert "Winter Vacation" in f"{result.title} {result.episode_title}"

    @pytest.mark.parametrize(
        "name",
        [
            "Pokemon Special - Mewtwo Returns (2000)",
            "Pokemon - Special 05 (2000)",
            "Pokemon - Special (2000)",
        ],
    )
    def test_a_year_after_it_is_the_specials_own(self, name: str):
        result = parsed(rf"D:\Anime\Pokemon\{name}.mkv")

        assert (result.kind, result.title) == (Kind.SPECIAL, "Pokemon")
        assert (result.year, result.dated) == (None, 2000)

    @pytest.mark.parametrize(
        "path",
        [r"Specials\2000", r"Specials\2000 Special", r"TV Specials\2000"],
    )
    def test_a_year_is_no_number_of_a_special(self, path: str):
        result = parsed(rf"D:\Anime\Pokemon (1997)\{path}.mkv")

        assert (result.kind, result.best_title) == (Kind.SPECIAL, "Pokemon")
        assert (result.episode, result.year, result.dated) == (None, 1997, 2000)

    @pytest.mark.parametrize(
        "name",
        [
            "Mewtwo Returns Special - Part 2",
            "Mewtwo Returns Special Part 2",
            "Mewtwo.Returns.Special.Part.2.480p.WEB-DL.x264-GRP",
        ],
    )
    def test_a_piece_of_one_is_that_special_in_part(self, name: str):
        result = parsed(rf"D:\Anime\Pokemon\{name}.mkv")

        assert (result.kind, result.episode, result.piece) == (Kind.SPECIAL, None, 2)
        assert result.aka == ("Mewtwo Returns Special - Part 2",)

    @pytest.mark.parametrize(
        "name",
        [
            "Pokemon - Mewtwo Returns (TV Special)",
            "Pokemon - Mewtwo Returns (Special) [1080p]",
            "Pokemon - Mewtwo Returns [TV Special]",
            "Pokemon - Mewtwo Returns (2000) (TV Special)",
            "Pokemon - Mewtwo Returns (TV Special) (2000)",
            "Pokemon Mewtwo Returns (Special)",
            "Mewtwo Returns (TV Special) (2000)",
        ],
    )
    def test_the_words_in_brackets_say_the_same(self, name: str):
        result = parsed(rf"D:\Anime\Pokemon\{name}.mkv")

        assert (result.kind, result.year) == (Kind.SPECIAL, None)
        assert result.dated == (2000 if "2000" in name else None)
        assert "Mewtwo Returns Special" in " ".join((result.episode_title or "", *result.aka))

    @pytest.mark.parametrize(
        ("name", "number", "own"),
        [
            ("Pokemon TV Special - Mewtwo Returns", None, "Mewtwo Returns"),
            ("Pokemon - TV Special 2 - Mewtwo Returns", 2, "Mewtwo Returns"),
            ("TV Special 02 - Mewtwo Returns", 2, "Mewtwo Returns"),
            ("Pokemon TV Special 02", 2, None),
        ],
    )
    def test_so_do_those_with_tv(self, name: str, number: int | None, own: str | None):
        result = parsed(rf"D:\Anime\Pokemon\{name}.mkv")

        assert (result.kind, result.best_title) == (Kind.SPECIAL, "Pokemon")
        assert (result.episode, result.episode_title, result.aka) == (number, own, ())


class TestPastItsYear:
    """A name that goes on after the year its title ends with, in brackets."""

    @pytest.mark.parametrize(
        ("path", "kind", "own"),
        [
            (r"Pokemon (1997) - Mewtwo Returns", Kind.MOVIE, "Mewtwo Returns"),
            (r"Specials\Pokemon (1997) - Mewtwo Returns", Kind.SPECIAL, "Mewtwo Returns"),
            (r"Specials\Pokemon (1997) Mewtwo Returns", Kind.SPECIAL, "Mewtwo Returns"),
            (r"Season 1\Pokemon (1997) - Pokemon Emergency", Kind.EPISODE, "Pokemon Emergency"),
            (
                r"Season 1\Pokemon.(1997).Bye.Bye.Butterfree.480p",
                Kind.EPISODE,
                "Bye Bye Butterfree",
            ),
            (r"Pokemon (1997) Special - Mewtwo Returns", Kind.SPECIAL, "Mewtwo Returns"),
            (r"Pokemon (1997) - Special - Mewtwo Returns", Kind.SPECIAL, "Mewtwo Returns"),
        ],
    )
    def test_the_rest_is_its_own_title(self, path: str, kind: Kind, own: str):
        result = parsed(rf"D:\Anime\Pokemon (1997)\{path}.mkv")

        assert (result.kind, result.best_title, result.year) == (kind, "Pokemon", 1997)
        assert result.episode_title == own

    @pytest.mark.parametrize(
        ("path", "own", "number"),
        [
            ("Pokemon (1997) - Mega Evolution Special 2", "Mega Evolution Special 2", 2),
            ("Pokemon (1997) Mega Evolution Special 2", "Mega Evolution Special 2", 2),
            ("Pokemon (1997) - Winter Vacation Special", "Winter Vacation Special", None),
            ("[Group] Pokemon (1997) - Winter Special [480p]", "Winter Special", None),
            (r"Pokemon (1997)\Pokemon (1997) - Winter Vacation OVA", "Winter Vacation OVA", None),
            (r"Specials\Pokemon (1997) - Mega Evolution Special 2", "Mega Evolution Special 2", 2),
            ("Pokemon (1997) - Mega Evolution Special II", "Mega Evolution Special II", None),
            ("Pokemon (1997) - Special 2", None, 2),
            ("Pokemon (1997) - OVA 2", None, 2),
        ],
    )
    def test_a_specials_number_is_its_own_too(self, path: str, own: str | None, number: int | None):
        result = parsed(rf"D:\Anime\{path}.mkv")

        assert (result.kind, result.year) == (Kind.SPECIAL, 1997)
        assert (result.episode_title, result.episode) == (own, number)
        assert result.best_title == "Pokemon"

    def test_a_specials_own_year_is_another(self):
        name = "Pokemon (1997) - Special - Mewtwo Returns (2000)"

        result = parsed(rf"D:\Anime\Pokemon (1997)\{name}.mkv")

        assert (result.year, result.dated) == (1997, 2000)
        assert (result.title, result.episode_title) == ("Pokemon", "Mewtwo Returns")

    @pytest.mark.parametrize(
        "rest", ["- 1080p", "[1080p BluRay]", "- pt1", "CD2", "- Director's Cut", "- Remux-GRP"]
    )
    def test_a_releases_words_are_no_title(self, rest: str):
        result = parsed(rf"D:\Anime\Akira (1988)\Akira (1988) {rest}.mkv")

        assert (result.kind, result.title, result.year) == (Kind.MOVIE, "Akira", 1988)
        assert result.episode_title is None


class TestExtrasByTheirKindAlone:
    """Extras called by what they are and no more, in a season's folder or a film's own."""

    @pytest.mark.parametrize(
        "path",
        [
            r"Akira (1988)\Trailer.mkv",
            r"Akira (1988)\trailer 2.mkv",
            r"Akira (1988)\Behind the Scenes.mkv",
            r"Akira (1988)\Commentary.mkv",
            r"Toradora!\Season 01\Trailer 2.mkv",
            r"Toradora!\Season 01\Teaser.mkv",
            r"Toradora!\Season 01\Bonus 1.mkv",
            r"Toradora!\Season 01\Menu 1.mkv",
            r"Toradora!\Season 01\CM 02.mkv",
            r"Toradora!\Season 01\Interview 1.mkv",
            r"Toradora!\Specials\Trailer 2.mkv",
        ],
    )
    def test_theyre_extras(self, path: str):
        assert parsed(rf"D:\Anime\{path}").kind is Kind.EXTRA

    @pytest.mark.parametrize(
        ("path", "kind"),
        [
            (r"Interview (2007)\Interview.mkv", Kind.MOVIE),  # the film's own name
            (r"Extras (2005)\Season 1\Extras 02.mkv", Kind.EPISODE),  # and a show's
            (r"Movies\Comedy\Interview.mkv", Kind.MOVIE),  # a library's folder says nothing
            (r"Toradora!\Season 1\05 - Interview.mkv", Kind.EPISODE),
            (r"Toradora!\Season 1\Interview - S01E05.mkv", Kind.EPISODE),
            (r"Toradora!\Season 1\The Interview.mkv", Kind.EPISODE),
            (r"Toradora!\Specials\Making Of.mkv", Kind.SPECIAL),  # its show may list it
            (r"Toradora!\Specials\Deleted Scenes.mkv", Kind.SPECIAL),
        ],
    )
    def test_but_not_a_film_or_an_episode_called_so(self, path: str, kind: Kind):
        assert parsed(rf"D:\Anime\{path}").kind is kind


class TestNamesThatMislead:
    """Numbers and words that say one thing in most names, and another in these."""

    @pytest.mark.parametrize(
        ("path", "kind", "title", "number", "own"),
        [
            # A number a title starts with, and no episode's.
            (r"5 Centimeters per Second", Kind.MOVIE, "5 Centimeters per Second", None, None),
            # A show's own number, and one that's a year.
            (r"Mob Psycho 100\Mob Psycho 100 - Episode 5", Kind.EPISODE, "Mob Psycho 100", 5, None),
            (r"2019 - 05", Kind.EPISODE, "2019", 5, None),
            # An extra's word at the end of an episode's title, after the show's, or alone.
            (r"Toradora!\Season 1\A Sappy Ending", Kind.EPISODE, None, None, "A Sappy Ending"),
            (r"Toradora!\Season 1\Toradora Ending", Kind.EXTRA, "Toradora", None, None),
            (r"Toradora!\12 - Preview", Kind.EXTRA, None, 12, None),
            # Special first, with no show to say whose it is.
            (r"Special - Mewtwo Returns", Kind.SPECIAL, "Mewtwo Returns", None, None),
            # The word for an episode, and nothing more.
            (r"Toradora!\Episode", Kind.MOVIE, None, None, None),
        ],
    )
    def test_theyre_read_as_theyre_meant(
        self, path: str, kind: Kind, title: str | None, number: int | None, own: str | None
    ):
        result = parsed(rf"D:\Anime\{path}.mkv")

        assert (result.kind, result.title) == (kind, title)
        assert (result.episode, result.episode_title) == (number, own)

    def test_a_film_counted_in_its_series_keeps_its_own_name(self):
        result = parsed(r"D:\Anime\Pokemon Movies\Pokemon - 03 - Spell of the Unown.mkv")

        assert (result.title, result.series) == ("Pokemon: Spell of the Unown", "Pokemon")
        assert result.kind is Kind.MOVIE
