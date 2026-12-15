"""Multithreaded File Downloader - Operating Systems project.

Run the window:      python downloader.py
Run in a terminal:   python downloader.py URL -t 8        (use  demo  instead of URL for the built-in demo)

The program downloads different parts of one file with several threads (HTTP Range requests),
merges the parts into one file and compares the time with a single-threaded download.
A small demo server is built in, so the program always has a link that works.
"""
import argparse
import atexit
import hashlib
import os
import queue
import re
import shutil
import socket
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import namedtuple
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CHUNK = 64 * 1024          # bytes read from the network at a time
TIMEOUT = 30               # seconds
RETRIES = 3                # attempts for each part
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

Info = namedtuple("Info", "size ranged url name")          # what the server told us about the file
Result = namedtuple("Result", "t1 tn same size used note")  # outcome of one comparison


class Cancelled(Exception):
    """The user pressed Stop."""


class RangeIgnored(IOError):
    """The server answered a Range request with the whole file."""


# ----------------------------------------------------------------------------
# Links, errors, small helpers
# ----------------------------------------------------------------------------
def clean_url(text):
    """Turn what the user typed into a usable http(s) link. Returns (url, scheme_was_guessed)."""
    t = (text or "").strip().strip("\"'<>").strip()
    if not t:
        raise ValueError("Please enter a link.")
    guessed = "://" not in t
    if guessed:
        local = re.match(r"(localhost|127\.|0\.0\.0\.0|192\.168\.|10\.)", t.lower())
        t = ("http://" if local else "https://") + t.lstrip("/")
    parts = urllib.parse.urlsplit(t)
    if parts.scheme not in ("http", "https"):
        raise ValueError("Only http:// and https:// links are supported.")
    if not parts.netloc:
        raise ValueError("That does not look like a web address.")
    host = parts.netloc.lower()
    if host in ("github.com", "www.github.com") and "/blob/" in parts.path:      # GitHub page -> raw file
        repo, _, rest = parts.path.partition("/blob/")
        parts = urllib.parse.urlsplit(f"https://raw.githubusercontent.com{repo}/{rest}")
    elif host.endswith("dropbox.com"):                                            # Dropbox share link
        q = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query) if k != "dl"] + [("dl", "1")]
        parts = parts._replace(query=urllib.parse.urlencode(q))
    elif host == "drive.google.com":                                              # Google Drive share link
        m = re.search(r"/file/d/([^/]+)", parts.path)
        if m:
            parts = urllib.parse.urlsplit(f"https://drive.google.com/uc?export=download&id={m.group(1)}")
    netloc = parts.netloc
    if not netloc.isascii():                                                      # international domain names
        try:
            netloc = netloc.encode("idna").decode()
        except UnicodeError:
            pass
    path = urllib.parse.quote(parts.path, safe="/%:@!$&'()*+,;=~-._")             # spaces, non-English letters
    query = urllib.parse.quote(parts.query, safe="=&%/?:@!$'()*+,;~-._")
    return urllib.parse.urlunsplit((parts.scheme, netloc, path, query, "")), guessed


def friendly(e):
    """Explain an error in plain words."""
    if isinstance(e, Cancelled):
        return "Stopped."
    if isinstance(e, urllib.error.HTTPError):
        known = {401: "This file needs a login (401).",
                 403: "The website refused the download (403 Forbidden). Try another link.",
                 404: "File not found (404). Check the link.",
                 429: "The website says there were too many requests (429). Try fewer threads."}
        return known.get(e.code, f"The server answered with error {e.code} {e.reason}.")
    if isinstance(e, urllib.error.URLError):
        r = e.reason
        if isinstance(r, socket.gaierror):
            return "Cannot find that website. Check the link and your internet connection."
        if isinstance(r, ConnectionRefusedError):
            return "Connection refused: nothing is listening at that address."
        if isinstance(r, (socket.timeout, TimeoutError)):
            return "The server took too long to answer."
        if isinstance(r, ssl.SSLError):
            return "Secure connection failed (certificate problem). Try the http:// version of the link."
        return f"Cannot connect: {r}"
    if isinstance(e, (socket.timeout, TimeoutError)):
        return "The connection timed out."
    if isinstance(e, ssl.SSLError):
        return "Secure connection failed (certificate problem). Try the http:// version of the link."
    if isinstance(e, PermissionError):
        return "Cannot write the file here (permission denied). Choose another folder in 'Save as'."
    if isinstance(e, ConnectionError):
        return f"The connection was lost ({e})."
    return str(e) or e.__class__.__name__


def fmt_size(n):
    if n is None:
        return "unknown size"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def file_name(url, headers):
    """Pick a file name from the server's header or from the link."""
    name = ""
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', headers.get("Content-Disposition", "") or "")
    if m:
        name = urllib.parse.unquote(m.group(1))
    if not name:
        name = urllib.parse.unquote(os.path.basename(urllib.parse.urlsplit(url).path))
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ")
    return name or "download.bin"


def resolve_output(output, name):
    """Decide where to save. Blank means: use the file's own name."""
    output = (output or "").strip().strip('"')
    if not output:
        output = name or "download.bin"
    if os.path.isdir(output):
        output = os.path.join(output, name or "download.bin")
    folder = os.path.dirname(output)
    if folder:
        os.makedirs(folder, exist_ok=True)
    return output


# ----------------------------------------------------------------------------
# The downloader (this is the part about threads)
# ----------------------------------------------------------------------------
def probe(url):
    """Ask the server about the file: size, whether byte ranges work, final link, file name."""
    headers = {"Range": "bytes=0-0", "User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Encoding": "identity"}
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        if e.code == 416:                                   # an empty file cannot satisfy a range
            return Info(0, False, url, file_name(url, e.headers))
        raise
    with r:
        final = r.geturl()                                  # after redirects
        name = file_name(final, r.headers)
        if r.status == 206:
            total = (r.headers.get("Content-Range") or "").rpartition("/")[2]
            if total.isdigit():
                return Info(int(total), True, final, name)
            return Info(None, False, final, name)
        length = r.headers.get("Content-Length")
        return Info(int(length) if length and length.isdigit() else None, False, final, name)


def open_link(text):
    """Clean the link, probe it, and try http:// when a link typed without a scheme fails on https://."""
    url, guessed = clean_url(text)
    candidates = [url]
    if guessed:
        other = ("http://" + url[8:]) if url.startswith("https://") else ("https://" + url[7:])
        candidates.append(other)
    last = None
    for c in candidates:
        try:
            return probe(c)
        except urllib.error.HTTPError:
            raise                                           # the website answered: that is the real answer
        except (urllib.error.URLError, OSError) as e:
            last = e
    raise last


def split_ranges(size, n):
    """Split [0, size) into at most n inclusive (start, end) ranges."""
    n = max(1, min(n, size))
    base, extra = divmod(size, n)
    ranges, start = [], 0
    for i in range(n):
        length = base + (1 if i < extra else 0)
        ranges.append((start, start + length - 1))
        start += length
    return ranges


def download_part(url, path, index, start, end, progress, errors, use_range, cancel=None, notify=None):
    """Thread body: download one byte range into its own part file (end is None when the size is unknown)."""
    last = None
    for attempt in range(1, RETRIES + 1):
        progress[index] = 0                                 # each thread owns one slot
        try:
            headers = {"User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Encoding": "identity"}
            if use_range:
                headers["Range"] = f"bytes={start}-{end}"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r, open(path, "wb") as f:
                if use_range and r.status != 206:
                    raise RangeIgnored("server ignored the Range header")
                while True:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled()
                    data = r.read(CHUNK)
                    if not data:
                        break
                    f.write(data)
                    progress[index] += len(data)
            if end is not None and progress[index] != end - start + 1:
                raise IOError(f"The connection closed early ({fmt_size(progress[index])} of {fmt_size(end - start + 1)} received).")
            return
        except (RangeIgnored, Cancelled) as e:
            errors.append((index, e))
            return
        except urllib.error.HTTPError as e:
            last = e
            if 400 <= e.code < 500 and e.code != 429:        # retrying will not help
                break
        except Exception as e:                               # lost connection, timeout, short data ...
            last = e
        if attempt < RETRIES:
            if notify:
                notify(f"Thread {index + 1}: {friendly(last)} Trying again ({attempt} of {RETRIES - 1})...")
            time.sleep(0.5 * attempt)
    errors.append((index, last))                             # list.append is thread-safe in CPython


def merge(part_paths, output):
    """Join the part files in order."""
    if len(part_paths) == 1:
        os.replace(part_paths[0], output)
        return
    with open(output, "wb") as out:
        for p in part_paths:
            with open(p, "rb") as part:
                shutil.copyfileobj(part, out, 1024 * 1024)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for data in iter(lambda: f.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def download(url, output, threads, on_progress=None, cancel=None, notify=None, info=None):
    """Download url to output. Returns (seconds, threads actually used, file size)."""
    started = time.perf_counter()
    info = info or probe(url)
    url, size = info.url, info.size
    if size == 0:                                           # empty file: nothing to download
        open(output, "wb").close()
        if on_progress:
            on_progress([1.0])
        return time.perf_counter() - started, 1, 0
    ranged = bool(info.ranged and size)
    if ranged:
        ranges = split_ranges(size, threads)
    else:
        ranges = [(0, size - 1 if size else None)]          # one thread for the whole file
    token = f"{os.getpid()}-{threading.get_ident()}-{int(time.time() * 1000) % 100000}"      # unique per run
    parts = [f"{output}.{token}.part{i}" for i in range(len(ranges))]
    progress = [0] * len(ranges)
    errors = []

    def fractions():
        return [-1.0 if e is None else min(1.0, p / (e - s + 1)) for p, (s, e) in zip(progress, ranges)]

    workers = [
        threading.Thread(target=download_part,
                         args=(url, parts[i], i, s, e, progress, errors, ranged, cancel, notify),
                         daemon=True)
        for i, (s, e) in enumerate(ranges)
    ]
    try:
        for w in workers:
            w.start()
        while any(w.is_alive() for w in workers):
            if on_progress:
                on_progress(fractions())
            time.sleep(0.05)
        for w in workers:
            w.join()                                        # synchronise before merging
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        if errors:
            errors.sort(key=lambda item: item[0])
            if ranged and any(isinstance(e, RangeIgnored) for _, e in errors):
                for p in parts:                             # fall back to one plain download
                    if os.path.exists(p):
                        os.remove(p)
                if notify:
                    notify("The server ignores byte ranges, so the file is downloaded with 1 thread.")
                _, used, size2 = download(url, output, 1, on_progress, cancel, notify, Info(size, False, url, info.name))
                return time.perf_counter() - started, used, size2
            raise errors[0][1]
        merge(parts, output)
        if on_progress:
            on_progress([1.0] * len(ranges))
    finally:
        for p in parts:
            if os.path.exists(p):
                os.remove(p)
    return time.perf_counter() - started, len(ranges), size


def compare(link, output, threads, log, on_progress=None, on_phase=None, cancel=None):
    """Download with 1 thread, then with N threads, and compare. Returns a Result."""
    info = open_link(link)
    output = resolve_output(output, info.name)
    log(f"File: {info.name} ({fmt_size(info.size)})")
    if info.url != clean_url(link)[0]:
        log(f"Link used: {info.url}")
    single = f"{output}.{os.getpid()}-{int(time.time() * 1000) % 100000}.single"
    try:
        log("Single-threaded download...")
        if on_phase:
            on_phase("Step 1 of 2: single thread")
        t1, _, _ = download(info.url, single, 1, on_progress, cancel, log)
        log(f"  time: {t1:.2f} s")
        log(f"Multithreaded download ({threads} threads)...")
        if on_phase:
            on_phase(f"Step 2 of 2: {threads} threads")
        tn, used, size = download(info.url, output, threads, on_progress, cancel, log)
        log(f"  time: {tn:.2f} s  (threads used: {used})")
        same = sha256(single) == sha256(output)
    finally:
        if os.path.exists(single):
            os.remove(single)
    note = ""
    if used == 1 and threads > 1:
        if not info.ranged or info.size is None:
            note = "This server does not allow partial downloads, so both runs used 1 thread (about 1x is expected)."
        else:
            note = "The file is too small to split, so 1 thread was used."
    log(f"Files identical (SHA-256): {'YES' if same else 'NO'}")
    log(f"Speedup: {t1 / max(tn, 1e-9):.2f}x")
    if note:
        log("Note: " + note)
    log(f"Saved as: {os.path.abspath(output)}")
    return Result(t1, tn, same, size, used, note)


# ----------------------------------------------------------------------------
# Built-in demo server: always gives a link that works
# ----------------------------------------------------------------------------
MB = 1024 * 1024
#            path                     size  MB/s per connection  ranges  flaky
DEMO_FILES = {
    "/demo-limited.bin":    (20 * MB, 2 * MB, True, False),   # best example: every connection is slow
    "/testfile.bin":        (20 * MB, 2 * MB, True, False),   # same as above (older name)
    "/demo-fast.bin":       (20 * MB, 0,      True, False),   # no limit: threads do not help
    "/demo-no-ranges.bin":  (6 * MB, 2 * MB, False, False),   # server cannot send parts
    "/demo-flaky.bin":      (20 * MB, 2 * MB, True, True),    # connection drops once per part
}
DEMO_EXAMPLES = [
    ("Demo 1: slow connections (best example)", "demo-limited.bin"),
    ("Demo 2: no speed limit (threads do not help)", "demo-fast.bin"),
    ("Demo 3: server without range support (1 thread)", "demo-no-ranges.bin"),
    ("Demo 4: unreliable connection (automatic retry)", "demo-flaky.bin"),
]


class DemoServer:
    """A tiny HTTP server on this computer that supports Range requests and limits the speed per connection."""

    def __init__(self, port=0):
        self.port = port
        self.server = None
        self.dir = None
        self.data_path = None

    def start(self):
        self.dir = tempfile.mkdtemp(prefix="downloader-demo-")
        atexit.register(shutil.rmtree, self.dir, True)
        self.data_path = os.path.join(self.dir, "data.bin")
        with open(self.data_path, "wb") as f:
            f.write(os.urandom(20 * MB))
        server = self
        seen = set()
        lock = threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                spec = DEMO_FILES.get(self.path.split("?")[0])
                if spec is None:
                    self.send_error(404)
                    return
                size, speed, ranges_ok, flaky = spec
                start, end, partial = 0, size - 1, False
                header = self.headers.get("Range", "")
                m = re.match(r"bytes=(\d+)-(\d*)$", header) if ranges_ok else None
                if m:
                    start = int(m.group(1))
                    end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                    if start > end:
                        self.send_error(416)
                        return
                    partial = True
                if header == "bytes=0-0":
                    with lock:
                        seen.clear()                        # a new download starts: flaky parts fail again
                length = end - start + 1
                self.send_response(206 if partial else 200)
                if partial:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(length))
                self.send_header("Accept-Ranges", "bytes" if ranges_ok else "none")
                self.end_headers()
                limit = length
                if flaky and length > 100_000:
                    with lock:
                        first_time = (start, end) not in seen
                        seen.add((start, end))
                    if first_time:
                        limit = length // 2                 # drop the connection half-way, once
                began, sent = time.perf_counter(), 0
                try:
                    with open(server.data_path, "rb") as f:
                        f.seek(start)
                        while sent < limit:
                            data = f.read(min(CHUNK, limit - sent))
                            self.wfile.write(data)
                            sent += len(data)
                            if speed:
                                delay = sent / speed - (time.perf_counter() - began)
                                if delay > 0:
                                    time.sleep(delay)
                except (BrokenPipeError, ConnectionError):
                    pass
                self.close_connection = True

            def log_message(self, *args):
                pass

        ThreadingHTTPServer.daemon_threads = True
        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def url(self, name="demo-limited.bin"):
        return f"http://127.0.0.1:{self.port}/{name}"


# ----------------------------------------------------------------------------
# The window
# ----------------------------------------------------------------------------
def run_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog

    BG, CARD, INK, MUTED = "#F4F6FA", "#FFFFFF", "#14213D", "#5B6475"
    BLUE, ORANGE = "#2F6FDE", "#F2A541"

    root = tk.Tk()
    root.title("Multithreaded File Downloader")
    root.geometry("800x%d" % min(840, max(500, root.winfo_screenheight() - 110)))
    root.minsize(640, 480)
    root.configure(bg=BG)
    style = ttk.Style()
    if "clam" in style.theme_names() and root.tk.call("tk", "windowingsystem") != "win32":
        style.theme_use("clam")
    style.configure("TFrame", background=BG)
    style.configure("Card.TFrame", background=CARD)
    style.configure("TLabel", background=CARD, foreground=INK, font=("Segoe UI", 10))
    style.configure("Muted.TLabel", foreground=MUTED, background=CARD)
    style.configure("Go.TButton", font=("Segoe UI", 11, "bold"), padding=8)
    style.configure("Single.Horizontal.TProgressbar", troughcolor="#E3E8F0", background=ORANGE)
    style.configure("Multi.Horizontal.TProgressbar", troughcolor="#E3E8F0", background=BLUE)

    messages = queue.Queue()       # worker threads never touch widgets directly
    demo = DemoServer().start()
    labels = [label for label, _ in DEMO_EXAMPLES]
    example_env = int(os.environ.get("DOWNLOADER_EXAMPLE", 0))
    url = tk.StringVar(value=os.environ.get("DOWNLOADER_URL") or demo.url(DEMO_EXAMPLES[example_env][1]))   # env: test hooks
    out = tk.StringVar(value="downloaded.bin")
    count = tk.IntVar(value=int(os.environ.get("DOWNLOADER_THREADS", 8)))
    example = tk.StringVar(value=labels[example_env])
    phase = tk.StringVar(value="Ready")
    t_single = tk.StringVar(value="-")
    t_multi = tk.StringVar(value="-")
    t_speed = tk.StringVar(value="-")
    t_same = tk.StringVar(value="-")
    note = tk.StringVar(value="")
    cancel = {"event": None}

    sb = ttk.Scrollbar(root, orient="vertical")
    sb.pack(side="right", fill="y")
    canvas = tk.Canvas(root, bg=BG, highlightthickness=0, yscrollcommand=sb.set)
    canvas.pack(side="left", fill="both", expand=True)
    sb.config(command=canvas.yview)
    body = tk.Frame(canvas, bg=BG)
    win = canvas.create_window((0, 0), window=body, anchor="nw")
    body.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>", lambda e: canvas.itemconfig(win, width=e.width))

    def wheel(e):
        canvas.yview_scroll(-1 * (e.delta // 120 if e.delta else (1 if e.num == 4 else -1)), "units")
    for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        root.bind_all(ev, wheel)

    tk.Label(body, text="Multithreaded File Downloader", bg=BG, fg=INK,
             font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=20, pady=(16, 0))
    tk.Label(body, text="Download parts of a file at the same time, merge them, and compare the time.",
             bg=BG, fg=MUTED, font=("Segoe UI", 10)).pack(anchor="w", padx=20, pady=(0, 10))

    def card(title):
        frame = ttk.Frame(body, style="Card.TFrame", padding=12)
        frame.pack(fill="x", padx=20, pady=6)
        ttk.Label(frame, text=title, font=("Segoe UI", 11, "bold")).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        return frame

    form = card("1. Settings")
    form.columnconfigure(1, weight=1)
    ttk.Label(form, text="Example").grid(row=1, column=0, sticky="w")
    box = ttk.Combobox(form, textvariable=example, values=labels, state="readonly")
    box.grid(row=1, column=1, columnspan=2, sticky="ew", padx=8, pady=3)
    ttk.Label(form, text="File URL").grid(row=2, column=0, sticky="w")
    url_entry = ttk.Entry(form, textvariable=url)
    url_entry.grid(row=2, column=1, columnspan=2, sticky="ew", padx=8, pady=3)
    ttk.Label(form, text="Save as").grid(row=3, column=0, sticky="w")
    ttk.Entry(form, textvariable=out).grid(row=3, column=1, sticky="ew", padx=8, pady=3)
    ttk.Button(form, text="Browse", command=lambda: out.set(
        filedialog.asksaveasfilename() or out.get())).grid(row=3, column=2)
    ttk.Label(form, text="Threads").grid(row=4, column=0, sticky="w")
    ttk.Spinbox(form, from_=2, to=16, textvariable=count, width=6).grid(row=4, column=1, sticky="w", padx=8, pady=3)
    buttons = ttk.Frame(form, style="Card.TFrame")
    buttons.grid(row=4, column=2, sticky="e")
    stop_button = ttk.Button(buttons, text="Stop", state="disabled")
    stop_button.pack(side="left", padx=6)
    button = ttk.Button(buttons, text="Download and compare", style="Go.TButton")
    button.pack(side="left")
    ttk.Label(form, style="Muted.TLabel", wraplength=700,
              text="Pick a demo, or paste any http:// or https:// link. Real websites usually give a smaller "
                   "speedup than the demo, and some do not allow partial downloads.").grid(
        row=5, column=0, columnspan=3, sticky="w", pady=(6, 0))

    def pick_example(_=None):
        url.set(demo.url(DEMO_EXAMPLES[labels.index(example.get())][1]))
    box.bind("<<ComboboxSelected>>", pick_example)

    def url_changed(*_):
        known = [demo.url(name) for _, name in DEMO_EXAMPLES]
        if url.get() not in known:
            example.set("Your own link")
        elif example.get() == "Your own link":
            example.set(labels[known.index(url.get())])
    url.trace_add("write", url_changed)

    prog = card("2. Progress")
    prog.columnconfigure(1, weight=1)
    ttk.Label(prog, textvariable=phase, style="Muted.TLabel").grid(row=0, column=2, sticky="e")
    bars_frame = ttk.Frame(prog, style="Card.TFrame")
    bars_frame.grid(row=1, column=0, columnspan=4, sticky="ew")
    bars_frame.columnconfigure(1, weight=1)
    bars = []

    res = card("3. Result")
    for i in range(4):
        res.columnconfigure(i, weight=1)
    for i, (name, var) in enumerate([("Single-threaded", t_single), ("Multithreaded", t_multi),
                                     ("Speedup", t_speed), ("Files identical", t_same)]):
        ttk.Label(res, text=name, style="Muted.TLabel").grid(row=1, column=i, sticky="w")
        tk.Label(res, textvariable=var, bg=CARD, fg=INK, font=("Segoe UI", 16, "bold")).grid(row=2, column=i, sticky="w")
    chart = tk.Canvas(res, height=56, bg=CARD, highlightthickness=0)
    chart.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(10, 0))
    ttk.Label(res, textvariable=note, style="Muted.TLabel", wraplength=700).grid(row=4, column=0, columnspan=4, sticky="w")

    logc = card("Log")
    logc.columnconfigure(0, weight=1)
    log_box = tk.Text(logc, height=6, state="disabled", relief="flat", bg="#F4F6FA", fg=INK,
                      font=("Consolas", 9), wrap="word")
    log_box.grid(row=1, column=0, columnspan=4, sticky="ew")

    def log(text):
        log_box.config(state="normal")
        log_box.insert("end", text + "\n")
        log_box.see("end")
        log_box.config(state="disabled")

    def show(fractions):
        if len(bars) != len(fractions):
            for child in bars_frame.winfo_children():
                child.destroy()
            bars.clear()
            kind = "Single" if len(fractions) == 1 else "Multi"
            two = len(fractions) > 8
            per_col = (len(fractions) + 1) // 2 if two else len(fractions)
            bars_frame.columnconfigure(1, weight=1)
            bars_frame.columnconfigure(3, weight=1 if two else 0)
            for i in range(len(fractions)):
                col, row = (i // per_col) * 2, i % per_col
                ttk.Label(bars_frame, text=f"Thread {i + 1}", width=9).grid(row=row, column=col, sticky="w", pady=1)
                bar = ttk.Progressbar(bars_frame, maximum=1.0, style=f"{kind}.Horizontal.TProgressbar")
                bar.grid(row=row, column=col + 1, sticky="ew", padx=(4, 14), pady=1)
                bars.append(bar)
        for bar, value in zip(bars, fractions):
            if value < 0:                                   # size unknown: moving bar
                if str(bar["mode"]) != "indeterminate":
                    bar.config(mode="indeterminate")
                    bar.start(12)
            else:
                if str(bar["mode"]) == "indeterminate":
                    bar.stop()
                    bar.config(mode="determinate")
                bar["value"] = value

    def draw_chart(r, n_threads):
        chart.delete("all")
        w = max(chart.winfo_width() - 130, 100)
        top = max(r.t1, r.tn, 1e-9)
        for row, (name, t, color) in enumerate([("1 thread", r.t1, ORANGE), (f"{r.used} thread" + ("" if r.used == 1 else "s"), r.tn, BLUE)]):
            y = 4 + row * 26
            bar_w = max(w * t / top, 3)
            chart.create_text(0, y + 10, text=name, anchor="w", fill=MUTED, font=("Segoe UI", 9))
            chart.create_rectangle(80, y, 80 + bar_w, y + 20, fill=color, width=0)
            chart.create_text(86 + bar_w, y + 10, text=f"{t:.2f} s", anchor="w", fill=INK, font=("Segoe UI", 9, "bold"))

    def poll():
        while not messages.empty():
            kind, value = messages.get()
            if kind == "log":
                log(value)
            elif kind == "progress":
                show(value)
            elif kind == "phase":
                phase.set(value)
            elif kind == "result":
                t_single.set(f"{value.t1:.2f} s")
                t_multi.set(f"{value.tn:.2f} s")
                t_speed.set(f"{value.t1 / max(value.tn, 1e-9):.2f}x")
                t_same.set("YES" if value.same else "NO")
                note.set(value.note)
                draw_chart(value, count.get())
            else:
                button.config(state="normal")
                stop_button.config(state="disabled")
        root.after(50, poll)

    def start(_=None):
        if str(button["state"]) == "disabled":
            return
        try:
            n = count.get()
        except tk.TclError:
            n = 0
        if not 2 <= n <= 16:
            log("Threads must be a number from 2 to 16.")
            return
        try:
            clean, _guess = clean_url(url.get())
        except ValueError as e:
            log(f"Error: {e}")
            return
        if clean != url.get().strip():
            url.set(clean)
        button.config(state="disabled")
        stop_button.config(state="normal")
        for v in (t_single, t_multi, t_speed, t_same, note):
            v.set("-" if v is not note else "")
        chart.delete("all")
        phase.set("Connecting...")
        event = threading.Event()
        cancel["event"] = event
        args = (url.get(), out.get().strip(), n)

        def job():
            try:
                r = compare(*args, log=lambda m: messages.put(("log", m)),
                            on_progress=lambda f: messages.put(("progress", f)),
                            on_phase=lambda p: messages.put(("phase", p)), cancel=event)
                messages.put(("result", r))
                messages.put(("phase", "Finished"))
            except Cancelled:
                messages.put(("log", "Stopped."))
                messages.put(("phase", "Stopped"))
            except Exception as e:
                messages.put(("log", f"Error: {friendly(e)}"))
                messages.put(("phase", "Error"))
            messages.put(("done", None))

        threading.Thread(target=job, daemon=True).start()

    def stop():
        if cancel["event"] is not None:
            cancel["event"].set()
            stop_button.config(state="disabled")
            phase.set("Stopping...")

    button.config(command=start)
    stop_button.config(command=stop)
    url_entry.bind("<Return>", start)
    log(f"Built-in demo server ready on 127.0.0.1:{demo.port}. Press 'Download and compare'.")
    poll()
    if os.environ.get("DOWNLOADER_AUTOSTART"):      # used only for taking screenshots
        root.after(500, start)
    if os.environ.get("DOWNLOADER_STOP_AFTER"):
        root.after(int(float(os.environ["DOWNLOADER_STOP_AFTER"]) * 1000), stop)
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description="Multithreaded file downloader (no link: opens the window)")
    parser.add_argument("url", nargs="?", help="a link, or the word  demo  for the built-in demo server")
    parser.add_argument("-o", "--output", default="", help="file name (default: the file's own name)")
    parser.add_argument("-t", "--threads", type=int, default=8)
    args = parser.parse_args()
    if not args.url:
        run_gui()
        return
    link = args.url
    if link.lower() == "demo":
        link = DemoServer().start().url()
        print(f"Demo link: {link}")
    try:
        compare(link, args.output, max(2, args.threads), print)
    except Exception as e:
        raise SystemExit(f"Error: {friendly(e)}")


if __name__ == "__main__":
    main()
