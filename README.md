# Multithreaded File Downloader

Operating Systems course project (Chapter 3), ECU. Downloads different parts of a file at the same time
with several threads, merges the parts into one file, and compares the time with a single-threaded download.

**Team members**

| Name | ID |
|---|---|
| Judy Hassan | 192400200 |
| Nereen Hassan | 192400763 |
| Martina Anwar | 192400721 |
| Abdelrahman Mohamed Nagi | 192400059 |
| Amir Sabry Ragab | 192400306 |
| Ahmed Ashraf Mohamed | 192400719 |
| Abdallah Ahmed | 192400802 |

Instructor: Dr. Fatma Sakr, TA: Reham Assem

## How to run (Windows or Linux)
1. Install Python 3.8 or newer (Windows: tick "Add python.exe to PATH").
2. Open a terminal in this folder and run: `python downloader.py`
3. Press **Download and compare**. A built-in demo server is already running, so the default link always works.

Nothing else is needed: no extra libraries and no second window.

Other things you can do in the window:
- Pick another **Example** from the list (see below), or paste any `http://` or `https://` link.
- Change the number of **Threads** (2 to 16).
- Press **Stop** to cancel a download.

Command line: `python downloader.py demo -t 8` or `python downloader.py https://example.com/file.zip -t 8`

## The demo examples
| Example | What it shows |
|---|---|
| Demo 1: slow connections (best example) | Each connection is limited to 2 MB/s, so more threads are faster (about 7.8x with 8 threads) |
| Demo 2: no speed limit | More threads do not help when the network is not the limit |
| Demo 3: server without range support | The program notices and uses 1 thread |
| Demo 4: unreliable connection | Each part loses its connection once, and the program retries automatically |

## Features
- Splits the file into N byte ranges (HTTP Range requests); one thread downloads each range into its own part file
- Merges the parts in order and checks the result with SHA-256
- Runs 1 thread first, then N threads, and shows both times, the speedup and a chart
- Cleans up the link you type (spaces, missing `https://`, GitHub, Dropbox and Google Drive share links), follows redirects, and works with servers that block scripts
- Falls back to 1 thread when the server has no range support or does not report the file size
- Retries a part up to 3 times when the connection drops, and explains errors in plain words
- Window with a progress bar for each thread, result cards, comparison chart, log, Stop button and scrolling
- Standard library only

## Screenshots
![Single thread](docs/screenshots/1-single-thread.png)
![Eight threads](docs/screenshots/2-multi-thread.png)
![Result](docs/screenshots/3-result.png)

More: [server without ranges](docs/screenshots/4-server-without-ranges.png), [automatic retry](docs/screenshots/5-automatic-retry.png)

## Files
| File | Purpose |
|---|---|
| `downloader.py` | The downloader, the built-in demo server and the window |
| `test_server.py` | Optional: runs the demo server on its own (port 8000) |
| `tests.py` | Automated tests: `python tests.py` (59 checks, about 2 minutes) |
| `report/` | Written report (Word and PDF) |
| `DEMO_VIDEO_SCRIPT.md` | Script for the demo video |
