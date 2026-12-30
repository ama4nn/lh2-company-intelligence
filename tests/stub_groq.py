"""A pretend Groq that always answers 429, for testing the backup path without using quota."""
import http.server
import sys


class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"]))
        body = b'{"error":{"message":"simulated rate limit"}}'
        self.send_response(429)
        self.send_header("retry-after", sys.argv[1])
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


http.server.HTTPServer(("127.0.0.1", 9999), Handler).serve_forever()
