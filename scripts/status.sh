#!/usr/bin/env bash
set -eu
[[ $EUID == 0 ]] || { echo 'Use sudo bash scripts/status.sh'; exit 1; }
systemctl show casa-zica-cam.service -p ActiveState -p SubState -p NRestarts -p MemoryCurrent -p User
/usr/bin/python3 -I /usr/local/libexec/casa-zica-cam/gravador.py status
