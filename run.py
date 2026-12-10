"""Local development and production WSGI entrypoint."""

from __future__ import annotations

import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    use_waitress = os.environ.get("USE_WAITRESS", "").strip().lower() in {"1", "true", "yes"}
    debug = os.environ.get("FLASK_DEBUG", "").strip().lower() in {"1", "true", "yes"}

    if use_waitress:
        from waitress import serve

        threads = int(os.environ.get("THREADS", "8"))
        print(f"Serving {app.config['CLUB_NAME']} via Waitress on http://{host}:{port} (threads={threads})")
        serve(app, host=host, port=port, threads=threads)
    else:
        app.run(host=host, port=port, debug=debug, threaded=True)
