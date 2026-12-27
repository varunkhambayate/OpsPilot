FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 opspilot \
    && useradd --uid 10001 --gid opspilot --home-dir /app --no-create-home opspilot \
    && mkdir -p /app/data \
    && chown opspilot:opspilot /app/data
COPY opspilot ./opspilot
COPY web ./web
COPY demo_service.py .
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=2).close()"]
CMD ["uvicorn", "opspilot.app:app", "--host", "0.0.0.0", "--port", "8000"]
