#!/bin/sh
# End-to-end checks for the film taglines read from the card and CJK breaks in ui_wrap: see test/cnfilm/README.md.
#   sh test/cnfilm/run.sh            BASE=<commit> picks the baseline; PY=<python with Pillow> packs NOVAZH.BIN
set -e
cd "$(dirname "$0")/../.."
DEV=$PWD; OUT=$DEV/out/test/cnfilm; BASE=${BASE:-7baf13e}; PY=${PY:-python3}
CC=${CC:-/opt/homebrew/opt/llvm/bin/clang}; [ -x "$CC" ] || CC=clang
"$PY" -c "import PIL" 2>/dev/null || { echo "PY=$PY has no Pillow (cn/tools/mkzh.py needs it)"; exit 2; }
/bin/rm -rf "$OUT"; mkdir -p "$OUT/base" "$OUT/bin" "$OUT/shots"
git -C "$DEV/.." archive "$BASE" developer | tar -x -C "$OUT/base"
B=$OUT/base/developer

build() {   # $1 tree (developer/), $2 output, $3 extra flags
    sed 's/__asm volatile("dmb ish" ::: "memory");//' "$1/src/feat.c" > "$2.feat.c"
    (cd "$1" && "$CC" -O2 -w $3 -DCUBE_HOST -DCN_HOST -DCN_HOST_ARENA=46592 -Icn/src -Isrc -o "$2" \
        host/sim.c host/nm_mock.c src/gfx.c src/menu.c src/pages.c "$2.feat.c" src/looks.c src/assets.c src/lut3d.c \
        src/cube.c src/opengate.c src/ui.c src/can.c src/filmdb.c src/lutc.c src/g9menu.c src/s9menu.c \
        cn/host/stubs.c cn/src/cn.c cn/src/cn_hooks.c cn/src/i18n_renamed.c "$DEV/cn/host/pfile.c")
}
build "$DEV" "$OUT/bin/new" ""
build "$B" "$OUT/bin/base" ""
build "$DEV" "$OUT/bin/asan" "-g -fsanitize=address -fno-omit-frame-pointer"
"$PY" cn/tools/mkzh.py -o "$OUT/NOVAZH.BIN" --report "$OUT/zh_report.txt" >/dev/null
"$PY" - "$OUT/NOVAZH.BIN" "$OUT" <<'EOF'
import struct, sys
d = bytearray(open(sys.argv[1], 'rb').read()); out = sys.argv[2]
v1 = bytearray(d); v1[4:6] = struct.pack('<H', 1); open(out + '/v1.BIN', 'wb').write(v1)
off, n, rec = struct.unpack_from('<IHH', d, 40)
bad = bytearray(d); recs = off + 4 * n
for i in range(n * rec): bad[recs + i] = b'\xe6\xb5\x93'[i % 3]
open(out + '/damaged.BIN', 'wb').write(bad)
EOF
PACK=$OUT/NOVAZH.BIN

R=$OUT/report.txt; : > "$R"; FAIL=0
say() { echo "$*" | tee -a "$R"; }
bad() { say "FAIL $*"; FAIL=1; }
ok()  { say "PASS $*"; }
stats() {   # $1 binary, $2 script, $3 env -> the NOVACN_STATS lines on one line
    mkdir -p "$OUT/x"; env NOVAZH="$PACK" NOVACN_STATS=1 $3 "$1" "$OUT/x" "$2" 2>&1 >/dev/null | tr '\n' ' '
}
num() { echo "$1" | sed -n "s/.*$2 \([0-9]*\).*/\1/p"; }

tour() {   # $1 binary, $2 lang, $3 name: every film of every shelf, shelf and details page -> $OUT/$3.txt
    : > "$OUT/$3.txt"; : > "$OUT/$3.stats"
    for s in 0 1 2 3 4 5 6; do
        sc="T0 b30"; k=0; while [ $k -lt $s ]; do sc="$sc D b30"; k=$((k + 1)); done
        sc="$sc !s${s}_00 K100 b10 !d${s}_00 B b20"; i=1
        while [ $i -le 40 ]; do n=$(printf %02d $i); sc="$sc R b20 !s${s}_$n K100 b10 !d${s}_$n B b20"; i=$((i + 1)); done
        mkdir -p "$OUT/shots/$3"
        env NOVAZH="$PACK" NOVACN_STATS=1 NOVACN_LANG=$2 "$1" "$OUT/shots/$3" "$sc" 2>>"$OUT/$3.stats" >/dev/null
        "$PY" test/cnfilm/bands.py "$OUT/shots/$3" "$OUT/$3.txt"
    done
}
tour "$OUT/bin/new" 6 zh
tour "$OUT/bin/new" 0 en
tour "$OUT/bin/base" 0 en_base

say "== T1 every tagline is Chinese on the shelf and on the details page"
"$PY" - "$OUT/zh.txt" "$OUT/en.txt" >>"$R" <<'EOF' || FAIL=1
import sys
zh = {l.split()[0]: l.split() for l in open(sys.argv[1])}; en = {l.split()[0]: l.split() for l in open(sys.argv[2])}
assert zh.keys() == en.keys()
films = {v[2] for k, v in zh.items() if k[0] == 's'}
same = [k for k in zh if (k[0] == 's' and (zh[k][3] == en[k][3] or int(zh[k][4]) < 50)) or (k[0] == 'd' and (zh[k][5] == en[k][5] or int(zh[k][6]) < 50))]
good = len(films) >= 97 and not same
print(('PASS' if good else 'FAIL') + ' T1 %d films (96 + no film), %d shots; taglines still English or empty: %s' % (len(films), len(zh), same[:6]))
sys.exit(0 if good else 1)
EOF
tail -1 "$R"
z=$(cat "$OUT/zh.stats" | tr '\n' ' ')
if grep -q "loads 0\|fail [1-9]" "$OUT/zh.stats"; then bad "T1 the pack did not load on every tour run"; fi
m=$(sed -n 's/.*misses \([0-9]*\) | card reads \([0-9]*\).*/\1 \2/p' "$OUT/zh.stats" | awk '$1 != $2' | wc -l | tr -d ' ')
if [ "$m" = 0 ]; then ok "T1 every glyph missed was read from the card (no blank glyph)"; else bad "T1 $m runs drew blank glyphs"; fi

say "== T2 a still shelf reads its tagline once"
a=$(stats "$OUT/bin/new" "T0 b30 %20" "NOVACN_LANG=6"); b=$(stats "$OUT/bin/new" "T0 b30 %220" "NOVACN_LANG=6")
if [ "$(num "$a" 'io opens')" = "$(num "$b" 'io opens')" ] && [ "$(num "$b" 'strings read')" = 1 ]
then ok "T2 opens after 20 and 220 still frames: $(num "$a" 'io opens') = $(num "$b" 'io opens'), card strings read $(num "$b" 'strings read')"
else bad "T2 still shelf keeps reading: $a / $b"; fi

say "== T3 paging A, B, A"
mkdir -p "$OUT/t3a" "$OUT/t3b"
env NOVAZH="$PACK" NOVACN_LANG=6 "$OUT/bin/new" "$OUT/t3a" "T0 b30 !a" >/dev/null 2>&1
c=$(env NOVAZH="$PACK" NOVACN_STATS=1 NOVACN_LANG=6 "$OUT/bin/new" "$OUT/t3b" "T0 b30 R b40 L b40 !a" 2>&1 >/dev/null | tr '\n' ' ')
if cmp -s "$OUT/t3a/a.ppm" "$OUT/t3b/a.ppm" && [ "$(num "$c" 'strings read')" = 2 ]; then ok "T3 back on A: same frame, 2 card-string reads for 2 films"
else bad "T3 A, B, A: $(num "$c" 'strings read') card-string reads, frames $(cmp -s "$OUT/t3a/a.ppm" "$OUT/t3b/a.ppm" && echo same || echo differ)"; fi

say "== T4 the card fails during a tagline read"
# settle film A, then fail the opens that come right after it: the first is film B's tagline record
mkdir -p "$OUT/t4c" "$OUT/t4"
m=$(num "$(stats "$OUT/bin/new" "T0 b30" "NOVACN_LANG=6")" 'io opens'); m=$((m - 1))
env NOVAZH="$PACK" NOVACN_LANG=6 "$OUT/bin/new" "$OUT/t4c" "T0 b30 R b600 !a" >/dev/null 2>&1
r=$(env NOVAZH="$PACK" NOVACN_STATS=1 NOVACN_LANG=6 NOVACN_FAILFROM=$m NOVACN_FAILIO=3 "$OUT/bin/new" "$OUT/t4" "T0 b30 R b600 !a" 2>&1 >/dev/null | tr '\n' ' ')
if [ "$(num "$r" 'strings read')" -ge 3 ] && cmp -s "$OUT/t4c/a.ppm" "$OUT/t4/a.ppm"
then ok "T4 film B's tagline read fails ($(num "$r" 'strings read') attempts for 2 films); the shelf recovers to the clean frame"
else bad "T4 strings read $(num "$r" 'strings read'), frames $(cmp -s "$OUT/t4c/a.ppm" "$OUT/t4/a.ppm" && echo same || echo differ)"; fi

say "== T5 damaged card records under AddressSanitizer"
if env NOVAZH="$OUT/damaged.BIN" NOVACN_LANG=6 "$OUT/bin/asan" "$OUT/x" "T0 b30 K100 b10 B b20 R b20 K100 b10 B b20 D b30 R b20" >"$OUT/asan.log" 2>&1
then ok "T5 unterminated records draw clean"; else bad "T5 $(grep -m1 ERROR "$OUT/asan.log")"; fi

say "== T6 a v1 pack still loads, taglines in English"
mkdir -p "$OUT/t6" "$OUT/t6e"
v=$(env NOVAZH="$OUT/v1.BIN" NOVACN_STATS=1 NOVACN_LANG=6 "$OUT/bin/new" "$OUT/t6" "T0 b30 !a" 2>&1 >/dev/null | tr '\n' ' ')
"$OUT/bin/new" "$OUT/t6e" "T0 b30 !a" >/dev/null 2>&1
"$PY" test/cnfilm/bands.py "$OUT/t6" "$OUT/t6.txt"; "$PY" test/cnfilm/bands.py "$OUT/t6e" "$OUT/t6e.txt"
if [ "$(num "$v" loads)" = 1 ] && [ "$(num "$v" fail)" = 0 ] && [ "$(num "$v" 'strings read')" = 0 ] && [ "$(cut -d' ' -f4 "$OUT/t6.txt")" = "$(cut -d' ' -f4 "$OUT/t6e.txt")" ]
then ok "T6 v1 pack: Chinese loads, the tagline is the English one"; else bad "T6 v1 pack: $v"; fi

say "== T7 English is byte-identical to the baseline"
sort "$OUT/en.txt" > "$OUT/en.sorted"; sort "$OUT/en_base.txt" > "$OUT/en_base.sorted"
# shelves that gained films (gen/looks_lib.py LEICA and FUJI; tour shelf 0 is COLOUR, 6 wraps to it) sort the new ones
# in among the old: there every baseline film's name and tagline bands, and its details page, must still be there
grown=$("$PY" -c "
import sys; sys.path[:0] = ['gen']; import looks_lib as LL, mkfilms as F
t = {F.SHELVES.index(sh) - 1 for _, sh, _ in LL.LEICA + LL.FUJI}
print(' '.join(str(i) for i in sorted(t | {i + 6 for i in t if i + 6 <= 6})))")
d=$(join "$OUT/en.sorted" "$OUT/en_base.sorted" | awk -v grown=" $grown " '
    { split($1, k, "_"); sh = substr(k[1], 2); kind = substr($1, 1, 1)
      if (index(grown, " " sh " ") == 0) { d += $2 != $9; next }
      if (kind == "d") { nd[sh, $2] = 1; bd[sh, $9] = 1 } else { ns[sh, $3, $4] = 1; bs[sh, $10, $11] = 1 } }
    END { for (x in bd) d += !(x in nd); for (x in bs) d += !(x in ns); print d + 0 }')
[ "$(wc -l < "$OUT/en.sorted")" = "$(wc -l < "$OUT/en_base.sorted")" ] || d=lines
if [ "$d" = 0 ] && [ "$(wc -l < "$OUT/en.txt")" -gt 500 ]; then ok "T7 $(wc -l < "$OUT/en.txt" | tr -d ' ') shelf and details frames identical (shelves $grown: the baseline's films)"; else bad "T7 $d English frames differ"; fi
for sc in "home:%60" "cif:T5 Q %60" "cov:T4 Q %60" "t2:T2 %30 D %10" "t3:T3 %30 D %10 D %10" "t6:T6 %30 D %10" "s9help:H E1 O Z4,4,1,2 P %60" "long:H E1 O Z4,3,1,2 P %60"; do
    name=${sc%%:*}; s=${sc#*:}; mkdir -p "$OUT/e/new" "$OUT/e/base"
    "$OUT/bin/new" "$OUT/e/new" "$s !$name" >/dev/null 2>&1; "$OUT/bin/base" "$OUT/e/base" "$s !$name" >/dev/null 2>&1
    if cmp -s "$OUT/e/new/$name.ppm" "$OUT/e/base/$name.ppm"; then ok "T7 English $name identical"
    elif [ "$name" = cif ] && python3 "$DEV/test/cnperf/inboxes.py" "$OUT/e/new/$name.ppm" "$OUT/e/base/$name.ppm" 478,80,487,440
    then ok "T7 English cif: only the scrollbar thumb differs (the Interface page gained the Shutter sound rows)"
    else bad "T7 English $name differs"; fi
done

say "== T8 a two-line Chinese tagline wraps inside 360 px"
sc="T0 b30 D b30 D b30 D b30 D b30 R b20 R b20 R b20"
a=$(stats "$OUT/bin/new" "$sc" "NOVACN_LANG=6"); b=$(stats "$OUT/bin/new" "$sc K100 b10 %10 !hlg" "NOVACN_LANG=6")
"$PY" test/cnfilm/bands.py "$OUT/x" "$OUT/t8.txt"
l2=$(grep '^hlg ' "$OUT/t8.txt" | cut -d' ' -f8)
if [ "$(num "$a" 'text cuts')" = "$(num "$b" 'text cuts')" ] && [ "${l2:-0}" -gt 20 ]; then ok "T8 HLG details: tagline on two lines ($l2 px on the second), nothing cut"
else bad "T8 HLG details: cuts $(num "$a" 'text cuts') -> $(num "$b" 'text cuts'), second line $l2 px"; fi

/bin/rm -rf "$OUT/shots"
[ $FAIL = 0 ] && say "ALL PASS" || say "SOME CHECKS FAILED"
exit $FAIL
