"""Launch a disposable loopback vault and run the Chromium workflow."""

import io
import logging
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from PIL import Image
from pypdf import PdfWriter

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = Path(__file__).with_name("workflow.cjs")


def fixtures(directory):
    image = Image.new("RGB", (40, 30), "blue")
    image.save(directory / "Photo.jpg")
    image.save(directory / "Scan.png")
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(directory / "Report.pdf")


def run(directory):
    key = directory / "vault.key"
    key.write_bytes(secrets.token_bytes(32))
    fixtures(directory)
    os.environ.update(
        CLOUDVAULT_ENV="local",
        CLOUDVAULT_KEY_PATH=str(key),
        CLOUDVAULT_DB_PATH=str(directory / "vault.sqlite3"),
        CLOUDVAULT_DOCUMENT_DIR=str(directory / "objects"),
        AWS_EC2_METADATA_DISABLED="true",
    )
    os.environ.pop("CLOUDVAULT_ORIGIN", None)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, check=True)

    log = io.StringIO()
    logging.basicConfig(stream=log, level=logging.INFO)
    config = uvicorn.Config("app.main:app", log_config=None)
    server = uvicorn.Server(config)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started:
                if not worker.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError("Local vault failed to start")
                time.sleep(0.05)
            subprocess.run(
                ["node", WORKFLOW, origin, directory],
                cwd=ROOT,
                check=True,
                timeout=120,
            )
        finally:
            server.should_exit = True
            worker.join(timeout=10)
            if worker.is_alive():
                raise RuntimeError("Local vault failed to stop")

    output = log.getvalue()
    if "POST /api/v1/credentials" not in output or "GET /api/v1/documents" not in output:
        raise AssertionError("Expected access logs were missing")
    for marker in ("FictionalLoginOnly", "BrowserVaultOnly", "BrowserSearchOnly", "Photo.jpg"):
        if marker in output:
            raise AssertionError("Private test data appeared in server logs")
    if any((directory / "objects").iterdir()):
        raise AssertionError("Deleted documents left objects behind")
    print("PASS access log redaction and encrypted object cleanup")


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="cloudvault-browser-") as temp:
        run(Path(temp))
