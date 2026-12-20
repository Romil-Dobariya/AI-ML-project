"""Standalone Flask frontend server with streaming /api reverse proxy."""

import os
from pathlib import Path
from typing import Any
import urllib.error
import urllib.request

from flask import Flask, Response, jsonify, request, send_from_directory, stream_with_context

FRONTEND_DIR = Path(__file__).resolve().parent


def create_frontend_app(backend_url: str | None = None) -> Flask:
    """Serve frontend static assets and stream-proxy /api/* to the Flask backend."""
    app = Flask(__name__)
    target_backend = (backend_url or os.environ.get("BACKEND_URL", "http://127.0.0.1:8010")).rstrip("/")

    @app.after_request
    def no_cache_frontend(response: Response) -> Response:
        if not request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return response

    @app.get("/")
    def index() -> Any:
        return send_from_directory(str(FRONTEND_DIR), "index.html")

    @app.route(
        "/api",
        defaults={"subpath": ""},
        methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    )
    @app.route(
        "/api/<path:subpath>",
        methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    )
    def proxy_api(subpath: str) -> Any:
        path = f"/api/{subpath}" if subpath else "/api"
        if request.query_string:
            path = f"{path}?{request.query_string.decode('utf-8')}"
        url = f"{target_backend}{path}"

        req_headers = {}
        if request.headers.get("Content-Type"):
            req_headers["Content-Type"] = request.headers["Content-Type"]

        body = request.get_data() if request.method in ("POST", "PUT", "PATCH") else None
        req = urllib.request.Request(url, data=body, headers=req_headers, method=request.method)

        try:
            resp = urllib.request.urlopen(req, timeout=60)
            content_type = resp.headers.get("Content-Type", "")
            excluded = {"transfer-encoding", "connection", "content-encoding", "content-length"}
            headers = [(k, v) for k, v in resp.headers.items() if k.lower() not in excluded]

            if "text/event-stream" in content_type:
                @stream_with_context
                def generate_sse():
                    try:
                        while True:
                            line = resp.readline()
                            if not line:
                                break
                            yield line
                    finally:
                        resp.close()

                return Response(generate_sse(), status=resp.status, headers=headers)

            try:
                resp_body = resp.read()
                return Response(resp_body, status=resp.status, headers=headers)
            finally:
                resp.close()
        except urllib.error.HTTPError as err:
            return Response(err.read(), status=err.code, content_type="application/json")
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            return jsonify({"error": f"Backend unreachable at {target_backend}: {err}"}), 502

    @app.get("/<path:filename>")
    def static_files(filename: str) -> Any:
        return send_from_directory(str(FRONTEND_DIR), filename)

    return app


app = create_frontend_app()

if __name__ == "__main__":
    port = int(os.environ.get("FRONTEND_PORT", "5500"))
    app.run(host="127.0.0.1", port=port, debug=False)
