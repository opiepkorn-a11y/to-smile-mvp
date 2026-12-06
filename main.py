from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from typing import Optional
import json
import os
import urllib.request
import urllib.error

from contextlib import asynccontextmanager

from abrechnung import router as abrechnung_router
from abrechnung.db import verbindung as abrechnung_db


@asynccontextmanager
async def lifespan(_app):
    abrechnung_db()  # Datenbank beim Start anlegen (für Backup sofort vorhanden)
    if os.getenv("ABRECHNUNG_EINGANG_AKTIV", "").lower() in ("1", "ja", "true"):
        from abrechnung import eingang
        eingang.ueberwachen()
    yield


app = FastAPI(title="To Smile AuftragsApp", lifespan=lifespan)
app.include_router(abrechnung_router)
# Deployment-Version: 2026-08-18 15:16 – Auftragsoberfläche


class HinweisMail(BaseModel):
    empfaenger: str
    auftrag: str
    praxis: str
    faellig: str
    arbeit: str


@app.get("/api/status")
def status():
    return {
        "status": "To Smile AuftragsApp läuft",
        "mail_aktiv": bool(os.getenv("RESEND_API_KEY")),
        "absender_gesetzt": bool(os.getenv("HINWEIS_ABSENDER")),
    }


@app.post("/api/hinweis-mail")
def hinweis_mail(mail: HinweisMail):
    api_key = os.getenv("RESEND_API_KEY")
    absender = os.getenv("HINWEIS_ABSENDER", "To Smile <onboarding@resend.dev>")
    if not api_key:
        raise HTTPException(503, "Mailversand ist noch nicht freigeschaltet.")
    payload = {
        "from": absender,
        "to": [str(mail.empfaenger)],
        "subject": f"Hinweis: Auftrag {mail.auftrag} ist fällig",
        "html": (
            "<h2>To Smile – Auftragshinweis</h2>"
            f"<p>Der Auftrag <strong>{mail.auftrag}</strong> für {mail.praxis} "
            f"ist am <strong>{mail.faellig}</strong> fällig.</p>"
            f"<p>Arbeit: {mail.arbeit}</p>"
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
<header><div class="head"><div class="brand">TO SMILE <small>Aufträge & Erinnerungen</small><div class="mailstate" id="mailState">Mail wird geprüft …</div><a href="/abrechnung" style="color:white;font-size:12px;font-weight:700">→ Abrechnung</a></div><button class="plus" onclick="openForm()" aria-label="Auftrag anlegen">＋</button></div></header>
<main><section class="stats"><div class="stat"><b id="openCount">0</b><span>Offen</span></div><div class="stat due"><b id="dueCount">0</b><span>Heute fällig</span></div><div class="stat late"><b id="lateCount">0</b><span>Überfällig</span></div></section>
<div class="tools"><input id="search" placeholder="Praxis, Patient oder Auftrag suchen …" oninput="render()"><button onclick="exportCSV()">CSV Export</button><button onclick="checkMails(true)" class="mail">Hinweise senden</button></div><div id="list"></div></main>
<dialog id="formDialog"><div class="modalhead" id="formTitle">Neuen Auftrag anlegen</div><form class="form" id="orderForm"><input type="hidden" id="editId"><div class="grid">
<div><label>Auftragsnummer *</label><input id="number" required placeholder="z. B. TS-2026-001"></div><div><label>Praxis / Zahnarzt *</label><input id="practice" required></div>
<div><label>Patient (Initialen) *</label><input id="patient" required placeholder="z. B. M. S."></div><div><label>Arbeit *</label><select id="work" required><option>Zirkonkrone / Brücke</option><option>Teleskoparbeit</option><option>Valplast / Flex Interimsprothese</option><option>Verblendprothese</option><option>Schiene / Retainer</option><option>Reparatur</option><option>Sonstige Arbeit</option></select></div>
<div><label>Eingang</label><input id="received" type="date"></div><div><label>Fällig am *</label><input id="due" type="date" required></div><div class="wide"><label>Hinweis-Mail an</label><input id="email" type="email" placeholder="labor@to-smile.de"></div><div class="wide"><label>Notizen</label><textarea id="notes" rows="3" placeholder="Farbe, Zahnnummer, Material …"></textarea></div>
</div><div class="formactions"><button type="button" onclick="formDialog.close()">Abbrechen</button><button class="primary" type="submit">Auftrag speichern</button></div></form></dialog><div id="toast" class="toast"></div>
<script>
const KEY='tosmile_orders_v2'; let orders=JSON.parse(localStorage.getItem(KEY)||'[]');
const $=id=>document.getElementById(id); const today=()=>new Date().toISOString().slice(0,10); const esc=s=>String(s||'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function save(){localStorage.setItem(KEY,JSON.stringify(orders));render()}
function state(o){if(o.done)return'done';if(o.due<today())return'late';if(o.due===today())return'due';return'open'}
function label(o){let s=state(o);return s==='done'?'Erledigt':s==='late'?'Überfällig':s==='due'?'Heute fällig':'Offen'}
function render(){let q=$('search').value.toLowerCase();let shown=orders.filter(o=>JSON.stringify(o).toLowerCase().includes(q)).sort((a,b)=>(a.done-b.done)||a.due.localeCompare(b.due));$('openCount').textContent=orders.filter(o=>!o.done).length;$('dueCount').textContent=orders.filter(o=>state(o)==='due').length;$('lateCount').textContent=orders.filter(o=>state(o)==='late').length;
$('list').innerHTML=shown.length?shown.map(o=>`<article class="card ${state(o)}"><div class="row"><div class="order">${esc(o.number)}</div><span class="pill ${state(o)}">${label(o)}</span></div><div class="practice">${esc(o.practice)} · ${esc(o.patient)}</div><div class="meta">${esc(o.work)}<br>Fällig: ${new Date(o.due+'T12:00:00').toLocaleDateString('de-DE')}${o.notes?'<br>'+esc(o.notes):''}</div><div class="actions"><button onclick="toggleDone('${o.id}')">${o.done?'Wieder öffnen':'✓ Erledigt'}</button><button onclick="editOrder('${o.id}')">Bearbeiten</button><button onclick="zurRechnung('${o.id}','kv')">📝 KV</button><button onclick="zurRechnung('${o.id}')">€ Rechnung</button>${o.email?`<button class="mail" onclick="sendMail('${o.id}',true)">✉ Hinweis</button>`:''}<button class="danger" onclick="removeOrder('${o.id}')">Löschen</button></div></article>`).join(''):`<div class="empty"><b>Noch keine Aufträge</b>Tippe oben auf ＋ und lege den ersten Auftrag an.</div>`}
function openForm(){orderForm.reset();$('editId').value='';$('formTitle').textContent='Neuen Auftrag anlegen';$('received').value=today();let d=new Date();d.setDate(d.getDate()+7);$('due').value=d.toISOString().slice(0,10);formDialog.showModal()}
function editOrder(id){let o=orders.find(x=>x.id===id);if(!o)return;$('editId').value=id;['number','practice','patient','work','received','due','email','notes'].forEach(k=>$(k).value=o[k]||'');$('formTitle').textContent='Auftrag bearbeiten';formDialog.showModal()}
orderForm.onsubmit=e=>{e.preventDefault();let id=$('editId').value;let data={id:id||crypto.randomUUID(),done:false,mailSentDate:'',created:new Date().toISOString()};['number','practice','patient','work','received','due','email','notes'].forEach(k=>data[k]=$(k).value.trim());if(id){let old=orders.find(o=>o.id===id);data.done=old.done;data.created=old.created;data.mailSentDate=old.mailSentDate||'';data.doneDate=old.doneDate||'';orders=orders.map(o=>o.id===id?data:o)}else orders.push(data);save();formDialog.close();toast('Auftrag gespeichert')};
function toggleDone(id){let o=orders.find(x=>x.id===id);o.done=!o.done;o.doneDate=o.done?today():'';save()}
function zurRechnung(id,dok='rechnung'){let o=orders.find(x=>x.id===id);if(!o)return;sessionStorage.setItem('tosmile_rechnung_vorlage',JSON.stringify({...o,dokument:dok}));location.href='/abrechnung'}
function removeOrder(id){if(confirm('Diesen Auftrag wirklich löschen?')){orders=orders.filter(o=>o.id!==id);save()}}
async function sendMail(id,manual=false){let o=orders.find(x=>x.id===id);if(!o.email)return;try{let r=await fetch('/api/hinweis-mail',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({empfaenger:o.email,auftrag:o.number,praxis:o.practice,faellig:new Date(o.due+'T12:00:00').toLocaleDateString('de-DE'),arbeit:o.work})});let d=await r.json();if(!r.ok)throw Error(d.detail||'Versandfehler');o.mailSentDate=today();save();toast('Hinweis-Mail gesendet')}catch(e){toast(e.message,true)}}
async function checkMails(manual=false){let due=orders.filter(o=>!o.done&&o.email&&o.due<=today()&&(manual||o.mailSentDate!==today()));if(!due.length){toast('Keine fälligen Mail-Hinweise');return}for(let o of due)await sendMail(o.id,manual)}
function exportCSV(){let rows=[['Auftrag','Praxis','Patient','Arbeit','Eingang','Fällig','Status','E-Mail','Notizen'],...orders.map(o=>[o.number,o.practice,o.patient,o.work,o.received,o.due,label(o),o.email,o.notes])];let csv=rows.map(r=>r.map(v=>'"'+String(v||'').replaceAll('"','""')+'"').join(';')).join('\n');let a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff'+csv],{type:'text/csv'}));a.download='to-smile-auftraege.csv';a.click()}
function toast(msg,error=false){let t=$('toast');t.textContent=msg;t.className='toast'+(error?' error':'');t.style.display='block';setTimeout(()=>t.style.display='none',3500)}
async function checkStatus(){try{let r=await fetch('/api/status');let s=await r.json();$('mailState').textContent=s.mail_aktiv?'● Hinweis-Mail aktiv':'○ Hinweis-Mail nicht verbunden'}catch(e){$('mailState').textContent='○ Status nicht erreichbar'}}
render();checkStatus();setTimeout(()=>checkMails(false),1500);
</script></body></html>'''
