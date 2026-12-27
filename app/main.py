from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from app.eval import router as eval_router
from app.orders import router as orders_router
from app.database import engine, redis_client
from app.payments import router as payments_router
from app.riders import router as riders_router
from app.tracking import router as tracking_router
from app.support import router as support_router
from app.errors import (
    register_error_handlers,
    ERROR_RESPONSES
)
from app.ops import router as ops_router

app = FastAPI(
    title="Tomato Live",
    description="Intelligent order dispatch and live tracking backend",
    version="0.1.0",
    responses=ERROR_RESPONSES
)
register_error_handlers(app)
app.include_router(eval_router)
app.include_router(orders_router)
app.include_router(payments_router)
app.include_router(riders_router)
app.include_router(tracking_router)
app.include_router(support_router)
app.include_router(ops_router)

@app.get("/") #This is a decorator that tells FastAPI:Whenever someone sends an HTTP GET request to /, execute the function below it.
async def root():
    return {
        "service": "Tomato Live",
        "status": "running"
    }

@app.get("/health") #This is a decorator that tells FastAPI:Whenever someone sends an HTTP GET request to /health, execute the function below it.
async def health_check():
    health = {
        "postgresql" : "unavailable",
        "redis" : "unavailable"
    }

    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
            health["postgresql"] = "healthy"
    except Exception as e:
        print(f"PostgreSQL error: {type(e).__name__}: {e}", flush=True)

    try:
        await redis_client.ping()
        health["redis"] = "healthy"
    except Exception as e:
        pass

    is_healthy = all(value == "healthy" for value in health.values())

    return JSONResponse(
        status_code=200 if is_healthy else 503,
        content=health
    )