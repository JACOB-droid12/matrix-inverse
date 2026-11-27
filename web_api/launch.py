"""Start a local browser workspace, or reopen an already-running instance."""
import argparse
import socket
import threading
import time
import urllib.request
import json
import webbrowser
import multiprocessing

def is_workspace(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=.5) as response:
            return json.load(response).get("format") == "matrix-inverse-web"
    except (OSError, ValueError):
        return False

def main():
    parser = argparse.ArgumentParser(description="Matrix Inverse local web workspace")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    for port in range(args.port, args.port+16):
        if is_workspace(port):
            print(f"Matrix Inverse is already running at http://127.0.0.1:{port}")
            if not args.no_browser:
                webbrowser.open(f"http://127.0.0.1:{port}")
            return
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
        break
    else:
        raise SystemExit("No free local port found. Close an older workspace and try again.")
    if not args.no_browser:
        def open_ready():
            for _ in range(100):
                if is_workspace(port):
                    webbrowser.open(f"http://127.0.0.1:{port}")
                    return
                time.sleep(.1)
        threading.Thread(target=open_ready, daemon=True).start()
    print(f"Open http://127.0.0.1:{port} — press Ctrl+C here to stop the service.")
    import uvicorn
    uvicorn.run("web_api.app:app", host="127.0.0.1", port=port, log_level="warning")

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
