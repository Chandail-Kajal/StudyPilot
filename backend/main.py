import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from database import init_db
from ai_provider import request_ai_api_key


init_db()

from routers.api import router as api_router
from routers.system import router as system_router


app = FastAPI(title="StudyPilot API", version="1.0.0")


@app.middleware("http")
async def attach_ai_api_key_context(request: Request, call_next):
    hdr_key = (request.headers.get("x-ai-api-key") or "").strip() or None
    ctx_token = request_ai_api_key.set(hdr_key)
    try:
        return await call_next(request)
    finally:
        request_ai_api_key.reset(ctx_token)


app.include_router(system_router)
app.include_router(api_router)

static_dir = os.path.join(os.path.dirname(__file__), "static")
for directory in ("videos", "audio", "uploads"):
    os.makedirs(os.path.join(static_dir, directory), exist_ok=True)

app.mount("/static", StaticFiles(directory=static_dir), name="static")
frontend_origins = [
    origin.strip().rstrip("/")
    for origin in os.getenv(
        "FRONTEND_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
    ).split(",")
    if origin.strip()
]
frontend_origins = [
    origin if origin.startswith(("http://", "https://")) else f"https://{origin}"
    for origin in frontend_origins
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=frontend_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
