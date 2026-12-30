# TMDB (episode lists, titles and artwork)

[TMDB](https://www.themoviedb.org) is the database Plex uses. Kura asks it for what anime
databases don't have in Plex's shape: every season with its episodes, their titles and air dates,
the specials in season 0, films, and posters. It's how Kura knows which episodes are missing, and
what to name files so Plex agrees. AniList ([anilist.md](anilist.md)) works out which anime a file
is; TMDB fills in the episodes.

## The key

TMDB needs a key, and it's the owner's own (the repo is public, so no key is ever in the code).
A free TMDB account has two under **Settings › API**; Kura takes either:

- the **API Read Access Token** (long, the one Setup asks for), sent as
  `Authorization: Bearer …`;
- the shorter **API Key** (32 hexadecimal characters), sent as `?api_key=…`.

Setup's Tools step and later Settings have the box for it (`app/src/components/tmdb-key.tsx`).
`PUT /tmdb` checks the key with TMDB (`GET /3/authentication`) and keeps it only if TMDB accepts
it; offline, nothing is kept and Kura says to try again online. A key added after the library was
scanned has every file AniList alone matched, and every one that waits for a match, identified
again (`identify_again`), by a scan Kura starts then: the first land in TMDB's seasons, and TMDB
may know the others. The owner's own choices keep their anime.
`DELETE /tmdb` forgets the key: titles found on TMDB keep their lists, and new files of their
anime still join them.

[kura/credentials.py](../../engine/src/kura/credentials.py) keeps it in the data folder's
`credentials.json`, encrypted by Windows for the signed-in user (DPAPI, `CryptProtectData`): it is
never in `kura.db`, so no export or backup carries it, and the file is useless on another PC or
account (Kura then asks for the key again). Home shows "TMDB connected · key ending ab12", and
Kura works without a key: it still identifies each anime with AniList, without episode titles.

## What Kura asks

[kura/tmdb.py](../../engine/src/kura/tmdb.py), through [kura/web.py](../../engine/src/kura/web.py):

| Request | For |
| --- | --- |
| `GET /3/authentication` | Checking a key |
| `GET /3/search/tv?query=…&first_air_date_year=…` | Finding a show |
| `GET /3/search/movie?query=…&primary_release_year=…` | Finding a film |
| `GET /3/tv/{id}`, then again with `append_to_response=season/0,season/1,…` (20 at most per request) | A show with every episode of every season |
| `GET /3/tv/{id}` alone | What a show calls its seasons (kept a week) |
| `GET /3/movie/{id}` | A film (and one only TMDB knows, as the owner chooses it) |
| `GET /3/tv/{id}/alternative_titles`, `GET /3/movie/{id}/alternative_titles` | The other names a show or film goes by, when a name AniList can't find leads TMDB to it |
| `GET /3/tv/{id}/images`, `GET /3/movie/{id}/images` with `include_image_language=en,ja,null` | The posters to choose from for a title (kept a day) |
| `https://image.tmdb.org/t/p/w342{poster_path}` | A poster |

[kura/core/catalog.py](../../engine/src/kura/core/catalog.py) turns the answers into plain
values (`Show`, `Episode`, `Film`, `Hit`). Besides the episode list, a show's and a film's
answers carry what a title's About panel shows, which Kura keeps on the title's row: its
synopsis (`overview`), genres (animation goes without saying), the first of its
`production_companies`, its status in Kura's words (finished, airing, coming, cancelled; a film
being made is coming), its latest episode so far (of its seasons: `last_air_date` can be a
special's, years on) and its `episode_run_time` (a film's `runtime`), and each episode's own
`overview` and `still_path`, which an episode's details show: the still comes from the image
server at its own size (`original`; TMDB's other sizes of a still are 300 wide at most), once,
when a card first shows it. Films are looked up again weekly, as finished
shows' lists are, so what's kept of them stays current too.

## When AniList can't find a name

AniList's search needs every word of a name in one of an entry's names; TMDB's search is more
forgiving and knows names in more languages (its alternative titles). So when nothing AniList
finds for a group of files is sure, `_through_tmdb` in
[kura/identify.py](../../engine/src/kura/identify.py) asks TMDB for the ways the name reads (three
at most; films as films, a show's episodes as shows, specials as both), and scores the best
three of each answer against the files (`tmdb_fit` in
[kura/core/identify.py](../../engine/src/kura/core/identify.py)): the names, the year, film or
show, Japanese animation. A film named only nearly as TMDB's is sure by a year that is TMDB's own,
never by the one next to it, as with AniList's entries ([anilist.md](anilist.md), "When a name
finds nothing"). The first one's alternative titles are fetched when its own names fit less than
surely: `Bola de Dragon Z` is one of Dragon Ball Z's. Each that fits well enough is asked of
AniList by TMDB's names for it, unless it's an entry AniList found for the files already
(`pick_hit`, as a title's TMDB show is picked), and AniList's entries become guesses scored as if
the files bore TMDB's name, no surer than TMDB's fit (`through_tmdb`), with "TMDB knows it as …"
first among their reasons. A sure one is matched; the rest wait on the review screen, whose
search asks TMDB the same way, and shows what AniList finds while TMDB is away. An entry is TMDB's
film of another year only when it goes by its name: a series' films are named much alike, and
I Choose You! of 2017 isn't The Power of Us of 2018, which TMDB finds by its German name and
AniList's search doesn't.

A show or film AniList doesn't list at all is TMDB's alone: The Red Turtle, a co-production of
Studio Ghibli's with French and Belgian studios, isn't on AniList by any of its names. When none of
the entries AniList finds by TMDB's names is the show or film TMDB found (`pick_hit` again) or goes
by its name, an animated one is a guess of its own (`tmdb_alone` in core/identify.py): scored as
AniList's entries are, by every name TMDB knows it by, no surer than TMDB's fit, with "Only TMDB
knows it" first among its reasons. AniList's namesake of a find is the one an anime library means,
and live action never is. Its episode count and length can't be checked as an entry's are, so it's
sure only when the files' year is its year (The Red Turtle (2016) is); otherwise it waits for the
owner, first among the guesses. Its title has TMDB's list and no AniList entry (`anilist_id` is
empty, till a file matched to an AniList entry of the same show or film gives it one), so it's a
franchise of its own, with nothing missing from it, and its About panel is TMDB's. On the review
screen the owner chooses it by TMDB's kind and number (`tmdbType`, `tmdbId`) instead of an AniList
entry's.

A file named by its own title and no more, read as a film or as a special
(`Mewtwo Returns Special`), may be an episode or a special of the show whose folder it's in, or
whose name its own starts with (`Pokemon.Mewtwo.Returns.2000.DVDRip`). It's surely that when TMDB's
list of the show has the title, asked before any film when it's shorter than one and gives no year,
and otherwise once no film is called so (`_of_its_show`, `_after_its_show`). When the list hasn't,
the file waits, and the folder's show is one of its guesses ("It's in this series' folder"): a
special there is hardly another show's, so the show comes first for one, and after the films for a
film.

## A long show's seasons

A long show's seasons go by names more than numbers: `Pokemon Orange Islands - 05`, or a folder
called `Orange Islands`. AniList has several of them in one entry; TMDB has each, and its details of
the show give their names (`season_names`).
[kura/core/seasons.py](../../engine/src/kura/core/seasons.py) finds the season a text names, by its
name with the show's before it or without ("Adventures in the Orange Islands"), or by a number alone
(`Pokemon\2`). A number in the file's name or its folder counts before any season's name; half a
name that two seasons share ("Johto") is neither's; and the files' numbers have to fit the season,
from 1 in it or counted through the show.

- **An AniList entry of several seasons.** A later entry's files count on from its first episode
  (`_in_a_part` in [kura/core/placing.py](../../engine/src/kura/core/placing.py)), and may give the
  show's seasons (`Pokemon XY - S18E05`) or the entry's own (`Pokemon Advanced Generation - S02E05`
  is Pokémon's season 7). A series TMDB has only as a show's later seasons is that show
  (`_goes_on_with`): "Pokémon: Black & White" is Pokémon's from season 14 on.
- **One series, several seasons.** Many a release calls a run of seasons by the first one's name:
  `Pokemon The Johto Journeys - 001` to `158`, of a season of 41. Files that start in that season
  and end well past it count on from its first episode into the seasons after it (`goes_on_from`).
- **Parts counted from 1.** A folder that's one part of a show, by a name none of TMDB's seasons
  has (`Pokemon\Johto\05`), may count from 1 again, so its numbers say nothing alone. They count
  when they run on through the show, by the folders beside it (`counted_on`, `run_on`); otherwise
  the files wait. The owner's choice of the show and a season then places the whole folder: its
  files count one way, from that season's first episode on.
- **Another name.** A show the files call by a name nobody lists (`Pokemon Kanto - S01E05 -
  Showdown in Pewter City`) is known by its episodes' own titles (`told_by_titles`), when one show
  alone of the first three guesses has them: three of them, or fewer that say enough at their own
  numbers.

## Placing a show's files

By season and number (`S02E05`, or `05` in a `Season 02` folder; `Season 2\205` when all of the
folder's give both in one, and with no season's folder when they're several seasons', each from its
first episode on: `gives_both`), by a later entry's first day, or by a number counted straight
through the show (`numbered_through` for a season's folder that does). A file as long as a film
isn't the episode a number alone says it is, and two files that land on one episode with different
numbers are both left for the owner (`- 05` and `S01E05` are one number, so they're copies).

The files' own titles are weighed in after their numbers
([kura/core/own_titles.py](../../engine/src/kura/core/own_titles.py)): releases leave out episodes
that never aired abroad, end seasons elsewhere, or count a special among them. `Pokemon - S01E18 -
Tentacool and Tentacruel` is TMDB's S01E19 when that's the one called so, and a file beside it whose
title says nothing goes as the ones around it do: one on as well, or left for the owner where the
ones before and after it disagree. [kura/core/listed.py](../../engine/src/kura/core/listed.py) finds
an episode by its title however it's written: with the show's name, a part in words or digits, or a
letter wrong. A title that fits two episodes, or fits its own number's nearly as well, moves
nothing.

A special or an OVA goes into season 0:

- by its number there (`S00E03`, or `03` in a `Specials` folder), unless the titles beside it show
  that the release counts its specials its own way. A number that ends its own name
  (`Mega Evolution Special 2`) isn't that;
- by its AniList entry's first day or names, or its own name among the show's specials, or its
  episodes (`Special 06 - The History of Trunks`). One that comes every year
  (`New Year's Special (2016)`) is only the one of its year;
- several in one file by their numbers (`S00E01-E02`), or by the story when TMDB lists it in parts
  ("The Legend of Thunder! (1)" to "(3)") and the file is as long as they are together. A file that
  is one of the parts goes to that one;
- one in several files (`Mewtwo Returns - Part 1`, `- Part 2`) as the same special each. They're
  its pieces and no copies of each other (see [architecture.md](../architecture.md)).

One the show's list doesn't name is looked up by its own name ([anilist.md](anilist.md)), and is
a title of its own. TMDB often keeps such a one-off among its films: it's still an OVA or a
special, as AniList calls it, one video with the film's facts and no episodes. The
owner's choice of a film or a one-off for one of several files alike is that file's alone, with its
other pieces; the others wait.

## Limits and errors

TMDB allows dozens of requests a second; Kura asks far fewer. `kura/web.py` gives a busy (429) or
briefly failing (5xx) service a few more tries, waiting as long as it asks (Retry-After) up to two
minutes, and turns everything else into a sentence: "TMDB didn't accept the key (…)", "Kura
couldn't reach api.themoviedb.org (…)". A lookup AniList or TMDB can't answer holds up only the
files it was for: the scan goes on with the rest, says so, and the next one asks again (`_Missed`).
Files a service refused, which may be about their name alone, wait on the review screen meanwhile,
unless they had a match. Two failed lookups in a row mean the service is away: the scan places what
it's sure of, and asks nothing of the owner.

## Terms and credit

TMDB's API is free for non-commercial use with attribution. Kura shows "This product uses the TMDB
API but is not endorsed or certified by TMDB" with TMDB's logo beside it, smaller than Kura's own,
in Settings, under About and under Titles and artwork: `components/tmdb-credit.tsx`.
The logo is TMDB's "alt short" file from its logos page, unchanged (`app/src/assets/README.md`);
it's the one picture the repo carries that isn't Kura's own (the owner's call, 2026-10-12), and
the third-party notices say it's TMDB's.

## Tests

No test reaches TMDB: `tests/fake_web.py` answers instead, and `tests/tmdb_data.py` builds TMDB's
answers in TMDB's shape (Dragon Ball Z's nine seasons, a 22-season show, Pokémon's first five with
their names, films, searches). `tests/test_long_shows.py` puts a library of Pokémon through the ways
releases name a long show, its films and its specials.
