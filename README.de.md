# Speedcam für Home Assistant

[English](https://github.com/anwa/ha-speedcam/blob/main/README.md) | **Deutsch**

Zeigt die vorbeifahrenden Autos, die eine Speedcam im Bild einer Videokamera
misst: ein Ereignis je Auto, die Zahlen des Tages und zwei Bilder. Eingerichtet
wird alles in der Oberfläche, YAML ist nicht nötig.

Die Speedcam ist ein eigenes Programm mit eigener HTTP-Schnittstelle
(Version 1). Diese Integration liest sie nur aus.

**Die Geschwindigkeiten sind vorläufig.** Die Messung ist noch nicht
kalibriert. Die Werte taugen nicht als Beweis und nicht, um jemanden zu
beschuldigen.

## Voraussetzungen

- Home Assistant 2026.12 oder neuer
- Eine laufende Speedcam mit eingeschalteter HTTP-Schnittstelle und ihr Token
- Home Assistant muss den Port der Speedcam (8020) erreichen. Liegen beide in
  getrennten Netzen, muss die Firewall das erlauben.

Die Verbindung ist unverschlüsseltes HTTP, Token und Bilder sind unterwegs
also lesbar. Nur im eigenen Netz verwenden. Zeigen die Bilder eine öffentliche
Straße, vor dem Weitergeben oder Speichern die Datenschutzregeln beachten.

## Installation

**Marketplace:** *Einstellungen → Marketplace* öffnen, oben rechts das
Hinzufügen per Link wählen (englisch *Add from link*) und
`https://github.com/anwa/ha-speedcam` eintragen. Danach das Projekt in der
Liste öffnen und installieren.

**Von Hand:** Den Ordner `custom_components/speedcam` nach
`<config>/custom_components/` kopieren und Home Assistant neu starten.

## Einrichtung

*Einstellungen → Geräte & Dienste → Integration hinzufügen → Speedcam*

Host, Port und Token eintragen. Erkannt wird eine Speedcam an ihrer
Instanz-Kennung.

- **Neu konfigurieren** ändert die Verbindung. Das gespeicherte Token wird
  nicht angezeigt; bleibt das Feld leer, gilt es weiter.
- **Konfigurieren** ändert das Abfrageintervall (5 s, möglich sind 2 bis 60 s).
- Lehnt die Speedcam das Token ab, fragt Home Assistant nach einem neuen.

## Entitäten

| Entität | Ab Werk eingeschaltet |
|---|---|
| Ereignis „Auto erkannt“ | ja |
| Letzte Geschwindigkeit, letzte Richtung, Zeitpunkt des letzten Autos | ja |
| Heute: Autos, Autos über Limit, Durchschnitt, V85 und Maximum | ja |
| Heute: Autos nach links, Autos nach rechts | nein |
| Gestern: dieselben sieben Werte | nein |
| Bilder: letztes Auto, schnellstes Auto heute | ja |
| Kamera verbunden (Diagnose) | ja |

V85 ist die Geschwindigkeit, die 85 % der Autos nicht überschreiten. „Autos
über Limit“ ist unbekannt, wenn in der Speedcam kein Limit eingestellt ist.

Ein Bild wird geladen, wenn es zum ersten Mal angesehen wird, und nur einmal
je Auto. Sein Zustand ist der Zeitpunkt der Vorbeifahrt. Gibt es zu einem Auto
kein Bild, ist der Zustand unbekannt; das Bild eines anderen Autos erscheint
dann nie.

### Ein Ereignis je Auto

Jedes Auto löst genau ein Ereignis aus, auch wenn mehrere mit einer Abfrage
kommen. Der Ereignistyp ist die Richtung: `to_left` (nach links), `to_right`
(nach rechts) oder `unknown_direction`, wenn die Speedcam keine nennt. Die
Attribute sind `speed_kmh`, `time` und `car_id`.

Diese Automation reagiert auf jedes Auto über 70 km/h:

```yaml
mode: queued
max: 50
triggers:
  - trigger: event.received
    target:
      entity_id: event.speedcam_auto_erkannt
    options:
      event_type:
        - to_left
        - to_right
        - unknown_direction
conditions:
  - "{{ (trigger.to_state.attributes.speed_kmh or 0) > 70 }}"
actions:
  - action: persistent_notification.create
    data:
      message: "{{ trigger.to_state.attributes.speed_kmh }} km/h"
```

Die Werte wie gezeigt aus `trigger.to_state` nehmen. Die Entität selbst kann
schon das nächste Auto zeigen. Die Entitäts-ID hängt von Sprache und Bereich
ab.

Nicht gemeldet werden Autos, die vorbeifuhren, während Home Assistant nicht
lief oder die Integration neu geladen wurde, und nach einer Unterbrechung
Autos, die älter als 5 Minuten sind. Dafür müssen die Uhren beider Rechner
stimmen.

### Statistik

- Die Anzahlen von heute beginnen um Mitternacht neu. Home Assistant erfährt
  das, die Langzeitsumme zählt richtig weiter.
- Durchschnitt, V85 und Maximum von heute ändern sich im Lauf des Tages. Zum
  Vergleichen von Tagen die Werte von gestern einschalten: Sie bleiben den
  ganzen Tag gleich, ihr Tagesmittel ist also der Endwert des Vortags.
- Der Mittelwert von „Letzte Geschwindigkeit“ ist nach Zeit gewichtet, nicht
  nach Autos.

### Zähler für die langfristige Auswertung

Dafür ist Speedcam 0.8.0 oder neuer nötig. Bei einer älteren fehlen sie und
erscheinen nach einem Update von selbst.

| Entität | Wert |
|---|---|
| Autos gesamt, nach links, nach rechts, über Limit | Zähler |
| Autos unter 30, 30 bis 40, 40 bis 50, 50 bis 60, 60 bis 70, ab 70 km/h | Zähler |
| Summe Geschwindigkeiten, auch je Richtung | Zähler in km/h |
| Messzeit | Stunden, in denen Bilder der Kamera ankamen |
| V85 dieser Monat, V85 dieses Jahr | von der Speedcam aus den einzelnen Autos berechnet |
| Kalibrierung (Diagnose) | Nummer, die beim letzten Auto galt |

Die Zähler beginnen mit allen Autos, die die Speedcam aufgezeichnet hat, und
laufen nie zurück. Ihr Zuwachs in einer Stunde, an einem Tag, in einem Monat
oder Jahr ist die Zahl der Autos in dieser Zeit. Autos, die während einer Pause
von Home Assistant vorbeifuhren, kommen nachträglich dazu, und zwar zu dem
Zeitpunkt, an dem sie gelesen werden.

- **Durchschnitt für jeden Zeitraum:** Zuwachs der Summe der Geschwindigkeiten
  geteilt durch den Zuwachs der Autos. Das ist genau, anders als ein Mittelwert
  aus Mittelwerten.
- **Autos pro Stunde:** Zuwachs der Autos geteilt durch den Zuwachs der
  Messzeit. Eine Stunde ohne Autos und eine Stunde ohne Messung sind nicht
  dasselbe.
- 50,0 km/h zählt in der Klasse 50 bis 60, ist aber nicht über einem Limit
  von 50.
- „Über Limit“ rechnet mit dem Limit, das beim Zählen des Autos eingestellt
  ist. Wird es geändert, bleibt das bisher Gezählte unverändert.
- Wurde die Speedcam zurückgesetzt, zählen die Zähler weiter.
- **Kalibrierung:** Geschwindigkeiten vor und nach einer neuen Kalibrierung sind
  nicht vergleichbar. Die V85-Sensoren nennen im Attribut `calibrations` die
  enthaltenen Kalibrierungen. Mehr als eine Nummer bedeutet einen gemischten
  Wert.

### Aktionen

Drei Aktionen liefern Daten für Skripte, Dashboards oder Berichte. Sie lesen nur.

| Aktion | Liefert |
|---|---|
| `speedcam.get_statistics` | Anzahl, Durchschnitt, V85, Maximum, Richtungen und Klassen je Stunde, Tag, Monat oder Jahr (höchstens 1000 Einträge) |
| `speedcam.get_profile` | dasselbe nach Tageszeit und Wochentag |
| `speedcam.get_cars` | einzelne Autos, bis zu 1000 je Aufruf |

```yaml
action: speedcam.get_statistics
data:
  period: day
  start: "2026-12-01 00:00:00"
  end: "2027-01-01 00:00:00"
response_variable: result
```

Zeiten ohne Zeitzone gelten als Ortszeit. `measured_seconds` 0 bedeutet, dass
nicht gemessen wurde, null, dass es unbekannt ist. In beiden Fällen heißt eine
Anzahl von 0 nicht „keine Autos“.

## Verhalten bei Störungen

- Schlagen Abfragen fehl, bleiben die letzten Werte bis zu zwei Abfragen lang
  stehen. Ab der dritten sind die Entitäten nicht verfügbar.
- Wurde die Speedcam zurückgesetzt und ihre IDs beginnen neu, setzt die
  Integration neu auf und meldet die dann vorhandenen Autos nicht.
- Antwortet eine Speedcam mit anderer Instanz-Kennung oder mit einer anderen
  Version der Schnittstelle, hält der Eintrag an und nennt den Grund.
- Die Diagnosedatei enthält weder Token noch Host oder Instanz-Kennung, aber
  Zeiten und Geschwindigkeiten der letzten und schnellsten Autos.
- Die Integration liest nur. Sie ändert nie etwas an der Speedcam.

## Entwicklung

Die Tests starten einen echten Home-Assistant-Kern mit einer nachgebildeten
Speedcam und erfundenen Autos und brauchen Python 3.14:

```
pip install -r requirements-test.txt
pytest
```

## Lizenz

[MIT](https://github.com/anwa/ha-speedcam/blob/main/LICENSE)
