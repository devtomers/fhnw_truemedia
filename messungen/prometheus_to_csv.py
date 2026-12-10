"""Wandelt den Prometheus-Export (JSON) in eine CSV-Tabelle für einen Zeitraum um.

Eine Zeile pro Abfrage durch Prometheus (alle 5 s), eine Spalte pro Metrik.
Die Histogramm-Stufen (Buckets) sind nur im JSON enthalten, in der CSV stehen Summe und Anzahl.

Aufruf:
    python prometheus_to_csv.py prometheus_export.json VON BIS ziel.csv
    z.B. python prometheus_to_csv.py prometheus_export.json 16:27:30 16:31:30 konstant_ueberlast.csv
"""

import csv
import datetime
import json
import sys

export_file, start_time, end_time, target_file = sys.argv[1:5]

COLUMNS = [
    "comments_classified_total",
    "batches_processed_total",
    "batch_size_sum",
    "batch_size_count",
    "batch_inference_duration_seconds_sum",
    "batch_inference_duration_seconds_count",
    "batch_wait_time_seconds_sum",
    "batch_wait_time_seconds_count",
    "microbatch_queue_size",
    "comments_rejected_total",
    "process_cpu_seconds_total",
]

with open(export_file) as f:
    export = json.load(f)


def local_time(timestamp):
    """Wandelt einen Unix-Zeitstempel in die lokale Zeit um."""
    return datetime.datetime.fromtimestamp(timestamp).astimezone()


# Alle Werte einsammeln: {Spaltenname: {Zeitstempel: Wert}}
series = {}
for result in export["data"]["result"]:
    metric = result["metric"]
    name = metric["__name__"]
    if name in COLUMNS:
        column = name
    elif name == "comments_classified_by_label_total":
        # Eine Spalte pro Label
        column = "label_" + metric["label"]
    else:
        continue
    series[column] = {round(float(t)): float(v) for t, v in result["values"]}

label_columns = sorted(c for c in series if c.startswith("label_"))
all_columns = COLUMNS + label_columns

# Zeitpunkte im gewünschten Zeitraum
timestamps = sorted(t for t in series["comments_classified_total"]
                    if start_time <= local_time(t).strftime("%H:%M:%S") <= end_time)

with open(target_file, "w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["zeit", "sekunden"] + all_columns)
    for t in timestamps:
        row = [local_time(t).isoformat(timespec="seconds"), t - timestamps[0]]
        for column in all_columns:
            value = series.get(column, {}).get(t)
            row.append("" if value is None else f"{value:g}")
        writer.writerow(row)

print(f"{target_file}: {len(timestamps)} Zeilen, {len(all_columns)} Metriken, "
      f"{local_time(timestamps[0]):%H:%M:%S} bis {local_time(timestamps[-1]):%H:%M:%S}")
