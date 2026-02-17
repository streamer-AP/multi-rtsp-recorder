FROM python:3.11-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ src/
COPY main.py .

RUN mkdir -p /data/recordings /data/status /data/logs /tmp/rtsp-recorder

VOLUME ["/data", "/app/config.yaml"]

ENTRYPOINT ["python3", "main.py"]
