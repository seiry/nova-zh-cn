# Custom electronic-shutter sound (`a:\SHUTTER.WAV`)

At start-up NOVA reads `a:\SHUTTER.WAV` and makes the camera play it after every still: the firmware plays it itself
for the electronic shutter, NOVA plays it for mechanical and EFC shots. Setup > Beep > E-Shutter Vol (off / low / high)
and E-Shutter Tone still apply. No sound while a movie records.

## Menu: Interface > Shutter sound

| Row | NOVA.CFG key | What it does |
|---|---|---|
| SHUTTER.WAV (default on) | `shutsnd` | On: the custom sound. Off: the camera's own sound, copied back from `a:\NOVASND.BIN`. Takes effect at once. |
| Current sound | | What the camera plays now: `SHUTTER.WAV`, `Camera sound`, `Saving camera sound`, `Until the battery is out`, `Silent until battery out`, `No SHUTTER.WAV`, or why the file was refused. |
| Mechanical shutter (default Camera volume) | `shutsnd_mech` | The custom sound after mechanical and EFC shots: Off, Camera volume (E-Shutter Vol; off there = silent), Low, High. Nothing while the custom sound is off. |

The rows are on the NOVA menu's Interface page and on the S9 menu's Interface pages.

## The camera sound copy (`a:\NOVASND.BIN`)

The custom sound is written over the camera's samples, and only a battery change reloads them from flash. So that the
switch can turn it off again, NOVA keeps a byte-exact copy of the stock block (115,008 B) on the card:

- The first time SHUTTER.WAV is about to replace a stock block and the card has no valid copy, NOVA waits (`Saving
  camera sound`) for a moment it may write to the card (the NOVA.CFG rules: no NOVA menu open, not recording, the
  shooting screen, 4 s after a half / full press and no key held at that moment, the card-settle gate), writes the block, then loads SHUTTER.WAV. If
  the write fails it loads SHUTTER.WAV anyway and does not retry; switching off then says `Until the battery is out`.
- "Stock" means FNV-1a `0x63b70246` over the block, the value of the v1.2 and v1.3 program images (identical). A block
  with another value is never copied; SHUTTER.WAV then loads without a copy.
- A copy is used only when it is exactly 115,008 B with that FNV-1a. It is read twice: once to check it, once into the
  block, which is checked again. If the second read comes back different (card pulled), the rows point at 64 B of
  silence rather than at half a block (`Silent until battery out`); the length marker then says 64 B too, so later
  switches and restarts without a valid copy stay silent. Stock rows are written length first, custom rows pointer
  first, so no intermediate row reaches outside the block.
- A switch change waits while NOVA may not touch the card (recording, the quiet time after it, a card just inserted)
  and is applied once it may; mechanical shots play nothing while the switch is off, even when the custom sound has
  to stay in the camera's own samples.
- At start-up with the switch off, a block NOVA wrote earlier (marker present, or not stock) is put back from the copy;
  with the switch on and no SHUTTER.WAV on the card, too. A bad SHUTTER.WAV over such a block restores the stock sound
  and shows the reason.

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
  journal puts the rows back but the block still holds the custom sound, so NOVA copies the stock block back from
  NOVASND.BIN, or without a valid copy points the rows at the custom sound again and says so: then the stock sounds
  return only when the battery is taken out (firmware reloaded from flash).

## Mechanical and EFC shutter

- Every still gets a development request from builder `0x1263da` (called at `0x111c82`, once per pending shot slot) or
  `0x249e88` (called at `0x24a624`); see `grain.c`, which patches inside both builders. NOVA redirects the two call sites
  to trampolines (`shot_tramp_a/b`) that run `shot_note` and jump on to the builder with r0..r3, sp and lr untouched.
- `shot_note` counts a shot only on the shooting screen (`st_ui_app() == 1`, so RAW processing and 4K Photo extraction in
  playback stay silent), never while recording, never when `0x2b2260` says the electronic shutter is active (the firmware
  plays its own sound then), and at most once per 100 ms (both builders for one shot).
- NOVA's task (`shutsnd_tick`, main loop, about 30 ms) then calls `0x2bff28(E-Shutter Tone, E-Shutter Vol)` like the
  firmware's own E-shutter path, only for volume 1 (low) or 2 (high): `0x339100` turns any other value into 0xff. The
  hook itself never calls the sound queue, whose send (`0x2eb70`) can block.
- Both sites are checked (stock BL to the builder, or ours) and in BL reach before either is patched; they are in the
  warm-restart table (`mksites.py`) and the journal.

## Test

`$PY test/shutsnd/emu_shutsnd.py` (needs `decrypted_v12/`, `decrypted_v13/` and the v1.3 tree from `FW=13 ./build.sh`)
runs the module on both real program images: a 44.1 kHz stereo 24-bit file with a LIST chunk, the firmware's own lookup
for every id, bit-exact block contents and a float-reference bound, restart without the file, a tampered row, a float
file, a card without the file, and the mechanical-shutter hooks (M1..M9: argument and stack pass-through, one sound per
shot, the debounce, electronic shutter, recording, playback, volume off, a changed site, a trampoline out of reach), and
the menu switch with the NOVASND.BIN copy (B1..B13: wait for the first copy, byte-exact off / on round trip, no copy,
a damaged copy, the card pulled mid-copy, a failing write, off at start-up, a bad file over a custom block, the
mechanical volume choice, no hooks without a custom sound, the status texts, a warm restart, the file gate, off while
kept; R1..R3 replay every row write and check that no intermediate row reaches outside the block).
It writes `out/test/shutsnd/block_v12.wav` / `block_v13.wav` and `report.txt`.
