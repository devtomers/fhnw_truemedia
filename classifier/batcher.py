"""Microbatching: Kommentare kurz sammeln und gemeinsam klassifizieren.

Ein Batch wird verarbeitet, sobald eine der beiden Bedingungen erfüllt ist:
1. Das Zeitfenster (BATCH_WINDOW_MS) ist abgelaufen.
2. Die maximale Batch-Grösse (MAX_BATCH_SIZE) ist erreicht.

Aufgabe 2 (Microbatching). Ablauf:
    enqueue_comment   Request legt seinen Kommentar in die Warteschlange und wartet
    collect_batch     sammelt Kommentare, bis Zeitfenster oder Batch-Grösse erreicht ist
    process_batch     klassifiziert den Batch und gibt jedem Request sein Ergebnis
    run_batches       wiederholt Sammeln und Verarbeiten, solange der Service läuft
"""

import asyncio
import os
import time

import metrics
import model

# Einstellungen, änderbar in docker-compose.yml
BATCH_WINDOW_MS = int(os.getenv("BATCH_WINDOW_MS", "200"))  # Zeitfenster in Millisekunden
MAX_BATCH_SIZE = int(os.getenv("MAX_BATCH_SIZE", "8"))      # maximale Anzahl Kommentare pro Batch
MAX_QUEUE_SIZE = int(os.getenv("MAX_QUEUE_SIZE", "16"))     # Plätze in der Warteschlange, danach 429

# Die Warteschlange enthält pro Kommentar ein Tupel:
# (comment, future, arrival_time)
# Über das Future bekommt der wartende Request später sein Ergebnis.
queue = None


def start():
    """Erstellt die Warteschlange und startet die Schleife, die Batches verarbeitet."""
    global queue
    queue = asyncio.Queue(maxsize=MAX_QUEUE_SIZE)
    # Die Queue-Grösse wird bei jedem Abruf von /metrics direkt aus der Warteschlange gelesen
    metrics.QUEUE_SIZE.set_function(queue.qsize)
    return asyncio.create_task(run_batches())


async def enqueue_comment(comment):
    """Legt einen Kommentar in die Warteschlange und wartet auf sein Ergebnis.

    Ist die Warteschlange voll, wird asyncio.QueueFull ausgelöst
    (die API antwortet dann mit 429 Too Many Requests).
    """
    future = asyncio.get_running_loop().create_future()
    queue.put_nowait((comment, future, time.perf_counter()))
    return await future


async def collect_batch():
    """Wartet auf den ersten Kommentar und sammelt dann weitere,
    bis das Zeitfenster abgelaufen oder der Batch voll ist."""
    first = await queue.get()
    batch = [first]
    deadline = time.perf_counter() + BATCH_WINDOW_MS / 1000

    while len(batch) < MAX_BATCH_SIZE:
        remaining = deadline - time.perf_counter()
        if remaining <= 0:
            break  # Zeitfenster abgelaufen
        try:
            item = await asyncio.wait_for(queue.get(), timeout=remaining)
        except asyncio.TimeoutError:
            break  # In der Restzeit kam kein weiterer Kommentar
        batch.append(item)

    return batch


async def process_batch(batch):
    """Klassifiziert alle Kommentare eines Batches gemeinsam und verteilt die Ergebnisse."""
    comments = []
    for comment, future, arrival_time in batch:
        comments.append(comment)

    # Wartezeit = vom Eintreffen des Kommentars bis zum Start seines Batches
    start_time = time.perf_counter()
    for comment, future, arrival_time in batch:
        metrics.WAIT_TIME.observe(start_time - arrival_time)

    try:
        # Das Modell rechnet in einem eigenen Thread. So kann der Server
        # in der Zwischenzeit weitere Kommentare annehmen und einreihen.
        results = await asyncio.to_thread(model.classify, comments)
    except Exception as error:
        # Wenn das Modell scheitert, bekommen alle Requests im Batch den Fehler
        for comment, future, arrival_time in batch:
            if not future.done():
                future.set_exception(error)
        return

    # Metriken für den fertigen Batch
    metrics.INFERENCE_DURATION.observe(time.perf_counter() - start_time)
    metrics.BATCH_SIZE.observe(len(batch))
    metrics.BATCHES_PROCESSED.inc()
    metrics.COMMENTS_CLASSIFIED.inc(len(batch))

    # Jeder wartende Request bekommt sein Ergebnis (gleiche Reihenfolge wie im Batch)
    for item, result in zip(batch, results):
        future = item[1]
        metrics.COMMENTS_BY_LABEL.labels(label=result["label"]).inc()
        # done() ist True, wenn der Client inzwischen abgebrochen hat
        if not future.done():
            future.set_result(result)


async def run_batches():
    """Läuft im Hintergrund, solange der Service läuft."""
    while True:
        batch = await collect_batch()
        await process_batch(batch)
