"""Local test server that supports HTTP Range requests.

It limits the speed of EACH connection (default 2 MB/s) to imitate a real
server with a per-connection limit. Run:  python test_server.py
"""
import argparse
import os
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FILE_NAME = "testfile.bin"
BLOCK = 64 * 1024


class Handler(BaseHTTPRequestHandler):
    speed = 2 * 1024 * 1024      # bytes per second per connection (0 = no limit)

    def do_GET(self):
        if self.path != "/" + FILE_NAME:
            self.send_error(404)
            return
        size = os.path.getsize(FILE_NAME)
        start, end = 0, size - 1
        match = re.match(r"bytes=(\d+)-(\d*)$", self.headers.get("Range", ""))
        if match:
            start = int(match.group(1))
            if match.group(2):
                end = min(int(match.group(2)), size - 1)
            if start > end:
                self.send_error(416)
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()

        remaining = end - start + 1
        began, sent = time.perf_counter(), 0
        try:
            with open(FILE_NAME, "rb") as f:
                f.seek(start)
                while remaining:
                    data = f.read(min(BLOCK, remaining))
                    self.wfile.write(data)
                    remaining -= len(data)
                    sent += len(data)
                    if self.speed:
                        delay = sent / self.speed - (time.perf_counter() - began)
                        if delay > 0:
                            time.sleep(delay)
        except (BrokenPipeError, ConnectionError):
            pass

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", type=int, default=20, help="test file size in MB")
    parser.add_argument("--speed", type=float, default=2, help="MB/s per connection, 0 = unlimited")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    Handler.speed = int(args.speed * 1024 * 1024)
    if not os.path.exists(FILE_NAME) or os.path.getsize(FILE_NAME) != args.size * 1024 * 1024:
        with open(FILE_NAME, "wb") as f:
            f.write(os.urandom(args.size * 1024 * 1024))
    print(f"Serving http://127.0.0.1:{args.port}/{FILE_NAME}  (Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
