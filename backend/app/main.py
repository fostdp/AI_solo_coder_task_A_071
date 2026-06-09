from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from .routes.windfarm import router as windfarm_router, alert_manager
from .database import db, ping
import asyncio
import os
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_DIR = os.path.join(os.path.dirname(BASE_DIR), "frontend")

app = FastAPI(title="海上风电场海缆保护与船舶碰撞预警系统", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(windfarm_router)

app.mount("/static", StaticFiles(directory=os.path.join(FRONTEND_DIR, "static")), name="static")


@app.on_event("startup")
async def startup():
    ok = await ping()
    if ok:
        print(f"[{datetime.utcnow().isoformat()}] MongoDB连接成功")
    else:
        print(f"[{datetime.utcnow().isoformat()}] MongoDB连接失败")
    await alert_manager.start()
    print(f"[{datetime.utcnow().isoformat()}] SatcomBridge已启动")


@app.on_event("shutdown")
async def shutdown():
    await alert_manager.stop()
    print(f"[{datetime.utcnow().isoformat()}] SatcomBridge已停止")


@app.get("/")
async def root():
    return FileResponse(os.path.join(FRONTEND_DIR, "templates", "index.html"))


@app.get("/health")
async def health():
    ok = await ping()
    return {"status": "ok" if ok else "db_error", "timestamp": datetime.utcnow().isoformat()}
