#!/bin/bash
# Transfiere estado + vídeos a la Pico. Uso:
#   ./transferir.sh            -> busca la Pico en la LAN
#   ./transferir.sh 192.168.1.50
set -e
cd "$(dirname "$0")"

HOST="$1"
if [ -z "$HOST" ]; then
  echo "Buscando la Pico en la red…"
  HOST="$(python3 descubrir_pico.py | head -1)"
fi

echo "Pico: $HOST"
exec python3 transfer_to_pico.py --host "$HOST" "${@:2}"
