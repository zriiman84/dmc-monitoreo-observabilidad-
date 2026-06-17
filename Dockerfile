# ─────────────────────────────────────────────────────────────
# Dockerfile — Microservicios Python (api-gateway, auth-service, data-service)
#
# Uso: construir imágenes individuales con --build-arg SERVICE=<nombre>
#   docker build --build-arg SERVICE=api-gateway -t api-gateway:latest .
#   docker build --build-arg SERVICE=auth-service -t auth-service:latest .
#   docker build --build-arg SERVICE=data-service -t data-service:latest .
#
# El archivo de cada servicio se selecciona mediante el ARG SERVICE.
# ─────────────────────────────────────────────────────────────

# Imagen base slim — Python 3.11 oficial
FROM python:3.11-slim

# Argumento de construcción: nombre del servicio a instalar
# (api-gateway | auth-service | data-service)
ARG SERVICE=api-gateway

# Puerto que expone el contenedor (declarativo, se sobreescribe en compose)
ARG PORT=5000

# Variables de entorno para Python
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SERVICE=${SERVICE} \
    PORT=${PORT}

# Directorio de trabajo dentro del contenedor
WORKDIR /app

# Copiar requirements primero para aprovechar la caché de capas de Docker
# (si solo cambia el código fuente, no se reinstalan dependencias)
COPY requirements.txt .

# Instalar dependencias sin cache de pip para reducir tamaño de imagen
RUN pip install --no-cache-dir -r requirements.txt

# Copiar el archivo del servicio específico (api-gateway.py, auth-service.py, etc.)
COPY ${SERVICE}.py .

# Exponer el puerto del servicio
EXPOSE ${PORT}

# Comando de inicio — usa el nombre del servicio para saber qué archivo ejecutar
CMD ["sh", "-c", "python ${SERVICE}.py"]
