# Notices and licenses

This product bundles derived statistical data. All typed text stays on the
user's laptop and is never sent to a network service.

## Sources

- **dwyl/english-words** — base English word list (`words_alpha.txt`).
  License: Unlicense / public domain.
  https://github.com/dwyl/english-words

- **wordfreq 3.1.1** — word frequency estimates, called from Python at build
  time. Code license: Apache-2.0. Data license: Creative Commons
  Attribution-ShareAlike 4.0. Attribution: Robyn Speer, "wordfreq".
  https://github.com/rspeer/wordfreq

- **Wikipedia** — formal and food-domain text extracts. License:
  CC BY-SA 3.0/4.0 depending on article revision. Attribution: Wikipedia
  contributors. Used as the approved substitute for Project Gutenberg, which
  was unavailable at build time.
  https://en.wikipedia.org/

- **Peter Norvig / Google Web Trillion Word Corpus** — 258,200 English bigram
  counts (`count_2w.txt`), used as a log-scaled general-language baseline for
  next-word context. The counts are derived from the Google Web Trillion Word
  Corpus distributed by the Linguistic Data Consortium; Norvig's accompanying
  code is MIT licensed. Attribution: Peter Norvig.
  https://norvig.com/ngrams/

- **OpenSubtitles-derived film subtitle corpus** (`nytes1/subtitles-and-ads-of-550-films-with-acb-ratings`)
  — informal n-gram sample. Kaggle dataset license: MIT. Original subtitles
  originate from the OpenSubtitles project and are attributed accordingly.
  https://www.kaggle.com/datasets/nytes1/subtitles-and-ads-of-550-films-with-acb-ratings
  http://www.opensubtitles.org/

- **MDN Web Docs** — technology vocabulary. Prose license: CC-BY-SA 2.5.
  Code examples: CC0 (added on or after 2010-08-20) or MIT with attribution
  (earlier). Attribution: MDN contributors.
  https://github.com/mdn/content

- **Stack Exchange** — Stack Overflow tag counts. License: CC BY-SA 4.0 with
  attribution. Attribution: Stack Exchange network contributors. Source links
  and author credit requirements are documented by Stack Exchange.
  https://stackoverflow.com/help/licensing

- **Kaggle `krishnadubeyyy/autocomplete-keywords-10-english-markets`** —
  phrase fixture for high-confidence continuations. License: CC BY 4.0.
  Attribution: Krishna Dubeyyy.
  https://www.kaggle.com/datasets/krishnadubeyyy/autocomplete-keywords-10-english-markets

## Note on wordfreq

wordfreq's own documentation says not to convert its wordlists to CSV because
CSV has no place for attribution. This product does not redistribute the raw
wordfreq wordlist; it computes derived scores inside this Python build script
and records attribution in this file.
