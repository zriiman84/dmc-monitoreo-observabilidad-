"""
data-service.py — Data Service (Puerto 5002)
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

resource = Resource.create({"service.name": "data-service"})
provider = TracerProvider(resource=resource)
jaeger_host = os.getenv("JAEGER_HOST", "jaeger")
otlp_exporter = OTLPSpanExporter(endpoint=f"http://{jaeger_host}:4318/v1/traces")
provider.add_span_processor(BatchSpanProcessor(otlp_exporter))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer("data-service")

# ─────────────────────────────────────────────────────────────
# Logging JSON
# ─────────────────────────────────────────────────────────────

class JsonFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps({
            "timestamp":   self.formatTime(record),
            "level":       record.levelname,
            "service":     "data-service",
            "message":     record.getMessage(),
            "request_id":  getattr(record, "request_id", "N/A"),
        })

handler = logging.StreamHandler()
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[handler])
logger = logging.getLogger("data-service")

# ─────────────────────────────────────────────────────────────
# Flask App
# ─────────────────────────────────────────────────────────────

app = Flask(__name__)
FlaskInstrumentor().instrument_app(app)

# ─────────────────────────────────────────────────────────────
# Métricas Prometheus
# ─────────────────────────────────────────────────────────────

data_requests_total = Counter(
    "data_requests_total",
    "Total de requests al Data Service",
    ["endpoint", "status"],
)

data_query_duration_seconds = Histogram(
    "data_query_duration_seconds",
    "Duración de queries simuladas",
    ["query_type"],
    buckets=[0.01, 0.05, 0.1, 0.2, 0.5, 1.0, 2.0],
)

data_errors_total = Counter(
    "data_errors_total",
    "Total de errores en el Data Service",
    ["error_type"],
)

data_records_returned = Histogram(
    "data_records_returned",
    "Número de registros retornados por query",
    buckets=[1, 5, 10, 25, 50, 100, 250, 500],
)

data_active_connections = Gauge(
    "data_active_connections",
    "Conexiones activas en el Data Service",
)

# ─────────────────────────────────────────────────────────────
# Simulación de "base de datos"
# ─────────────────────────────────────────────────────────────

SAMPLE_ITEMS = [
    {"id": i, "name": f"item_{i}", "value": random.randint(1, 1000)}
    for i in range(1, 201)
]


def simulate_db_query(query_type: str) -> list:
    """Simula latencia variable según el tipo de query."""
    latency_map = {
        "select":    (0.01, 0.10),
        "join":      (0.10, 0.50),
        "aggregate": (0.05, 0.20),
    }
    lo, hi = latency_map.get(query_type, (0.05, 0.15))
    duration = random.uniform(lo, hi)

    # Span nivel 3: la query real contra la BD
    with tracer.start_as_current_span(f"db-{query_type}"):
        time.sleep(duration)

    data_query_duration_seconds.labels(query_type=query_type).observe(duration)
    count = random.randint(3, 20)
    return random.sample(SAMPLE_ITEMS, min(count, len(SAMPLE_ITEMS)))

# ─────────────────────────────────────────────────────────────
# Middleware
# ─────────────────────────────────────────────────────────────

@app.before_request
def before_request():
    g.request_id = str(uuid.uuid4())[:8]
    g.start_time = time.time()
    data_active_connections.inc()

@app.after_request
def after_request(response):
    data_active_connections.dec()
    return response

# ─────────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────────

@app.route("/data")
def get_data():
    extra = {"request_id": g.request_id}

    # Span nivel 1: handler principal
    with tracer.start_as_current_span("data-service.get_data"):
        try:
            # Span nivel 2: lógica de negocio
            with tracer.start_as_current_span("business-logic"):
                query_type = random.choice(["select", "join", "aggregate"])
                records = simulate_db_query(query_type)  # Span nivel 3 adentro

            # Span nivel 2: serialización
            with tracer.start_as_current_span("serialize-response"):
                time.sleep(random.uniform(0.001, 0.005))

            count = len(records)
            data_records_returned.observe(count)
            data_requests_total.labels(endpoint="/data", status="200").inc()
            logger.info(f"GET /data OK — {count} registros ({query_type})", extra=extra)
            return {"data": records, "count": count, "query": query_type}, 200

        except Exception as exc:
            data_errors_total.labels(error_type="internal").inc()
            data_requests_total.labels(endpoint="/data", status="500").inc()
            logger.error(f"Error en /data: {exc}", extra=extra)
            return {"error": str(exc)}, 500


@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "data-service"}), 200


@app.route("/metrics")
def metrics():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


if __name__ == "__main__":
    logger.info("Data Service arrancando en puerto 5002")
    app.run(host="0.0.0.0", port=5002, debug=False)
