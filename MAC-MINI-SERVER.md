# To Smile AuftragsApp auf dem Mac mini betreiben

Diese Anleitung richtet die AuftragsApp so ein, dass sie dauerhaft auf einem
Mac mini im Labor läuft – auch nach Neustart oder Stromausfall.

**Zeitbedarf:** ca. 30–45 Minuten.
**Voraussetzung:** Mac mini mit macOS 13 (Ventura) oder neuer, Internetzugang.

---

## Wo liegen die Auftragsdaten?

Alle Aufträge werden **zentral auf dem Mac mini** gespeichert, in einer
SQLite-Datenbank:

```
~/to-smile-mvp/daten/auftraege.db
```

- Alle Geräte (Labor-PC, iPad, Handy) sehen **dieselbe Auftragsliste**.
  Die Anzeige aktualisiert sich alle 30 Sekunden und beim Zurückwechseln in die App.
- Die App legt **jeden Tag automatisch eine Sicherung** an:
  `~/to-smile-mvp/daten/sicherungen/auftraege-JJJJ-MM-TT.db`. Die letzten 30 Tage bleiben erhalten.
- Ein anderer Speicherort lässt sich in der `.env` mit `DATA_DIR=…` festlegen.

**Umstieg von der alten Version:** Früher lagen die Aufträge im Browser des
jeweiligen Geräts. Beim **ersten Öffnen** der neuen Version übernimmt jedes
Gerät seine alten Aufträge automatisch auf den Mac mini. Es erscheint die
Meldung „… Aufträge von diesem Gerät übernommen“. Deshalb nach dem Umstieg
**jedes bisher genutzte Gerät einmal** mit der neuen Adresse öffnen.
Aufträge, die schon vorhanden sind, werden dabei nicht überschrieben.

> Die alten Browserdaten hängen an der Adresse. Lief die App bisher z. B. unter
> einer Vercel-Adresse, müsst ihr sie dort vorher per **„CSV Export“** sichern
> oder auf die neue Version dort umstellen. Unter einer anderen Adresse sieht die
> App die alten Daten nicht.

---

## 1. Mac mini vorbereiten

### 1.1 Benutzer
Am besten einen eigenen Benutzer anlegen, z. B. **„tosmile“**
(Systemeinstellungen → Benutzer:innen & Gruppen). Alles Weitere als dieser
Benutzer erledigen.

### 1.2 Dauerbetrieb einstellen
Systemeinstellungen → **Energie**:
- **„Automatischen Ruhezustand verhindern, wenn das Display aus ist“** → **an**
- **„Nach Stromausfall automatisch starten“** → **an**
- **„Ruhezustand von Festplatten aktivieren, wenn möglich“** → aus

Alternativ im Terminal (fragt nach dem Passwort):
```bash
sudo pmset -a sleep 0 disksleep 0 autorestart 1 womp 1
```

### 1.3 FileVault und Anmeldung nach Neustart
Der Dienst startet, sobald der Benutzer angemeldet ist.

- **FileVault an (empfohlen, verschlüsselte Festplatte):** Nach einem
  Stromausfall muss **einmal das Passwort** am Mac mini eingegeben werden
  (Bildschirm/Tastatur oder per Bildschirmfreigabe). Danach startet die App
  von selbst.
- **FileVault aus:** Unter Systemeinstellungen → Benutzer:innen & Gruppen →
  **„Automatisch anmelden als: tosmile“** einstellen. Dann startet alles ohne
  Eingriff. Nur wählen, wenn der Mac mini an einem sicheren Ort steht.

Eine kleine **USV** (unterbrechungsfreie Stromversorgung, ca. 60–100 €)
verhindert, dass ein kurzer Stromausfall überhaupt einen Neustart auslöst.

### 1.4 Updates
Systemeinstellungen → Allgemein → Softwareupdate → automatische
**Sicherheitsupdates** an. Große macOS-Updates lieber von Hand einspielen.

---

## 2. Python installieren

Python 3 von **https://www.python.org/downloads/macos/** herunterladen und
installieren (Standard-Installer).

Prüfen im Terminal (Programme → Dienstprogramme → Terminal):
```bash
python3 --version
```
Es sollte `Python 3.9` oder neuer erscheinen.

---

## 3. App auf den Mac mini holen

> **Wichtig:** Die App muss direkt im Benutzerordner liegen –
> **nicht** in „Schreibtisch“, „Dokumente“, „Downloads“ oder iCloud.
> macOS blockiert dort Hintergrunddienste.

Mit Git (wird beim ersten Aufruf ggf. automatisch nachinstalliert):
```bash
cd ~
git clone https://github.com/opiepkorn-a11y/to-smile-mvp.git
cd ~/to-smile-mvp
```

---

## 4. Installieren

```bash
cd ~/to-smile-mvp
./macos/install.sh
```

Das Skript:
1. legt eine eigene Python-Umgebung an (`.venv`) und installiert die Abhängigkeiten,
2. legt die Konfigurationsdatei `.env` an,
3. richtet den launchd-Dienst ein (`~/Library/LaunchAgents/de.tosmile.auftragsapp.plist`),
4. startet die App und prüft, ob sie antwortet.

**Nicht mit `sudo` ausführen.**

---

## 5. Mail-Zugangsdaten eintragen

```bash
open -e ~/to-smile-mvp/.env
```

Eintragen:
```
RESEND_API_KEY=re_xxxxxxxxxxxxxxxx
HINWEIS_ABSENDER=To Smile <hinweis@to-smile.de>
```
Speichern und die App neu starten (siehe Abschnitt 8). Die Datei `.env` ist nur
für den Benutzer lesbar und wird **nicht** ins Git-Repository übernommen.

Prüfen: In der App oben muss **„● Hinweis-Mail aktiv“** stehen.

---

## 6. App im Labor-Netz öffnen

Auf jedem Gerät im gleichen WLAN/Netzwerk im Browser:
```
http://<Name-des-Mac-mini>.local:8000
```
Den Namen zeigt das Installationsskript am Ende an (oder: Systemeinstellungen →
Allgemein → Freigaben → „Lokaler Hostname“).

Fragt macOS beim ersten Start, ob „Python“ eingehende Verbindungen annehmen
darf → **Erlauben**.

**Tipp:** Im Router dem Mac mini eine **feste IP-Adresse** zuweisen
(z. B. 192.168.178.50). Dann funktioniert auch `http://192.168.178.50:8000`.

---

## 7. Zugriff von außerhalb des Labors (optional)

**Keine Portfreigabe im Router einrichten** – die App hat noch keine
Anmeldung, jeder mit der Adresse könnte sie nutzen.

Empfohlen ist **Tailscale** (kostenlos für kleine Teams):
1. https://tailscale.com/download auf dem Mac mini **und** auf Handy/Laptop installieren.
2. Überall mit demselben Konto anmelden.
3. Unterwegs aufrufen: `http://<name-des-mac-mini>:8000`
   (Name steht in der Tailscale-App).

So ist die App nur für eure eigenen Geräte erreichbar.

---

## 8. Alltag: Steuern, Prüfen, Aktualisieren

| Was | Befehl |
|---|---|
| Läuft die App? | `curl http://127.0.0.1:8000/api/status` |
| Neu starten (z. B. nach `.env`-Änderung) | `launchctl kickstart -k gui/$(id -u)/de.tosmile.auftragsapp` |
| Anhalten | `launchctl bootout gui/$(id -u)/de.tosmile.auftragsapp` |
| Wieder einschalten | `./macos/install.sh` |
| Protokoll | `tail -f ~/Library/Logs/to-smile/auftragsapp.log` |
| Fehlerprotokoll | `tail -n 50 ~/Library/Logs/to-smile/auftragsapp-fehler.log` |
| Dienst ganz entfernen | `./macos/uninstall.sh` |

**Update auf neue Version:**
```bash
cd ~/to-smile-mvp
git pull
./macos/install.sh
```

---

## 9. Backup

- **Time Machine** auf eine externe Festplatte einrichten
  (Systemeinstellungen → Allgemein → Time Machine).
- Die `.env` (API-Schlüssel) zusätzlich sicher aufbewahren, z. B. im Passwort-Manager.
- Aufträge: Time Machine sichert automatisch auch `~/to-smile-mvp/daten/`,
  inklusive der täglichen Sicherungen.

**Sicherung zurückspielen** (z. B. nach versehentlichem Löschen):
```bash
launchctl bootout gui/$(id -u)/de.tosmile.auftragsapp
cd ~/to-smile-mvp/daten
mv auftraege.db auftraege-defekt.db; rm -f auftraege.db-wal auftraege.db-shm
cp sicherungen/auftraege-2026-12-11.db auftraege.db   # gewünschtes Datum
cd ~/to-smile-mvp && ./macos/install.sh
```

---

## 10. Fehlerbehebung

| Problem | Lösung |
|---|---|
| `install.sh`: „Permission denied“ | `chmod +x macos/*.sh` und erneut starten |
| „App-Ordner liegt in …Documents“ | Ordner nach `~/to-smile-mvp` verschieben, `install.sh` erneut ausführen |
| App von anderen Geräten nicht erreichbar | In `.env` muss `HOST=0.0.0.0` stehen; macOS-Firewall: Python erlauben; Gerät im selben Netz? |
| „Adresse bereits in Verwendung“ im Fehlerprotokoll | Anderen Port in `.env` setzen (z. B. `PORT=8080`) und neu starten |
| „○ Hinweis-Mail nicht verbunden“ | `RESEND_API_KEY` in `.env` prüfen, App neu starten |
| „⚠ Datenbank nicht erreichbar“ | Fehlerprotokoll ansehen; ist der Ordner `daten` beschreibbar / die Platte voll? |
| App startet nach Stromausfall nicht | Ist der Benutzer angemeldet? (siehe 1.3) |

---

## Hinweis zu Synadoc / Signadoc-Bebbel

Diese Abrechnungsprogramme laufen unter **Windows** und nicht direkt auf dem
Mac mini. Die Abrechnung bleibt auf dem Windows-PC im Labor; der Mac mini
übernimmt nur die AuftragsApp.
