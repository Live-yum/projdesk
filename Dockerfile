FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PROMAGA_HOST=0.0.0.0 PROMAGA_DATA=/data
WORKDIR /app
COPY promaga /app/promaga
RUN mkdir -p /data && chown 10001:10001 /data && chmod 0700 /data
USER 10001:10001
EXPOSE 8765
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s CMD ["python3", "-c", "from urllib.request import urlopen; assert urlopen('http://127.0.0.1:8765/healthz', timeout=2).status == 200"]
CMD ["python3", "-m", "promaga"]
