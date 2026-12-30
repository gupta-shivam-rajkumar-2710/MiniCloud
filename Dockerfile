# Public portfolio demo: static files only. The local Docker worker is not included.
FROM nginx:alpine
COPY public_demo/index.html public_demo/app.js public_demo/engine.js public_demo/preview.html /usr/share/nginx/html/
COPY minicloud/static/style.css /usr/share/nginx/html/style.css
EXPOSE 80
