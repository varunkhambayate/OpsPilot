"""A separate, real HTTP workload for local incident/recovery demos."""
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            content = b'{"status":"ok","service":"demo-api"}'
            status = 200
        elif self.path == "/":
            content = b'OpsPilot demo service is running. GET /health for health status.'
            status = 200
        else:
            content, status = b"Not found", 404
        self.send_response(status)
        self.send_header("Content-Type", "application/json" if self.path == "/health" else "text/plain")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


if __name__ == "__main__":
    host = os.getenv("DEMO_HOST", "127.0.0.1")
    port = int(os.getenv("DEMO_PORT", "8001"))
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Demo service: http://{host}:{port}/health", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
