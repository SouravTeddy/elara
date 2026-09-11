from __future__ import annotations
import os

import httpx
from supabase import create_client, Client, ClientOptions


def get_supabase_client() -> Client | None:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_KEY")
    if not url or not key:
        return None
    # HTTP/2 (supabase-py's default transport) intermittently hits
    # httpcore.RemoteProtocolError: ConnectionTerminated against Supabase's
    # gateway — a pooled/kept-alive HTTP/2 connection the server has
    # already dropped gets reused, and since this happens mid-request
    # before any response headers are sent, our own CORSMiddleware never
    # gets the chance to attach a CORS header to the resulting 500 either
    # — so real backend failures were surfacing in the browser as
    # confusing "blocked by CORS policy" errors, not the actual cause.
    # Forcing HTTP/1.1 avoids this whole class of error.
    httpx_client = httpx.Client(http2=False)
    return create_client(url, key, options=ClientOptions(httpx_client=httpx_client))
