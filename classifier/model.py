"""Zero-Shot-Klassifikation von Kommentaren mit facebook/bart-large-mnli.

Zero-Shot heisst: Das Modell wird nicht trainiert. Es prüft für jeden Kommentar, wie gut jeder
Label-Satz dazu passt (Natural Language Inference), und das Label mit dem höchsten Score gewinnt.
"""

import os

import torch
from transformers import pipeline

MODEL_NAME = "facebook/bart-large-mnli"

# Links steht das Label, das die API und das Dashboard zeigen (deutsch).
# Rechts steht der Text, den das Modell prüft (englisch, weil das Modell
# nur auf Englisch trainiert wurde und mit englischen Labels besser trifft).
#
# Die englischen Texte sind ganze Sätze. Das Modell prüft für jeden Satz,
# ob er zum Kommentar passt. Ganze Sätze haben in unseren Tests mit
# deutschen Kommentaren klar besser getroffen als einzelne Wörter.
LABELS = {
    "freundlich": "The writer is friendly and thankful.",
    "aggressiv oder beleidigend": "The writer insults someone.",
    "Humor oder Ironie": "The writer is joking or being sarcastic.",
    "gut begründet": "The writer argues with facts or reasons.",
    "ohne Argumente": "The comment is just one or two words.",
    "Off-Topic": "The writer talks about something personal or unrelated.",
}

# Vorlage für die Hypothese. "{}" heisst: der englische Satz wird unverändert verwendet.
HYPOTHESIS_TEMPLATE = "{}"

# Für den Rückweg: vom englischen Text wieder zum deutschen Label
ENGLISH_TO_GERMAN = {}
for german, english in LABELS.items():
    ENGLISH_TO_GERMAN[english] = german

# Anzahl CPU-Threads begrenzen, damit sich die Threads nicht gegenseitig bremsen
torch.set_num_threads(int(os.getenv("TORCH_NUM_THREADS", "2")))

classifier = None


def load_model():
    """Lädt das Modell einmal beim Start des Services (dauert rund eine Minute)."""
    global classifier
    print(f"Lade Modell {MODEL_NAME} ...")
    classifier = pipeline("zero-shot-classification", model=MODEL_NAME, device="cpu")
    print("Modell geladen.")


def classify(comments):
    """Klassifiziert eine Liste von Kommentaren in einem einzigen Modell-Aufruf."""
    english_labels = list(LABELS.values())

    # Jeder Kommentar wird mit jedem Label verglichen. Bei 8 Kommentaren und
    # 6 Labels sind das 48 Paare, die das Modell zusammen berechnet.
    results = classifier(
        comments,
        candidate_labels=english_labels,
        hypothesis_template=HYPOTHESIS_TEMPLATE,
        batch_size=len(comments) * len(english_labels),
    )

    # Bei nur einem Kommentar gibt die Pipeline keine Liste zurück, sondern direkt das Ergebnis
    if isinstance(results, dict):
        results = [results]

    answers = []
    for result in results:
        # Die Labels sind nach Score sortiert, das erste ist das wahrscheinlichste
        best_label = result["labels"][0]
        score = result["scores"][0]
        answers.append({
            "label": ENGLISH_TO_GERMAN[best_label],
            "score": round(score, 3),
        })
    return answers
