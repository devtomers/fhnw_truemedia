# fhnw_truemedia

Projektarbeit CAS AI Operations, Modul NLP Operations, FHNW.

Die fiktive Online-Zeitung *30Sekunden* (Truemedia) will Leserkommentare automatisch einordnen.
Der Service klassifiziert Kommentare per Zero-Shot (`facebook/bart-large-mnli`), bündelt Requests
per Microbatching und liefert Metriken an Prometheus und Grafana.

**Inhalt:** [Starten](#starten) · [Testen](#testen) · [Aufbau](#aufbau) · [Labels](#labels) ·
[Microbatching](#microbatching) · [Metriken](#metriken) · [Ergebnisse](#ergebnisse-der-lasttests) · [Fazit](#fazit) ·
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
prometheus/prometheus.yml          holt alle 5 s die Metriken
grafana/provisioning/              Datenquelle und Dashboard automatisch eingerichtet
grafana/dashboards/truemedia.json  das Dashboard
k6/loadtest.js, constant_rate.js   Lasttests (steigend / konstant)
k6/comments.js                     19 Beispielkommentare
docker-compose.yml                 classifier-service (2 CPU-Kerne), prometheus, grafana, k6 (nur mit --profile load)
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

Mit kurzen Beschreibungen landete fast alles bei „Humor oder Ironie“. Am schwächsten bleibt
„ohne Argumente“, weil das Modell eher den Inhalt als die Länge beurteilt.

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
von ca. 40 auf unter 1) und den Swap geleert. Durch die Begrenzung auf 2 Kerne
hat der Classifier in allen Läufen gleich viel Rechenleistung. Die Lasttests laufen auf demselben Server,
die Antwortzeiten enthalten also keine Verzögerung durch ein externes Netzwerk.

Die Label-Tests und die Prüfung des Microbatchings (oben) liefen ohne Docker direkt mit Python auf demselben
Server, mit denselben Paketversionen wie im Image.

### Steigende Rate

![Grafana-Dashboard während des steigenden Lasttests](docs/grafana_lasttest.png)

| Anfragen | 200 / 429 | Fehler | Antwortzeit Median / p95 / Max |
|---|---|---|---|
| 197 | 169 / 28 | 0 % | 1.5 s / 23.7 s / 26.3 s |

- **Beide Auslöser:** In der ruhigen Phase 1 Kommentar pro Batch (Zeitfenster), unter Last volle Batches (8).
- **Admission Control:** Erste 429 und erste volle Queue (16) fallen in denselben 5-s-Messabschnitt
  (bis 15:00:30). Genauer geht es nicht, Prometheus misst alle 5 s.
- **Einbruch bei „Kommentare pro Sekunde“ (ca. 15:00:20–15:00:30):** In diesen Abschnitten wurde kein
  Kommentar fertig, weil der erste volle Batch rund 9 s rechnete. Die CPU lief dabei auf 200 % (2 Kerne).
  Ergebnisse kommen gebündelt (+8, +0, +8 …), darum zittert die Kurve.
- **Durchsatz:** Ø 0.8 pro s über den ganzen Test. Das ist keine Kapazität, in der ruhigen Phase wartete
  der Classifier auf Arbeit (siehe konstante Rate).
- **Labels:** „Off-Topic“ kommt auf 44 %, obwohl nur 3 der 19 Beispielkommentare vom Thema abweichen,
  z.B. „Ich habe den Artikel nicht gelesen, aber ich bin trotzdem dagegen.“ Passt zum Label-Test, in dem
  Off-Topic schwach war.

### Konstante Rate

| | A: 0.5 pro s | B: 1.5 pro s |
|---|---|---|
| Anfragen / 200 / 429 | 61 / 61 / 0 | 181 / 138 / 43 |
| Antwortzeit Median / p95 / Max | 1.0 / 1.4 / 1.5 s | 17.9 / 26.2 / 28.3 s |
| Ø Batch-Grösse | 1.0 | 6.0 (unter Last 8) |
| Queue | immer 0 | etwa 8 bis 16 |

**Lauf A (unter der Kapazität):** Jeder Batch hat 1 Kommentar, Antwort nach ca. 1 s (0.2 s Fenster +
0.8 s Rechnen). Ein zweiter Lauf ergab praktisch dieselben Zahlen.

![Konstante Rate 0.5 pro s](docs/grafana_konstant_niedrig.png)

**Lauf B (Überlast):** Volle Batches, Queue am Limit, ein Teil wird abgelehnt. Angenommene Kommentare
werden trotzdem innerhalb von 30 s beantwortet.

![Konstante Rate 1.5 pro s](docs/grafana_konstant_ueberlast.png)

**Vorhersage vs. Messung:** Erwartet waren mit 0.8 pro s Kapazität 75–90 Ablehnungen, gemessen 43.
Die echte Kapazität mit vollen Batches liegt bei **1.0 pro s** (138 Kommentare in 23 Batches, 1.01 s pro
Kommentar). Damit geht die Rechnung auf:

- Überschuss 1.5 − 1.0 = 0.5 pro s. Queue nach ca. 30 s voll, für die restlichen ca. 90 s also
  0.5 × 90 ≈ 45 Ablehnungen. Gemessen: 43.
- Little's Law L = λ · W im stabilen Teil: Ø 13.2 wartend + 8 im Batch = L ≈ 21, λ ≈ 0.96 pro s
  → W ≈ 22 s. Gemessen: 13.3 s Wartezeit + 8.0 s Rechenzeit = 21.4 s.

**Grenze des Histogramms:** Das Panel zeigt in Lauf B ein p95 von rund 15 s pro Batch, die Rohdaten weniger:
Wird in einem 5-s-Abschnitt genau ein Batch fertig, ist die Zunahme der Summe seine exakte Rechenzeit. Das
gilt für 18 der 23 Batches, der längste rechnete 9.5 s. `histogram_quantile` kennt nur die Stufen
(hier „8 bis 16 s“) und interpoliert darin linear. Ebenso bei der Wartezeit: Panel-p95 um 27 s, gemessen
Ø 13.3 s und keine über 30 s. Feinere Stufen würden helfen.

### Mit und ohne Batching (Lauf C)

Ein 8er-Batch brauchte 1.01 s pro Kommentar, ein einzelner Kommentar 0.83 s. Lauf C prüft das:
genau wie Lauf B, aber `MAX_BATCH_SIZE=1`. Als Kontrolle wurde B mit Batch-Grösse 8 wiederholt.

| | B (Batch 8) | Wiederholung B (Batch 8) | **C (Batch 1)** |
|---|---|---|---|
| 200 / 429 | 138 / 43 | 136 / 44 | **157 / 23** |
| Antwortzeit Median / p95 / Max | 17.9 / 26.2 / 28.3 s | 17.6 / 23.8 / 26.3 s | **12.5 / 14.9 / 15.2 s** |
| Rechenzeit pro Kommentar | 1.01 s | 0.99 s | **0.83 s** |
| CPU-Sekunden pro Kommentar | – | 1.96 | **1.66** |
| Durchsatz im stabilen Teil | ca. 0.96 pro s | 0.97 pro s | **1.19 pro s** |

![Konstante Rate 1.5 pro s, Batch-Grösse 1](docs/grafana_konstant_batch1.png)

- **Reproduzierbar:** B und die Wiederholung zwei Wochen später liegen nahe beieinander.
- **Ohne Batching schneller:** +23 % Durchsatz, halb so viele 429, Median −29 %, p95 −37 %.
- **Warum:** Die Wartezeit in der vollen Queue ist ähnlich (Ø 10.9 s bzw. 10.1 s). Mit Batch 8 wartet ein
  Kommentar danach aber auf seinen ganzen Batch (Ø 6.8 s), mit Batch 1 nur 0.83 s.
- **k6 und Prometheus stimmen überein:** Ø 10.90 s pro angenommenem Kommentar (k6) = 10.07 s Wartezeit +
  0.83 s Rechenzeit (Prometheus).
- **Vermutete Ursache** (nicht einzeln gemessen): Jeder Kommentar ist intern schon ein Batch aus 6 Paaren
  (Kommentar + Label-Satz) und lastet die 2 Kerne aus. In grösseren Batches werden kurze Kommentare zudem
  auf die Länge des längsten aufgefüllt (Padding).

## Fazit

- Der Service erfüllt die Aufgabe: Klassifikation über `POST /classify`, Microbatching mit beiden Auslösern,
  Admission Control mit 429, Metriken in Prometheus und ein Grafana-Dashboard. Alles startet mit einem Befehl.
- Die Labels treffen in 72 % der Testfälle. Schwach sind „ohne Argumente“, „Off-Topic“ (zu oft gewählt) und
  Sarkasmus (25 %).
- Kapazität auf 2 CPU-Kernen: ca. 1.0 Kommentar pro s mit Batching, 1.2 ohne. Darüber schützt die Queue von 16
  den Service: Er lehnt ab, statt Antwortzeiten unbegrenzt wachsen zu lassen.
- **Microbatching lohnt sich auf dieser CPU nicht.** Für CPU-Betrieb wäre `MAX_BATCH_SIZE=1` besser.
  Auf einer GPU, die viele Eingaben parallel rechnet, ist das laut Folien anders (1 Eingabe 40 ms,
  32 Eingaben 45 ms). Gemessen wurde das nicht, beim Wechsel auf eine GPU also neu messen.
- Das Dashboard zeigt Überlast zuverlässig. Die p95-Werte sind wegen der groben Histogramm-Stufen nur
  Schätzungen, für genaue Zahlen braucht es die Rohdaten.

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
Ergebnissen sind mit den Rohdaten in `messungen/` belegt.
