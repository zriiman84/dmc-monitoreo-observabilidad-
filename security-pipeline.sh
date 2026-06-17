#!/bin/bash
# security-pipeline.sh — Pipeline de Seguridad DevSecOps
#
# Ejecuta 4 herramientas de seguridad en orden:
#   1. TruffleHog   → detección de secretos en el código fuente
#   2. Semgrep      → SAST (análisis estático de seguridad)
#   3. pip-audit    → escaneo de dependencias Python con CVEs
#   4. Trivy        → escaneo de imágenes Docker (vulnerabilidades)
#
# Uso:
#   chmod +x security-pipeline.sh
#   ./security-pipeline.sh [--image myapp:latest] [--skip-trivy]
#
# Salida:
#   security-report.txt   → resumen de hallazgos
# ─────────────────────────────────────────────────────────────

set -uo pipefail

# ── Configuración ─────────────────────────────────────────────
IMAGE="${DOCKER_IMAGE:-api-gateway:latest}"
REPORT_FILE="security-report.txt"
TIMESTAMP=$(date '+%Y-%m-%d %H:%M:%S')

# Colores
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

# Contadores de hallazgos
total_issues=0

# ── Función helper ─────────────────────────────────────────────
log_step() {
    echo ""
    echo -e "${BLUE}══════════════════════════════════════════${NC}"
    echo -e "${BLUE}  $1${NC}"
    echo -e "${BLUE}══════════════════════════════════════════${NC}"
}

log_ok()   { echo -e "${GREEN}  ✅ $1${NC}"; }
log_warn() { echo -e "${YELLOW}  ⚠️  $1${NC}"; total_issues=$((total_issues + 1)); }
log_err()  { echo -e "${RED}  ❌ $1${NC}"; total_issues=$((total_issues + 1)); }
log_skip() { echo -e "${YELLOW}  ⏭️  $1 (herramienta no instalada — omitida)${NC}"; }

# ── Banner ─────────────────────────────────────────────────────
echo "═══════════════════════════════════════════════"
echo "  🔐 Security Pipeline — Prometheus Lab"
echo "  Fecha: $TIMESTAMP"
echo "  Imagen objetivo: $IMAGE"
echo "═══════════════════════════════════════════════"

# Iniciar reporte
{
  echo "=== SECURITY PIPELINE REPORT ==="
  echo "Fecha: $TIMESTAMP"
  echo "Proyecto: prometheus-lab"
  echo ""
} > "$REPORT_FILE"

# ─────────────────────────────────────────────────────────────
# PASO 1: TruffleHog — Detección de secretos en el código
# Busca API keys, tokens, passwords hardcodeados en archivos
# ─────────────────────────────────────────────────────────────
log_step "[1/4] Detección de Secretos (TruffleHog)"

if command -v trufflehog &>/dev/null; then
    echo "  Escaneando directorio actual..."
    # --json: salida en JSON para procesamiento
    # --no-update: no actualizar detectores online
    if trufflehog filesystem . --json --no-update 2>/dev/null | tee /tmp/trufflehog-output.json | python3 -c "
import sys, json
lines = sys.stdin.read().strip().split('\n')
count = 0
for line in lines:
    if line:
        try:
            finding = json.loads(line)
            print(f'  HALLAZGO: {finding.get(\"DetectorName\",\"?\")} en {finding.get(\"SourceMetadata\",{}).get(\"Data\",{}).get(\"Filesystem\",{}).get(\"file\",\"?\")}')
            count += 1
        except:
            pass
if count == 0:
    print('  Sin secretos detectados.')
else:
    print(f'  Total hallazgos: {count}')
" 2>/dev/null; then
        log_ok "TruffleHog completado"
    else
        log_warn "TruffleHog encontró posibles secretos — revisar /tmp/trufflehog-output.json"
    fi
    echo "[1/4] TruffleHog — ver /tmp/trufflehog-output.json" >> "$REPORT_FILE"
else
    log_skip "TruffleHog"
    echo "[1/4] TruffleHog — no instalado" >> "$REPORT_FILE"
    echo ""
    echo "  Para instalar:"
    echo "    curl -sSfL https://raw.githubusercontent.com/trufflesecurity/trufflehog/main/scripts/install.sh | sh -s -- -b /usr/local/bin"
fi

# ─────────────────────────────────────────────────────────────
# PASO 2: Semgrep — SAST (análisis estático de código Python)
# Detecta: inyecciones, insecure defaults, hardcoded secrets, etc.
# ─────────────────────────────────────────────────────────────
log_step "[2/4] SAST — Análisis Estático (Semgrep)"

if command -v semgrep &>/dev/null; then
    echo "  Escaneando archivos Python..."
    # --config=auto: descarga reglas actualizadas de la comunidad Semgrep
    # --quiet: solo hallazgos, sin output de progreso
    semgrep --config=auto --quiet --json \
        --include="*.py" \
        . 2>/dev/null | python3 -c "
import sys, json
try:
    data = json.load(sys.stdin)
    results = data.get('results', [])
    if not results:
        print('  Sin hallazgos de SAST.')
    else:
        for r in results[:10]:  # Mostrar máximo 10
            print(f'  [{r[\"extra\"][\"severity\"]}] {r[\"check_id\"]} — {r[\"path\"]}:{r[\"start\"][\"line\"]}')
        if len(results) > 10:
            print(f'  ... y {len(results)-10} hallazgos más')
        print(f'  Total: {len(results)} hallazgos')
except Exception as e:
    print(f'  Error parseando output: {e}')
" 2>/dev/null || true
    log_ok "Semgrep completado"
    echo "[2/4] Semgrep SAST — completado" >> "$REPORT_FILE"
else
    log_skip "Semgrep"
    echo "[2/4] Semgrep — no instalado" >> "$REPORT_FILE"
    echo ""
    echo "  Para instalar:"
    echo "    pip install semgrep"
    echo "  Para ejecutar manualmente:"
    echo "    semgrep --config=auto --include='*.py' ."
fi

# ─────────────────────────────────────────────────────────────
# PASO 3: pip-audit — Escaneo de dependencias Python
# Busca CVEs conocidos en los paquetes de requirements.txt
# ─────────────────────────────────────────────────────────────
log_step "[3/4] Escaneo de Dependencias Python (pip-audit)"

if command -v pip-audit &>/dev/null; then
    echo "  Escaneando requirements.txt..."
    if pip-audit -r requirements.txt --format=json 2>/dev/null | python3 -c "
import sys, json
try:
    data = json.load(sys.stdin)
    deps = data.get('dependencies', [])
    vulns = [(d['name'], v['id'], v['fix_versions']) for d in deps for v in d.get('vulns', [])]
    if not vulns:
        print('  Sin vulnerabilidades conocidas en dependencias. ✅')
    else:
        for name, vuln_id, fixes in vulns:
            print(f'  VULN: {name} → {vuln_id} (fix: {fixes})')
        print(f'  Total CVEs encontrados: {len(vulns)}')
except Exception as e:
    print(f'  Error: {e}')
"; then
        log_ok "pip-audit completado"
    else
        log_warn "pip-audit encontró vulnerabilidades en dependencias"
    fi
    echo "[3/4] pip-audit — completado" >> "$REPORT_FILE"
else
    log_skip "pip-audit"
    echo "[3/4] pip-audit — no instalado" >> "$REPORT_FILE"
    echo ""
    echo "  Para instalar:"
    echo "    pip install pip-audit"
    echo "  Para ejecutar manualmente:"
    echo "    pip-audit -r requirements.txt"
fi

# ─────────────────────────────────────────────────────────────
# PASO 4: Trivy — Escaneo de imagen Docker
# Detecta CVEs en OS packages y librerías dentro del contenedor
# ─────────────────────────────────────────────────────────────
log_step "[4/4] Escaneo de Imagen Docker (Trivy)"

if command -v trivy &>/dev/null; then
    echo "  Escaneando imagen: $IMAGE"
    echo "  (Solo HIGH y CRITICAL)"
    # --severity HIGH,CRITICAL: filtra solo vulnerabilidades relevantes
    # --no-progress: output limpio para pipelines
    trivy image "$IMAGE" \
        --severity HIGH,CRITICAL \
        --no-progress \
        --format table \
        2>/dev/null || true

    log_ok "Trivy completado"
    echo "[4/4] Trivy image scan — completado ($IMAGE)" >> "$REPORT_FILE"
else
    log_skip "Trivy"
    echo "[4/4] Trivy — no instalado" >> "$REPORT_FILE"
    echo ""
    echo "  Para instalar (macOS/Linux):"
    echo "    brew install trivy          # macOS"
    echo "    apt-get install trivy       # Debian/Ubuntu"
    echo ""
    echo "  Para ejecutar manualmente:"
    echo "    trivy image $IMAGE --severity HIGH,CRITICAL"
fi

# ─────────────────────────────────────────────────────────────
# RESUMEN FINAL
# ─────────────────────────────────────────────────────────────
echo ""
echo "═══════════════════════════════════════════════"
echo -e "  🏁 Pipeline completado"
echo "  Reporte guardado en: $REPORT_FILE"
if [[ $total_issues -eq 0 ]]; then
    echo -e "  ${GREEN}Sin problemas críticos detectados ✅${NC}"
else
    echo -e "  ${RED}$total_issues issue(s) encontrado(s) — revisar output arriba${NC}"
fi
echo "═══════════════════════════════════════════════"

{
  echo ""
  echo "Total issues detectados: $total_issues"
  echo "=== FIN DEL REPORTE ==="
} >> "$REPORT_FILE"

exit 0
