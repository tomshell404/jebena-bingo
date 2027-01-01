"""
Lightweight Ethiopian Receipt Relay for Render-hosted Jebena Bingo.
Run this on any PC or VPS inside Ethiopia (e.g. behind cloudflared tunnel)
so Render can fetch TeleBirr & CBE Birr receipts through an Ethiopian IP.

Usage:
  set RECEIPT_RELAY_SECRET=my-secret-key
  python receipt_relay.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
from urllib.parse import urlparse

from fastapi import FastAPI, Header, HTTPException, Query, Response
import uvicorn

app = FastAPI(title="Jebena Receipt Relay")

RELAY_SECRET = os.getenv("RECEIPT_RELAY_SECRET", "").strip()
ALLOWED_HOSTS = {
    "transactioninfo.ethiotelecom.et",
    "cbepay1.cbe.com.et",
}
CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/fetch")
def fetch_receipt(
    url: str = Query(...),
    x_relay_secret: str = Header(default=""),
):
    if RELAY_SECRET and x_relay_secret != RELAY_SECRET:
        raise HTTPException(status_code=403, detail="Invalid relay secret")

    parsed = urlparse(url.strip())
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if parsed.scheme not in ("http", "https") or host not in ALLOWED_HOSTS:
        raise HTTPException(status_code=400, detail="URL host not in allowlist")

    curl_bin = shutil.which("curl") or shutil.which("curl.exe")
    if not curl_bin:
        raise HTTPException(status_code=500, detail="curl not installed")

    try:
        out = subprocess.check_output(
            [
                curl_bin,
                "-sSL",
                "-m",
                "20",
                "--connect-timeout",
                "10",
                "-A",
                CHROME_UA,
                "-H",
                "Accept: text/html,application/xhtml+xml,application/pdf,*/*;q=0.9",
                "-H",
                "Accept-Language: en-US,en;q=0.9",
                url.strip(),
            ],
            timeout=24,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Upstream fetch failed: {exc}")

    media_type = "application/pdf" if out[:4] == b"%PDF" else "text/html; charset=utf-8"
    return Response(content=out, media_type=media_type)


if __name__ == "__main__":
    port = int(os.getenv("RELAY_PORT", "8787"))
    uvicorn.run(app, host="127.0.0.1", port=port)
