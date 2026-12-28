# anitopy (reading file names)

[anitopy](https://github.com/igorcmoura/anitopy) 2.1.1 turns an anime file name into its parts:
title, episode number, season, year, release group, resolution. It is a Python port of Anitomy,
the parser behind Taiga, and knows fansub and scene naming. Kura wraps it in
[`kura/core/names.py`](../../engine/src/kura/core/names.py) and adds its own rules.

## Why anitopy

On 2026-10-10 three parsers read the same 33 real-world names (the design boards' examples plus
common fansub and scene patterns):

| | Good at | Wrong on |
| --- | --- | --- |
| **anitopy 2.1.1** (chosen) | Absolute numbers (`Yu Yu Hakusho 112`, `HxH (2011) - 148`, `Dragon Ball - 001`), groups, resolutions | Type words left in titles (`Hellsing Ultimate OVA`, `Cowboy Bebop - Session`), bare `05.mkv` |
| guessit 4.4 | Scene names, stripping type words | Turns absolute numbers into seasons (`112` → S01E12, `001` → season 0, `(2011)` → season 2011): dangerous for anime |
| aniparse 2.0 | Uses folder names | Loses episodes in `Death_Note_07`, scene `S01E131`, and `Kai - 98 - The Final Battle` |

anitopy hasn't had a release since 2022, but it is small, pure Python, and does the hard part best.
Kura's rules cover its gaps, and the tests pin the behaviour, so swapping parsers later is safe.

## What Kura adds

`parse_name` puts four readers together: anitopy, [`scene.py`](../../engine/src/kura/core/scene.py)
(a release's name by its parts), [`folders.py`](../../engine/src/kura/core/folders.py) (what the
folders say) and [`pieces.py`](../../engine/src/kura/core/pieces.py) (an episode in several files).
It takes how long the file is too, once the scan has read it, which tells a film from an episode
where the name may be either's. What a name doesn't clearly say is left out: a wrong season puts a
video in another's place, and one not known waits for the owner.

- **Folders.** A `Season 03` (`Season Three`, `Third Season`, and other languages' `Staffel 3`,
  `Saison 3`, `Temporada 3`, `Stagione 3`) or `Specials` folder gives `folder_season`; the show
  folder above it (`Dragon Ball Z (1989)`) gives `folder_title` and the year. A season's folder
  named after its show gives both: `[Anime Time] My Hero Academia Season 02`,
  `Kimetsu no Yaiba 2nd Season` and `Kimetsu no Yaiba S2` are the show and its season, and so is
  `Attack on Titan (Season 2)` (`Attack on Titan S01-S04` holds several, so it gives none). A disc
  of one (`Season 2 Disc 1`, `Season 2\Disc 1`) gives it for files with a code or a title of their
  own, as bare numbers may count from 1 again on each. A folder of a show's films or specials
  (`My Hero Academia Movies`, `OVA`, a release's `3. TV Specials`) is passed over for the folder
  above, its own first words the show only when that one names none (they needn't be a show's:
  `Anime Movies`). A bare number in one is a special, and among films a film no name says which of,
  which waits for the owner; a file with a name of its own keeps it. A release counts its films and
  OVAs its own way, so such a folder is no season 0, and `Toradora! + OVA` holds the show as well,
  so it isn't one. A folder name's tags at its end go when they hold a release's words or a number
  (`[Anime Time] Boku No Hero Academia (My Hero Academia) (S01-S07+Movies+OVAs) [BD]` is
  `Boku No Hero Academia (My Hero Academia)`), a year among them kept; a name's own brackets stay
  (`Fate stay night [Unlimited Blade Works]`). General folders (`Downloads`, `Extras`, `TV`…) never
  count as titles, and one in a show's that only says how its files are kept (`Old rips`, `DVD`,
  `001-050`) says nothing.
- **Seasons called by a name.** `Season 01 - Indigo League`, `Pokemon\02 - Orange Islands` and
  `Pokemon Orange Islands\Pokemon - 05` give the season's own name (`season_name`), and so does a
  folder that's only a number (`Pokemon\2`). Which season that is, TMDB's names for the show's
  seasons say ([tmdb.md](tmdb.md)). A folder in a show's with a name of its own may also be an anime
  apart from it, so the show is kept as `inside`.
- **Episode codes decide.** A name with an episode code is an episode (a special in season 0),
  whatever its own title says: `S04E07 - A Sappy Ending` is no ending, and a year after the code is
  no show's. Codes for several episodes are read however they're written (`S00E02-E04`, `S01E05+06`,
  `S01E05 & E06`, `S01E05.S01E06`, `1x05-06`, `1x05x06`, `Episode 5 & 6`), and so is one written out
  (`Season Two Episode 5`). `S01E13.5` is a recap, a special with no number of its own, and
  `S00E05b` says which of several files it is.
- **Numbers first.** `05 - Showdown in Pewter City`, `[05] Showdown…` and `S01 05 Showdown…` in a
  show's or a season's folder, and `Episode 05 - …` anywhere, start with the episode's number, and
  what follows is its own title (`_number_first`). A list's number before a film goes (`01 -
  Pokemon - The First Movie (1998)`), and one that's a title's own stays (`12 Kingdoms`, `91 Days
  - 03`).
- **Two numbers.** `Pokemon 101 - Episode 1` and `Pokemon - 02 - Episode 2` say one thing twice.
  `Pokemon - 02 - Episode 5` may be season 2's fifth or a second episode called so: the show's other
  files tell (`told_apart` in [identify.py](../../engine/src/kura/core/identify.py)).
- **Own titles.** A file named by its own title and no more in a season's folder, or in one of a
  show's specials (`Season 01\Showdown in Pewter City`, `Specials\Mewtwo Returns`), is that episode
  or special of the folder's show (`_own_name`), found by its title in the show's list. In any other
  folder it's read as a film until TMDB's list says otherwise ([tmdb.md](tmdb.md)). In a season's
  folder the title may come before the number (`Showdown in Pewter City - S01E05`:
  `own_title_first`), and a show be called by its initials (`mha.s01e05`: `short_for`).
- **Years beside a number.** A year before an episode's number is the show's
  (`Pokemon (1997) - 105`). After it, it's as often the episode's own, so it's kept as a hint
  (`dated`), and one in the episode's title is the title's. A folder's year is the season's own
  after a later season's number (`Pokemon Season 02 (1999)`). What a name says after its show's year
  is its own title (`Pokemon (1997) - Mewtwo Returns`, `… - Mega Evolution Special 2`:
  `past_its_year`), a release's words aside.
- **Copies.** `(copy)`, ` - Copy` and ` (2)` are removed before parsing and set `is_copy`, unless
  Windows numbered a season's files so when they were renamed together (`Season 1\Pokemon (1)` to
  `(82)`: `_counted_by_windows`).
- **Kinds.** Episode, special (OVA, season 0, a PSA, `Mewtwo Returns (TV Special)`), movie (no
  episode number), extra (NCOP, NCED, PV, and a creditless opening or ending anywhere in the name,
  as `[SP02] NCED - 01`) or DVD file (`VTS_01_1.VOB`). A video called by its kind of extra and no
  more in a season's folder or a title's own is one too (`Season 01\Trailer 2`,
  `Akira (1988)\Interview`: `_called_by_its_kind`); in one of specials, `Deleted Scenes` and the
  like may be on the show's list, so they stay specials.
- **Clean titles.** Type and release words at the end of the title (`OVA`, `Movie`, `Session`,
  `final`) are removed, but not `End`, which anitopy reads as a release's wherever it is and
  titles end with (`Seraph of the End`); a title that is only a number becomes the episode.
  Scene names' dots are spaces (`Spy.x.Family.S01E01.1080p.WEB` is `Spy x Family`), and their
  source words (`WEB`, `BluRay`) are never an episode's title.
- **Numbered films.** A whole series' release numbers its films: `Dragon Ball Z - Movie 03 - The
  Tree of Might`, or without the dash, `My Hero Academia Movie 01 - Two Heroes`. anitopy reads no
  number after `Movie`, so that's all title to it; with a letter (`Movie 14b`) it takes the number
  for an episode's and the film's name for the episode's title. Either way Kura makes it a film
  titled `Dragon Ball Z: The Tree of Might`, with `series` `Dragon Ball Z`, leaving out what the
  release adds after the name (`aka Frieza`, a comma). The release's number counts its own films,
  not AniList's.
- **Films' other names.** A series' films share its name and tell themselves apart by a few words,
  so `The Movie` goes from the end of a title, but not where it tells one from the others (`The
  First Movie`, `Pokemon 3 - The Movie`, `Pokemon - The Movie 2000`). The other ways the name reads
  are kept too (`aka`): less of what a release writes after it (`Pokemon 4Ever - Celebi - Voice of
  the Forest` is `Pokemon 4Ever` as well), and in its show's folder the show's name before it
  (`Pokemon\Movies\Mewtwo Strikes Back`).
- **Films in a folder of films.** A bare number in a folder of a show's films is the release's
  count (`Pokemon Movies\03` is `Pokemon Movie 3`), and so it is in a library's `Movies\Pokemon`. A
  library's own folder of films makes a numbered file a film (`Movies\Pokemon 2`), unless it's
  shorter than 65 minutes, has an episode code, or is in a season's folder or one of series.
- **Discs and parts.** A disc's number is no episode's (`Cowboy Bebop Disc 1`), and neither is the
  place on it a ripper gives a video (`Akira_t00`: `ripped`). A film in parts (`CD1`, `pt1`,
  `Part 2` or `(1 of 2)` at the end of its name, or in folders of its own called so: `film_part`) is
  one film.
- **Pieces.** An episode or a special in several files says which each is at the end of its name
  (`The Legend of Thunder - Part 2`, `… CD2`, `… (2 of 3)`) or with a letter after its number
  (`S00E05b`): `piece`. Whether they hold one episode between them or are copies of it takes all
  their names and lengths (`pieces_of`; see [architecture.md](../architecture.md)).
- **Series told in parts.** One of four parts or more is an episode (`Golden.Boy.1of6`:
  `_counted_of_all`), and so is a part in a season's folder (`Season 1\Part 2`), unless files beside
  it have numbers of their own. One of fewer is a film's piece, or an OVA's, until AniList has a
  series or an OVA of as many episodes called so (`Golden Boy OVA - Part 2`: `told_in_parts`; see
  [anilist.md](anilist.md)).
- **Named OVAs.** `My Hero Academia OVA - Training of the Dead!` (or `OVA 2 - ...`, `Special
  - ...`) is a special of `My Hero Academia` named `Training of the Dead!`, which places it among
  the show's specials by name; `OVA - Kuro no Keiyakusha Gaiden - 03` is that OVA's third.
- **Specials by names of their own.** One called `Mewtwo Returns Special` and no more may be of any
  show, so its whole name is kept (`aka`) for the folder's show to say. A year in it is its own,
  before it too (`2000 Winter Vacation Special`: `dated`), as is a bare one in a folder of specials
  (`TV Specials\2000`).
- **A film named as its folder.** `Jujutsu Kaisen 0 (2021)\Jujutsu Kaisen 0 (2021).mkv` is that
  film, number and all, not episode 0 of Jujutsu Kaisen; a numbered film so filed is read as one.
- **Japanese names.** Full-width letters, digits and marks read as plain ones (`Re：ゼロ` is
  `Re:ゼロ`), and nothing else changes (`Ranma ½`). `第01話` or `第1回` is the episode (`第01集`
  and `第01话` too, as Chinese subtitle groups write them), `第2期` or `シーズン2` the season,
  `総集編`, `特別編` and `番外編` a special. A name that starts with them (`第01話 冒険の終わり`)
  takes its show from its folder. `劇場版` or `Gekijouban` starting a name is a film, the
  series' name in corner brackets after it read as part of the film's (`劇場版「鬼滅の刃」無限列車編`
  is `鬼滅の刃 無限列車編`). A show's name in lenticular brackets (`【推しの子】`), which anitopy
  takes for a group's, is the title when nothing else is.
- **Years in brackets.** `(1990 BluRay - 1080p)` gives the year, which anitopy passes over; a span
  (`1989-2019`) or a checksum doesn't.
- File-name values (`title`, `season`) and folder values (`folder_title`, `folder_season`) stay
  apart, because they can disagree: `Season 07\Naruto Shippuden - 143.mkv` has an absolute episode
  number. Matching decides: a season's folder whose files count on from the seasons before it
  places them by their numbers (`numbered_through` in
  [kura/core/placing.py](../../engine/src/kura/core/placing.py)).

## Things to know

- anitopy keeps its state in module globals, so `parse_name` takes a lock; never call
  `anitopy.parse` directly.
- anitopy 2.1.1's search for an episode's own title went round forever on a name whose only words
  after its episode are a dash and one more mark (`Dragon Ball Z - 01 - .x`), holding that lock:
  Kura puts in its own search, ending there as Anitomy's does (`_search_for_episode_title`). When
  anitopy moves past 2.1.1, the hang test in `tests/core/test_names.py` says whether it's still
  needed.
- `Part 2` as an episode's title is the part of a season it names (`S3 Part 2 - 03`), but not after
  an episode code (`S01E05 - Part 2`), which says where the file goes.
- anitopy fails on a name that ends with a word it looks for a number after (`… - 12 - A Very
  Special Episode`), and splits a number at its comma (`20,000 Leagues Under the Sea`): `_anitopy`
  reads the first without the word, and keeps the comma from it.
- anitopy ships no types; `engine/typings/anitopy/__init__.pyi` declares the one function Kura uses.
- Add every name that parses wrongly to `engine/tests/core/test_names.py` before fixing it.
