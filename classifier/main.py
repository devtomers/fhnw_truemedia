"""HTTP-Service der Online-Zeitung 30Sekunden: klassifiziert Leserkommentare.

Aufgabe 1 (HTTP-Service) und Einstiegspunkt des Classifiers.

Endpoints:
    POST /classify   Kommentar klassifizieren, Antwort: comment, label, score
    GET  /metrics    Metriken für Prometheus (Aufgabe 3)
    GET  /healthz    Lebenszeichen für den Healthcheck von docker compose

Starten (im Container automatisch):
    uvicorn main:app --host 0.0.0.0 --port 8080

Zusammenspiel der Dateien:
    main.py     nimmt Requests an und gibt die Antwort zurück
    batcher.py  sammelt die Kommentare zu Microbatches (Aufgabe 2)
    model.py    klassifiziert einen Batch mit dem Zero-Shot-Modell
    metrics.py  definiert die Prometheus-Metriken (Aufgabe 3)
"""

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
    """Läuft einmal beim Start und einmal beim Beenden des Services."""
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
    """Erwarteter Inhalt des Requests. FastAPI prüft ihn automatisch:
    fehlt "comment" oder ist er leer bzw. länger als 2000 Zeichen, gibt es 422."""
    comment: str = Field(..., min_length=1, max_length=2000)


@app.get("/healthz")
def healthz():
    """Antwortet erst, wenn der Service läuft, also das Modell geladen ist."""
    return {"status": "ok"}


@app.post("/classify")
async def classify(comment_request: CommentRequest):
    """Reiht den Kommentar ins Microbatching ein und wartet, bis sein Batch klassifiziert ist."""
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
