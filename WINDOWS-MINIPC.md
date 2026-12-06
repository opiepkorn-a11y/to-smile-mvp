# To Smile auf einem Windows-Mini-PC

Ein kleiner PC im Labor, auf dem das Programm läuft. Wenn er eingeschaltet ist:
- ist die **Abrechnung** im Labor-WLAN erreichbar, auch für die Handy-App für die Auslieferung.
- werden **3Shape-Fälle** aus dem Eingangsordner automatisch zu Kostenvoranschlägen.
- kann **Claude** (über die Claude-Desktop-App auf diesem PC) für Sie in 3Shape Communicate nachsehen und Fälle herunterladen.

Ist der PC aus, ist auch der Zugriff aus. Aus dem Internet ist nichts erreichbar.

> **Hinweis:** Die Windows-Skripte wurden geschrieben, konnten aber noch nicht auf einem echten Windows-PC getestet werden. Bitte beim ersten Einrichten Schritt für Schritt vorgehen und bei Fehlermeldungen das Protokoll (`C:\ToSmile\logs\`) ansehen.

## 1. Gerät

| | Empfehlung |
|---|---|
| Mini-PC | Intel N100 / N150, 16 GB RAM, 512 GB SSD, z. B. Beelink, GMKtec, Minisforum (ca. 200–300 €) |
| Windows | **Windows 11 Pro** (wegen BitLocker-Verschlüsselung). Bei „Home“ auf Pro upgraden |
| Sicherung | externe USB-Festplatte (ca. 60 €) dauerhaft angesteckt, zusätzlich eine zweite im Wechsel außer Haus |
| Netz | per LAN-Kabel an den Router |

## 2. Windows vorbereiten
1. **BitLocker einschalten:** Einstellungen → Datenschutz und Sicherheit → Geräteverschlüsselung bzw. BitLocker. Den Wiederherstellungsschlüssel ausdrucken und sicher aufbewahren. Das ist Pflicht, weil Patientendaten Gesundheitsdaten sind (Art. 9 DSGVO).
2. Eigenes Windows-Konto mit Passwort/PIN. Bildschirmsperre nach 5 Minuten.
3. Netzwerk auf **„Privat“** stellen: Einstellungen → Netzwerk → Ethernet → Netzwerkprofil „Privat“.
4. Im BIOS „**Power on after AC loss**“ / „Restore on AC power loss“ auf *On* stellen. Dann startet der PC nach einem Stromausfall von selbst.
5. Im Router (z. B. FRITZ!Box) dem PC eine **feste IP-Adresse** geben: Heimnetz → Netzwerk → Gerät → „Immer die gleiche IPv4-Adresse zuweisen“.

## 3. Programm installieren
1. Projekt von GitHub als ZIP herunterladen (Code → Download ZIP) und entpacken, z. B. nach `Downloads\to-smile-mvp`.
2. **PowerShell als Administrator** öffnen (Startmenü → „PowerShell“ → Rechtsklick → Als Administrator ausführen).
3. Ausführen (USB-Festplatte hat hier den Buchstaben E:):
   ```powershell
   cd $env:USERPROFILE\Downloads\to-smile-mvp
   powershell -ExecutionPolicy Bypass -File windows\installieren.ps1 -BackupZiel "E:\ToSmile-Backup"
   ```
4. Das Skript zeigt am Ende **Benutzer und Passwort** an. Bitte notieren.

Danach gilt:

| Was | Wo |
|---|---|
| Abrechnung | `http://localhost:8000/abrechnung` (am Mini-PC) bzw. `http://<IP-des-PCs>:8000/abrechnung` im Labor |
| Handy-App | `http://<IP-des-PCs>:8000/ausliefern`, dann „Zum Home-Bildschirm“ |
| Daten | `C:\ToSmile\daten` (nur Administratoren) |
| 3Shape-Eingang | `C:\ToSmile\3Shape-Eingang` |
| Zugangsdaten / Mail-Schlüssel | `C:\ToSmile\.env` |
| Protokolle | `C:\ToSmile\logs` |

Das Programm startet automatisch beim Hochfahren (Aufgabenplanung „To Smile Abrechnung“), auch ohne Anmeldung. Stürzt es ab, startet es nach einer Minute neu. Die **Datensicherung** läuft jede Nacht um 02:30 („To Smile Datensicherung“). Läuft der PC um 02:30 nicht, wird sie beim nächsten Start nachgeholt.

**Update:** neue ZIP-Datei entpacken und `installieren.ps1` erneut ausführen. Daten und Passwort bleiben erhalten.

## 4. 3Shape-Eingangsordner
1. In Chrome/Edge den Download-Ordner auf `C:\ToSmile\3Shape-Eingang` stellen, oder Fälle in 3Shape Communicate gezielt dorthin speichern.
2. Jede **ZIP-Datei** bzw. jeder **Unterordner** ist ein Fall. Der Dateiname bzw. Ordnername wird die **3Shape-Fallnummer**.
3. Das Programm prüft den Ordner jede Minute und legt einen **KV-Entwurf** an, mit allen Scan-Dateien und dem Auftragszettel. Liegt zur gleichen Fallnummer schon ein offener KV vor, werden die Dateien dort ergänzt.
4. Sofort prüfen: Knopf **„⇩ 3Shape-Eingang prüfen“** im Reiter Kostenvoranschläge.
5. Übernommene Dateien liegen danach in `3Shape-Eingang\verarbeitet\<Datum>`, unbrauchbare in `…\fehler`.
6. Im KV dann Praxis, Patient, Positionen und Liefertermin ergänzen und an die Praxis senden.

Dateien werden erst übernommen, wenn sie 20 Sekunden lang unverändert sind. Halbe Downloads (`.crdownload`, `.part`) werden ignoriert.

## 5. Zugriff für Claude, nur solange der PC an ist
Claude arbeitet in der Cloud und kann Ihren PC **nicht von selbst erreichen**. Den Zugriff geben Sie auf dem Mini-PC frei:

1. **Claude-Desktop-App** für Windows installieren (claude.ai/download) und mit Ihrem Konto anmelden.
2. **Chrome** installieren und die Erweiterung **„Claude in Chrome“** hinzufügen. In diesem Chrome melden **Sie selbst** sich bei 3Shape Communicate an. Ihr 3Shape-Passwort geben Sie Claude nie, auch nicht im Chat.
3. Optional in der Desktop-App unter Einstellungen → Claude Code → **Remote Control** den Ordner `C:\ToSmile` freigeben. Dann kann eine Claude-Sitzung (auch vom Handy aus) auf diesem PC arbeiten: Fälle herunterladen, in den Eingangsordner legen, KVs vorbereiten.
4. Jede Freigabe bestätigen Sie in der App. Ist der PC **aus** oder die App **geschlossen**, hat Claude **keinen** Zugriff.

Empfohlener Ablauf: Sie schreiben z. B. „Hol die neuen Fälle von heute aus 3Shape und leg KVs an“. Claude öffnet 3Shape Communicate in Ihrem angemeldeten Chrome, lädt die Fälle in den Eingangsordner, und das Programm erzeugt die KV-Entwürfe. **Prüfen und Versenden bleibt bei Ihnen.**

**Datenschutz:** Dabei sieht Claude Patientendaten aus 3Shape. Klären Sie vorher mit Ihrem Datenschutzbeauftragten, ob das für Ihr Labor zulässig ist. Dazu gehören ein Auftragsverarbeitungsvertrag mit Anthropic (bei Team-/Enterprise-Tarifen verfügbar) und ein Eintrag im Verzeichnis der Verarbeitungstätigkeiten. Ohne diese Klärung Claude nur für Fälle ohne Patientennamen nutzen oder den Eingangsordner von Hand befüllen.

## 6. Wiederherstellen
1. Aufgabe „To Smile Abrechnung“ in der Aufgabenplanung beenden.
2. Gewünschte Sicherung (`abrechnung-JJJJ-MM-TT….db`) aus dem Backup-Ordner nach `C:\ToSmile\daten\abrechnung.db` kopieren, die Ordner `fotos` und `dateien` ebenfalls zurückkopieren.
3. Aufgabe wieder starten.

Den Wiederherstellungsweg bitte **einmal testen**, bevor echte Rechnungen geschrieben werden.
