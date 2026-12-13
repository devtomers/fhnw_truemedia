# fhnw_truemedia

Projektarbeit CAS AI Operations, Modul NLP Operations, FHNW.

Die fiktive Online-Zeitung *30Sekunden* (Truemedia) will Leserkommentare automatisch einordnen.
Der Service klassifiziert Kommentare per Zero-Shot (`facebook/bart-large-mnli`), bündelt Requests
per Microbatching und liefert Metriken an Prometheus und Grafana.

**Inhalt:** [Starten](#starten) · [Testen](#testen) · [Aufbau](#aufbau) · [Labels](#labels) ·
[Microbatching](#microbatching) · [Metriken](#metriken) · [Ergebnisse](#ergebnisse-der-lasttests) · [Fazit](#fazit-was-die-versuche-zeigen) ·
[Hilfsmittel](#hilfsmittel)

## Starten

Voraussetzung: Docker mit Docker Compose.

```bash
docker compose up --build -d
```

Der erste Build lädt das Modell (ca. 1.6 GB) und dauert einige Minuten, danach braucht der Classifier
rund eine Minute bis `healthy`.

| Dienst | Adresse |
|---|---|
| Classifier | http://localhost:8080 |
| Prometheus | http://localhost:9090 |
| Grafana (admin / admin) | http://localhost:3000 – Dashboard ist die Startseite |

Die Ports sind nur auf `localhost` offen. Belegte Ports lassen sich ändern, z.B.
`GRAFANA_PORT=3001 docker compose up -d` (ebenso `CLASSIFIER_PORT`, `PROMETHEUS_PORT`).

Stoppen: `docker compose down`. Prometheus speichert nur im Container, also vorher exportieren:

```bash
curl -sS -G http://localhost:9090/api/v1/query \
  --data-urlencode 'query={job="classifier"}[3h]' -o export.json
```

## Testen

```bash
# Kommentar klassifizieren
curl -s -X POST http://localhost:8080/classify -H "Content-Type: application/json" \
  -d '{"comment": "Ich habe den Artikel nicht gelesen, aber ich bin trotzdem dagegen."}'
# → {"comment": "...", "label": "...", "score": 0.xx}

# Metriken
curl -s http://localhost:8080/metrics/
```

Lasttests mit k6, Ergebnis im Grafana-Dashboard:

| Befehl | Last | Dauer |
|---|---|---|
| `docker compose --profile load run --rm k6` | steigend 0.5 → 1 → 2 pro s | ca. 4 min |
| `docker compose --profile load run --rm -e RATE=5 k6 run /scripts/constant_rate.js` | konstant 0.5 pro s | ca. 2 min |
| `docker compose --profile load run --rm -e RATE=15 k6 run /scripts/constant_rate.js` | konstant 1.5 pro s | ca. 2 min |

`RATE` = Kommentare pro 10 s. Steigende Last zeigt das Kippen in die Überlast, konstante Last einen
stabilen Zustand, in dem sich Durchsatz und Antwortzeit sauber messen lassen.

**Vergleich ohne Batching:** Die Variable muss für beide Befehle gelten, sonst startet `compose run`
den Classifier vor dem Lauf wieder mit dem Standardwert 8.

```bash
export MAX_BATCH_SIZE=1
docker compose up -d classifier-service
docker compose --profile load run --rm -e RATE=15 k6 run /scripts/constant_rate.js
unset MAX_BATCH_SIZE && docker compose up -d classifier-service   # zurück auf 8
```

## Aufbau

```
classifier/
  main.py            FastAPI: POST /classify, GET /metrics, GET /healthz
  batcher.py         Microbatching
  model.py           Zero-Shot-Modell und Labels
  metrics.py         Prometheus-Metriken
  Dockerfile         Modell wird beim Build ins Image geladen
  requirements.txt   Python-Pakete mit festen Versionen
prometheus/prometheus.yml          holt alle 5 s die Metriken
grafana/provisioning/              Datenquelle und Dashboard automatisch eingerichtet
grafana/dashboards/truemedia.json  das Dashboard
k6/loadtest.js, constant_rate.js   Lasttests (steigend / konstant)
k6/comments.js                     19 Beispielkommentare
docker-compose.yml                 classifier-service (2 CPU-Kerne), prometheus, grafana, k6 (nur mit --profile load)
labeltest/                         Label-Test mit 48 Testkommentaren und Einzelergebnissen
messungen/                         Rohdaten aller Lasttests
docs/                              Screenshots
```

## Labels

| Label | Satz, den das Modell prüft | Frage |
|---|---|---|
| freundlich | The writer is friendly and thankful. | Ton |
| aggressiv oder beleidigend | The writer insults someone. | Ton |
| Humor oder Ironie | The writer is joking or being sarcastic. | Ton |
| gut begründet | The writer argues with facts or reasons. | Qualität |
| ohne Argumente | The comment is just one or two words. | Qualität |
| Off-Topic | The writer talks about something personal or unrelated. | Relevanz |

Das Modell kennt nur Englisch: Intern prüft es die englischen Sätze, nach aussen erscheinen die deutschen Labels.

**Formulierung getestet** mit 36 deutschen Kommentaren (6 pro Label):

| Formulierung | Treffer |
|---|---|
| kurze Beschreibung („This is a humorous or ironic comment.“) | 39 % (erste 18) |
| deutsche Labels direkt | 28 % (erste 18) |
| ganze Sätze „The writer …“ (gewählt) | **72 %** |

Mit kurzen Beschreibungen landete fast alles bei „Humor oder Ironie“. Am schwächsten bleiben
„ohne Argumente“ und „Off-Topic“ (je 3/6), weil das Modell eher den Inhalt als die Länge beurteilt.

Nachprüfen mit den gewählten Labels (36 Kommentare + 12 sarkastische, Einzelergebnisse in `labeltest/ergebnis.csv`):

```bash
docker compose run --rm -v "$PWD/labeltest:/labeltest" classifier-service python /labeltest/label_check.py
```

**Sarkasmus:** Ein 7. Label ist nicht erlaubt (4–6 Labels) und Sarkasmus gehört schon zu „Humor oder Ironie“.
Getestet wurden darum andere Formulierungen dieses Labels (36 bisherige + 6 sarkastische Kommentare):

| Formulierung für „Humor oder Ironie“ | bisherige 36 | Sarkasmus (6) |
|---|---|---|
| The writer is joking or being sarcastic. (**bleibt**) | 26 | 1 |
| The writer is being sarcastic or ironic. | 26 | 1 |
| The writer mocks something with irony. | 23 | 3 |
| The writer is joking, or says the opposite of what they mean. | 24 | 1 |
| The writer says the opposite of what they mean. | 23 | 1 |

Die bisherige Formulierung trifft insgesamt am meisten (6 weitere Kontrollkommentare: 2 erkannt).
Insgesamt erkennt das Modell nur 3 von 12 sarkastischen Kommentaren (25 %). Der Rest landet meist bei
„freundlich“ („toll“, „bravo“) oder „aggressiv“: Das Modell beurteilt Wörter, nicht die gemeinte Bedeutung.
Eine andere Formulierung behebt das nicht.

## Microbatching

Umgesetzt in `classifier/batcher.py`:

1. **Einreihen:** Jeder Request legt Kommentar, Ankunftszeit und ein *Future* (Platzhalter für das spätere
   Ergebnis) in eine `asyncio.Queue` und wartet darauf.
2. **Sammeln:** Eine Hintergrund-Schleife sammelt ab dem ersten Kommentar, bis **200 ms** vergangen
   **oder 8** Kommentare beisammen sind.
3. **Verarbeiten:** Der Batch geht in **einem** Aufruf ans Modell, in einem eigenen Thread (`asyncio.to_thread`),
   damit der Server weiter Requests annimmt. Dann bekommt jedes Future sein Ergebnis. Bei einem Fehler
   bekommen alle Requests des Batches den Fehler, keiner wartet ewig.
4. **Überlast:** Die Queue fasst höchstens **16** Kommentare (2 volle Batches). Ist sie voll, antwortet der
   Service sofort mit `429 Too Many Requests`.

Einstellbar in `docker-compose.yml`: `BATCH_WINDOW_MS`, `MAX_BATCH_SIZE` (auch beim Start, siehe [Testen](#testen)),
`MAX_QUEUE_SIZE`.

**Threads:** Die Threads von PyTorch sind auf 2 begrenzt, passend zu den 2 CPU-Kernen des Containers
(`TORCH_NUM_THREADS`). So gibt es keine Oversubscription (Folien Scaling). Weil nur ein Prozess mit einem
Modell läuft, braucht es keine weitere Begrenzung auf 1 Thread.

**Geprüft:** 3 Kommentare im Abstand von 30 ms → 1 Batch mit 3 nach Ø 0.17 s (Zeitfenster löst aus).
8 gleichzeitige → 1 Batch mit 8 nach 0.002 s (Grösse löst aus). Ein früher Test ohne Docker mit Queue 100
lehnte nie ab, dafür warteten Kommentare bis 60 s. Darum die Queue von 16.

**Warum kein Worker-Pattern mit Redis/RQ** (aus dem Unterricht)?

| | Queue im Service (gewählt) | Redis + RQ-Worker |
|---|---|---|
| Antwort | sofort Label und Score | erst `job_id`, Ergebnis später über `/status/{id}` |
| Microbatching | eingebaut | RQ holt Jobs einzeln, Bündeln müsste man selbst bauen |
| Zusätzliche Dienste | keine | Redis, Worker-Container |
| Stärke | einfach, kurze Antwortzeit | Jobs überleben Neustarts, auf mehrere Rechner verteilbar |

Die Aufgabe verlangt eine direkte Antwort und Bündeln per Zeitfenster und Grösse, das passt zur Queue im
Service. Das Modell wird auch hier nur einmal geladen (wie mit `SimpleWorker`). Das Worker-Pattern lohnt
sich bei langen Jobs, die nicht verloren gehen dürfen, oder beim Verteilen auf mehrere Rechner.

## Metriken

| Metrik | Typ | Zeigt |
|---|---|---|
| `comments_classified_total` | Counter | Durchsatz (mit `rate()`) |
| `batches_processed_total` | Counter | wie oft das Modell rechnet |
| `batch_size` | Histogram | ob das Bündeln wirkt: 1 = wenig los, 8 = viel los |
| `batch_inference_duration_seconds` | Histogram | Rechenzeit pro Batch |
| `batch_wait_time_seconds` | Histogram | Wartezeit bis zum Start des eigenen Batches (Zeitfenster + Queue) |
| `microbatch_queue_size` | Gauge | aktuell wartende Kommentare, also Stau |
| `comments_classified_by_label_total{label}` | Counter | Verteilung der Labels |
| `comments_rejected_total` | Counter | 429-Ablehnungen, also Überlast |

**Counter** zählen nur aufwärts (Dashboard: `rate(...[1m])`), ein **Gauge** ist ein Momentanwert, ein
**Histogram** sortiert Messwerte in Stufen. Daraus schätzt `histogram_quantile(0.95, ...)` das p95: den Wert,
unter dem 95 % liegen. Bei Zeiten sagt das mehr als der Durchschnitt.

## Ergebnisse der Lasttests

### Testumgebung

| | |
|---|---|
| Maschine | Heimserver, Intel Core i5-9400 (6 Kerne, 2.9 GHz), 32 GB RAM, **keine GPU** |
| Betriebssystem | Linux (Kernel 7.0), Docker mit Docker Compose |
| Classifier | `cpus: 2.0` und `TORCH_NUM_THREADS=2`, also 2 der 6 Kerne. Modell im Image, PyTorch 2.11 (CPU-Version), transformers 5.7 |
| Monitoring und Last | Prometheus 2.55.1 (Abfrage alle 5 s), Grafana 11.4.0, k6 0.54.0, alle als Container im selben Compose-Netz |
| Ablauf | Classifier vor jedem Lauf mit konstanter Rate frisch gestartet (Zähler bei 0), vor der steigenden Rate lief nur 1 Testkommentar. Screenshot nach dem Lauf, danach Export aller Werte aus Prometheus |

Bedingungen: Auf dem Server laufen auch andere Dienste. Vor den Messungen habe ich ihn entlastet (Systemlast
von ca. 40 auf unter 1) und den Swap geleert. Der Classifier darf höchstens 2 Kerne nutzen. Weil der Server
sonst kaum belastet war, standen ihm diese in allen Läufen voll zur Verfügung. Die Lasttests laufen auf demselben Server,
die Antwortzeiten enthalten also keine Verzögerung durch ein externes Netzwerk.

Die Label-Tests und die Prüfung des Microbatchings (oben) liefen ohne Docker direkt mit Python auf demselben
Server, mit denselben Paketversionen wie im Image.

### Die Versuche im Überblick

| Versuch | Was sich ändert | Frage |
|---|---|---|
| 1. Steigende Rate | Last steigt: 0.5 → 1 → 2 Kommentare pro s | Wann kippt der Service in die Überlast? |
| 2. Lauf A | konstant 0.5 pro s, Batch-Grösse 8 | Wie verhält er sich bei wenig Last? |
| 3. Lauf B | konstant **1.5** pro s, Batch-Grösse 8 | Was passiert bei Überlast? Wie viel schafft er wirklich? |
| 4. Lauf C | wie Lauf B, aber Batch-Grösse **1** statt 8 | Bringt Microbatching auf der CPU etwas? |

Lauf B wurde zur Kontrolle zwei Wochen später wiederholt.

### Alle Ergebnisse auf einen Blick

| | 1. Steigend | 2. A: 0.5/s | 3. B: 1.5/s | B wiederholt | 4. C: 1.5/s, Batch 1 |
|---|---|---|---|---|---|
| angenommen / abgelehnt (429) | 169 / 28 | 61 / 0 | 138 / 43 | 136 / 44 | **157 / 23** |
| Antwortzeit Median | 1.5 s | 1.0 s | 17.9 s | 17.6 s | **12.5 s** |
| Antwortzeit p95 | 23.7 s | 1.4 s | 26.2 s | 23.8 s | **14.9 s** |
| Antwortzeit Maximum | 26.3 s | 1.5 s | 28.3 s | 26.3 s | **15.2 s** |
| Rechenzeit pro Kommentar | – | 0.83 s | 1.01 s | 0.99 s | **0.83 s** |
| Durchsatz unter Last | – | – | ca. 1.0 pro s | ca. 1.0 pro s | **ca. 1.2 pro s** |
| technische Fehler | 0 % | 0 % | 0 % | 0 % | 0 % |

### 1. Steigende Rate

![Grafana-Dashboard während des steigenden Lasttests](docs/grafana_lasttest.png)

**Was man sieht:**
- Ruhige Phase: Jeder Batch hat 1 Kommentar. Das **Zeitfenster** (200 ms) löst aus.
- Unter Last: Die Batches sind voll (8). Die **maximale Grösse** löst aus.
- Sobald die Queue voll ist (16), lehnt der Service neue Kommentare mit **429** ab.
- Die Kurve „Kommentare pro Sekunde“ bricht kurz ein und zittert danach.

**Warum:**
- Der erste volle Batch rechnete rund 9 s. In dieser Zeit wurde kein Kommentar fertig, danach 8 auf einmal.
  Die Ergebnisse kommen also in Schüben (+8, +0, +8 …). Die CPU war dabei voll ausgelastet (2 Kerne).
- Der Durchschnitt von 0.8 Kommentaren pro s über den ganzen Test ist **nicht** die Kapazität:
  In der ruhigen Phase hatte der Service zu wenig Arbeit. Die echte Kapazität zeigt erst Lauf B.

### 2. und 3. Konstante Rate: wenig Last und Überlast

![Konstante Rate 0.5 pro s](docs/grafana_konstant_niedrig.png)

**Lauf A (0.5 pro s, weniger als der Service schafft):**
- Die Queue bleibt leer, jeder Batch hat 1 Kommentar.
- Antwort nach rund 1 s: 0.2 s Zeitfenster + 0.83 s Rechnen.

![Konstante Rate 1.5 pro s](docs/grafana_konstant_ueberlast.png)

**Lauf B (1.5 pro s, mehr als der Service schafft):**
- Volle Batches, die Queue steht am Limit, 43 von 181 Kommentaren werden abgelehnt.
- Die angenommenen Kommentare bekommen trotzdem innerhalb von 30 s eine Antwort.
- Der Service schafft mit Batch-Grösse 8 **rund 1.0 Kommentar pro s**. Mehr geht so auf 2 CPU-Kernen nicht.

**Die Rechnung passt zur Messung:**
- Überschuss: 1.5 − 1.0 = 0.5 Kommentare pro s. Die Queue ist nach rund 30 s voll, danach werden in den
  restlichen 90 s etwa 0.5 × 90 ≈ **45** abgelehnt. Gemessen: **43**.
- Wartezeit nach Little's Law (W = L / λ): rund 21 Kommentare im System (13 in der Queue + 8 im Batch)
  / 0.96 pro s ≈ **22 s**.
  Gemessen: im Schnitt **21.4 s**.

### 4. Mit und ohne Microbatching

![Konstante Rate 1.5 pro s, Batch-Grösse 1](docs/grafana_konstant_batch1.png)

**Was geändert wurde:** Gleiche Last wie in Lauf B, aber `MAX_BATCH_SIZE=1`. Jeder Kommentar geht sofort
und einzeln ans Modell.

**Ergebnis gegenüber Batch-Grösse 8:**
- **23 % mehr Durchsatz** (1.19 statt 0.97 Kommentare pro s)
- **halb so viele Ablehnungen** (23 statt 43)
- **schnellere Antworten:** Median 12.5 statt 17.9 s, p95 14.9 statt 26.2 s

**Warum:**
- Ein Kommentar wird intern schon mit allen 6 Labels gleichzeitig verglichen. Das ist bereits ein kleiner
  Batch und lastet die 2 CPU-Kerne aus: Auch mit Batch-Grösse 1 lief die CPU auf 200 % (gemessen:
  1.66 CPU-Sekunden pro 0.83 s Rechenzeit). Ein grösserer Batch rechnet darum nicht schneller.
- In einem Batch werden kurze Kommentare auf die Länge des längsten aufgefüllt. Das kostet zusätzlich Zeit.
  (Dieser Grund ist eine Erklärung, nicht einzeln gemessen.)
- Mit Batch-Grösse 8 wartet jeder Kommentar, bis sein ganzer Batch fertig ist (im Schnitt 6.8 s).
  Mit Batch-Grösse 1 nur auf sich selbst (0.83 s).

## Fazit: was die Versuche zeigen

1. **Der Service erfüllt die Aufgabe.** Klassifikation über `POST /classify`, Microbatching mit beiden
   Auslösern, Metriken in Prometheus, Dashboard in Grafana. Alles startet mit einem Befehl.
2. **Microbatching funktioniert wie verlangt.** Bei wenig Last löst das Zeitfenster aus, bei viel Last
   die maximale Grösse. Beides sieht man im Dashboard.
3. **Die Queue-Grenze schützt den Service.** Bei Überlast lehnt er sofort mit 429 ab, statt alle immer länger
   warten zu lassen. Die Antwortzeiten bleiben dadurch unter 30 s. Ein früher Test (ohne Docker) mit Queue 100 lehnte
   nie ab, dafür warteten Kommentare bis 60 s.
4. **Die Kapazität misst man mit konstanter Last.** Die steigende Last ergab scheinbar 0.8 pro s, die
   konstante Last zeigte die echten 1.0 pro s. Die Rechnung damit stimmt mit der Messung überein.
5. **Auf dieser CPU lohnt sich Microbatching nicht.** Ohne Batching schafft der Service 23 % mehr und antwortet
   schneller. Für den Betrieb auf einer CPU wäre `MAX_BATCH_SIZE=1` die bessere Einstellung. Als Standard bleibt 8,
   weil die Aufgabe Microbatching verlangt. Auf einer GPU ist es laut Folien umgekehrt (1 Eingabe 40 ms,
   32 Eingaben 45 ms), das müsste man dort neu messen.
6. **Die Messungen sind wiederholbar.** Lauf B ergab zwei Wochen später fast dieselben Zahlen (138/43 und 136/44).
7. **Das p95 im Dashboard ist nur eine Schätzung.** Das Histogramm hat nur grobe Stufen (z.B. „8 bis 16 s“), dazwischen wird geschätzt.
   Das Panel zeigte für Lauf B rund 15 s pro Batch. Tatsächlich rechnete ein voller Batch im Schnitt 8 s, und von den
   18 Batches, deren Dauer sich aus den Rohdaten genau bestimmen lässt, keiner länger als 9.5 s.
   Für genaue Werte braucht es die Rohdaten oder feinere Stufen.
8. **Die Labels treffen in 72 % der Testfälle.** Schwach sind „ohne Argumente“, Sarkasmus (nur 25 % erkannt)
   und „Off-Topic“: In den Lasttests landeten 39–47 % der Kommentare dort, obwohl nur 3 der 19
   Beispielkommentare vom Thema abweichen.

## Messdaten

Alle Rohdaten liegen in `messungen/`:

| Datei | Inhalt |
|---|---|
| `prometheus_export.json` | alle Prometheus-Werte vom 27.11. (14:47–16:32), unverändert |
| `prometheus_export_10dez.json` | alle Prometheus-Werte vom 10.12. (14:33–14:55), unverändert |
| `lasttest_steigend.csv`, `konstant_niedrig.csv`, `konstant_ueberlast.csv`, `konstant_ueberlast_wiederholung.csv`, `konstant_batch1.csv` | ein Lauf pro Datei: eine Zeile pro 5 s, eine Spalte pro Metrik |
| `*_k6.txt` | k6-Zusammenfassung pro Lauf |
| `prometheus_to_csv.py` | erzeugt die CSVs aus dem Export |

Die CSVs enthalten Zählerstände; die Differenz zweier Zeilen ergibt z.B. die in 5 s fertigen Kommentare.
Histogramm-Stufen stehen nur im JSON. Beispiel:

```bash
cd messungen
python prometheus_to_csv.py prometheus_export.json 16:27:30 16:31:30 konstant_ueberlast.csv
```

Die Screenshots in `docs/`: `grafana_lasttest.png` ist beschriftet, `grafana_lasttest_original.png` unverändert,
`grafana_konstant_ueberlast_wiederholung.png` zeigt die Wiederholung von Lauf B.

## Hilfsmittel

Diese Arbeit wurde mit Unterstützung von **Claude Code** (Anthropic) erstellt. Das Werkzeug half beim Schreiben
und Testen des Codes, beim Auswerten der Messdaten und beim Formulieren dieser README.

Die Entscheidungen lagen bei mir: Wahl der Labels, Aufbau der Tests und welche Experimente durchgeführt werden.
Die Lasttests habe ich selbst auf dem Server ausgeführt, die Screenshots selbst erstellt. Alle Aussagen in den
Ergebnissen sind mit den Rohdaten in `messungen/` und `labeltest/` belegt.
