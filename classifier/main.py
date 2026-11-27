"""HTTP-Service der Online-Zeitung 30Sekunden: klassifiziert Leserkommentare."""

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from prometheus_client import make_asgi_app
from pydantic import BaseModel, Field

import batcher
import metrics
import model


@asynccontextmanager
async def lifespan(app):
    # Beim Start: Modell laden und die Batch-Schleife starten
    model.load_model()
    background_task = batcher.start()
    yield
    # Beim Beenden: Batch-Schleife stoppen
    background_task.cancel()


app = FastAPI(title="30Sekunden Kommentar-Classifier", lifespan=lifespan)

# prometheus_client bringt eine fertige kleine App für /metrics mit
app.mount("/metrics", make_asgi_app())


class CommentRequest(BaseModel):
    comment: str = Field(..., min_length=1, max_length=2000)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/classify")
async def classify(comment_request: CommentRequest):
    try:
        result = await batcher.enqueue_comment(comment_request.comment)
    except asyncio.QueueFull:
        # Lieber früh ablehnen, als die Warteschlange endlos wachsen zu lassen
        metrics.COMMENTS_REJECTED.inc()
        raise HTTPException(
            status_code=429,
            detail="Zu viele Kommentare gleichzeitig, bitte später nochmals versuchen.",
        )

    return {
        "comment": comment_request.comment,
        "label": result["label"],
        "score": result["score"],
    }
