FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py ./

# Token, config, and thumbnail cache persist here (mount a volume at /data).
ENV FRAME_DATA_DIR=/data \
    GALLERY_BIND=0.0.0.0 \
    PORT=5000

EXPOSE 5000
VOLUME ["/data"]

CMD ["python", "gallery.py"]
