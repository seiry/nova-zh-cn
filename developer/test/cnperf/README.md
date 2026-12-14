# cnperf: the Chinese add-on's cache and text-path fixes, end to end

`sh test/cnperf/run.sh` builds the PC simulator twice, once from a baseline commit (`BASE`, default the
commit before these fixes) and once from the working tree, runs both through the same screens and
checks the list below. It writes `out/test/cnperf/report.txt` and the screenshots it compared.

## How each fix could go wrong, and the check that catches it

| # | Fix | Failure mode | Check |
|---|---|---|---|
| F1 | prefill writes the 16-bit slot tag | prefilled glyphs still miss, or land under another font's tag and draw the wrong character | with prefill, home needs fewer card reads than with `NOVACN_NOPREFILL=1`; every screenshot is byte-identical to the baseline |
| F2 | CJK code points skip the built-in font scan | a font that does hold a high code point (S9 icon fonts use U+E000.., `€` is U+20AC) loses it | screenshots identical on home, classic menus and S9 pages with icons; ms/frame drops |
| F3 | measuring does not load glyphs | measured width differs from drawn width (centred and right-aligned text moves); a code point missing from the pack measures differently from its `?` fallback | screenshots identical; fewer card reads on screens that measure text they never draw |
| F4 | S9 help wraps per code point, breaks between CJK characters, shrinks to fit and clips | Chinese help still overflows the box; a long help (English too) runs over the DISP. control; English help that fitted wraps differently from before; a multi-byte character is cut in half; the decoder reads past the terminator | Chinese help shows a second line inside the box; the long help (`Z4,3,1,2`) leaves no text beside DISP. or right of the box in zh and en, and the same check fails the baseline; the short English help is identical to the baseline; AddressSanitizer runs the help screens clean |
| F5 | fetch failures | the first allocation at arena offset 0 is treated as a failure; a failed or short read leaves a hole, a half-overwritten victim or a truncated glyph; an unreadable card is retried for every glyph in every frame, or never again | with `NOVACN_NOPREFILL=1` every miss is fetched on the first try (misses == fetches); with the card gone after load (`NOVACN_FAILIO=1000000`, clock running) open attempts land between 6 and 40 in 200 frames; after 5 failed opens (`NOVACN_FAILIO=5`), or with every third glyph read one byte short (`NOVACN_SHORTREAD=3`), the S9 page ends byte-identical to a clean run |
| all | | the cache cliff moves the wrong way; a run silently falls back to English and "passes" | every Chinese run must report one pack load, no load failure and a clean exit; card reads at 47104 B and 45056 B, and the new 47616 B release arena against the old 47104 B, are no higher than the baseline and above zero; screenshots identical at both arena sizes, except where the tree changed on purpose since the baseline: the classic preview help (488..712 x 330..400), the Interface list scrollbar thumb (478..487 x 80..440) and the S9 Interface rows below the old last row (170..712 x 285..430), which gained the Shutter sound rows; `inboxes.py` checks that every differing pixel lies in those boxes |
