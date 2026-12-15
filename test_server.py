"""Optional stand-alone demo server (the window already has one built in).

Run:  python test_server.py       then use  http://127.0.0.1:8000/demo-limited.bin  in the downloader.
"""
import sys
import time

from downloader import DEMO_EXAMPLES, DemoServer

port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
server = DemoServer(port).start()
print("Demo server running. Links you can use (Ctrl+C to stop):")
for label, name in DEMO_EXAMPLES:
    print(f"  {server.url(name)}   {label}")
try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    pass
