#!/bin/sh
# The Leica looks and the Fuji shelf rows: see test/leica/README.md.
#   sh test/leica/run.sh       BASE=<commit> (default main); BASE_PACK=<NOVA 1.0.0 NOVALUTS.BIN>; PY=<python with numpy, Pillow>
set -e
cd "$(dirname "$0")/../.."
DEV=$PWD; ROOT=$(cd .. && pwd); OUT=$DEV/out/test/leica; BASE=${BASE:-main}; PY=${PY:-python3}
CC=${CC:-/opt/homebrew/opt/llvm/bin/clang}; [ -x "$CC" ] || CC=clang
/bin/rm -rf "$OUT"; mkdir -p "$OUT/base" "$OUT/bin" "$OUT/shots" "$OUT/x"
R=$OUT/report.txt; : > "$R"; FAIL=0
say() { echo "$*" | tee -a "$R"; }
bad() { say "FAIL $*"; FAIL=1; }
ok()  { say "PASS $*"; }

if [ -z "$BASE_PACK" ]; then
    BASE_PACK=$ROOT/tmp/nova-1.0.0/NOVALUTS.BIN
    if [ ! -f "$BASE_PACK" ]; then
        mkdir -p "$ROOT/tmp/nova-1.0.0"
        curl -sfL -o "$ROOT/tmp/nova-1.0.0/NOVA-1.0.0.zip" https://github.com/frxncyyy/nova/releases/download/v1.0.0/NOVA-1.0.0.zip
        (cd "$ROOT/tmp/nova-1.0.0" && unzip -o -q NOVA-1.0.0.zip NOVALUTS.BIN)
    fi
fi
[ -d "$ROOT/tmp/nightFEAT/clones/Film-Luts" ] || git clone -q --depth 1 https://github.com/YahiaAngelo/Film-Luts "$ROOT/tmp/nightFEAT/clones/Film-Luts"
git -C "$ROOT" archive "$BASE" developer | tar -x -C "$OUT/base"

say "== L1..L6 the pack, the look tables and the camera tables"
if "$PY" gen/mkluts.py --append-to "$BASE_PACK" --out "$OUT/NOVALUTS.BIN" > "$OUT/append.txt" 2>&1; then
    cat "$OUT/append.txt" >> "$R"; cp "$OUT/NOVALUTS.BIN" out/NOVALUTS.BIN
else cat "$OUT/append.txt" >> "$R"; bad "gen/mkluts.py --append-to failed"; say "SOME CHECKS FAILED"; exit 1; fi
"$PY" test/leica/check.py "$OUT/NOVALUTS.BIN" "$BASE_PACK" "$OUT/base/developer/src/looks.c" "$OUT/base/developer/src/filmdb.c" > "$OUT/check.txt" 2>&1 || bad "test/leica/check.py exited with an error"
cat "$OUT/check.txt" >> "$R"; cat "$OUT/check.txt"
grep -q "^FAIL" "$OUT/check.txt" && FAIL=1
n=$(grep -c "^PASS L[1-6] " "$OUT/check.txt" || true); [ "$n" = 10 ] || bad "check.py reported $n passing checks of 10"

say "== L6 the fit is reproducible"
cp gen/leica_looks.json "$OUT/leica_looks.json"
"$PY" gen/leica.py --fit > /dev/null
if cmp -s gen/leica_looks.json "$OUT/leica_looks.json"; then ok "gen/leica.py --fit rewrites gen/leica_looks.json byte for byte"
else bad "gen/leica.py --fit gives other numbers (kept in $OUT/refit.json)"; cp gen/leica_looks.json "$OUT/refit.json"; fi
cp "$OUT/leica_looks.json" gen/leica_looks.json

build() {   # $1 tree (developer/), $2 output, $3 glyph arena
    sed 's/__asm volatile("dmb ish" ::: "memory");//' "$1/src/feat.c" > "$2.feat.c"
    (cd "$1" && "$CC" -O2 -w -DCUBE_HOST -DCN_HOST -DCN_HOST_ARENA=$3 -Icn/src -Isrc -o "$2" \
        host/sim.c host/nm_mock.c src/gfx.c src/menu.c src/pages.c "$2.feat.c" src/looks.c src/assets.c src/lut3d.c \
        src/cube.c src/opengate.c src/ui.c src/can.c src/filmdb.c src/lutc.c src/g9menu.c src/s9menu.c \
        cn/host/stubs.c cn/src/cn.c cn/src/cn_hooks.c cn/src/i18n_renamed.c "$DEV/cn/host/pfile.c")
}
BASE_ARENA=45568; NEW_ARENA=45568; STRESS_ARENA=45056   # v1.3 release glyph arenas (cn/build-cn.sh prints them)
build "$OUT/base/developer" "$OUT/bin/base" 46080
build "$DEV" "$OUT/bin/new" 46080
build "$OUT/base/developer" "$OUT/bin/base_rel" $BASE_ARENA
build "$DEV" "$OUT/bin/new_rel" $NEW_ARENA
build "$DEV" "$OUT/bin/new_stress" $STRESS_ARENA

say "== L7 the shelves show the new films"
shelf() {   # $1 binary, $2 shelf (0 = COLOUR), $3 shot dir -> distinct film names on that shelf
    sc="T0 b30"; k=0; while [ $k -lt $2 ]; do sc="$sc D b30"; k=$((k + 1)); done
    i=0; while [ $i -lt 32 ]; do sc="$sc !f$(printf %02d $i) R b20"; i=$((i + 1)); done
    /bin/rm -rf "$3"; mkdir -p "$3"; "$1" "$3" "$sc" > /dev/null 2>&1
    "$PY" -c "
import glob, hashlib, sys
W = 720; n = set()
for p in glob.glob(sys.argv[1] + '/*.ppm'):
    d = open(p, 'rb').read(); px = d[len(d) - W * 480 * 3:]; n.add(hashlib.md5(px[330 * W * 3:372 * W * 3]).hexdigest())
print(len(n))" "$3"
}
added=$("$PY" -c "
import sys; sys.path.insert(0, 'gen'); import looks_lib as LL
print(' '.join(str(sum(sh == s for _, sh, _ in LL.LEICA + LL.FUJI)) for s in ('COLOUR', 'SLIDE', 'B&W', 'CINE', 'LUMIX', 'CREATIVE')))")
for s in 0 1 2 3 4 5; do
    b=$(shelf "$OUT/bin/base" $s "$OUT/x/base"); n=$(shelf "$OUT/bin/new" $s "$OUT/x/new")
    want=$((b + $(echo $added | cut -d' ' -f$((s + 1)))))
    if [ "$n" = "$want" ]; then ok "shelf $s: $b -> $n films"; else bad "shelf $s: $b -> $n films, expected $want"; fi
done
shots() {   # $1 key script, then the screenshot names it must leave in $OUT/shots
    sc=$1; shift; rc=0
    env NOVAZH=out/NOVAZH.BIN NOVACN_LANG=6 "$OUT/bin/new" "$OUT/shots" "$sc" > /dev/null 2>&1 || rc=$?
    [ $rc = 0 ] || bad "simulator exited $rc on the details run of $*"
    for n in "$@"; do [ -s "$OUT/shots/$n.ppm" ] || bad "no $n screenshot"; done
}
sc="T0 b30"; i=0; while [ $i -lt 26 ]; do sc="$sc R b20"; i=$((i + 1)); done
shots "$sc !natural K100 b10 !natural_details B b20 R b20 !vivid K100 b10 !vivid_details" natural natural_details vivid vivid_details
sc="T0 b30 D b30 D b30"; i=0; while [ $i -lt 23 ]; do sc="$sc R b20"; i=$((i + 1)); done
shots "$sc !mono K100 b10 !mono_details B b20 R b20 !monohc K100 b10 !monohc_details" mono mono_details monohc monohc_details

say "== L8 the Chinese S9 pages stay off the glyph-cache cliff"
[ -f out/NOVAZH.BIN ] || bad "out/NOVAZH.BIN missing: run cn/tools/mkzh.py first"
flips() {   # $1 binary -> card reads over four S9 page flips, or nothing when Chinese did not load cleanly
    rc=0; env NOVAZH=out/NOVAZH.BIN NOVACN_STATS=1 NOVACN_LANG=6 "$1" "$OUT/x" "H E1 O Z4,5,0,2 b30 Z4,5,8,2 b30 Z4,5,0,2 b30 Z4,5,8,2 %200" 2>"$OUT/flips.err" >/dev/null || rc=$?
    [ $rc = 0 ] && grep -q "loads 1 fail 0 " "$OUT/flips.err" && sed -n 's/.*card reads \([0-9]*\).*/\1/p' "$OUT/flips.err"
}
a=$(flips "$OUT/bin/base_rel" || true); c=$(flips "$OUT/bin/new_rel" || true); d=$(flips "$OUT/bin/new_stress" || true)
if [ -n "$a" ] && [ -n "$c" ] && [ "$a" -gt 0 ] && [ "$c" -gt 0 ] && [ "$c" -le "$a" ]; then ok "release vs release: $a glyph reads ($BASE, $BASE_ARENA B), $c ($NEW_ARENA B)"
else bad "release vs release: '$a' glyph reads ($BASE, $BASE_ARENA B), '$c' ($NEW_ARENA B): Chinese must load and the new release must not read more"; fi
if [ -n "$d" ] && [ -n "$c" ] && [ "$d" -gt 0 ] && [ $((d * 2)) -le $((c * 3)) ]; then ok "L8b margin: $d glyph reads at $STRESS_ARENA B, at most 1.5x the $c at $NEW_ARENA B"
else bad "L8b margin: '$d' glyph reads at $STRESS_ARENA B against '$c' at $NEW_ARENA B"; fi

[ $FAIL = 0 ] && say "ALL PASS" || say "SOME CHECKS FAILED"
exit $FAIL
