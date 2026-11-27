// Lasttest für den Kommentar-Classifier.
// Schickt zufällige Leserkommentare mit steigender Rate an POST /classify.
// Start: docker compose --profile load run --rm k6

import http from 'k6/http';
import { check } from 'k6';
import { Counter } from 'k6/metrics';
import { COMMENTS } from './comments.js';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8080';

// Eigene Zähler, damit man am Ende sieht, wie viele angenommen und abgelehnt wurden
const accepted = new Counter('comments_accepted');
const rejected = new Counter('comments_rejected_429');


export const options = {
  scenarios: {
    comments: {
      // Feste Ankunftsrate: k6 schickt die Requests im Takt, egal wie lange der Service braucht.
      // So staut sich bei Überlast die Warteschlange wie im echten Betrieb.
      executor: 'ramping-arrival-rate',
      timeUnit: '10s',
      startRate: 5, // 5 Kommentare pro 10 s = 0.5 pro Sekunde
      preAllocatedVUs: 50,
      maxVUs: 300,
      // Am Ende noch laufende Requests fertig werden lassen, statt sie abzubrechen
      gracefulStop: '90s',
      stages: [
        { duration: '60s', target: 5 },  // ruhige Phase: 0.5 pro Sekunde
        { duration: '60s', target: 10 }, // mehr Last: bis 1 pro Sekunde
        { duration: '60s', target: 20 }, // Überlast: bis 2 pro Sekunde, Warteschlange füllt sich
        { duration: '30s', target: 2 },  // Erholung
      ],
    },
  },
  thresholds: {
    // Jede Antwort muss entweder ein Ergebnis (200) oder eine bewusste Ablehnung (429) sein
    checks: ['rate>0.99'],
  },
};

export default function () {
  const comment = COMMENTS[Math.floor(Math.random() * COMMENTS.length)];
  const response = http.post(
    `${BASE_URL}/classify`,
    JSON.stringify({ comment: comment }),
    {
      headers: { 'Content-Type': 'application/json' },
      timeout: '180s',
      // 429 ist eine gewollte Ablehnung, kein Fehler
      responseCallback: http.expectedStatuses(200, 429),
    },
  );

  if (response.status === 200) {
    accepted.add(1);
  } else if (response.status === 429) {
    rejected.add(1);
  }

  check(response, {
    'Ergebnis oder bewusste Ablehnung (200/429)': (r) => r.status === 200 || r.status === 429,
  });
}
