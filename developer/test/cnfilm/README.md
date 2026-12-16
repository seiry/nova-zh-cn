# cnfilm: Chinese film taglines read from the card, and CJK line breaks in ui_wrap

`sh test/cnfilm/run.sh` builds the PC simulator from the working tree and from a baseline commit (`BASE`, default the
commit before this change), packs `out/NOVAZH.BIN` with `cn/tools/mkzh.py`, and checks the list below. It writes
`out/test/cnfilm/report.txt` and the screenshots it compared.

The 96 film taglines are not resident like the other translations: they would take ~5 KB of the glyph arena and push
the S9 menus over the card-read cliff (cn/README.md). They live in a card-only section of NOVAZH.BIN (v2 header) and
`tr_card()` reads one record when the film on screen changes, into a two-entry cache.

## How it could go wrong, and the check that catches it

| # | Failure mode | Check |
|---|---|---|
| T1 | a tagline stays English or draws blank: its key differs from the drawn text (filmdb.c cuts taglines at 48 bytes, some end in a space), `tr_card()` is not wired through the add-on, the pack has no card section, or the subset font lacks a character | mkzh fails when a filmdb.c tagline has no card translation or a glyph draws nothing; on all 97 films (96 + no film) the shelf and details tagline bands differ from English and carry ink; every glyph missed during the tour was read from the card |
| T2 | the shelf rereads the card every frame: the cache never hits, or a missing translation is not remembered | the card opens as often after 220 still frames as after 20, with one card-string read |
| T3 | paging A, B, A reads A twice, or the second slot overwrites the string the first caller still draws | after R, L the shelf screenshot is byte-identical to the first visit, with one card-string read per distinct film |
| T4 | the card fails during the record read: garbage, a half-copied record, or English forever | film A settled, then the opens right after it fail (`NOVACN_FAILFROM`, `NOVACN_FAILIO=3`): film B's tagline read is retried and the shelf ends byte-identical to the clean run |
| T5 | a damaged record (no terminator, bytes past the record) is drawn past its end | a pack copy whose records are filled with non-terminated UTF-8 runs clean under AddressSanitizer |
| T6 | an older v1 pack (no card section) stops Chinese from loading | a pack copy with the version set to 1 loads (one load, no failure) and draws the tagline in English |
| T7 | ui_wrap's CJK breaks or the new `tr()` calls change English | all 574 English shelf and details frames, the menus and the S9 help are byte-identical to the baseline (on the shelves that gained films, `LEICA` and `FUJI` of `gen/looks_lib.py`, the baseline's films keep their name and tagline bands and the films after them are new); on the Interface page (`cif`) only the list scrollbar thumb (x 478..487) may differ, since the page gained the Shutter sound rows (`test/cnperf/inboxes.py`) |
| T8 | a Chinese text wrapped by ui_wrap still runs as one cut line | HLG's details tagline takes two lines inside 360 px and adds no `…` cut (`text cuts` in the host stats) |
| T9 | the glyph arena shrinks enough to move the cache cliff | build-cn.sh reports the release arena; test/cnperf passes (card reads, zh frames identical apart from the preview help that now wraps) |
