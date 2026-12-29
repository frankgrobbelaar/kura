"""Which anime a file is: grouping files, scoring AniList's entries, picking TMDB's show."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path, PureWindowsPath

import pytest

from kura.core.catalog import Anime, Hit, TitleKind, anime_list, hits
from kura.core.identify import (
    SURE,
    WORTH_SHOWING,
    FileFacts,
    Group,
    a_part_of,
    as_a_shows,
    as_season,
    base_title,
    by_its_folder,
    films_of,
    gives_both,
    group_files,
    guesses,
    merged,
    names_on_anilist,
    normalize,
    of_shows,
    pick_hit,
    respelled,
    searches,
    season_words,
    similarity,
    spelled_out,
    sure_of,
    through_tmdb,
    tmdb_alone,
    tmdb_fit,
    unless_parts,
)
from kura.core.names import Kind, parse_name
from tests.tmdb_data import movie_search, tv_search

ANILIST = Path(__file__).parent.parent / "data" / "anilist"


def entries(name: str) -> list[Anime]:
    return anime_list(json.loads((ANILIST / f"{name}.json").read_text(encoding="utf-8")))


def facts(path: str, minutes: float | None = 24.0, number: int = 0) -> FileFacts:
    where = PureWindowsPath(path)
    return FileFacts(number, where, parse_name(where), minutes)


def test_files_named_alike_are_looked_up_together():
    found = group_files(
        [
            facts(r"D:\Anime\Dragon Ball Z\Dragon Ball Z - 001.mkv", number=1),
            facts(r"D:\Anime\Dragon Ball Z\Dragon Ball Z - 002.mkv", number=2),
            facts(r"D:\Anime\Downloads\[Group] Cowboy Bebop - 05 [480p].mkv", number=3),
        ]
    )

    assert [(g.query, [f.id for f in g.files]) for g in found] == [
        ("Cowboy Bebop", [3]),
        ("Dragon Ball Z", [1, 2]),
    ]


def test_a_bare_episode_takes_its_show_from_the_folder():
    [group] = group_files([facts(r"D:\Anime\Trigun (1998)\Season 01\05.mkv")])

    assert (group.query, group.year) == ("Trigun", 1998)


def test_films_are_looked_up_apart_from_episodes():
    found = group_files(
        [
            facts(r"D:\Anime\Cowboy Bebop\Cowboy Bebop - 01.mkv"),
            facts(r"D:\Anime\Cowboy Bebop\Cowboy Bebop - Movie.mkv", minutes=115),
        ]
    )

    assert [(g.query, g.movie) for g in found] == [
        ("Cowboy Bebop", False),
        ("Cowboy Bebop", True),
    ]


def test_a_series_and_its_remake_are_looked_up_apart_by_their_years():
    found = group_files(
        [
            facts(r"D:\Anime\Fruits Basket (2001)\Fruits Basket - 01.mkv", number=1),
            facts(r"D:\Anime\Fruits Basket (2019)\Fruits Basket - 01.mkv", number=2),
            facts(r"D:\Anime\Downloads\Fruits.Basket.2019.S01E02.1080p.WEB-DL-GRP.mkv", number=3),
        ]
    )

    assert [(g.query, g.year, [f.id for f in g.files]) for g in found] == [
        ("Fruits Basket", 2001, [1]),
        ("Fruits Basket", 2019, [2, 3]),
    ]


def test_films_of_one_name_and_another_year_are_looked_up_apart():
    found = group_files(
        [
            facts(r"D:\Anime\Movies\Doraemon - Nobita's Dinosaur (1980).mkv", number=1),
            facts(r"D:\Anime\Movies\Doraemon - Nobita's Dinosaur (2006).mkv", number=2),
        ]
    )

    assert [(g.year, [f.id for f in g.files]) for g in found] == [(1980, [1]), (2006, [2])]


def test_a_series_files_without_a_year_go_with_the_one_year_the_others_give():
    first = facts(r"D:\Anime\Fruits Basket (2019)\Season 1\01.mkv", number=1)
    second = facts(r"D:\Anime\Downloads\Fruits.Basket.S02E03.1080p.WEB-DL-GRP.mkv", number=2)
    older = facts(r"D:\Anime\Fruits Basket (2001)\01.mkv", number=3)

    assert [(g.year, len(g.files)) for g in group_files([first, second])] == [(2019, 2)]
    # Beside two years of it, which it is nothing says.
    assert [(g.year, len(g.files)) for g in group_files([first, second, older])] == [
        (None, 1),
        (2001, 1),
        (2019, 1),
    ]


def test_a_year_after_the_episodes_numbers_counts_when_most_of_them_give_it():
    found = {
        name: group_files(
            [facts(rf"D:\Anime\{each}.mkv", number=at) for at, each in enumerate(names)]
        )
        for name, names in {
            "the show's": [f"Fruits Basket - 0{at} (2019)" for at in range(1, 5)],
            "their own": [f"Pokemon - {at} ({at // 40 + 1995})" for at in range(80, 400, 40)],
            "one title's": ["Pokemon - 004", "Pokemon - 005 (1999)", "Pokemon - 006"],
        }.items()
    }

    assert {
        name: [(group.year, group.dated, len(group.files)) for group in groups]
        for name, groups in found.items()
    } == {
        "the show's": [(None, 2019, 4)],
        "their own": [(None, None, 8)],
        "one title's": [(None, None, 3)],
    }


def test_a_year_after_the_numbers_tells_a_remake_and_counts_against_nothing():
    listed = entries("fruits-basket")
    [group] = group_files([facts(r"D:\Anime\Fruits Basket - 05 (2019).mkv")])
    [later] = group_files([facts(r"D:\Anime\Fruits Basket - 05 (2015).mkv")])

    assert guesses(group, listed)[0].anime.year == 2019
    assert "2019 fits" in guesses(group, listed)[0].reasons
    assert not any("not 2015" in reason for g in guesses(later, listed) for reason in g.reasons)


def test_a_tmdb_film_counted_otherwise_is_no_sure_fit():
    [group] = group_files([facts(r"D:\Anime\Movies\Pokemon\Pokemon Movie 15 (2012).mkv", 71)])
    kyurem = shown("Pokémon the Movie: Kyurem vs. the Sword of Justice", year=2012)
    third = shown("Pokémon 3: The Movie", year=2012)
    another = shown("Pokémon the Movie: Genesect and the Legend Awakened", year=2013)

    assert tmdb_fit(group, kyurem, 0) >= SURE
    assert tmdb_fit(group, third, 0) < SURE
    assert tmdb_fit(group, another, 0) < SURE


def test_extras_and_dvd_files_arent_looked_up():
    found = group_files(
        [
            facts(r"D:\Anime\Trigun\Extras\NCOP01.mkv"),
            facts(r"D:\Anime\Old DVDs\VTS_02_1.VOB"),
        ]
    )

    assert found == []


def test_dragon_ball_z_is_sure_and_kai_is_not():
    [group] = group_files(
        [facts(rf"D:\Anime\Dragon Ball Z (1989)\Dragon Ball Z - {n:03}.mkv") for n in (1, 150, 291)]
    )

    found = guesses(group, entries("dragon-ball-z"))

    assert found[0].anime.id == 813
    assert found[0].confidence >= SURE
    assert "Title matches" in found[0].reasons
    kai = next(guess for guess in found if guess.anime.id == 6033)
    assert kai.confidence < SURE
    assert "Only 97 episodes, files go up to 291" in kai.reasons


def test_a_nickname_finds_the_show():
    [group] = group_files([facts(r"D:\Anime\Downloads\[Group] DBZ - 001 [480p].MKV")])

    assert guesses(group, entries("dragon-ball-z"))[0].anime.id == 813


def test_a_film_file_matches_the_film_not_the_series():
    [group] = group_files(
        [facts(r"D:\Anime\Movies\Cowboy Bebop - The Movie (2001).mkv", minutes=115)]
    )

    best = guesses(group, entries("cowboy-bebop"))[0]

    assert best.anime.kind is TitleKind.MOVIE
    assert best.anime.id == 5


PACK = r"F:\Anime\[Anime Time] Boku No Hero Academia (My Hero Academia) (S01-S07+Movies+OVAs) [BD]"


def mha_pack(*numbers: int) -> list[FileFacts]:
    """The owner's own pack: My Hero Academia numbered 1 to 159 straight through its seasons."""
    return [
        facts(
            rf"{PACK}\[Anime Time] My Hero Academia Season 0{1 + (n - 1) // 25}"
            rf"\[Anime Time] My Hero Academia - {n:02}.mkv",
            number=n,
        )
        for n in numbers
    ]


def test_a_show_numbered_straight_through_its_seasons_is_its_first_season_and_those_after():
    # AniList keeps each season apart, but a release numbers the show through all of them.
    [group] = group_files(mha_pack(1, 14, 39, 64, 89, 114, 159))

    found = guesses(group, entries("my-hero-academia"))

    assert found[0].anime.id == 21459  # its first season, whose sequels go on past what's found
    assert found[0].confidence >= SURE
    assert "Its later seasons may hold the rest" in found[0].reasons
    final = next(guess for guess in found if guess.anime.id == 182896)  # the last season
    assert final.confidence < SURE
    assert "Only 11 episodes, files go up to 159" in final.reasons


def test_a_shows_seasons_found_as_far_as_its_files_go_fit_them_together():
    [group] = group_files(mha_pack(1, 30, 60, 88))

    best = guesses(group, entries("my-hero-academia"))[0]

    assert best.anime.id == 21459
    assert "88 episodes with its later seasons fit" in best.reasons
    assert best.confidence >= SURE


MOVIES = r"D:\Anime\DRAGON BALL Z (1989-2019) - The COMPLETE Series\2a. Movies (1989-2018)"
SPECIALS = r"D:\Anime\DRAGON BALL Z (1989-2019) - The COMPLETE Series\3. TV Specials (1990-2013)"


def test_a_remake_doesnt_win_on_its_later_seasons():
    # The 2019 Fruits Basket and its sequels hold 26 episodes too, but the 2001 series is 26 alone.
    found = entries("fruits-basket")
    remake_first = sorted(found, key=lambda entry: entry.id != 105334)
    [group] = group_files(
        [facts(rf"D:\Anime\Fruits Basket\Fruits Basket - {n:02}.mkv", number=n) for n in (1, 26)]
    )

    best = guesses(group, remake_first)[0]

    assert best.anime.id == 120


def test_a_film_named_only_by_its_series_is_none_of_its_films_surely():
    [group] = group_files([facts(r"D:\Anime\Dragon Ball Z\Dragon Ball Z - Movie.mkv", minutes=51)])

    assert group.movie
    assert guesses(group, entries("dragon-ball-z"))[0].confidence < SURE


def test_a_numbered_film_is_matched_by_its_own_name():
    [group] = group_files(
        [
            facts(
                rf"{MOVIES}\Dragon Ball Z - Movie 03 - The Tree of Might (1990 BluRay - 1080p TRI"
                " AUDIO).mkv",
                minutes=61,
            )
        ]
    )

    best = guesses(group, entries("dragon-ball-z-the-tree-of-might"))[0]

    assert (best.anime.id, best.confidence >= SURE) == (896, True)
    assert best.reasons == ("Title matches", "1990 fits", "A film, like the file", "61 min fits")


def test_a_film_is_looked_up_by_its_whole_name_then_by_shorter_ones():
    [group] = group_files(
        [
            facts(
                rf"{MOVIES}\Dragon Ball Z - Movie 16 - DB Super BROLY, MangaUK Version (2018"
                " BluRay - 1080p DUAL Audio).mkv",
                minutes=100,
            )
        ]
    )

    assert searches(group) == [
        "Dragon Ball Z: DB Super BROLY, MangaUK Version",
        "Dragon Ball Z DB Super BROLY",
        "DB Super BROLY, MangaUK Version",
        "DB Super BROLY",
        "Dragon Ball Super BROLY, MangaUK Version",  # "DB" is the series' initials
        "Dragon Ball Super BROLY",
        "Dragon Ball Z - Movie 16 - DB Super BROLY, MangaUK Version",  # as it's written, last
    ]
    assert films_of(group) == "Dragon Ball Z"  # whose films are asked for before, all at once


def test_a_film_named_with_its_series_initials_is_matched_by_them_written_out():
    [group] = group_files(
        [
            facts(
                rf"{MOVIES}\Dragon Ball Z - Movie 16 - DB Super BROLY, MangaUK Version (2018"
                " BluRay - 1080p DUAL Audio).mkv",
                minutes=100,
            )
        ]
    )

    # What AniList finds for "Dragon Ball Super BROLY": it found nothing for "DB Super BROLY".
    best = guesses(group, entries("dragon-ball-super-broly"))[0]

    assert (best.anime.id, best.confidence >= SURE) == (101302, True)
    assert best.reasons[:2] == ("Title matches", "2018 fits")


def test_only_a_series_initials_are_written_out():
    assert spelled_out("DB Super BROLY", "Dragon Ball Z") == "Dragon Ball Super BROLY"
    assert spelled_out("DBZ Kai", "Dragon Ball Z") == "Dragon Ball Z Kai"
    assert spelled_out("Db Super", "Dragon Ball Z") is None  # initials are capitals
    assert spelled_out("OVA Special", "Dragon Ball Z") is None  # not the series'
    assert spelled_out("DBZGT Final", "Dragon Ball Z") is None  # more than the series has


def test_the_same_search_isnt_asked_twice():
    [group] = group_files(
        [
            facts(
                rf"{MOVIES}\Dragon Ball Z - Movie 14b - Battle of Gods, UNCut (2013 BluRay - 1080p"
                " DUAL AUDIO).mkv",
                minutes=105,
            )
        ]
    )

    assert searches(group) == [
        "Dragon Ball Z: Battle of Gods",
        "Battle of Gods",
        "Dragon Ball Z - Movie 14b - Battle of Gods, UNCut",
    ]


def test_a_number_that_gives_its_season_too_is_the_episodes_in_it():
    def longest(path: str) -> int | None:
        [group] = group_files([facts(path)])
        return group.longest_episode

    assert longest(r"D:\Anime\Cowboy Bebop\Season 1\Cowboy Bebop 126.avi") == 26
    assert longest(r"D:\Anime\Cowboy Bebop\Season 2\Cowboy Bebop 126.avi") == 126
    assert longest(r"D:\Anime\Cowboy Bebop\Cowboy Bebop - S01E126.avi") == 126


def test_a_series_specials_say_nothing_of_how_many_or_how_long_its_episodes_are():
    def group(*names: str) -> Group:
        [found] = group_files(
            facts(rf"D:\Anime\Cowboy Bebop\Cowboy Bebop - {name}.mkv", minutes)
            for name, minutes in zip(names, (24, 24, 3, 3, 3), strict=False)
        )
        return found

    specials = ("S00E31", "Special 32 - The Lost Tape", "S00E33")
    both, alone = group("S01E01", "S01E02", *specials), group(*specials)

    assert (both.longest_episode, both.minutes) == (2, 24)
    assert alone.longest_episode == 33


def test_an_episode_is_as_long_as_its_share_of_a_file_of_several():
    [group] = group_files(
        facts(rf"D:\Anime\Cowboy Bebop\Cowboy Bebop - {name}.mkv", minutes)
        for name, minutes in (("S01E01-E02", 48), ("S01E03-E04", 50), ("S01E05", 24))
    )

    assert (group.longest_episode, group.minutes) == (5, 24)


@pytest.mark.parametrize(
    ("numbers", "told"),
    [
        ((101, 102, 103, 201, 202, 203), True),
        ((1101, 1102, 1103, 1201, 1202, 1203), True),
        ((101, 102, 103, 104), False),  # they may be the show's own count
        ((101, 201), False),
        ((102, 103, 104, 201, 202, 203), False),
        ((1, 2, 3, 101, 102, 103), False),
        ((*range(101, 200), 200, 201, 202), False),
        ((), False),
    ],
)
def test_the_numbers_of_several_seasons_give_season_and_episode(
    numbers: tuple[int, ...], *, told: bool
):
    assert gives_both(numbers) is told


def test_a_series_is_looked_up_by_its_name_alone():
    [group] = group_files([facts(r"D:\Anime\Dragon Ball Z\Dragon Ball Z - 001.mkv")])

    assert searches(group) == ["Dragon Ball Z"]


def test_a_name_with_another_in_brackets_is_looked_up_by_either():
    [group] = group_files(
        [facts(r"D:\Anime\[Judas] Shingeki no Kyojin (Attack on Titan) - S04E01.mkv")]
    )

    assert searches(group) == [
        "Shingeki no Kyojin (Attack on Titan)",
        "Shingeki no Kyojin",
        "Attack on Titan",
    ]


def test_a_name_that_is_a_titles_main_part_fits_it_nearly_as_well():
    # AniList calls it "Seraph of the End: Vampire Reign"; the files go by its first words.
    [group] = group_files([facts(r"D:\Anime\Seraph of the End\Seraph of the End - 01.mkv")])

    best = guesses(group, entries("seraph-of-the-end"))[0]

    assert best.anime.id == 20829
    assert best.confidence >= SURE


def test_a_shows_main_name_beats_a_short_ones_other_name():
    # Onigiri, a series of four-minute episodes, is also known as "Demon Slayer".
    [group] = group_files(
        [facts(r"D:\Anime\Demon Slayer\Season 3\Demon Slayer - S03E01 - Someone's Dream.mkv")]
    )

    best = guesses(group, entries("demon-slayer"))[0]

    assert best.anime.title == "Demon Slayer: Kimetsu no Yaiba"
    assert best.confidence >= SURE


def test_accents_on_latin_letters_dont_count_and_japanese_is_kept():
    assert similarity("Pokémon", "Pokemon") == 1.0
    assert similarity("Atsumare! Gokū World", "Atsumare Goku World") == 1.0
    assert normalize("ガンダム") == "ガンダム"  # its marks are part of the letters


def shown(name: str, *, year: int | None = None, media: str = "movie", **more: object) -> Hit:
    found = {"tv": tv_search, "movie": movie_search}[media]((1, name, date(year or 2000, 1, 1)))
    [hit] = hits(found, "tv" if media == "tv" else "movie")
    return replace(hit, **more)


def test_a_tmdb_find_fits_by_its_names_year_kind_and_being_japanese_animation():
    [film] = group_files(
        [facts(rf"{MOVIES}\Dragon Ball Z - Movie 16 - DB Super BROLY (2018).mkv", minutes=100)]
    )

    right = tmdb_fit(film, shown("Dragon Ball Super: Broly", year=2018), 0)
    other_year = tmdb_fit(film, shown("Dragon Ball Super: Broly", year=2013), 0)
    live_action = tmdb_fit(
        film, shown("Dragon Ball Super: Broly", year=2018, animation=False, japanese=False), 0
    )
    a_show = tmdb_fit(film, shown("Dragon Ball Super: Broly", year=2018, media="tv"), 0)

    assert right >= SURE
    assert right > other_year
    assert right > live_action
    assert right > a_show


def test_a_tmdb_film_named_nearly_as_the_file_is_no_sure_fit_without_a_year():
    [hit] = hits(movie_search((12599, "Pokémon: The Movie 2000", date(1999, 7, 17))), "movie")
    twentieth = film(r"D:\Anime\Movies\Pokemon Movie 20.mkv", 97)

    assert 0 < tmdb_fit(twentieth, hit, 0) < SURE


def test_a_tmdb_film_named_nearly_as_the_file_is_no_sure_fit_a_year_off():
    # A series' films come out a year apart, named much alike and as long as each other.
    chosen = (436931, "Pokémon the Movie: I Choose You!", date(2017, 7, 15))
    [hit] = hits(movie_search(chosen), "movie")
    power = film(r"D:\Anime\Movies\Pokemon the Movie - The Power of Us (2018).mkv", 97)
    itself = film(r"D:\Anime\Movies\Pokemon the Movie - I Choose You! (2018).mkv", 97)

    assert 0 < tmdb_fit(power, hit, 0) < SURE
    assert tmdb_fit(itself, hit, 0) >= SURE  # the year it came out abroad


def test_a_name_tmdb_knows_among_its_other_names_fits_as_well_as_its_own():
    [episodes] = group_files([facts(r"D:\Anime\Bola de Dragon Z\Bola de Dragon Z - 001.mkv")])
    hit = shown("Dragon Ball Z", year=1989, media="tv")

    assert tmdb_fit(episodes, hit, 0) < SURE
    assert tmdb_fit(episodes, hit, 0, ["Bola de Dragón Z"]) == 100


def test_anilists_entries_for_a_tmdb_find_are_no_surer_than_it_fits():
    [episodes] = group_files([facts(r"D:\Anime\Bola de Dragon Z\Bola de Dragon Z - 001.mkv")])
    hit = shown("Dragon Ball Z", year=1989, media="tv")

    sure = through_tmdb(episodes, hit, 100, entries("dragon-ball-z"))
    doubtful = through_tmdb(episodes, hit, 60, entries("dragon-ball-z"))

    assert sure[0].anime.id == 813
    assert sure[0].confidence >= SURE
    assert sure[0].reasons[0] == "TMDB knows it as Dragon Ball Z"
    assert doubtful[0].confidence == 60
    assert all(guess.confidence >= WORTH_SHOWING for guess in doubtful)


def test_a_film_anilist_doesnt_list_is_a_guess_of_tmdbs_own():
    # The Red Turtle, a co-production of Studio Ghibli's, isn't on AniList at all.
    turtle = r"D:\Anime\Movies\The Red Turtle (2016)\The Red Turtle (2016).mp4"
    [film] = group_files([facts(turtle, minutes=80)])
    hit = shown("The Red Turtle", year=2016, original_title="La Tortue rouge", poster="/r.jpg")

    [sure] = tmdb_alone(film, hit, tmdb_fit(film, hit, 0), [])
    [doubtful] = tmdb_alone(film, hit, 60, [])

    assert (sure.anime.tmdb, sure.anime.anilist_id, sure.anime.cover) == (
        ("movie", 1),
        None,
        "/r.jpg",
    )
    assert sure.confidence >= SURE
    assert sure.reasons[:2] == ("Only TMDB knows it", "Title matches")
    assert doubtful.confidence == 60


def test_a_film_tmdb_knows_by_another_name_fits_by_that_name():
    [film] = group_files([facts(r"D:\Anime\Movies\Reddo Taatoru (2016).mp4", minutes=80)])
    hit = shown("The Red Turtle", year=2016, original_title="La Tortue rouge")

    [guess] = tmdb_alone(film, hit, 100, [], ["Reddo Taatoru"])

    assert guess.confidence >= SURE
    assert "Reddo Taatoru" in guess.anime.titles


def test_a_namesake_of_a_title_anilist_lists_is_no_guess_of_tmdbs_own():
    # TMDB ranks another "Dragon Ball Z" first, a cartoon from elsewhere: AniList's of that name is
    # the one meant, though it isn't TMDB's find.
    [episodes] = group_files([facts(r"D:\Anime\Dragon Ball Z\Dragon Ball Z - 300.mkv")])
    cartoon = shown("Dragon Ball Z", year=2010, media="tv", japanese=False)

    assert tmdb_alone(episodes, cartoon, 88, entries("dragon-ball-z")) == []


def test_live_action_is_never_a_guess_of_tmdbs_own():
    [film] = group_files([facts(r"D:\Anime\Movies\Red Turtle (2016).mkv", minutes=80)])
    drama = shown("Red Turtle", year=2016, animation=False)

    assert tmdb_alone(film, drama, 100, []) == []


def test_without_a_year_that_fits_a_guess_of_tmdbs_own_waits_for_the_owner():
    # Its episode count and length can't be checked, as an AniList entry's are.
    [episodes] = group_files([facts(r"D:\Anime\Wind Show\Wind Show - 01.mkv")])
    cartoon = shown("Wind Show", year=1990, media="tv", japanese=False)

    [guess] = tmdb_alone(episodes, cartoon, 88, [])

    assert guess.confidence < SURE


def test_guesses_from_several_lookups_keep_each_entry_at_its_surest():
    [group] = group_files([facts(r"D:\Anime\Dragon Ball Z\Dragon Ball Z - 001.mkv")])
    found = guesses(group, entries("dragon-ball-z"))
    lower = [replace(guess, confidence=guess.confidence - 10) for guess in found]

    together = merged(lower, found)

    assert [guess.confidence for guess in together] == [guess.confidence for guess in found]


def test_a_name_anilist_writes_otherwise_is_put_its_way():
    found = entries("dragonball")  # what AniList finds for "Dragonball": "Dragon Ball", …

    assert respelled("Dragonball GT", found) == "dragon ball gt"
    assert respelled("Dragon Ball GT", found) is None  # nothing to put otherwise
    assert respelled("Mystery Show", found) is None


def test_specials_from_after_their_series_began_still_fit_it():
    group = group_files(
        [
            facts(
                rf"{SPECIALS}\Dragon Ball Z - Special 06 - The History of Trunks (1995 BluRay -"
                " 1080p TRI Audio).mkv",
                minutes=48,
                number=1,
            ),
            facts(
                rf"{SPECIALS}\Dragon Ball Z - Special 01 - Bardock, The Father of Goku (1990"
                " BluRay - 1080p TRI Audio).mkv",
                minutes=48,
                number=2,
            ),
        ]
    )[0]

    best = guesses(group, entries("dragon-ball-z"))[0]

    # A special's year and length are its own, not its series' episodes'.
    assert (best.anime.id, best.confidence >= SURE) == (813, True)
    assert not [reason for reason in best.reasons if reason.startswith(("From", "48 min"))]


def test_a_film_in_two_parts_is_as_long_as_both_together():
    [group] = group_files(
        [
            facts(rf"D:\Anime\Movies\Cowboy Bebop - The Movie (2001) CD{part}.avi", 58, part)
            for part in (1, 2)
        ]
    )

    best = guesses(group, entries("cowboy-bebop"))[0]

    assert (best.anime.id, best.confidence >= SURE) == (5, True)
    assert "116 min fits" in best.reasons


def test_a_special_in_pieces_is_as_long_as_they_are_together():
    special = r"D:\Anime\Pokemon\Specials\Pokemon - The Legend of Thunder - Part {}.mkv"
    [group] = group_files(facts(special.format(n), minutes=23, number=n) for n in (1, 2, 3))

    assert replace(group, series="Pokemon").minutes == 69
    assert replace(group, series=None, movie=False).minutes == 23  # episodes are each their own


def test_specials_in_their_shows_season_zero_are_the_shows():
    [numbered] = group_files([facts(r"D:\Anime\Pokemon\Pokemon - S00E05.mkv")])
    [named] = group_files([facts(r"D:\Anime\Downloads\Pokemon - OVA 05 - The Trip.mkv")])
    [bare] = group_files([facts(r"D:\Anime\Downloads\Pokemon Origins OVA - 05.mkv")])

    assert (numbered.season_zero, numbered.of_a_show) == (True, True)
    assert (named.season_zero, named.of_a_show) == (False, True)
    assert (bare.season_zero, bare.of_a_show) == (False, False)


def test_a_search_can_ask_for_every_entry_however_unlike():
    [group] = group_files([facts(r"D:\Anime\Downloads\Something Else - 05.mkv")])
    found = entries("cowboy-bebop")

    assert len(guesses(group, found, least=0)) == len(found)
    assert len(guesses(group, found)) < len(found)


def test_the_wrong_year_counts_against_a_guess():
    right = group_files([facts(r"D:\Anime\Cowboy Bebop (1998)\Cowboy Bebop - 01.mkv")])[0]
    wrong = group_files([facts(r"D:\Anime\Cowboy Bebop (2021)\Cowboy Bebop - 01.mkv")])[0]
    bebop = entries("cowboy-bebop")

    assert guesses(right, bebop)[0].confidence > guesses(wrong, bebop)[0].confidence
    assert "From 1998, not 2021" in guesses(wrong, bebop)[0].reasons


def test_a_length_far_from_the_entrys_counts_against_it():
    short = group_files([facts(r"D:\Anime\Cowboy Bebop\Cowboy Bebop - 01.mkv", minutes=4)])[0]

    best = guesses(short, entries("cowboy-bebop"))[0]

    assert "4 min, not 24" in best.reasons


def test_one_episode_is_counted_as_one():
    files = [
        facts(f"D:/Anime/Cowboy Bebop - Yoseatsume Blues - 0{n}.mkv", number=n) for n in (1, 3)
    ]
    special = [entry for entry in entries("cowboy-bebop") if entry.id == 4037]

    one = guesses(group_files(files[:1])[0], special)[0]
    three = guesses(group_files(files)[0], special)[0]

    assert "1 episode fits" in one.reasons
    assert "Only 1 episode, files go up to 3" in three.reasons


def test_tmdb_has_attack_on_titans_later_parts_under_the_one_show():
    part_two = entries("attack-on-titan-season-3-part-2")[0]
    found = hits(
        tv_search(
            (1429, "Attack on Titan", date(2013, 4, 7)),
            (99999, "Attack on Titan: Junior High", date(2015, 10, 4)),
        ),
        "tv",
    )

    picked = pick_hit(part_two, found)

    assert picked is not None
    assert picked[0].id == 1429


@pytest.mark.parametrize("title", ["Fruits Basket (2019)", "Fruits Basket (2019) 2nd Season"])
def test_the_year_in_a_name_tells_a_show_from_its_namesake(title: str):
    # TMDB calls both of them "Fruits Basket".
    [entry, *_] = entries("cowboy-bebop")
    started = date(2020 if title.endswith("Season") else 2019, 4, 6)
    remake = replace(entry, title=title, titles=(title,), start=started)
    first, second = (1, "Fruits Basket", date(2001, 7, 5)), (2, "Fruits Basket", date(2019, 4, 6))

    picked = pick_hit(remake, hits(tv_search(first, second), "tv"))

    assert picked is not None
    assert picked[0].id == 2
    assert pick_hit(remake, hits(tv_search(first), "tv")) is None


def test_a_live_action_film_loses_to_the_anime_one():
    bebop_movie = next(e for e in entries("cowboy-bebop") if e.id == 5)
    found = hits(
        movie_search(
            (11299, "Cowboy Bebop: The Movie", date(2001, 9, 1)),
        ),
        "movie",
    )
    live_action = Hit(
        1, "movie", "Cowboy Bebop", "Cowboy Bebop", date(2021, 11, 19), False, False, 90
    )

    picked = pick_hit(bebop_movie, [live_action, *found])

    assert picked is not None
    assert picked[0].id == 11299


def test_a_series_film_of_the_year_after_is_no_pick_for_the_one_before():
    # Films of one series, named much alike and a year apart: only its own name makes one the
    # other's year's.
    chosen = next(entry for entry in entries("pokemon-films") if entry.id == 98298)
    [power] = entries("pokemon-the-power-of-us")
    after = (494407, "Pokémon the Movie: The Power of Us", date(2018, 7, 13))
    abroad = (436931, "Pokémon the Movie: I Choose You!", date(2018, 1, 5))

    assert pick_hit(chosen, hits(movie_search(after), "movie")) is None
    picked = pick_hit(power, hits(movie_search(after), "movie"))
    assert picked is not None
    assert picked[0].id == 494407
    assert pick_hit(chosen, hits(movie_search(abroad), "movie")) is not None  # dated as abroad


def test_nothing_alike_on_tmdb_is_no_pick():
    dbz = entries("dragon-ball-z")[0]
    found = hits(tv_search((1, "Sailor Moon", date(1992, 3, 7))), "tv")

    assert pick_hit(dbz, found) is None


def test_season_and_part_words_come_off_the_name():
    assert base_title("Attack on Titan Season 3 Part 2") == "Attack on Titan"
    assert base_title("Shingeki no Kyojin: The Final Season") == "Shingeki no Kyojin"
    assert base_title("Boku no Hero Academia 2nd Season") == "Boku no Hero Academia"
    assert base_title("Fruits Basket (2019)") == "Fruits Basket"
    assert base_title("Urusei Yatsura (2022) Season 2") == "Urusei Yatsura"
    assert base_title("Mob Psycho 100") == "Mob Psycho 100"
    assert base_title("Season 2") == "Season 2"  # nothing left: keep it as it was


def test_names_compare_without_case_punctuation_or_apostrophes():
    # A curly apostrophe, then a straight one.
    curly = f"Cowboy Bebop: Knockin{chr(0x2019)} on Heaven's Door"
    assert normalize(curly) == "cowboy bebop knockin on heavens door"
    assert similarity("Re:Zero", "Re Zero") == 1.0
    assert similarity("Bebop", "Cowboy Bebop") >= 0.45
    assert similarity("Dragon Ball Z", "Dragon Ball Z Kai") < 1.0
    assert similarity("", "Anything") == 0.0


POKEMON_FILMS = r"D:\Anime\Pokemon\Movies"


def film(name: str, minutes: float | None) -> Group:
    [group] = group_files([facts(name, minutes=minutes)])
    assert group.movie
    return group


def test_a_film_in_its_shows_folder_is_looked_for_among_the_shows_films():
    group = film(rf"{POKEMON_FILMS}\Mewtwo Strikes Back.mkv", 75)

    assert films_of(group) == "Pokemon"
    assert searches(group) == ["Mewtwo Strikes Back", "Pokemon: Mewtwo Strikes Back"]
    assert films_of(film(r"D:\Anime\Movies\Akira (1988).mkv", 124)) is None


@pytest.mark.parametrize(
    ("name", "minutes", "anilist"),
    [
        ("Pokemon - The First Movie - Mewtwo Strikes Back (1998)", 75, 528),
        ("Pokemon - The First Movie (1999)", 96, 528),  # its US year, a short before it
        ("Pokemon Movie 01 - Mewtwo Strikes Back", 75, 528),
        ("Mewtwo Strikes Back", 75, 528),
        ("01 - Mewtwo Strikes Back", 75, 528),
        ("Pokémon.The.First.Movie.1998.1080p.BluRay.x264-GRP", 75, 528),
        ("Pokemon 4Ever - Celebi - Voice of the Forest (2001)", 79, 1119),
        ("Pokemon 4Ever", 75, 1119),
        ("Pokemon Movie 03 - Spell of the Unown", 74, 1118),
        ("Pokemon 3 - The Movie", 91, 1118),  # with the short before it
        ("The Power of One", 81, 1117),
        ("Pokemon - The Movie 2000", 81, 1117),
        ("Destiny Deoxys", 98, 1122),
        ("Pokemon Heroes - Latios and Latias (2002)", 71, 1120),
        ("Pokemon - Zoroark - Master of Illusions", 96, 7695),
        ("Pokemon the Movie - Genesect and the Legend Awakened (2013)", 72, 16680),
        ("Pokemon Movie 3 (2000)", 91, 1118),  # by its count and its year
        ("Pokemon Movie 2 (2000)", 81, 1117),
        ("Pokemon Movie 5 (2002)", 71, 1120),
        ("Pokemon - I Choose You!", 97, 98298),
        ("Pokemon the Movie - I Choose You! (2018)", 97, 98298),  # the year it came out abroad
    ],
)
def test_a_film_is_told_from_its_series_others(name: str, minutes: float, anilist: int):
    group = film(rf"{POKEMON_FILMS}\{name}.mkv", minutes)

    ranked = guesses(group, [], entries("pokemon-films"))

    best = sure_of(group, ranked)
    assert best is not None, [(g.anime.title, g.confidence) for g in ranked[:3]]
    assert best.anime.id == anilist


def test_a_film_isnt_surely_another_of_its_series_by_its_number():
    third = replace(
        entries("cowboy-bebop")[0],
        id=1,
        kind=TitleKind.MOVIE,
        title="Pokémon Movie 23",
        titles=("Pokémon Movie 23",),
        episodes=1,
        minutes=99,
        start=date(2020, 12, 25),
    )
    group = film(rf"{POKEMON_FILMS}\Pokemon Movie 24.mkv", 99)

    ranked = guesses(group, [third])

    assert sure_of(group, ranked) is None
    assert ranked  # a guess for the owner still


@pytest.mark.parametrize(
    ("name", "minutes"),
    [
        ("Pokemon", 75),  # any of them
        ("Pokemon - The Movie", 81),
        ("Pokemon - Mewtwo Strikes Back Evolution", 98),  # not among what's found
        ("Pokemon - The Power of Us", 100),
        # A year after "I Choose You!", named much alike and as long: its year says it's another.
        ("Pokemon the Movie - The Power of Us (2018)", 97),
        ("Mewtwo", 75),
        ("Pokemon Movie 16 (2012)", 71),  # a count and a year that aren't one film's
        ("Pokemon Movie 4 (2002)", 79),
        ("Pokemon Movie 1 (1999)", 75),
        ("Pokemon 5 (2003)", 81),
    ],
)
def test_a_film_whose_name_is_no_title_of_theirs_waits(name: str, minutes: float):
    group = film(rf"{POKEMON_FILMS}\{name}.mkv", minutes)

    assert sure_of(group, guesses(group, [], entries("pokemon-films"))) is None


def test_a_count_says_nothing_of_which_of_a_years_two_films_it_is():
    # Broly's of 1993 and Bojack's: the name of one is more like the file's, and tells nothing.
    broly = replace(
        entries("cowboy-bebop")[0],
        id=1,
        kind=TitleKind.MOVIE,
        title="Dragon Ball Z: Broly",
        titles=("Dragon Ball Z: Broly",),
        episodes=1,
        minutes=70,
        start=date(1993, 3, 6),
    )
    bojack = replace(
        broly,
        id=2,
        title="Dragon Ball Z: Bojack Unbound",
        titles=("Dragon Ball Z: Bojack Unbound",),
        minutes=50,
        start=date(1993, 7, 10),
    )
    name = r"D:\Anime\Dragon Ball Z\Movies\Dragon Ball Z Movie 9 (1993).mkv"

    unread = film(name, None)
    assert sure_of(unread, guesses(unread, [], [broly, bojack])) is None
    read = film(name, 50)
    found = sure_of(read, guesses(read, [], [broly, bojack]))  # its length tells
    assert found is not None
    assert found.anime.id == 2


def test_a_remake_whose_name_goes_on_isnt_taken_for_the_film():
    # AniList answers "Pokemon: Mewtwo Strikes Back" with the film's remake of 2019 alone.
    group = film(rf"{POKEMON_FILMS}\Pokemon - Mewtwo Strikes Back.mkv", 75)
    remake = film(rf"{POKEMON_FILMS}\Pokemon - Mewtwo Strikes Back - Evolution.mkv", 98)
    both = entries("mewtwo-strikes-back")

    assert sure_of(group, guesses(group, entries("pokemon-mewtwo-strikes-back"))) is None
    found = sure_of(group, guesses(group, both))
    assert found is not None
    assert found.anime.id == 528
    found = sure_of(remake, guesses(remake, both))
    assert found is not None
    assert found.anime.id == 106287


def test_a_film_as_long_as_the_remake_with_the_firsts_name_waits():
    group = film(rf"{POKEMON_FILMS}\Pokemon - Mewtwo Strikes Back.mkv", 98)

    assert sure_of(group, guesses(group, entries("mewtwo-strikes-back"))) is None


def test_a_year_that_is_part_of_a_films_name_doesnt_count_against_it():
    # "Pokemon The Movie 2000" is from 1999, and "2001 - A Space Odyssey" from 1968.
    odyssey = replace(
        entries("cowboy-bebop")[0],
        id=1,
        kind=TitleKind.MOVIE,
        title="2001: A Space Odyssey",
        titles=("2001: A Space Odyssey",),
        episodes=1,
        minutes=149,
        start=date(1968, 4, 2),
    )
    group = film(r"D:\Movies\2001 - A Space Odyssey.mkv", 149)

    best = sure_of(group, guesses(group, [odyssey]))

    assert best is not None
    assert not [reason for reason in best.reasons if reason.startswith("From")]


def test_a_film_with_its_year_last_is_asked_for_by_all_of_its_name_first():
    # "Pokemon 2000" is the film of 1999.
    group = film(r"D:\Anime\Movies\Pokemon 2000.mkv", 81)

    assert searches(group) == ["Pokemon 2000", "Pokemon"]
    assert searches(film(r"D:\Anime\Movies\Akira (1988).mkv", 124)) == ["Akira"]


def test_a_series_name_with_a_number_its_titles_lack_is_no_sure_fit():
    # It may be the show's second season, or another show.
    entry = replace(
        entries("cowboy-bebop")[0], title="Lantern Row", titles=("Lantern Row",), episodes=26
    )
    [group] = group_files([facts(r"D:\Anime\Lantern Row 2 - 05.mkv")])

    assert sure_of(group, guesses(group, [entry])) is None
    named = replace(entry, titles=("Lantern Row", "Lantern Row 2"))
    assert sure_of(group, guesses(group, [named])) is not None


def test_a_film_among_its_shows_episodes_is_one_of_the_shows_films():
    group = film(r"D:\Anime\Pokemon\Pokemon - Destiny Deoxys.mkv", 98)

    assert films_of(group) == "Pokemon"


@pytest.mark.parametrize("name", ["title_t00", "B1_t00", "grp-pkm05", "Main Feature"])
def test_a_film_whose_name_says_nothing_of_its_folder_goes_by_the_folders(name: str):
    group = film(rf"D:\Anime\Movies\Pokemon Heroes (2002)\{name}.mkv", 71)

    named = by_its_folder(group)

    assert named is not None
    assert (named.query, named.year, named.movie) == ("Pokemon Heroes", 2002, True)
    best = sure_of(named, guesses(named, entries("pokemon-films")))
    assert best is not None
    assert best.anime.id == 1120


@pytest.mark.parametrize(
    "path",
    [
        r"Movies\Pokemon Heroes (2002)\Pokemon Heroes.mkv",  # the film's own
        r"Movies\Pokemon Heroes (2002)\Heroes 1080p.mkv",
        r"Movies\Pokemon\title_t00.mkv",  # a folder of a series' films, or of a film: no year
        r"Movies\title_t00.mkv",
    ],
)
def test_a_film_that_says_something_of_its_folder_goes_by_its_own_name(path: str):
    assert by_its_folder(film(rf"D:\Anime\{path}", 71)) is None


def test_files_a_folder_alone_names_are_looked_up_apart_from_other_folders():
    found = group_files(
        [
            facts(r"D:\Anime\Movies\Pokemon Heroes (2002)\title_t00.mkv", 71, 1),
            facts(r"D:\Anime\Movies\Akira (1988)\title_t00.mkv", 124, 2),
        ]
    )

    assert [[f.id for f in group.files] for group in found] == [[1], [2]]


@pytest.mark.parametrize(("minutes", "sure"), [(71, True), (74, True), (12, False), (30, False)])
def test_one_of_a_discs_titles_is_the_film_only_when_its_as_long(minutes: float, sure: bool):
    # A disc's other titles are ripped under the film's name too: its trailer isn't a copy of it.
    group = film(r"D:\Anime\Movies\Pokemon Heroes (2002)\Pokemon Heroes_t01.mkv", minutes)

    assert (sure_of(group, guesses(group, entries("pokemon-films"))) is not None) is sure


def test_a_discs_titles_are_looked_up_one_by_one():
    folder = r"D:\Anime\Movies\Pokemon Heroes (2002)"
    found = group_files(
        [
            facts(rf"{folder}\Pokemon Heroes_t00.mkv", 71, 1),
            facts(rf"{folder}\Pokemon Heroes_t01.mkv", 12, 2),
        ]
    )

    assert [(group.minutes, [f.id for f in group.files]) for group in found] == [
        (71, [1]),
        (12, [2]),
    ]


def test_a_special_as_long_as_a_film_may_be_filed_among_them():
    returns = replace(
        entries("cowboy-bebop")[0],
        id=1709,
        kind=TitleKind.SPECIAL,
        title="Pokémon: Mewtwo Returns",
        titles=("Pokémon: Mewtwo Returns",),
        episodes=1,
        minutes=75,
        start=date(2000, 12, 30),
    )
    group = film(rf"{POKEMON_FILMS}\Pokemon - Mewtwo Returns.mkv", 63)

    assert sure_of(group, guesses(group, [returns])) is not None


def test_a_season_in_its_shows_folder_goes_by_the_shows_name_too():
    [group] = group_files([facts(r"D:\Anime\Pokemon\Indigo League\01 - I Choose You.mkv")])

    assert (group.query, group.inside, group.season_name) == ("Indigo League", "Pokemon", None)
    assert searches(group) == ["Indigo League", "Pokemon: Indigo League"]


def test_a_shows_parts_with_names_and_no_number_are_looked_up_apart():
    found = group_files(
        [
            facts(r"D:\Anime\Pokemon\01 - Indigo League\01.mkv", number=1),
            facts(r"D:\Anime\Pokemon\02 - Orange Islands\01.mkv", number=2),
            facts(r"D:\Anime\Pokemon\Season 3 - The Johto Journeys\01.mkv", number=3),
        ]
    )

    assert [(g.query, g.season_name, [f.id for f in g.files]) for g in found] == [
        ("Pokemon", None, [3]),
        ("Pokemon", "Indigo League", [1]),
        ("Pokemon", "Orange Islands", [2]),
    ]


def pokemon(folder: str, *files: str) -> Group:
    """One group of Pokemon's episodes, in a folder of the library."""
    [group] = group_files(
        facts(rf"D:\Anime\{folder}\{name}.mkv", number=at) for at, name in enumerate(files)
    )
    return group


@pytest.mark.parametrize(
    ("folder", "said"),
    [
        (r"Pokemon\02 - Orange Islands", "Orange Islands"),  # the part's folder, in the show's
        (r"Pokemon\Indigo League", "Indigo League"),
        ("Pokemon Advanced Challenge", "Advanced Challenge"),  # after the show's name
        ("Pokemon", None),  # no more than the show's name
        ("Digimon Adventure", None),  # nothing of this show's
    ],
)
def test_a_name_says_its_season_beside_its_show(folder: str, said: str | None):
    assert season_words(pokemon(folder, "05 - Title"), "Pokémon", "ポケットモンスター") == (said)


def test_a_later_seasons_year_isnt_its_shows():
    [group] = group_files([facts(r"D:\Anime\Pokemon Orange Islands (1999)\01.mkv")])

    assert group.year == 1999
    assert as_season(group, 2, "Pokémon").year is None
    assert as_season(group, 1, "Pokémon").year == 1999


def _surely(*paths: str) -> list[str | None]:
    """The names of the groups these files make, sure of AniList's entry for Pokémon Journeys as
    it's told without any other list; None for a group that isn't."""
    found = [
        (group, guesses(group, entries("pokemon-journeys")))
        for group in group_files(facts(rf"D:\Anime\{path}.mkv") for path in paths)
    ]
    return [
        group.query if sure_of(group, ranked) is not None else None
        for group, ranked in unless_parts(found)
    ]


def test_parts_of_a_long_anime_that_count_alike_arent_copies_of_each_other():
    # AniList has the three seasons called so in one entry, of 136 episodes.
    first = [f"Pokemon Journeys\\Pokemon Journeys - {n:02d}" for n in (1, 2)]
    second = [f"Pokemon Master Journeys\\Pokemon Master Journeys - {n:02d}" for n in (2, 3)]
    counted_on = "Pokemon Master Journeys\\Pokemon Master Journeys - 49"

    assert _surely(*first) == ["Pokemon Journeys"]
    assert _surely(*first, *second) == [None, None]
    assert _surely(*first, counted_on) == ["Pokemon Journeys", "Pokemon Master Journeys"]
    # The anime's own files are sure whatever a folder for a part of it holds.
    part = r"Pokemon Journeys\Alola\Pokemon Journeys - 01"
    assert _surely(first[0], part) == ["Pokemon Journeys", "Pokemon Journeys"]


def test_one_number_in_many_folders_of_a_long_anime_is_a_parts_own():
    # Two folders may hold the same episode twice; three are more likely three parts of it.
    folders = ["Journeys", "Master Journeys", "Ultimate Journeys"]
    held = [rf"{folder}\Pokemon (2019) - 01" for folder in folders]

    assert _surely(*held[:2]) == ["Pokemon"]
    assert _surely(*held) == [None]


def test_a_short_anime_by_two_names_is_the_same_one():
    paths = [r"D:\Anime\Bebop\Cowboy Bebop - 05.mkv", r"D:\Anime\Kauboi Bibappu - 05.mkv"]
    found = [
        (group, guesses(group, entries("cowboy-bebop"))) for group in group_files(map(facts, paths))
    ]
    assert len(found) == 2

    assert unless_parts(found) == found


def test_a_group_as_a_season_of_its_show_has_that_season():
    group = pokemon("Pokemon Advanced Challenge", "05 - Title", "S03E07 - Title")

    found = as_season(group, 7, "Pokémon")

    assert (found.query, found.season_name, found.inside) == ("Pokémon", None, None)
    # A file that says its season itself keeps it.
    assert [(f.parsed.season, f.parsed.folder_season) for f in found.files] == [
        (None, 7),
        (3, None),
    ]


@pytest.mark.parametrize(
    ("folder", "names", "episodes", "part"),
    [
        (r"Pokemon\Orange Islands", ("Pokémon",), 276, True),
        ("Pokemon The Johto Journeys", ("Pokémon", "Pokémon: The Johto Journeys"), 276, True),
        ("Pokemon", ("Pokémon", "Pokémon: The Johto Journeys"), 276, False),  # all of it
        # A short series with a longer name of its own is no part of a longer one.
        ("Dragon Ball Z Kai", ("Dragon Ball Z", "Dragon Ball Z Kai"), 98, False),
    ],
)
def test_a_group_named_for_a_part_of_a_long_show(
    folder: str, names: tuple[str, ...], episodes: int, part: bool
):
    entry = replace(entries("cowboy-bebop")[0], title=names[0], titles=names, episodes=episodes)

    assert a_part_of(pokemon(folder, "05 - Title"), entry) is part


def test_a_folder_with_a_longer_name_of_a_short_show_is_no_part_of_it():
    # Its files leave some of the name out.
    group = pokemon("Demon Slayer Kimetsu no Yaiba", "Demon Slayer - 05")
    names = ("Demon Slayer: Kimetsu no Yaiba",)
    slayer = replace(entries("cowboy-bebop")[0], title=names[0], titles=names, episodes=26)

    assert (group.query, group.season_name) == ("Demon Slayer", "Kimetsu no Yaiba")
    assert not a_part_of(group, slayer)
    assert a_part_of(group, replace(slayer, titles=("Demon Slayer",)))
    # A long show's longer names are its parts' own.
    assert a_part_of(group, replace(slayer, episodes=276))


@pytest.mark.parametrize(
    ("name", "original", "asked"),
    [
        (
            "Pokémon 4Ever: Celebi - Voice of the Forest",
            "劇場版ポケットモンスター セレビィ 時を越えた遭遇",
            [
                "Pokémon 4Ever: Celebi - Voice of the Forest",
                "劇場版ポケットモンスター セレビィ 時を越えた遭遇",
                "Pokémon 4Ever: Celebi",
                "Pokémon 4Ever",
                "Voice of the Forest",
                "時を越えた遭遇",
            ],
        ),
        # Its series' name alone would find the series.
        (
            "Pokémon: Lucario and the Mystery of Mew",
            "Pokémon: Lucario and the Mystery of Mew",
            ["Pokémon: Lucario and the Mystery of Mew", "Lucario and the Mystery of Mew"],
        ),
        ("Akira", "アキラ", ["Akira", "アキラ"]),
    ],
)
def test_a_tmdb_film_is_asked_of_anilist_by_the_shorter_ways_its_name_reads(
    name: str, original: str, asked: list[str]
):
    assert names_on_anilist(replace(shown(name), original_title=original)) == asked


def test_a_tmdb_show_is_asked_of_anilist_by_its_names_alone():
    hit = replace(shown("Pokémon: The Series", media="tv"), original_title="ポケットモンスター")

    assert names_on_anilist(hit) == ["Pokémon: The Series", "ポケットモンスター"]


def test_a_year_in_a_films_name_is_no_other_films_year():
    # "The Movie 2000" came out in 1999, and Pokémon 3 in 2000.
    group = film(rf"{POKEMON_FILMS}\Pokemon - The Movie 2000.mkv", 81)

    [named] = tmdb_alone(group, shown("Pokémon: The Movie 2000", year=1999), 100, [])
    [dated] = tmdb_alone(group, shown("Pokémon 3: The Movie", year=2000), 100, [])

    assert named.confidence >= SURE
    assert named.confidence > dated.confidence


def test_a_folder_of_one_name_in_two_shows_is_of_each():
    # "Bonus Round" could be a season of either: taken together, one's would land in the other.
    found = group_files(
        [
            facts(r"D:\Videos\Quiet Hours\Bonus Round\01 - Low Tide.mkv", number=1),
            facts(r"D:\Videos\Quiet Hours\Bonus Round\02 - Adrift.mkv", number=2),
            facts(r"D:\Videos\Glass Orchard\Bonus Round\01 - The Well.mkv", number=3),
        ]
    )

    assert sorted((g.query, g.inside, [f.id for f in g.files]) for g in found) == [
        ("Bonus Round", "Glass Orchard", [3]),
        ("Bonus Round", "Quiet Hours", [1, 2]),
    ]


def test_a_discs_titles_of_two_films_of_one_name_are_looked_up_apart():
    found = group_files(
        [
            facts(r"D:\Movies\Quiet Hours (1962)\title_t00.mkv", 98, number=1),
            facts(r"D:\Movies\Quiet Hours (2015)\title_t00.mkv", 104, number=2),
        ]
    )

    named = [by_its_folder(group) for group in found]
    assert sorted((g.year or 0, [f.id for f in g.files]) for g in named if g) == [
        (1962, [1]),
        (2015, [2]),
    ]


class TestTwoNumbersInAName:
    """ "Quiet Hours - 02 - Episode 2": the episode's number, then the title TMDB gives one it has
    no name for; or its season's number, then the episode's."""

    @staticmethod
    def told(*names: str) -> list[tuple[str, list[int | None]]]:
        files = [
            facts(rf"D:\Videos\Quiet Hours\{name}.mkv", number=n) for n, name in enumerate(names)
        ]
        found = group_files(files)
        return [(g.query, [f.parsed.episode for f in g.files]) for g in found]

    def test_the_first_counts_the_files_when_each_has_its_own(self):
        names = [f"Quiet Hours - {n:02} - Episode {n}" for n in (1, 2, 3, 11)]
        assert self.told(*names) == [("Quiet Hours", [1, 2, 3, 11])]

        # A show's seventh and on may be its next season's first.
        names = [f"Quiet Hours - {n:02} - Episode {(n - 1) % 6 + 1}" for n in range(1, 13)]
        assert self.told(*names) == [("Quiet Hours", [*range(1, 13)])]

    def test_the_first_is_the_season_when_several_share_it(self):
        names = [f"Quiet Hours - {s:02} - Episode {n}" for s in (1, 2) for n in (1, 2, 3)]

        assert self.told(*names) == [
            ("Quiet Hours - 01", [1, 2, 3]),
            ("Quiet Hours - 02", [1, 2, 3]),
        ]

    def test_one_file_alone_is_counted_only_when_both_are_the_same(self):
        assert self.told("Quiet Hours - 05 - Episode 5") == [("Quiet Hours", [5])]
        assert self.told("Quiet Hours - 02 - Episode 5") == [("Quiet Hours - 02", [5])]

    def test_a_number_in_the_shows_own_name_is_neither(self):
        path = r"D:\Videos\Paper Kites 2\Paper Kites 2 - Episode {}.mkv"

        [group] = group_files([facts(path.format(n), number=n) for n in (1, 2, 3)])

        assert group.query == "Paper Kites 2"
        assert [f.parsed.episode for f in group.files] == [1, 2, 3]


class TestTitlesFirst:
    """Episodes called by their own titles, in a season's folder of their show."""

    @staticmethod
    def found(*paths: str) -> list[tuple[str, list[str | None]]]:
        files = [facts(rf"D:\Videos\{path}.mkv", number=n) for n, path in enumerate(paths)]
        return [(g.query, [f.parsed.episode_title for f in g.files]) for g in group_files(files)]

    @pytest.mark.parametrize(
        "name",
        [
            "{} - S01E{:02}",
            "{} {:02}",
            "{} - Quiet Hours S01E{:02}",
            "{} S01E{:02} Quiet Hours",
            "{} - 1x{:02}",
        ],
    )
    def test_each_anothers_are_their_shows(self, name: str):
        titles = ["Low Tide", "Adrift", "The Pier"]
        paths = [
            rf"Quiet Hours (2015)\Season 1\{name.format(title, n)}"
            for n, title in enumerate(titles, 1)
        ]

        assert self.found(*paths) == [("Quiet Hours", titles)]

    def test_files_of_one_name_go_by_it_whatever_their_folder(self):
        paths = [rf"Night Shift\Season 1\Quiet Hours - S01E{n:02} - Adrift {n}" for n in (1, 2, 3)]

        assert [query for query, _ in self.found(*paths)] == ["Quiet Hours"]

    def test_beside_files_of_the_shows_name_only_a_code_makes_them_its_own(self):
        shows = [rf"Quiet Hours\Season 1\Quiet Hours - S01E{n:02}" for n in (1, 2, 3)]
        others = [rf"Quiet Hours\Season 1\{name}" for name in ("Clip 1", "Quiz 2", "Tour 3")]
        coded = [rf"Quiet Hours\Season 1\{name}" for name in ("A - 1x4", "B - 1x5", "C - 1x6")]

        assert [query for query, _ in self.found(*shows, *others)] == [
            "Clip",
            "Quiet Hours",
            "Quiz",
            "Tour",
        ]
        assert [query for query, _ in self.found(*shows, *coded)] == ["Quiet Hours"]

    def test_among_specials_only_a_code_makes_them_their_shows(self):
        # The number of any other may be the clip's or the camera's.
        others = [
            rf"Quiet Hours\Specials\{name}" for name in ("IMG_0003", "MVI_0005", "Quay 01-03")
        ]
        coded = [
            rf"Quiet Hours\Specials\{name} - S00E01" for name in ("Low Tide", "Adrift", "Pier")
        ]

        assert len(self.found(*others)) == 3
        assert [query for query, _ in self.found(*coded)] == ["Quiet Hours"]

    def test_a_folder_that_isnt_a_seasons_may_hold_many_shows(self):
        paths = [r"Kids\Low Tide - S01E01", r"Kids\Adrift - S01E02", r"Kids\The Pier - S01E03"]

        assert [query for query, _ in self.found(*paths)] == ["Adrift", "Low Tide", "The Pier"]


@pytest.mark.parametrize(
    ("path", "shows"),
    [
        (r"Pokemon (1997)\Mewtwo Returns Special", [("Pokemon", 1997)]),
        (r"Pokemon (1997)\Mewtwo Returns", [("Pokemon", 1997)]),
        (r"Downloads\Pokemon (1997) - Mewtwo Returns", [("Pokemon", 1997)]),
        (
            r"Toradora! (2008)\Pokemon (1997) - Mewtwo Returns",
            [("Pokemon", 1997), ("Toradora!", 2008)],
        ),
        (r"Pokemon (1997)\Season 1\Pokemon Emergency - S01E02", []),  # starts as the show does
        (r"Pokemon (1997)\Season 1\Bye Bye Butterfree - S01E21", [("Pokemon", 1997)]),
        (r"Pokemon (1997)\Pokemon - S01E03", []),
        (r"Downloads\Akira (1988)", []),
        (r"Downloads\Mewtwo Returns Special", []),
    ],
)
def test_files_called_by_titles_of_their_own_may_be_these_shows(
    path: str, shows: list[tuple[str, int]]
):
    [group] = group_files([facts(rf"D:\Anime\{path}.mkv", minutes=24)])

    assert [(its.query, its.year) for its in of_shows(group)] == shows


@pytest.mark.parametrize(
    ("name", "minutes", "kind", "own", "number"),
    [
        ("Mewtwo Returns", 24, Kind.EPISODE, "Mewtwo Returns", None),
        ("Mewtwo Returns", 75, Kind.SPECIAL, "Mewtwo Returns", None),  # no episode is so long
        ("Mewtwo Returns (2000)", 24, Kind.SPECIAL, "Mewtwo Returns", None),  # nor has a year
        ("Mewtwo Returns Special", 24, Kind.SPECIAL, "Mewtwo Returns Special", None),
        ("Mega Evolution Special 2", 24, Kind.SPECIAL, "Mega Evolution Special 2", None),
    ],
)
def test_a_film_or_a_special_as_one_of_a_shows(
    name: str, minutes: float, kind: Kind, own: str | None, number: int | None
):
    [group] = group_files([facts(rf"D:\Anime\Pokemon\{name}.mkv", minutes=minutes)])

    its = as_a_shows(group, "Pokémon")
    parsed = its.files[0].parsed

    assert (its.query, its.movie, parsed.kind) == ("Pokémon", False, kind)
    assert (parsed.episode_title, parsed.episode) == (own, number)


def test_specials_of_one_name_go_by_the_folders_theyre_in():
    names = (
        r"Pokemon (1997)\New Year Special",
        r"Toradora!\New Year Special",
        r"Toradora!\New Year Special (2009)",
        r"Toradora!\New Year Special (2)",
    )

    groups = group_files(facts(rf"D:\Anime\{name}.mkv", 24, n) for n, name in enumerate(names))

    assert sorted([each.id for each in group.files] for group in groups) == [[0], [1, 2, 3]]
