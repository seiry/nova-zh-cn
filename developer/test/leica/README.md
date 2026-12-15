# leica: the four Leica looks on the film shelf

`gen/leica.py` fits Leica Vivid, Natural, Monochrome and Monochrome HC to Leica's own published samples (the same
photograph in Leica Standard and in each look, pixel aligned) as a change from Leica Standard. `gen/mkluts.py
--append-to` adds them as records 326..329 to the released `NOVALUTS.BIN`, and they come last in `src/looks.c` and
`src/filmdb.c`, on the COLOUR and B&W shelves.

`sh test/leica/run.sh` needs the NOVA 1.0.0 `NOVALUTS.BIN` (`BASE_PACK=<path>`, or it downloads the release zip from
github.com/frxncyyy/nova), the Film-Luts clone `gen/mkluts.py` reads (cloned into `tmp/` when missing) and the network
once for Leica's samples (cached in `tmp/leica/`). It rewrites `out/NOVALUTS.BIN` and writes
`out/test/leica/report.txt`, plus shelf and details screenshots in `out/test/leica/shots/`.

## How it could go wrong, and the check that catches it

| # | Failure mode | Check |
|---|---|---|
| L1 | appending rewrites or shifts a released record: every film users already have changes colour | the 1.0.0 pack is pinned by sha256; records 0..325 of the new pack are byte-identical to it, 326..329 are the four Leica records |
| L2 | an older look moves or changes: `NOVA.CFG` stores the look by index, so a user's saved film turns into another one | the first 96 rows of `looks[]` and `filmdb[]` are identical to `BASE` (default `main`) |
| L3 | a Leica look points at the wrong pack record, or a mono look is not flagged mono | each Leica row's `lut` names the pack record its `lutname` says; Monochrome and Mono HC have `mono` 1 |
| L4 | the 9x9x9 YCbCr table the camera applies loses the look (colour space, clipping, a wrong record): the shelf says Vivid, the picture is something else | Leica's Standard sample through the pack table (camera path) against Leica's own picture on the held-out half: mean OKLab error at most 1.25x the fitted function's and at most 0.8x Standard left as it is |
| L5 | a mono table keeps some colour | 5000 random colours through each mono table come out grey within 4/255 |
| L6 | the fit cannot be reproduced, or Leica swapped the picture behind the URL | `gen/leica.py --fit` rewrites `gen/leica_looks.json` byte for byte (the samples are sha256 pinned) |
| L7 | the looks are built but the shelf does not show them, or shows them on the wrong shelf | on the simulator, COLOUR and B&W each show two more distinct films than `BASE`, every other shelf the same number |
| L8 | the 824 B of shelf data push the Chinese S9 pages over the glyph-cache cliff (every frame rereads the card) | Chinese simulator at the new release arena (45056 B) against main's (46080 B) on four S9 page flips: card glyph reads at most 1.5x (the cliff starts below 43520 B, with 4x at 42496 B) |
