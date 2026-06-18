#!/bin/bash
# traffic-generator.sh — Generador de tráfico para poblar métricas en Grafana
#
# Uso:
#   chmod +x traffic-generator.sh
#   ./traffic-generator.sh [--host localhost] [--interval 0.5] [--iterations 0]
#
# Parámetros opcionales:
#   --host       Host del API Gateway (default: localhost)
#   --interval   Segundos entre requests (default: 0.5)
#   --iterations Número de iteraciones (0 = infinito)
#
# Requiere: curl
# ─────────────────────────────────────────────────────────────

set -euo pipefail

# ── Valores por defecto ────────────────────────────────────────
HOST="${GATEWAY_HOST:-localhost}"
PORT="${GATEWAY_PORT:-5000}"
INTERVAL="${INTERVAL:-0.5}"
ITERATIONS="${ITERATIONS:-0}"   # 0 = bucle infinito

BASE_URL="http://${HOST}:${PORT}"
counter=0
errors=0
success=0

# ── Colores para output ────────────────────────────────────────
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# ── Función de cleanup ─────────────────────────────────────────
cleanup() {
    echo ""
    echo "────────────────────────────────────────"
    echo -e "${YELLOW}Generador detenido.${NC}"
    echo "  Total requests: $counter"
    echo -e "  Exitosos:       ${GREEN}$success${NC}"
    echo -e "  Errores:        ${RED}$errors${NC}"
    echo "────────────────────────────────────────"
    exit 0
}
trap cleanup SIGINT SIGTERM

# ── Función: hacer request y contar resultado ──────────────────
do_request() {
    local url="$1"
    local method="${2:-GET}"
    local status

    # Ejecutar curl silencioso, capturando solo el HTTP status code
    status=$(curl -s -o /dev/null -w "%{http_code}" -X "$method" "$url" --max-time 3 2>/dev/null || echo "000")

    counter=$((counter + 1))

    if [[ "$status" -ge 200 && "$status" -lt 400 ]]; then
        success=$((success + 1))
        echo -e "${GREEN}[$counter]${NC} $method $url → HTTP $status"
    else
        errors=$((errors + 1))
        echo -e "${RED}[$counter]${NC} $method $url → HTTP $status (error)"
    fi
}

# ── Banner de inicio ───────────────────────────────────────────
echo "═══════════════════════════════════════════"
echo "  🚀 Traffic Generator — Prometheus Lab"
echo "  Target: $BASE_URL"
echo "  Interval: ${INTERVAL}s"
echo "  Iterations: $([ "$ITERATIONS" -eq 0 ] && echo 'infinite' || echo "$ITERATIONS")"
echo "  Press Ctrl+C to stop"
echo "═══════════════════════════════════════════"

# ── Bucle principal ────────────────────────────────────────────
iter=0
while true; do
    iter=$((iter + 1))

    # ── Requests al API Gateway ──────────────────────────────
    do_request "$BASE_URL/api/data"       "GET"
    do_request "$BASE_URL/health"         "GET"

    # Simular ráfaga ocasional (cada 10 iteraciones)
    if (( iter % 10 == 0 )); then
        echo -e "${YELLOW}[burst]${NC} Enviando ráfaga de 5 requests..."
        for _ in {1..5}; do
            do_request "$BASE_URL/api/data" "GET"
        done
    fi

    # Mostrar resumen cada 20 iteraciones
    if (( iter % 20 == 0 )); then
        echo "────────────────────────────────────────"
        echo "  Iteración $iter | OK: $success | ERR: $errors"
        echo "────────────────────────────────────────"
    fi

    # Esperar antes del siguiente ciclo
    sleep "$INTERVAL"

    # Salir si se alcanzó el límite de iteraciones
    if [[ "$ITERATIONS" -gt 0 && "$iter" -ge "$ITERATIONS" ]]; then
        cleanup
    fi
done
