"""Start the app: python -m backend [--port 8010]. It listens on this machine only."""

import argparse

from .app import app


def main():
    parser = argparse.ArgumentParser(description="Start the Knowledge Compass API and web app.")
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()
    print(f"Knowledge Compass: http://127.0.0.1:{args.port}")
    app.run(host="127.0.0.1", port=args.port, threaded=True)


if __name__ == "__main__":
    main()
