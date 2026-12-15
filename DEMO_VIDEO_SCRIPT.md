# Demo video script (max 3 minutes, aim for 2:30)

Record with Windows Game Bar (Win+G) or OBS. Show the screen and speak. Only ONE window is needed.

| Time | Do | Say |
|---|---|---|
| 0:00 | Show the folder with downloader.py | "This is our multithreaded file downloader for the Operating Systems course, ECU." |
| 0:15 | Run `python downloader.py`, point at the window | "The program has a built-in demo server. Here we choose Demo 1, where every connection is limited to 2 megabytes per second." |
| 0:35 | Keep 8 threads, press Download and compare | "First, one thread downloads the whole file. This is one process with one thread of execution." |
| 1:05 | Wait for step 2 (8 progress bars) | "Now eight threads download eight different byte ranges at the same time. The work is I/O-bound, so when one thread waits for the network, others run." |
| 1:30 | Point at the result cards and chart | "One thread took about 10 seconds, eight threads about 1.3 seconds, a speedup of about 7.8 times. The SHA-256 check says the files are identical." |
| 1:50 | Choose Demo 2 (no speed limit), run again | "Without a speed limit, threads do not help, because the network is no longer the bottleneck." |
| 2:15 | Choose Demo 4, run | "Here each connection drops once. The program retries the part automatically and the file is still correct." |
| 2:40 | Show the code: download_part, join, merge | "Each thread downloads its own range into its own file. join() waits for all threads, then we merge in order." |
| 2:55 | End | "Thank you." |

Tip: if the video is too long, skip Demo 2 and Demo 4. Stay under 3:00.
