# Proyecto Final: Sistema de Monitoreo Completo

Proyecto final del Día 3: stack completo de observabilidad con métricas, logs, trazas y alertas para una arquitectura de 3 microservicios.
Esto ha implicado realizar modificaciones en el código fuente proporcionado por el ejercicio "ejercicios-dia3.html"; los cuales se indican en la segunda sección del README.

---

## SECCIÓN A: Descripción de archivos principales

| Archivo | Tipo | Responsabilidad principal |
|---|---|---|
| `api-gateway.py` | Microservicio Python | Punto de entrada del sistema. Recibe requests del usuario, valida autenticación llamando a Auth Service, obtiene datos de Data Service y retorna la respuesta agregada. Expone métricas en `/metrics` y trazas hacia Jaeger. |
| `auth-service.py` | Microservicio Python | Simula la validación de tokens (90% éxito / 10% fallo aleatorio). Registra intentos fallidos clasificados por razón (`invalid_token`, `expired`). Expone métricas de autenticación usadas en el dashboard de Seguridad. |
| `data-service.py` | Microservicio Python | Simula consultas a una base de datos con latencia variable según el tipo de query (SELECT, JOIN, AGGREGATE). Retorna registros de muestra. Genera los histogramas de duración de queries usados en el dashboard de Business Metrics. |
| `docker-compose-full.yml` | Docker Compose | Orquesta los 10 servicios del stack completo en una red Docker compartida (`monitoring`): los 3 microservicios, Prometheus, Node Exporter, AlertManager, Loki, Promtail, Jaeger y Grafana. Define volúmenes persistentes para cada servicio. |
| `Dockerfile` | Docker | Imagen base Python 3.11 para los 3 microservicios. Usa `ARG SERVICE` para seleccionar qué archivo `.py` ejecutar, permitiendo construir las 3 imágenes desde un único Dockerfile. |
| `requirements.txt` | Python | Dependencias comunes a los 3 microservicios: Flask, prometheus-client, OpenTelemetry SDK, exportador OTLP, e instrumentaciones automáticas de Flask y requests. |
| `prometheus.yml` | Prometheus | Configura los 6 jobs de scraping (Prometheus, Node Exporter, AlertManager y los 3 microservicios), los intervalos de recolección, y apunta al AlertManager para el envío de alertas. |
| `alert-rules.yml` | Prometheus | Define 6 recording rules (pre-cómputo de expresiones costosas para dashboards) y 12 alertas distribuidas en 4 grupos: microservicios, infraestructura, disponibilidad y seguridad. Incluye las 5 alertas requeridas por el ejercicio. |
| `alertmanager.yml` | AlertManager | Enruta las alertas según su severidad y equipo hacia distintos receivers (crítico, seguridad, infraestructura, warning). Define reglas de inhibición para evitar notificaciones redundantes. Incluye configuración comentada para Slack y Email. |
| `promtail-config.yml` | Promtail | Agente de recolección de logs. Descubre contenedores Docker vía socket, lee sus archivos de log en formato JSON, extrae campos estructurados (`level`, `service`, `request_id`) y los envía a Loki con labels para filtrado en Grafana. |
| `grafana/provisioning/datasources/datasources.yml` | Grafana | Precarga automáticamente los 3 datasources al iniciar Grafana: Prometheus (métricas), Loki (logs) y Jaeger (trazas), con correlación configurada entre ellos. |
| `grafana/provisioning/dashboards/service-overview.json` | Grafana Dashboard | Dashboard de Golden Signals: estado UP/DOWN de los 3 servicios, Request Rate, Error Rate %, Latencia p95, Top Errores, Heatmap de duración y Conexiones activas. Incluye variable de filtrado por servicio. |
| `grafana/provisioning/dashboards/business-metrics.json` | Grafana Dashboard | Dashboard de métricas de negocio: throughput en req/min, duración de queries por tipo, registros retornados, distribución de éxitos vs fallos de auth. |
| `grafana/provisioning/dashboards/security.json` | Grafana Dashboard | Dashboard de seguridad: intentos de auth fallidos, tasa de fallos en tiempo real, distribución de errores por tipo, evolución vs umbral del 20%, y panel de logs de errores de auth desde Loki. |
| `traffic-generator.sh` | Bash | Genera tráfico continuo hacia el API Gateway para poblar métricas y trazas en Grafana/Jaeger. Soporta configuración de intervalo e iteraciones vía variables de entorno. Incluye ráfagas periódicas y resumen de requests exitosos vs errores. |
| `security-pipeline.sh` | Bash | Ejecuta 4 herramientas de seguridad en orden: TruffleHog (detección de secretos), Semgrep (SAST), pip-audit (CVEs en dependencias) y Trivy (vulnerabilidades en imagen Docker). Genera `security-report.txt` como artefacto de evidencia. |

---

## SECCIÓN B: Diferencias respecto a la guía del ejercicio (ejercicios-dia3.html)

Esta sección documenta, con precisión, qué tenía el código del HTML y qué se cambió en cada archivo generado, y por qué.

---

### `api-gateway.py`

**1. Tracing: la guía no configura ningún exportador**

El HTML solo importa `trace` y obtiene un tracer, sin inicializar ningún provider ni exportador. Eso significa que los spans se crean pero nunca llegan a Jaeger.

```python
# HTML — tracer sin provider ni exportador:
from opentelemetry import trace
tracer = trace.get_tracer(__name__)
```

```python
# Implementación — provider completo con exportador OTLP hacia Jaeger:
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource

resource = Resource.create({"service.name": "api-gateway"})
provider = TracerProvider(resource=resource)
otlp_exporter = OTLPSpanExporter(endpoint=f"http://{jaeger_host}:4318/v1/traces")
provider.add_span_processor(BatchSpanProcessor(otlp_exporter))
trace.set_tracer_provider(provider)
```

Se usa OTLP/HTTP (puerto 4318) porque el exportador `jaeger-thrift` fue deprecado en OpenTelemetry SDK 1.20+ y genera errores de importación en versiones actuales.

**2. Logging: la guía usa texto plano**

```python
# HTML — texto plano, Loki no puede filtrar por campos:
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
```

```python
# Implementación — JSON estructurado, Loki puede filtrar por level, service, request_id:
class JsonFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps({
            "timestamp": ..., "level": ..., "service": ...,
            "message": ..., "request_id": ...
        })
```

Esto es necesario para cumplir el requerimiento **"Structured logging (JSON)"** del ejercicio.

**3. Request ID: la guía no lo tiene**

El HTML no incluye ningún mecanismo de request ID. Se agregó un middleware `before_request` que genera un UUID por cada request y lo propaga a todos los logs, cumpliendo el requerimiento **"Request ID en cada log"**.

**4. URLs hardcodeadas a `localhost`**

```python
# HTML — falla dentro de Docker (localhost dentro de un contenedor no apunta a otro contenedor):
auth_resp = requests.get('http://localhost:5001/validate', timeout=1)
data_resp = requests.get('http://localhost:5002/data', timeout=1)
```

```python
# Implementación — usa nombre de servicio Docker, configurable por variable de entorno:
AUTH_SERVICE_URL = os.getenv("AUTH_SERVICE_URL", "http://auth-service:5001")
DATA_SERVICE_URL = os.getenv("DATA_SERVICE_URL", "http://data-service:5002")
```

**5. Métricas faltantes: `Gauge` de active connections y `Counter` de errores por tipo**

El HTML solo define `requests_total` y `request_duration`. El requerimiento del ejercicio pide explícitamente **"Active connections"** y **"Errors por tipo"**, que se agregaron como `gateway_active_connections` (Gauge) y `gateway_errors_total` (Counter con label `error_type`).

**6. Manejo de excepciones: la guía tiene un solo `except Exception`**

Se separó `requests.exceptions.Timeout` como caso específico para que la métrica de errores refleje correctamente si el fallo fue un timeout (504) o un error interno (500).

**7. `app.run(port=5000)` → `app.run(host="0.0.0.0", port=5000)`**

Sin `host="0.0.0.0"` el servidor Flask solo escucha en `127.0.0.1` dentro del contenedor y no es accesible desde fuera. Con Docker es obligatorio.

---

### `auth-service.py`

**1. Tracing: mismo caso que api-gateway** — la guía solo importa `trace` sin provider ni exportador. Se aplicó la misma solución OTLP.

**2. Logging: texto plano → JSON estructurado** — la guía usa `logging.basicConfig(level=logging.INFO)` sin formato definido.

**3. Request ID y middleware `before_request`** — no presentes en la guía, agregados por el mismo motivo.

**4. Métricas faltantes**

La guía solo define `requests_total`. Se agregaron:
- `auth_validation_duration_seconds` (Histogram) — mide cuánto tarda la validación
- `auth_failed_attempts_total` (Counter con label `reason`) — requerido por el dashboard de Seguridad
- `auth_active_connections` (Gauge) — requerido por "Active connections"

**5. Spans internos adicionales**

La guía tiene un único span `auth-validate`. Se agregaron dos spans hijo (`token-store-lookup`, `token-signature-verify`) para cumplir el requerimiento de **"al menos 3 niveles de spans"** end-to-end.

**6. `app.run(port=5001)` → `app.run(host="0.0.0.0", port=5001)`** — mismo motivo que api-gateway.

---

### `data-service.py`

**1. Tracing: mismo caso** — la guía importa `trace` sin provider ni exportador.

**2. Logging: texto plano → JSON estructurado.**

**3. Request ID y middleware** — no presentes en la guía.

**4. Métricas faltantes**

La guía solo define `requests_total` y `query_duration`. Se agregaron:
- `data_errors_total` (Counter) — requerido por "Errors por tipo"
- `data_records_returned` (Histogram) — métrica de negocio para el dashboard Business Metrics
- `data_active_connections` (Gauge) — requerido por "Active connections"
- Label `query_type` en `data_query_duration_seconds` — permite ver en Grafana si las queries lentas son SELECT, JOIN o AGGREGATE

**5. Simulación de BD más elaborada**

La guía retorna siempre `['item1', 'item2', 'item3']` con un `time.sleep` fijo. Se reemplazó por una función `simulate_db_query()` con latencia variable por tipo de query, para que los histogramas y el heatmap en Grafana muestren distribuciones realistas.

**6. Tres niveles de spans**

La guía tiene dos niveles (`data-service-query` → `database-query`). Se agregó un tercer nivel dentro de `simulate_db_query` (`db-select`, `db-join`, `db-aggregate`) para cumplir el requerimiento de **"al menos 3 niveles de spans"**.

**7. `app.run(port=5002)` → `app.run(host="0.0.0.0", port=5002)`** — mismo motivo.

---

### `security-pipeline.sh`

El HTML proporciona este script:

```bash
#!/bin/bash
echo "=== Security Pipeline ==="
echo "[1/4] Scanning for secrets..."
trufflehog filesystem . --json
echo "[2/4] Running SAST..."
semgrep --config=auto
echo "[3/4] Scanning dependencies..."
pip-audit
echo "[4/4] Scanning Docker images..."
trivy image myapp:latest --severity HIGH,CRITICAL
echo "=== Security scan complete ==="
```

Los cambios aplicados y su motivo:

**1. Verificación de herramientas antes de ejecutar**

El script del HTML falla con error si alguna herramienta no está instalada, abortando el pipeline completo. Se agregó `command -v` antes de cada herramienta para detectar si está disponible, omitirla con mensaje explicativo si no lo está, y continuar con las demás.

**2. Imagen configurable por variable de entorno**

El HTML hardcodea `myapp:latest`. Se reemplazó por `${DOCKER_IMAGE:-api-gateway:latest}` para que sea configurable sin editar el script.

**3. Parseo del output JSON**

TruffleHog, Semgrep y pip-audit producen JSON estructurado cuando se les pasa `--json` o `--format=json`. El script del HTML deja que ese JSON crudo aparezca en terminal, que es difícil de leer. Se agregó un fragmento Python inline que parsea ese JSON y muestra solo los campos relevantes (nombre del hallazgo, archivo, severidad, CVE ID).

**4. Generación de `security-report.txt`**

El HTML no genera ningún artefacto persistente. Se agregó escritura a `security-report.txt` en cada paso, útil para adjuntar como evidencia en el entregable del ejercicio ("Reporte de vulnerabilidades encontradas").

**5. Contador de issues y resumen final**

El HTML no tiene resumen. Se agregó un contador `total_issues` que acumula hallazgos de todos los pasos y muestra al final si el pipeline pasó limpio o cuántos problemas se encontraron.

---

### `prometheus.yml`

**Targets: `host.docker.internal` → nombre de servicio Docker**

La guía indica usar `host.docker.internal` como dirección de los 3 servicios:

```yaml
# HTML — asume que los servicios Python corren en la máquina host, no en Docker:
- job_name: 'api-gateway'
  static_configs:
    - targets: ['host.docker.internal:5000']

- job_name: 'auth-service'
  static_configs:
    - targets: ['host.docker.internal:5001']

- job_name: 'data-service'
  static_configs:
    - targets: ['host.docker.internal:5002']
```

```yaml
# Implementación — todos los servicios están en Docker, se comunican por nombre de servicio:
- job_name: 'api-gateway'
  static_configs:
    - targets: ['api-gateway:5000']

- job_name: 'auth-service'
  static_configs:
    - targets: ['auth-service:5001']

- job_name: 'data-service'
  static_configs:
    - targets: ['data-service:5002']
```

`host.docker.internal` es un hostname especial de Docker Desktop (macOS/Windows) que apunta desde dentro de un contenedor hacia la máquina host. La guía lo usa porque asume que los servicios Python se ejecutan directamente en la máquina local y solo Prometheus corre en Docker.

En este proyecto los 3 microservicios tienen su propio `Dockerfile` y están definidos en `docker-compose-full.yml`, por lo que todos corren dentro de la red Docker `monitoring`. En ese escenario, los contenedores se descubren entre sí por su nombre de servicio (`api-gateway`, `auth-service`, `data-service`), y `host.docker.internal` no resuelve correctamente a ninguno de ellos.

---

## SECCIÓN C: Arquitectura

```
                     ┌─────────────┐
  Usuario/curl ──▶   │ API Gateway │ :5000
                     └──────┬──────┘
                            │ llama a ▼
              ┌─────────────┴──────────────┐
              │                            │
        ┌─────▼──────┐             ┌───────▼──────┐
        │ Auth Service│ :5001       │ Data Service │ :5002
        └─────────────┘             └──────────────┘
```

### Stack de Observabilidad

| Capa      | Herramienta         | Puerto  |
|-----------|---------------------|---------|
| Métricas  | Prometheus          | 9090    |
| Métricas  | Node Exporter       | 9100    |
| Alertas   | AlertManager        | 9093    |
| Logs      | Loki                | 3100    |
| Logs      | Promtail            | —       |
| Trazas    | Jaeger              | 16686   |
| Dashboard | Grafana             | 3000    |

---

## SECCIÓN D: Cómo ejecutar

### Requisitos
- Docker Desktop (o Docker Engine + Docker Compose v2)
- Iniciar Docker Desktop

### 1. Levantar el stack completo

```bash
docker compose -f docker-compose-full.yml up --build -d
```

### 2. Verificar que todos los servicios están UP

```bash
docker compose -f docker-compose-full.yml ps
```

Todos los servicios deben estar en estado `running`.

### 3. Generar tráfico de prueba

```bash
chmod +x traffic-generator.sh
./traffic-generator.sh
```

O con opciones:

```bash
INTERVAL=0.2 ITERATIONS=500 ./traffic-generator.sh
```

### 4. Abrir interfaces web

| Servicio      | URL                        | Credenciales  |
|---------------|----------------------------|---------------|
| API Gateway   | http://localhost:5000       | —             |
| Auth Service  | http://localhost:5001/health | —            |
| Data Service  | http://localhost:5002/health | —            |
| Prometheus    | http://localhost:9090       | —             |
| AlertManager  | http://localhost:9093       | —             |
| Jaeger UI     | http://localhost:16686      | —             |
| Grafana       | http://localhost:3000       | admin / admin |

---

## SECCIÓN E: Dashboards de Grafana (paso a paso)

Los 3 dashboards se cargan automáticamente vía provisioning. Si necesitas crearlos manualmente:

### Dashboard 1: Service Overview (Golden Signals)

1. Ir a **Dashboards → New → Import**
2. Subir el archivo `grafana/provisioning/dashboards/service-overview.json`
3. El dashboard incluye:
   - Panel de estado UP/DOWN para los 3 servicios
   - Time Series de Request Rate
   - Stat de Error Rate %
   - Gauge de Latencia p95
   - Bar Chart de Top Errores
   - Heatmap de Duración
   - Time Series de Conexiones Activas
   - Time Series de Fallos Auth

#### Queries principales del dashboard:

**Request Rate por servicio:**
```promql
sum(rate(gateway_requests_total[5m]))
sum(rate(auth_requests_total[5m]))
sum(rate(data_requests_total[5m]))
```

**Error Rate % (gateway):**
```promql
sum(rate(gateway_requests_total{status=~"5.."}[5m])) 
/ sum(rate(gateway_requests_total[5m])) * 100
```

**Latencia p95:**
```promql
histogram_quantile(0.95, rate(gateway_request_duration_seconds_bucket[5m]))
```

**Estado UP/DOWN:**
```promql
up{job="api-gateway"}
up{job="auth-service"}
up{job="data-service"}
```

**Heatmap (format=heatmap):**
```promql
sum(rate(gateway_request_duration_seconds_bucket[5m])) by (le)
```

#### Variable de filtrado por servicio:
- Nombre: `service`
- Tipo: Query
- Query: `label_values(up{job=~"api-gateway|auth-service|data-service"}, job)`
- Multi-value: activado
- Include All: activado

### Dashboard 2: Business Metrics

Queries clave:

**Throughput en req/min:**
```promql
sum(rate(gateway_requests_total[5m])) * 60
```

**Duración de queries por tipo:**
```promql
histogram_quantile(0.95, rate(data_query_duration_seconds_bucket{query_type="join"}[5m]))
```

**Registros retornados p50:**
```promql
histogram_quantile(0.5, rate(data_records_returned_bucket[5m]))
```

### Dashboard 3: Security

**Tasa de fallos de auth:**
```promql
sum(rate(auth_requests_total{status="401"}[5m])) 
/ sum(rate(auth_requests_total[5m])) * 100
```

**Intentos fallidos por razón:**
```promql
rate(auth_failed_attempts_total{reason="invalid_token"}[5m])
rate(auth_failed_attempts_total{reason="expired"}[5m])
```

**Panel de Logs (usa datasource Loki):**
```logql
{service="auth-service"} |= "fallida"
```

---

## SECCIÓN F: Configurar Alertas en AlertManager

### Opción A: Slack (recomendado para labs)

1. Ve a https://api.slack.com/apps → Create App → Incoming Webhooks
2. Crea un webhook para un canal (ej: `#alertas`)
3. Copia la URL del webhook
4. Edita `alertmanager.yml` y descomenta la sección `slack_configs`:

```yaml
- name: 'critical-receiver'
  slack_configs:
    - api_url: 'https://hooks.slack.com/services/TU/WEBHOOK/URL'
      channel: '#alertas'
      send_resolved: true
      title: '{{ .GroupLabels.alertname }}'
```

5. Recargar la config:
```bash
curl -X POST http://localhost:9093/-/reload
```

### Opción B: Email (Gmail)

1. En tu cuenta Gmail, crea una **App Password** (no uses la contraseña normal)
2. Edita `alertmanager.yml`:

```yaml
global:
  smtp_smarthost: 'smtp.gmail.com:587'
  smtp_from: 'tu-email@gmail.com'
  smtp_auth_username: 'tu-email@gmail.com'
  smtp_auth_password: 'APP_PASSWORD_AQUI'
  smtp_require_tls: true

receivers:
  - name: 'critical-receiver'
    email_configs:
      - to: 'destino@dominio.com'
        headers:
          Subject: '[CRÍTICO] {{ .GroupLabels.alertname }}'
        send_resolved: true
```

3. Recargar la config:
```bash
curl -X POST http://localhost:9093/-/reload
```

### Verificar alertas en Prometheus

- Ir a http://localhost:9090/alerts — verás las alertas definidas y su estado.
- En caso se haya configurado el EMAIL, deberá enviarse correos con las alertas, desde y para las cuentas configuradas en alertmanager.yml

---

## SECCIÓN G: Ver Trazas en Jaeger

1. Generar tráfico: `./traffic-generator.sh`
2. Ir a http://localhost:16686
3. En **Service**, seleccionar `api-gateway`
4. Hacer clic en **Find Traces**
5. Explorar un trace para ver los 3 niveles de spans:
   - `api-gateway.get_data` (nivel 1)
   - `call-auth-service` / `call-data-service` (nivel 2)
   - `token-store-lookup` / `db-select` (nivel 3 — dentro de los servicios)

---

## SECCIÓN H: Ver Logs en Grafana (Loki)

1. Ir a Grafana → **Explore**
2. Seleccionar datasource **Loki**
3. Query de ejemplo — todos los logs de error:

```logql
{service="api-gateway"} |= "error"
```

Todos los logs de los 3 servicios:
```logql
{container=~"api-gateway|auth-service|data-service"}
```

Logs con nivel WARNING o ERROR:
```logql
{service=~".+"} | json | level=~"WARNING|ERROR"
```

---

## SECCIÓN I: Pipeline de Seguridad

```bash
chmod +x security-pipeline.sh
./security-pipeline.sh
```

Para cambiar la imagen objetivo:
```bash
DOCKER_IMAGE=auth-service:latest ./security-pipeline.sh
```

### Instalar herramientas del pipeline (macOS)

```bash
# TruffleHog
brew install trufflehog

# Semgrep
pip install semgrep

# pip-audit
pip install pip-audit

# Trivy
brew install trivy
```

### Instalar herramientas del pipeline (Linux/Ubuntu)

```bash
# TruffleHog
curl -sSfL https://raw.githubusercontent.com/trufflesecurity/trufflehog/main/scripts/install.sh | sh -s -- -b /usr/local/bin

# Semgrep
pip install semgrep

# pip-audit
pip install pip-audit

# Trivy
sudo apt-get install -y wget
wget https://github.com/aquasecurity/trivy/releases/latest/download/trivy_Linux-64bit.deb
sudo dpkg -i trivy_Linux-64bit.deb
```

---

## SECCIÓN J: Parar el stack

```bash
docker compose -f docker-compose-full.yml down

# Para borrar también los volúmenes (datos de Prometheus, Grafana, etc.):
docker compose -f docker-compose-full.yml down -v
```

---

## SECCIÓN K: Preguntas de Reflexión

### ¿Cómo detectarías un problema de performance?

Podemos aplicar distintos criterios para el mismo propósito:

1. En Grafana → Dashboard "Service Overview": buscar spike en el panel **Latencia p95** o caída en **Request Rate**
2. En Jaeger: buscar trazas con duración elevada, identificar qué span es el más lento (ej: `db-join` tarda 800ms)
3. En Prometheus: query `histogram_quantile(0.99, rate(gateway_request_duration_seconds_bucket[5m]))` para ver el p99
4. En Loki: filtrar logs por `level=ERROR` en el intervalo del problema

### ¿Latencia vs Error Rate?

Depende del contexto. En servicios de pago, **error rate** es más crítico (cada error puede ser dinero perdido porque implica pérdida de continuidad del Negocio). En servicios de contenido, **latencia** importa más porque afecta directamente la experiencia de usuario y con time-outs altos, puede ocasionar un error.
En general: **error rate** para disponibilidad, **latencia** para calidad.

### ¿Cómo escalar a 10,000 req/s?

Podemos aplicar una serie de acciones:

- Horizontalmente: Escalamiento horizontal múltiples réplicas de cada servicio (AKS por ejemplo).
- Load balancer: Incluyendo un Load balancer delante del API Gateway
- Cache en Auth Service (Redis) para no validar cada token contra DB
- Prometheus con Thanos o Cortex para escalar el almacenamiento de métricas
- Loki con S3 backend en lugar de almacenamiento local

### ¿Vulnerabilidades identificadas?

1. `alertmanager.yml` tiene URLs de webhook hardcodeadas. Se recomienda usar variables de entorno. También se puede incluir este archivo en el .gitignore para que no se envíe en el repositorio de github.
2. Las contraseñas de Grafana son `admin/admin` (cambiar en producción). La aplicación nos piden cambiar contraseña en el primer login.
3. `GF_AUTH_ANONYMOUS_ENABLED=true` en docker-compose-full.yml original (ya corregido)
4. Los servicios corren como root dentro del contenedor (añadir `USER nonroot` en Dockerfile)
5. Las dependencias de OpenTelemetry pueden tener CVEs en versiones específicas (ejecutar `pip-audit`). Esto se vio evidenciado en las pruebas y se realizó un plan de Remediación, actualizando el archivo `requirements.txt` actualizando las versiones de flask y requests.

### ¿Cómo implementar Circuit Breaker?

Usando la librería `pybreaker` en Python. Se implementan en el archivo `api-gateway.py` únicamente, porque es el único servicio que hace llamadas a otros servicios (Auth y Data).
En el API Gateway, envolver las llamadas a Auth y Data Service con su propio breaker.

```python
import pybreaker

# Un breaker por cada servicio downstream
auth_breaker = pybreaker.CircuitBreaker(fail_max=5, reset_timeout=30)
data_breaker = pybreaker.CircuitBreaker(fail_max=5, reset_timeout=30)

@auth_breaker
def call_auth_service():
    return requests.get(f"{AUTH_SERVICE_URL}/validate", timeout=2)

@data_breaker
def call_data_service():
    return requests.get(f"{DATA_SERVICE_URL}/data", timeout=2)

```

Y en el endpoint `/api/data` reemplazas las llamadas directas por las funciones protegidas:

```python
@app.route("/api/data")
def get_data():
    try:
        auth_resp = call_auth_service()   # antes: requests.get directamente
        ...
        data_resp = call_data_service()   # antes: requests.get directamente
        ...
    except pybreaker.CircuitBreakerError:
        # El breaker está abierto — el servicio downstream falló demasiadas veces
        gateway_errors_total.labels(endpoint="/api/data", error_type="circuit_open").inc()
        logger.error("Circuit breaker abierto", extra={"request_id": g.request_id})
        return jsonify({"error": "Service temporarily unavailable"}), 503
    return requests.get(f"{DATA_SERVICE_URL}/data", timeout=2)

```

También necesitas agregar pybreaker al requirements.txt:

```txt
pybreaker==1.2.0
```
