# To Smile – Laborabrechnung

Abrechnungsmodul für das Dentallabor: Kassenrechnungen (BEL II) und Privatrechnungen (BEB), XRechnung, Labor-XML, Druck/PDF und eine Konformitätserklärung nach MDR.

Aufruf: **`/abrechnung`** (Link auch oben in der Auftrags-App).

## Funktionen

| Bereich | Umsetzung |
|---|---|
| Leistungskatalog | BEL II, BEB, Material, Sonstiges. Pflege per Formular oder **CSV-Import** (`art;nummer;bezeichnung;einheit;preis;mwst`) |
| Rechnungsentwurf | Praxis, Patient, Auftrag, Zähne/Kiefer, Versorgung, Positionen, Materialnachweis (Charge/LOT, CE) |
| Prüfung vor Festschreibung | Pflichtangaben nach § 14 Abs. 4 UStG, XRechnung-Regeln (BR-DE), IBAN-Prüfziffer, Herstellungsort (§ 87 Abs. 1a SGB V), Hinweise zu Steuersätzen und BEB auf Kassenrechnung |
| Festschreiben | fortlaufende, lückenlose Rechnungsnummer `RE-JJJJ-00001`. Stammdaten werden eingefroren. Danach ist die Rechnung **unveränderlich** (Datenbank-Trigger) |
| Storno | nur per Stornorechnung (Typ 384, mit Bezug auf das Original). Kein Löschen |
| Manipulationsschutz | SHA-256-Prüfsummenkette über alle Rechnungen, Anzeige in der Rechnungsliste |
| XRechnung 3.0 (UBL) | E-Rechnung nach EN 16931 für den B2B-Versand an die Praxis |
| Labor-XML | strukturierter Export aller Abrechnungsdaten (siehe Einschränkung unten) |
| Druck / PDF | Rechnung + **Erklärung für Sonderanfertigungen** (Art. 52 Abs. 8, Anhang XIII MDR) |
| GoBD | CSV-Export des Rechnungsausgangs (Datenzugriff Betriebsprüfung), unveränderliches Änderungsprotokoll |
| USt | 7 % für zahntechnische Leistungen (§ 12 Abs. 2 Nr. 6 UStG), 19 % / 0 % wählbar, USt je Steuersatz auf die Summe |

| Offene Posten | Zahlungseingänge (auch Teilzahlungen), Übersicht offen/überfällig, Zahlungen nur stornierbar, nicht löschbar |
| Mahnwesen | Zahlungserinnerung, 1. Mahnung, 2. und letzte Mahnung; Mahngebühr, Verzugspauschale 40 € (§ 288 Abs. 5 BGB, einmalig), Verzugszinsen 9 %-Punkte über Basiszinssatz (§ 288 Abs. 2 BGB) |
| E-Mail-Versand | Rechnung (XRechnung-XML + Ansicht) und Mahnungen per Resend; Patientendaten nur im Anhang, nicht im Mailtext; Versandprotokoll |
| Auftrag → Rechnung | Knopf „€ Rechnung“ in der Auftrags-App legt einen vorbefüllten Entwurf an |
| Liefernachweis (Handy-App `/ausliefern`) | Foto bei der Auslieferung aufnehmen, Empfänger und Bemerkung; Bild wird auf dem Handy verkleinert und ohne GPS/EXIF gespeichert, unveränderlich mit SHA-256-Prüfsumme, Anzeige in der Rechnung |
| Kostenvoranschlag | KV mit eigener Nummer (`KV-JJJJ-0001`), Liefertermin, Gültigkeit, 3Shape-Fallnummer und Falldateien (STL/PLY/ZIP/PDF); Druck/Mail an die Praxis; Freigabe erfassen → Rechnungsentwurf entsteht automatisch |
| Rechnung zur Kontrolle | Nach dem Lieferfoto: Leistungsdatum = Liefertag, Rechnung erscheint „zur Kontrolle“; ein Klick „festschreiben & senden“ |
| 3Shape-Eingangsordner | ZIP-Dateien/Ordner aus 3Shape Communicate werden automatisch zu KV-Entwürfen mit Falldateien (`ABRECHNUNG_EINGANG_AKTIV=1`) |
| Datensicherung | tägliche, geprüfte Sicherung (`python -m abrechnung.backup`), im Docker-Paket automatisch |

**Installation auf der Synology:** siehe [SYNOLOGY.md](SYNOLOGY.md) (Docker-Paket mit automatischem Backup).
**Installation auf einem Windows-Mini-PC** (inkl. Claude-Zugriff auf 3Shape, nur wenn der PC an ist): siehe [WINDOWS-MINIPC.md](WINDOWS-MINIPC.md).

## Starten

```bash
pip install -r requirements.txt
ABRECHNUNG_DB=/pfad/zu/abrechnung.db ABRECHNUNG_PASSWORT=… uvicorn main:app
```

Tests: `pip install pytest httpx && pytest`

## Vor dem Echtbetrieb unbedingt erledigen

1. **Dauerhafter Speicher.** Auf Vercel (Serverless) liegen die Daten nur in `/tmp` und gehen verloren. Rechnungen müssen 8 Jahre (§ 147 AO / § 14b UStG), die MDR-Dokumentation 10 Jahre aufbewahrt werden. Betrieb deshalb auf einem eigenen Server/NAS mit `ABRECHNUNG_DB` und **regelmäßigem Backup**. Die Oberfläche warnt, solange das nicht der Fall ist.
2. **BEL-II-Preisliste der eigenen KZV-Region** importieren. Die Beispielpositionen haben 0,00 € und sind Platzhalter. Nummern und Bezeichnungen mit dem offiziellen BEL II abgleichen.
3. **Offizielles VDZI-Schema für den Labordatenaustausch** (Anlage 3 zum BEL II, Übertragung über KIM) beschaffen: vdzi.de → „Richtlinien und Verträge“ bzw. gkv-datenaustausch.de. Die jetzige `labor.xml` nutzt einen **eigenen Namensraum** und ist nicht das amtliche Format. Mit dem XSD wird `abrechnung/laborxml.py` angepasst und mit `pruefe_gegen_xsd()` geprüft.
4. **XRechnung mit dem KoSIT-Validator prüfen.** Die erzeugten Dateien sind gegen das offizielle UBL-2.1-XSD geprüft und gültig. Die Geschäftsregeln (Schematron) prüft der Test `test_xrechnung_kosit_validator`, wenn `KOSIT_DIR` auf Validator und XRechnung-Konfiguration zeigt.
5. **Steuerberater** die Rechnungsvorlage, die Steuersätze und die Verfahrensdokumentation (GoBD) abnehmen lassen.
6. **Datenschutz:** Patientendaten sind Gesundheitsdaten (Art. 9 DSGVO). Server nur über HTTPS betreiben und den Passwortschutz aktivieren: `ABRECHNUNG_PASSWORT` setzen (Benutzer: `ABRECHNUNG_BENUTZER`, Standard `labor`). Ohne Passwort zeigt die Oberfläche eine Warnung.
