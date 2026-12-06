# 3Shape Communicate – Stand und Anfrage

## Was heute funktioniert
- Am Kostenvoranschlag bzw. an der Rechnung wird die **3Shape-Fallnummer** hinterlegt.
- Scans (STL/PLY/OBJ/ZIP) und Auftragszettel (PDF) aus 3Shape Communicate werden **heruntergeladen und im Vorgang hochgeladen**. Sie werden unveränderlich gespeichert (SHA-256) und jede Nacht mitgesichert.
- Nach der Freigabe des KV sind die Dateien auch an der Rechnung sichtbar.
- Ein Link öffnet 3Shape Communicate im Browser.
- **Eingangsordner:** heruntergeladene Fälle (ZIP oder Ordner) werden automatisch zu KV-Entwürfen. Auf dem Mini-PC kann Claude das Herunterladen übernehmen, siehe [WINDOWS-MINIPC.md](WINDOWS-MINIPC.md).

## Warum noch keine automatische Übernahme
3Shape Communicate hat keine öffentlich dokumentierte Programmierschnittstelle. Laut 3Shape-Support läuft die Anbindung von Laborverwaltungsprogrammen über **3Shape Dental System** (Control Panel → Communicate Integration → „Lab Management System Integration“) und ist bei 3Shape nur für bestimmte Partner freigeschaltet.

## Anfrage an 3Shape bzw. den Händler (Vorlage)

> Betreff: Zugang zur Lab-Management-System-Integration für 3Shape Communicate
>
> Sehr geehrte Damen und Herren,
>
> wir sind ein Dentallabor (Kunden-/Communicate-Konto: ________) und nutzen eine eigene Laborverwaltung. Wir möchten eingehende Fälle aus 3Shape Communicate (Fallnummer, Praxis, Patientenkennung, Auftragsart, Liefertermin, Scan-Dateien) automatisch übernehmen und den Status zurückmelden.
>
> Bitte teilen Sie uns mit:
> 1. ob es für Labore eine API bzw. die Lab-Management-System-Integration gibt und unter welchen Bedingungen (Partnervertrag, Kosten),
> 2. welche technische Dokumentation (Datenformat, Schnittstelle, Testzugang) Sie dafür bereitstellen,
> 3. ob dafür eine Lizenz von 3Shape Dental System nötig ist.
>
> Mit freundlichen Grüßen

Sobald Dokumentation und Zugang vorliegen, kann die Übernahme direkt in den Kostenvoranschlag eingebaut werden.
