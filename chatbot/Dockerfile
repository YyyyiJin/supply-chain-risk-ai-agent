FROM python:3.13-slim

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY pipeline ./pipeline
COPY data/scri.db ./data/scri.db
COPY data/docs ./data/docs

ENV PYTHONUNBUFFERED=1 PORT=8000
EXPOSE 8000
# Read-only app: run as an unprivileged user.
RUN useradd --create-home scri && chown -R scri /srv
USER scri
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
