**Deutsch** | [English](README.en.md)

# Fronius Modbus TCP für Home Assistant

Custom Integration, die Fronius-Wechselrichter lokal per **Modbus TCP (SunSpec)** ausliest – ohne Cloud
und ohne Solar.web. Unterstützt werden GEN24/Tauro/Verto sowie ältere Geräte am Datamanager
(Symo, Primo, Galvo, Eco, Symo Hybrid …), jeweils mit PV-Strings, Batterie und Fronius Smart Meter.
Optional lassen sich Leistungsbegrenzung und Einspeisung aus Home Assistant steuern.

> **Status:** Version 0.2 – im Dauerbetrieb an zwei echten Geräten (siehe [Getestete Geräte](#getestete-geräte)):
> einem Symo 3.0-3-M am Datamanager 2.0 und einem Symo GEN24 8.0 mit Batterie und Smart Meter TS 65A-3,
> jeweils mit Messwerten und Steuerung. Nur gegen simulierte Geräte getestet sind bisher der Symo Hybrid
> und das Netzladen. Rückmeldungen zu weiteren Geräten sind willkommen.

## Vorteile auf einen Blick

- **Float und int+SF ohne Umstellen:** Beide SunSpec-Einstellungen werden vollständig gelesen, auch beim
  Smart Meter. Am Wechselrichter muss dafür nichts umgestellt werden.
- **Datamanager-Geräte gründlich unterstützt:** Statuscode und Fehlerklassen im Klartext, SunSpec-Ereignisse,
  Anlagenwerte und der genaue 64-Bit-Energiezähler. Die Unterschiede der Gerätegenerationen (z. B. die
  Bedeutung von `EvtVnd` und `StVnd`) sind berücksichtigt.
- **Sichere Steuerung:** Jede Vorgabe wird mit einer Rückfallzeit geschrieben. Fällt Home Assistant aus,
  kehrt der Wechselrichter von selbst in den Normalbetrieb zurück; eine Drosselung, ein Standby oder eine
  Entladegrenze bleibt nicht hängen.
- **Ruhig bei Nachtabschaltung:** Antwortet das Gerät nicht, steht das einmal als Info im Log und die
  Rückkehr ebenso, wie es die Home-Assistant-Regel [log-when-unavailable](https://developers.home-assistant.io/docs/core/integration-quality-scale/rules/log-when-unavailable/) verlangt. Bis zur Rückkehr
  wird seltener abgefragt (Datamanager-Geräte alle 5 Minuten, GEN24/Tauro/Verto jede Minute).
- **Start ohne Gerät:** Ist der Wechselrichter beim Start von Home Assistant nicht erreichbar, startet der
  Eintrag mit der zuletzt erkannten Gerätestruktur.
- **Netzleistung im Sekundentakt (optional):** z. B. für eine Batteriesteuerung, die Einspeisung und Bezug
  folgt.
- **Schlank:** nur Modbus TCP über `pymodbus` – keine Cloud, keine Web-API, keine Anmeldedaten, keine
  weitere Integration als Voraussetzung; läuft ab Home Assistant 2026.2.
- **Nachvollziehbar:** Doku auf Deutsch und Englisch, die Fronius-Registerkarten und -Handbücher liegen im
  Repository.

## Funktionen

- Automatische Erkennung der SunSpec-Modelle (Adressen werden nicht fest vorgegeben)
- Beide Fronius-Einstellungen: **float** (111–113 / 211–214) und **int+SF** (101–103 / 201–204)
- GEN24 / Tauro / Verto **und** Datamanager-Geräte (Symo, Primo, Galvo, Eco, Symo Hybrid …)
- Ein-, zwei- und dreiphasige Geräte; Phasen-Sensoren werden passend angelegt
- **PV-Strings** (Modell 160) einzeln und als Summe
- **Batterie** (GEN24 Plus, Verto Plus, Symo Hybrid): Lade-/Entladeleistung, Spannung, Energiezähler,
  Ladezustand, Status, Mindestreserve, Ladequelle (Modell 124)
- **Fronius Smart Meter** als eigenes Gerät: Leistung, Bezug/Einspeisung, Ströme, Spannungen, Frequenz
- Diagnosedaten (Host und Seriennummern geschwärzt) für Fehlerberichte

### Sensoren

| Gerät | Bereich | Sensoren | Standardmäßig aktiv |
|---|---|---|---|
| Wechselrichter | AC | Leistung, Gesamtenergie, Strom, Spannung L-N je Phase, Netzfrequenz | ja |
| | AC | Strom je Phase, Spannung L-L, Schein-/Blindleistung, Leistungsfaktor | nein |
| | DC | Leistung; Strom und Spannung nur bei Geräten mit einem DC-Eingang* | ja |
| | PV | PV-Leistung und PV-Strom gesamt; Leistung, Strom, Spannung je String | ja |
| | PV | Energie je String | nein |
| | Batterie | Leistung (+ Entladen / − Laden), Lade- und Entladeleistung, Spannung, geladene/entladene Energie**, Ladezustand, Status, Mindestreserve | ja |
| | Batterie | Ladequelle, Maximalleistung (Diagnose); Steuermodus, Lade-/Entladegrenze | teils |
| | Status | Betriebszustand (SunSpec), Fronius-Zustand | ja |
| | Status (Datamanager) | Statuscode und Statusmeldung im Klartext (z. B. „306 Power Low“) | ja |
| | Fehler | Binärsensor Fehler; GEN24/Tauro/Verto zusätzlich Warnung; Datamanager: aktive Fehlerklassen im Klartext („Power low“/„DC low“ beim Ab- und Anschalten zählen nicht als Fehler) | ja |
| | Ereignisse | SunSpec-Ereignisse im Klartext (z. B. „Over temperature“) | ja |
| | Modell 122 | Gesamtenergie (genau, 64-bit-Zähler; GEN24 und Datamanager); Isolationswiderstand (Diagnose, GEN24) | ja |
| | Anlage (Datamanager) | Anlagenleistung, Energie heute, Energie dieses Jahr, Anlagen-Gesamtenergie | ja |
| | Vorgaben (Modell 123, nur lesend) | Leistungsbegrenzung in %, Leistungsbegrenzung aktiv, Einspeisung freigegeben | ja |
| | Vorgaben (Diagnose) | Leistungsfaktor- und Blindleistungs-Vorgabe und ob aktiv | nein |
| | Nennwerte (Modell 120) | Nennleistung; Batteriekapazität; max. Lade-/Entladeleistung | ja (Diagnose) |
| | Nennwerte (Diagnose) | Nenn-Scheinleistung, Nennstrom | nein |
| | Diagnose | Temperaturen, Ereignis-Flags (Rohwert) | nein |
| Smart Meter | | Leistung, Energie Bezug, Energie Einspeisung, Strom, Spannung L-N je Phase, Frequenz | ja |
| | | Leistung/Strom/Energie je Phase, Spannung L-L, Schein-/Blindleistung, Leistungsfaktor | nein |

\* Bei mehreren DC-Eingängen liefert Fronius DC-Strom und DC-Spannung nur je String (Modell 160);
die Gesamtwerte im Wechselrichter-Modell sind dann „nicht unterstützt“ und werden nicht angelegt.

\*\* Energiezähler der Batterie nur bei GEN24/Verto (Symo Hybrid liefert keine).

Optionale Werte, die das Gerät beim Start als „nicht unterstützt“ meldet (Temperaturen, Ereignis-Flags,
Energie je String, einzelne Smart-Meter-Werte), werden gar nicht erst angelegt. Unterstützt eine neue Firmware
den Wert später, erscheint der Sensor nach dem nächsten Neustart. Ein Sensor, der schon einmal einen Wert
geliefert hat, bleibt erhalten, auch wenn der Wert bei einem späteren Start fehlt – er zeigt dann „unbekannt“. Kernwerte wie Leistung, Strom und Spannung werden immer angelegt, auch wenn sie
vorübergehend „unbekannt“ sind (z. B. nachts).

**Vorzeichen:** Batterieleistung positiv = Entladen. Smart Meter wie vom Gerät geliefert – bei Einbau am
Netzanschlusspunkt ist positiv = Netzbezug, negativ = Einspeisung.

## Getestete Geräte

| Gerät | Anbindung | Firmware WR | Integration | Home Assistant | Ergebnis |
|---|---|---|---|---|---|
| **Symo 3.0-3-M** (echtes Gerät) | Datamanager 2.0, Modbus TCP, Unit-ID 1 | 0.3.30.2 | 0.1.0 | 2026.11.2 (HA OS 18.4) | ✅ Messwerte, Anlagenwerte, Statuscode, Fehlerklassen, Modell 120/122/123 lesend · ✅ Steuerung: Leistungsbegrenzung und Einspeisung aus/ein (23.11.2026) |
| **Symo GEN24 8.0** (echtes Gerät) mit Batterie und Smart Meter TS 65A-3 | Modbus TCP, Unit-ID 1, Zähler 200 | 1.43.7-1 | 0.2.3 / 0.2.6 / 0.2.7 | 2026.12.3 (HA OS 18.4) | ✅ Messwerte, PV-Strings, Batterie (Laden/Entladen über Modell 160), Nennwerte, Isolationswiderstand, Smart Meter (Modell 213) · ✅ Steuerung: Leistungsbegrenzung, Einspeisung aus/ein (Wiederanlauf ca. 1,5 min), Speicher: Entladegrenze und Mindestreserve, Rückfallzeit gesetzt; Netzladen nicht geschaltet (22.12.2026) · ✅ Speichermodus *Halten*, *Zwangsladen* (aus dem Netz, Solar.web zeigt „Erzwungene Nachladung“), *Zwangsentladen*; Vorgabe hält länger als die Rückfallzeit (26.12.2026, Testsystem) · ✅ *Nur laden*, Entladegrenze in Watt (−3000 W ergibt 3 kW Netzladung bis zum Ziel-Ladestand, per Automation; 26.12.2026, echtes System) · ✅ Verbindungsausfall: nach 85 s wieder Werte, keine ERROR-Pakete „transaction_id … but got id“ (01.01.2027, Testsystem, 0.2.7b1) |
| GEN24 Plus mit Batterie und Smart Meter | simuliert (Tests) | – | 0.2.7 | Testumgebung | ✅ automatisierte Tests |
| Symo Hybrid mit Batterie (Datamanager) | simuliert (Tests) | – | 0.2.7 | Testumgebung | ✅ automatisierte Tests |
| GEN24 ohne Batterie, Gerät mit einem DC-Eingang | simuliert (Tests) | – | 0.2.7 | Testumgebung | ✅ automatisierte Tests |
| Smart Meter 203 (int+SF) / 213 (float) | simuliert (Tests) | – | 0.2.7 | Testumgebung | ✅ automatisierte Tests |

Beobachtungen am echten Symo: liefert `ActWh` (Modell 122), aber keinen Isolationswiderstand und keine
Temperaturen – diese Sensoren werden daher nicht angelegt. Der echte GEN24 liefert dagegen Isolationswiderstand und
Gehäusetemperatur; Energiewerte je Phase liefert sein Smart Meter nicht.

Steuerungstest am Symo (bei nur ca. 40 W PV-Leistung):
- **Leistungsbegrenzung 1 % (= 30 W):** nach ca. 7 s Betriebszustand *throttled*, AC-Leistung 33 → 29 W.
- **Einspeisung aus:** nach ca. 15 s 0 W, Betriebszustand *standby*, kein Fehler.
- **Einspeisung wieder ein, Begrenzung aus:** der Wechselrichter startet neu; bei sehr wenig Licht kann das
  einige Minuten dauern (wiederholte Startversuche mit Statuscode *306 Power Low*, im Test ca. 9 Minuten).
  Der Binärsensor *Fehler* bleibt dabei aus.
- Die Schalter zeigen den vom Gerät zurückgelesenen Zustand. Weitere Geräte gern per Issue melden
(Modell, Firmware, Anbindung, Home-Assistant-Version, Diagnose-Export).

## Voraussetzungen

- Modbus TCP aktiviert:
  - **GEN24 / Tauro / Verto:** Weboberfläche → Kommunikation → Modbus → *TCP Server*
  - **Datamanager:** Weboberfläche → Einstellungen → Modbus → Datenausgabe **tcp** (Datamanager 2.0 steht ab Werk auf rtu)
- SunSpec Model Type: **float** oder **int+SF**
- Home Assistant 2026.2 oder neuer

## Installation

**Marketplace (ab Home Assistant 2026.11):** Seit 2026.11 ersetzt der eingebaute *Marketplace* HACS
([offizielle Doku](https://www.home-assistant.io/integrations/marketplace/)). Er ist unter
*Settings → Marketplace* zu finden (nur für Administratoren), eine eigene HACS-Installation ist nicht nötig.
Die Integration steht (noch) nicht im Katalog und wird als benutzerdefiniertes Repository hinzugefügt:

1. *Settings → Marketplace* öffnen; beim ersten Öffnen den Warnhinweis akzeptieren
   (ohne Zustimmung kann der Marketplace nichts installieren).
2. Oben rechts **Add from link** wählen, unter **GitHub link** `alexanderwendel8/Fronius-Modbus-TCP-HA`
   eintragen, **Add**. Falls noch nicht geschehen, fragt der Marketplace jetzt nach einer GitHub-Verbindung
   (Anmeldung per Code auf github.com; nur Lesezugriff auf öffentliche Daten) – sie ist für benutzerdefinierte
   Repositories Pflicht.
3. Das Repository in der Liste öffnen, **Install** wählen, Version prüfen (neuestes Release, z. B. `v0.2.7`),
   **Install**. Ist ein Neustart nötig, erinnert eine Reparaturmeldung unter *Settings → System → Repairs* daran.

Updates erscheinen unter *Settings → Updates* (mit Release Notes); benutzerdefinierte Repositories prüft der
Marketplace mit GitHub-Verbindung alle 48 Stunden. Nach einem Update Home Assistant neu starten – auch hier
erinnert eine Reparaturmeldung. Eine HACS-Installation wird beim ersten Start von 2026.11 automatisch
übernommen, einschließlich dieses Repositories und seiner Update-Entität.

**HACS (Home Assistant vor 2026.11):** Dieses Repository als benutzerdefiniertes Repository (Typ *Integration*)
hinzufügen, installieren, Home Assistant neu starten.

**Manuell:** `custom_components/fronius_modbus_tcp` nach `<config>/custom_components/` kopieren und neu starten.

Anschließend unter *Einstellungen → Geräte & Dienste → Integration hinzufügen* nach „Fronius Modbus TCP“ suchen:
(Meldet sich ein Fronius-Gerät per DHCP im Netzwerk und antwortet es per Modbus TCP auf Port 502 unter
Adresse 1, schlägt Home Assistant die Einrichtung von selbst vor. Bekommt ein bereits eingerichtetes Gerät
auf diesem Weg eine neue IP-Adresse, wird sie automatisch übernommen.)


| Feld | GEN24 / Tauro / Verto | Datamanager (Symo, Primo, Galvo …) |
|---|---|---|
| Host | IP des Wechselrichters | IP des Datamanagers |
| Port | 502 (oder 1502) | 502 |
| Modbus-Adresse Wechselrichter | **1** | **Wechselrichter-Nummer** (00 → 100) |
| Modbus-Adresse Smart Meter | leer = automatisch (200) | leer = automatisch (240) |
| Weitere Smart Meter | z. B. `201, 202` | z. B. `241, 242` |

`0` als Smart-Meter-Adresse schaltet den Zähler ab. Bei mehreren Wechselrichtern am Datamanager
für jeden Wechselrichter einen eigenen Eintrag anlegen; der Smart Meter wird automatisch nur dem
ersten Eintrag zugeordnet. Alle Einträge am selben Datamanager teilen sich eine Modbus-Verbindung und fragen
nacheinander ab.

**Mehrere Smart Meter:** Zusätzliche Zähler (z. B. Verbraucher- oder Erzeugerzähler) werden im Feld
„Weitere Smart Meter“ mit ihren Modbus-Adressen eingetragen, durch Komma getrennt. Jeder Zähler erscheint
als eigenes Gerät mit denselben Sensoren; bei gleichem Modell trägt der Gerätename die Adresse in Klammern.
Der Zähler im Feld „Modbus-Adresse Smart Meter“ bleibt der Hauptzähler am Netzanschlusspunkt.

**Verbindungsdaten ändern:** Bekommt der Wechselrichter eine neue IP-Adresse oder soll der Smart Meter
nachträglich dazukommen, muss der Eintrag nicht gelöscht werden. Unter *Settings → Devices & services →
Fronius Modbus TCP* das Drei-Punkte-Menü des Eintrags öffnen und **Reconfigure** wählen. Das Gerät muss
dasselbe bleiben (gleiche Seriennummer); Entitäten und Historie bleiben erhalten.

Antwortet der Smart Meter beim Start nicht, wird der Wechselrichter trotzdem eingerichtet. Die Integration
sucht den Zähler dann alle 5 Minuten erneut und lädt den Eintrag neu, sobald er gefunden wird.

Bleibt das Feld „Modbus-Adresse Smart Meter“ leer und findet die automatische Suche bei der Einrichtung
keinen Zähler, steht ein Hinweis im Log. Die Integration sucht dann im Betrieb alle 15 Minuten unter der
Adresse des Gerätetyps weiter (GEN24: 200, Datamanager: 240). Findet sie den Zähler, trägt sie ihn fest
ein und lädt den Eintrag neu. Wer keinen Smart Meter hat, trägt 0 ein; dann wird nicht gesucht.

## Steuerung (optional)

Standardmäßig liest die Integration nur. Schreibende Entitäten gibt es erst nach
*Einstellungen → Geräte & Dienste → Fronius Modbus TCP → Konfigurieren → „Steuerung erlauben“*.

**Voraussetzung am Gerät:** In der Fronius-Weboberfläche muss „Wechselrichter-Steuerung über Modbus“
(Datamanager) bzw. „Steuerung erlauben“ (GEN24) aktiv sein. Empfehlenswert: „Steuerung einschränken“
auf die IP-Adresse von Home Assistant. Vorgaben des Netzbetreibers (Steuerungs-Prioritäten im
EVU-Editor) haben Vorrang.

| Entität | Typ | Wirkung |
|---|---|---|
| Leistungsbegrenzung | Zahl 0–100 % | Maximale Ausgangsleistung in % der Nennleistung. Bei aktiver Begrenzung wirkt ein neuer Wert sofort, sonst wird er nur hinterlegt. |
| Leistungsbegrenzung aktiv | Schalter | Begrenzung ein/aus |
| Einspeisung | Schalter | Aus = Standby (keine Einspeisung) |
| Rückfallzeit Vorgaben | Zahl (s), Konfiguration | Standard 300 s, siehe unten |
| Ereignisse zurücksetzen | Taste, nur Datamanager | Löscht hängengebliebene Event Flags und den Statuscode |

Ist die Steuerung erlaubt, ersetzen „Leistungsbegrenzung“, „Leistungsbegrenzung aktiv“ und
„Einspeisung“ die gleichnamigen reinen Anzeige-Entitäten.

### Speichersteuerung (Geräte mit Batterie)

Hat der Wechselrichter einen Speicher (SunSpec-Modell 124), kommen diese Entitäten dazu. Sie ersetzen
die Anzeige-Sensoren „Batterie-Ladegrenze“, „-Entladegrenze“, „-Mindestreserve“ und „-Ladequelle“.

| Entität | Typ | Wirkung |
|---|---|---|
| Speichermodus | Auswahl | Fertige Einstellungen, siehe unten; setzt Lade- und Entladegrenze samt Schaltern |
| Batterie-Zwangsleistung | Zahl 0…`WChaMax` W | Leistung für „Zwangsladen“ und „Zwangsentladen“ (Standard: halbe Nennleistung) |
| Batterie-Ladegrenze | Zahl −100…100 % | Maximale Ladeleistung in % der Speicher-Nennleistung (`WChaMax`) |
| Batterie-Ladegrenze (Leistung) | Zahl ±`WChaMax` W | Dieselbe Ladegrenze in Watt |
| Batterie-Ladegrenze aktiv | Schalter | Ladegrenze anwenden |
| Batterie-Entladegrenze | Zahl −100…100 % | Maximale Entladeleistung in % von `WChaMax` |
| Batterie-Entladegrenze (Leistung) | Zahl ±`WChaMax` W | Dieselbe Entladegrenze in Watt |
| Batterie-Entladegrenze aktiv | Schalter | Entladegrenze anwenden |
| Batterie-Mindestreserve | Zahl 0–100 % | Ladezustand, der nicht unterschritten werden soll (bleibt dauerhaft gesetzt) |
| Batterie aus dem Netz laden | Schalter | Laden aus dem Netz erlauben. Muss zusätzlich in der Fronius-Weboberfläche erlaubt sein („Batterieladung aus EVU Netz erlauben“). |

Eine Grenze wirkt nur, solange ihr Schalter eingeschaltet ist. Der **Speichermodus** nimmt das Kombinieren
ab; jede Auswahl entspricht einem Beispiel aus dem Fronius-Handbuch („Leistungsfenster-Vorgaben“):

| Speichermodus | Wirkung | Einstellung, die geschrieben wird |
|---|---|---|
| Automatisch | Speicher arbeitet nach eigener Regelung | beide Grenzen 100 %, beide Schalter aus |
| Nur laden | nicht entladen | Entladegrenze 0 %, „Entladegrenze aktiv“ ein |
| Nur entladen | nicht laden | Ladegrenze 0 %, „Ladegrenze aktiv“ ein |
| Halten | weder laden noch entladen | beide Grenzen 0 %, beide Schalter ein |
| Zwangsladen | mit der Zwangsleistung laden | Ladegrenze P, Entladegrenze −P, beide Schalter ein |
| Zwangsentladen | mit der Zwangsleistung entladen | Ladegrenze −P, Entladegrenze P, beide Schalter ein |
| Eigene Grenzen | nur Anzeige: Grenzen wurden einzeln anders eingestellt | – |

P ist die Batterie-Zwangsleistung in % von `WChaMax`. Wird sie in einem laufenden Zwangsmodus geändert,
schreibt die Integration sie sofort. Der angezeigte Modus wird aus den gelesenen Registern erkannt, auch
wenn die Grenzen einzeln oder von einer Automation gesetzt wurden.

Negative Werte erzwingen also die Gegenrichtung (Entladegrenze −50 % heißt „mit mindestens 50 % laden“). Sind beide Grenzen aktiv, darf die negierte Ladegrenze
nicht größer sein als die Entladegrenze; ein solches Fenster lehnt die Integration mit einer Fehlermeldung
ab, bevor sie schreibt. Lade- und Entladegrenze werden mit der Rückfallzeit geschrieben (siehe unten),
Mindestreserve und Netzladung bleiben dauerhaft gesetzt. Alle Vorgaben sind laut Fronius Empfehlungen:
Der Wechselrichter kann aus Sicherheitsgründen davon abweichen. In Fronius Solar.web erscheinen die
Eingriffe als Statuswechsel des Speichers, etwa „Erzwungene Nachladung“ (Forced Recharge) oder
„Energiesparmodus“ beim Setzen der Mindestreserve.

**Speicher aus dem Standby wecken:** Laut Fronius-Handbuch wacht ein Speicher im Standby auf, wenn die
Batterie-Mindestreserve über den zuletzt bekannten Ladezustand gesetzt wird. Danach die Mindestreserve
wieder auf den gewünschten Wert zurückstellen – sie bleibt sonst dauerhaft so stehen.

**Symo Hybrid (Datamanager):** Das Gerät unterstützt keine Rückfallzeit für Lade- und Entladegrenze
(`InOutWRte_RvrtTms` laut Fronius-Registerkarte „Not supported“). Eine aktive Grenze bleibt dort bestehen,
bis ihr Schalter ausgeschaltet wird – auch wenn Home Assistant ausfällt. Die Integration schreibt die
Rückfallzeit dann nicht und meldet das einmal im Log.

Die Anzeige von Lade- und Entladegrenze zeigt beim Datamanager standardmäßig nur die per Modbus gesetzten
Grenzen, nicht systemweite Vorgaben (Fronius-Register 217 `F_Storage_Restrictions_View_Mode`,
0 = „local“).

**Am echten Speicher getestet** (Symo GEN24 8.0): Entladegrenze, Mindestreserve, die Speichermodi
*Halten*, *Nur laden*, *Zwangsladen*, *Zwangsentladen* und *Automatisch* sowie die Entladegrenze in Watt.
Das Umschalten von Netzladen, *Nur entladen*, die Ladegrenze in Watt und der Symo Hybrid bisher nur gegen
simulierte Geräte.

**Abfrageintervall:** Im selben Dialog („Konfigurieren“) lässt sich einstellen, wie oft das Gerät abgefragt
wird: 5–60 s, Standard 10 s. Datamanager-Geräte antworten langsam; ein längeres Intervall entlastet sie.
Die Rückfallzeit beträgt immer mindestens das Dreifache des Abfrageintervalls.

**Netzleistung schnell lesen:** Ebenfalls im Dialog „Konfigurieren“: Ist hier ein Wert von 1–60 s
eingetragen (Standard 0 = aus), liest die Integration zusätzlich nur die Netzleistung des Smart Meters in
diesem Abstand, z. B. für eine Batteriesteuerung, die Einspeisung und Bezug folgt. Die Entität *Leistung*
des Zählers zeigt dann den schnell gelesenen Wert, alle anderen Werte kommen wie bisher im
Abfrageintervall. Gedacht für GEN24/Tauro/Verto; Datamanager-Geräte antworten langsam. Solange das Gerät
oder der Zähler in der normalen Abfrage nicht antwortet, setzt das schnelle Lesen aus.

**Rückfallzeit:** Jede Vorgabe wird mit einer Rückfallzeit geschrieben. Solange Home Assistant läuft,
schreibt die Integration aktive Vorgaben nach der halben Rückfallzeit erneut; so bleiben sie aktiv. Laut
Handbuch würde schon jede Modbus-Abfrage den Timer neu starten, am echten GEN24 endete eine
Speichervorgabe trotz laufender Abfragen aber nach der Rückfallzeit. Fällt Home Assistant
aus, kehrt der Wechselrichter nach dieser Zeit von selbst in den Normalbetrieb zurück – eine Drosselung
oder ein Standby kann also nicht „hängen bleiben“. Wird die Rückfallzeit geändert, überträgt die
Integration den neuen Wert sofort an alle gerade aktiven Vorgaben (Leistungsbegrenzung, Standby,
Lade-/Entladegrenze des Speichers).

Beispiel-Automation: bei negativem Strompreis auf 0 % drosseln:

```yaml
triggers:
  - trigger: numeric_state
    entity_id: sensor.strompreis
    below: 0
actions:
  - action: number.set_value
    target: {entity_id: number.symo_3_0_3_m_power_limit}
    data: {value: 0}
  - action: switch.turn_on
    target: {entity_id: switch.symo_3_0_3_m_power_limit_active}
```

## Verhalten, wenn das Gerät nicht antwortet

Die Integration merkt sich die zuletzt erkannte Gerätestruktur (Modelle, Strings, Speicher, Smart Meter).
Antwortet der Wechselrichter beim Start von Home Assistant nicht – etwa nachts, wenn ein Gerät am
Datamanager abgeschaltet ist –, wird der Eintrag trotzdem eingerichtet. Die Entitäten sind dann
„nicht verfügbar“ und liefern wieder Werte, sobald das Gerät antwortet; dabei lädt der Eintrag einmal neu
und erkennt die Struktur frisch. Nur bei der allerersten Einrichtung muss das Gerät erreichbar sein.

Hört der Wechselrichter im Betrieb auf zu antworten (bei Datamanager-Geräten jeden Abend), steht einmal
„Wechselrichter antwortet nicht (bei Datamanager-Geräten nachts üblich)“ als Info im Log, die Rückkehr
ebenso – wie es die Regel [log-when-unavailable](https://developers.home-assistant.io/docs/core/integration-quality-scale/rules/log-when-unavailable/) von Home Assistant verlangt. Bei GEN24, Tauro und
Verto, die nachts weiterlaufen, lautet der Hinweis „Netzwerk oder Neustart des Wechselrichters?“. Antwortet
das Gerät dagegen mit einem Fehler, bleibt es ein ERROR. Nach drei Fehlversuchen fragt die Integration
seltener ab, bis er wieder antwortet: Datamanager-Geräte alle 5 Minuten (morgens kann es daher bis zu
5 Minuten dauern, bis wieder Werte kommen), GEN24/Tauro/Verto jede Minute. Danach gilt wieder das
eingestellte Abfrageintervall. Das spart Fehlermeldungen von pymodbus im Log und Last auf dem Datamanager.
Bleibt eine Antwort aus, trennt die Integration die Verbindung und baut sie bei der nächsten Abfrage neu
auf; eine verspätete Antwort landet so nicht bei der nächsten Anfrage.

## Diagnose und Fehlermeldungen

Unter *Settings → Devices & services → Fronius Modbus TCP* lässt sich über das Drei-Punkte-Menü des Eintrags
**Download diagnostics** eine Datei herunterladen. Sie enthält die erkannte Gerätestruktur, die Optionen,
die zuletzt gelesenen Werte und die **rohen Register aller SunSpec-Modelle** von Wechselrichter und
Smart Metern (bei Datamanager-Geräten zusätzlich die Fronius-Register 212–216 und 500–513). Host und
Seriennummern sind entfernt. Bei einem Problem mit einem nicht getesteten Gerät diese Datei bitte dem
Issue anhängen – damit lässt sich das Verhalten ohne Zugriff auf das Gerät nachvollziehen.

Für Meldungen gibt es unter [Issues](https://github.com/alexanderwendel8/Fronius-Modbus-TCP-HA/issues/new/choose)
drei Vorlagen: Fehler, Rückmeldung zu einem getesteten Gerät und Wunsch.

## Struktur

| Datei | Zweck |
|---|---|
| `api.py` | Modbus-Client, Erkennung der Modellkette, Registerzugriff |
| `client_pool.py` | Gemeinsame Verbindung für alle Einträge am selben Host und Port |
| `sunspec.py` | SunSpec-Modelldefinitionen und Dekodierung (ohne HA-Abhängigkeit) |
| `coordinator.py` | Zyklische Abfrage (`DataUpdateCoordinator`) |
| `config_flow.py` | Einrichtung über die UI inkl. Verbindungstest |
| `entity.py` | Basisentität mit Gerätezuordnung |
| `sensor.py` | Sensor-Definitionen |
| `binary_sensor.py` | Binärsensoren (Fehler, Warnung, Vorgaben aus Modell 123) |
| `number.py`, `select.py`, `switch.py`, `button.py` | Steuerung (nur mit Option „Steuerung erlauben“) |
| `state_codes.py` | Fronius State Codes im Klartext (erzeugt mit `scripts/generate_state_codes.py`) |
| `diagnostics.py` | Diagnosedaten-Export inkl. roher Register aller SunSpec-Modelle |
| `strings.json`, `translations/` | Texte (EN/DE) |
| `icons.json` | Symbole der Entitäten ohne Geräteklasse |

## Neue Sensoren hinzufügen

1. Wert in der passenden `parse_*`-Funktion in `sunspec.py` dekodieren und unter `"<key>"` zurückgeben
   (für ein neues SunSpec-Modell zusätzlich in `FroniusModbusClient.read_inverter_data()` einlesen).
2. Passende `SensorEntityDescription` mit gleichem `key` in `sensor.py` ergänzen.
3. Namen unter `entity.sensor.<key>` in `strings.json` und `translations/*.json` eintragen.

## Tests

```bash
pip install -r requirements_test.txt
pytest
```

Die Prüfungen (`validate.yml`) laufen bei jedem Pull Request, auf `main`, vor jedem Release und zusätzlich
jede Nacht – so fallen Brüche durch neue Versionen von Home Assistant oder pymodbus auch dann auf, wenn am
Repository nichts geändert wird.

Vor einem Commit außerdem `ruff check .` (Regeln in `pyproject.toml`) und `mypy` (Typprüfung des
Integrationscodes) ausführen; beide laufen auch in der CI.

Die Tests starten simulierte Fronius-Geräte (`tests/simulator.py`) als echten Modbus-TCP-Server und
richten die Integration in einer Home-Assistant-Testinstanz ein.

Zusätzlich prüft der Workflow [`update-check.yml`](.github/workflows/update-check.yml)
täglich nachts (01:23 UTC) die externen Komponenten und legt für jede veraltete Komponente ein Issue mit
dem Label `aktualisierung` an:
- **GitHub Actions** in `.github/workflows` mit Versionsangabe (neues Release; Verweise auf einen
  Branch wie `@main` werden übersprungen)
- **Python-Pakete**, die in `requirements_test.txt` oder den Workflows fest gepinnt sind; Pins mit
  dem Kommentar `# update-check: ignore` (z. B. die Mindestversion von pymodbus) nicht
- **Home Assistant:** neues Monatsrelease gegenüber der neuesten Version in der Spalte
  „Home Assistant“ der Tabelle [Getestete Geräte](#getestete-geräte) und eine höhere
  Python-Mindestversion als in den Workflows

Ist die Komponente wieder aktuell, schließt der Workflow das Issue selbst. Die Prüfungen stehen
in [`.github/scripts/check_updates.py`](.github/scripts/check_updates.py); lokal zeigt
`python .github/scripts/check_updates.py --dry-run` das Ergebnis, ohne Issues zu ändern.

## Releases

Änderungen stehen in [`CHANGELOG.md`](CHANGELOG.md) (englisch: [`CHANGELOG.en.md`](CHANGELOG.en.md)). Releases erstellt der Workflow `release.yml`
mit den Notizen aus dem Changelog – entweder per Tag `vX.Y.Z` oder manuell unter
*Actions → Release → Run workflow* (auf `main`, Eingabe z. B. `0.1.0`; der Tag wird dann gesetzt).
Die Version muss zu `manifest.json` passen. Vor dem Release laufen dieselben Prüfungen wie bei jedem
Pull Request (Hassfest, HACS, Lint, Tests); schlägt eine fehl, entsteht kein Release. Marketplace bzw. HACS zeigen danach die Versionsnummer statt des Commit-Hashs.

### Vorabversionen

Der Marketplace meldet nur Releases als Update, keine einzelnen Commits auf `main`
([Quellcode](https://github.com/home-assistant/core/blob/2026.11.2/homeassistant/components/marketplace/repositories/base.py)).
Zum Testen vor einem Release erstellt der Workflow `prerelease.yml` eine Vorabversion vom
aktuellen Stand von `main`: *Actions → Pre-release → Run workflow*, Eingabe ist die geplante
nächste Version, z. B. `0.3.0`. Daraus entsteht `v0.3.0b1`, beim nächsten Lauf `v0.3.0b2` usw.,
mit den Notizen aus „Unveröffentlicht“. Vorher laufen dieselben Prüfungen wie beim Release. Ein Pull
Request ist dafür nicht nötig; `main` bleibt unverändert (die Version `0.3.0b1` steht nur im Commit
des Tags).

Der Marketplace bietet Vorabversionen nur an, wenn beim Repository der Schalter **Pre-release**
eingeschaltet ist: **Settings** > **Devices & services** > **Marketplace** → Gerät *Fronius Modbus TCP*,
dort die standardmäßig deaktivierte Entität **Pre-release** aktivieren und einschalten
([Doku](https://www.home-assistant.io/integrations/marketplace/)). Alle anderen bekommen weiter
nur stabile Releases.

## Herstellerdokumentation

Die Fronius-Registerkarten und State-Code-Tabellen liegen in [`docs/fronius/`](docs/fronius/README.md) –
mit Dateiindex und Zusammenfassung der für diese Integration relevanten Punkte.

Diese Unterlagen stammen von Fronius International GmbH und sind dort frei herunterladbar
(Links in [`docs/fronius/README.md`](docs/fronius/README.md)). Sie liegen hier nur als Referenz für
die Entwicklung und stehen **nicht** unter der Lizenz dieses Projekts; alle Rechte liegen bei
Fronius. Das gilt auch für die englischen Statustexte in
[`state_codes.py`](custom_components/fronius_modbus_tcp/state_codes.py), die aus
„Fronius State Codes & Event Flags 1.0“ übernommen sind.

## Lizenz

Der Code dieses Projekts steht unter der [Apache-Lizenz 2.0](LICENSE). Ausgenommen sind die
Herstellerunterlagen in `docs/fronius/` und die daraus übernommenen Statustexte (siehe
[Herstellerdokumentation](#herstellerdokumentation)). „Fronius“, „GEN24“, „Symo“, „Primo“, „Tauro“
und „Verto“ sind Marken der Fronius International GmbH; dieses Projekt ist nicht mit Fronius
verbunden.
