"""CLI entry: ``curioshelf-web`` / ``python -m curioshelf.web.server``."""

from __future__ import annotations

import argparse


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="CurioShelf web UI (REST + JS)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args(argv)

    try:
        import uvicorn
    except ImportError as exc:
        raise SystemExit(
            "uvicorn/fastapi required: pip install 'curioshelf[web]' "
            "or pip install fastapi uvicorn"
        ) from exc

    uvicorn.run(
        "curioshelf.web.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
