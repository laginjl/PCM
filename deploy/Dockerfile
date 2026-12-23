FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY deploy/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic_pg.ini .
COPY precisiongate precisiongate
RUN useradd --system --no-create-home precisiongate
USER precisiongate
EXPOSE 8000
CMD ["uvicorn", "--factory", "precisiongate.web.app:create_app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
