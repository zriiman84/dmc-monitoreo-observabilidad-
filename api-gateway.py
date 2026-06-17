"""
api-gateway.py — API Gateway (Puerto 5000)
"""

import os
import uuid
import time
import random
import logging
import json

import requests
from flask import Flask, jsonify, request, g

from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST

# OpenTelemetry — trazas distribuidas
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
# OTLP/HTTP exportador — reemplaza el deprecado jaeger-thrift
# Jaeger acepta OTLP en el puerto 4318 (HTTP) desde v1.35
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.sdk.resources import Resource

# ─────────────────────────────────────────────────────────────
# Configuración de Tracing (OpenTelemetry → Jaeger via OTLP)
# ─────────────────────────────────────────────────────────────

resource = Resource.create({"service.name": "api-gateway"})
provider = TracerProvider(resource=resource)

# OTLP endpoint: Jaeger expone el collector OTLP/HTTP en puerto 4318
jaeger_host = os.getenv("JAEGER_HOST", "jaeger")
otlp_exporter = OTLPSpanExporter(
    endpoint=f"http://{jaeger_host}:4318/v1/traces",
)
provider.add_span_processor(BatchSpanProcessor(otlp_exporter))
trace.set_tracer_provider(provider)

tracer = trace.get_tracer("api-gateway")

# ─────────────────────────────────────────────────────────────
# Logging estructurado (JSON) — requerido por Loki
# ─────────────────────────────────────────────────────────────

class JsonFormatter(logging.Formatter):
    def format(self, record):
        log_data = {
            "timestamp":  self.formatTime(record),
            "level":      record.levelname,
            "service":    "api-gateway",
            "logger":     record.name,
            "message":    record.getMessage(),
            "request_id": getattr(record, "request_id", "N/A"),
        }
        if record.exc_info:
            log_data["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_data)

handler = logging.StreamHandler()
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[handler])
logger = logging.getLogger("api-gateway")

# ─────────────────────────────────────────────────────────────
# Flask App
# ─────────────────────────────────────────────────────────────

app = Flask(__name__)
FlaskInstrumentor().instrument_app(app)
RequestsInstrumentor().instrument()

# ─────────────────────────────────────────────────────────────
# Métricas Prometheus
# ─────────────────────────────────────────────────────────────

# Total requests recibidos, etiquetados por endpoint y status HTTP
gateway_requests_total = Counter(
    "gateway_requests_total",
    "Total de requests recibidos por el API Gateway",
    ["endpoint", "status"],
)

# Histograma de duración — permite calcular p50, p95, p99
gateway_request_duration_seconds = Histogram(
    "gateway_request_duration_seconds",
    "Duración de requests en el API Gateway",
    ["endpoint"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0],
)

# Errores clasificados por tipo
gateway_errors_total = Counter(
    "gateway_errors_total",
    "Total de errores en el API Gateway",
    ["endpoint", "error_type"],
)

# Conexiones activas (gauge sube/baja por request)
gateway_active_connections = Gauge(
    "gateway_active_connections",
    "Conexiones activas en el API Gateway",
)

# ─────────────────────────────────────────────────────────────
# Middleware — request_id único por cada request
# ─────────────────────────────────────────────────────────────

@app.before_request
def before_request():
    g.request_id = str(uuid.uuid4())[:8]
    g.start_time = time.time()
    gateway_active_connections.inc()

@app.after_request
def after_request(response):
    gateway_active_connections.dec()
    return response

# ─────────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────────

AUTH_SERVICE_URL = os.getenv("AUTH_SERVICE_URL", "http://auth-service:5001")
DATA_SERVICE_URL = os.getenv("DATA_SERVICE_URL", "http://data-service:5002")


@app.route("/api/data")
def get_data():
    extra = {"request_id": g.request_id}

    with tracer.start_as_current_span("api-gateway.get_data"):
        try:
            # Span hijo: llamada a Auth Service
            with tracer.start_as_current_span("call-auth-service"):
                auth_resp = requests.get(f"{AUTH_SERVICE_URL}/validate", timeout=2)

            if auth_resp.status_code != 200:
                gateway_requests_total.labels(endpoint="/api/data", status="401").inc()
                gateway_errors_total.labels(endpoint="/api/data", error_type="auth_failed").inc()
                logger.warning("Auth failed", extra=extra)
                return jsonify({"error": "Unauthorized"}), 401

            # Span hijo: llamada a Data Service
            with tracer.start_as_current_span("call-data-service"):
                data_resp = requests.get(f"{DATA_SERVICE_URL}/data", timeout=2)

            duration = time.time() - g.start_time
            gateway_request_duration_seconds.labels(endpoint="/api/data").observe(duration)
            gateway_requests_total.labels(endpoint="/api/data", status="200").inc()
            logger.info(f"GET /api/data OK — {duration:.3f}s", extra=extra)
            return data_resp.json(), 200

        except requests.exceptions.Timeout:
            gateway_errors_total.labels(endpoint="/api/data", error_type="timeout").inc()
            gateway_requests_total.labels(endpoint="/api/data", status="504").inc()
            logger.error("Timeout calling downstream service", extra=extra)
            return jsonify({"error": "Gateway Timeout"}), 504

        except Exception as exc:
            gateway_errors_total.labels(endpoint="/api/data", error_type="internal").inc()
            gateway_requests_total.labels(endpoint="/api/data", status="500").inc()
            logger.error(f"Unhandled error: {exc}", extra=extra)
            return jsonify({"error": str(exc)}), 500


@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "api-gateway"}), 200


@app.route("/metrics")
def metrics():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


if __name__ == "__main__":
    logger.info("API Gateway arrancando en puerto 5000")
    app.run(host="0.0.0.0", port=5000, debug=False)
