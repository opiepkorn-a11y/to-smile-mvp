# To Smile Abrechnung auf der Synology einrichten

Diese Anleitung gilt für Synology-Geräte mit **DSM 7.2** oder neuer und **Container Manager** (z. B. DS224+ / DS225+).
Je nach DSM-Version können Menüpunkte leicht anders heißen.

Zeitbedarf: ca. 30–45 Minuten.

---

## 1. Synology vorbereiten (einmalig)

1. Synology nach Anleitung des Herstellers einrichten. Die zwei Festplatten als **SHR oder RAID 1** (gespiegelt) einrichten, Dateisystem **Btrfs**.
2. **Systemsteuerung → Benutzer und Gruppe:** einen eigenen Administrator mit langem Passwort anlegen und den Standardbenutzer „admin“ deaktivieren.
3. **Persönlich → Sicherheit → Zwei-Faktor-Authentifizierung** für den Administrator einschalten.
4. **Systemsteuerung → Aktualisieren und Wiederherstellen:** automatische Updates (wichtige Updates) einschalten.
5. **Systemsteuerung → QuickConnect:** **ausschalten**. Der Zugriff von außen läuft nur über das VPN des Routers (Schritt 8).
6. **Paket-Zentrum:** **Container Manager** installieren. Dabei wird automatisch der freigegebene Ordner `docker` angelegt.

## 2. Feste Adresse im Router

Damit die Synology immer unter derselben Adresse erreichbar ist:

- **FRITZ!Box:** *Heimnetz → Netzwerk → Netzwerkverbindungen →* bei der Synology auf den Stift klicken → **„Diesem Netzwerkgerät immer die gleiche IPv4-Adresse zuweisen“** anhaken → *Übernehmen*.
- Die Adresse notieren, z. B. `192.168.178.20`.

## 3. Programm auf die Synology kopieren

1. Auf GitHub das Repository öffnen → grüner Knopf **Code → Download ZIP** → ZIP-Datei entpacken.
2. In der Synology **File Station** öffnen → Ordner `docker` → neuen Ordner **`to-smile`** anlegen.
3. Den **Inhalt** des entpackten Ordners in `docker/to-smile` hochladen. Wichtig sind:
   `Dockerfile`, `docker-compose.yml`, `docker-start.sh`, `requirements.txt`, `main.py`, `.env.beispiel` und der Ordner `abrechnung`.

## 4. Passwort festlegen

1. In File Station die Datei **`.env.beispiel`** kopieren und die Kopie in **`.env`** umbenennen.
   (Falls Dateien mit Punkt nicht angezeigt werden: *Einstellungen → Versteckte Dateien anzeigen*.)
2. `.env` öffnen (Rechtsklick → *Öffnen mit Texteditor*; den Texteditor gibt es im Paket-Zentrum) und eintragen:
   ```
   ABRECHNUNG_BENUTZER=labor
   ABRECHNUNG_PASSWORT=ein-langes-eigenes-Passwort-mindestens-16-Zeichen
   ```
   Für den E-Mail-Versand zusätzlich `RESEND_API_KEY` und `HINWEIS_ABSENDER` (Absenderadresse Ihrer Domain) eintragen.
3. Speichern. Diese Datei enthält Ihr Passwort: **nicht weitergeben**.

## 5. Programm starten

1. **Container Manager → Projekt → Erstellen**
2. Projektname: `to-smile`
3. Pfad: `/docker/to-smile` auswählen
4. Quelle: **„Vorhandene docker-compose.yml verwenden“**
5. *Weiter → Weiter → Fertig.* Der Container Manager baut das Programm (dauert beim ersten Mal 2–5 Minuten) und startet zwei Container:
   - `to-smile-app` – das Programm
   - `to-smile-backup` – die tägliche Sicherung um 02:30 Uhr
6. Beide Container starten nach einem Neustart oder Stromausfall automatisch wieder.

## 6. Öffnen

Im Browser eines Labor-PCs: **`http://192.168.178.20:8000/abrechnung`** (Ihre Adresse aus Schritt 2)
Anmeldung mit Benutzer und Passwort aus der `.env`.

Dann zuerst **Labor-Stammdaten**, **Praxen** und die **BEL-II-Preisliste** (Leistungen → CSV importieren) einrichten.

Die Datenbank liegt in `docker/to-smile/data/abrechnung.db`. **Diesen Ordner niemals löschen.**

## 6a. Handy-App für die Auslieferung einrichten

1. Handy ins **WLAN des Labors** bringen (unterwegs: VPN einschalten, siehe Schritt 8).
2. Im Browser öffnen: **`http://192.168.178.20:8000/ausliefern`** und mit Benutzer/Passwort anmelden.
3. Auf den Startbildschirm legen:
   - **iPhone (Safari):** Teilen-Symbol → **„Zum Home-Bildschirm“**
   - **Android (Chrome):** Menü ⋮ → **„Zum Startbildschirm hinzufügen“**
4. Bedienung: Arbeit antippen → **📷 Foto aufnehmen** → Name des Empfängers → **Liefernachweis speichern**.
   Das Foto erscheint sofort in der Rechnung im Abschnitt **„Liefernachweis“**.

Damit eine Arbeit in der App erscheint, muss im Abrechnungsprogramm ein **Rechnungsentwurf** dazu existieren
(z. B. über den Knopf „€ Rechnung“ am Auftrag). Fotos liegen in `docker/to-smile/data/fotos/` und werden nie gelöscht.

## 7. Datensicherung (sehr wichtig)

Das Programm legt **jede Nacht** eine geprüfte Kopie der Datenbank in `docker/to-smile/backup` ab (aufbewahrt 400 Tage, mindestens die letzten 14). Neue Lieferfotos werden dabei nach `backup/fotos/` kopiert.
Das schützt vor versehentlichem Löschen, aber **nicht** vor Brand, Diebstahl oder Erpressungs-Software. Deshalb zusätzlich:

1. **Schnappschüsse:** Paket **Snapshot Replication** installieren → *Schnappschüsse* → Ordner `docker` → Zeitplan **täglich**, Aufbewahrung **30 Tage**, wenn angeboten **„unveränderliche Schnappschüsse“** einschalten (Schutz vor Erpressungs-Software).
2. **Kopie außer Haus:** Paket **Hyper Backup** installieren → *Erstellen → Datensicherungsaufgabe* →
   - Ziel: **USB-Festplatte** (diese regelmäßig mitnehmen und gegen eine zweite tauschen) **und/oder** einen Cloud-Speicher (z. B. Synology C2).
   - Ordner: `docker/to-smile` auswählen.
   - **Client-seitige Verschlüsselung einschalten** und das Passwort sicher (auf Papier, im Tresor) aufbewahren.
   - Zeitplan: täglich, z. B. 03:30 Uhr (nach der Programm-Sicherung).
   - Bei einem Cloud-Anbieter einen **Vertrag zur Auftragsverarbeitung** (Art. 28 DSGVO) abschließen; Synology C2 bietet ihn an.
3. Einmal im Vierteljahr **testweise wiederherstellen** (siehe unten), damit Sie sicher sind, dass die Sicherung funktioniert.

### Wiederherstellen

1. Container Manager → Projekt `to-smile` → **Stoppen**.
2. In File Station `data/abrechnung.db` in `abrechnung.db.defekt` umbenennen.
3. Die gewünschte Sicherung aus `backup/` (z. B. `abrechnung-2026-12-05_023000.db`) nach `data/` kopieren und in `abrechnung.db` umbenennen.
4. Falls Fotos fehlen: den Inhalt von `backup/fotos/` nach `data/fotos/` kopieren (vorhandene Dateien überspringen).
5. Projekt **Starten**. In der Rechnungsliste muss unten „Prüfsummenkette … intakt“ stehen.

## 8. Zugriff von unterwegs (VPN über die FRITZ!Box)

**Keine Portfreigabe für die Synology oder Port 8000 einrichten!** Von außen nur über VPN:

1. FRITZ!Box: *Internet → Freigaben → VPN (WireGuard) → VPN-Verbindung hinzufügen →* **„Einzelnes Gerät verbinden“** (Handy/Laptop) → Namen vergeben → *Fertigstellen*.
2. Den angezeigten **QR-Code** mit der App **WireGuard** (iPhone/Android) scannen bzw. die Einstellungsdatei am Laptop importieren.
3. Unterwegs WireGuard einschalten → dann funktioniert `http://192.168.178.20:8000/abrechnung` wie im Labor.

(Bei älteren FRITZ!OS-Versionen ohne WireGuard: zuerst FRITZ!OS aktualisieren.)

## 9. Updates des Programms

1. Neue ZIP-Datei von GitHub herunterladen.
2. In `docker/to-smile` **nur** die Programmdateien ersetzen (`main.py`, Ordner `abrechnung`, `Dockerfile`, `docker-compose.yml`, `docker-start.sh`, `requirements.txt`).
   **Nicht** ersetzen oder löschen: `data/`, `backup/`, `.env`.
3. Container Manager → Projekt `to-smile` → **Aktion → Erstellen** (neu bauen). Danach startet es automatisch.

## Gut zu wissen

- **Auftrags-App:** Die Aufträge auf der Startseite (`/`) werden bisher **im Browser** des jeweiligen Geräts gespeichert, nicht auf der Synology. Rechnungen, Zahlungen und Mahnungen liegen dagegen sicher in der Datenbank auf der Synology.
- **Verschlüsselte Verbindung im Labor:** Im Labornetz läuft die Verbindung über `http`. Wer zusätzlich `https` möchte: *Systemsteuerung → Anmeldeportal → Erweitert → Reverse Proxy* einen Eintrag von `https://…:8443` auf `http://localhost:8000` anlegen.
- **USV:** Eine kleine USV (z. B. APC Back-UPS) per USB anschließen und unter *Systemsteuerung → Hardware & Energie → USV* aktivieren. So fährt die Synology bei Stromausfall sauber herunter.
