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
