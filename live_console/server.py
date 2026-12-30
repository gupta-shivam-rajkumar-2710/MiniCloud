"""Stateless Railway API gateway and demo hosting. No platform credential used."""
import asyncio
import hashlib
import json
import os
import re
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from .gateway import Input, RailClient, GatewayError, dispatch

SITE = Path(os.environ.get("MINICLOUD_SITE_DIR", "/site"))
BLOCKED = frozenset(x.strip() for x in os.environ.get("MINICLOUD_BLOCKED_PROJECTS","").split(",") if x.strip())
# Bounded process-local request budget. No persistent visitor records or token storage.
class RateBudget:
    def __init__(self):
        self.global_times=deque()
        self.buckets={}
    def allow(self,key,now):
        cutoff=now-60
        while self.global_times and self.global_times[0]<cutoff:self.global_times.popleft()
        if len(self.global_times)>=150:return False
        for k,q in list(self.buckets.items()):
            while q and q[0]<cutoff:q.popleft()
            if not q:self.buckets.pop(k,None)
        bucket=self.buckets.setdefault(key,deque())
        if len(bucket)>=24:return False
        bucket.append(now);self.global_times.append(now);return True

def create_app(site=SITE, transport=None, blocked=BLOCKED):
    budget=RateBudget()
    slots=asyncio.Semaphore(8)
    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(timeout=httpx.Timeout(15,connect=8),follow_redirects=False,trust_env=False,transport=transport,limits=httpx.Limits(max_connections=8,max_keepalive_connections=4)) as client:
            app.state.http=client
            yield
    app=FastAPI(title="MiniCloud live",docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
    @app.middleware("http")
    async def headers(request,call_next):
        response=await call_next(request)
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'"
        if request.url.path.startswith("/live-api"):
            response.headers["Cache-Control"]="no-store"
        return response
    @app.get("/health")
    async def health():
        return {"status":"ok","mode":"visitor-owned-railway","owner_credentials":False}
    @app.post("/live-api")
    async def handle(request:Request):
        # No CORS. Require a same-origin browser request and non-simple header.
        origin=request.headers.get("origin")
        host=request.headers.get("host","")
        forwarded=request.headers.get("x-forwarded-proto","https").split(",")[0].strip()
        if origin!=f"{forwarded}://{host}" and not (origin==f"https://{host}"):
            return JSONResponse({"error":"Same-origin request required."},403)
        token=request.headers.get("x-minicloud-project-token","")
        if not re.fullmatch(r"[A-Za-z0-9._~-]{16,512}",token):
            return JSONResponse({"error":"Enter a valid Railway project token."},401)
        key=hashlib.sha256(token.encode()).digest()
        if not budget.allow(key,time.monotonic()):
            return JSONResponse({"error":"Request limit reached; retry in one minute."},429)
        if slots.locked():
            return JSONResponse({"error":"Gateway is busy; try again shortly."},503)
        try:
            async def read_body():
                body=bytearray()
                async for chunk in request.stream():
                    if len(body)+len(chunk)>4096:raise GatewayError("Request too large.",413)
                    body.extend(chunk)
                return body
            body=await asyncio.wait_for(read_body(),timeout=5)
            try:
                data=Input.model_validate_json(body)
            except ValidationError:
                raise GatewayError("Invalid request fields.") from None
            async with slots:
                result=await asyncio.wait_for(dispatch(RailClient(token,request.app.state.http),data,blocked),timeout=35)
            return JSONResponse({"data":result})
        except GatewayError as e:
            return JSONResponse({"error":str(e)},e.status)
        except asyncio.TimeoutError:
            return JSONResponse({"error":"Railway request timed out. Check the provider before retrying any write."},504)
        except Exception:
            return JSONResponse({"error":"Unexpected provider response. No automatic retry was attempted."},502)
    app.mount("/",StaticFiles(directory=site,html=True),name="site")
    return app

if __name__=="__main__":
    import uvicorn
    uvicorn.run(create_app(),host="0.0.0.0",port=int(os.environ.get("PORT","8080")),access_log=False,proxy_headers=True,server_header=False,limit_concurrency=40,timeout_keep_alive=5)
