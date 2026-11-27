// Lasttest mit konstanter Ankunftsrate.
// Schickt während einer festen Dauer immer gleich viele Kommentare pro Sekunde.
// So stellt sich ein stabiler Zustand ein, und Durchsatz und Antwortzeit lassen sich sauber messen.
//
// Start (Rate in Kommentaren pro 10 Sekunden, also 5 = 0.5 pro Sekunde):
//   docker compose --profile load run --rm -e RATE=5 k6 run /scripts/constant_rate.js
//   docker compose --profile load run --rm -e RATE=15 k6 run /scripts/constant_rate.js

import http from 'k6/http';
import { check } from 'k6';
import { Counter } from 'k6/metrics';
import { COMMENTS } from './comments.js';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8080';
const RATE = Number(__ENV.RATE || 5);
const DURATION = __ENV.DURATION || '2m';

// Eigene Zähler, damit man am Ende sieht, wie viele angenommen und abgelehnt wurden
const accepted = new Counter('comments_accepted');
const rejected = new Counter('comments_rejected_429');

export const options = {
  scenarios: {
    constant: {
      executor: 'constant-arrival-rate',
      rate: RATE,
      timeUnit: '10s',
      duration: DURATION,
      preAllocatedVUs: 50,
      maxVUs: 300,
      // Am Ende noch laufende Requests fertig werden lassen, statt sie abzubrechen
      gracefulStop: '90s',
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
