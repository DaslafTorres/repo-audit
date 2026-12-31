"""Modal deployment for the public web app.

The image copies ``src/`` and ``traces/`` but **not** ``scripts/``: the running
app can verify and consume invitation codes, never create them. Codes are minted
with the separate admin entrypoint in ``scripts/invites.py``.

One container is kept warm (``min_containers=1``, ``max_containers=1``) because
the plan store and the audit gate are in-process: the approval request and the
SSE stream must meet the same snapshot, and the free tier tolerates one audit at
a time.

Create the secret once:

    modal secret create repo-audit GROQ_API_KEY=... AUDIT_COOKIE_SECRET=...

Deploy:

    modal deploy deploy/modal_app.py
"""

from __future__ import annotations

from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[1]
VOLUME_NAME = "repo-audit-data"
MOUNT = "/data"

app = modal.App("repo-audit")
volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)

WEB_IMAGE = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "ca-certificates")
    .pip_install(
        "fastapi>=0.115",
        "uvicorn[standard]>=0.30",
        "pydantic>=2.7",
        "groq>=1.7.0",
        "python-dotenv>=1.2.4",
        "python-multipart>=0.0.9",
    )
    .env(
        {
            "PYTHONPATH": "/root/src",
            "AUDIT_DB_PATH": f"{MOUNT}/audit.db",
            "TRACE_DIR": f"{MOUNT}/runs",
            "CURATED_TRACE_DIR": "/root/traces",
            "AUDIT_COOKIE_SECURE": "1",
            "AUDIT_TRUST_PROXY": "1",
        }
    )
)

# The module is imported again inside the container, where the local checkout is
# absent. Only attach local directories when they exist on this machine; the
# built image already contains them.
if (ROOT / "src").is_dir():
    WEB_IMAGE = WEB_IMAGE.add_local_dir(str(ROOT / "src"), remote_path="/root/src")
if (ROOT / "traces").is_dir():
    WEB_IMAGE = WEB_IMAGE.add_local_dir(str(ROOT / "traces"), remote_path="/root/traces")


def _with_volume_sync(fastapi_app):
    """Reload the Volume before DB-backed API calls and commit after them.

    Modal Volumes are mounted from a snapshot: without ``reload()`` a warm
    container never sees invitation codes minted or revoked by the admin
    script in another container. Writes from the web container are committed
    after each request (including after an SSE stream ends) so the next reload
    cannot drop them.
    """

    from starlette.responses import StreamingResponse

    def needs_db(path: str) -> bool:
        return path.startswith("/api/") and not path.startswith(("/api/traces", "/api/config"))

    @fastapi_app.middleware("http")
    async def sync_volume(request, call_next):
        reload_db = needs_db(request.url.path)
        if reload_db:
            volume.reload()
        response = await call_next(request)
        if reload_db:
            if isinstance(response, StreamingResponse):
                original = response.body_iterator

                async def stream():
                    try:
                        async for chunk in original:
                            yield chunk
                    finally:
                        volume.commit()

                response.body_iterator = stream()
            else:
                volume.commit()
        return response

    return fastapi_app


@app.function(
    image=WEB_IMAGE,
    volumes={MOUNT: volume},
    secrets=[modal.Secret.from_name("repo-audit")],
    min_containers=1,
    max_containers=1,
    scaledown_window=300,
    timeout=300,
)
@modal.asgi_app()
def web():
    from repo_audit.main import app as fastapi_app

    return _with_volume_sync(fastapi_app)
