"""Prometheus-Metriken des Classifier-Services.

Aufgabe 3 (Prometheus-Metriken). Prometheus holt sie regelmässig unter GET /metrics ab.
Gesetzt werden sie in batcher.py (Batches, Zeiten, Labels) und main.py (Ablehnungen).

Counter    zählt nur aufwärts, z.B. klassifizierte Kommentare
Gauge      aktueller Wert, kann steigen und fallen, z.B. Queue-Grösse
Histogram  sortiert Messwerte in Stufen (Buckets), daraus berechnet Grafana z.B. das p95
"""

from prometheus_client import Counter, Gauge, Histogram

COMMENTS_CLASSIFIED = Counter(
    "comments_classified_total",
    "Anzahl klassifizierter Kommentare",
)

BATCHES_PROCESSED = Counter(
    "batches_processed_total",
    "Anzahl verarbeiteter Microbatches",
)

COMMENTS_BY_LABEL = Counter(
    "comments_classified_by_label_total",
    "Anzahl Kommentare pro vorhergesagtem Label",
    ["label"],
)

# Zusätzlich zur Aufgabe: zeigt, ob der Service überlastet ist
COMMENTS_REJECTED = Counter(
    "comments_rejected_total",
    "Kommentare, die wegen voller Warteschlange abgelehnt wurden (HTTP 429)",
)

# Ein Batch hat 1 bis 8 Kommentare, darum ein Bucket pro möglicher Grösse
BATCH_SIZE = Histogram(
    "batch_size",
    "Anzahl Kommentare pro Microbatch",
    buckets=[1, 2, 3, 4, 5, 6, 7, 8],
)

# Wie lange das Modell für einen ganzen Batch rechnet
INFERENCE_DURATION = Histogram(
    "batch_inference_duration_seconds",
    "Dauer der Modell-Inference pro Batch",
    buckets=[0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32],
)

# Wie lange ein Kommentar in der Warteschlange liegt, bis sein Batch startet.
# Das Zeitfenster ist 0.2 s, unter Last kommt die Wartezeit auf den vorherigen Batch dazu.
WAIT_TIME = Histogram(
    "batch_wait_time_seconds",
    "Wartezeit eines Kommentars bis zum Start seines Batches",
    buckets=[0.01, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 1, 2, 5, 10, 30, 60],
)

QUEUE_SIZE = Gauge(
    "microbatch_queue_size",
    "Aktuelle Anzahl Kommentare in der Warteschlange",
)
