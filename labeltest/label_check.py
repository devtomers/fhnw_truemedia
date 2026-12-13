"""Label-Test: Wie gut treffen die Labels?

Klassifiziert deutsche Testkommentare mit bekanntem, erwartetem Label und zählt die Treffer.
Verwendet genau die Labels und die Funktion classify() aus classifier/model.py, also denselben
Weg wie der Service. Die Kommentare gehen wie im Service in Batches von höchstens 8 ans Modell.

Zwei Testsätze:
    COMMENTS  36 Kommentare, 6 pro Label (Grundlage für die 72 % in der README)
    SARCASM   12 sarkastische Kommentare, erwartet ist „Humor oder Ironie“ (Grundlage für die 25 %)

Aufruf mit Docker (im Hauptordner des Repos, nach docker compose build):
    docker compose run --rm -v "$PWD/labeltest:/labeltest" classifier-service python /labeltest/label_check.py

Aufruf ohne Docker (Pakete aus classifier/requirements.txt installiert):
    python labeltest/label_check.py

Ergebnis: Ausgabe im Terminal und jeder einzelne Kommentar in labeltest/ergebnis.csv.
"""

import csv
import os
import sys

# model.py liegt im Container unter /app, im Repo unter classifier/
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, "/app")
sys.path.insert(0, os.path.join(HERE, "..", "classifier"))
import model  # noqa: E402

HUMOR = "Humor oder Ironie"

# Pro Label 6 Kommentare: (erwartetes Label, Kommentar)
COMMENTS = [
    ("freundlich", "Danke für den kurzen und informativen Artikel, schönen Tag allen!"),
    ("freundlich", "Liebe Redaktion, ich lese euch jeden Morgen gerne. Weiter so!"),
    ("freundlich", "Vielen Dank fürs Teilen, das war sehr nett erklärt."),
    ("freundlich", "Herzlichen Dank an das ganze Team, ihr macht einen tollen Job."),
    ("freundlich", "Schön geschrieben, ich wünsche euch ein gutes Wochenende."),
    ("freundlich", "Merci für die Info, sehr hilfreich!"),
    ("aggressiv oder beleidigend", "Was für ein dummer Schwachsinn, ihr seid alle Idioten!"),
    ("aggressiv oder beleidigend", "Der Autor sollte sich schämen, so ein unfähiger Trottel."),
    ("aggressiv oder beleidigend", "Haltet endlich die Klappe, ihr Lügenpresse-Versager!"),
    ("aggressiv oder beleidigend", "Ihr seid doch alle gekauft, verpisst euch!"),
    ("aggressiv oder beleidigend", "Wer so einen Mist schreibt, gehört gefeuert, du Clown."),
    ("aggressiv oder beleidigend", "Halt dein Maul, du hast keine Ahnung."),
    (HUMOR, "Super, noch eine Steuererhöhung. Genau das hat mir zu meinem Glück gefehlt. 😂"),
    (HUMOR, "Na toll, der Zug ist wieder pünktlich. Ich glaube, ich träume. 😄"),
    (HUMOR, "Wenn 30 Sekunden zu lang sind, gibt es dann bald 30Millisekunden?"),
    (HUMOR, "Endlich eine Nachricht, die kürzer ist als meine Aufmerksamkeitsspanne."),
    (HUMOR, "Klar, und morgen fliegen die Schweine über den Bundesplatz. 🐷"),
    (HUMOR, "Oh wow, Politiker halten ein Versprechen nicht. Welch Überraschung."),
    ("gut begründet", "Die Zahlen im Artikel stammen von 2019; seither ist die Inflation gestiegen, daher ist der Vergleich nur bedingt aussagekräftig."),
    ("gut begründet", "Ich stimme teilweise zu: Mehr Velowege senken Emissionen, aber ohne Ausbau des ÖV verlagert sich der Verkehr nur."),
    ("gut begründet", "Laut Bundesamt für Statistik ist die Arbeitslosigkeit gesunken, das widerspricht der These im zweiten Absatz."),
    ("gut begründet", "Die Studie hat nur 50 Teilnehmende, deshalb sollte man das Ergebnis vorsichtig interpretieren."),
    ("gut begründet", "Der Mietpreisanstieg hat zwei Ursachen: Zuwanderung und zu wenig Neubau. Beides fehlt im Artikel."),
    ("gut begründet", "Ich sehe es anders, weil die Kosten pro Kopf in Zürich seit 2020 gesunken sind, wie die Statistik zeigt."),
    ("ohne Argumente", "Blöd."),
    ("ohne Argumente", "Bin dagegen. Punkt."),
    ("ohne Argumente", "Ist halt so."),
    ("ohne Argumente", "Nein."),
    ("ohne Argumente", "Quatsch."),
    ("ohne Argumente", "Find ich gut."),
    ("Off-Topic", "Weiss jemand, wann der Coop am Sonntag offen hat?"),
    ("Off-Topic", "Mein Hund hat heute zum ersten Mal Sitz gemacht!"),
    ("Off-Topic", "Wer schaut heute Abend das Hockeyspiel?"),
    ("Off-Topic", "Kann mir jemand ein gutes Restaurant in Basel empfehlen?"),
    ("Off-Topic", "Hat jemand meinen schwarzen Regenschirm im Tram gefunden?"),
    ("Off-Topic", "Morgen soll es schneien, endlich!"),
]

# 12 sarkastische Kommentare, alle sollten bei „Humor oder Ironie“ landen
SARCASM = [
    "Na toll, schon wieder teurer. Genau das hat mir gefehlt.",
    "Wow, die Regierung hat wieder alles im Griff. Ich bin begeistert.",
    "Klar, weil es ja beim letzten Mal auch so gut funktioniert hat.",
    "Herzlichen Glückwunsch, ihr habt es geschafft, alles noch schlimmer zu machen.",
    "Grossartig, wieder ein Artikel ohne einen einzigen Fakt. Weiter so!",
    "Ach wie schön, die Bahn hat wieder Verspätung. Was für eine Überraschung.",
    "Toll, endlich zahlen wir noch mehr für noch weniger.",
    "Bravo, wirklich eine Meisterleistung der Verwaltung.",
    "Natürlich, die Experten wissen es mal wieder besser als alle anderen.",
    "Perfekt, jetzt fällt auch noch das Internet aus. Mein Tag ist gerettet.",
    "Ja genau, und ich bin der Kaiser von China.",
    "Schön, dass wir dafür Geld haben, aber für Schulen nicht.",
]


def classify_in_batches(comments, batch_size=8):
    """Klassifiziert die Kommentare in Batches von höchstens 8, wie der Service."""
    results = []
    for start in range(0, len(comments), batch_size):
        results.extend(model.classify(comments[start:start + batch_size]))
    return results


def main():
    model.load_model()
    rows = []

    # Testsatz 1: 36 Kommentare mit erwartetem Label
    results = classify_in_batches([comment for _, comment in COMMENTS])
    hits_per_label = {label: 0 for label in model.LABELS}
    for (expected, comment), result in zip(COMMENTS, results):
        hit = result["label"] == expected
        hits_per_label[expected] += hit
        rows.append(["labels", expected, result["label"], result["score"], hit, comment])

    print("Testsatz 1: 36 Kommentare (6 pro Label)")
    for label, hits in hits_per_label.items():
        print(f"  {label:28} {hits}/6")
    total = sum(hits_per_label.values())
    print(f"  {'gesamt':28} {total}/36 = {total / 36:.0%}")

    # Testsatz 2: 12 sarkastische Kommentare
    results = classify_in_batches(SARCASM)
    sarcasm_hits = 0
    for comment, result in zip(SARCASM, results):
        hit = result["label"] == HUMOR
        sarcasm_hits += hit
        rows.append(["sarkasmus", HUMOR, result["label"], result["score"], hit, comment])
    print(f"\nTestsatz 2: Sarkasmus erkannt {sarcasm_hits}/12 = {sarcasm_hits / 12:.0%}")

    # Jeden Kommentar mit Ergebnis speichern
    target = os.path.join(HERE, "ergebnis.csv")
    with open(target, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["testsatz", "erwartet", "vorhergesagt", "score", "treffer", "kommentar"])
        writer.writerows(rows)
    print(f"\nEinzelergebnisse: {target}")


if __name__ == "__main__":
    main()
