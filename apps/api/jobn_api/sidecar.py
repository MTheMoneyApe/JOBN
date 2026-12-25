import json
import socket
import sys
import threading

import uvicorn

from jobn_api.config import Settings
from jobn_api.main import _resolve_desktop_token, create_app


def _watch_stdin_eof(server: uvicorn.Server) -> None:
    stream = getattr(sys.stdin, "buffer", sys.stdin)
    try:
        while True:
            chunk = stream.read(1)
            if not chunk:
                break
    except (OSError, ValueError):
        pass
    server.should_exit = True


def _emit_ready(port: int) -> None:
    sys.stdout.write(json.dumps({"event": "ready", "port": port}) + "\n")
    sys.stdout.flush()


def main() -> int:
    app_settings = Settings(mode="desktop")
    _resolve_desktop_token(app_settings)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        port = sock.getsockname()[1]

        app = create_app(app_settings, on_ready=lambda: _emit_ready(port))
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
        )
        server = uvicorn.Server(config)

        watcher = threading.Thread(
            target=_watch_stdin_eof,
            args=(server,),
            name="jobn-sidecar-stdin-watcher",
            daemon=True,
        )
        watcher.start()

        try:
            server.run(sockets=[sock])
        finally:
            app.state.storage.lock()
    finally:
        sock.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
