"""
auth-service.py — Auth Service (Puerto 5001)
"""

import os
import uuid
import time
import random
import logging
import json

from flask import Flask, jsonify, g

from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.sdk.resources import Resource

# ─────────────────────────────────────────────────────────────
# Tracing → Jaeger via OTLP
# ─────────────────────────────────────────────────────────────

resource = Resource.create({"service.name": "auth-service"})
provider = TracerProvider(resource=resource)
jaeger_host = os.getenv("JAEGER_HOST", "jaeger")
otlp_exporter = OTLPSpanExporter(endpoint=f"http://{jaeger_host}:4318/v1/traces")
provider.add_span_processor(BatchSpanProcessor(otlp_exporter))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer("auth-service")

# ─────────────────────────────────────────────────────────────
# Logging JSON
# ─────────────────────────────────────────────────────────────

class JsonFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps({
            "timestamp":  self.formatTime(record),
            "level":      record.levelname,
            "service":    "auth-service",
            "message":    record.getMessage(),
            "request_id": getattr(record, "request_id", "N/A"),
        })

handler = logging.StreamHandler()
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[handler])
logger = logging.getLogger("auth-service")

# ─────────────────────────────────────────────────────────────
# Flask App
# ─────────────────────────────────────────────────────────────

app = Flask(__name__)
FlaskInstrumentor().instrument_app(app)

# ─────────────────────────────────────────────────────────────
# Métricas Prometheus
# ─────────────────────────────────────────────────────────────

auth_requests_total = Counter(
    "auth_requests_total",
    "Total de requests al Auth Service",
    ["status"],
)

auth_validation_duration_seconds = Histogram(
    "auth_validation_duration_seconds",
    "Duración de la validación de tokens",
    buckets=[0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25],
)

# Intentos fallidos clasificados por razón (métrica de seguridad)
auth_failed_attempts_total = Counter(
    "auth_failed_attempts_total",
    "Total de intentos de autenticación fallidos",
    ["reason"],
)

auth_active_connections = Gauge(
    "auth_active_connections",
    "Conexiones activas en el Auth Service",
)

# ─────────────────────────────────────────────────────────────
# Middleware
# ─────────────────────────────────────────────────────────────

@app.before_request
def before_request():
    g.request_id = str(uuid.uuid4())[:8]
    g.start_time = time.time()
    auth_active_connections.inc()

@app.after_request
def after_request(response):
    auth_active_connections.dec()
    return response

# ─────────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────────

@app.route("/validate")
def validate():
    extra = {"request_id": g.request_id}

    with tracer.start_as_current_span("auth-service.validate"):

        # Span nivel 2: simula lookup en store de sesiones
        with tracer.start_as_current_span("token-store-lookup"):
            lookup_time = random.uniform(0.002, 0.05)
            time.sleep(lookup_time)
            auth_validation_duration_seconds.observe(lookup_time)

        # Span nivel 2: verificación de firma del token
        with tracer.start_as_current_span("token-signature-verify"):
            time.sleep(random.uniform(0.001, 0.01))

        # 90 % éxito
        if random.random() < 0.9:
            auth_requests_total.labels(status="200").inc()
            logger.info("Token válido — acceso concedido", extra=extra)
            return jsonify({"valid": True, "user_id": random.randint(1000, 9999)}), 200
        else:
            reason = random.choice(["invalid_token", "expired"])
            auth_failed_attempts_total.labels(reason=reason).inc()
            auth_requests_total.labels(status="401").inc()
            logger.warning(f"Autenticación fallida: {reason}", extra=extra)
            return jsonify({"valid": False, "reason": reason}), 401


@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "auth-service"}), 200


@app.route("/metrics")
def metrics():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


if __name__ == "__main__":
    logger.info("Auth Service arrancando en puerto 5001")
    app.run(host="0.0.0.0", port=5001, debug=False)
