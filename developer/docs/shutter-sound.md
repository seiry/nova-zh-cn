# Custom electronic-shutter sound (`a:\SHUTTER.WAV`)

At start-up NOVA reads `a:\SHUTTER.WAV` and makes the camera play it wherever it plays its electronic-shutter sound
(Shutter Type ESHTR, or AUTO when it picks the electronic shutter; E-Shutter Vol not off). There is no setting yet.

## File

- RIFF/WAVE, integer PCM (format 1 or extensible), 8, 16, 24 or 32 bit, 1 to 8 channels, 8 to 96 kHz.
- Channels are averaged to mono, the rate is converted to 48 kHz (linear interpolation, exact rational step).
- At most 1.197 s at 48 kHz (114,944 bytes); longer files are cut. Float WAV is refused.
- The camera's E-Shutter Vol setting still scales it, through the stock volume word.

## How it works (firmware v1.2 addresses, v1.3 via port13)

- Sound table `0x513240`: 25 rows `{id, pcm, bytes, vol *, flag}`; the beep player `0x2d31b6` looks a row up through
  `0x339126` and DMAs the samples (address through `0x2d36cc`) at play-init frequency enum 2, which is 48 kHz s16 mono
  (the movie-playback path with the same enum sizes its buffers at 96,000 B/s).
- E-shutter sounds are ids 20/21/22 (tone 0/1/2, `0x2bfed2`), burst loops 11/12/13 (`0x2bfee6`), variants 14..19
  (`0x2bfefc`). Their samples fill one block, `0x47ec00..0x49ad40` (115,008 B), referenced only by the table.
- `shutsnd_boot` (`src/shutsnd.c`) checks that the 12 rows are stock (or already ours), writes the converted sound into
  the block, pads it to 64 B with silence, cleans the D-cache, then points the 12 rows at it (burst rows keep their stock
  length so a burst still clicks per frame). Row writes go through `p_poke32` and are journalled for a warm restart.
- The last 16 bytes of the block carry a marker with the length. After a power-switch restart without the file the
  journal puts the rows back but the block still holds the custom sound, so NOVA points the rows at it again and says
  so: the stock sounds return only when the battery is taken out (firmware reloaded from flash).

## Test

`$PY test/shutsnd/emu_shutsnd.py` (needs `decrypted_v12/`, `decrypted_v13/` and the v1.3 tree from `FW=13 ./build.sh`)
runs the module on both real program images: a 44.1 kHz stereo 24-bit file with a LIST chunk, the firmware's own lookup
for every id, bit-exact block contents and a float-reference bound, restart without the file, a tampered row, a float
file and a card without the file. It writes `out/test/shutsnd/block_v12.wav` / `block_v13.wav` and `report.txt`.
