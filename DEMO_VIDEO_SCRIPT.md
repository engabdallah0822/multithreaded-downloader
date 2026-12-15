# Demo video script (max 3 minutes, aim for 2:30)

Record with Windows Game Bar (Win+G) or OBS. Show the screen and speak.

| Time | Do | Say |
|---|---|---|
| 0:00 | Show the folder with downloader.py and test_server.py | "This is our multithreaded file downloader for the Operating Systems course. Team [number]." |
| 0:15 | Start `python test_server.py` in a terminal | "This test server limits each connection to 2 MB/s, like a server with a per-connection limit." |
| 0:30 | Start `python downloader.py`, point at the window | "The window has settings, a progress bar for each thread, a result panel and a log." |
| 0:45 | Keep 8 threads, press Download and compare | "First, one thread downloads the whole file. This is one process with a single thread of execution." |
| 1:15 | Wait for the second phase (8 progress bars) | "Now eight threads download eight different byte ranges at the same time. The work is I/O-bound, so threads waiting for the network let others run." |
| 1:40 | Point at the result cards and chart | "Single thread about 10 seconds, eight threads about 1.3 seconds, speedup about 7.8 times. The SHA-256 check says the files are identical." |
| 2:00 | Change threads to 16, run again | "With 16 threads it is even faster here, because each connection is limited." |
| 2:30 | Show the code: download_part, join, merge | "Each thread downloads its own range into its own file. join() waits for all threads, then we merge in order." |
| 2:50 | End | "Thank you." |

Tip: run it once before recording so the 20 MB test file already exists. Stay under 3:00.
