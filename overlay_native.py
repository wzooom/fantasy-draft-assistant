"""Fallback overlay: a floating (always-on-top) native window showing /overlay, for when Chrome's
Document Picture-in-Picture is unavailable.

  pip install pywebview
  python overlay_native.py [--port 8000] [--width 500] [--height 660]
"""
from __future__ import annotations

import argparse


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--width", type=int, default=500)
    ap.add_argument("--height", type=int, default=660)
    args = ap.parse_args()
    try:
        import webview  # type: ignore
    except ImportError:
        raise SystemExit("pywebview is not installed: pip install pywebview")
    webview.create_window("Draft assistant", f"http://127.0.0.1:{args.port}/overlay?native=1",
                          width=args.width, height=args.height, on_top=True, resizable=True)
    webview.start()


if __name__ == "__main__":
    main()
