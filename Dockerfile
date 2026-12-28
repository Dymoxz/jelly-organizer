FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --no-cache-dir . && mkdir -p /data && chmod 0777 /data

# Stay running idle (~2 MB RAM) when deployed as a Dockge stack so you can run:
#   docker exec -it jelly-organizer jelly-org "organize new movies and shows"
CMD ["sleep", "infinity"]
