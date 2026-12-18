#!/bin/bash
# start_sync.sh - Lanza sync_server_mini.py en Linux (PC del OBS)
# Uso: ./start_sync.sh [--dir /ruta/assets] [--port 4456]
# Se recomienda correrlo con nohup o como servicio systemd user.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ASSETS_DIR="$SCRIPT_DIR/assets"
PORT=4456

# Parse args
while [[ $# -gt 0 ]]; do
    case $1 in
        --dir)
            ASSETS_DIR="$2"
            shift 2
            ;;
        --port)
            PORT="$2"
            shift 2
            ;;
        *)
            echo "Uso: $0 [--dir /ruta/assets] [--port 4456]"
            exit 1
            ;;
    esac
done

# Verificar Python
if ! command -v python3 &> /dev/null; then
    echo "ERROR: python3 no encontrado en PATH" >&2
    exit 1
fi

# Verificar sync_server_mini.py
SYNC_SERVER="$SCRIPT_DIR/sync_server_mini.py"
if [[ ! -f "$SYNC_SERVER" ]]; then
    echo "ERROR: No se encuentra sync_server_mini.py en $SCRIPT_DIR" >&2
    exit 1
fi

# Verificar assets
if [[ ! -d "$ASSETS_DIR" ]]; then
    echo "ERROR: Carpeta assets no existe: $ASSETS_DIR" >&2
    exit 1
fi

# Resolver ruta absoluta
ASSETS_DIR="$(cd "$ASSETS_DIR" && pwd)"

echo "Iniciando ConsolaOBS Sync Server..."
echo "  Directorio: $ASSETS_DIR"
echo "  Puerto: $PORT"
echo "  Panel: http://127.0.0.1:$PORT/panel"
echo "  Discovery UDP: 4457"
echo "  Log: $SCRIPT_DIR/sync_server.log"
echo ""

# Lanzar (stdout/stderr al log, sinhup para que sobreviva al cierre de terminal)
nohup python3 "$SYNC_SERVER" --dir "$ASSETS_DIR" --port "$PORT" \
    >> "$SCRIPT_DIR/sync_server.log" 2>&1 &

PID=$!
echo "Servidor iniciado (PID: $PID)"
echo "$PID" > "$SCRIPT_DIR/sync.pid"

# Esperar un poco y verificar que sigue vivo
sleep 2
if kill -0 "$PID" 2>/dev/null; then
    echo "OK: Servidor corriendo."
    echo "Para detener: kill $PID  o  echo 1 > $SCRIPT_DIR/sync.stop"
    echo "Para vincular: echo 1 > $SCRIPT_DIR/sync.pair  (abre 120s)"
else
    echo "ERROR: El servidor se detuvo. Ver log: $SCRIPT_DIR/sync_server.log" >&2
    exit 1
fi