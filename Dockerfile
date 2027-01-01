# Public demo and visitor-owned Railway gateway; no local Docker worker is included.
FROM python:3.12-slim
WORKDIR /app
COPY live_console/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY public_demo/index.html public_demo/app.js public_demo/engine.js public_demo/preview.html public_demo/ux.js public_demo/ux.css public_demo/nebula.js public_demo/nebula.css public_demo/releases.js public_demo/releases.css /site/
COPY minicloud/static/style.css /site/style.css
COPY live_console/static/ /site/live/
COPY live_console/__init__.py live_console/gateway.py live_console/server.py /app/live_console/
RUN useradd -m -u 10001 appuser
USER appuser
ENV PYTHONUNBUFFERED=1 PORT=8080
EXPOSE 8080
# 8080 or Railway's injected PORT also works. No access logs or platform credentials.
CMD ["python","-m","live_console.server"]
