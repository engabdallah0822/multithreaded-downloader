# Multithreaded File Downloader

Operating Systems course project (Chapter 3). Downloads different parts of a file at the same time
with several threads, merges the parts into one file, and compares the time with a single-threaded download.

**Team members:**

| Name | ID |
|---|---|
| Judy Hassan | 192400200 |
| Nereen Hassan | 192400763 |
| Martina Anwar | 192400721 |
| Abdelrahman Mohamed Nagi | 192400059 |
| Amir Sabry Ragab | 192400306 |
| Ahmed Ashraf Mohamed | 192400719 |
| Abdallah Ahmed | 192400802 |

## Features
- Splits the file into N byte ranges (HTTP Range requests) and downloads them with N threads
- Merges the parts in order and checks the result with SHA-256
- Runs one thread first, then N threads, and shows both times and the speedup
- Window (GUI) with a progress bar for each thread, result cards and a comparison chart
- Falls back to one thread if the server does not support ranges
- Standard library only (Python 3.8 or newer)

## How to run (Windows or Linux)
1. Install Python 3 (Windows: tick "Add python.exe to PATH").
2. Open a terminal in this folder and start the test server (limits each connection to 2 MB/s):
   `python test_server.py`
3. Open a second terminal in the same folder and start the window:
   `python downloader.py`
4. Press **Download and compare**.

Command-line mode: `python downloader.py http://127.0.0.1:8000/testfile.bin -t 8`

You can also paste any direct file link that supports Range requests.

## Screenshots
![Single thread](docs/screenshots/1-single-thread.png)
![Multithreaded](docs/screenshots/2-multi-thread.png)
![Result](docs/screenshots/3-result.png)

## Report
See the `report` folder.

## Files
| File | Purpose |
|---|---|
| `downloader.py` | The downloader and the window |
| `test_server.py` | Local test server with a speed limit per connection |
| `report/` | Written report |
