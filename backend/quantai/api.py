from pathlib import Path
import hmac
from fastapi import FastAPI, HTTPException, Header, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from .config import Config
from .store import Store
from .market import FRAMES

def create_app(cfg=None):
    cfg=cfg or Config();store=Store(cfg)
    app=FastAPI(title="QuantAI portfolio manager",docs_url=None,redoc_url=None,openapi_url=None)
    @app.get("/api/health")
    def health():return {"status":"ok","execution":"paper","source":cfg.source,"live_order_endpoint":False}
    def authorize(request,authorization):
        if cfg.api_token:
            if not authorization or not hmac.compare_digest(authorization,"Bearer "+cfg.api_token):raise HTTPException(401,"Access token required")
        elif request.client.host not in {"127.0.0.1","::1","testclient"}:
            raise HTTPException(403,"Remote access requires server token")
    @app.get("/api/state")
    def state(request:Request,authorization:str|None=Header(None)):
        authorize(request,authorization);return store.snapshot()
    @app.get("/api/candles/{symbol}")
    def candles(symbol:str,request:Request,frame:str="5m",authorization:str|None=Header(None)):
        authorize(request,authorization)
        if symbol not in cfg.symbols or frame not in FRAMES:raise HTTPException(400,"Unsupported symbol/timeframe")
        return store.bars(symbol,frame)
    class Control(BaseModel):
        paused:bool
    @app.post("/api/control")
    def control(body:Control,request:Request,authorization:str|None=Header(None)):
        authorize(request,authorization)
        with store.tx() as c:store.set(c,"paused",str(body.paused).lower())
        return {"paused":body.paused,"mode":"paper"}
    app.mount("/",StaticFiles(directory=Path(__file__).resolve().parents[2]/"frontend",html=True),name="frontend")
    return app
app=create_app()
