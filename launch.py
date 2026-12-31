"""Launch one local Workbench with a free port and a persistent user store."""
import argparse
import os
from pathlib import Path
import sys
import webbrowser
from http.server import ThreadingHTTPServer

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "product_v05"))
from core import Catalog, load_preview
from server import handler


def main():
    parser = argparse.ArgumentParser()
    default = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "Brown" / "Workbench"
    parser.add_argument("--store", type=Path, default=default)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    store = Catalog(args.store)
    if not store.page("", {}, 0, 1)["total"]:
        load_preview(store, HERE / "product_v05/demo/previews.json")
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler(store)) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Brown Workbench v0.6: {url}\nData: {store.root.resolve()}\nCtrl+C to stop.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
