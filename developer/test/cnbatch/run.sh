#!/bin/sh
# A new screen's Chinese glyphs in one card pass: see test/cnbatch/README.md.
#   sh test/cnbatch/run.sh           BASE=<commit> picks the baseline (default 7353a36, the commit before the batch); PY=<python>
set -e
cd "$(dirname "$0")/../.."
DEV=$PWD; OUT=$DEV/out/test/cnbatch; BASE=${BASE:-7353a36}; PY=${PY:-python3}
CC=${CC:-/opt/homebrew/opt/llvm/bin/clang}; [ -x "$CC" ] || CC=clang
[ -f out/NOVAZH.BIN ] || { echo "out/NOVAZH.BIN missing: run cn/tools/mkzh.py first"; exit 2; }
/bin/rm -rf "$OUT"; mkdir -p "$OUT/base" "$OUT/bin"
git -C "$DEV/.." archive "$BASE" developer | tar -x -C "$OUT/base"
PACK=$DEV/out/NOVAZH.BIN

build() {   # $1 tree (developer/), $2 output, $3 arena bytes, $4 extra flags
    T=$1
    sed 's/__asm volatile("dmb ish" ::: "memory");//' "$T/src/feat.c" > "$2.feat.c"
    (cd "$T" && "$CC" -O2 -w $4 -DCUBE_HOST -DCN_HOST -DCN_HOST_ARENA=$3 -Icn/src -Isrc -o "$2" \
        host/sim.c host/nm_mock.c src/gfx.c src/menu.c src/pages.c "$2.feat.c" src/looks.c src/assets.c src/lut3d.c \
        src/cube.c src/opengate.c src/ui.c src/can.c src/filmdb.c src/lutc.c src/g9menu.c src/s9menu.c \
        cn/host/stubs.c cn/src/cn.c cn/src/cn_hooks.c cn/src/i18n_renamed.c "$DEV/cn/host/pfile.c")
}
for A in 46080 36864; do build "$OUT/base/developer" "$OUT/bin/base_$A" $A ""; build "$DEV" "$OUT/bin/new_$A" $A ""; done
build "$DEV" "$OUT/bin/new_asan" 46080 "-g -fsanitize=address -fno-omit-frame-pointer"
build "$DEV" "$OUT/bin/new_p2" 46080 "-DCN_PROBE=2"

SCENES="home:%60
s9:H E1 O %60
s9if1:H E1 O Z4,5,0,2 %60
s9if2:H E1 O Z4,5,8,2 %60
s9help:H E1 O Z4,4,1,2 P %60
cif:T5 Q %60
cov:T4 Q %60
s9flip:H E1 O Z4,5,0,2 b30 Z4,5,8,2 b30 Z4,5,0,2 b30 Z4,5,8,2 %200
tap:T5 Q t360,200 Q %20
hud:T5 Q B Q B Q B Q %20"

R=$OUT/report.txt; : > "$R"; FAIL=0
say() { echo "$*" | tee -a "$R"; }
bad() { say "FAIL $*"; FAIL=1; }
ok()  { say "PASS $*"; }
run1() {   # $1 binary, $2 shot dir, $3 script, $4 env -> "fetches misses opens reads loads fails exit"; stderr in $OUT/run1.err
    mkdir -p "$2"
    rc=0; env NOVAZH="$PACK" NOVACN_STATS=1 NOVACN_LANG=6 $4 "$1" "$2" "$3" 2>"$OUT/run1.err" >/dev/null || rc=$?
    s=$(sed -n 's/.*misses \([0-9]*\) | card reads \([0-9]*\).*/\2 \1/p' "$OUT/run1.err")
    o=$(sed -n 's/.*io opens \([0-9]*\) reads \([0-9]*\).*/\1 \2/p' "$OUT/run1.err")
    l=$(sed -n 's/.*loads \([0-9]*\) fail \([0-9]*\) .*/\1 \2/p' "$OUT/run1.err")
    echo "${s:-x x} ${o:-x x} ${l:-x x} $rc"
}
zh_live() { [ "$(echo "$1" | cut -d' ' -f5-7)" = "1 0 0" ]; }
f() { echo "$1" | cut -d' ' -f"$2"; }
LOADR=20   # every run: header 2, four tables, a prefill index and blob read for each of the 7 fonts

say "== B1/B4 final frames byte-identical to $BASE (release arena 46080 B, small arena 36864 B); B2 card traffic"
for A in 46080 36864; do
    echo "$SCENES" | while IFS=: read -r name sc; do
        B=$(run1 "$OUT/bin/base_$A" "$OUT/shots_base_$A" "$sc !$name" "")
        N=$(run1 "$OUT/bin/new_$A" "$OUT/shots_new_$A" "$sc !$name" "")
        if ! zh_live "$B" || ! zh_live "$N"; then bad "$A $name: Chinese not live (base: $B; new: $N)"; continue; fi
        if cmp -s "$OUT/shots_base_$A/$name.ppm" "$OUT/shots_new_$A/$name.ppm"; then ok "pixels $A $name"; else bad "pixels $A $name differ"; fi
        bo=$(f "$B" 3); br=$(($(f "$B" 4) - LOADR)); no=$(f "$N" 3); nr=$(($(f "$N" 4) - LOADR))
        if [ "$A" = 36864 ]; then say "     traffic $A $name: opens $bo -> $no, reads $br -> $nr (small arena: not checked)"
        elif [ "$bo" -le 2 ]; then say "     traffic $A $name: opens $bo -> $no, reads $br -> $nr (baseline barely reads)"
        elif [ $((no * 3)) -le "$bo" ] && [ $((nr * 3)) -le "$br" ]; then ok "traffic $A $name: opens $bo -> $no, reads after the load $br -> $nr"
        else bad "traffic $A $name: opens $bo -> $no, reads after the load $br -> $nr"; fi
    done
done 2>&1 | tee "$OUT/b1.log" >/dev/null
cat "$OUT/b1.log"; grep -q "^FAIL" "$OUT/b1.log" && FAIL=1

say "== B3 every band goes out in every frame, cold S9 pages included"
mkdir -p "$OUT/x"
NOVACN_BANDS=1 NOVAZH="$PACK" NOVACN_LANG=6 "$OUT/bin/new_46080" "$OUT/x" "H E1 O Z4,5,0,2 b3 Z4,5,8,2 b3 T5 Q" 2>"$OUT/b3.err" >/dev/null || true
if grep -q "^bands:" "$OUT/b3.err"; then bad "bands held back: $(grep -m1 '^bands:' "$OUT/b3.err")"; else ok "all 10 bands sent in every frame"; fi

say "== B5 a failing card during the batch; B11 a bad sector in a batch read"
clean=$(run1 "$OUT/bin/new_46080" "$OUT/rec/clean" "H E1 O Z4,5,0,2 b600 !s" "")
for knob in NOVACN_FAILIO=5 NOVACN_SHORTREAD=3; do
    r=$(run1 "$OUT/bin/new_46080" "$OUT/rec/$knob" "H E1 O Z4,5,0,2 b600 !s" "$knob")
    if zh_live "$r" && zh_live "$clean" && cmp -s "$OUT/rec/clean/s.ppm" "$OUT/rec/$knob/s.ppm"
    then ok "$knob: recovers to the clean frame ($r)"; else bad "$knob: no recovery ($r; clean $clean)"; fi
done
c1=$(run1 "$OUT/bin/new_46080" "$OUT/rec/clean1" "H E1 O Z4,5,0,2 !s" "")
r=$(run1 "$OUT/bin/new_46080" "$OUT/rec/big" "H E1 O Z4,5,0,2 !s" "NOVACN_FAILBIG=1")
if zh_live "$r" && zh_live "$c1" && cmp -s "$OUT/rec/clean1/s.ppm" "$OUT/rec/big/s.ppm"
then ok "B11 batch reads fail, glyph reads work: the first frame still draws whole ($r)"; else bad "B11 batch reads fail: first frame not whole ($r; clean $c1)"; fi
g=$(f "$(run1 "$OUT/bin/new_46080" "$OUT/x" "H E1 O Z4,5,0,2 b200" "NOVACN_FAILIO=1000000")" 3)
if [ "$g" != x ] && [ "$g" -ge 6 ] && [ "$g" -le 40 ]; then ok "card gone: $g open attempts in 200 frames"; else bad "card gone: $g open attempts"; fi

say "== B8 AddressSanitizer"
if env NOVAZH="$PACK" NOVACN_LANG=6 "$OUT/bin/new_asan" "$OUT/x" "H E1 O Z4,5,0,2 %5 Z4,5,8,2 %5 Z4,4,1,2 P %5 B B B T5 Q %5" >"$OUT/asan.log" 2>&1
then ok "asan clean"; else bad "asan: $(grep -m1 ERROR "$OUT/asan.log")"; fi

say "== B9 without prefill every miss is fetched once"
q=$(run1 "$OUT/bin/new_46080" "$OUT/x" "%60" "NOVACN_NOPREFILL=1")
if [ "$(f "$q" 1)" = "$(f "$q" 2)" ]; then ok "no prefill: $(f "$q" 2) misses, $(f "$q" 1) fetches"; else bad "no prefill: $(f "$q" 2) misses for $(f "$q" 1) fetches"; fi

say "== B10 a 2-entry probe window: queued glyphs collide with measured and drawn ones"
for name in home s9if1 s9flip; do sc=$(echo "$SCENES" | sed -n "s/^$name://p")
    r=$(run1 "$OUT/bin/new_p2" "$OUT/p2" "$sc !$name" "")
    if zh_live "$r" && cmp -s "$OUT/shots_base_46080/$name.ppm" "$OUT/p2/$name.ppm"; then ok "probe 2 $name: frame as $BASE"; else bad "probe 2 $name differs ($r)"; fi
    q=$(run1 "$OUT/bin/new_p2" "$OUT/x" "$sc" "NOVACN_NOPREFILL=1")
    if [ "$(f "$q" 1)" = "$(f "$q" 2)" ]; then ok "probe 2 $name no prefill: $(f "$q" 2) misses, $(f "$q" 1) fetches"; else bad "probe 2 $name no prefill: $(f "$q" 2) misses for $(f "$q" 1) fetches"; fi
done

[ $FAIL = 0 ] && say "ALL PASS" || say "SOME CHECKS FAILED"
exit $FAIL
