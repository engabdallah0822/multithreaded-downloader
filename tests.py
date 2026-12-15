"""Automated tests: run  python tests.py  (about 2 minutes). Needs no internet."""
import sys, os, threading, time, re, hashlib, socket, ssl, urllib.error, tempfile, glob
os.environ["no_proxy"] = "127.0.0.1,localhost"; os.environ["NO_PROXY"] = "127.0.0.1,localhost"
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import downloader as d
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

work = tempfile.mkdtemp(prefix="dl-test-"); os.chdir(work)
ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name, extra)
def sha(b): return hashlib.sha256(b).hexdigest()
def leftovers(): return [p for p in glob.glob("**/*", recursive=True) if ".part" in p or p.endswith(".single")]

# ---------- a flexible local server ----------
FILES = {"/small.bin": os.urandom(3_000_000), "/one.bin": b"X", "/ten.bin": b"0123456789", "/empty.bin": b"",
         "/my file ü.bin": os.urandom(500_000), "/named": os.urandom(100_000)}
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        path = unquote(self.path.split("?")[0]); ua = self.headers.get("User-Agent", "")
        if path == "/needs-browser":
            if "Mozilla" not in ua: return self.simple(403, b"no scripts")
            return self.body(FILES["/small.bin"])
        if path == "/redirect": return self.redirect("/redirect2")
        if path == "/redirect2": return self.redirect("/small.bin")
        if path == "/e404": return self.simple(404, b"nf")
        if path == "/e429": return self.simple(429, b"slow down")
        if path == "/e500": return self.simple(500, b"boom")
        if path == "/e401": return self.simple(401, b"login")
        if path == "/norange": return self.body(FILES["/small.bin"], ranges=False)
        if path == "/nolength":                                # no Content-Length, closes at the end
            data = FILES["/small.bin"]
            self.send_response(200); self.send_header("Connection", "close"); self.end_headers()
            self.wfile.write(data); self.close_connection = True; return
        if path == "/ignores-range":                           # says it supports ranges but sends everything
            return self.body(FILES["/small.bin"], ranges=False, claim=True)
        if path == "/named-file":
            return self.body(FILES["/named"], disp='attachment; filename="report final.pdf"')
        if path == "/dies-always":                             # always cuts the connection half way
            data = FILES["/small.bin"]
            self.send_response(200); self.send_header("Content-Length", str(len(data))); self.end_headers()
            self.wfile.write(data[:len(data)//2]); self.close_connection = True; return
        if path in FILES: return self.body(FILES[path])
        self.simple(404, b"nf")
    def simple(self, code, b):
        self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def redirect(self, to):
        self.send_response(302); self.send_header("Location", to); self.send_header("Content-Length", "0"); self.end_headers()
    def body(self, data, ranges=True, claim=False, disp=None):
        size = len(data); start, end, part = 0, size - 1, False
        m = re.match(r"bytes=(\d+)-(\d*)$", self.headers.get("Range", ""))
        if m and ranges:
            start = int(m.group(1)); end = min(int(m.group(2) or size - 1), size - 1)
            if start >= size: self.send_response(416); self.send_header("Content-Range", f"bytes */{size}"); self.send_header("Content-Length", "0"); self.end_headers(); return
            part = True
        chunk = data[start:end + 1]
        self.send_response(206 if part else 200)
        if part: self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if ranges or claim: self.send_header("Accept-Ranges", "bytes")
        if disp: self.send_header("Content-Disposition", disp)
        self.send_header("Content-Length", str(len(chunk))); self.end_headers(); self.wfile.write(chunk)
ThreadingHTTPServer.daemon_threads = True
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{srv.server_address[1]}"
demo = d.DemoServer().start()
with open(demo.data_path, "rb") as f: DEMO = f.read()
logs = []
def run(link, out="o.bin", n=6, **kw):
    logs.clear(); return d.compare(link, out, n, logs.append, **kw)

# ---------- 1. link cleaning ----------
cases = {
 "  http://example.com/a b.zip  ": "http://example.com/a%20b.zip",
 "\"https://example.com/x.zip\"": "https://example.com/x.zip",
 "example.com/file.zip": "https://example.com/file.zip",
 "127.0.0.1:8000/testfile.bin": "http://127.0.0.1:8000/testfile.bin",
 "localhost:8000/a.bin": "http://localhost:8000/a.bin",
 "https://example.com/café.pdf": "https://example.com/caf%C3%A9.pdf",
 "https://github.com/u/r/blob/main/x/y.py": "https://raw.githubusercontent.com/u/r/main/x/y.py",
 "https://www.dropbox.com/s/abc/f.zip?dl=0": "https://www.dropbox.com/s/abc/f.zip?dl=1",
 "https://drive.google.com/file/d/ID123/view?usp=sharing": "https://drive.google.com/uc?export=download&id=ID123",
 "https://example.com/a.zip#section": "https://example.com/a.zip",
 "https://example.com/a%20b.zip": "https://example.com/a%20b.zip",
}
for k, v in cases.items(): check(f"clean_url {k!r}", d.clean_url(k)[0] == v, d.clean_url(k)[0])
for bad in ("", "   ", "file:///etc/passwd", "ftp://x.com/a", "http://"):
    try: d.clean_url(bad); check(f"reject {bad!r}", False)
    except ValueError: check(f"reject {bad!r}", True)

# ---------- 2. splitting ----------
for size, n in ((1, 8), (10, 3), (20 * 1024 * 1024, 16), (7, 7), (100, 1)):
    r = d.split_ranges(size, n)
    check(f"split_ranges({size},{n})", r[0][0] == 0 and r[-1][1] == size - 1 and all(a[1] + 1 == b[0] for a, b in zip(r, r[1:])) and max(e - s + 1 for s, e in r) - min(e - s + 1 for s, e in r) <= 1)

# ---------- 3. friendly errors ----------
check("friendly dns", "Cannot find that website" in d.friendly(urllib.error.URLError(socket.gaierror(11001, "x"))))
check("friendly refused", "Connection refused" in d.friendly(urllib.error.URLError(ConnectionRefusedError())))
check("friendly timeout", "too long" in d.friendly(urllib.error.URLError(socket.timeout())))
check("friendly ssl", "certificate" in d.friendly(urllib.error.URLError(ssl.SSLError("x"))))
check("friendly 403", "403" in d.friendly(urllib.error.HTTPError("u", 403, "Forbidden", {}, None)))

# ---------- 4. real downloads ----------
def verify(res, src, out="o.bin"):
    return res.same and open(out, "rb").read() == src
r = run(B + "/small.bin"); check("ranged download, 6 threads", verify(r, FILES["/small.bin"]) and r.used == 6, r)
r = run(B + "/small.bin", n=16); check("16 threads", verify(r, FILES["/small.bin"]) and r.used == 16)
r = run(B + "/small.bin", n=2); check("2 threads", verify(r, FILES["/small.bin"]) and r.used == 2)
r = run(B + "/redirect"); check("redirect chain", verify(r, FILES["/small.bin"]) and any("Link used" in l for l in logs))
r = run(B + "/needs-browser"); check("site that blocks Python scripts", verify(r, FILES["/small.bin"]))
r = run(B + "/norange"); check("no range support -> 1 thread + note", verify(r, FILES["/small.bin"]) and r.used == 1 and r.note, r)
r = run(B + "/nolength"); check("no Content-Length (unknown size)", verify(r, FILES["/small.bin"]) and r.used == 1 and r.size is None, r)
r = run(B + "/ignores-range"); check("claims ranges but ignores them -> automatic fallback", verify(r, FILES["/small.bin"]) and r.used == 1, r)
r = run(B + "/one.bin", n=8); check("1-byte file", verify(r, b"X") and r.used == 1)
r = run(B + "/ten.bin", n=8); check("10-byte file", verify(r, b"0123456789") and r.used == 8)
r = run(B + "/empty.bin", n=8); check("empty file", verify(r, b"") and r.size == 0)
r = run(B + "/my%20file%20%C3%BC.bin"); check("encoded name", verify(r, FILES["/my file ü.bin"]))
r = run(B + "/my file ü.bin"); check("unencoded spaces and non-English letter typed by user", verify(r, FILES["/my file ü.bin"]))
r = run(f"127.0.0.1:{srv.server_address[1]}/small.bin"); check("link typed without http://", verify(r, FILES["/small.bin"]))
r = run("  " + B + "/small.bin  \n"); check("link with spaces/newline", verify(r, FILES["/small.bin"]))
r = run(B + "/named-file", out=""); check("blank 'Save as' uses Content-Disposition name", os.path.exists("report final.pdf") and open("report final.pdf", "rb").read() == FILES["/named"])
r = run(B + "/small.bin", out="newdir/sub/f.bin"); check("output in new folder", open("newdir/sub/f.bin", "rb").read() == FILES["/small.bin"])
os.makedirs("outdir", exist_ok=True); r = run(B + "/named", out="outdir"); check("output is a folder", os.path.exists("outdir/named"))
# demo server
r = run(demo.url("demo-fast.bin"), n=8); check("demo fast", verify(r, DEMO) and r.used == 8)
r = run(demo.url("testfile.bin"), n=8); check("demo limited (old name)", verify(r, DEMO) and r.t1 / r.tn > 5, f"{r.t1:.2f}/{r.tn:.2f}")
print("   demo-limited: 1 thread %.2fs, 8 threads %.2fs, speedup %.2fx" % (r.t1, r.tn, r.t1 / r.tn))
r = run(demo.url("demo-no-ranges.bin"), n=8); check("demo no ranges", verify(r, DEMO[:6 * 1024 * 1024]) and r.used == 1 and r.note)
r = run(demo.url("demo-flaky.bin"), n=4); check("demo flaky: retries and still correct", verify(r, DEMO) and any("Trying again" in l for l in logs), logs[-8:])
for _ in range(2):
    r = run(demo.url("demo-flaky.bin"), n=4)
check("flaky again (repeatable)", verify(r, DEMO) and any("Trying again" in l for l in logs))
# ---------- 5. errors ----------
for path, text in (("/e404", "404"), ("/e401", "401"), ("/e429", "429"), ("/e500", "500")):
    try: run(B + path); check("error " + path, False)
    except Exception as e: check("error " + path, text in d.friendly(e), d.friendly(e))
try: run(B + "/dies-always"); check("connection that always dies", False)
except Exception as e: check("connection that always dies gives an error after retries", True, d.friendly(e)); print("   message:", d.friendly(e))
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
try: run(f"http://127.0.0.1:{port}/x"); check("refused", False)
except Exception as e: check("connection refused message", "refused" in d.friendly(e).lower(), d.friendly(e)); print("   message:", d.friendly(e))
# ---------- 6. cancel ----------
ev = threading.Event(); threading.Timer(1.0, ev.set).start()
t0 = time.time()
try: run(demo.url("demo-limited.bin"), cancel=ev); check("cancel", False)
except d.Cancelled: check("cancel stops quickly", time.time() - t0 < 4, time.time() - t0)
check("no leftover part files", not leftovers(), leftovers())
# ---------- 7. progress callback ----------
seen = []
run(B + "/nolength", on_progress=seen.append); check("unknown size reports -1 (moving bar)", any(f == [-1.0] for f in seen))
seen.clear(); run(demo.url("demo-fast.bin"), n=8, on_progress=seen.append); check("progress reaches 1.0 for every thread", seen[-1] == [1.0] * 8 and any(len(f) == 1 for f in seen))
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
