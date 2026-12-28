# Hardened non-root production image (Step 3)
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OMNISPACE_LICENSE_PUBLIC_KEY_PATH=/app/deploy/keys/omnispace_license_pub.pem

WORKDIR /app

RUN groupadd --gid 10001 omnispace \
    && useradd --uid 10001 --gid 10001 --home-dir /app --shell /usr/sbin/nologin omnispace

COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

COPY --chown=omnispace:omnispace backend ./backend
COPY --chown=omnispace:omnispace frontend ./frontend
COPY --chown=omnispace:omnispace db ./db
COPY --chown=omnispace:omnispace deploy/keys ./deploy/keys
COPY --chown=omnispace:omnispace scripts ./scripts
COPY --chown=omnispace:omnispace alembic.ini ./alembic.ini

RUN mkdir -p /app/data && chown 10001:10001 /app/data

USER 10001:10001

EXPOSE 8000

# Every worker keeps a copy of the data in memory, so one is the default: raise WEB_CONCURRENCY to what the machine holds.
CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_CONCURRENCY:-1}"]
