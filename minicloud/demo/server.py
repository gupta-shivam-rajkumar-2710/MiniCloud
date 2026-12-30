from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/health':
            payload = b'{"status":"ok"}'
            content_type = 'application/json'
        else:
            payload = b'<!doctype html><meta charset=utf-8><title>MiniCloud demo</title><body style="font:20px system-ui;background:#101923;color:#a7f3d0;padding:3rem"><h1>Deployed on MiniCloud</h1><p>Your container is running successfully.</p></body>'
            content_type = 'text/html; charset=utf-8'
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


ThreadingHTTPServer(('0.0.0.0', 8080), Handler).serve_forever()
