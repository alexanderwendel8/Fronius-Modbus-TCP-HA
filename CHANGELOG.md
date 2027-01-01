**Deutsch** | [English](CHANGELOG.en.md)

# Changelog

## Unveröffentlicht

## 0.2.7

Schneller wieder da nach einem kurzen Verbindungsausfall, ohne ERROR-Pakete im Log. Geprüft mit der
Vorabversion 0.2.7b1 am echten Symo GEN24 8.0 (Testsystem): Bei einem nächtlichen Netzwerkausfall am
01.01.2027 waren die Werte nach 85 Sekunden wieder da (mit 0.2.6 auf dem anderen System erst nach
6 Minuten), der neue Hinweis stand im Log, und die Meldungen „transaction_id … but got id“ blieben aus.

### Behoben

- Bleibt eine Antwort aus, wird die Verbindung getrennt und bei der nächsten Abfrage neu aufgebaut.
  Bisher landete eine verspätete Antwort bei der nächsten Anfrage; pymodbus verwarf sie mit „request ask
  for transaction_id=… but got id=…“ samt Datenpaket als ERROR im Log (am GEN24 beobachtet).
- GEN24, Tauro und Verto: Antwortet der Wechselrichter nicht, lautet der Hinweis im Log „Netzwerk oder
  Neustart des Wechselrichters?“ statt „bei Datamanager-Geräten nachts üblich“, und nach drei
  Fehlversuchen wird jede Minute statt alle 5 Minuten nachgesehen. Ein kurzer Ausfall dauerte so bisher
  bis zu 6 Minuten. Datamanager-Geräte bleiben bei 5 Minuten.

### Dokumentation und Entwicklung

- README: weitere Tests mit 0.2.6 am echten Symo GEN24 8.0 eingetragen – *Nur laden* und die
  Entladegrenze in Watt (Netzladung mit 3 kW bis zum Ziel-Ladestand per Automation).
- Release-Workflows: GitHub Action `softprops/action-gh-release` auf v3.1.1 (Fehlerkorrekturen).

## 0.2.6

Bequemere Speichersteuerung: fertige Speichermodi, Zwangsleistung und Grenzen in Watt. Dazu eine wichtige
Korrektur: Speichervorgaben endeten am GEN24 nach der Rückfallzeit, jetzt hält die Integration sie aktiv.
Geprüft über die Vorabversionen 0.2.6b1–b2 am echten Symo GEN24 8.0 (Testsystem): *Halten*,
*Zwangsladen*, *Zwangsentladen* und *Automatisch* wirken, eine Vorgabe hält länger als die Rückfallzeit.
*Nur laden*, *Nur entladen* und die Grenzen in Watt sind nur mit automatisierten Tests geprüft.

### Neu

- Auswahl **Speichermodus** (mit „Steuerung erlauben“ und Speicher): *Automatisch*, *Nur laden*,
  *Nur entladen*, *Halten*, *Zwangsladen* und *Zwangsentladen* setzen Lade- und Entladegrenze samt
  Schaltern passend, nach den Beispielen im Fronius-Handbuch. Der angezeigte Modus wird aus den Registern
  erkannt; einzeln anders gesetzte Grenzen erscheinen als *Eigene Grenzen*.
- Zahl **Batterie-Zwangsleistung** (W) für die beiden Zwangsmodi; eine Änderung wirkt im laufenden
  Zwangsmodus sofort.
- Lade- und Entladegrenze zusätzlich in Watt: **Batterie-Ladegrenze (Leistung)** und
  **Batterie-Entladegrenze (Leistung)**, umgerechnet über die Speicher-Nennleistung `WChaMax`.

### Behoben

- Lade- und Entladegrenze des Speichers endeten am GEN24 nach der Rückfallzeit (Standard 5 Minuten),
  obwohl Home Assistant lief: Lesezugriffe verlängern den Timer dort nicht, anders als im Handbuch
  beschrieben. Aktive Vorgaben werden jetzt nach der halben Rückfallzeit erneut geschrieben.

### Dokumentation und Entwicklung

- README: Speichermodus, Statuswechsel in Solar.web und wie die Mindestreserve einen Speicher aus dem
  Standby weckt (laut Fronius-Handbuch).

## 0.2.5

Ruhigeres Log bei Nachtabschaltung, zuverlässigere Smart-Meter-Erkennung beim GEN24 und neue Option für schnelles
Lesen der Netzleistung. Geprüft über die Vorabversionen 0.2.5b1–b2: am echten System die Zählererkennung, am
Testsystem das schnelle Lesen und das seltenere Abfragen des abgeschalteten Symo. Die Info-Stufe beim Start ohne
Gerät ist nur mit automatisierten Tests geprüft.

### Neu

- Option **Netzleistung schnell lesen** (im Dialog „Konfigurieren“, 1–60 s, Standard aus): liest zusätzlich
  nur die Netzleistung des Smart Meters in kurzem Abstand, z. B. für eine Batteriesteuerung, die Einspeisung
  und Bezug folgt. Die Entität *Leistung* des Zählers zeigt dann diesen Wert.

### Behoben

- Smart Meter wurde beim GEN24 bei der Einrichtung manchmal nicht erkannt, obwohl das Feld leer blieb
  (automatische Suche). Die Suche gibt jetzt nicht mehr auf, wenn der Wechselrichter einmal meldet, dass
  der Zähler nicht geantwortet hat (Modbus-Gateway-Fehler 10/11), sondern fragt ein zweites Mal.
- Findet die automatische Suche bei der Einrichtung keinen Zähler, steht jetzt ein Hinweis im Log, und die
  Integration sucht im Betrieb alle 15 Minuten weiter. Ein gefundener Zähler wird fest eingetragen. Mit 0 im
  Feld („kein Smart Meter“) wird wie bisher nicht gesucht; beides wird jetzt getrennt gespeichert. Gilt für
  neue Einrichtungen und nach **Reconfigure**.

### Verbessert

- Weniger Fehlermeldungen im Log, wenn der Wechselrichter abends abschaltet (Datamanager-Geräte wie der
  Symo): Die Meldung sagt jetzt, dass das nachts üblich ist, und nach drei Fehlversuchen fragt die
  Integration nur noch alle 5 Minuten ab, bis er wieder antwortet. Bisher kamen bei jeder Abfrage neue
  Fehlermeldungen von pymodbus hinzu.
- Antwortet das Gerät nur nicht (Verbindung, Zeitüberschreitung, Gateway-Fehler 10/11), steht die Meldung
  „Error fetching …“ von Home Assistant jetzt als Info statt als ERROR im Log, wie es die Home-Assistant-Regel
  „log-when-unavailable“ verlangt. Antwortet das Gerät mit einem Fehler, bleibt es ein ERROR.
- Antwortet der Wechselrichter beim Start von Home Assistant nicht, steht „Start mit der zuletzt erkannten
  Gerätestruktur“ jetzt ebenfalls als Info statt als Warnung im Log (Fehlerantworten des Geräts bleiben eine
  Warnung).

### Dokumentation und Entwicklung

- Dokumentation: README mit Abschnitt „Vorteile auf einen Blick“; Status und Speichersteuerung auf den Stand
  der Tests am echten Symo GEN24 8.0 gebracht (bisher hieß es, GEN24, Batterie und Smart Meter seien nur
  simuliert getestet).
- Entwicklung: Der Update-Check (`update-check.yml`) läuft jetzt täglich um 01:23 UTC (in Wien 02:23 bzw. 03:23 Uhr) statt wöchentlich am Montag.

## 0.2.4

Steuerung am echten Symo GEN24 8.0 getestet und ein dabei gefundener Fehler behoben. Der Fix selbst ist mit
automatisierten Tests geprüft, am Testsystem noch nicht.

### Behoben
- Wurde **Steuerung erlauben** ausgeschaltet, blieben die Zahl- und Schalter-Entitäten der Steuerung als „nicht verfügbar“ stehen. Sie werden jetzt entfernt; die Anzeige-Sensoren kommen wie bisher zurück.

### Dokumentation und Entwicklung
- Entwicklung: GitHub Action `softprops/action-gh-release` auf v3.1.0 (neue Ausgaben, strengere Prüfung beim Hochladen von Dateien – die Workflows laden keine hoch), `ruff` auf 0.17.8, `mypy` auf 2.5.0. Testumgebung: `habluetooth` vorerst unter 10, weil das Test-Plugin mit 10.x nicht mehr läuft.
- Dokumentation: Steuerung am echten Symo GEN24 8.0 getestet (Leistungsbegrenzung, Einspeisung aus/ein, Entladegrenze, Mindestreserve) und in „Getestete Geräte“ eingetragen.

## 0.2.3

Angepasst an Home Assistant 2026.12 und erstmals an einem echten GEN24 getestet: Symo GEN24 8.0 mit Batterie und
Smart Meter TS 65A-3 unter Home Assistant 2026.12.3, geprüft über die Vorabversionen 0.2.3b1–b2. Die Steuerung ist
am GEN24 nicht getestet.

### Home Assistant 2026.12
- Nach **Reconfigure** meldete Home Assistant 2026.12 „has an update listener and should use it for scheduling a reload“, weil der Eintrag doppelt neu geladen wurde. Geänderte Optionen laden jetzt über den Mechanismus von Home Assistant neu (`OptionsFlowWithReload`) statt über einen eigenen Listener.
- Ab 2026.12 ist `DeviceInfo` ein Objekt statt eines Dictionarys; Lesen per Schlüssel ist veraltet und erzeugte bei jedem Start Warnungen im Log (Entfernung laut Home Assistant mit 2027.12). Die Geräteangaben werden jetzt so übergeben, dass sie mit allen unterstützten Versionen ab 2026.2 funktionieren.

### Verbessert
- Smart-Meter-Suche bei der Einrichtung robuster: längerer Timeout je Versuch (5 statt 3 s) und ein zweiter Versuch, wenn der Zähler nicht antwortet. Am echten GEN24 wurde der Zähler bei der ersten Einrichtung nicht automatisch gefunden.

### Dokumentation und Entwicklung
- Dokumentation: Echter Symo GEN24 8.0 mit Batterie und Smart Meter unter Home Assistant 2026.12.3 in „Getestete Geräte“ aufgenommen.
- Entwicklung: GitHub Action `softprops/action-gh-release` in den Workflows für Release und Vorabversion auf v3.0.6 aktualisiert (Fehlerbehebungen und Wartung der Action), `ruff` in der CI auf 0.17.7.

## 0.2.2

Robustere Erkennung am Datamanager, angepasste Speichersteuerung für den Symo Hybrid und vollständige
Fronius-Unterlagen. Am Testsystem (Symo 3.0-3-M am Datamanager 2.0, Home Assistant 2026.11) über die
Vorabversion 0.2.2b1 geprüft; die Änderungen für den Symo Hybrid sind nur gegen simulierte Geräte getestet.

### Behoben
- Am Datamanager kann die gemeldete Seriennummer ein Ersatzwert sein, der im Betrieb wechselt (laut Fronius-Registerkarte, beim Symo Hybrid immer). Gerät und Entitäten behalten jetzt die Seriennummer aus der Einrichtung, statt bei einem Wechsel doppelt angelegt zu werden; eine Abweichung steht als Warnung im Log. Bestehende Einträge ändern sich nicht.

### Symo Hybrid
- Die Rückfallzeit für Lade- und Entladegrenze wird vom Gerät nicht unterstützt. Die Integration schreibt sie dort nicht mehr und weist einmal im Log darauf hin, dass aktive Grenzen bis zum Ausschalten bestehen bleiben. README ergänzt, ebenso der Hinweis, dass die Grenzen-Anzeige am Datamanager nur Modbus-Vorgaben zeigt.

### Dokumentation
- Die beiden Fronius-Registerarchive sind jetzt vollständig im Repository, darunter die Registerkarten der Wechselrichter am Datamanager (mit Modell 124 für den Symo Hybrid) und der Smart Meter am Datamanager. Neues Skript `scripts/xlsx_to_csv.py` erzeugt die CSV-Fassungen.
- Hinweis auf Herkunft und Rechte der Fronius-Unterlagen und der daraus übernommenen Statustexte; sie stehen nicht unter der Projektlizenz. Neuer Abschnitt „Lizenz“ in der README.

## 0.2.1

Fehlerbehebungen und Vorbereitung auf neuere Home-Assistant-Versionen. Am Testsystem (Symo 3.0-3-M am
Datamanager 2.0, Home Assistant 2026.11) über die Vorabversionen 0.2.1b1–b4 geprüft.

### Behoben
- Bei jedem Neustart oder Neuladen stand „Error fetching fronius_modbus_tcp data: … Request cancelled outside library“ als ERROR im Log. Wird eine laufende Abfrage abgebrochen, ist das jetzt ein Abbruch und kein Verbindungsfehler mehr.
- Der Diagnose-Download las die pymodbus-Version über eine Dateioperation in der Event-Loop; Home Assistant meldete das als „Detected blocking call“. Die Version kommt jetzt direkt aus dem Modul.
- Der Diagnose-Download brach mit einem internen Fehler ab, solange der Eintrag nicht geladen war (z. B. Gerät beim Start nicht erreichbar). Er liefert jetzt Zustand, Fehlermeldung, Eintragsdaten und die zuletzt gespeicherte Gerätestruktur.

### Vorbereitet auf neuere Home-Assistant-Versionen
- Smart Meter werden über `via_device_id` dem Wechselrichter zugeordnet statt über das veraltete `via_device` (laut Home Assistant entfällt es mit 2027.8; ab 2026.10 erscheint sonst eine Warnung im Log). Formular-Schemas verwenden `probatio`, wo Home Assistant es mitbringt, sonst wie bisher `voluptuous`. Home Assistant 2026.2 bleibt unterstützt; Lint und Typprüfung laufen jetzt gegen beide Versionen.

### Dokumentation und Entwicklung
- Dokumentation: Englische Fassungen von README (`README.en.md`) und Changelog (`CHANGELOG.en.md`). Beide Sprachfassungen werden gleichlaufend gepflegt; ein Test prüft, dass sie dieselbe Struktur haben.
- Entwicklung: Neuer Workflow `prerelease.yml` erstellt manuell eine Vorabversion (`vX.Y.Zb1`, `b2` …) vom aktuellen Stand von `main`, mit den Notizen aus „Unveröffentlicht“. So lassen sich Änderungen über den Marketplace testen (Schalter **Pre-release** beim Repository), ohne ein Release zu machen.

## 0.2.0

Robustere Erkennung und Abfrage, neue Einstell- und Steuermöglichkeiten sowie eine deutlich breitere
Testabdeckung. Am echten Gerät (Symo 3.0-3-M am Datamanager 2.0) getestet ist weiterhin nur der Stand 0.1.0
einschließlich der Steuerung; alles Neue in diesem Release ist gegen simulierte Geräte geprüft.

### Wichtig beim Update
- **Mindestversion: Home Assistant 2026.2** (bisher fälschlich 2025.2 angegeben; der Code lief erst ab 2025.3).
  pymodbus ab 3.11.2, das Home Assistant 2026.2 mitbringt.
- Mit „Steuerung erlauben“ und vorhandenem Speicher ersetzen neue Zahl- und Schalter-Entitäten die bisherigen
  Sensoren Batterie-Ladegrenze, -Entladegrenze, -Mindestreserve und -Ladequelle.

### Neu
- **Verbindungsdaten ändern** (**Reconfigure** im Menü des Eintrags): Host, Port und Modbus-Adressen anpassen,
  ohne den Eintrag zu löschen. Ein Gerät mit anderer Seriennummer wird abgelehnt.
- **Speichersteuerung** für Geräte mit Batterie (Modell 124, nur mit „Steuerung erlauben“): Lade- und
  Entladegrenze samt Schaltern, Mindestreserve und Laden aus dem Netz. Ungültige Leistungsfenster werden vor
  dem Schreiben abgelehnt.
- **Mehrere Smart Meter** je Eintrag: weitere Zähler (GEN24: 201–204, Datamanager: 241–244) mit ihren
  Modbus-Adressen eintragen; jeder erscheint als eigenes Gerät.
- **Abfrageintervall einstellbar** (Optionen, 5–60 s, Standard 10 s). Die Rückfallzeit für Vorgaben beträgt
  mindestens das Dreifache des Intervalls.
- **Erkennung im Netzwerk** per DHCP (MAC-Präfix 00:03:AC): Antwortet das Gerät per Modbus TCP unter den
  Standardwerten, wird die Einrichtung vorgeschlagen; eine neue IP-Adresse eines eingerichteten Geräts wird
  automatisch übernommen.
- **Start ohne erreichbares Gerät:** Die zuletzt erkannte Gerätestruktur wird gespeichert. Antwortet der
  Wechselrichter beim Start von Home Assistant nicht (z. B. nachts), wird der Eintrag trotzdem eingerichtet;
  die Entitäten sind bis zur ersten Antwort „nicht verfügbar“, statt ganz zu fehlen.
- **Diagnose-Download erweitert:** Optionen, pymodbus-Version, Abfrageintervall und die rohen Register aller
  SunSpec-Modelle von Wechselrichter und Smart Metern (Datamanager: zusätzlich Fronius-Register). Host und
  Seriennummern werden entfernt.
- Symbole für Entitäten ohne Geräteklasse, z. B. Status, Leistungsbegrenzung, Einspeisung, Speichergrenzen.
- Eine geänderte Rückfallzeit wirkt sofort auf gerade aktive Vorgaben (Leistungsbegrenzung, Standby,
  Speichergrenzen) und nicht erst beim nächsten Schreiben.

### Robuster
- Optionale Sensoren, die schon einmal einen Wert geliefert haben, werden nicht mehr gelöscht, wenn der Wert
  bei einem späteren Start vorübergehend fehlt. Name, Entitäts-ID und Einstellungen bleiben erhalten.
- Ein Smart Meter, der beim Start nicht antwortet, wird alle 5 Minuten erneut gesucht; seine Sensoren
  erscheinen dann ohne manuelles Neuladen. Ausfall und Rückkehr im laufenden Betrieb stehen einmalig im Log.
- Erkennung „Datamanager oder GEN24“: Ein vorübergehender Modbus-Fehler stuft das Gerät nicht mehr dauerhaft
  falsch ein. Das eindeutige Ergebnis wird im Eintrag gespeichert. Antwortet ein Gerät auf die Fronius-Register
  gar nicht, scheitert die Einrichtung nicht mehr.
- Zu kurze SunSpec-Modelle werden mit einer Warnung übersprungen, statt die ganze Abfrage abzubrechen.
  Unvollständige Modbus-Antworten gelten als Lesefehler.
- Mehrere Wechselrichter am selben Datamanager teilen sich eine Modbus-Verbindung; ihre Abfragen laufen
  nacheinander statt parallel (Vorgabe von Fronius).
- Leistungsbegrenzung: Skalierungsfaktor lesen und Vorgabe schreiben laufen als ein unteilbarer Ablauf.

### Behoben
- Nach **Reconfigure** oder einem Adresswechsel blieb die Modbus-Verbindung zur alten Adresse offen.
- Fehlerantworten beim Schreiben tragen jetzt wie beim Lesen den Modbus-Exception-Code.

### Getestet
- Steuerung am echten Symo 3.0-3-M (Datamanager 2.0) mit Version 0.1.0: Leistungsbegrenzung und Einspeisung
  aus/ein.
- Nur simuliert: GEN24, Speichersteuerung, mehrere Smart Meter, DHCP-Erkennung, Start ohne erreichbares Gerät.

### Entwicklung
- Tests laufen mit Python 3.13 (Home Assistant 2026.2, pymodbus 3.11.2) und Python 3.14 (aktuelles Home
  Assistant, pymodbus 3.13.1 und neueste Version); Abdeckung des Integrationscodes 100 %. Der Testsimulator ist
  ein eigener Modbus-TCP-Server.
- CI: Lint (`ruff`) und Typprüfung (`mypy`), Prüfungen zusätzlich jede Nacht und vor jedem Release, schnellere
  Läufe, GitHub Actions auf aktuelle Versionen und Commit-SHAs festgelegt.
- Workflow `update-check.yml`: prüft wöchentlich GitHub Actions, gepinnte Python-Pakete und neue
  Home-Assistant-Releases und legt für veraltete Komponenten Issues mit dem Label `aktualisierung` an.
- Issue-Vorlagen für Fehler, Geräte-Rückmeldungen und Wünsche; keine `assert`- und `type: ignore`-Stellen
  mehr im Integrationscode.

## 0.1.0

Erstes Release der Home-Assistant-Integration für Fronius-Wechselrichter per Modbus TCP (SunSpec).

### Geräte
- **GEN24 / Tauro / Verto** (Unit-ID 1) und **Datamanager-Geräte** (Symo, Primo, Galvo, Eco, Symo Hybrid …;
  Unit-ID = Wechselrichter-Nummer, 00 → 100)
- SunSpec-Modelle werden zur Laufzeit erkannt (keine festen Registeradressen), float und int+SF
- Fronius Smart Meter (201–204 / 211–214) als eigenes Gerät, automatische Suche (Unit-ID 200 bzw. 240)

### Messwerte
- AC: Leistung, Energie, Ströme, Spannungen, Frequenz, Schein-/Blindleistung, Leistungsfaktor
- PV: Leistung und Strom gesamt, Leistung/Strom/Spannung/Energie je String
- Batterie (GEN24 Plus, Verto Plus, Symo Hybrid): Leistung, Spannung, Energiezähler, Ladezustand,
  Status, Mindestreserve, Ladequelle, Kapazität
- Datamanager: Anlagenleistung, Energie heute / dieses Jahr / gesamt
- Nennwerte (Nennleistung, Nennstrom …), genaue Gesamtenergie (64-bit), Isolationswiderstand (GEN24)

### Status und Fehler
- Betriebszustand, Fronius-Zustand, Statuscode und Statusmeldung im Klartext (Datamanager)
- Binärsensor Fehler (GEN24 zusätzlich Warnung), aktive Fehlerklassen und SunSpec-Ereignisse im Klartext
- „Power low“ / „DC low“ beim Ab- und Anschalten zählen nicht als Fehler

### Steuerung (optional, Option „Steuerung erlauben“)
- Leistungsbegrenzung (0–100 %) und Ein/Aus, Einspeisung (Standby), Rückfallzeit
- Ereignisse zurücksetzen (Datamanager)
- Jede Vorgabe mit Rückfallzeit: fällt Home Assistant aus, kehrt der Wechselrichter von selbst in den
  Normalbetrieb zurück

### Sonstiges
- Nur Sensoren für Werte, die das Gerät tatsächlich liefert
- Ausführliche Protokollierung von Einrichtungsfehlern, Diagnose-Export
- Texte auf Deutsch und Englisch
- Herstellerdokumentation mit Zusammenfassung unter `docs/fronius/`

**Getestet** mit einem Symo 3.0-3-M am Datamanager 2.0 sowie mit simulierten GEN24-, Symo-Hybrid- und
Smart-Meter-Geräten. Die Steuerung ist noch nicht am echten Gerät erprobt.
