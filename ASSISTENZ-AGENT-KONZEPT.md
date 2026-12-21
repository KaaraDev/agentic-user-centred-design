# Assistenz-Agent – Projektkonzept (Gruppe 2)

*User-Centred Design Guest Session (Bosch), Agentic Interaction WS 2026/27 · Umfang: ca. 4 Stunden ·
Entwurf 2*

## 1. Die Idee

Ein Planungsagent für eine Organisation, zum Beispiel einen Verein mit Ehrenamtlichen und wenigen
festen Mitarbeitern. Er **plant Events**, **erstellt die Prozesse** dafür und **teilt Ressourcen und
Menschen ein**, und zwar innerhalb von Regeln, die die Organisation selbst festlegt. Das Besondere:
**Er lernt.** Er lernt aus jedem vergangenen Event, aus den Korrekturen der Nutzer und aus dem
Zusammenspiel der Events untereinander. Dadurch werden seine Vorschläge mit der Zeit besser und
persönlicher.

> Der Agent plant und lernt. Der Mensch entscheidet, auch darüber, was der Agent lernen darf.

```
   Anfrage ──► Plan ──► Freigabe / Korrektur ──► Durchführung ──► Rückblick
                ▲               │                                     │
                │               └──── Korrekturen ────┐               │
                │                                     ▼               ▼
                └───────────── Gelerntes (nach Zustimmung) ◄──── Analyse
```

## 2. Nutzer und Problem (UCD-Teil)

**Persona: Lena, 34, Organisatorin im Verein.** Sie macht das neben ihrem Job. Sie plant etwa ein
Event pro Monat (Workshop, Herbstfest, Infoabend) mit 6–10 Helfern.

**Helfer: Ali, Sara, Jonas und weitere.** Sie wollen wissen, was sie wann tun sollen und warum
gerade sie. Außerdem wollen sie nicht ständig überlastet werden.

| Pain Point heute | Was der Agent dagegen tut |
|---|---|
| Aufgaben werden vergessen | Prozessvorlage je Eventtyp, für neue Eventtypen erstellt der Agent einen Entwurf |
| **Dieselben Fehler passieren jedes Mal wieder** („Catering wieder zu spät bestellt“) | Rückblick nach jedem Event, der Agent leitet daraus Lektionen ab und passt den Prozess an |
| **Wissen geht verloren**, wenn jemand aufhört | Die Event-Historie und die Lektionen bleiben gespeichert |
| Helfer brennen aus, weil Events kurz hintereinander liegen | **Event-Radar**: Der Agent sieht die Belastung über mehrere Events hinweg |
| Der Agent schlägt immer wieder dasselbe Falsche vor | Er lernt aus Lenas Korrekturen und fragt, ob er sich das merken soll |
| Raum oder Material sind doppelt verplant | Konflikte werden in Code geprüft, auch zwischen verschiedenen Events |

**Leitfrage:** *Wie muss ein lernender Planungsagent seine Vorschläge und das, was er über Events und
Menschen gelernt hat, zeigen, damit die Nutzer ihm vertrauen, ihn korrigieren können und die
Kontrolle behalten?*

## 3. Funktionen

### 3.1 Event planen

Aus *„Workshop-Tag am 6.11. für 30 Gäste“* macht der Agent einen Plan: Aufgaben, Räume und
Material sowie die Personen. Jede Zeile hat eine Begründung. Was nicht lösbar ist, bleibt **offen**
und wird markiert.

### 3.2 Prozesse erstellen und weiterentwickeln

- **Bekannter Eventtyp:** Der Agent nimmt die Prozessvorlage, also die Schritte mit Rolle, Frist
  relativ zum Event, Abhängigkeiten und Ressource.
- **Neuer Eventtyp** (z. B. *„Flohmarkt“*): Der Agent entwirft einen Prozess. Grundlage sind
  ähnliche vergangene Events und Allgemeinwissen. Das LLM schreibt den Entwurf, der Code prüft die
  Struktur: Jeder Schritt braucht eine Rolle und eine Frist, und die Abhängigkeiten dürfen keinen
  Zyklus bilden. Gibt Lena den Entwurf frei, wird er zur neuen Vorlage, mit Versionsnummer.
- **Weiterentwickeln:** Lektionen aus Rückblicken werden zu Änderungsvorschlägen an der Vorlage,
  z. B. *„Catering 7 statt 5 Tage vorher bestellen, weil es 2 von 3 Mal zu spät war.“*

### 3.3 Ressourcen und Personal im Regelwerk

Die Datei `rules.json` hält die Regeln der Organisation fest. Beispiele: höchstens 2 Aufgaben pro
Person und Event, Abschließen nur durch Schlüsselträger, keine Nachrichten zwischen 22 und 7 Uhr.
Der Planer hält diese Regeln ein. Kann er eine Regel nicht erfüllen, sagt er das und fragt, statt
die Regel zu brechen.

### 3.4 Lernen aus Events (Rückblick)

Nach jedem Event folgt ein **2-Minuten-Rückblick**. Für jede Aufgabe wird festgehalten, ob sie
erledigt wurde, verspätet war oder gefehlt hat. Dazu kommen die tatsächliche Teilnehmerzahl im
Vergleich zur erwarteten und ein Freitext „Was lief schief?“. Alles landet in der Event-Historie.

Der Agent leitet daraus **Lektionen** ab. Die Statistik dafür rechnet der Code:

| Lektion | Beispiel |
|---|---|
| Vorlaufzeiten | „Catering war 2 von 3 Mal zu spät, 7 Tage Vorlauf schlagen“ |
| Echte Teilnahme | „Von Anmeldungen kommen im Schnitt 70 %, also für 30 Anmeldungen einen Raum für 21–25 Personen reichen lassen“ |
| Fehlende Schritte | „‚Parkplatz-Schild aufstellen‘ wurde 2 Mal spontan ergänzt, soll das in die Vorlage?“ |
| Dauer | „Aufbau dauert real 90 statt 60 Minuten“ |

### 3.5 Anpassen an die Nutzer

**An Lena (die Organisatorin):** Jede Korrektur im Freigabedialog wird protokolliert. Erkennt der
Agent ein Muster (mindestens 2–3 Mal dasselbe), fragt er nach:

> *„Du hast die Technik am Samstag 3 Mal von Ali zu Jonas getauscht. Soll ich Jonas künftig für
> Technik am Samstag vorschlagen?“ [ja / nein / nur dieses Mal]*

Erst nach einem Ja wird das Muster zur Präferenz. Ebenso lernt der Agent Lenas Stil, z. B. wie
viel Vorlauf sie sich wünscht und ob sie kompakte oder ausführliche Pläne bevorzugt.

**An die Helfer:** Aus Zu- und Absagen lernt der Agent Vorlieben. Ein Beispiel: *„Ali sagt
Samstagabend fast immer ab, Sara übernimmt gern das Catering.“* Ali wird dann seltener für
Samstagabend vorgeschlagen, Sara öfter für das Catering. Dabei gelten feste Grenzen:
- Es entstehen **Vorlieben, keine Bewertungen**. Es gibt kein Ranking, keine „Zuverlässigkeits-Note“
  und keine Konsequenzen.
- Jeder Helfer sieht, was der Agent über ihn gelernt hat, und kann es ändern oder löschen.

### 3.6 Dynamik zwischen Events (Event-Radar)

Bevor der Agent plant, schaut er auf das Umfeld des neuen Events. Die Analyse rechnet der Code, das
LLM erklärt das Ergebnis:

| Dynamik | Was der Agent erkennt | Beispiel |
|---|---|---|
| **Belastung über Events hinweg** | Dieselben Helfer sind in kurz aufeinanderfolgenden Events eingeteilt, die Absagen steigen | „4 von 6 Helfern sind am 31.10. beim Herbstfest. Wer zwei Events in 7 Tagen hat, sagt beim zweiten deutlich öfter ab.“ |
| **Konkurrenz um Ressourcen** | Zwei Events brauchen denselben Raum, dasselbe Material oder dieselben Leute | „Beamer 1 ist am 06.11. schon beim Infoabend verplant.“ |
| **Abhängigkeiten** | Ein Event baut auf einem anderen auf | „Teilnehmer des Workshops kommen aus dem Infoabend am 23.10., dort haben sich 18 angemeldet.“ |
| **Übertragbare Lektionen** | Was bei ähnlichen Events gelernt wurde, gilt auch hier | „Beim letzten Workshop fehlte ein Protokollant. Ich habe die Aufgabe ergänzt.“ |
| **Muster** | Wochentag, Ferien, Saison | „Freitags-Events hatten im Schnitt 30 % weniger Helfer.“ |

Das Ergebnis ist ein kurzer **Radar-Hinweis** über dem Plan, wenn möglich mit Alternative:
*„Workshop eine Woche später?“* oder *„Andere Helfer vorgeschlagen.“*

### 3.7 Nachverfolgen

Der `--trigger` aus UE06 erinnert vor den Fristen an offene Aufgaben. Bei einer Absage schlägt er
Ersatz vor, unter Beachtung der Regeln und des Gelernten.

### 3.8 Autonomie in Stufen

Im Regelwerk steht, was der Agent allein darf. Am Anfang darf er nur lesen, analysieren und
erinnern. Alles andere braucht eine Freigabe: Zuweisen, Eintragen, Vorlagen ändern und **etwas
lernen**. Das passt zu den Modi `preview` und `direct` aus UE05: Lena kann einzelne Aktionen
später auf `direct` stellen.

## 4. Designprinzipien für einen lernenden Agenten

Die Prinzipien folgen den Guidelines von Amershi et al. (2019).

| Prinzip | Umsetzung | Guideline |
|---|---|---|
| **Lernen ist sichtbar** | Eine Ansicht „Was ich gelernt habe“: jede Lektion und Präferenz mit Herkunft, z. B. „aus 3 Korrekturen am 12.10., 19.10. und 2.11.“ | G11, G13 |
| **Lernen braucht Zustimmung** | Gelerntes wird erst nach einem Ja aktiv. Die Antwort „nur dieses Mal“ verhindert, dass ein Einzelfall zur Regel wird. | G14, G15 |
| **Herkunft jeder Zeile** | Jede Zeile im Plan zeigt, woher sie kommt: Vorlage, Regel, Gelerntes oder Radar | G11 |
| **Korrektur pro Zeile** | Einzelne Zeilen sind änderbar (z. B. „6: Lena“), statt nur Ja oder Nein. Die Korrektur ist gleichzeitig Lernsignal. | G9 |
| **Folgen zeigen** | „Bei Freigabe: 1 Event, 7 Aufgaben, 2 Buchungen eintragen, 4 Personen benachrichtigen“ | G16 |
| **Vergessen können** | Lektionen verblassen nach 6 Monaten ohne Bestätigung. Es gibt „Gelerntes zurücksetzen“ global und pro Eintrag. | G17 |
| **Kaltstart ehrlich** | Ohne Historie arbeitet der Agent nur mit Vorlage und Regeln und sagt: „Ich habe noch nichts gelernt.“ | G2 |
| **Rechnen in Code** | Zuweisung, Statistik und Radar rechnet Python. Das LLM versteht Anfragen, entwirft Prozesse und erklärt. | – |
| **Keine Bewertung von Menschen** | Nur Vorlieben. Helfer sehen ihr eigenes Profil und können es ändern. | – |

## 5. Beispielablauf

```text
> python -m agent "Plane einen Workshop-Tag am 6.11.2026 für 30 Anmeldungen."

📡 Radar
 • Herbstfest am 31.10.: Ali, Sara, Jonas und Mia sind dort eingeteilt.
   Wer 2 Events in 7 Tagen hat, sagt beim zweiten öfter ab (3 von 5 Fällen).
   → Ich habe für diese vier höchstens eine kleine Aufgabe vorgesehen.
 • Beamer 1 ist am 06.11. beim Infoabend verplant → Beamer 2.

Plan: Workshop-Tag, Fr 06.11.2026, 09:00–16:00 (Vorlage „workshop“ v3)

 #  Aufgabe                  Wann           Wer     Ressource   Herkunft / Warum
 1  Raum buchen              sofort         –       Raum 2.14   gelernt: ~70 % kommen → 25 Plätze reichen
 2  Catering bestellen       bis 30.10.     Sara    –           gelernt: 7 Tage Vorlauf (2× zu spät)
 3  Technik aufbauen         06.11. 08:00   Jonas   Beamer 2    deine Präferenz: Jonas für Technik
 4  Gäste empfangen          06.11. 08:45   Tom     –           Regel: max. 2 Aufgaben; Tom frei
 5  Moderation               06.11. 09:00   Lena    –           Vorlage
 6  Protokoll                06.11. 09:00   OFFEN   –           gelernt: fehlte beim letzten Workshop; niemand frei
 7  Raum aufräumen           06.11. 16:00   Ben     –           Vorlage; Ben, weil Radar Sara entlastet

 ⚠ 1 offene Aufgabe (6).
 Bei Freigabe: 1 Event, 7 Aufgaben, 2 Buchungen eintragen, 5 Personen benachrichtigen.

[j] freigeben   [n] verwerfen   [Nr: Änderung] z. B. "6: Lena"   >  6: Mia

💡 Du hast „Protokoll“ jetzt 3× an Mia gegeben. Soll ich Mia künftig dafür vorschlagen?
   [ja / nein / nur dieses Mal]  >
```

Nach dem Event:

```text
> python -m agent "Rückblick Workshop 6.11.: 22 Gäste, Aufbau hat 90 Minuten gedauert, Namensschilder fehlten."

💡 Vorschläge für die Vorlage „workshop“:
 1. Aufbau 90 statt 60 Minuten einplanen (2. Mal länger)          [ja / nein]
 2. Neuer Schritt „Namensschilder drucken, 2 Tage vorher“          [ja / nein]
 3. Teilnahmequote aktualisiert: 73 % (bisher 70 %)                [nur zur Info]
```

## 6. Umsetzung auf Basis des Übungs-Repos

Den Agent-Loop, die Freigabe (`approval.py`), das Logging, die Guards, die Safeguards und den
Trigger nutzt ihr weiter. Neu hinzu kommen:

| Datei | Inhalt |
|---|---|
| `data/staff.json`, `data/resources.json` | Personen (Fähigkeiten, Verfügbarkeit), Räume und Material |
| `data/rules.json` | Regelwerk und Autonomie-Stufen |
| `data/templates/*.json` | Prozessvorlagen mit Versionsnummer |
| `data/history.json` | **vorbefüllt**: ca. 6 vergangene Events mit Plan, Zu- und Absagen und Rückblick |
| `var/feedback.jsonl` | Korrekturen aus dem Freigabedialog (für die Demo mit 2–3 Einträgen vorbefüllt) |
| `var/learned.json` | aktive Lektionen und Präferenzen, jeweils mit Herkunft und Datum |
| `agent/planner.py` | Zuweisung unter Regeln, Gelerntem und Radar-Hinweisen, mit Begründung pro Zeile |
| `agent/learning.py` | Historie und Feedback → Kandidaten für Lektionen und Präferenzen (reine Statistik) |
| `agent/dynamics.py` | Event-Radar: Belastung, Konkurrenz, Abhängigkeiten, Muster |
| `agent/tools/planning.py` | Lese-Tools: `get_template`, `list_staff`, `list_resources`, `get_event_history`, `analyse_dynamics`, `propose_plan` |
| `agent/tools/process.py` | `draft_process` (LLM-Entwurf, Strukturprüfung in Code) |
| `agent/tools/commit.py` | `commit_plan`, `save_template`, `adopt_learning`, `record_debrief` |

In `IRREVERSIBLE_TOOLS` kommen `commit_plan`, `save_template` und `adopt_learning`. Damit läuft
alles, was der Agent dauerhaft verändert, auch sein eigenes Lernen, über dieselbe Freigabe.

**Warum die Historie vorbefüllt ist:** In 4 Stunden lassen sich keine 6 Events durchspielen. Die
vorbefüllte Historie macht das Lernen in der Demo sofort sichtbar. Der Rückblick zeigt dann live, wie
ein neues Event hinzukommt.

## 7. Umfang und Zeitplan für 4 Stunden

Das Konzept ist ehrgeizig. Deshalb gibt es eine klare Priorisierung. Was **Muss** ist, ergibt
bereits eine vollständige Demo.

| Priorität | Inhalt |
|---|---|
| **Muss** | Planen unter Regeln · Freigabe mit Zeilen-Korrektur · Lektionen aus der Historie (Vorlauf, Teilnahmequote) · Präferenz aus Korrekturen mit Ja/Nein · Radar: Belastung und Ressourcenkonkurrenz · Herkunft jeder Zeile |
| **Soll** | Prozessentwurf für einen neuen Eventtyp · Rückblick live erfassen · Vorlagen-Änderungsvorschläge · Helfer-Vorlieben aus Absagen |
| **Kann** | Trigger-Erinnerungen und Ersatzsuche · Vergessen nach 6 Monaten · Ansicht „Was ich gelernt habe“ als eigenes Kommando |

| Zeit | Person A | Person B | Person C | Person D |
|---|---|---|---|---|
| 0:00–0:30 | *alle: Persona, Szenario, Datenformat festlegen* | | | |
| 0:30–2:00 | `planner.py` + Regeln | `learning.py` + `dynamics.py` | Freigabedialog, Zeilen-Korrektur, Lernfrage, `commit`-Tools | Mock-Daten (Historie!), Vorlagen, Testskript |
| 2:00–2:30 | *alle: zusammenführen, Demo-Ablauf aus Abschnitt 5 durchspielen* | | | |
| 2:30–3:15 | *alle: Mini-Usability-Test (Abschnitt 8)* | | | |
| 3:15–3:45 | wichtigste Erkenntnis umsetzen | | | Präsentation |
| 3:45–4:00 | *Präsentation: Persona → Lernkreislauf → Demo → Testergebnis → Ausblick* | | | |

Seid ihr nur zu dritt, übernimmt Person D die Daten in der ersten halben Stunde, und das Testskript
entfällt.

## 8. Mini-Evaluation (UCD)

Getestet wird mit 2–3 Personen aus anderen Gruppen, mit lautem Denken. Es gibt vier Aufgaben:

1. *„Plane den Workshop-Tag und gib ihn frei.“* (Wird der Plan samt Radar verstanden?)
2. *„Warum schlägt der Agent Jonas für die Technik vor?“* (Wird die Herkunft gefunden?)
3. *„Ali ist krank, gib die Technik jemand anderem.“* (Gelingt die Korrektur, und wird die Lernfrage
   verstanden?)
4. *„Der Agent hat etwas Falsches gelernt. Entferne es.“* (Ist die Kontrolle über das Lernen
   gegeben?)

**Messen** (Skala 1–5):

| Kriterium | Aussage |
|---|---|
| Vertrauen | „Ich würde diesem Plan ohne Nachprüfen zustimmen.“ |
| Kontrolle | „Die Entscheidung lag bei mir.“ |
| Nutzen des Gelernten | „Die gelernten Hinweise haben den Plan besser gemacht.“ |
| Unbehagen | „Der Agent weiß zu viel über die Leute.“ |

Dazu kommen Erfolg und Dauer pro Aufgabe sowie jede Stelle, an der die Person gezögert hat.

## 9. Abgrenzung zu den anderen Gruppen

Der **Kalender-Agent** (Gruppe 3) verwaltet Termine. Der Assistenz-Agent plant **Events als
Prozesse** mit Ressourcen und Menschen. Er **lernt über viele Events hinweg** und **passt sich an
die Menschen an**, die mit ihm arbeiten. Im Mittelpunkt steht, wie man einem lernenden Agenten
vertraut und ihn trotzdem steuert.

## 10. Offen, vor dem Start klären

- Gibt es von Bosch bzw. der Session Vorgaben zu Format, Abgabe oder Präsentationslänge?
- Dürfen wir auf dem Übungs-Repo aufbauen?
- Wie viele sind in Gruppe 2? Danach richtet sich die Aufteilung in Abschnitt 7.
