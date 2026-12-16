#!/bin/sh
# Build NOVA for the camera with the Chinese add-on.
#
#   sh cn/build-cn.sh              -> out/cn/cam/GX80LDR_nova.BIN  (firmware 1.2, release) + out/cn/cam/test/
#   FW=13 sh cn/build-cn.sh        -> out/cn/cam13/GX80LDR_nova.BIN (firmware 1.3, release) + out/cn/cam13/test/
#   FLAVOUR=test sh cn/build-cn.sh -> only the test flavour
#
# Upstream carries only the text-path hooks listed in cn/README.md. The module list, the test symbols and the compiler flags are read out of ../build.sh so the
# two builds cannot drift apart, and the only difference is the substitution of three files for one:
#
#   src/i18n.c            -> cn/src/i18n_renamed.c   the same file, #included with its public symbols renamed to real_*
#                            cn/src/cn_hooks.c       the public tr()/i18n_*() over both implementations
#                            cn/src/cn.c             the Chinese engine
#
# FW=13 needs the rewritten tree that tools/port13/mkv13.py produces (every firmware address relocated). With the decrypted
# firmware images it asks them and records the answers in tools/port13/v13_answers.tsv; without them (CI) it replays that
# file and refuses when the source asks something new. This script generates the tree when it is missing, then compiles
# inside it with SDK=sdk13, because the v1.3 build must see the rewritten src/ and sdk13/gx80.h -- including through
# cn/src/i18n_renamed.c, which #includes ../../src/i18n.c by relative path. That is also why cn/ is copied into the tree.
#
# Only the SD-boot payload (a:\GX80LDR.BIN, linked at 0x800000) is produced. The other link base build.sh knows,
# 0x80c000, leaves _end at 0x908a00 -- 7.7 KB below the warm-restart journal -- and the add-on costs 12.8 KB, so that
# flavour does not link with Chinese in it. It is the same 7.7 KB that limits NOVALANG.BIN there, so translations were
# never roomy in it either; the payload has ~50 KB and is what the camera actually boots.
#
# No decrypted firmware is needed, and nothing outside out/ is written but tools/port13/v13_answers.tsv (with the images).
set -e
export LC_ALL=C   # the link order is the glob order of $T/*.o: en_US puts cn_hooks.o before cn.o, C after
cd "$(dirname "$0")/.."
DEVDIR=$PWD; B=$DEVDIR/build.sh
FW=${FW:-12}; FLAVOUR=${FLAVOUR:-both}

if [ "$FW" = 13 ]; then
    SDK=sdk13; ROOT=$DEVDIR/out/v13/tree; OUT=$DEVDIR/out/cn/cam13
    if [ ! -f "$ROOT/V13_REWRITE.tsv" ] || ! newer=$(find src sdk tools/port13 -type f -newer "$ROOT/V13_REWRITE.tsv") || [ -n "$newer" ]; then
        echo "FW=13: no rewritten tree, or src/ is newer than it: generating it"
        GX80_ROOT=${GX80_ROOT:-$DEVDIR/../../gx85-prime/research} ${PY:-py -3} tools/port13/mkv13.py "$DEVDIR" "$ROOT" || { echo "FW=13: mkv13 refused: NO v1.3 BUILD"; exit 2; }
    fi
    rm -rf "$ROOT/cn"; cp -r "$DEVDIR/cn" "$ROOT/cn"     # so i18n_renamed.c picks up the rewritten src/i18n.c
else
    SDK=sdk; ROOT=$DEVDIR; OUT=$DEVDIR/out/cn/cam
fi
FWDEF="-DNOVA_FW=$FW"
mkdir -p "$OUT" "$OUT/test"

# clang/ld.lld/llvm-objcopy are not always on PATH (on Windows they usually are not)
for t in clang ld.lld llvm-objcopy llvm-nm; do
    command -v $t >/dev/null 2>&1 && continue
    for d in "/c/Program Files/LLVM/bin" "/usr/lib/llvm/bin" "/usr/local/opt/llvm/bin"; do
        [ -x "$d/$t.exe" ] && PATH="$d:$PATH" && export PATH && continue
        [ -x "$d/$t" ] && PATH="$d:$PATH" && export PATH && continue
    done
    command -v $t >/dev/null 2>&1 || { echo "$t not found (install LLVM or put it on PATH)"; exit 2; }
done

# everything below is read out of build.sh so that the two builds stay in step
LIST=$(sed -n 's/.*LIST="\(.*\)"$/\1/p' $B | head -1)
LIST="$LIST $(sed -n 's/.*LIST="\$LIST \(.*\)".*/\1/p' $B | head -1)"   # the S9 modules build.sh appends
TESTSYMS=$(sed -n 's/^TESTSYMS="\(.*\)"$/\1/p' $B)
CF=$(sed -n 's/^CF="\(.*\)"$/\1/p' $B)
eval "$(grep '^xflag() ' $B)"
[ -n "$LIST" ] && [ -n "$CF" ] && [ "$(xflag s9menu)" = -Os ] || { echo "cannot read LIST/CF/xflag out of $B"; exit 2; }
eval "CF=\"$CF\""                                  # expand $SDK / $FWDEF inside the copied flags
LIST=$(echo "$LIST" | sed 's/ i18n//')             # src/i18n.c is compiled through cn/src/i18n_renamed.c instead
CN="cn/src/cn.c cn/src/cn_hooks.c cn/src/i18n_renamed.c"

cd "$ROOT"
one() {   # $1 = flavour (release|test), $2 = output dir
    T=$(mktemp -d -p .); FX=""; LU=""
    if [ "$1" = test ]; then FX="-DNOVA_TEST"; for s in $TESTSYMS; do LU="$LU -u $s"; done; fi
    for f in $LIST; do X=$(xflag $f)
        clang $CF $FX $X -c src/$f.c -o $T/$f.o & done
    for f in $CN;    do clang $CF $FX -Os -c $f -o $T/$(basename $f .c).o & done
    wait
    clang $CF $FX -c src/tramp.S -o $T/tramp.o
    clang $CF $FX -DNOVA_PAYLOAD -c src/fw.c -o $T/fw.o
    ld.lld -T nova_payload.ld --gc-sections $LU $T/*.o -o $T/novap.elf
    if llvm-nm -u $T/novap.elf | grep -q .; then echo "UNDEFINED SYMBOLS ($1):"; llvm-nm -u $T/novap.elf; rm -rf $T; exit 1; fi
    llvm-objcopy -O binary $T/novap.elf $2/GX80LDR_nova.BIN; llvm-nm $T/novap.elf | sort > $2/nova_payload.sym
    rm -rf $T
    END=$(grep ' _end$' $2/nova_payload.sym | cut -c1-8)
    FREE=$((0x90a800 - 0x$END))
    echo "fw$FW $1: $(stat -c %s $2/GX80LDR_nova.BIN) B GX80LDR_nova.BIN; _end 0x$END, $FREE B of free RAM for the glyph cache"
    [ "$FREE" -ge 20480 ] || echo "     WARNING: only $FREE B free; the engine wants ~20 KB of glyph arena to stay quiet"
    [ "$1" != release ] || [ "$FREE" -ge 45568 ] ||
        echo "     WARNING: $FREE B free; under 2 KB of margin left before S9 pages reload glyphs every frame (~43.5 KB, cn/README.md)"
}

[ "$FLAVOUR" = test ] || one release "$OUT"
[ "$FLAVOUR" = release ] || one test "$OUT/test"
