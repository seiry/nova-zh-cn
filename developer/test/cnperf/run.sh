#!/bin/sh
# End-to-end checks for the Chinese add-on's cache and text paths: see test/cnperf/README.md.
#   sh test/cnperf/run.sh            BASE=<commit> picks the baseline (default 151e988); PY=<python with Pillow>
set -e
cd "$(dirname "$0")/../.."
DEV=$PWD; OUT=$DEV/out/test/cnperf; BASE=${BASE:-151e988}; PY=${PY:-python3}
CC=${CC:-/opt/homebrew/opt/llvm/bin/clang}; [ -x "$CC" ] || CC=clang
[ -f out/NOVAZH.BIN ] || { echo "out/NOVAZH.BIN missing: run cn/tools/mkzh.py first"; exit 2; }
/bin/rm -rf "$OUT"; mkdir -p "$OUT/base" "$OUT/new" "$OUT/bin"
git -C "$DEV/.." archive "$BASE" developer | tar -x -C "$OUT/base"

build() {   # $1 tree (developer/), $2 output, $3 arena bytes, $4 extra flags
    T=$1
    sed 's/__asm volatile("dmb ish" ::: "memory");//' "$T/src/feat.c" > "$2.feat.c"
    CN=$T/cn/src/cn.c
    if ! grep -q CN_HOST_ARENA "$CN"; then sed "s/host_arena\[51712\]/host_arena[$3]/" "$CN" > "$2.cn.c"; CN=$2.cn.c; fi
    (cd "$T" && "$CC" -O2 -w $4 -DCUBE_HOST -DCN_HOST -DCN_HOST_ARENA=$3 -Icn/src -Isrc -o "$2" \
        host/sim.c host/nm_mock.c src/gfx.c src/menu.c src/pages.c "$2.feat.c" src/looks.c src/assets.c src/lut3d.c \
        src/cube.c src/opengate.c src/ui.c src/can.c src/filmdb.c src/lutc.c src/g9menu.c src/s9menu.c \
        cn/host/stubs.c "$CN" cn/src/cn_hooks.c cn/src/i18n_renamed.c "$DEV/cn/host/pfile.c")
}
for A in 47104 45056; do build "$OUT/base/developer" "$OUT/bin/base_$A" $A ""; done
for A in 47104 47616 45056; do build "$DEV" "$OUT/bin/new_$A" $A ""; done
build "$DEV" "$OUT/bin/new_asan" 47104 "-g -fsanitize=address -fno-omit-frame-pointer"
build "$OUT/base/developer" "$OUT/bin/base_asan" 47104 "-g -fsanitize=address -fno-omit-frame-pointer"
# each build reads the pack its own tree writes (the pack format moved on after the baseline)
(cd "$OUT/base/developer" && "$PY" cn/tools/mkzh.py -o "$OUT/base.BIN" --report "$OUT/base_report.txt" >/dev/null)
packfor() { case $1 in */base_*) echo "$OUT/base.BIN";; *) echo "$DEV/out/NOVAZH.BIN";; esac; }

SCENES="home:%60
s9:H E1 O %60
s9if1:H E1 O Z4,5,0,2 %60
s9if2:H E1 O Z4,5,8,2 %60
s9help:H E1 O Z4,4,1,2 P %60
cif:T5 Q %60
cov:T4 Q %60
s9flip:H E1 O Z4,5,0,2 b30 Z4,5,8,2 b30 Z4,5,0,2 b30 Z4,5,8,2 %200"

R=$OUT/report.txt; : > "$R"; FAIL=0
say() { echo "$*" | tee -a "$R"; }
bad() { say "FAIL $*"; FAIL=1; }
ok()  { say "PASS $*"; }
run1() {   # $1 binary, $2 shot dir, $3 script, $4 env -> "reads misses opens loads fails exit"
    mkdir -p "$2"
    rc=0; env NOVAZH="$(packfor "$1")" NOVACN_STATS=1 $4 "$1" "$2" "$3" 2>"$OUT/run1.err" >/dev/null || rc=$?
    s=$(sed -n 's/.*misses \([0-9]*\) | card reads \([0-9]*\).*/\2 \1/p' "$OUT/run1.err")
    o=$(sed -n 's/.*io opens \([0-9]*\).*/\1/p' "$OUT/run1.err")
    l=$(sed -n 's/.*loads \([0-9]*\) fail \([0-9]*\) .*/\1 \2/p' "$OUT/run1.err")
    echo "${s:-x x} ${o:-x} ${l:-x x} $rc"
}
zh_live() { [ "$(echo "$1" | cut -d' ' -f4-6)" = "1 0 0" ]; }

say "== card reads per scene (zh), base -> new; 47104:47616 is each build's own release arena"
for AA in 47104:47104 45056:45056 47104:47616; do A=${AA%:*}; N=${AA#*:}
    echo "$SCENES" | while IFS=: read -r name sc; do
        B=$(run1 "$OUT/bin/base_$A" "$OUT/shots_base_$A" "$sc !$name" "NOVACN_LANG=6")
        N2=$(run1 "$OUT/bin/new_$N" "$OUT/shots_new_$N" "$sc !$name" "NOVACN_LANG=6")
        b=${B%% *}; n=${N2%% *}
        if ! zh_live "$B" || ! zh_live "$N2"; then bad "reads $A->$N $name: Chinese not live (base: $B; new: $N2)"
        elif [ "$n" -gt 0 ] && [ "$n" -le "$b" ]; then ok "reads $A->$N $name: $b -> $n"; else bad "reads $A->$N $name: $b -> $n"; fi
    done
done 2>&1 | grep "^FAIL" && FAIL=1

say "== screenshots (zh): identical except the S9 help, which must now wrap, and the classic menus' preview help,"
say "   which ui_wrap now breaks between CJK characters (test/cnfilm): those may differ inside that help block only"
cat > "$OUT/inblock.py" <<'EOF'
import sys
a, b = (open(p, 'rb').read()[-720 * 480 * 3:] for p in sys.argv[1:])
xs, ys = set(), set()
for i in range(0, len(a), 3):
    if a[i:i + 3] != b[i:i + 3]: xs.add(i // 3 % 720); ys.add(i // 3 // 720)
sys.exit(0 if xs and min(xs) >= 488 and max(xs) <= 712 and min(ys) >= 330 and max(ys) <= 400 else 1)
EOF
for A in 47104 45056; do for f in "$OUT"/shots_base_$A/*.ppm; do n=$(basename "$f" .ppm)
    if [ "$n" = s9help ]; then continue; fi
    if cmp -s "$f" "$OUT/shots_new_$A/$n.ppm"; then ok "pixels $A $n"
    elif { [ "$n" = cif ] || [ "$n" = cov ]; } && python3 "$OUT/inblock.py" "$f" "$OUT/shots_new_$A/$n.ppm"
    then ok "pixels $A $n: only the preview help block differs"; else bad "pixels $A $n differ"; fi
done; done
mkdir -p "$OUT/en_base" "$OUT/en_new" "$OUT/asan" "$OUT/x"
"$OUT/bin/base_47104" "$OUT/en_base" "H E1 O Z4,4,1,2 P %10 !s9help_en" >/dev/null 2>&1
"$OUT/bin/new_47104" "$OUT/en_new" "H E1 O Z4,4,1,2 P %10 !s9help_en" >/dev/null 2>&1
if cmp -s "$OUT/en_base/s9help_en.ppm" "$OUT/en_new/s9help_en.ppm"; then ok "pixels English S9 help"; else bad "English S9 help differs"; fi
python3 - "$OUT/shots_base_47104/s9help.ppm" "$OUT/shots_new_47104/s9help.ppm" >>"$R" <<'EOF' || FAIL=1
import sys
def load(p):
    d = open(p, 'rb').read(); hdr = d.split(b'\n', 1)[0].split(); w, h = int(hdr[1]), int(hdr[2])
    return w, d[len(d) - w * h * 3:]
def bright(img, x0, x1, y0, y1):
    w, px = img; return sum(1 for y in range(y0, y1) for x in range(x0, x1) if min(px[(y * w + x) * 3:(y * w + x) * 3 + 3]) > 200)
b, n = load(sys.argv[1]), load(sys.argv[2])
# box 258..704 wide; line 1 sits at y 150..195, line 2 at 195..240; the frame line is excluded
over_b, over_n = bright(b, 706, 720, 150, 195), bright(n, 706, 720, 150, 195)
l2_b, l2_n = bright(b, 262, 700, 197, 240), bright(n, 262, 700, 197, 240)
okk = over_b > 0 and over_n == 0 and l2_b == 0 and l2_n > 200
print(("PASS" if okk else "FAIL") + f" S9 zh help: text past the box {over_b} -> {over_n} px, second line {l2_b} -> {l2_n} px")
sys.exit(0 if okk else 1)
EOF
tail -1 "$R"
say "== long S9 help (Z4,3,1,2) stays inside its box, clear of DISP., in zh and en; the baseline must not"
for T in base new; do for L in 6 0; do mkdir -p "$OUT/long_$T"
    env NOVAZH="$(packfor "/${T}_")" NOVACN_LANG=$L "$OUT/bin/${T}_47104" "$OUT/long_$T" "H E1 O Z4,3,1,2 P %5 !long$L" >/dev/null 2>&1; done; done
cat > "$OUT/longhelp.py" <<'EOF'
import sys
def load(p):
    d = open(p, 'rb').read(); hdr = d.split(b'\n', 1)[0].split(); w, h = int(hdr[1]), int(hdr[2])
    return w, d[len(d) - w * h * 3:]
def bright(img, x0, x1, y0, y1):
    w, px = img; return sum(1 for y in range(y0, y1) for x in range(x0, x1) if min(px[(y * w + x) * 3:(y * w + x) * 3 + 3]) > 200)
res = True
for p, name in zip(sys.argv[1:], ("zh", "en")):
    im = load(p)
    # Z4,3,1,2 puts the box at 258..704 x 146..354 and DISP. at 618..698 x 320..348
    beside, right, inside = bright(im, 262, 614, 321, 350), bright(im, 706, 720, 150, 350), bright(im, 262, 700, 150, 318)
    good = beside == 0 and right == 0 and inside > 2000
    res &= good
    print(("PASS" if good else "FAIL") + f" long S9 help ({name}) stays in its box: beside DISP {beside}, right {right}, text {inside} px")
sys.exit(0 if res else 1)
EOF
python3 "$OUT/longhelp.py" "$OUT/long_new/long6.ppm" "$OUT/long_new/long0.ppm" >>"$R" || FAIL=1
if python3 "$OUT/longhelp.py" "$OUT/long_base/long6.ppm" "$OUT/long_base/long0.ppm" >/dev/null; then bad "long-help check passes the overflowing baseline"; else ok "long-help check fails the overflowing baseline"; fi
tail -3 "$R"

say "== AddressSanitizer on the help screens (zh and en)"
for L in 6 0; do
    if env NOVACN_LANG=$L "$OUT/bin/new_asan" "$OUT/asan" "H E1 O Z4,4,1,2 P %5 Z4,5,0,2 %5 Z4,5,8,2 %5" >"$OUT/asan_$L.log" 2>&1
    then ok "asan lang=$L clean"; else bad "asan lang=$L: $(grep -m1 ERROR "$OUT/asan_$L.log")"; fi
done

say "== F1 prefill earns its bytes; F5 offset 0 and failing card"
p=$(run1 "$OUT/bin/new_47104" "$OUT/x" "%60" "NOVACN_LANG=6" | cut -d' ' -f1)
q=$(run1 "$OUT/bin/new_47104" "$OUT/x" "%60" "NOVACN_LANG=6 NOVACN_NOPREFILL=1")
q_reads=$(echo $q | cut -d' ' -f1); q_miss=$(echo $q | cut -d' ' -f2)
if [ "$p" -lt "$q_reads" ]; then ok "prefill: home reads $q_reads without, $p with"; else bad "prefill saves nothing ($q_reads vs $p)"; fi
if [ "$q_miss" = "$q_reads" ]; then ok "no prefill: every miss fetched first time ($q_miss misses, $q_reads fetches)"; else bad "no prefill: $q_miss misses for $q_reads fetches"; fi
# b200 moves the clock 6.6 s: the 500 ms retry runs about 13 times
f=$(run1 "$OUT/bin/new_47104" "$OUT/x" "H E1 O Z4,5,0,2 b200" "NOVACN_LANG=6 NOVACN_FAILIO=1000000" | cut -d' ' -f3)
fb=$(run1 "$OUT/bin/base_47104" "$OUT/x" "H E1 O Z4,5,0,2 b200" "NOVACN_LANG=6 NOVACN_FAILIO=1000000" | cut -d' ' -f3)
if [ "$f" != x ] && [ "$f" -ge 6 ] && [ "$f" -le 40 ]; then ok "card gone: $fb -> $f open attempts in 200 frames, retries kept going"; else bad "card gone: $fb -> $f open attempts"; fi
clean=$(run1 "$OUT/bin/new_47104" "$OUT/rec/clean" "H E1 O Z4,5,0,2 b600 !s" "NOVACN_LANG=6")
for knob in NOVACN_FAILIO=5 NOVACN_SHORTREAD=3; do
    r=$(run1 "$OUT/bin/new_47104" "$OUT/rec/$knob" "H E1 O Z4,5,0,2 b600 !s" "NOVACN_LANG=6 $knob")
    if zh_live "$r" && zh_live "$clean" && cmp -s "$OUT/rec/clean/s.ppm" "$OUT/rec/$knob/s.ppm"
    then ok "$knob: the screen recovers to the clean frame ($r)"; else bad "$knob: no recovery ($r; clean $clean)"; fi
done

say "== CPU, home, 3000 frames (host)"
ms() { NOVAZH="$(packfor "$1")" NOVACN_LANG=6 "$1" "$OUT/x" "%3000" | sed -n 's/.*: \([0-9.]*\) ms.*/\1/p'; }
mb=$(ms "$OUT/bin/base_47104"); mn=$(ms "$OUT/bin/new_47104")
if python3 -c "import sys; sys.exit(0 if $mn <= $mb * 0.95 else 1)"; then ok "ms/frame $mb -> $mn"; else bad "ms/frame $mb -> $mn"; fi

[ $FAIL = 0 ] && say "ALL PASS" || say "SOME CHECKS FAILED"
exit $FAIL
