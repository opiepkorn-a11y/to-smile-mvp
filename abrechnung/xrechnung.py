"""XRechnung 3.0 (UBL 2.1, EN 16931) – E-Rechnung für den B2B-Versand an Zahnarztpraxen.

Seit 01.01.2025 müssen inländische Unternehmer E-Rechnungen empfangen können;
die Ausstellungspflicht greift gestaffelt (2027/2028, § 27 Abs. 38 UStG).
Die Element-Reihenfolge folgt dem UBL-2.1-Schema.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from decimal import Decimal

from .rechnung import berechne, dez

NS = {
    "": "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
CAC = "{%s}" % NS["cac"]
CBC = "{%s}" % NS["cbc"]

CUSTOMIZATION = "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
PROFILE = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"

EINHEITEN = {"stück": "H87", "stk": "H87", "g": "GRM", "gramm": "GRM", "std": "HUR",
             "stunde": "HUR", "min": "MIN", "pauschal": "C62"}


def _betrag(wert) -> str:
    return f"{dez(wert):.2f}"


def _menge(wert) -> str:
    d = dez(wert)
    return format(d.normalize(), "f") if d != d.to_integral() else str(int(d))


def _el(parent, tag: str, text=None, **attrib) -> ET.Element:
    e = ET.SubElement(parent, tag, {k: str(v) for k, v in attrib.items()})
    if text is not None:
        e.text = str(text)
    return e


def _adresse(parent, d: dict) -> None:
    a = _el(parent, CAC + "PostalAddress")
    _el(a, CBC + "StreetName", d.get("strasse", ""))
    _el(a, CBC + "CityName", d.get("ort", ""))
    _el(a, CBC + "PostalZone", d.get("plz", ""))
    land = _el(a, CAC + "Country")
    _el(land, CBC + "IdentificationCode", (d.get("land") or "DE").upper())


def _steuerkategorie(parent, tag: str, satz: str) -> None:
    k = _el(parent, CAC + tag)
    if Decimal(satz) == 0:
        _el(k, CBC + "ID", "E")
        _el(k, CBC + "Percent", "0")
        if tag == "TaxCategory":
            _el(k, CBC + "TaxExemptionReason", "Steuerbefreit – Befreiungsgrund siehe Rechnungshinweis")
    else:
        _el(k, CBC + "ID", "S")
        _el(k, CBC + "Percent", _menge(satz))
    ts = _el(k, CAC + "TaxScheme")
    _el(ts, CBC + "ID", "VAT")


def erzeuge(r: dict) -> bytes:
    if r["status"] == "entwurf":
        raise ValueError("XRechnung nur für festgeschriebene Rechnungen.")
    labor, praxis = r["labor"], r["praxis"]
    summen = berechne(r["positionen"])

    for p, kuerzel in NS.items():
        ET.register_namespace(p, kuerzel)
    root = ET.Element("{%s}Invoice" % NS[""])
    _el(root, CBC + "CustomizationID", CUSTOMIZATION)
    _el(root, CBC + "ProfileID", PROFILE)
    _el(root, CBC + "ID", r["nummer"])
    _el(root, CBC + "IssueDate", r["rechnungsdatum"])
    if r["typ"] == "380":
        _el(root, CBC + "DueDate", r["faellig"])
    _el(root, CBC + "InvoiceTypeCode", r["typ"])

    hinweise = []
    if r["abrechnungsart"] == "GKV":
        hinweise.append("Kassenleistung nach BEL II (gesetzliche Krankenversicherung).")
    else:
        hinweise.append("Privatleistung nach BEB / Laborpreisliste.")
    if r.get("patient"):
        hinweise.append(f"Patient: {r['patient']}")
    if r.get("versorgung"):
        hinweise.append(f"Versorgung: {r['versorgung']}")
    if r.get("zahnangabe"):
        hinweise.append(f"Zähne/Kiefer: {r['zahnangabe']}")
    hinweise.append(f"Herstellungsort: {r['herstellungsort']}, {r['herstellungsland']} (§ 87 Abs. 1a SGB V)")
    for m in r.get("materialien_liste", []):
        teile = [m.get("bezeichnung", ""), m.get("hersteller", ""),
                 f"Charge {m['charge']}" if m.get("charge") else "",
                 f"CE {m['ce']}" if m.get("ce") else ""]
        hinweise.append("Material: " + ", ".join(t for t in teile if t))
    if any(s["satz"] == "7" for s in summen["steuern"]):
        hinweise.append("Ermäßigter Steuersatz für zahntechnische Leistungen gem. § 12 Abs. 2 Nr. 6 UStG.")
    if r.get("bemerkung"):
        hinweise.append(r["bemerkung"])
    _el(root, CBC + "Note", "\n".join(hinweise))
    _el(root, CBC + "DocumentCurrencyCode", "EUR")
    _el(root, CBC + "BuyerReference", r.get("auftragsnummer") or praxis.get("kundennummer") or r["nummer"])

    if r.get("auftragsnummer"):
        o = _el(root, CAC + "OrderReference")
        _el(o, CBC + "ID", r["auftragsnummer"])
    if r["typ"] == "384" and r.get("storno_von_nummer"):
        br = _el(root, CAC + "BillingReference")
        ref = _el(br, CAC + "InvoiceDocumentReference")
        _el(ref, CBC + "ID", r["storno_von_nummer"])

    # Verkäufer (Labor)
    sp = _el(_el(root, CAC + "AccountingSupplierParty"), CAC + "Party")
    _el(sp, CBC + "EndpointID", labor["email"], schemeID="EM")
    pn = _el(sp, CAC + "PartyName")
    _el(pn, CBC + "Name", labor["name"])
    _adresse(sp, labor)
    if labor.get("ustid"):
        t = _el(sp, CAC + "PartyTaxScheme")
        _el(t, CBC + "CompanyID", labor["ustid"].replace(" ", ""))
        _el(_el(t, CAC + "TaxScheme"), CBC + "ID", "VAT")
    if labor.get("steuernummer"):
        t = _el(sp, CAC + "PartyTaxScheme")
        _el(t, CBC + "CompanyID", labor["steuernummer"])
        _el(_el(t, CAC + "TaxScheme"), CBC + "ID", "FC")
    le = _el(sp, CAC + "PartyLegalEntity")
    _el(le, CBC + "RegistrationName", labor["name"])
    if labor.get("handelsregister"):
        _el(le, CBC + "CompanyID", labor["handelsregister"])
    k = _el(sp, CAC + "Contact")
    _el(k, CBC + "Name", labor["inhaber"])
    _el(k, CBC + "Telephone", labor["telefon"])
    _el(k, CBC + "ElectronicMail", labor["email"])

    # Käufer (Praxis)
    cp = _el(_el(root, CAC + "AccountingCustomerParty"), CAC + "Party")
    _el(cp, CBC + "EndpointID", praxis["email"], schemeID="EM")
    if praxis.get("kundennummer"):
        _el(_el(cp, CAC + "PartyIdentification"), CBC + "ID", praxis["kundennummer"])
    _adresse(cp, praxis)
    if praxis.get("ustid"):
        t = _el(cp, CAC + "PartyTaxScheme")
        _el(t, CBC + "CompanyID", praxis["ustid"].replace(" ", ""))
        _el(_el(t, CAC + "TaxScheme"), CBC + "ID", "VAT")
    _el(_el(cp, CAC + "PartyLegalEntity"), CBC + "RegistrationName", praxis["name"])
    if praxis.get("zahnarzt"):
        _el(_el(cp, CAC + "Contact"), CBC + "Name", praxis["zahnarzt"])

    # Leistungszeitpunkt (§ 14 Abs. 4 Nr. 6 UStG)
    d = _el(root, CAC + "Delivery")
    _el(d, CBC + "ActualDeliveryDate", r["leistungsdatum"])

    # Zahlung (BR-DE-1)
    pm = _el(root, CAC + "PaymentMeans")
    _el(pm, CBC + "PaymentMeansCode", "58")
    _el(pm, CBC + "PaymentID", r["nummer"])
    acc = _el(pm, CAC + "PayeeFinancialAccount")
    _el(acc, CBC + "ID", labor["iban"].replace(" ", "").upper())
    _el(acc, CBC + "Name", labor["name"])
    if labor.get("bic"):
        _el(_el(acc, CAC + "FinancialInstitutionBranch"), CBC + "ID", labor["bic"].replace(" ", ""))
    pt = _el(root, CAC + "PaymentTerms")
    if r["typ"] == "380":
        _el(pt, CBC + "Note", f"Zahlbar ohne Abzug bis {r['faellig']}.")
    else:
        _el(pt, CBC + "Note", "Gutschrift/Storno – Betrag wird verrechnet oder erstattet.")

    # Steuern
    tt = _el(root, CAC + "TaxTotal")
    _el(tt, CBC + "TaxAmount", _betrag(summen["mwst"]), currencyID="EUR")
    for s in summen["steuern"]:
        st = _el(tt, CAC + "TaxSubtotal")
        _el(st, CBC + "TaxableAmount", _betrag(s["basis"]), currencyID="EUR")
        _el(st, CBC + "TaxAmount", _betrag(s["steuer"]), currencyID="EUR")
        _steuerkategorie(st, "TaxCategory", s["satz"])

    lm = _el(root, CAC + "LegalMonetaryTotal")
    _el(lm, CBC + "LineExtensionAmount", _betrag(summen["netto"]), currencyID="EUR")
    _el(lm, CBC + "TaxExclusiveAmount", _betrag(summen["netto"]), currencyID="EUR")
    _el(lm, CBC + "TaxInclusiveAmount", _betrag(summen["brutto"]), currencyID="EUR")
    _el(lm, CBC + "PayableAmount", _betrag(summen["brutto"]), currencyID="EUR")

    for p, betrag in zip(r["positionen"], summen["zeilen"]):
        il = _el(root, CAC + "InvoiceLine")
        _el(il, CBC + "ID", p["pos"])
        if p.get("zahn"):
            _el(il, CBC + "Note", f"Zahn/Region: {p['zahn']}")
        einheit = EINHEITEN.get(p["einheit"].strip().lower(), "C62")
        _el(il, CBC + "InvoicedQuantity", _menge(p["menge"]), unitCode=einheit)
        _el(il, CBC + "LineExtensionAmount", _betrag(betrag), currencyID="EUR")
        item = _el(il, CAC + "Item")
        _el(item, CBC + "Description", f"{p['art']} {p['nummer']}".strip())
        _el(item, CBC + "Name", p["bezeichnung"])
        if p.get("nummer"):
            _el(_el(item, CAC + "SellersItemIdentification"), CBC + "ID", p["nummer"])
        _el(_el(item, CAC + "OriginCountry"), CBC + "IdentificationCode", (r["herstellungsland"] or "DE").upper())
        _steuerkategorie(item, "ClassifiedTaxCategory", p["mwst"])
        if p["art"] in ("BEL", "BEB"):
            prop = _el(item, CAC + "AdditionalItemProperty")
            _el(prop, CBC + "Name", "Leistungsverzeichnis")
            _el(prop, CBC + "Value", "BEL II" if p["art"] == "BEL" else "BEB")
        pr = _el(il, CAC + "Price")
        _el(pr, CBC + "PriceAmount", _betrag(p["einzelpreis"]), currencyID="EUR")

    ET.indent(root)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")
