# Prometheus Lab — Sistema de Monitoreo Completo

Proyecto final del Día 3: stack completo de observabilidad con métricas, logs, trazas y alertas para una arquitectura de 3 microservicios.

---

## Arquitectura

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

## Cómo ejecutar

### Requisitos
- Docker Desktop (o Docker Engine + Docker Compose v2)
- Mínimo 4 GB de RAM disponibles para Docker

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

## Dashboards de Grafana (paso a paso)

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

## Configurar Alertas en AlertManager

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
        send_resolved: true
```

### Verificar alertas en Prometheus

Ir a http://localhost:9090/alerts — verás las alertas definidas y su estado.

---

## Ver Trazas en Jaeger

1. Generar tráfico: `./traffic-generator.sh`
2. Ir a http://localhost:16686
3. En **Service**, seleccionar `api-gateway`
4. Hacer clic en **Find Traces**
5. Explorar un trace para ver los 3 niveles de spans:
   - `api-gateway.get_data` (nivel 1)
   - `call-auth-service` / `call-data-service` (nivel 2)
   - `token-store-lookup` / `db-select` (nivel 3 — dentro de los servicios)

---

## Ver Logs en Grafana (Loki)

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

## Pipeline de Seguridad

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

## Parar el stack

```bash
docker compose -f docker-compose-full.yml down

# Para borrar también los volúmenes (datos de Prometheus, Grafana, etc.):
docker compose -f docker-compose-full.yml down -v
```

---

## Preguntas de Reflexión

### ¿Cómo detectarías un problema de performance?

1. En Grafana → Dashboard "Service Overview": buscar spike en el panel **Latencia p95** o caída en **Request Rate**
2. En Jaeger: buscar trazas con duración elevada, identificar qué span es el más lento (ej: `db-join` tarda 800ms)
3. En Prometheus: query `histogram_quantile(0.99, rate(gateway_request_duration_seconds_bucket[5m]))` para ver el p99
4. En Loki: filtrar logs por `level=ERROR` en el intervalo del problema

### ¿Latencia vs Error Rate?

Depende del contexto. En servicios de pago, **error rate** es más crítico (cada error puede ser dinero perdido). En servicios de contenido, **latencia** importa más porque afecta directamente la experiencia de usuario. En general: **error rate** para disponibilidad, **latencia** para calidad.

### ¿Cómo escalar a 10,000 req/s?

- Horizontalmente: múltiples réplicas de cada servicio (Kubernetes + HPA)
- Load balancer (NGINX, Traefik) delante del API Gateway
- Cache en Auth Service (Redis) para no validar cada token contra DB
- Prometheus con Thanos o Cortex para escalar el almacenamiento de métricas
- Loki con S3 backend en lugar de almacenamiento local

### ¿Vulnerabilidades identificadas?

1. `alertmanager.yml` tiene URLs de webhook hardcodeadas (use variables de entorno)
2. Las contraseñas de Grafana son `admin/admin` (cambiar en producción)
3. `GF_AUTH_ANONYMOUS_ENABLED=true` en docker-compose-full.yml original (ya corregido)
4. Los servicios corren como root dentro del contenedor (añadir `USER nonroot` en Dockerfile)
5. Las dependencias de OpenTelemetry pueden tener CVEs en versiones específicas (ejecutar `pip-audit`)

### ¿Cómo implementar Circuit Breaker?

Usando la librería `pybreaker` en Python:

```python
import pybreaker

# Crear breaker: abre después de 5 fallos, espera 30s antes de reintentar
auth_breaker = pybreaker.CircuitBreaker(fail_max=5, reset_timeout=30)

@auth_breaker
def call_auth_service():
    return requests.get(f"{AUTH_SERVICE_URL}/validate", timeout=2)
```

En el API Gateway, envolver las llamadas a Auth y Data Service con su propio breaker.
