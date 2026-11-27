"""Frozen-backend entry point used by the macOS app bundle."""

from airshare.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
