FROM python:3.12-slim

LABEL org.opencontainers.image.title="immich-quick-rate" \
      org.opencontainers.image.description="Rate your Immich photos quickly, folder by folder" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/Coernel82/immich-quick-rate"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOST=0.0.0.0 \
    PORT=2290 \
    DATA_DIR=/data

# no third-party packages: the app only uses the Python standard library
WORKDIR /app
COPY server.py ./
COPY immich_quick_rate ./immich_quick_rate

# unprivileged user; /data is where ratings.csv, sessions.json (the signed-in users' API keys) and the session secret live
RUN useradd --system --uid 10001 --user-group --no-create-home immich-quick-rate \
    && mkdir /data && chown 10001:10001 /data
USER 10001:10001
VOLUME /data
EXPOSE 2290

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-m", "immich_quick_rate", "--healthcheck"]

CMD ["python", "-m", "immich_quick_rate"]
