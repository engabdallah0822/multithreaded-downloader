"""Multithreaded File Downloader - Operating Systems project.

Run the window:      python downloader.py
Run in a terminal:   python downloader.py URL -o file.bin -t 8
"""
import argparse
import hashlib
import os
import queue
import threading
import time
import urllib.request

CHUNK = 64 * 1024          # bytes read from the network at a time
TIMEOUT = 30               # seconds
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"


def probe(url):
    """Return (file size, True if the server supports byte ranges)."""
    req = urllib.request.Request(url, headers={"Range": "bytes=0-0", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        if r.status == 206:
            return int(r.headers["Content-Range"].split("/")[-1]), True
        return int(r.headers.get("Content-Length", 0)), False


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


def download_part(url, path, index, start, end, progress, errors, use_range):
    """Thread body: download one byte range into its own part file."""
    try:
        headers = {"User-Agent": USER_AGENT}
        if use_range:
            headers["Range"] = f"bytes={start}-{end}"
        req = urllib.request.Request(url, headers=headers)
        expected = end - start + 1
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r, open(path, "wb") as f:
            if use_range and r.status != 206:
                raise IOError("server ignored the Range header")
            while True:
                data = r.read(CHUNK)
                if not data:
                    break
                f.write(data)
                progress[index] += len(data)   # each thread owns one slot
        if progress[index] != expected:
            raise IOError(f"got {progress[index]} of {expected} bytes")
    except Exception as e:
        errors.append(f"Part {index + 1}: {e}")   # list.append is thread-safe in CPython


def merge(part_paths, output):
    """Join the part files in order."""
    with open(output, "wb") as out:
        for p in part_paths:
            with open(p, "rb") as part:
                while True:
                    data = part.read(CHUNK)
                    if not data:
                        break
                    out.write(data)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for data in iter(lambda: f.read(CHUNK), b""):
            h.update(data)
    return h.hexdigest()


def download(url, output, threads, on_progress=None):
    """Download url to output. Returns (seconds, threads actually used)."""
    started = time.perf_counter()
    size, ranged = probe(url)
    if size <= 0:
        raise IOError("server did not report the file size")
    ranges = split_ranges(size, threads if ranged else 1)
    parts = [f"{output}.part{i}" for i in range(len(ranges))]
    progress = [0] * len(ranges)
    errors = []

    workers = [
        threading.Thread(target=download_part,
                         args=(url, parts[i], i, s, e, progress, errors, ranged),
                         daemon=True)
        for i, (s, e) in enumerate(ranges)
    ]
    try:
        for w in workers:
            w.start()
        while any(w.is_alive() for w in workers):
            if on_progress:
                on_progress([p / (e - s + 1) for p, (s, e) in zip(progress, ranges)])
            time.sleep(0.05)
        for w in workers:
            w.join()                      # synchronise before merging
        if errors:
            raise IOError("; ".join(errors))
        merge(parts, output)
        if on_progress:
            on_progress([1.0] * len(ranges))
    finally:
        for p in parts:
            if os.path.exists(p):
                os.remove(p)
    return time.perf_counter() - started, len(ranges)


def compare(url, output, threads, log, on_progress=None, on_phase=None):
    """Download with 1 thread, then with N threads, and compare."""
    single = output + ".single"
    log("Single-threaded download...")
    if on_phase:
        on_phase("Step 1 of 2: single thread")
    t1, _ = download(url, single, 1, on_progress)
    log(f"  time: {t1:.2f} s")
    log(f"Multithreaded download ({threads} threads)...")
    if on_phase:
        on_phase(f"Step 2 of 2: {threads} threads")
    tn, used = download(url, output, threads, on_progress)
    log(f"  time: {tn:.2f} s  (threads used: {used})")
    if used == 1 and threads > 1:
        log("  Note: server does not support ranges (or file is tiny).")
    same = sha256(single) == sha256(output)
    os.remove(single)
    log(f"Files identical (SHA-256): {'YES' if same else 'NO'}")
    log(f"Speedup: {t1 / tn:.2f}x")
    return t1, tn, same


def run_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog

    BG, CARD, INK, MUTED = "#F4F6FA", "#FFFFFF", "#14213D", "#5B6475"
    BLUE, ORANGE, GREEN = "#2F6FDE", "#F2A541", "#1E9E63"

    root = tk.Tk()
    root.title("Multithreaded File Downloader")
    root.geometry("780x%d" % min(800, max(500, root.winfo_screenheight() - 110)))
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
    url = tk.StringVar(value="http://127.0.0.1:8000/testfile.bin")
    out = tk.StringVar(value="downloaded.bin")
    count = tk.IntVar(value=int(os.environ.get("DOWNLOADER_THREADS", 8)))
    phase = tk.StringVar(value="Ready")
    t_single = tk.StringVar(value="-")
    t_multi = tk.StringVar(value="-")
    t_speed = tk.StringVar(value="-")
    t_same = tk.StringVar(value="-")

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
    ttk.Label(form, text="File URL").grid(row=1, column=0, sticky="w")
    ttk.Entry(form, textvariable=url).grid(row=1, column=1, columnspan=2, sticky="ew", padx=8, pady=3)
    ttk.Label(form, text="Save as").grid(row=2, column=0, sticky="w")
    ttk.Entry(form, textvariable=out).grid(row=2, column=1, sticky="ew", padx=8, pady=3)
    ttk.Button(form, text="Browse", command=lambda: out.set(
        filedialog.asksaveasfilename() or out.get())).grid(row=2, column=2)
    ttk.Label(form, text="Threads").grid(row=3, column=0, sticky="w")
    ttk.Spinbox(form, from_=2, to=16, textvariable=count, width=6).grid(row=3, column=1, sticky="w", padx=8, pady=3)
    button = ttk.Button(form, text="Download and compare", style="Go.TButton")
    button.grid(row=3, column=2, sticky="e")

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

    logc = card("Log")
    logc.columnconfigure(0, weight=1)
    log_box = tk.Text(logc, height=5, state="disabled", relief="flat", bg="#F4F6FA", fg=INK, font=("Consolas", 9))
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
            bar["value"] = value

    def draw_chart(t1, tn):
        chart.delete("all")
        w = max(chart.winfo_width() - 130, 100)
        for row, (name, t, color) in enumerate([("1 thread", t1, ORANGE), ("%d threads" % count.get(), tn, BLUE)]):
            y = 4 + row * 26
            chart.create_text(0, y + 10, text=name, anchor="w", fill=MUTED, font=("Segoe UI", 9))
            chart.create_rectangle(80, y, 80 + max(w * t / max(t1, tn), 3), y + 20, fill=color, width=0)
            chart.create_text(86 + max(w * t / max(t1, tn), 3), y + 10, text=f"{t:.2f} s", anchor="w", fill=INK, font=("Segoe UI", 9, "bold"))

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
                t1, tn, same = value
                t_single.set(f"{t1:.2f} s")
                t_multi.set(f"{tn:.2f} s")
                t_speed.set(f"{t1 / tn:.2f}x")
                t_same.set("YES" if same else "NO")
                draw_chart(t1, tn)
            else:
                button.config(state="normal")
        root.after(50, poll)

    def start():
        try:
            n = count.get()
        except tk.TclError:
            n = 0
        if not 2 <= n <= 16:
            log("Threads must be a number from 2 to 16.")
            return
        button.config(state="disabled")
        for v in (t_single, t_multi, t_speed, t_same):
            v.set("-")
        chart.delete("all")
        args = (url.get().strip(), out.get().strip(), n)

        def job():
            try:
                r = compare(*args, log=lambda m: messages.put(("log", m)),
                            on_progress=lambda f: messages.put(("progress", f)),
                            on_phase=lambda p: messages.put(("phase", p)))
                messages.put(("result", r))
                messages.put(("phase", "Finished"))
            except Exception as e:
                messages.put(("log", f"Error: {e}"))
                messages.put(("phase", "Error"))
            messages.put(("done", None))

        threading.Thread(target=job, daemon=True).start()

    button.config(command=start)
    poll()
    if os.environ.get("DOWNLOADER_AUTOSTART"):      # used only for taking screenshots
        root.after(500, start)
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description="Multithreaded file downloader")
    parser.add_argument("url", nargs="?")
    parser.add_argument("-o", "--output", default="downloaded.bin")
    parser.add_argument("-t", "--threads", type=int, default=8)
    args = parser.parse_args()
    if args.url:
        try:
            compare(args.url, args.output, args.threads, print)
        except Exception as e:
            raise SystemExit(f"Error: {e}")
    else:
        run_gui()


if __name__ == "__main__":
    main()
