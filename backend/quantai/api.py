from pathlib import Path
import hmac,time,threading,re
from fastapi import FastAPI, HTTPException, Header, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from .config import Config
from .store import Store
from .market import FRAMES
from .research import run_archived
from .strategies import VERSIONS,annotations
from .market import Candle,dec
from . import intelligence,validation,ml_research,learning,paper_loss_mode

def create_app(cfg=None):
    cfg=cfg or Config();store=Store(cfg)
    research_lock=threading.Lock()
    app=FastAPI(title="QuantAI portfolio manager",docs_url=None,redoc_url=None,openapi_url=None)
    @app.middleware("http")
    async def secure_headers(request,call_next):
        response=await call_next(request)
        response.headers.update({"X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Referrer-Policy":"no-referrer","Content-Security-Policy":"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'","Cache-Control":"no-store"})
        return response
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
        if frame not in FRAMES or not re.fullmatch(r"B-[A-Z0-9]+_USDT",symbol):raise HTTPException(400,"Unsupported symbol/timeframe")
        if symbol not in cfg.symbols:
            with store.tx() as c:
                if not c.execute("SELECT 1 FROM instruments WHERE symbol=?",(symbol,)).fetchone():raise HTTPException(400,"Unknown symbol")
        return store.bars(symbol,frame)
    class Control(BaseModel):
        paused:bool
    @app.post("/api/control")
    def control(body:Control,request:Request,authorization:str|None=Header(None)):
        authorize(request,authorization)
        with store.tx() as c:
            from .engine import MAX_DRAWDOWN
            from decimal import Decimal
            summary=store.summary(c)
            if not body.paused and Decimal(summary["equity"])<=0:
                raise HTTPException(409,"Insufficient virtual capital")
            if not body.paused and not paper_loss_mode.bypassed(c,cfg) and Decimal(summary["drawdown"])>=MAX_DRAWDOWN:
                raise HTTPException(409,"Drawdown protection active. Start a separate paper experiment; prior results are preserved.")
            store.set(c,"paused",str(body.paused).lower())
        return {"paused":body.paused,"mode":"paper"}
    class ResearchLossMode(BaseModel):
        bypass:bool
    @app.post("/api/paper-research/loss-mode")
    def research_loss_mode(body:ResearchLossMode,request:Request,authorization:str|None=Header(None)):
        authorize(request,authorization)
        try:return paper_loss_mode.change(store,body.bypass,int(time.time()))
        except ValueError as exc:raise HTTPException(409,str(exc))
    @app.get("/api/learning")
    def learning_status(request:Request,authorization:str|None=Header(None)):
        authorize(request,authorization);return learning.status(store)
    @app.get("/api/ml-research")
    def ml_research_catalog(request:Request,authorization:str|None=Header(None)):
        authorize(request,authorization);return ml_research.catalog()
    @app.get("/api/research")
    def research(request:Request,authorization:str|None=Header(None)):
        authorize(request,authorization);return {"versions":VERSIONS,"reports":store.reports(),"running":research_lock.locked(),"active":cfg.strategy}
    @app.post("/api/research/run")
    def research_run(request:Request,authorization:str|None=Header(None)):
        authorize(request,authorization)
        if not research_lock.acquire(blocking=False):raise HTTPException(409,"Research already running")
        try:return run_archived(store)
        except ValueError as exc:raise HTTPException(422,str(exc))
        finally:research_lock.release()
    @app.get("/api/annotations/{symbol}")
    def annotation(symbol:str,request:Request,authorization:str|None=Header(None)):
        authorize(request,authorization)
        raw=candles(symbol,request,"5m",authorization)["data"]
        return annotations([Candle(b["ts"],*(dec(b[k]) for k in ("open","high","low","close","volume"))) for b in raw])
    @app.get("/api/intelligence")
    def sources(request:Request,authorization:str|None=Header(None)):
        authorize(request,authorization);return intelligence.report(store)
    @app.get("/api/validation")
    def validation_status(request:Request,authorization:str|None=Header(None)):
        authorize(request,authorization);return validation.report(store)
    @app.post("/api/validation/start")
    def validation_start(request:Request,authorization:str|None=Header(None)):
        authorize(request,authorization)
        try:return validation.start(store)
        except ValueError as exc:raise HTTPException(409,str(exc))
    app.mount("/",StaticFiles(directory=Path(__file__).resolve().parents[2]/"frontend",html=True),name="frontend")
    return app
app=create_app()
