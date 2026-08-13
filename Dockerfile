FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py db.py embeds.py opendota_client.py utils.py ./
COPY cogs ./cogs

RUN mkdir -p /app/data \
    && useradd --create-home --uid 1000 botuser \
    && chown -R botuser:botuser /app

USER botuser

ENV PYTHONUNBUFFERED=1
ENV DATABASE_PATH=/app/data/bot.db

CMD ["python", "bot.py"]
