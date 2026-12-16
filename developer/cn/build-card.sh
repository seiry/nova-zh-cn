#!/bin/sh
# The whole card with the Chinese add-on, for both firmware versions: out/cn/card/ (what CI builds and uploads)
#   GX80LDR.BIN   the card dispatcher, which starts NOVA12.BIN or NOVA13.BIN by the camera's firmware
#   NOVA12.BIN    NOVA13.BIN   the release payloads of cn/build-cn.sh
#   NOVALUTS.BIN  NOVA 1.0.0's pack, byte for byte, plus the records built after it (gen/mkluts.py --append-to)
#   NOVAZH.BIN    the Chinese strings and glyphs (cn/tools/mkzh.py), checked by cn/tools/zh_verify.py
#   SHA256SUMS
# No firmware is needed: v1.3 replays tools/port13/v13_answers.tsv. Fetched into ../tmp/ (pinned): NOVA 1.0.0's release,
# Film-Luts, and Leica's Standard sample (gen/leica.py). PY = a python with numpy and Pillow.
set -e
cd "$(dirname "$0")/.."
PY=${PY:-python3}; export PY
OUT=out/cn/card; DL=../tmp
NOVA_ZIP=https://github.com/frxncyyy/nova/releases/download/v1.0.0/NOVA-1.0.0.zip
NOVA_ZIP_SHA=844a89cff973cfb0728ef96784239b20aaf9ec9bffdf9740c5217d0f8461cc8c
FILMLUTS=https://github.com/YahiaAngelo/Film-Luts; FILMLUTS_REV=af957b631a304e6be94778b96cb3395de3438e9f
sha() { $PY -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"; }

mkdir -p "$DL/nova-1.0.0" "$OUT"
Z=$DL/nova-1.0.0/NOVA-1.0.0.zip
[ -f "$Z" ] || curl -sfL -o "$Z" "$NOVA_ZIP"
[ "$(sha "$Z")" = $NOVA_ZIP_SHA ] || { echo "$Z is not NOVA 1.0.0's release (sha256)"; exit 2; }
unzip -o -q "$Z" NOVALUTS.BIN -d "$DL/nova-1.0.0"
F=$DL/nightFEAT/clones/Film-Luts
[ -d "$F" ] || git clone -q --depth 1 "$FILMLUTS" "$F"
if [ "$(git -C "$F" rev-parse HEAD)" != $FILMLUTS_REV ]; then
    git -C "$F" fetch -q --depth 1 origin $FILMLUTS_REV; git -C "$F" checkout -q $FILMLUTS_REV
fi

FLAVOUR=release sh cn/build-cn.sh
FLAVOUR=release FW=13 sh cn/build-cn.sh
cp out/cn/cam/GX80LDR_nova.BIN "$OUT/NOVA12.BIN"; cp out/cn/cam13/GX80LDR_nova.BIN "$OUT/NOVA13.BIN"

SDK=sdk; FWDEF=-DNOVA_FW=12; CF=$(sed -n 's/^CF="\(.*\)"$/\1/p' build.sh); eval "CF=\"$CF\""
T=$(mktemp -d)
clang $CF -Oz -c src/fwdisp.c -o "$T/fwdisp.o"; ld.lld -T fwdisp.ld "$T/fwdisp.o" -o "$T/fwdisp.elf"
llvm-objcopy -O binary "$T/fwdisp.elf" "$OUT/GX80LDR.BIN"; rm -rf "$T"

$PY gen/mkluts.py --append-to "$DL/nova-1.0.0/NOVALUTS.BIN" --out "$OUT/NOVALUTS.BIN"
$PY cn/tools/mkzh.py -o "$OUT/NOVAZH.BIN"
$PY cn/tools/zh_verify.py "$OUT/NOVAZH.BIN"
(cd "$OUT" && for f in GX80LDR.BIN NOVA12.BIN NOVA13.BIN NOVALUTS.BIN NOVAZH.BIN; do echo "$(sha "$f")  $f"; done > SHA256SUMS)
cat "$OUT/SHA256SUMS"
