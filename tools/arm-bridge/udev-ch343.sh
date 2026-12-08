#!/usr/bin/env bash
# MIC에서 한 번(sudo): 서보 보드(CH343, 1a86:55d3) USB 장치에 dialout 쓰기 권한을 준다.
# 브리지가 둘러보기·실행 직전에 보드를 리셋할 수 있어야 두 번째 연결부터도 서보가 응답한다(보드는 리셋 직후 첫 연결만 확실하다).
#   sudo bash ~/welding-hitl/tools/arm-bridge/udev-ch343.sh
set -euo pipefail
RULE='SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="1a86", ATTR{idProduct}=="55d3", MODE="0664", GROUP="dialout"'
F=/etc/udev/rules.d/99-ch343.rules
[ "$(id -u)" = 0 ] || { echo "sudo로 돌린다: sudo bash $0" >&2; exit 1; }
grep -qF 'GROUP="dialout"' "$F" 2>/dev/null || echo "$RULE" >>"$F"
udevadm control --reload
udevadm trigger --subsystem-match=usb --attr-match=idVendor=1a86 --attr-match=idProduct=55d3
sleep 1
echo "규칙 파일 $F:"; cat "$F"
for n in $(lsusb -d 1a86:55d3 | sed -E 's/Bus ([0-9]+) Device ([0-9]+).*/\/dev\/bus\/usb\/\1\/\2/'); do
  echo "장치 $n: $(stat -c '%A %G' "$n")  (dialout이면 됐다)"
done
