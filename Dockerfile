FROM python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
WORKDIR /app
COPY requirements.txt constraints.txt ./
RUN apk upgrade --no-cache busybox busybox-binsh ssl_client krb5-libs libcrypto3 libssl3 sqlite-libs zlib && apk add --no-cache tzdata \
    && python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt -c constraints.txt \
    && python -m pip check \
    && python -m pip uninstall -y pip \
    && python -c 'import ensurepip, pathlib, shutil; shutil.rmtree(pathlib.Path(ensurepip.__file__).parent / "_bundled")' \
    && addgroup -g 10001 app && adduser -D -H -u 10001 -G app app \
    && mkdir /data && chown app:app /data
COPY LICENSE /app/LICENSE
COPY docs/DEPENDENCIES.md /app/DEPENDENCIES.md
COPY app app
COPY scripts scripts
COPY config config
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
