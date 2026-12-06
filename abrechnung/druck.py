"""Druckbare Rechnung (HTML → im Browser „Als PDF speichern“) inkl.
Konformitätserklärung für Sonderanfertigungen nach Anhang XIII MDR."""
from __future__ import annotations

import datetime as dt
from html import escape

from .rechnung import dez


def _e(v) -> str:
    return escape(str(v or ""))


def _eur(v) -> str:
    s = f"{dez(v):,.2f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def _datum(iso: str) -> str:
    try:
        return dt.date.fromisoformat(iso).strftime("%d.%m.%Y")
    except (TypeError, ValueError):
        return _e(iso)


def _menge(v) -> str:
    d = dez(v)
    return str(int(d)) if d == d.to_integral() else str(d).replace(".", ",")


STIL = """
body{font-family:Arial,Helvetica,sans-serif;color:#1b2b3a;font-size:10.5pt;margin:0}
.seite{max-width:780px;margin:0 auto;padding:28px 34px;page-break-after:always}
.seite:last-child{page-break-after:auto}
.absz{font-size:8pt;color:#555;border-bottom:1px solid #999;display:inline-block;margin-bottom:6px}
.kopf{display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:28px}
.labor{text-align:right;font-size:9pt;line-height:1.45}.labor b{font-size:13pt;color:#123a63}
h1{font-size:16pt;color:#123a63;margin:20px 0 4px}
.meta{display:grid;grid-template-columns:auto auto;gap:2px 18px;font-size:9.5pt;margin:12px 0 18px}
table{width:100%;border-collapse:collapse;font-size:9.5pt}th{text-align:left;border-bottom:1.5px solid #123a63;padding:5px 4px}
td{border-bottom:1px solid #dde4ea;padding:5px 4px;vertical-align:top}.r{text-align:right;white-space:nowrap}
.summen{margin-left:auto;width:320px;margin-top:10px}.summen td{border:0;padding:3px 4px}.summen .end td{border-top:1.5px solid #123a63;font-weight:bold;font-size:11pt}
.hinweis{font-size:8.5pt;color:#333;margin-top:16px;line-height:1.45}
.fuss{font-size:8pt;color:#555;border-top:1px solid #ccc;margin-top:28px;padding-top:8px;display:flex;justify-content:space-between;gap:12px}
.storno{color:#b00020}.entwurf{position:fixed;top:40%;left:12%;font-size:72pt;color:#d0000022;transform:rotate(-25deg);pointer-events:none}
.box{border:1px solid #9aaab8;padding:10px 12px;margin:10px 0}.unterschrift{margin-top:46px;border-top:1px solid #333;width:280px;font-size:9pt;padding-top:4px}
.knopf{position:fixed;right:16px;bottom:16px;padding:10px 14px;background:#123a63;color:#fff;border:0;border-radius:8px;cursor:pointer}
@media print{.knopf{display:none}@page{size:A4;margin:12mm}}
"""


def rechnung_html(r: dict) -> str:
    lab, pr = r["labor"], r["praxis"] or {}
    ist_kv = r.get("dokument") == "kv"
    entwurf = r["status"] == "entwurf" and not ist_kv
    storno = r["typ"] == "384"
    titel = "Kostenvoranschlag" if ist_kv else ("Stornorechnung" if storno else "Rechnung")
    if r["abrechnungsart"] == "GKV":
        titel += " – Kassenleistung (BEL II)"
    else:
        titel += " – Privatleistung"

    zeilen = []
    for p in r["positionen"]:
        zeilen.append(
            f"<tr><td>{p['pos']}</td><td>{_e(p['art'])} {_e(p['nummer'])}</td>"
            f"<td>{_e(p['bezeichnung'])}</td><td>{_e(p['zahn'])}</td>"
            f"<td class=r>{_menge(p['menge'])} {_e(p['einheit'])}</td>"
            f"<td class=r>{_eur(p['einzelpreis'])}</td><td class=r>{_e(p['mwst'])} %</td>"
            f"<td class=r>{_eur(p['betrag'])}</td></tr>")
    steuer = "".join(
        f"<tr><td>USt {s['satz']} % auf {_eur(s['basis'])}</td><td class=r>{_eur(s['steuer'])}</td></tr>"
        for s in r["steuern"])
    mats = "".join(
        f"<tr><td>{_e(m.get('bezeichnung'))}</td><td>{_e(m.get('hersteller'))}</td>"
        f"<td>{_e(m.get('charge'))}</td><td>{_e(m.get('ce'))}</td><td>{_e(m.get('menge'))}</td></tr>"
        for m in r["materialien_liste"])
    mat_tab = (f"<h3>Materialnachweis</h3><table><tr><th>Material</th><th>Hersteller</th><th>Charge/LOT</th>"
               f"<th>CE/Norm</th><th>Menge</th></tr>{mats}</table>") if mats else ""

    hinweise = [f"<b>Herstellungsort:</b> {_e(r['herstellungsort'])}, {_e(r['herstellungsland'])} "
                "(Angabe gem. § 87 Abs. 1a SGB V)."]
    if any(s["satz"] == "7" for s in r["steuern"]):
        hinweise.append("Zahntechnische Leistungen unterliegen dem ermäßigten Steuersatz gem. § 12 Abs. 2 Nr. 6 UStG.")
    if r["abrechnungsart"] == "GKV":
        hinweise.append("Abrechnung der Kassenleistungen nach dem Bundeseinheitlichen Leistungsverzeichnis "
                        "(BEL II) zu den vereinbarten Höchstpreisen.")
    if storno:
        hinweise.append(f"Diese Stornorechnung hebt Rechnung {_e(r.get('storno_von_nummer'))} vollständig auf.")
    if r.get("bemerkung"):
        hinweise.append(_e(r["bemerkung"]))
    if ist_kv:
        hinweise.append("Dieser Kostenvoranschlag ist unverbindlich. Mehr- oder Minderaufwand, der sich erst bei der "
                        "Herstellung ergibt, sowie Materialpreisänderungen (insbesondere Edelmetall) werden "
                        "nach tatsächlichem Aufwand berechnet und vorab mitgeteilt.")
        if r["abrechnungsart"] == "GKV":
            hinweise.append("Zur Vorlage mit dem Heil- und Kostenplan. Kassenleistungen nach BEL II zu den "
                            "vereinbarten Höchstpreisen.")
        hinweise.append("<b>Freigabe:</b> Bitte bestätigen Sie den Kostenvoranschlag per Antwort-E-Mail "
                        "oder mit Unterschrift auf diesem Dokument.<br><br><br>"
                        "_______________________________<br>Datum, Unterschrift/Praxisstempel")
    elif not storno:
        hinweise.append(f"Zahlbar ohne Abzug bis {_datum(r['faellig'])} auf das unten genannte Konto. "
                        f"Verwendungszweck: {_e(r['nummer'])}.")

    nummer = _e(r["kv_nummer"]) if ist_kv else (_e(r["nummer"]) if r["nummer"] else "— (Entwurf)")
    if ist_kv:
        kopfdaten = (f"<span>KV-Nummer:</span><b>{nummer}</b><span>Datum:</span><span>"
                     f"{_datum((r.get('erstellt_am') or '')[:10])}</span>"
                     + (f"<span>Gültig bis:</span><span>{_datum(r['gueltig_bis'])}</span>" if r.get("gueltig_bis") else "")
                     + (f"<span>Geplanter Liefertermin:</span><span>{_datum(r['liefertermin'])}</span>"
                        if r.get("liefertermin") else ""))
    else:
        kopfdaten = (f"<span>Rechnungsnummer:</span><b>{nummer}</b><span>Rechnungsdatum:</span><span>"
                     f"{_datum(r['rechnungsdatum']) if r['rechnungsdatum'] else '—'}</span>"
                     f"<span>Leistungsdatum:</span><span>{_datum(r['leistungsdatum'])}</span>")
    seite1 = f"""
<div class="seite">{'<div class="entwurf">ENTWURF</div>' if entwurf else ''}
<div class="kopf"><div><div class="absz">{_e(lab.get('name'))} · {_e(lab.get('strasse'))} · {_e(lab.get('plz'))} {_e(lab.get('ort'))}</div><br>
<b>{_e(pr.get('name'))}</b><br>{_e(pr.get('zahnarzt'))}<br>{_e(pr.get('strasse'))}<br>{_e(pr.get('plz'))} {_e(pr.get('ort'))}</div>
<div class="labor"><b>{_e(lab.get('name'))}</b><br>{_e(lab.get('strasse'))}<br>{_e(lab.get('plz'))} {_e(lab.get('ort'))}<br>
Tel. {_e(lab.get('telefon'))}<br>{_e(lab.get('email'))}</div></div>
<h1 class="{'storno' if storno else ''}">{titel}</h1>
<div class="meta">{kopfdaten}
<span>Patient:</span><span>{_e(r['patient'])}</span>
{f"<span>Auftrag:</span><span>{_e(r['auftragsnummer'])}</span>" if r.get('auftragsnummer') else ''}
{f"<span>Versorgung:</span><span>{_e(r['versorgung'])}</span>" if r.get('versorgung') else ''}
{f"<span>Zähne/Kiefer:</span><span>{_e(r['zahnangabe'])}</span>" if r.get('zahnangabe') else ''}
{f"<span>Kundennummer:</span><span>{_e(pr.get('kundennummer'))}</span>" if pr.get('kundennummer') else ''}</div>
<table><tr><th>Pos.</th><th>Nr.</th><th>Leistung</th><th>Zahn</th><th class=r>Menge</th><th class=r>Einzelpreis</th><th class=r>USt</th><th class=r>Betrag</th></tr>
{''.join(zeilen)}</table>
<table class="summen"><tr><td>Summe netto</td><td class=r>{_eur(r['netto'])}</td></tr>{steuer}
<tr class="end"><td>{'Voraussichtlicher Betrag' if ist_kv else 'Rechnungsbetrag'}</td><td class=r>{_eur(r['brutto'])}</td></tr></table>
{mat_tab}
<div class="hinweis">{'<br>'.join(hinweise)}</div>
<div class="fuss"><div>{_e(lab.get('name'))}<br>Inhaber/GF: {_e(lab.get('inhaber'))}<br>{_e(lab.get('handelsregister'))}</div>
<div>{'Steuernr.: ' + _e(lab.get('steuernummer')) + '<br>' if lab.get('steuernummer') else ''}{'USt-IdNr.: ' + _e(lab.get('ustid')) if lab.get('ustid') else ''}</div>
<div>{_e(lab.get('bank'))}<br>IBAN: {_e(lab.get('iban'))}<br>BIC: {_e(lab.get('bic'))}</div></div>
{f'<div class="fuss"><div>Prüfsumme (SHA-256): {_e(r["hash"][:32])}…</div></div>' if r.get('hash') else ''}
</div>"""
    return seite1


def konformitaet_html(r: dict) -> str:
    """Erklärung nach Anhang XIII Abschnitt 1 der Verordnung (EU) 2017/745."""
    lab, pr = r["labor"], r["praxis"] or {}
    mats = ", ".join(
        " ".join(x for x in [m.get("bezeichnung", ""), f"({m['hersteller']})" if m.get("hersteller") else "",
                             f"LOT {m['charge']}" if m.get("charge") else ""] if x)
        for m in r["materialien_liste"]) or "siehe Materialnachweis"
    produkt = r.get("versorgung") or ", ".join(p["bezeichnung"] for p in r["positionen"][:4])
    return f"""
<div class="seite"><h1>Erklärung für Sonderanfertigungen</h1>
<p>gemäß Artikel 52 Absatz 8 und Anhang XIII Abschnitt 1 der Verordnung (EU) 2017/745 über Medizinprodukte (MDR)</p>
<div class="box"><b>Hersteller:</b> {_e(lab.get('name'))}, {_e(lab.get('strasse'))}, {_e(lab.get('plz'))} {_e(lab.get('ort'))}, {_e(lab.get('land'))}<br>
<b>Für die Einhaltung der Regulierungsvorschriften verantwortliche Person (Art. 15 MDR):</b> {_e(lab.get('prrc'))}<br>
<b>Herstellungsort:</b> {_e(r['herstellungsort'])}, {_e(r['herstellungsland'])}</div>
<div class="box"><b>Identifizierung des Produkts:</b> {_e(produkt)}<br>
<b>Zähne/Kiefer:</b> {_e(r.get('zahnangabe')) or '—'}<br>
<b>Auftrags-/Rechnungsbezug:</b> {_e(r.get('auftragsnummer')) or '—'} / {_e(r['nummer']) or 'Entwurf'}<br>
<b>Verwendete Materialien:</b> {_e(mats)}</div>
<div class="box"><b>Patient (Name oder Kennung):</b> {_e(r['patient'])}<br>
<b>Verordnende Person / Gesundheitseinrichtung:</b> {_e(pr.get('zahnarzt'))}, {_e(pr.get('name'))}, {_e(pr.get('ort'))}<br>
<b>Spezifische Merkmale laut Verordnung:</b> gemäß zahnärztlichem Auftrag {_e(r.get('auftragsnummer'))}</div>
<p>Das oben bezeichnete Produkt ist eine Sonderanfertigung und ausschließlich für den genannten Patienten bestimmt.</p>
<p>Das Produkt entspricht den in Anhang I der Verordnung (EU) 2017/745 aufgeführten grundlegenden Sicherheits- und
Leistungsanforderungen. Abweichungen: <b>keine</b> (falls zutreffend, hier die nicht vollständig erfüllten Anforderungen mit Begründung angeben).</p>
<p>Die Dokumentation gemäß Anhang XIII Abschnitt 2 wird mindestens 10 Jahre (bei implantierbaren Produkten 15 Jahre)
nach Inverkehrbringen aufbewahrt.</p>
<div class="unterschrift">Ort, Datum, Unterschrift ({_e(lab.get('prrc') or lab.get('inhaber'))})</div>
</div>"""


def dokument(r: dict, mit_erklaerung: bool = True) -> str:
    teile = rechnung_html(r)
    if mit_erklaerung and r["typ"] != "384":
        teile += konformitaet_html(r)
    titel = _e(r["nummer"] or r.get("kv_nummer") or "Rechnungsentwurf")
    return (f"<!doctype html><html lang=de><head><meta charset=utf-8><title>{titel}</title>"
            f"<style>{STIL}</style></head><body><button class=knopf onclick=print()>Drucken / PDF</button>"
            f"{teile}</body></html>")


def mahnung_html(m: dict, r: dict) -> str:
    """Zahlungserinnerung / Mahnung als druckbares Dokument."""
    lab, pr = r["labor"], r["praxis"] or {}
    zeilen = [("Offener Rechnungsbetrag", m["offen"])]
    if dez(m.get("fruehere_kosten", 0)) > 0:
        zeilen.append(("Kosten früherer Mahnungen", m["fruehere_kosten"]))
    if dez(m["gebuehr"]) > 0:
        zeilen.append(("Mahngebühr", m["gebuehr"]))
    if dez(m["pauschale"]) > 0:
        zeilen.append(("Verzugspauschale (§ 288 Abs. 5 BGB)", m["pauschale"]))
    if dez(m["zinsen"]) > 0:
        zeilen.append((f"Verzugszinsen (§ 288 Abs. 2 BGB), {m['zinssatz']}", m["zinsen"]))
    tabelle = "".join(f"<tr><td>{_e(t)}</td><td class=r>{_eur(b)}</td></tr>" for t, b in zeilen)
    if m["stufe"] == 1:
        text = (f"sicher ist es Ihrer Aufmerksamkeit entgangen: Unsere Rechnung {_e(r['nummer'])} vom "
                f"{_datum(r['rechnungsdatum'])} (Patient: {_e(r['patient'])}) war am {_datum(r['faellig'])} fällig "
                "und ist noch nicht vollständig beglichen. Wir bitten Sie, den offenen Betrag bis zum unten "
                "genannten Datum zu überweisen.")
    elif m["stufe"] == 2:
        text = (f"leider konnten wir zu unserer Rechnung {_e(r['nummer'])} vom {_datum(r['rechnungsdatum'])} "
                f"(Patient: {_e(r['patient'])}) trotz Zahlungserinnerung keinen vollständigen Zahlungseingang "
                "feststellen. Wir fordern Sie auf, den unten aufgeführten Gesamtbetrag bis zum genannten Datum "
                "zu zahlen.")
    else:
        text = (f"trotz Zahlungserinnerung und Mahnung ist unsere Rechnung {_e(r['nummer'])} vom "
                f"{_datum(r['rechnungsdatum'])} (Patient: {_e(r['patient'])}) weiterhin offen. Wir fordern Sie "
                "letztmalig auf, den Gesamtbetrag bis zum unten genannten Datum zu zahlen. Nach Ablauf der Frist "
                "werden wir die Forderung ohne weitere Ankündigung gerichtlich geltend machen bzw. einem "
                "Inkassounternehmen übergeben.")
    teil = (f'<div class="seite"><div class="kopf"><div><div class="absz">{_e(lab.get("name"))} · '
            f'{_e(lab.get("strasse"))} · {_e(lab.get("plz"))} {_e(lab.get("ort"))}</div><br>'
            f'<b>{_e(pr.get("name"))}</b><br>{_e(pr.get("zahnarzt"))}<br>{_e(pr.get("strasse"))}<br>'
            f'{_e(pr.get("plz"))} {_e(pr.get("ort"))}</div><div class="labor"><b>{_e(lab.get("name"))}</b><br>'
            f'{_e(lab.get("strasse"))}<br>{_e(lab.get("plz"))} {_e(lab.get("ort"))}<br>Tel. {_e(lab.get("telefon"))}'
            f'<br>{_e(lab.get("email"))}<br><br>{_datum(m["datum"])}</div></div>'
            f'<h1>{_e(m["bezeichnung"])} zu Rechnung {_e(r["nummer"])}</h1>'
            f'<p>Sehr geehrte Damen und Herren,</p><p>{text}</p>'
            f'<table class="summen" style="width:100%">{tabelle}<tr class="end"><td>Zu zahlender Gesamtbetrag</td>'
            f'<td class=r>{_eur(m["gesamt"])}</td></tr></table>'
            f'<p><b>Zahlungsfrist: {_datum(m["frist"])}</b><br>Bitte überweisen Sie auf das unten genannte Konto, '
            f'Verwendungszweck: {_e(r["nummer"])}.</p>'
            '<p>Sollten Sie die Zahlung inzwischen veranlasst haben, betrachten Sie dieses Schreiben bitte als '
            'gegenstandslos.</p><p>Mit freundlichen Grüßen<br><br>' + _e(lab.get("inhaber")) + '<br>'
            + _e(lab.get("name")) + '</p>'
            f'<div class="fuss"><div>{_e(lab.get("name"))}<br>Inhaber/GF: {_e(lab.get("inhaber"))}</div>'
            f'<div>{"Steuernr.: " + _e(lab.get("steuernummer")) if lab.get("steuernummer") else ""}</div>'
            f'<div>{_e(lab.get("bank"))}<br>IBAN: {_e(lab.get("iban"))}<br>BIC: {_e(lab.get("bic"))}</div></div></div>')
    return (f"<!doctype html><html lang=de><head><meta charset=utf-8><title>{_e(m['bezeichnung'])} "
            f"{_e(r['nummer'])}</title><style>{STIL}</style></head><body>"
            f"<button class=knopf onclick=print()>Drucken / PDF</button>{teil}</body></html>")


def kv_dokument(r: dict) -> str:
    """Kostenvoranschlag zum Drucken/Versenden (ohne MDR-Erklärung)."""
    return dokument(r, mit_erklaerung=False)
