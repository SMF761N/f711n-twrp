#!/usr/bin/env bash
# Build TWRP for SM-F711N (Galaxy Z Flip3, Korea) from:
#   * the F711N stock firmware AP tar (for recovery, kernel, vendor modules)
#   * the SM-F711B TWRP (Odin .tar or recovery .img)
#
#   ./build.sh AP_F711N....tar TWRP-3.6.2_b2q_v1.0.1.tar [out_dir]
#
# Requires (Linux / WSL): bash, python3 (3.8+), lz4, tar, debugfs (e2fsprogs), md5sum
set -euo pipefail

usage() { sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 1; }
[ $# -ge 2 ] || usage

AP_TAR=$(realpath "$1")
TWRP_IN=$(realpath "$2")
OUT_DIR=$(realpath -m "${3:-out}")
ROOT=$(cd "$(dirname "$0")" && pwd)
WORK=${WORK:-$ROOT/work}
PY="python3 -I"

for t in python3 lz4 tar debugfs md5sum; do
  command -v "$t" >/dev/null || { echo "missing tool: $t" >&2; exit 1; }
done
mkdir -p "$WORK" "$OUT_DIR"

FW=$(basename "$AP_TAR" | sed -n 's/^AP_\([A-Z0-9]*\)_.*/\1/p')
FW=${FW:-custom}
echo "== firmware: $FW"

# 1. stock recovery -------------------------------------------------------
if [ ! -s "$WORK/stock_recovery.img" ]; then
  echo "== extracting stock recovery"
  tar -xOf "$AP_TAR" recovery.img.lz4 | lz4 -dc > "$WORK/stock_recovery.img"
fi

# 2. TWRP image -----------------------------------------------------------
case "$TWRP_IN" in
  *.tar|*.tar.md5) tar -xOf "$TWRP_IN" recovery.img > "$WORK/twrp_recovery.img" ;;
  *.lz4)           lz4 -dc "$TWRP_IN" > "$WORK/twrp_recovery.img" ;;
  *)               cp "$TWRP_IN" "$WORK/twrp_recovery.img" ;;
esac

# 3. vendor partition (streamed out of super.img, ~2 GB) ------------------
if [ ! -s "$WORK/vendor.img" ]; then
  echo "== extracting vendor from super.img (takes a few minutes)"
  # lp_extract stops reading once vendor is complete -> tar gets SIGPIPE; that's fine
  set +o pipefail
  tar -xOf "$AP_TAR" super.img.lz4 | lz4 -dc | $PY "$ROOT/tools/lp_extract.py" vendor "$WORK/vendor.img" || true
  set -o pipefail
  [ -s "$WORK/vendor.img" ] || { echo "vendor extraction failed" >&2; exit 1; }
fi

# 4. touch modules + firmware from vendor ---------------------------------
rm -rf "$WORK/vendor_modules" "$WORK/vendor_firmware"
mkdir -p "$WORK/vendor_modules" "$WORK/vendor_firmware"
debugfs -R "rdump /lib/modules $WORK/vendor_modules" "$WORK/vendor.img" 2>/dev/null
for fw in fts2ca78y_b2.bin fts9cu80f_b2.bin ztw522_b2.bin; do
  debugfs -R "dump /firmware/$fw $WORK/vendor_firmware/$fw" "$WORK/vendor.img" 2>/dev/null
  [ -s "$WORK/vendor_firmware/$fw" ] || { echo "missing /vendor/firmware/$fw" >&2; exit 1; }
done

# 5. build ----------------------------------------------------------------
IMG="$WORK/recovery.img"
$PY "$ROOT/tools/port_recovery.py" \
  --stock "$WORK/stock_recovery.img" --twrp "$WORK/twrp_recovery.img" \
  --modules "$WORK/vendor_modules/modules" --firmware "$WORK/vendor_firmware" \
  --out "$IMG"

# 6. Odin package ---------------------------------------------------------
NAME="TWRP-3.6.2_b2q_F711N_$FW"
(cd "$WORK" && tar --format=ustar -cf "$OUT_DIR/$NAME.tar" recovery.img)
cp "$OUT_DIR/$NAME.tar" "$OUT_DIR/$NAME.tar.md5"
(cd "$OUT_DIR" && md5sum "$NAME.tar") >> "$OUT_DIR/$NAME.tar.md5"
cp "$IMG" "$OUT_DIR/recovery_${NAME}.img"

echo "== done"
ls -l "$OUT_DIR/$NAME.tar" "$OUT_DIR/$NAME.tar.md5" "$OUT_DIR/recovery_${NAME}.img"
