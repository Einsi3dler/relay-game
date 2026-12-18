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
any game. One per line, lower case. Its source and licence are recorded at the
top of the file.
