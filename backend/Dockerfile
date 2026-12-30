FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY . .
RUN mkdir -p /app/data/evidence

EXPOSE 8000

CMD ["sh", "-c", "python -m alembic upgrade head && python -m app.db.seed && exec python -m uvicorn app.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8000}"]
