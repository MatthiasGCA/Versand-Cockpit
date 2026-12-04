# -*- coding: utf-8 -*-
"""
umsatz_ueberwachung.py - Umsatzrueckgang ausgewaehlter Artikel erkennen (Carrier-Dashboard)
============================================================================================
Anlass (Matthias, 2026-12-04): Auf einem der besten Amazon-Angebote hatte sich ein Konkurrent
angehaengt, die Verkaeufe brachen ein und es fiel lange nicht auf (real Petro-cc-20l: KW 46
10.829 EUR, KW 47 4.639 EUR).

Grundlage ist die Artikel-Verkaeufe-CSV des Dashboards (artikel_verkaeufe.csv, jede Rechnungs-
position mit Rechnungsdatum, ALLE Kanaele - Amazon, eBay, Onlineshop). Verglichen wird der Umsatz
(Summe Positions-Gesamtpreise) der letzten 7 vollen Tage (gestern und 6 Tage davor) mit den
7 Tagen davor. Faellt er um mindestens die Schwelle (Standard 20 %), zeigt das Dashboard oben
einen Hinweis. Der heutige Tag zaehlt nie mit (noch unvollstaendig).

Welche Artikel ueberwacht werden, steht in einer Textdatei im Netzordner (UEBERWACHUNG_DATEI),
die Matthias selbst pflegt - eine Artikelnummer je Zeile; mehrere mit "+" verbunden werden
zusammengezaehlt (ein Angebot mit mehreren Artikelnummern); "Schwelle=25" aendert die Schwelle.

Schutz gegen Fehlalarm: Ist die neueste Zeile der CSV aelter als 4 Tage (Dashboard lief nicht),
werden KEINE Rueckgaenge gemeldet, sondern "Daten veraltet" - sonst saehe jeder Artikel nach
einem Ausfall wie eingebrochen aus. Ebenso, wenn die CSV noch keine 14 Tage zurueckreicht.

Selbsttest:  py umsatz_ueberwachung.py
"""
import os
from datetime import date, datetime, timedelta

VERSION = "2026-12-04b"
# 2026-12-04b: Gruppen mit Anzeigename "TILL Brennpaste = BP-TILL + BP-TILL-2 + ..." (Matthias: alle TILL-Angebote als
#   eine Gruppe - der lange Nummernkette passt nicht in die Kopfzeile). Bezeichnung einer Gruppe = Anzahl Nummern.
# 2026-12-04a: erste Fassung (Matthias: Konkurrent auf Amazon-Angebot, Einbruch lange unbemerkt).

UEBERWACHUNG_DATEI = r"\\DESKTOP-N2H75H\Netzwerk\Paketscheine\umsatz_ueberwachung.txt"
STANDARD_SCHWELLE = 20.0        # Prozent Rueckgang gegenueber den 7 Tagen davor
TAGE = 7
MAX_DATENALTER = 4              # Tage: neueste CSV-Zeile aelter -> "Daten veraltet", keine Meldung

VORLAGE = """# Umsatz-Ueberwachung fuer das Carrier-Dashboard
# Eine Artikelnummer je Zeile (Gross-/Kleinschreibung egal). Text nach # ist Kommentar.
# Mehrere Artikelnummern mit + verbinden = werden zusammengezaehlt, z.B.  BP-GF-6 + BP-GF-12
# Optional mit Anzeigename davor:  GermanFire klein = BP-GF-6 + BP-GF-12
# Verglichen wird der Umsatz der letzten 7 Tage (bis gestern) mit den 7 Tagen davor,
# alle Kanaele (Amazon, eBay, Onlineshop). Gemeldet wird ab diesem Rueckgang in Prozent:
Schwelle=20

"""


def _norm(art):
    return (art or "").strip().lower()


def lies_konfig(pfad=UEBERWACHUNG_DATEI):
    """(gruppen, schwelle). gruppen = [(anzeige, [artikelnummern_klein])] in Dateireihenfolge.
    Fehlt die Datei oder ist sie unlesbar: ([], STANDARD_SCHWELLE) - die Ueberwachung ist dann aus."""
    gruppen, schwelle = [], STANDARD_SCHWELLE
    try:
        with open(pfad, encoding="utf-8-sig", errors="replace") as f:
            zeilen = f.read().splitlines()
    except OSError:
        return gruppen, schwelle
    gesehen = set()
    for z in zeilen:
        z = z.split("#", 1)[0].strip()
        if not z:
            continue
        if z.lower().replace(" ", "").startswith("schwelle="):
            try:
                w = float(z.split("=", 1)[1].replace("%", "").replace(",", ".").strip())
                if 0 < w < 100:
                    schwelle = w
            except ValueError:
                pass
            continue
        name = None
        if "=" in z:
            name, z = (t.strip() for t in z.split("=", 1))
        teile = [t.strip() for t in z.split("+") if t.strip()]
        arts = list(dict.fromkeys(_norm(t) for t in teile))     # doppelte Nummern nur einmal
        schluessel = tuple(sorted(arts))
        if not arts or schluessel in gesehen:
            continue
        gesehen.add(schluessel)
        gruppen.append((name or " + ".join(teile), arts))
    return gruppen, schwelle


def lege_vorlage_an(pfad=UEBERWACHUNG_DATEI, artikel=()):
    """Legt die Konfigurationsdatei an, falls sie fehlt (artikel = vorbelegte Artikelnummern).
    Rueckgabe True, wenn angelegt."""
    if os.path.exists(pfad):
        return False
    with open(pfad, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(VORLAGE + "".join("%s\n" % a for a in artikel))
    return True


def _iso(d):
    return d.isoformat()


def pruefe(zeilen, gruppen, heute=None, schwelle=STANDARD_SCHWELLE):
    """Vergleicht je Gruppe den Umsatz der letzten TAGE vollen Tage mit den TAGE Tagen davor.
    zeilen = carrier_statistik._lies_verkaeufe(...) (datum, rnr, art, bez, menge, einh, ep, gp).
    Rueckgabe {"ergebnisse": [...], "warnungen": [...], "hinweis": text oder None, "schwelle", "zeitraum"}.
    Ein Ergebnis: {"anzeige", "bez", "akt", "vor", "best_akt", "best_vor", "rueckgang" (Prozent oder None)}."""
    heute = heute or date.today()
    akt_von, akt_bis = heute - timedelta(TAGE), heute - timedelta(1)
    vor_von, vor_bis = heute - timedelta(2 * TAGE), heute - timedelta(TAGE + 1)
    erg = {"ergebnisse": [], "warnungen": [], "hinweis": None, "schwelle": schwelle,
           "zeitraum": (akt_von, akt_bis, vor_von, vor_bis)}
    if not gruppen:
        return erg
    daten = [z[0] for z in zeilen if z[0]]
    if not daten:
        erg["hinweis"] = "keine Verkaufsdaten lesbar"
        return erg
    neueste, aelteste = max(daten), min(daten)
    if neueste < _iso(heute - timedelta(MAX_DATENALTER)):
        erg["hinweis"] = "Verkaufsdaten veraltet (neueste Rechnung vom %s)" % (
            datetime.strptime(neueste, "%Y-%m-%d").strftime("%d.%m.%Y"))
        return erg
    if aelteste > _iso(vor_von):
        erg["hinweis"] = "noch keine 14 Tage Verkaufsdaten"
        return erg

    zu_gruppe = {}
    for i, (_, arts) in enumerate(gruppen):
        for a in arts:
            zu_gruppe.setdefault(a, []).append(i)
    summen = [{"akt": 0.0, "vor": 0.0, "r_akt": set(), "r_vor": set(), "bez": "", "letzt": ""}
              for _ in gruppen]
    s_akt_von, s_akt_bis, s_vor_von, s_vor_bis = map(_iso, (akt_von, akt_bis, vor_von, vor_bis))
    for datum, rnr, art, bez, menge, einh, ep, gp in zeilen:
        idx = zu_gruppe.get(_norm(art))
        if not idx:
            continue
        for i in idx:
            s = summen[i]
            if datum >= s["letzt"]:
                s["letzt"], s["bez"] = datum, bez
            if s_akt_von <= datum <= s_akt_bis:
                s["akt"] += gp or 0.0
                s["r_akt"].add(rnr)
            elif s_vor_von <= datum <= s_vor_bis:
                s["vor"] += gp or 0.0
                s["r_vor"].add(rnr)
    for (anzeige, arts), s in zip(gruppen, summen):
        rueck = (1 - s["akt"] / s["vor"]) * 100 if s["vor"] > 0 else None
        bez = s["bez"] if len(arts) == 1 else "%d Artikelnummern zusammen" % len(arts)
        e = {"anzeige": anzeige, "bez": bez, "akt": round(s["akt"], 2), "vor": round(s["vor"], 2),
             "best_akt": len(s["r_akt"]), "best_vor": len(s["r_vor"]), "rueckgang": rueck}
        erg["ergebnisse"].append(e)
        if rueck is not None and rueck >= schwelle - 1e-9:
            erg["warnungen"].append(e)
    erg["warnungen"].sort(key=lambda e: -e["rueckgang"])
    return erg


def _eur(x):
    s = "{:,.0f}".format(x).replace(",", ".")
    return s + " €"


def kurztext(erg):
    """Eine Zeile fuer die Kopfzeile des Dashboards ('' = nichts anzeigen)."""
    if erg["warnungen"]:
        return "▼ Umsatzrückgang (7 Tage ggü. Vorwoche): " + "  ·  ".join(
            "%s −%.0f %%" % (e["anzeige"], e["rueckgang"]) for e in erg["warnungen"]) + "   (Klick für Details)"
    if erg["hinweis"]:
        return "Umsatz-Überwachung: %s" % erg["hinweis"]
    if erg["ergebnisse"]:
        return "Umsatz-Überwachung: %d Artikel, kein Rückgang ≥ %.0f %%" % (len(erg["ergebnisse"]), erg["schwelle"])
    return ""


def detailtext(erg):
    """Mehrzeiliger Text fuer das Detail-Fenster."""
    av, ab, vv, vb = erg["zeitraum"]
    z = ["Umsatz %s–%s gegenüber %s–%s (alle Kanäle, laut Rechnungen)" % (
        av.strftime("%d.%m."), ab.strftime("%d.%m."), vv.strftime("%d.%m."), vb.strftime("%d.%m.")),
        "Meldung ab %.0f %% Rückgang." % erg["schwelle"], ""]
    if erg["hinweis"]:
        z += [erg["hinweis"], ""]
    for e in erg["warnungen"] + [e for e in erg["ergebnisse"] if e not in erg["warnungen"]]:
        if e["rueckgang"] is None:
            veraend = "Vorwoche ohne Umsatz"
        else:
            veraend = "%+.0f %%" % (-e["rueckgang"])
        z.append("%s%s  –  %s" % ("▼ " if e in erg["warnungen"] else "   ", e["anzeige"], e["bez"][:45]))
        z.append("      %s (%d Best.)  statt  %s (%d Best.)   %s" % (
            _eur(e["akt"]), e["best_akt"], _eur(e["vor"]), e["best_vor"], veraend))
    if erg["warnungen"]:
        z += ["", "Bitte das Angebot prüfen (z. B. Amazon: anderer Verkäufer in der Buy Box, Preis, Bestand)."]
    return "\n".join(z)


def pruefe_datei(pfad_konfig=UEBERWACHUNG_DATEI, pfad_verkaeufe=None, heute=None):
    """Bequem fuer das Dashboard: Konfiguration + Verkaeufe lesen und pruefen."""
    import carrier_statistik
    gruppen, schwelle = lies_konfig(pfad_konfig)
    if not gruppen:
        return pruefe([], [], heute, schwelle)
    zeilen = carrier_statistik._lies_verkaeufe(pfad_verkaeufe or carrier_statistik.ARTIKEL_VERKAEUFE_DATEI)
    return pruefe(zeilen, gruppen, heute, schwelle)


def selftest():
    import tempfile
    fehler = []

    def check(name, ist, soll):
        if ist != soll:
            fehler.append("%s: ist %r, soll %r" % (name, ist, soll))

    heute = date(2026, 12, 4)                          # akt 27.11.-03.12., vor 20.11.-26.11.

    def z(d, rnr, art, gp, bez="Artikel"):
        return (d, rnr, art, bez, 1.0, "Stck.", gp, gp)
    basis = [z("2026-11-01", "1", "X", 1.0)]           # Historie reicht weit genug zurueck
    zeilen = basis + [
        z("2026-11-20", "10", "Petro-cc-20l", 1000.0), z("2026-11-26", "11", "PETRO-CC-20L", 1000.0),
        z("2026-11-27", "12", "petro-cc-20l", 800.0, "Petroleum alt"),          # -60 %
        z("2026-12-04", "13", "petro-cc-20l", 5000.0, "Petroleum neu"),                        # heute zaehlt NICHT
        z("2026-11-19", "14", "petro-cc-20l", 5000.0),                          # vor dem Zeitraum
        z("2026-11-21", "20", "A", 100.0), z("2026-12-01", "21", "A", 80.0),    # genau -20 % -> Meldung
        z("2026-11-21", "30", "B", 100.0), z("2026-12-01", "31", "B", 81.0),    # -19 % -> keine
        z("2026-12-02", "40", "C", 50.0),                                       # Vorwoche 0 -> keine
        z("2026-11-22", "50", "G1", 100.0), z("2026-11-22", "50", "G2", 100.0),
        z("2026-12-02", "51", "G2", 150.0),                                     # Gruppe -25 %
        z("2026-12-03", "60", "MIX", 10.0),
    ]
    gr = [("Petro-cc-20l", ["petro-cc-20l"]), ("A", ["a"]), ("B", ["b"]), ("C", ["c"]),
          ("G1 + G2", ["g1", "g2"]), ("D", ["d"])]
    e = pruefe(zeilen, gr, heute, 20)
    w = {x["anzeige"]: round(x["rueckgang"]) for x in e["warnungen"]}
    check("Warnungen", w, {"Petro-cc-20l": 60, "A": 20, "G1 + G2": 25})
    check("Sortierung staerkster Rueckgang zuerst", [x["anzeige"] for x in e["warnungen"]],
          ["Petro-cc-20l", "G1 + G2", "A"])
    p = e["ergebnisse"][0]
    check("Petro Summen/Bestellungen", (p["akt"], p["vor"], p["best_akt"], p["best_vor"]), (800.0, 2000.0, 1, 2))
    check("aktuellste Bezeichnung", p["bez"], "Petroleum neu")
    check("Gruppe Bestellungen einmal gezaehlt", e["ergebnisse"][4]["best_vor"], 1)
    check("Gruppe Bezeichnung", e["ergebnisse"][4]["bez"], "2 Artikelnummern zusammen")
    check("ohne Umsatz -> rueckgang None", (e["ergebnisse"][3]["rueckgang"], e["ergebnisse"][5]["rueckgang"]),
          (None, None))
    check("Kurztext", kurztext(e).startswith("▼ Umsatzrückgang") and "Petro-cc-20l −60 %" in kurztext(e), True)
    check("Detailtext Zeitraum", "27.11.–03.12. gegenüber 20.11.–26.11." in detailtext(e), True)
    check("Schwelle 30 -> nur Petro", [x["anzeige"] for x in pruefe(zeilen, gr, heute, 30)["warnungen"]],
          ["Petro-cc-20l"])

    # veraltete Daten -> keine Meldung, sondern Hinweis
    alt = [z("2026-11-01", "1", "X", 1.0), z("2026-11-20", "10", "petro-cc-20l", 1000.0),
           z("2026-11-29", "11", "Y", 1.0)]
    e2 = pruefe(alt, gr, heute, 20)
    check("veraltet: keine Warnung", (e2["warnungen"], e2["hinweis"]),
          ([], "Verkaufsdaten veraltet (neueste Rechnung vom 29.11.2026)"))
    check("30.11. (4 Tage) noch aktuell", pruefe(alt[:2] + [z("2026-11-30", "11", "Y", 1.0)], gr, heute)["hinweis"],
          None)
    e3 = pruefe([z("2026-11-25", "1", "petro-cc-20l", 1.0), z("2026-12-03", "2", "Y", 1.0)], gr, heute)
    check("zu kurze Historie", (e3["warnungen"], e3["hinweis"]), ([], "noch keine 14 Tage Verkaufsdaten"))
    check("keine Gruppen -> leer", kurztext(pruefe(zeilen, [], heute)), "")
    check("keine Warnung -> ok-Text", kurztext(pruefe(zeilen, [("B", ["b"])], heute)),
          "Umsatz-Überwachung: 1 Artikel, kein Rückgang ≥ 20 %")

    # Konfigurationsdatei
    tmp = tempfile.mkdtemp()
    kp = os.path.join(tmp, "u.txt")
    check("fehlende Datei", lies_konfig(kp), ([], STANDARD_SCHWELLE))
    check("Vorlage angelegt", lege_vorlage_an(kp, ["Petro-cc-20l"]), True)
    check("Vorlage nicht ueberschrieben", lege_vorlage_an(kp, ["X"]), False)
    check("Vorlage lesbar", lies_konfig(kp), ([("Petro-cc-20l", ["petro-cc-20l"])], 20.0))
    with open(kp, "w", encoding="utf-8-sig") as f:
        f.write("# Kommentar\nSchwelle = 25 %\n\nBP-GF-24   # bester Artikel\nbp-gf-6 + BP-GF-12\n"
                "BP-GF-24\nSchwelle=abc\nTILL Brennpaste = BP-TILL + bp-till-2 + BP-TILL-2\n")
    check("Konfig mit Kommentar/Gruppe/Doppelt/BOM", lies_konfig(kp),
          ([("BP-GF-24", ["bp-gf-24"]), ("bp-gf-6 + BP-GF-12", ["bp-gf-6", "bp-gf-12"]),
            ("TILL Brennpaste", ["bp-till", "bp-till-2"])], 25.0))

    # pruefe_datei mit echten Dateiformaten
    vk = os.path.join(tmp, "v.csv")
    with open(vk, "w", encoding="utf-8") as f:
        f.write("Datum;Rechnungsnummer;Artikelnummer;Bezeichnung;Menge;Einheit;Einzelpreis;Gesamtpreis\n"
                "2026-11-01;1;X;x;1;Stck.;1,00;1,00\n"
                "2026-11-22;2;BP-GF-24;GermanFire 24;1;Stck.;100,00;100,00\n"
                "2026-12-02;3;BP-GF-24;GermanFire 24;1;Stck.;50,00;50,00\n")
    e4 = pruefe_datei(kp, vk, heute)
    check("pruefe_datei", [(x["anzeige"], round(x["rueckgang"])) for x in e4["warnungen"]], [("BP-GF-24", 50)])

    print("umsatz_ueberwachung selftest: %d Fehler" % len(fehler))
    for f_ in fehler:
        print("  FEHLER " + f_)
    return not fehler


if __name__ == "__main__":
    import sys
    sys.exit(0 if selftest() else 1)
