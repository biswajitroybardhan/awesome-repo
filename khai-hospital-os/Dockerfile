FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV KHAI_HOST=0.0.0.0
ENV KHAI_PORT=8080
ENV KHAI_DATA_DIR=/app/data

EXPOSE 8080
CMD ["python", "run.py"]
