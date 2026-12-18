# Word lists

Server-side only. Nothing in this folder is ever sent to a browser: Short Fuse
checks words against it, and Hive Mind uses it to tell a typo from a real
word. Read through `backend/wordlist.py`, never directly.

## enable.txt

**ENABLE** (Enhanced North American Benchmark LExicon), the public-domain
English word list: 172,823 words, one per line, lower case `a` to `z` only.

- Source: `https://raw.githubusercontent.com/dolph/dictionary/master/enable1.txt`
- Downloaded: 18 December 2026
- SHA-256: `3f16130220645692ed49c7134e24a18504c2ca55b3c012f7290e3e77c63b1a89`
- Licence: public domain.

It is North American but carries many British spellings too (`colour`,
`harbour`, `yoghurt` are all in it). It has no proper nouns.

## blocked.txt

Words that are refused in Short Fuse and never dealt, shown or suggested by
any game: slurs, obscenities and sexual terms. 393 words, one per line, lower
case `a` to `z` only; 263 of them are in ENABLE. The source, licence and
attribution are also recorded at the top of the file, in `#` comment lines.

**Part 1** (275 words) is adapted from the English list of the List of
Dirty, Naughty, Obscene, and Otherwise Bad Words.

- Source: `https://raw.githubusercontent.com/LDNOOBW/List-of-Dirty-Naughty-Obscene-and-Otherwise-Bad-Words/master/en`
  (repository `https://github.com/LDNOOBW/List-of-Dirty-Naughty-Obscene-and-Otherwise-Bad-Words`)
- Downloaded: 18 December 2026
- SHA-256 of the downloaded `en`: `af851ecef1d5f212caba17339b12ac39cc2fef7d78c74876f67237644fcee8bd`
- Copyright (c) 2012-2020 Shutterstock, Inc.
- Licence: Creative Commons Attribution 4.0 International (CC BY 4.0),
  `https://creativecommons.org/licenses/by/4.0/`, as stated by the
  repository's own `LICENSE` file and README. It allows copying and adapting
  for any purpose, provided the creator, the copyright notice, the licence,
  its disclaimer of warranties and a link to the material are kept, and any
  changes are indicated. The list is provided as-is, without warranties.
- Changes: only entries that are a single word of the letters `a` to `z`
  were kept (128 phrases and entries with digits, hyphens, apostrophes or
  other characters were dropped), lower-cased and sorted.

**Part 2** (118 words) was written for this project, because Short Fuse
treats plurals and other forms as separate words (docs/SHORT_FUSE.md §5.1):
the forms of part 1's slurs and obscenities that ENABLE contains (`cunts`,
`fucked`, `whores`), and a few slurs part 1 lacks (`gook`, `wop`, `yid`).
Forms that are also ordinary words (`butter`, `scatter`, `cocky`, `titter`,
`rapier`, `spicy`) are left out, and so are words with an ordinary meaning
as well as an offensive one (`chink`, `dyke`, `retard`).

Matching is exact, so a blocked word inside a longer word (`ass` in `class`)
blocks nothing. Short Fuse also never deals a prompt that is itself a blocked
word (`ass`, `sex`).
