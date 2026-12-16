# leica: the Leica looks and the Fuji shelf rows

`gen/leica.py` fits Leica Vivid, Natural, Monochrome and Monochrome HC to Leica's own published samples (the same
photograph in Leica Standard and in each look, pixel aligned) as a change from Leica Standard. `gen/mkluts.py
--append-to` adds them as records 326..329 to the released `NOVALUTS.BIN`, and they come last in `src/looks.c` and
`src/filmdb.c`, on the COLOUR and B&W shelves. After them come two Fujifilm X-Trans III simulations the pack already
held as Live LUTs (PRO Neg. Std, PRO Neg. Hi), as shelf rows `gen/looks_lib.py` lists in `FUJI`.

`sh test/leica/run.sh` needs the NOVA 1.0.0 `NOVALUTS.BIN` (`BASE_PACK=<path>`, or it downloads the release zip from
github.com/frxncyyy/nova), the Film-Luts clone `gen/mkluts.py` reads (cloned into `tmp/` when missing) and the network
once for Leica's samples (cached in `tmp/leica/`), plus `out/NOVAZH.BIN` from `cn/tools/mkzh.py` for L8. It builds the
pack in `out/test/leica/`, copies it to `out/NOVALUTS.BIN` only when the build succeeded, and writes
`out/test/leica/report.txt`, plus shelf and details screenshots in `out/test/leica/shots/`.

## How it could go wrong, and the check that catches it

| # | Failure mode | Check |
|---|---|---|
| L1 | appending rewrites or shifts a released record: every film users already have changes colour | the 1.0.0 pack is pinned by sha256; records 0..325 of the new pack are byte-identical to it, 326..329 are the four Leica records |
| L2 | an older look moves or changes: a saved film turns into another one | the first 96 rows of `looks[]` and `filmdb[]` are identical to `BASE`, and exactly the `LEICA` and `FUJI` rows follow (default `main`), with shared tone records expanded to bytes. `NOVA.CFG` keeps NOVA 1.0.0's numbering in `look=` and finds newer looks by name (`test/cfglook`) |
| L3 | a new look points at the wrong pack record, or a mono look is not flagged mono | each new row (`LEICA` then `FUJI` of `gen/looks_lib.py`, in that order) has its listed name, its `lut` names the pack record listed for it, and `mono` is 1 exactly on the B&W shelf |
| L4 | the 9x9x9 YCbCr table the camera applies loses the look (colour space, clipping, a wrong record): the shelf says Vivid, the picture is something else | Leica's Standard sample through the pack table (camera path) against Leica's own picture on the held-out half: mean OKLab error at most 1.25x the fitted function's and at most 0.8x Standard left as it is |
| L5 | a mono table keeps some colour | 5000 random colours through each mono table come out grey within 4/255 |
| L6 | the fit or the pack records cannot be reproduced (another machine, an unpinned input), or Leica swapped the picture behind the URL | `gen/leica.py --fit` rewrites `gen/leica_looks.json` byte for byte (the samples are sha256 pinned), and records 326..329 match `test/leica/records.sha256` (the pack fit weights them with the pinned Standard sample only) |
| L7 | the looks are built but the shelf does not show them, or shows them on the wrong shelf | on the simulator, each shelf shows as many more distinct films than `BASE` as `LEICA` and `FUJI` put on it (COLOUR 4, B&W 2), every other shelf the same number |
| L8 | the payload growth pushes the Chinese S9 pages towards the glyph-cache cliff (every frame rereads the card) | four S9 page flips on the Chinese simulator, `BASE` at its v1.3 release arena (45568 B) against this tree at its own (45568 B): both runs load the pack cleanly and read the card, and this tree reads no more |
| L8b | too little margin left above the cliff | the same flips at 45056 B read at most 1.5x the release arena's (the cliff starts below 43520 B, with 4x at 42496 B) |
| all | a step fails and the suite still says ALL PASS | the pack build and `check.py` exit codes stop or fail the run, and `check.py` must report all ten of its PASS lines |
