# cfglook: the selected look across restarts, card changes and older releases

`NOVA.CFG` keeps the selected film. `look=` stays in NOVA 1.0.0's numbering (its 96 built-in looks, then the card's
`LOOKnn.GXL` looks in file order), so an older release reads the same film. A built-in look newer than 1.0.0 is written
as `look=0` plus `lookname=`, and a card look adds `lookname=` and `lookfile=` (the nn of `LOOKnn.GXL`). Selecting a
film goes through `feat_select_look()`, which reports failure when the film's table does not load and puts the
previous look back.

`sh test/cfglook/run.sh` builds the host simulator with AddressSanitizer, gives it a card folder (`SIM_CARD`, which
holds `NOVA.CFG` and the `LOOKnn.GXL` files), restarts it between steps and writes `out/test/cfglook/report.txt`. It
needs the 330-record `out/NOVALUTS.BIN` (`test/leica/run.sh` builds it) and the NOVA 1.0.0 pack in
`tmp/nova-1.0.0/NOVALUTS.BIN` (`test/leica/run.sh` downloads it).

## How it could go wrong, and the check that catches it

| # | Failure mode | Check |
|---|---|---|
| C1 | a look added after 1.0.0 is saved under a number an older release reads as another film (a card look) | Leica Vivid saved: `look=0`, `lookname=Leica Vivid`, no `lookfile=`; after a restart Leica Vivid is selected again |
| C2 | removing one card look moves the saved card look onto its neighbour, or onto a built-in look of the same name | card looks `Alpha` and `Portrait 400` (also a built-in name), the second saved: `look=98`, `lookfile=2`; `LOOK01.GXL` removed and restarted: the card look `Portrait 400` is selected, not the built-in one |
| C3 | a card look's name carries a line break into `NOVA.CFG` and sets another key | card look named `Evil` + newline + `hud=0` saved: one `hud=` line only, `lookname=Evil?hud=0`; after a restart that card look is selected |
| C4 | a `NOVA.CFG` written by NOVA 1.0.0 (`look=97`, no name) loses its card look now that there are more built-in looks | `look=97` with one card look: after a restart the card look is selected |
| C5 | two card looks share a name and the saved file number is gone: a guess picks one | both named `Twin`, `lookfile=7`: no look; `lookfile=2`: the second `Twin` |
| C6 | the card is swapped for one with an older pack mid-session: the film is reported loaded though its table never loaded, and the failure sticks after the right card is back | with the 1.0.0 pack, selecting Leica Vivid fails and `Portrait 400` stays selected; with the 330-record pack again the same selection succeeds, also when no look was selected before (nothing else reloads a table in between) |
| C7 | the Off canister on the LUMIX shelf (look 0) plays the loading animation, which reads `looks[-1]` | with a film selected, Off loaded from the LUMIX shelf: no look selected, and AddressSanitizer reports nothing |
| all | a step fails and the suite still says ALL PASS | every simulator run must exit 0 with an empty AddressSanitizer log, and all thirteen checks must print PASS |
