FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Europe/Berlin \
    ABRECHNUNG_DB=/data/abrechnung.db

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py .
COPY abrechnung ./abrechnung
COPY docker-start.sh /usr/local/bin/docker-start.sh

# Die Anwendung läuft ohne Root-Rechte (siehe docker-start.sh)
RUN useradd --uid 1000 --create-home labor && mkdir -p /data /backup && chown labor /data /backup
ENTRYPOINT ["/usr/local/bin/docker-start.sh"]

EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/status').status==200 else 1)"
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
