# cnbatch: a new screen's Chinese glyphs in one card pass

On the camera a screen change looked like the menu was being painted from top to bottom. The menu is drawn in ten
48-row bands and each band goes to the screen as soon as it is drawn; every glyph a band needed and the cache did not
hold cost its own open, two seeks, two reads and a close before the band could go out.

`menu_frame()` (src/menu.c) now draws a band with glyph fetches deferred. A band that needed a glyph is kept back,
the frame carries on, and once every band has been drawn `i18n_fetch_deferred()` reads the glyphs of all the bands
it kept back in one open: per font one read of the index span and as few blob reads as the band buffer allows
(the blobs are in glyph order, gaps under 16 KB are read through). Only the bands it kept back are drawn again.

`sh test/cnbatch/run.sh` builds the PC simulator from `BASE` (default `7353a36`, the commit before the batch: since it merged, `main` has it too) and from the working tree with the same
pack and runs both through the same screens. It writes `out/test/cnbatch/report.txt`.

## How it could go wrong, and the check that catches it

| # | Failure mode | Check |
|---|---|---|
| B1 | a glyph lands at the wrong place in the arena or reads the wrong bytes (index span off by one, a blob read from the wrong chunk offset, font groups mixed up): wrong characters | every scene ends byte-identical to the baseline, at the release arena and at a small one |
| B2 | the batch does not take over: misses are still fetched one by one in the second pass | io opens and io reads per scene at most a third of the baseline's on every scene that reads the card at all |
| B3 | a band kept back is never shown again (the screen keeps the old page in that band) | B1 compares the final frame; every band of a cold S9 page goes out in the frame that changed the screen (`NOVACN_BANDS` prints bands sent per frame) |
| B4 | the arena fills up while the batch runs: glyphs fetched early in the batch evicted for later ones, a loop that never ends, offsets past the 64 KiB slot limit | a 36864 B arena (smaller than one S9 page's working set) ends byte-identical to the baseline at the same size and exits |
| B5 | the card fails during the batch: a half-filled entry drawn as garbage, or the card retried in every frame | `NOVACN_FAILIO=5` and `NOVACN_SHORTREAD=3` recover to the clean frame; with the card gone after load the open attempts in 200 frames stay in the old 6..40 window |
| B6 | deferral stays on after the frame (an early return): text drawn outside the menu (toasts, the HUD preview) shows blanks for good | after closing the menu from a cold page, the HUD preview frame is byte-identical to the baseline |
| B7 | drawing band 0 twice breaks the touch targets it records | a tap scripted on a cold page lands on the same row as in the baseline (final frames identical) |
| B8 | the scratch copy reads or writes out of bounds | AddressSanitizer over the cold S9 pages and the Interface page, clean |
| B9 | misses are counted once per draw instead of once per glyph, so the stats lie | without prefill, misses == fetches on the home screen |
| B10 | a full probe window hands a queued (len 0) entry to another glyph: the queued glyph drops out of the batch and is counted twice; or a damaged index entry wraps the offset check and the batch copies from outside the window | built with a 2-entry probe window (`-DCN_PROBE=2`): home, S9 Interface p1 and the page flips end as the baseline, and without prefill misses == fetches. The offset check takes the length before it scales the offset (`blob_ok`) |
| B11 | a read error in bytes the batch read through but no glyph needed (a bad sector in a gap) holds the card, so glyphs a per-glyph read would get stay blank on every retry | `NOVACN_FAILBIG=1` fails every read over 1023 B after the load: the first frame of a cold S9 page is byte-identical to the clean run |
