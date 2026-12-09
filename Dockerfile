FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY coordinator/ ./coordinator/
COPY shard/ ./shard/
COPY observability/ ./observability/

# Identity is embedded in the image, not supplied at container startup.
ARG BUILD_REVISION=unknown
RUN printf '%s\n' "$BUILD_REVISION" > /app/.build-revision

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "--no-access-log", "coordinator.main:app", "--host", "0.0.0.0", "--port", "8000"]