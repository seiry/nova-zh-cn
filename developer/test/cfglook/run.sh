#!/bin/sh
# The selected look across restarts, card changes and older releases: see test/cfglook/README.md.
#   sh test/cfglook/run.sh       PY=<python 3>
cd "$(dirname "$0")/../.."
DEV=$PWD; ROOT=$(cd .. && pwd); OUT=$DEV/out/test/cfglook; PY=${PY:-python3}
CC=${CC:-/opt/homebrew/opt/llvm/bin/clang}; [ -x "$CC" ] || CC=clang
OLD_PACK=$ROOT/tmp/nova-1.0.0/NOVALUTS.BIN
/bin/rm -rf "$OUT"; mkdir -p "$OUT/x"
R=$OUT/report.txt; : > "$R"; FAIL=0; NPASS=0
say() { echo "$*" | tee -a "$R"; }
bad() { say "FAIL $*"; FAIL=1; }
ok()  { say "PASS $*"; NPASS=$((NPASS + 1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1: got '$2', want '$3'"; fi; }

[ -f out/NOVALUTS.BIN ] && [ -f "$OLD_PACK" ] || { bad "out/NOVALUTS.BIN or $OLD_PACK missing: run test/leica/run.sh first"; exit 1; }
sed 's/__asm volatile("dmb ish" ::: "memory");//' src/feat.c > "$OUT/feat.c"
"$CC" -O1 -g -w -fsanitize=address -fno-omit-frame-pointer -DCUBE_HOST -DCN_HOST -DCN_HOST_ARENA=45568 -Icn/src -Isrc -o "$OUT/sim" \
    host/sim.c host/nm_mock.c src/gfx.c src/menu.c src/pages.c "$OUT/feat.c" src/looks.c src/assets.c src/lut3d.c \
    src/cube.c src/opengate.c src/ui.c src/can.c src/filmdb.c src/lutc.c src/g9menu.c src/s9menu.c \
    cn/host/stubs.c cn/src/cn.c cn/src/cn_hooks.c cn/src/i18n_renamed.c cn/host/pfile.c || { bad "simulator build failed"; exit 1; }

idx() { "$PY" -c "
import re, sys
names = re.findall(r'^ \{\"([^\"]*)\",', open('src/looks.c').read(), re.M)
print(names.index(sys.argv[1]) + 1)" "$1"; }
N=$("$PY" -c "import re; print(len(re.findall(r'^ \{\"', open('src/looks.c').read(), re.M)))")
VIVID=$(idx "Leica Vivid"); NATURAL=$(idx "Leica Natural"); P400=$(idx "Portrait 400")

card() { /bin/rm -rf "$OUT/card"; mkdir -p "$OUT/card"; }
gxl() {   # $1 file number, $2 name (printf escapes allowed)
    "$PY" -c "
import re, sys
rec = bytes(int(v) for v in re.search(r'rec_standard\[42\]=\{([0-9,]+)\}', open('src/looks.c').read()).group(1).split(','))
name = sys.argv[2].encode().decode('unicode_escape').encode('latin-1')[:16].ljust(16, b'\0')
open(sys.argv[1], 'wb').write(b'GXL1' + name + rec + b'\0\0')" "$OUT/card/LOOK$(printf %02d "$1").GXL" "$2"
}
RUNS=0
sim() {   # $1 key script; run in this shell: a crash or a sanitizer report fails the suite
    RUNS=$((RUNS + 1)); rc=0
    env SIM_CARD="$OUT/card" SIM_PACK="${PACK:-out/NOVALUTS.BIN}" ASAN_OPTIONS=detect_leaks=0:log_path="$OUT/asan" "$OUT/sim" "$OUT/x" "$1" > "$OUT/run$RUNS.txt" 2>&1 || rc=$?
    [ $rc = 0 ] || bad "simulator run $RUNS ($1) exited $rc"
}
last() { sed -n "s/^$1 //p" "$OUT/run$RUNS.txt"; }   # the last run's lines of one kind
trail() { grep -E "^(look|select) " "$OUT/run$RUNS.txt" | tr '\n' '|'; }
key() { sed -n "s/^$1=//p" "$OUT/card/NOVA.CFG" | head -1; }
lines() { grep -c "^$1=" "$OUT/card/NOVA.CFG"; }

say "== C1 a look added after NOVA 1.0.0"
card; sim "J$VIVID F"
check "C1 Leica Vivid saved as look=0 + its name, no card file" "$(key look)|$(key lookname)|$(lines lookfile)" "0|Leica Vivid|0"
sim C; check "C1 after a restart" "$(last look)" "$VIVID Leica Vivid"

say "== C2 card looks come and go"
card; gxl 1 Alpha; gxl 2 "Portrait 400"; sim "J$((N + 2)) F"
check "C2 the second card look saved as look=98, lookfile=2" "$(key look)|$(key lookname)|$(key lookfile)" "98|Portrait 400|2"
/bin/rm "$OUT/card/LOOK01.GXL"
sim C; check "C2 LOOK01 removed: the card look, not the built-in Portrait 400" "$(last look)" "$((N + 1)) Portrait 400 (card)"

say "== C3 a line break in a card look's name"
card; gxl 3 'Evil\nhud=0'; sim "J$((N + 1)) F"
check "C3 one hud= line, the name written without its line break" "$(lines hud)|$(key lookname)|$(key lookfile)" "1|Evil?hud=0|3"
sim C; check "C3 after a restart" "$(last look)" "$((N + 1)) Evil?hud=0 (card)"

say "== C4 a NOVA.CFG written by NOVA 1.0.0"
card; gxl 1 Alpha; sim F
sed -i.bak 's/^look=.*/look=97/; /^lookname=/d; /^lookfile=/d' "$OUT/card/NOVA.CFG"
sim "C A"; check "C4 look=97 is the first card look" "$(last look)" "$((N + 1)) Alpha (card)"
check "C4 the file is not rewritten" "$(last autosave)" "writes 0 deferred 0"

say "== C5 two card looks of the same name"
card; gxl 1 Twin; gxl 2 Twin; sim "J$((N + 2)) F"; cp "$OUT/card/NOVA.CFG" "$OUT/twin.cfg"
sim C; check "C5 the saved file number is there: that file's look" "$(last look)" "$((N + 2)) Twin (card)"
sed 's/^lookfile=.*/lookfile=7/' "$OUT/twin.cfg" > "$OUT/card/NOVA.CFG"
sim C; check "C5 the file number is gone: no guess" "$(last look)" "0 -"

say "== C6 the card swapped for one with the NOVA 1.0.0 pack"
card; sim "J$P400 ^$OLD_PACK J$VIVID C ^out/NOVALUTS.BIN J$VIVID C"; s=$(trail)
check "C6 Leica Vivid fails on the old pack, Portrait 400 stays" "$(echo "$s" | cut -d'|' -f2,3)" "select $VIVID -> 0|look $P400 Portrait 400"
check "C6 the right pack back: the same selection loads" "$(echo "$s" | cut -d'|' -f4,5)" "select $VIVID -> 1|look $VIVID Leica Vivid"
card; sim "^$OLD_PACK J$VIVID ^out/NOVALUTS.BIN J$VIVID C"; s=$(trail)
check "C6 from no look: the failure is not remembered once the pack is back" "$s" "select $VIVID -> 0|select $VIVID -> 1|look $VIVID Leica Vivid|"

say "== C7 the Off canister on the LUMIX shelf"
card; sim "J$P400 T0 b30 D b30 D b30 D b30 D b30 S b60 C"; check "C7 Off loaded with a film selected: no look" "$(last look)" "0 -"

say "== C8 the live preview walks the shelf onto Off and back"
card; sim "T0 b30 D b30 D b30 D b30 D b30 R b30 S P L P b20 C"
check "C8 no look, no out-of-bounds read (AddressSanitizer)" "$(last look)" "0 -"

say "== C9 a film that fails to load leaves the film in use"
card; sim "J$VIVID I ^$OLD_PACK J$NATURAL I o I"
check "C9 Leica Natural refused" "$(last select | tail -1)" "$NATURAL -> 0"
check "C9 the engine keeps Leica Vivid's table, no plan published" "$(last state | head -2 | sort -u | wc -l | tr -d ' ')|$(last state | head -1 | cut -d' ' -f6)" "1|1"
check "C9 re-applied afterwards: still Leica Vivid's table (the cache kept it)" "$(last state | sed -n 3p | cut -d' ' -f6,7)" "$(last state | head -1 | cut -d' ' -f6,7)"

say "== C10 a failed load keeps the variant and the LUT"
card; sim "J$P400 F"; sed -i.bak 's/^film_var=.*/film_var=1/' "$OUT/card/NOVA.CFG"
sim "o I ^$OLD_PACK J$VIVID I C"
check "C10 Portrait 400 variant 1 untouched, no plan published" "$(last state | sort -u | wc -l | tr -d ' ')|$(last state | head -1 | cut -d' ' -f2)|$(last look)" "1|1|$P400 Portrait 400"

say "== C11 a NOVA.CFG of an earlier test build of this branch"
card; gxl 1 Alpha; sim F
sed -i.bak 's/^look=.*/look=101\
lookname=Alpha/' "$OUT/card/NOVA.CFG"
sim "C A"
check "C11 look=101 + lookname=Alpha: the card look" "$(last look)" "$((N + 1)) Alpha (card)"
check "C11 not rewritten at start: only a setting change writes the file" "$(last autosave)" "writes 0 deferred 0"
sed -i.bak 's/^look=.*/look=97/; s/^lookname=.*/lookname=Leica Vivid/' "$OUT/card/NOVA.CFG"
sim C; check "C11 look=97 + lookname=Leica Vivid: the built-in" "$(last look)" "$VIVID Leica Vivid"
card; sim "J$VIVID F"; sed -i.bak 's/^end$/later_key=1\
end/' "$OUT/card/NOVA.CFG"
sim "C A"; check "C11 a file this build wrote, plus a key of a later release: read, not rewritten" "$(last look)|$(last autosave)" "$VIVID Leica Vivid|writes 0 deferred 0"

say "== C12 a film variant whose table does not load"
card; sim "J$P400 n1 I ^$OUT/no-pack.bin n2 I o I ^out/NOVALUTS.BIN n2 I"
check "C12 variant 2 refused with the card's pack gone, then taken once it is back" "$(last variant | tr '\n' '|')" "1 -> 1|2 -> 0|2 -> 1|"
check "C12 refused: variant 1, its table and the plan unchanged" "$(last state | head -2 | sort -u | wc -l | tr -d ' ')|$(last state | head -1 | cut -d' ' -f2,6)" "1|1 1"
check "C12 re-applied afterwards: still variant 1's table" "$(last state | sed -n 3p | cut -d' ' -f2,6,7)" "$(last state | head -1 | cut -d' ' -f2,6,7)"
check "C12 the variant once the pack is back: another table" "$(last state | sed -n 4p | cut -d' ' -f2,6)|$(last state | sed -n 4p | cut -d' ' -f7 | grep -vc "$(last state | head -1 | cut -d' ' -f7)")" "2 1|1"

say "== C13 a pack that lacks one variant's scan"
"$PY" -c "
import struct, sys
d = open('out/NOVALUTS.BIN', 'rb').read(); n, rs = struct.unpack('<HH', d[4:8]); k = 50
open(sys.argv[1], 'wb').write(d[:4] + struct.pack('<HH', k, rs) + d[8:8 + k * rs])" "$OUT/short.bin"
card; PACK=$OUT/short.bin; sim "J$P400 n1 I n2 I"; PACK=
check "C13 Portrait 400 variant 1 (record 49) taken, variant 2 (record 51) refused" "$(last variant | tr '\n' '|')" "1 -> 1|2 -> 0|"
check "C13 refused: variant 1 and its table stay, not the canonical scan" "$(last state | sort -u | wc -l | tr -d ' ')|$(last state | head -1 | cut -d' ' -f2)" "1|1"
ls "$OUT"/asan* > /dev/null 2>&1 && { bad "AddressSanitizer reports: $(ls "$OUT"/asan* | tr '\n' ' ')"; cat "$OUT"/asan* | head -30 >> "$R"; }
[ $NPASS = 29 ] || bad "$NPASS checks passed of 29"
[ $FAIL = 0 ] && say "ALL PASS" || say "SOME CHECKS FAILED"
exit $FAIL
