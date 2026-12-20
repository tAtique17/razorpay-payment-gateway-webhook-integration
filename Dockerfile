FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 RELAY_DATA_DIR=/data
WORKDIR /srv/relay
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -u 10001 -M relay && mkdir /data && chown relay /data
COPY app.py deploy.py index.html monitor.html ./
USER relay
CMD ["python", "deploy.py"]
