from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, ValidationError
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Any, List
import html
import json
import os
import sqlite3
import threading
import time
import urllib.request
import urllib.error

app = FastAPI(title="To Smile AuftragsApp")
# Deployment-Version: 2026-12-12 – Aufträge zentral in SQLite


# ---------------------------------------------------------------------------
# Datenbank
# ---------------------------------------------------------------------------

def _datenordner() -> Path:
    if os.getenv("DATA_DIR"):
        return Path(os.getenv("DATA_DIR")).expanduser()
    if os.getenv("VERCEL"):
        # Vercel hat kein dauerhaftes Dateisystem – Daten gehen dort verloren.
        return Path("/tmp/to-smile")
    return Path(__file__).resolve().parent / "daten"


DATEN_DIR = _datenordner()
DB_PFAD = DATEN_DIR / "auftraege.db"
SICHERUNG_DIR = DATEN_DIR / "sicherungen"
SICHERUNGEN_BEHALTEN = 30

# JSON-Feld (Oberfläche) -> Spalte (Datenbank)
SPALTEN = {
    "id": "id",
    "number": "nummer",
    "practice": "praxis",
    "patient": "patient",
    "work": "arbeit",
    "received": "eingang",
    "due": "faellig",
    "email": "email",
    "notes": "notizen",
    "done": "erledigt",
    "mailSentDate": "mail_gesendet_am",
    "created": "angelegt",
}


def db() -> sqlite3.Connection:
    DATEN_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PFAD, timeout=15)
    con.row_factory = sqlite3.Row
    return con


def db_einrichten() -> None:
    with closing(db()) as con, con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute(
            """CREATE TABLE IF NOT EXISTS auftraege (
                id               TEXT PRIMARY KEY,
                nummer           TEXT NOT NULL,
                praxis           TEXT NOT NULL,
                patient          TEXT NOT NULL,
                arbeit           TEXT NOT NULL,
                eingang          TEXT NOT NULL DEFAULT '',
                faellig          TEXT NOT NULL,
                email            TEXT NOT NULL DEFAULT '',
                notizen          TEXT NOT NULL DEFAULT '',
                erledigt         INTEGER NOT NULL DEFAULT 0,
                mail_gesendet_am TEXT NOT NULL DEFAULT '',
                angelegt         TEXT NOT NULL DEFAULT '',
                geaendert        TEXT NOT NULL DEFAULT ''
            )"""
        )


def heute() -> str:
    return date.today().isoformat()


def jetzt() -> str:
    return datetime.now().isoformat(timespec="seconds")


def zeile_zu_json(z: sqlite3.Row) -> dict:
    d = {feld: z[spalte] for feld, spalte in SPALTEN.items()}
    d["done"] = bool(d["done"])
    return d


def auftrag_laden(con: sqlite3.Connection, auftrag_id: str) -> sqlite3.Row:
    z = con.execute("SELECT * FROM auftraege WHERE id = ?", (auftrag_id,)).fetchone()
    if z is None:
        raise HTTPException(404, "Auftrag nicht gefunden.")
    return z


# ---------------------------------------------------------------------------
# Tägliche Sicherung (konsistente Kopie, auch während die App läuft)
# ---------------------------------------------------------------------------

def sicherung_erstellen() -> None:
    SICHERUNG_DIR.mkdir(parents=True, exist_ok=True)
    ziel = SICHERUNG_DIR / f"auftraege-{heute()}.db"
    if ziel.exists():
        return
    tmp = ziel.with_suffix(".tmp")
    with closing(db()) as quelle, closing(sqlite3.connect(tmp)) as kopie:
        quelle.backup(kopie)
    tmp.replace(ziel)
    alte = sorted(SICHERUNG_DIR.glob("auftraege-*.db"))[:-SICHERUNGEN_BEHALTEN]
    for datei in alte:
        datei.unlink(missing_ok=True)


def _sicherungs_schleife() -> None:
    while True:
        try:
            sicherung_erstellen()
        except Exception as exc:  # Sicherung darf die App nie stoppen
            print(f"Sicherung fehlgeschlagen: {exc}", flush=True)
        time.sleep(3600)


@app.on_event("startup")
def beim_start() -> None:
    db_einrichten()
    if not os.getenv("VERCEL"):
        threading.Thread(target=_sicherungs_schleife, daemon=True).start()


# ---------------------------------------------------------------------------
# Aufträge
# ---------------------------------------------------------------------------

DATUM = r"^(\d{4}-\d{2}-\d{2})?$"


class Auftrag(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9-]{8,64}$")
    number: str = Field(min_length=1, max_length=100)
    practice: str = Field(min_length=1, max_length=200)
    patient: str = Field(min_length=1, max_length=100)
    work: str = Field(min_length=1, max_length=200)
    received: str = Field("", pattern=DATUM)
    due: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    email: str = Field("", max_length=254)
    notes: str = Field("", max_length=5000)
    done: bool = False
    mailSentDate: str = Field("", pattern=DATUM)
    created: str = Field("", max_length=40)


@app.get("/api/auftraege")
def auftraege_liste():
    with closing(db()) as con:
        zeilen = con.execute("SELECT * FROM auftraege ORDER BY erledigt, faellig").fetchall()
    return [zeile_zu_json(z) for z in zeilen]


@app.put("/api/auftraege/{auftrag_id}")
def auftrag_speichern(auftrag_id: str, a: Auftrag):
    """Legt einen Auftrag an oder aktualisiert ihn.

    'angelegt' und 'mail_gesendet_am' verwaltet der Server; sie werden bei
    einer Bearbeitung nicht vom Gerät überschrieben.
    """
    if a.id != auftrag_id:
        raise HTTPException(400, "Auftrags-ID passt nicht.")
    with closing(db()) as con, con:
        con.execute(
            """INSERT INTO auftraege (id, nummer, praxis, patient, arbeit, eingang, faellig,
                                      email, notizen, erledigt, angelegt, geaendert)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                   nummer=excluded.nummer, praxis=excluded.praxis, patient=excluded.patient,
                   arbeit=excluded.arbeit, eingang=excluded.eingang, faellig=excluded.faellig,
                   email=excluded.email, notizen=excluded.notizen, erledigt=excluded.erledigt,
                   geaendert=excluded.geaendert""",
            (a.id, a.number, a.practice, a.patient, a.work, a.received, a.due,
             a.email, a.notes, int(a.done), a.created or jetzt(), jetzt()),
        )
        return zeile_zu_json(auftrag_laden(con, a.id))


@app.delete("/api/auftraege/{auftrag_id}")
def auftrag_loeschen(auftrag_id: str):
    with closing(db()) as con, con:
        n = con.execute("DELETE FROM auftraege WHERE id = ?", (auftrag_id,)).rowcount
    return {"geloescht": n}


@app.post("/api/auftraege/import")
def auftraege_importieren(eintraege: List[Any]):
    """Übernimmt Aufträge, die bisher nur im Browser eines Geräts lagen.

    Bereits vorhandene IDs werden nicht überschrieben, damit ein zweites Gerät
    mit altem Stand nichts kaputt macht.
    """
    if len(eintraege) > 10000:
        raise HTTPException(413, "Zu viele Einträge.")
    neu = vorhanden = fehlerhaft = 0
    with closing(db()) as con, con:
        for roh in eintraege:
            try:
                if isinstance(roh, dict):
                    roh = {k: ("" if v is None and k != "done" else v) for k, v in roh.items()}
                a = Auftrag.model_validate(roh)
            except ValidationError:
                fehlerhaft += 1
                continue
            cur = con.execute(
                """INSERT OR IGNORE INTO auftraege (id, nummer, praxis, patient, arbeit, eingang,
                       faellig, email, notizen, erledigt, mail_gesendet_am, angelegt, geaendert)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (a.id, a.number, a.practice, a.patient, a.work, a.received, a.due, a.email,
                 a.notes, int(a.done), a.mailSentDate, a.created or jetzt(), jetzt()),
            )
            if cur.rowcount:
                neu += 1
            else:
                vorhanden += 1
    return {"neu": neu, "vorhanden": vorhanden, "fehlerhaft": fehlerhaft}


# ---------------------------------------------------------------------------
# Hinweis-Mails
# ---------------------------------------------------------------------------

mail_lock = threading.Lock()


def datum_de(iso: str) -> str:
    try:
        return date.fromisoformat(iso).strftime("%d.%m.%Y")
    except ValueError:
        return iso


def mail_senden(empfaenger: str, auftrag: str, praxis: str, faellig: str, arbeit: str) -> dict:
    api_key = os.getenv("RESEND_API_KEY")
    absender = os.getenv("HINWEIS_ABSENDER", "To Smile <onboarding@resend.dev>")
    if not api_key:
        raise HTTPException(503, "Mailversand ist noch nicht freigeschaltet.")
    e = html.escape
    payload = {
        "from": absender,
        "to": [str(empfaenger)],
        "subject": f"Hinweis: Auftrag {auftrag} ist fällig",
        "html": (
            "<h2>To Smile – Auftragshinweis</h2>"
            f"<p>Der Auftrag <strong>{e(auftrag)}</strong> für {e(praxis)} "
            f"ist am <strong>{e(faellig)}</strong> fällig.</p>"
            f"<p>Arbeit: {e(arbeit)}</p>"
        ),
    }
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "To-Smile-AuftragsApp/1.0",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise HTTPException(502, f"Mail konnte nicht gesendet werden: {detail}")
    except Exception as exc:
        raise HTTPException(502, f"Mail konnte nicht gesendet werden: {exc}")


def hinweis_fuer_zeile(con: sqlite3.Connection, z: sqlite3.Row) -> None:
    mail_senden(z["email"], z["nummer"], z["praxis"], datum_de(z["faellig"]), z["arbeit"])
    con.execute("UPDATE auftraege SET mail_gesendet_am = ? WHERE id = ?", (heute(), z["id"]))
    con.commit()


@app.post("/api/auftraege/{auftrag_id}/hinweis")
def auftrag_hinweis(auftrag_id: str):
    with mail_lock, closing(db()) as con:
        z = auftrag_laden(con, auftrag_id)
        if not z["email"]:
            raise HTTPException(400, "Für diesen Auftrag ist keine E-Mail-Adresse hinterlegt.")
        hinweis_fuer_zeile(con, z)
        return zeile_zu_json(auftrag_laden(con, auftrag_id))


@app.post("/api/hinweise/senden")
def faellige_hinweise_senden(alle: bool = False):
    """Sendet Hinweise für alle fälligen, offenen Aufträge.

    alle=False: nur Aufträge, die heute noch keinen Hinweis bekommen haben
    (automatischer Lauf – mehrere Geräte lösen so keine doppelten Mails aus).
    """
    if not os.getenv("RESEND_API_KEY"):
        raise HTTPException(503, "Mailversand ist noch nicht freigeschaltet.")
    gesendet, fehler = 0, []
    with mail_lock, closing(db()) as con:
        sql = "SELECT * FROM auftraege WHERE erledigt = 0 AND email <> '' AND faellig <= ?"
        if not alle:
            sql += " AND mail_gesendet_am <> ?"
        zeilen = con.execute(sql, (heute(),) if alle else (heute(), heute())).fetchall()
        for z in zeilen:
            try:
                hinweis_fuer_zeile(con, z)
                gesendet += 1
            except HTTPException as exc:
                fehler.append({"auftrag": z["nummer"], "meldung": exc.detail})
    return {"faellig": len(zeilen), "gesendet": gesendet, "fehler": fehler}


class HinweisMail(BaseModel):
    empfaenger: str
    auftrag: str
    praxis: str
    faellig: str
    arbeit: str


@app.post("/api/hinweis-mail")
def hinweis_mail(mail: HinweisMail):
    """Älterer Einzelversand ohne Auftragsbezug (für Kompatibilität)."""
    return mail_senden(mail.empfaenger, mail.auftrag, mail.praxis, mail.faellig, mail.arbeit)


@app.get("/api/status")
def status():
    try:
        with closing(db()) as con:
            anzahl = con.execute("SELECT COUNT(*) FROM auftraege").fetchone()[0]
        db_ok = True
    except Exception:
        anzahl, db_ok = None, False
    return {
        "status": "To Smile AuftragsApp läuft",
        "mail_aktiv": bool(os.getenv("RESEND_API_KEY")),
        "absender_gesetzt": bool(os.getenv("HINWEIS_ABSENDER")),
        "datenbank_ok": db_ok,
        "auftraege": anzahl,
        "dauerhaft_gespeichert": not bool(os.getenv("VERCEL")) or bool(os.getenv("DATA_DIR")),
    }


@app.get("/", response_class=HTMLResponse)
def startseite():
    return HTMLResponse(PAGE)


PAGE = r'''<!doctype html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>To Smile AuftragsApp</title>
<style>
:root{--blue:#123a63;--cyan:#23a6b8;--bg:#f3f6f8;--red:#c73535;--orange:#d97706;--green:#16815a;--line:#dce4e9}
*{box-sizing:border-box}body{margin:0;background:var(--bg);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#193047}
header{background:linear-gradient(135deg,var(--blue),#17637c);color:white;padding:calc(18px + env(safe-area-inset-top)) 18px 18px;position:sticky;top:0;z-index:5;box-shadow:0 3px 14px #102d4930}
.head{max-width:980px;margin:auto;display:flex;align-items:center;justify-content:space-between}.brand{font-weight:800;font-size:22px}.brand small{display:block;font-size:12px;font-weight:500;opacity:.82;margin-top:3px}.mailstate{font-size:11px;margin-top:5px;font-weight:700}.plus{border:0;border-radius:12px;background:white;color:var(--blue);font-size:25px;width:44px;height:44px;font-weight:600}
main{max-width:980px;margin:auto;padding:16px 14px 80px}.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:9px;margin-bottom:14px}.stat{background:white;border-radius:14px;padding:13px 10px;text-align:center;box-shadow:0 2px 10px #16324b12}.stat b{display:block;font-size:22px}.stat span{font-size:11px;color:#607385}.stat.due b{color:var(--orange)}.stat.late b{color:var(--red)}
.tools{display:flex;gap:8px;margin-bottom:14px}.tools input{flex:1}.tools button{white-space:nowrap}.empty{text-align:center;background:white;border-radius:16px;padding:48px 20px;color:#657789}.empty b{display:block;color:var(--blue);font-size:18px;margin-bottom:8px}
.card{background:white;border-radius:16px;margin:0 0 11px;padding:15px;box-shadow:0 2px 10px #16324b12;border-left:5px solid var(--cyan)}.card.late{border-left-color:var(--red)}.card.due{border-left-color:var(--orange)}.card.done{border-left-color:var(--green);opacity:.7}.row{display:flex;justify-content:space-between;gap:10px;align-items:start}.order{font-weight:800;color:var(--blue);font-size:16px}.pill{font-size:11px;padding:5px 8px;border-radius:20px;background:#e7f5f7;color:#176578;font-weight:700}.pill.late{background:#fde8e8;color:var(--red)}.pill.due{background:#fff0d7;color:#a85a00}.pill.done{background:#e1f4ec;color:var(--green)}.practice{font-weight:650;margin:8px 0 3px}.meta{font-size:13px;color:#607385;line-height:1.45}.actions{display:flex;gap:7px;margin-top:12px;flex-wrap:wrap}
button,.btn{cursor:pointer;border:1px solid var(--line);background:white;color:var(--blue);border-radius:10px;padding:9px 11px;font-weight:650}.primary{background:var(--blue);color:white;border-color:var(--blue)}.mail{background:#e7f5f7;border-color:#b6e2e8}.danger{color:var(--red)}
input,select,textarea{width:100%;border:1px solid #cbd7df;border-radius:10px;padding:11px;font:inherit;background:white}label{font-size:12px;font-weight:700;color:#526a7d;display:block;margin-bottom:5px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.wide{grid-column:1/-1}
dialog{border:0;border-radius:18px;padding:0;width:min(92vw,620px);box-shadow:0 20px 70px #10283e55}dialog::backdrop{background:#0d263b88}.modalhead{padding:17px 19px;background:var(--blue);color:white;font-size:18px;font-weight:800}.form{padding:18px}.formactions{display:flex;justify-content:flex-end;gap:9px;margin-top:18px}.toast{position:fixed;left:50%;bottom:25px;transform:translateX(-50%);background:#18354c;color:white;padding:12px 17px;border-radius:12px;z-index:20;display:none;max-width:90%;text-align:center}.toast.error{background:#9d2929}
@media(max-width:560px){.grid{grid-template-columns:1fr}.wide{grid-column:auto}.tools{flex-wrap:wrap}.tools input{flex-basis:100%}}
</style></head><body>
<header><div class="head"><div class="brand">TO SMILE <small>Aufträge & Erinnerungen</small><div class="mailstate" id="mailState">Mail wird geprüft …</div></div><button class="plus" onclick="openForm()" aria-label="Auftrag anlegen">＋</button></div></header>
<main><section class="stats"><div class="stat"><b id="openCount">0</b><span>Offen</span></div><div class="stat due"><b id="dueCount">0</b><span>Heute fällig</span></div><div class="stat late"><b id="lateCount">0</b><span>Überfällig</span></div></section>
<div class="tools"><input id="search" placeholder="Praxis, Patient oder Auftrag suchen …" oninput="render()"><button onclick="exportCSV()">CSV Export</button><button onclick="checkMails(true)" class="mail">Hinweise senden</button></div><div id="list"></div></main>
<dialog id="formDialog"><div class="modalhead" id="formTitle">Neuen Auftrag anlegen</div><form class="form" id="orderForm"><input type="hidden" id="editId"><div class="grid">
<div><label>Auftragsnummer *</label><input id="number" required placeholder="z. B. TS-2026-001"></div><div><label>Praxis / Zahnarzt *</label><input id="practice" required></div>
<div><label>Patient (Initialen) *</label><input id="patient" required placeholder="z. B. M. S."></div><div><label>Arbeit *</label><select id="work" required><option>Zirkonkrone / Brücke</option><option>Teleskoparbeit</option><option>Valplast / Flex Interimsprothese</option><option>Verblendprothese</option><option>Schiene / Retainer</option><option>Reparatur</option><option>Sonstige Arbeit</option></select></div>
<div><label>Eingang</label><input id="received" type="date"></div><div><label>Fällig am *</label><input id="due" type="date" required></div><div class="wide"><label>Hinweis-Mail an</label><input id="email" type="email" placeholder="labor@to-smile.de"></div><div class="wide"><label>Notizen</label><textarea id="notes" rows="3" placeholder="Farbe, Zahnnummer, Material …"></textarea></div>
</div><div class="formactions"><button type="button" onclick="formDialog.close()">Abbrechen</button><button class="primary" type="submit">Auftrag speichern</button></div></form></dialog><div id="toast" class="toast"></div>
<script>
const ALT_KEY='tosmile_orders_v2', MIGRIERT_KEY='tosmile_orders_v2_zentral'; let orders=[], loaded=false;
const $=id=>document.getElementById(id); const esc=s=>String(s||'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const isoLocal=d=>d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0'); const today=()=>isoLocal(new Date());
const newId=()=>(window.crypto&&crypto.randomUUID)?crypto.randomUUID():Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,12)+Math.random().toString(36).slice(2,8);
async function api(method,url,body){let r=await fetch(url,{method,headers:body!==undefined?{'Content-Type':'application/json'}:{},body:body!==undefined?JSON.stringify(body):undefined});let d=null;try{d=await r.json()}catch(e){}if(!r.ok){let m=d&&d.detail;if(Array.isArray(m))m='Bitte Eingaben prüfen: '+m.map(x=>x.loc[x.loc.length-1]).join(', ');throw Error(m||('Serverfehler '+r.status))}return d}
function state(o){if(o.done)return'done';if(o.due<today())return'late';if(o.due===today())return'due';return'open'}
function label(o){let s=state(o);return s==='done'?'Erledigt':s==='late'?'Überfällig':s==='due'?'Heute fällig':'Offen'}
function render(){if(!loaded){$('list').innerHTML='<div class="empty"><b>Aufträge werden geladen …</b></div>';return}let q=$('search').value.toLowerCase();let shown=orders.filter(o=>JSON.stringify(o).toLowerCase().includes(q)).sort((a,b)=>(a.done-b.done)||a.due.localeCompare(b.due));$('openCount').textContent=orders.filter(o=>!o.done).length;$('dueCount').textContent=orders.filter(o=>state(o)==='due').length;$('lateCount').textContent=orders.filter(o=>state(o)==='late').length;
$('list').innerHTML=shown.length?shown.map(o=>`<article class="card ${state(o)}"><div class="row"><div class="order">${esc(o.number)}</div><span class="pill ${state(o)}">${label(o)}</span></div><div class="practice">${esc(o.practice)} · ${esc(o.patient)}</div><div class="meta">${esc(o.work)}<br>Fällig: ${new Date(o.due+'T12:00:00').toLocaleDateString('de-DE')}${o.mailSentDate?' · Hinweis gesendet: '+new Date(o.mailSentDate+'T12:00:00').toLocaleDateString('de-DE'):''}${o.notes?'<br>'+esc(o.notes):''}</div><div class="actions"><button onclick="toggleDone('${o.id}')">${o.done?'Wieder öffnen':'✓ Erledigt'}</button><button onclick="editOrder('${o.id}')">Bearbeiten</button>${o.email?`<button class="mail" onclick="sendMail('${o.id}')">✉ Hinweis</button>`:''}<button class="danger" onclick="removeOrder('${o.id}')">Löschen</button></div></article>`).join(''):`<div class="empty"><b>Noch keine Aufträge</b>Tippe oben auf ＋ und lege den ersten Auftrag an.</div>`}
async function load(quiet=false){try{orders=await api('GET','/api/auftraege');loaded=true;render()}catch(e){if(!quiet)toast('Aufträge konnten nicht geladen werden: '+e.message,true)}}
function upsertLocal(o){let i=orders.findIndex(x=>x.id===o.id);if(i>=0)orders[i]=o;else orders.push(o);render()}
async function migrate(){if(localStorage.getItem(MIGRIERT_KEY))return;let alt=[];try{alt=JSON.parse(localStorage.getItem(ALT_KEY)||'[]')}catch(e){}if(!Array.isArray(alt)||!alt.length){localStorage.setItem(MIGRIERT_KEY,today());return}try{let r=await api('POST','/api/auftraege/import',alt);localStorage.setItem(MIGRIERT_KEY,today());if(r.neu||r.fehlerhaft)toast(r.neu+(r.neu===1?' Auftrag':' Aufträge')+' von diesem Gerät übernommen'+(r.fehlerhaft?' ('+r.fehlerhaft+' fehlerhaft)':''),r.fehlerhaft>0)}catch(e){toast('Übernahme der Gerätedaten fehlgeschlagen: '+e.message,true)}}
function openForm(){orderForm.reset();$('editId').value='';$('formTitle').textContent='Neuen Auftrag anlegen';$('received').value=today();let d=new Date();d.setDate(d.getDate()+7);$('due').value=isoLocal(d);formDialog.showModal()}
function editOrder(id){let o=orders.find(x=>x.id===id);if(!o)return;$('editId').value=id;['number','practice','patient','work','received','due','email','notes'].forEach(k=>$(k).value=o[k]||'');$('formTitle').textContent='Auftrag bearbeiten';formDialog.showModal()}
orderForm.onsubmit=async e=>{e.preventDefault();let id=$('editId').value;let old=id&&orders.find(o=>o.id===id);let data={id:id||newId(),done:old?old.done:false,mailSentDate:old?old.mailSentDate:'',created:old?old.created:''};['number','practice','patient','work','received','due','email','notes'].forEach(k=>data[k]=$(k).value.trim());let btn=orderForm.querySelector('button[type=submit]');btn.disabled=true;try{upsertLocal(await api('PUT','/api/auftraege/'+encodeURIComponent(data.id),data));formDialog.close();toast('Auftrag gespeichert')}catch(err){toast('Nicht gespeichert: '+err.message,true)}finally{btn.disabled=false}};
async function toggleDone(id){let o=orders.find(x=>x.id===id);if(!o)return;try{upsertLocal(await api('PUT','/api/auftraege/'+encodeURIComponent(id),{...o,done:!o.done}))}catch(e){toast('Nicht gespeichert: '+e.message,true)}}
async function removeOrder(id){if(!confirm('Diesen Auftrag wirklich löschen?'))return;try{await api('DELETE','/api/auftraege/'+encodeURIComponent(id));orders=orders.filter(o=>o.id!==id);render()}catch(e){toast('Nicht gelöscht: '+e.message,true)}}
async function sendMail(id){try{upsertLocal(await api('POST','/api/auftraege/'+encodeURIComponent(id)+'/hinweis'));toast('Hinweis-Mail gesendet')}catch(e){toast(e.message,true)}}
async function checkMails(manual=false){try{let r=await api('POST','/api/hinweise/senden'+(manual?'?alle=true':''));if(r.gesendet)await load(true);if(r.fehler.length)toast(r.fehler.length+' Hinweis(e) nicht gesendet: '+r.fehler[0].meldung,true);else if(r.gesendet)toast(r.gesendet+' Hinweis-Mail(s) gesendet');else if(manual)toast('Keine fälligen Mail-Hinweise')}catch(e){if(manual)toast(e.message,true)}}
function exportCSV(){let rows=[['Auftrag','Praxis','Patient','Arbeit','Eingang','Fällig','Status','E-Mail','Notizen'],...orders.map(o=>[o.number,o.practice,o.patient,o.work,o.received,o.due,label(o),o.email,o.notes])];let csv=rows.map(r=>r.map(v=>'"'+String(v||'').replaceAll('"','""')+'"').join(';')).join('\n');let a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['﻿'+csv],{type:'text/csv'}));a.download='to-smile-auftraege.csv';a.click()}
function toast(msg,error=false){let t=$('toast');t.textContent=msg;t.className='toast'+(error?' error':'');t.style.display='block';clearTimeout(t._h);t._h=setTimeout(()=>t.style.display='none',4000)}
async function checkStatus(){try{let s=await api('GET','/api/status');$('mailState').textContent=(s.mail_aktiv?'● Hinweis-Mail aktiv':'○ Hinweis-Mail nicht verbunden')+(s.datenbank_ok?'':' · ⚠ Datenbank nicht erreichbar')}catch(e){$('mailState').textContent='○ Server nicht erreichbar'}}
setInterval(()=>{if(!formDialog.open&&!document.hidden)load(true)},30000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!formDialog.open)load(true)});
(async()=>{render();checkStatus();await migrate();await load();setTimeout(()=>checkMails(false),1500)})();
</script></body></html>'''
