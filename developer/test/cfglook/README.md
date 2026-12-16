# cfglook: the selected look across restarts, card changes and older releases

`NOVA.CFG` keeps the selected film. `look=` stays in NOVA 1.0.0's numbering (its 96 built-in looks, then the card's
`LOOKnn.GXL` looks in file order), so an older release reads the same film. A built-in look newer than 1.0.0 is written
as `look=0` plus `lookname=`, and a card look adds `lookname=` and `lookfile=` (the nn of `LOOKnn.GXL`). Selecting a
film goes through `feat_select_look()`, which reads the film's table before it changes anything (`feat_select_variant()` does the same for a variant): when the read fails it
reports failure and nothing has changed (look, variant, LUT, grain hooks, the engine plan). A file of an earlier test
build of this branch (`look=97..` with `lookname=` and no `lookfile=`) is read correctly. No file is rewritten at start:
the current form is written at the next setting change, so keys of a later release survive until then.

`sh test/cfglook/run.sh` builds the host simulator with AddressSanitizer, gives it a card folder (`SIM_CARD`, which
holds `NOVA.CFG` and the `LOOKnn.GXL` files), runs it in the script's own shell, restarts it between steps and writes `out/test/cfglook/report.txt`. It
needs the 330-record `out/NOVALUTS.BIN` (`test/leica/run.sh` builds it) and the NOVA 1.0.0 pack in
`tmp/nova-1.0.0/NOVALUTS.BIN` (`test/leica/run.sh` downloads it).

## How it could go wrong, and the check that catches it

| # | Failure mode | Check |
|---|---|---|
| C1 | a look added after 1.0.0 is saved under a number an older release reads as another film (a card look) | Leica Vivid saved: `look=0`, `lookname=Leica Vivid`, no `lookfile=`; after a restart Leica Vivid is selected again |
| C2 | removing one card look moves the saved card look onto its neighbour, or onto a built-in look of the same name | card looks `Alpha` and `Portrait 400` (also a built-in name), the second saved: `look=98`, `lookfile=2`; `LOOK01.GXL` removed and restarted: the card look `Portrait 400` is selected, not the built-in one |
| C3 | a card look's name carries a line break into `NOVA.CFG` and sets another key | card look named `Evil` + newline + `hud=0` saved: one `hud=` line only, `lookname=Evil?hud=0`; after a restart that card look is selected |
| C4 | a `NOVA.CFG` written by NOVA 1.0.0 (`look=97`, no name) loses its card look now that there are more built-in looks, or is rewritten at start | `look=97` with one card look: after a restart the card look is selected and autosave queues no write |
| C5 | two card looks share a name and the saved file number is gone: a guess picks one | both named `Twin`, `lookfile=7`: no look; `lookfile=2`: the second `Twin` |
| C6 | the card is swapped for one with an older pack mid-session: the film is reported loaded though its table never loaded, and the failure sticks after the right card is back | with the 1.0.0 pack, selecting Leica Vivid fails and `Portrait 400` stays selected; with the 330-record pack again the same selection succeeds, also when no look was selected before (nothing else reloads a table in between) |
| C7 | the Off canister on the LUMIX shelf (look 0) plays the loading animation, which reads `looks[-1]` | with a film selected, Off loaded from the LUMIX shelf: no look selected, and AddressSanitizer reports nothing |
| C8 | the live preview on the LUMIX shelf reaches Off and reads `looks[-1]` for its name and record | the shelf walked onto Off with the preview on and back: no look, and AddressSanitizer reports nothing |
| C9 | a film whose table does not load overwrites or drops the cached table of the film in use, or publishes an engine plan on its way to failing | Leica Vivid loaded, the 1.0.0 pack, Leica Natural refused: the engine's table and plan serial unchanged; re-applied afterwards, the same table hash as before |
| C10 | a refused film still resets what loading a film resets (variant, LUT, grain session), or applies anything at all | `Portrait 400` variant 1 restored at start, Leica Vivid refused on the 1.0.0 pack: variant, LUT, table and plan serial unchanged |
| C11 | a file of an earlier test build of this branch (`look=101` and `lookname=` for a card look, no `lookfile=`) restores another look, or is rewritten at start (over a file `NOVA.NEW` recovered, or after a card swap) | `look=101` + `lookname=Alpha`: the card look, and autosave queues no write; `look=97` + `lookname=Leica Vivid`: Leica Vivid; a file this build wrote, with a key this build does not know added, queues no rewrite |
| C12 | a film variant whose table does not load is set anyway (Fine-tune > Film variant): the engine drops the film while the menu shows it | `Portrait 400` variant 1, the pack gone: variant 2 refused (the simulator writes the variant first, as the menu does), variant 1, its table and the plan unchanged, the same table after a re-apply; the pack back: variant 2 loads another table |
| C13 | a pack without one variant's scan: the canonical scan replaces the variant in use with a success toast | a 50-record pack: `Portrait 400` variant 1 (record 49) loads, variant 2 (record 51) is refused and variant 1 stays |
| all | a step fails and the suite still says ALL PASS | every simulator run must exit 0 with an empty AddressSanitizer log (checked in the script's shell, never in a `$(...)` subshell), and all 29 checks must print PASS |
