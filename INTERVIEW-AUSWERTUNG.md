# Interview-Auswertung: Probleme und Requirements

*User-Centred Design, Gruppe 2 · Grundlage: 8 Befragte (P1–P8), siehe [INTERVIEW-ANTWORTEN.md](INTERVIEW-ANTWORTEN.md)*

## 1. Kernergebnis

Am deutlichsten zeigen sich vier Probleme: **zu wenige oder ausfallende Helfende**, die
**Belastung der planenden Person**, ein **fehlender gemeinsamer Überblick** und **Unvorhergesehenes, auch
durch Externe**. Ein Planungsassistent sollte also vor allem helfen, Aufgaben zu besetzen, Ausfälle
aufzufangen und alle auf demselben Stand zu halten.

## 2. Vorgehen

1. Aussagen nach Themen gruppiert.
2. Probleme (etwas läuft schief oder wird als schwierig beschrieben) von Arbeitsweisen (so machen es die
   Leute) getrennt.
3. Aus beidem Requirements abgeleitet, jeweils mit Beleg.

**Belegstärke:** *erlebt* = als eigene Erfahrung geschildert, *genannt* = allgemein als wichtig oder
schwierig genannt, *indirekt* = von uns aus der Aussage geschlossen.

## 3. Identifizierte Probleme

### Übersicht

| Nr. | Problem | Belege | Personen |
|---|---|---|---|
| **A** | Helfende fehlen oder fallen aus | P6 erlebt · P4 genannt · P3 indirekt | 3 |
| **B** | Die planende Person ist stark belastet | P4, P6 erlebt · P5 genannt | 3 |
| **C** | Gemeinsamer Überblick und Informationsstand fehlen | P6 genannt · P2, P7 indirekt | 3 |
| **D** | Unvorhergesehenes und Abhängigkeit von Externen | P1, P4, P8 genannt | 3 |
| **E** | Der Eventtag ist zeitlich schlecht abgestimmt | P6 erlebt · P4 indirekt | 2 |
| **F** | Neue Helfende brauchen Unterstützung | P5 genannt | 1 |

### A: Helfende fehlen oder fallen aus

- P6: Beim Dreikönigsschießen gab es zu wenige Helfer. „Genug Leute finden“ ist wichtig.
- P4: Darsteller und Mitarbeiter sagen kurzfristig ab.
- P3: Man fragt ab, wer Zeit hat, und sucht nach Ersatz.

### B: Die planende Person ist stark belastet

- P6: Der Planer war am Limit.
- P4: Die Organisation war stressig, dazu das Stichwort Zeitmanagement.
- P5: Schwierig wird es, wenn viel gemanagt werden muss. Bei wenigen Leuten ist es weniger stressig.

### C: Gemeinsamer Überblick und Informationsstand fehlen

- P6: Alle müssen auf dem aktuellen Stand sein. Protokolle wären wichtig, gibt es aber selten.
- P7: Wünscht sich Überblick über Gemachtes und Geplantes, „keine Überraschung“.
- P2: Die Kommunikation muss am Eventtag erhalten bleiben.

### D: Unvorhergesehenes und Abhängigkeit von Externen

- P8: Externe Anbieter können Probleme mit Fristen machen.
- P4: Die Location kann kurzfristig absagen, das Wetter ist ein Risiko.
- P1: Am Eventtag muss man unvorhergesehene Probleme erkennen und lösen.

### E: Der Eventtag ist zeitlich schlecht abgestimmt

- P6: „Chaos“, weil sich Pünktlichkeit nicht erzwingen ließ. In manchen Bereichen wurde noch aufgebaut,
  während andere schon liefen.
- P4: Stichwort Zeitmanagement, ohne nähere Erklärung.

### F: Neue Helfende brauchen Unterstützung

- P5: Neulingen muss man oft aushelfen.

### Mögliche Zusammenhänge

*Unsere Interpretation, in weiteren Interviews zu prüfen:* Fehlende Helfende (A) und fehlender Überblick
(C) könnten die Belastung der planenden Person (B) verstärken. Bei P6 treten A, B und E beim selben Event
auf.

## 4. Arbeitsweisen

Das sind keine Probleme, sondern Gewohnheiten, an die sich eine Lösung anpassen sollte.

| Beobachtung | Personen |
|---|---|
| Am Anfang stehen Eckdaten: wie viele Leute, Umfang, Ort, Termin | P1, P2, P4, P5, P6 |
| Man baut auf Früherem auf: Liste vom letzten Jahr, vorhandenes Material, eingespieltes Team | P5, P6, P7 |
| Aufgaben werden nach Fähigkeiten verteilt | P1, P2, P6 |
| Helfende melden sich freiwillig oder tragen sich selbst ein | P2, P8 |
| Aufgaben werden im Meeting oder Gremium verteilt | P3, P6, P7 |
| Abstimmung läuft über WhatsApp, Discord und persönliche Treffen | P1, P2 |

## 5. Requirements

**Priorität:**
- **Muss:** setzt direkt an einem Problem an, das drei Personen betrifft (A bis D).
- **Soll:** ergänzt ein solches Problem oder stützt sich auf mindestens zwei Personen.
- **Kann:** stützt sich nur auf eine Person.

### Funktionale Requirements

| Nr. | Das System soll … | Problem | Belege | Priorität |
|---|---|---|---|---|
| **R1** | je Aufgabe den Helferbedarf festhalten und unbesetzte Aufgaben früh anzeigen | A | P3, P4, P6 | Muss |
| **R2** | die Verfügbarkeit der Helfenden abfragen und bei der Planung berücksichtigen | A | P1, P3 | Muss |
| **R3** | bei einer Absage die betroffenen Aufgaben zeigen und Ersatz vorschlagen | A, B | P3, P4 | Muss |
| **R4** | aus den Eckdaten eines Events (Art, Größe, Dauer) eine Aufgabenliste als Entwurf erstellen | B | P4, P5, P6 | Muss |
| **R5** | jederzeit zeigen, was erledigt, offen und geplant ist und wer zuständig ist | B, C | P5, P6, P7 | Muss |
| **R6** | Betroffene über Änderungen informieren | C | P2, P6 | Muss |
| **R7** | Fristen externer Anbieter erfassen und rechtzeitig erinnern | D | P4, P8 | Muss |
| **R8** | für Risiken wie Wetter oder Ausfall der Location einen Ersatzplan festhalten | D | P1, P4 | Soll |
| **R9** | einen Zeitplan für den Eventtag erstellen: Treffpunkte, Aufbau, Schichten, Abbau | E | P3, P6 | Soll |
| **R10** | Aufgaben passend zu Fähigkeiten vorschlagen | A | P1, P2, P6 | Soll |
| **R11** | mehrere Wege der Verteilung erlauben: selbst eintragen, anfragen, gemeinsam zuweisen | A | P2, P3, P7, P8 | Soll |
| **R12** | frühere Events als Grundlage nutzen (Aufgaben, Personen, Material) | B | P6, P7 | Soll |
| **R13** | Beschlüsse aus Besprechungen kurz festhalten | C | P6 | Kann |
| **R14** | am Eventtag zeigen, welche Bereiche startklar sind | E | P6 | Kann |
| **R15** | neuen Helfenden ihre Aufgabe verständlich erklären | F | P5 | Kann |

### Nicht-funktionale Requirements

| Nr. | Requirement | Begründung | Belege |
|---|---|---|---|
| **N1** | Die Nutzung passt zu Kanälen, die die Beteiligten schon verwenden | WhatsApp und Discord sind im Einsatz | P1, P2 |
| **N2** | Der Aufwand für die planende Person sinkt und steigt nicht | Sie ist bereits stark belastet | P4, P5, P6 |
| **N3** | Kleine und mehrtägige Events sind abbildbar | Die Events reichen vom Abend bis zum mehrtägigen Fest | P3, P6 |

## 6. Abgleich mit dem bisherigen Konzept

Die Pain Points in [ASSISTENZ-AGENT-KONZEPT.md](ASSISTENZ-AGENT-KONZEPT.md) entstanden vor den Interviews.

| Annahme im Konzept | Ergebnis der Interviews |
|---|---|
| Wissen geht verloren | **Teilweise gestützt:** Protokolle fehlen oft (P6). Dass jemand aufhört, wurde nicht genannt. |
| Aufgaben werden vergessen | **Nicht genannt.** Nahe daran ist nur der Wunsch nach Überblick (P7). |
| Dieselben Fehler passieren immer wieder | **Nicht genannt.** P8 macht am Ende eine Evaluation. |
| Helfer brennen durch dicht liegende Events aus | **Nicht genannt.** Belastet ist eher die planende Person (P4, P5, P6). |
| Raum oder Material sind doppelt verplant | **Nicht genannt.** |

„Nicht genannt“ heißt nicht widerlegt, denn wir haben bewusst nicht danach gefragt.

### Was das für den Agenten bedeutet

Der Stand stammt aus der README, nicht aus einem Test des Bots.

| Stand | Requirements |
|---|---|
| **Beschrieben** | R3 (Ersatz bei Absage), R4 (Vorlagen und Prozessentwurf), R10 (Fähigkeiten), R12 (Historie) |
| **Teilweise beschrieben** | R1 (offene Aufgaben), R2 (Abwesenheiten), R5 (`/events`), R6 (Aufgaben und Erinnerungen), R7 (Fristen, aber nichts speziell für Externe), R9 (Uhrzeiten je Aufgabe), R11 (Zuweisung mit Zu- und Absage), R15 (Aufgabe mit „Warum du“) |
| **Nicht beschrieben** | R8 (Ersatzplan), R13 (Beschlüsse), R14 (startklare Bereiche) |

**Empfehlungen:**

1. **Ersatzsuche und Erinnerungen hochstufen.** Im Konzept stehen sie unter „Kann“, in den Interviews
   gehören sie zu den wichtigsten Themen.
2. **Lernen dem Nutzen unterordnen.** Niemand hat sich ein lernendes System gewünscht. Begründen lässt es
   sich über R12 und N2: Früheres wiederverwenden und weniger Aufwand haben.
3. **Den Kanal prüfen.** Der Bot läuft über Telegram, genannt wurden aber WhatsApp und Discord.

## 7. Grenzen der Auswertung

- **Kleine Stichprobe:** Acht Personen zeigen Themen, aber keine Häufigkeiten.
- **Nicht nur Vereine:** Dabei sind auch eine private Feier (P2) und eine Firmenfeier (P4). Vereinsarbeit
  ist nur bei P3 klar erkennbar.
- **Kurze Notizen:** Vieles liegt nur als Stichpunkt vor, einige Belege sind deshalb indirekt.
- **Lücken:** P1, P2, P3 und P6 haben keine Antwort zu Frage 5, P6 auch keine zu Frage 4.

**Für weitere Interviews offen:**

- Wie gehen Vereinsleitungen konkret mit kurzfristigen Absagen um?
- Was genau belastet die planende Person am meisten?
- Woran merkt man, dass jemand nicht auf dem aktuellen Stand ist?
