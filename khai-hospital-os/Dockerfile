FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

RUN useradd -m -u 10001 khai
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=khai:khai . .
RUN mkdir -p /app/data && chown -R khai:khai /app/data

USER khai

ENV KHAI_HOST=0.0.0.0
ENV KHAI_PORT=8080
ENV KHAI_DATA_DIR=/app/data

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/readyz').read()"

CMD ["waitress-serve", "--host=0.0.0.0", "--port=8080", "--threads=8", "wsgi:app"]
