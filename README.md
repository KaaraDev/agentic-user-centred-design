# Assistenz-Agent für Vereins-Events (Gruppe 2)

Ein lernender Planungsassistent als Telegram-Bot. Er plant Events, entwirft Prozesse, teilt Leute und
Räume nach dem Regelwerk des Vereins ein und lernt aus vergangenen Events, aus Korrekturen und aus der
Dynamik zwischen Events. **Der Mensch entscheidet, auch darüber, was der Agent lernen darf.**

Das Konzept steht in [ASSISTENZ-AGENT-KONZEPT.md](ASSISTENZ-AGENT-KONZEPT.md). Diese README beschreibt die
Umsetzung.

## Was der Bot kann

| Konzept | Im Bot |
|---|---|
| Event planen (3.1) | „Plane einen Workshop-Tag am 6.11. für 30 Anmeldungen.“ → Planentwurf mit Radar, Herkunft pro Zeile und den Folgen der Freigabe |
| Korrektur pro Zeile | „6: Mia“, „3: Ben“, „1: Saal“, „6: offen“, „4: streichen“ – oder über die Buttons ✏️ Ändern → Zeile → Person |
| Regelwerk (3.3) | max. 2 Aufgaben pro Person, Abschließen nur mit Schlüssel, Abwesenheiten, keine Doppelbelegung; ein Regelverstoß braucht eine ausdrücklich bestätigte Ausnahme |
| Prozesse (3.2) | „Entwirf einen Prozess für einen Flohmarkt.“ → Entwurf vom Sprachmodell, Prüfung im Code (Rolle und Frist pro Schritt, keine Abhängigkeit im Kreis), Speichern als neue Version |
| Rückblick (3.4) | „Rückblick Workshop 6.11.: 22 Gäste, Aufbau hat 90 Minuten gedauert, Namensschilder fehlten.“ → Entwurf prüfen, speichern, danach Lernvorschläge |
| Anpassen an Nutzer (3.5) | Präferenzen aus Korrekturen (ab 3 gleichen), Vorlieben der Helfer aus Zu- und Absagen; Helfer sehen und löschen ihr eigenes Profil (/profil) |
| Event-Radar (3.6) | Belastung über Events hinweg (mit Statistik), Ressourcen-Konkurrenz, Abhängigkeiten, Muster, Alternativtermin |
| Nachverfolgen (3.7) | Helfer bekommen ihre Aufgaben mit Begründung und sagen per Button zu oder ab; bei Absage schlägt der Bot Ersatz vor; Erinnerungen vor Fristen und am Vortag; Rückblick-Frage nach dem Event; Ruhezeit 22–7 Uhr |
| Autonomie in Stufen (3.8) | /regeln: Plan eintragen, Vorlage speichern, Rückblick speichern jeweils „erst fragen“ oder „direkt“; Lernen fragt **immer** |
| Lernen sichtbar und vergessen | /gelernt: jede Lektion mit Herkunft und Datum, einzeln vergessen oder alles zurücksetzen; Gelerntes verblasst nach 6 Monaten ohne Bestätigung |

## Schnellstart

Voraussetzung: Python 3.11 oder neuer.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

In der `.env`:

1. **Sprachmodell**: `OPENAI_API_KEY` (z. B. derselbe Groq-Schlüssel wie im Übungs-Repo).
2. **Telegram-Bot anlegen**: in Telegram mit [@BotFather](https://t.me/BotFather) `/newbot` schreiben,
   Namen vergeben, den Token als `TELEGRAM_BOT_TOKEN` eintragen.
3. **Demo-Zeit**: `NOW=2026-10-20T09:00` – die vorbefüllte Historie und das Beispiel aus dem Konzept
   spielen im Herbst 2026. Die Uhr läuft ab diesem Zeitpunkt normal weiter.

Starten:

```powershell
python -m agent
```

4. **Organisatorin werden**: Dem Bot in Telegram `/start` schreiben. Er antwortet mit deiner Telegram-ID.
   Diese als `TELEGRAM_ORGANIZER_IDS` in die `.env` eintragen (mehrere mit Komma), Bot neu starten.
   Danach bist du **Lena**, die Organisatorin aus den Demo-Daten.
5. **Helfer einladen** (optional): `/einladen Jonas` erzeugt einen Einmal-Link. Wer ihn öffnet und auf
   Start tippt, ist in Telegram mit Jonas verknüpft und bekommt seine Aufgaben, Erinnerungen und
   Rückfragen. `/einladen Sara orga` lädt als Organisatorin ein.

Ohne Telegram geht alles auch im Terminal. Die Konsole hat einen eigenen Datenstand (`var/console/`),
simuliert alle Chats (Nachrichten an Helfer erscheinen als „📨 an Jonas“), und Buttons drückt man mit
`#Nummer`:

```powershell
python -m agent --console
```

```powershell
python -m agent --check
```

`--check` zeigt Agent-Zeit, Modell, Team, Vorlagen und ob der Bot-Token funktioniert.
`python -m agent --reset` setzt die Demo-Daten zurück (die Telegram-Verknüpfungen bleiben).

## Demo-Ablauf (Beispiel aus dem Konzept)

Mit `NOW=2026-10-20T09:00`, als Lena:

1. **„Plane einen Workshop-Tag am 6.11. für 30 Anmeldungen.“**
   Der Plan zeigt: erwartet 21–25 Gäste (gelernte Quote ~70 %) → Raum 2.14 reicht; Radar: Sara, Ali, Mia
   und Jonas sind am 31.10. beim Herbstfest, Ben und Mia am 6.11. beim Infoabend („3 von 5 Fällen sagen
   beim zweiten Event ab, sonst 4 von 31“), Beamer 1 ist verplant → Beamer 2, Alternativtermin 13.11.;
   Catering 7 statt 5 Tage vorher (gelernt), Jonas für Technik (deine Präferenz), Protokoll ergänzt
   (fehlte beim letzten Workshop) und **offen**, weil Mia entlastet wird und Eva im Urlaub ist.
2. **„Warum schlägst du Jonas für die Technik vor?“** → Erklärung aus der Herkunft der Zeile: deine
   Präferenz, gelernt aus 3 Korrekturen (mit Datum), dazu der Radar-Hinweis zum Beamer.
3. **„6: Mia“** → Mia übernimmt das Protokoll, mit Radar-Warnung. Weil es die dritte gleiche Korrektur ist,
   fragt der Bot: *„Soll ich Mia künftig für Protokoll vorschlagen?“* [Ja] [Nein] [Nur dieses Mal].
4. **✅ Freigeben** → Event eingetragen, verknüpfte Helfer bekommen ihre Aufgabe mit „Warum du“ und
   Zu-/Absage-Buttons.
5. **Absage durchspielen**: `/als Jonas` (nur für IDs aus `TELEGRAM_ORGANIZER_IDS`), `/meine`, 👎 Absage,
   `/als Lena` → der Bot schlägt Ersatz vor.
6. **Zeit vorspulen**: `/zeit 7.11.2026 10:00` → Erinnerungen und die Frage „Wie lief der Workshop-Tag?“.
7. **„Rückblick Workshop 6.11.: 22 Gäste, Aufbau hat 90 Minuten gedauert, Namensschilder fehlten.“**
   → Rückblick prüfen (änderbar mit „3: 95 min“, „2: verspätet“), 💾 speichern → Lernvorschläge:
   Aufbau 90 statt 60 Minuten, neuer Schritt „Namensschilder drucken“, „Parkplatz-Schild“ (zweimal
   spontan ergänzt), aktualisierte Teilnahmequote.
8. **„Plane noch einen Workshop am 27.11.“** → die neuen Lektionen stehen im Plan, jeweils mit Herkunft.
9. **/gelernt** → etwas vergessen (🗑) oder Verblasstes wieder aktivieren (♻️).
10. **„Entwirf einen Prozess für einen Flohmarkt.“** → Entwurf prüfen, als Vorlage v1 speichern.

## Befehle

| Organisation | |
|---|---|
| `/plan` | aktueller Planentwurf |
| `/events` | kommende Events (offene und unbeantwortete Aufgaben), fehlende Rückblicke, letzte Events |
| `/gelernt` | was der Agent gelernt hat, mit Herkunft; Vergessen und Zurücksetzen; offene Lernfragen |
| `/vorlagen`, `/vorlage workshop` | Prozessvorlagen mit Versionen und angewendeten Lektionen |
| `/team` | Fähigkeiten, Schlüssel, Abwesenheiten, Aufgaben in 30 Tagen (keine Bewertungen) |
| `/regeln` | Regelwerk und Autonomie-Stufen (umschaltbar) |
| `/einladen Name [orga]` | Einmal-Link, um eine Person mit Telegram zu verknüpfen |
| `/reset` | Demo-Daten zurücksetzen (mit Rückfrage) |
| **Alle** | |
| `/meine` | eigene Aufgaben mit Zusage, Absage, Erledigt |
| `/profil` | was der Agent über mich weiß; alles löschbar |
| `/neu` | Gesprächsverlauf leeren |
| `/hilfe`, `/id` | Hilfe, eigene Telegram-ID |
| **Demo** (nur IDs aus `TELEGRAM_ORGANIZER_IDS`) | |
| `/als Name` | als andere Person aus dem Team auftreten (z. B. Helfer-Sicht), zurück mit `/als Lena` |
| `/zeit [Datum Uhrzeit]` | Agent-Uhr anzeigen oder stellen, z. B. `/zeit 7.11.2026 10:00` |

Ohne Sprachmodell (kein API-Schlüssel oder Rate-Limit) funktionieren alle Befehle, Buttons, Korrekturen
wie „6: Mia“ sowie „freigeben“, „verwerfen“, „ja“, „nein“ und „nur dieses Mal“ weiterhin, denn das
erledigt der Code.

## Wie es funktioniert

**LLM schlägt vor, Code rechnet, Mensch entscheidet.**

```
Telegram ──► telegram/bot.py ──► chat.py (Engine) ──┬─► Befehle, Korrekturen, Buttons ──► actions.py ──► store.py (var/)
                 ▲                                  │                                       ▲
                 │                                  └─► loop.py (Agent) ◄─► Sprachmodell    │ nur per Button
                 │                                        └─► tools/ (lesen, Entwürfe) ─────┘ (oder Autonomie „direkt“)
                 └── trigger.py: Erinnerungen, Outbox, Ruhezeit
```

- **Das Sprachmodell** versteht die Anfrage, ruft Tools auf, entwirft Prozesse und fasst kurz zusammen.
  Seine Tools *lesen* und erzeugen *Entwürfe* (`propose_plan`, `change_plan_line`, `draft_process`,
  `record_debrief`, `explain_line`, `show_learned` …). Keines davon trägt etwas ein, speichert eine Vorlage
  oder lernt etwas.
- **Der Code** (`planner.py`, `learning.py`, `dynamics.py`, `process.py`) rechnet: Zuweisung unter Regeln,
  Statistik aus der Historie, Radar, Strukturprüfung. Jede Planzeile trägt ihre Herkunft
  (📄 Vorlage, ⚖️ Regel, 🧠 gelernt, ⭐ Präferenz, 📡 Radar, ✏️ Korrektur). Karten und Erklärungen erzeugt
  ebenfalls der Code (`render.py`), nicht das Modell.
- **Der Mensch** entscheidet per Button. Dauerhafte Änderungen gibt es nur in `actions.py`, aufgerufen von
  einem Button (oder bei Autonomie „direkt“, die die Organisatorin selbst einstellt). Lernen fragt immer.

Absicherungen um das Modell (aus dem Übungs-Repo übernommen und erweitert):

- `safeguards.py` prüft jedes Tool-Ergebnis auf versteckte Anweisungen (indirect prompt injection) und hält
  verdächtige Absätze zurück.
- `guards.py` schickt eine Antwort zurück, wenn sie behauptet, etwas sei eingetragen, gespeichert oder
  verschickt worden (das kann nur ein Button), wenn sie eine angezeigte Karte nacherzählt oder wenn sie in
  der falschen Sprache ist.
- Warum-Fragen beantwortet die im Code erzeugte Erklärung (`explain_line`); im Test hat das Modell beim
  Nacherzählen eigene Gründe ergänzt.
- `change_plan_line` prüft, ob die Person zur Zeile passt (Fähigkeit), und nimmt die Zeile auch über ihren
  Titel („Protokoll“) statt nur über die Nummer.

## Was der Agent lernt und wann

Alle Schwellen stehen in `data/rules.json` (`learning`). Gelernt wird nur nach einem Ja.

| Art | Signal | Schwelle |
|---|---|---|
| Präferenz der Organisatorin | gleiche Korrektur (Fähigkeit → Person) | 3×, Frage direkt nach der dritten Korrektur |
| Vorlauf | Frist-Aufgabe verspätet | 2× |
| Dauer | Vor-Ort-Aufgabe dauerte länger (≥ 15 min) | 2× |
| Neuer Schritt | spontan ergänzt / fehlte | 2× / 1× (aus dem Rückblick) |
| Teilnahmequote | Gäste je Anmeldung aus den Rückblicken | wird nach jedem Rückblick aktualisiert |
| Vorliebe eines Helfers | selbst gemeldet / abgesagt (Wochentag und Tageszeit) | 2× / 3× bei ≥ 75 % Absagen |

„Nur dieses Mal“ markiert die auslösende Korrektur als Einzelfall: Sie zählt nicht mehr zum Muster.
Eine abgelehnte oder vergessene Lektion wird erst wieder vorgeschlagen, wenn mindestens zwei neue Belege
hinzukommen. Lektionen, die 6 Monate nicht bestätigt wurden, verblassen und werden nicht mehr genutzt.
Bestätigt wird eine Lektion, wenn ein Plan mit ihr unverändert freigegeben wird.

## Rollen und Datenschutz

- **Nur verknüpfte Personen**: Organisatoren über `TELEGRAM_ORGANIZER_IDS` oder Einladung, Helfer über
  Einmal-Links. Unbekannte bekommen nur ihre eigene ID. Nur private Chats.
- **Helfer sehen nur sich selbst**: eigene Aufgaben, eigenes Profil. Die Begründung „Warum du“ wird für
  Helfer gefiltert und nennt keine anderen Personen (wer entlastet wurde, wer abgesagt hat).
- **Keine Bewertungen**: nur Vorlieben. Helfer können alles, was der Agent über sie weiß, löschen und
  eigene Vorlieben nennen („Samstagabends kann ich nicht“).
- **Ruhezeit**: Nachrichten an andere entstehen in einer Outbox und gehen zwischen 22 und 7 Uhr nicht raus.
- **Protokoll**: `logs/audit.jsonl` hält jede Entscheidung eines Menschen und jede Änderung fest
  (Freigaben, Korrekturen, Ausnahmen, Lernentscheidungen, Vergessen, Benachrichtigungen); pro Modelllauf
  gibt es eine Datei mit Tool-Aufrufen, zurückgehaltenen Absätzen und Guard-Korrekturen.

## Daten

| Ordner | Inhalt |
|---|---|
| `data/` (versioniert) | `staff.json` (8 Personen mit Fähigkeiten, Schlüssel, Abwesenheiten), `resources.json` (Räume, Material), `rules.json` (Regelwerk, Lernschwellen, Autonomie), `templates/` (Workshop v3, Infoabend v2, Fest v4) und die Startwerte von `history.json` (11 Events), `learned.json`, `feedback.jsonl` |
| `var/` (git-ignoriert) | der laufende Stand: Historie, Gelerntes, Korrekturen, Entwürfe, Telegram-Verknüpfungen, Outbox, gespeicherte Vorlagen-Versionen |
| `logs/` (git-ignoriert) | Audit-Log und Modellläufe |

Beim ersten Start wird `var/` aus `data/` angelegt. `/reset` oder `--reset` stellt den Ausgangsstand wieder
her.

## Sprachmodell

Jeder OpenAI-kompatible Endpunkt funktioniert (`OPENAI_BASE_URL`, `MODEL`, `OPENAI_API_KEY`). Getestet mit
Groq:

- `openai/gpt-oss-120b` (Voreinstellung in `.env.example`): Zusammenfassungen und Tool-Aufrufe waren im
  Test zuverlässig.
- `openai/gpt-oss-20b` funktioniert ebenfalls, hat im Test aber öfter falsche Zeilen gewählt oder Gründe
  erfunden; die Prüfungen im Code fangen das ab, die Antworten wirken trotzdem holpriger.

Bei einem Rate-Limit wartet der Bot (und sagt das einmal), insgesamt höchstens `MAX_WAIT_S` Sekunden.

## Projektstruktur

```
agent/
  __main__.py      Start: Telegram, --console, --check, --reset
  config.py        Einstellungen aus .env
  clock.py         Zeitzone, Demo-Uhr, deutsche Datumsformate
  store.py         Daten in data/ und var/ (atomar geschrieben, threadsicher)
  planner.py       Zuweisung unter Regeln, Gelerntem und Radar, Herkunft pro Zeile
  learning.py      Statistik aus Historie und Korrekturen → Lernvorschläge, Verblassen
  dynamics.py      Event-Radar
  process.py       Strukturprüfung neuer Prozesse, Versionen
  actions.py       alle dauerhaften Änderungen (nur per Button bzw. Autonomie)
  render.py        Karten, Ansichten und Buttons (Telegram-HTML)
  chat.py          Gesprächslogik, unabhängig von Telegram
  loop.py          Agent-Schleife mit dem Sprachmodell
  llm.py           Modellzugriff mit Retry und Rate-Limit-Behandlung
  prompts.py       alle Texte an das Modell
  guards.py        Prüfungen der Modellantwort
  safeguards.py    Prüfung der Tool-Ergebnisse (Prompt Injection)
  trigger.py       Erinnerungen, Rückblick-Fragen, Outbox mit Ruhezeit
  log.py           Audit-Log und Lauf-Logs
  tools/           Tools des Modells: planning.py (Organisation), helper.py (Helfer)
  telegram/        api.py (Bot-API über urllib), bot.py (Long Polling, Worker, Ticker)
  console.py       Terminal statt Telegram
data/              Stammdaten, Regelwerk, Vorlagen, vorbefüllte Historie
```

## Abweichungen vom Konzept

- `commit_plan`, `save_template`, `adopt_learning` und das Speichern des Rückblicks sind **keine Tools des
  Modells**, sondern Button-Aktionen. Das ist strenger als eine Freigabe-Abfrage vor einem Tool-Aufruf: Das
  Modell kann diese Aktionen gar nicht auslösen.
- Die Historie hat 11 statt 6 Events, damit Radar-Statistik und Lernsignale (Absagen, Verspätungen,
  Korrekturen) für die Demo reichen.
- Buchungen von Räumen und Material sind Einträge im Plan; ein externes Buchungssystem ist nicht angebunden.
- Ein Verein, eine Zeitzone, Daten in JSON-Dateien (ein Prozess). Für einen Verein reicht das; für mehrere
  wäre eine Datenbank der nächste Schritt.

## Betrieb auf einem Server

Der Bot holt Nachrichten per Long Polling. Er braucht deshalb keine Portfreigabe und keine eigene Domain,
nur ausgehendes HTTPS zu Telegram und zum Sprachmodell. Es darf nur **eine** Instanz pro Bot-Token laufen:
Läuft er auf dem Server, nicht gleichzeitig lokal starten.

**Deployment (CI/CD):** Jeder Push auf `main` startet [.github/workflows/deploy.yml](.github/workflows/deploy.yml).

1. *check*: Python 3.14 installieren, Abhängigkeiten, `compileall`, `python -m agent --check`.
2. *deploy*: per SSH als Nutzer `ahai` auf den Server. Der Schlüssel darf dort nur
   [deploy/deploy.sh](deploy/deploy.sh) ausführen: Code auf `origin/main` setzen, Abhängigkeiten
   installieren, Dienst neu starten und prüfen, ob er läuft.

| Auf dem Server | |
|---|---|
| `/opt/ahai-agent/app` | Checkout des Repos, darin `.env` (nur dort, Rechte 600), `var/` und `logs/` – bleiben bei jedem Deployment erhalten |
| `/opt/ahai-agent/venv` | Python-Umgebung |
| `ahai-agent.service` | systemd-Dienst ([deploy/ahai-agent.service](deploy/ahai-agent.service)), darf nur `var/` und `logs/` schreiben, max. 300 MB RAM |

GitHub-Secrets: `DEPLOY_SSH_KEY` (privater Deploy-Schlüssel), `DEPLOY_KNOWN_HOSTS` (Host-Schlüssel des
Servers), `DEPLOY_HOST`. Die einmalige Einrichtung steht in [deploy/setup-server.sh](deploy/setup-server.sh).
Ändert sich `deploy.sh` oder die Unit, muss das Setup-Skript erneut laufen (die laufenden Kopien liegen
außerhalb des Checkouts).

Auf dem Server (als root):

```bash
nano /opt/ahai-agent/app/.env          # Token, API-Schlüssel, Organisator-IDs
systemctl restart ahai-agent
journalctl -u ahai-agent -f            # Log
```

Die Demo-Uhr (`NOW`, `/zeit`) wird in `var/settings.json` gespeichert und läuft über Neustarts und
Deployments weiter; `/reset` startet sie wieder bei `NOW`.
