# -*- coding: utf-8 -*-
"""
carrier_regeln.py - Regeln fuer die Carrier-Zuordnung (DHL / DPD / Deutsche Post)
==================================================================================
Reine Logik ohne Abhaengigkeiten (kein PDF, keine GUI) - damit sie sich
einzeln testen laesst:   py carrier_regeln.py     (fuehrt den Selbsttest aus)

Genutzt vom Carrier-Dashboard (carrier_dashboard.py). Eingabe ist das Ergebnis
von packliste.parse_pdf() (Felder: rnr, positionen[*].kennungen/lagerorte,
sendungsgewicht, adresse_zeilen, zeilen_ok, summe_ok).

REGELN (Stand 2026-09-21, mit Matthias abgestimmt)
--------------------------------------------------
Kennung aus dem Artikelstamm (Gross-/Kleinschreibung egal):
    Pax1 = DHL             (immer, egal wie leicht)
    Wapo = DPD             (nur Deutschland)
    Pox1 = Deutsche Post Grossbrief
    Brx1 = Deutsche Post Brief
Das Sendungsgewicht (kg) kann eine Sendung nur in die NAECHSTE Versandklasse
"aufsteigen" lassen, nie absteigen:
    unter 0,05 kg  Brief  ->  unter 0,6 kg  Grossbrief  ->  unter 1,1 kg  DPD
    ->  ab 1,1 kg  DHL
Beispiel: Pox1 (Grossbrief) mit 0,7 kg (Kunde bestellt 2x) wird DPD; Brx1 mit
0,3 kg wird Grossbrief; Wapo mit 1,5 kg wird DHL.
Mehrere Kennungen auf einer Rechnung: die HOECHSTE Klasse gewinnt
(Pax1 > Wapo > Pox1 > Brx1).
DPD faehrt nur innerhalb Deutschlands - ein Auslands-Paket, das nach den Regeln
DPD waere, geht per DHL. Deutsche Post Brief/Grossbrief gibt es fuer Inland UND
Ausland (getrennte CSV-Dateien, siehe carrier_dashboard.py).
DPD-Inseln (2026-10-19): Deutsche Inseln mit DPD-Inselzuschlag (DPD_INSEL_PLZ, offizielle DPD-Liste)
werden NIE per DPD gefahren: eine Sendung, die sonst DPD waere, geht per DHL - bis 1 kg (und Warenwert unter
50 EUR, keine Pax1) als DHL-Kleinpaket, darueber als DHL-Paket. Post Brief/Grossbrief bleiben unberuehrt.
Grenzwert selbst (z.B. genau 1,1 kg) gehoert zur HOEHEREN Klasse ("unter" gilt
strikt). Alle Grenzen stehen unten als Konstanten.

DHL-Maximalgewicht G_DHL_MAX (31,5 kg): darueber blockiert ein Fehler den
Export. "<N>-je-Paket"-markierte Artikel (packliste.JE_PAKET_RE, 2026-09-23)
werden davon automatisch ausgenommen: je_paket_aufteilung() teilt eine
Rechnung mit GENAU EINEM so markierten Artikel automatisch in mehrere
DHL-Pakete auf (gleichmaessig verteilt, inkl. Fach-Artikel-Faktor fuer z.B.
einen schweren "2-Fach-Artikel"-Doppelpack mit "1-je-Paket").

DHL-Kleinpaket (Regel von Matthias, Zielland immer EU - nicht CH/LI/NO/GB,
dort fehlen der Warenpost International die noetigen Zolldaten): eine
DHL-Sendung ins AUSLAND wird als Kleinpaket statt Paket exportiert, wenn KEINE
Pax1 dabei ist (Pax1 = Paket-Pflicht) und zusaetzlich EINE der beiden Regeln
zutrifft:
  1) Wapo (2026-09-29, real Rechnung 1706545): Gewicht unter 1,1 kg (wie die
     Inlands-Grenze zu DPD, siehe G_DPD) - OHNE Warenwert-Pruefung und OHNE
     Untergrenze, weil eine Wapo-Sendung im Inland bei diesem Gewicht ohnehin
     immer DPD waere.
  2) Pox1 (2026-09-25): Gewicht von 0,6 bis 1,0 kg (Grenzen inklusive) UND
     Warenwert ueber 40 EUR (Summe der Positionspreise OHNE Versandkosten,
     wie auf der Rechnung gedruckt).
Siehe ist_auslands_kleinpaket() und die Konstanten KLEINPAKET_*.
"""

import html
import re

VERSION = "2026-12-10a"
# 2026-12-10a: (1) POSTFILIALE/DHL-Filiale OHNE Postnummer ist kein Fehler mehr, wenn die Rechnung eine E-Mail-Adresse
#   hat: die geht dann im DHL-Export ins Feld "Empfaenger E-Mail-Adresse" (bei der Filiale Pflicht, Matthias) -
#   Ergebnis-Schluessel "empf_email", Grund nennt es. Ohne E-Mail bleibt der Fehler. Packstation ohne Postnummer
#   bleibt Fehler (dort hilft keine E-Mail). (2) Der Pruefhinweis "Packstation/... bitte manuell prüfen" entfaellt bei
#   einer reinen PACKSTATION (Matthias: klappt problemlos, DHL-Meldungen werden ohnehin kontrolliert) - bei
#   Postfach/Postfiliale/DHL-Filiale/-Paketshop bleibt er.
# 2026-12-07a: "(Post)Schliessfach N" / "Briefkasten N" hinter der Hausnummer ist ein Zusatz wie "Wohnung N"
#   ("Birnbaumteich 1 Postschliessfach 8", Ferienpark, real 1718008): vorher Hausnr "8", Strasse "Birnbaumteich 1
#   Postschliessfach" + Hinweis "Strasse enthaelt eine Ziffer". Jetzt Strasse "Birnbaumteich", Nr "1", Zusatz
#   "Postschliessfach 8". Ein Postschliessfach ist KEIN Postfach der Deutschen Post (Carrier bleibt unberuehrt).
# 2026-12-02c: Grossbrief (Pox1 bzw. Gewicht 50-600 g) darf direkt an eine PACKSTATION adressiert werden (Matthias:
#   Gross-/Maxibriefe und Warensendungen gehen an Packstationen) -> bleibt Post Grossbrief statt DHL (vorher DHL,
#   real 1707360). Normaler Brief an Packstation und Grossbrief an Postfiliale/DHL-Filiale/-Paketshop -> weiter DHL.
# 2026-12-02b: Post/Pack-Hinweis nur noch bei DPD und Post BRIEF - nicht beim Grossbrief (Matthias: ein Grossbrief
#   kann an eine Packstation zugestellt werden).
# 2026-12-02a: Sicherheitsnetz gegen unerkannte Packstation/Postfiliale (Matthias): bleibt eine Sendung DPD oder
#   Post Brief/Grossbrief, steht aber "Post" oder "Pack" in der Strasse UND irgendwo im Adressfeld eine mind.
#   6-stellige Nummer (= vermutlich Postnummer), gibt es einen HINWEIS zur Pruefung. Archiv (1715 Adressen):
#   alle 4 Treffer waren bereits als Packstation erkannt (DHL) -> kein neuer Hinweis im Altbestand.
# 2026-12-01a: Tippfehler in der Lieferadresse: "Postfilliale 510" (real 1715357, Amazon) wurde nicht als Postfiliale
#   erkannt -> blieb DPD. Alle Muster vertragen jetzt "Postfilliale"/"Postfilale" und "Packstaion"/"Packstaton";
#   die Strasse wird fuer DHL korrekt "Postfiliale"/"Packstation" geschrieben.
# 2026-11-25a: (1) Mehrere Wohnungsangaben hinter der Hausnummer ("Gersthofer Strasse 12 Stiege 1 Tuer 4", real 1715803
#   AT) -> Hausnr 12, Zusatz "Stiege 1 Tuer 4" (vorher Strasse "... 12 Stiege", Nr "1"). (2) Hausnummer-Zeile mit
#   Schraegstrich/Bindestrich ("Steinheimer Strasse" / "19/3", real 1715822) gilt als reine Hausnummer -> mit der
#   Strassenzeile davor verbunden (vorher Strasse "1", Nr "9/3").
# 2026-11-18f: Postnummer auch VOR dem Namen ("1466861 Karin Muster", real 1713526).
# 2026-11-18e: Postnummer auch mit Kurzform "Postn.1166101950" / "Post no." / "Postnum." erkannt (real 1712395
#   "Packstation 145 ,Postn.1166101950" -> war faelschlich "ohne Postnummer").
# 2026-11-18d: ABGESCHNITTENE POSTNUMMER erkennen. Amicron kuerzt Adresszeilen auf 40 Zeichen: real 1713166
#   "Felix-wankel-strasse 18, Post-nr.: 1065123104" (44 Zeichen) -> "... Post-nr.: 106512" -> DHL "Fehler Postnummer".
#   Endet eine Zeile (bzw. "Post-nr.:"-Zeile + Folgezeile) mit der Postnummer genau an der 40-Zeichen-Grenze -> FEHLER.
# 2026-11-18c: Packstation/Postfiliale MIT Postnummer: Strasse genau "Packstation"/"Postfiliale" (ohne "Dhl" davor) und
#   KEINE weiteren Zusatzzeilen (die Stations-Strasse "Felix-wankel-strasse 18, Post-nr.:" stand bei der Ruecksendung
#   1713166 in Name 3 und "Dhl Packstation" als Strasse -> DHL: "Fehler Postnummer"). Weggelassenes steht im Hinweis.
# 2026-11-18b: Postnummer ("Post-nr.: 106512") bei einer normalen Strassenadresse OHNE Packstation-/Filialnummer
#   (real Ruecksendung 1713166 "Felix-wankel-strasse 18, Post-nr.: / 106512 / 69126 Heidelberg"): DHL hielt das fuer
#   eine Hausadresse -> jetzt FEHLER (Stationsnummer beim Kunden erfragen) und nie DPD.
# 2026-11-18a: POSTNUMMER bei Packstation/Postfiliale/DHL-Filiale (Ruecksendungen, z.B. Rg 1713997 "Feldmann Anna /
#   Packstation201 / 40589 Duesseldorf" ohne Postnummer): DHL stellt dort nur mit Postnummer im Feld "Name 2 /
#   Postnummer" zu. Die Postnummer (6-10 Ziffern) wird jetzt auch gefunden, wenn sie in der Namenszeile, hinter der
#   Packstationsnummer, als "Postnummer: ..." oder nicht als erste Zusatzzeile steht, und immer als ERSTE Zusatzzeile
#   (= Name 2) exportiert. Fehlt sie ganz -> FEHLER (blockiert den Export), statt nur Pruefhinweis.
#   Steht "Packstation 464" / "Postfiliale 479" in einer ZUSATZ- oder Namenszeile und als Strasse die Strassenadresse
#   der Station (real 1707054 "803583883 , Packstation 464" / "Muellerstrasse 123"), wird umgestellt: Strasse =
#   Packstation, Nr = 464, Name 2 = Postnummer - sonst hielt DHL das fuer eine Hausadresse (Ruecksendung).
# 2026-11-16b: Paketaufteilung, wenn N kein Vielfaches des Fach-Faktors ist (real Rg 1714519: 3 x BP-TILL-48 "48 Packungen
#   (2 Kartons)" mit "72-je-Paket" = 3 Kartons je Paket): verteilt wird jetzt in Teilen von ggT(N, Fach) = 24 (1 Karton)
#   -> 2 Pakete mit je 3 Kartons statt 3 Pakete mit je 2. Ist N ein Vielfaches des Fach-Faktors (der Normalfall),
#   bleibt alles wie bisher (ganze Einheiten werden nie aufgebrochen).
# 2026-11-16a: Packstation/Postfiliale/DHL-Filiale im INLAND bis 1 kg ohne Pax1 (bisher nur Hinweis "Achtung bei DHL auf
#   Kleinpaket abändern", Umstellen von Hand) wird jetzt direkt als DHL Kleinpaket (V62KP) exportiert - wie bei der
#   Inselregel nur bei lesbarem Warenwert unter 50 EUR; darueber bleibt der Hinweis (versichertes Paket?). Der Pruefhinweis
#   "Packstation/... bitte manuell prüfen" bleibt (Status gelb, quittieren).
# 2026-10-20a: Ort in eigener Zeile nach "DE 92237" (neues Lieferadress-Format, Rg 1709625/1709769) wird als Ort erkannt.
# 2026-10-19a: Deutsche Inseln sind fuer DPD zuschlagspflichtig (hoher Inselzuschlag): Sendungen, die sonst
#   DPD waeren, gehen per DHL, bis 1 kg als Kleinpaket (siehe DPD_INSEL_PLZ / ist_dpd_insel()).

# --- Gewichtsgrenzen in kg (Klasse gilt bei Gewicht STRIKT UNTER der Grenze) -----
G_BRIEF = 0.05
G_GROSSBRIEF = 0.6
G_DPD = 1.1
# DHL-Paket-Maximalgewicht (Matthias bestaetigt) - darueber kann DHL die
# Sendung nicht annehmen, blockiert also den Export (siehe bestimme_carrier()).
G_DHL_MAX = 31.5
# DHL-Kleinpaket Ausland (Regel von Matthias 2026-09-25)
KLEINPAKET_MIN_KG = 0.6
KLEINPAKET_MAX_KG = 1.0
KLEINPAKET_HINWEIS = "Achtung bei DHL auf Kleinpaket abändern"   # Packstation bis 1 kg ohne Pax1
KLEINPAKET_MIN_WARENWERT = 40.0               # EUR, strikt darueber
# Versicherungsgrenze (Matthias 2026-09-28): AB diesem Warenwert (Summe der
# Artikelpreise ohne Versandkosten) geht jede Sendung auf DHL - nur dort sind
# solche Werte versichert -, egal welche Versandart sonst gewaehlt wuerde.
DHL_MIN_WARENWERT = 50.0
KLEINPAKET_KENNUNGEN = {"wapo", "pox1"}
# Zuschlagspflichtige deutsche Inseln bei DPD (offizielles DPD-Infoblatt "Zuschlagspflichtige Inseln und
# Regionen", Stand 09/2024, Abschnitt Deutschland): DPD berechnet dort einen hohen Inselzuschlag.
# Rügen/Usedom/Fehmarn (Bruecke/Damm) stehen NICHT in der Liste. Halbjaehrlich von DPD aktualisiert -
# bei Aenderungen hier nachziehen. (von, bis) inklusive.
DPD_INSEL_PLZ = [
    (18565, 18565),                                  # Hiddensee
    (25846, 25847), (25849, 25849), (25859, 25859), (25863, 25863), (25869, 25869),
    (25929, 25933), (25938, 25942), (25946, 25949), (25952, 25955), (25961, 25970),
    (25980, 25980), (25985, 25986), (25988, 25990), (25992, 25994), (25996, 25999),  # Nordfriesische Inseln
    (26465, 26465), (26474, 26474), (26486, 26486), (26548, 26548), (26571, 26571),
    (26579, 26579), (26757, 26757),                  # Ostfriesische Inseln
    (27498, 27498), (27499, 27499),                  # Helgoland, Neuwerk
    (83256, 83256),                                  # Chiemsee
]


def ist_dpd_insel(plz):
    """True, wenn die (deutsche, 5-stellige) PLZ auf der DPD-Liste zuschlagspflichtiger Inseln steht."""
    try:
        n = int(str(plz).strip())
    except (TypeError, ValueError):
        return False
    return any(a <= n <= b for a, b in DPD_INSEL_PLZ)
# Nur EU-Laender (Matthias 2026-09-25): ausserhalb der EU (CH, LI, NO, GB ...)
# braeuchte Warenpost International Zolldaten, die die CSV nicht enthaelt.
EU_LAENDER = {"AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU",
              "IE", "IT", "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"}

BRIEF = "Post Brief"
GROSSBRIEF = "Post Großbrief"
DPD = "DPD"
DHL = "DHL"
KLASSEN = [BRIEF, GROSSBRIEF, DPD, DHL]             # aufsteigend
RANG = {k: i for i, k in enumerate(KLASSEN)}
KENNUNG_KLASSE = {"brx1": BRIEF, "pox1": GROSSBRIEF, "wapo": DPD, "pax1": DHL}
AMICRON_FELD_MAX = 40                                # Amicron kuerzt Adresszeilen auf 40 Zeichen
MAX_ZEILENLAENGE = 50                                # DHL: max. 50 Zeichen je Namens-/Adressfeld

# ISO2 -> (ISO3, Ländernamen in Grossschreibung ohne Umlaute)
LAENDER = {
    "DE": ("DEU", ["DEUTSCHLAND", "GERMANY", "ALLEMAGNE"]),
    "AT": ("AUT", ["OESTERREICH", "AUSTRIA", "AUTRICHE"]),
    "CH": ("CHE", ["SCHWEIZ", "SWITZERLAND", "SUISSE"]),
    "LI": ("LIE", ["LIECHTENSTEIN"]),
    "NL": ("NLD", ["NIEDERLANDE", "NETHERLANDS", "HOLLAND", "NEDERLAND"]),
    "BE": ("BEL", ["BELGIEN", "BELGIUM", "BELGIQUE", "BELGIE"]),
    "LU": ("LUX", ["LUXEMBURG", "LUXEMBOURG"]),
    "FR": ("FRA", ["FRANKREICH", "FRANCE"]),
    "IT": ("ITA", ["ITALIEN", "ITALY", "ITALIA"]),
    "ES": ("ESP", ["SPANIEN", "SPAIN", "ESPANA"]),
    "PT": ("PRT", ["PORTUGAL"]),
    "PL": ("POL", ["POLEN", "POLAND", "POLSKA"]),
    "CZ": ("CZE", ["TSCHECHIEN", "CZECHIA", "CZECH REPUBLIC"]),
    "SK": ("SVK", ["SLOWAKEI", "SLOVAKIA"]),
    "HU": ("HUN", ["UNGARN", "HUNGARY"]),
    "SI": ("SVN", ["SLOWENIEN", "SLOVENIA"]),
    "HR": ("HRV", ["KROATIEN", "CROATIA"]),
    "DK": ("DNK", ["DAENEMARK", "DENMARK"]),
    "SE": ("SWE", ["SCHWEDEN", "SWEDEN"]),
    "NO": ("NOR", ["NORWEGEN", "NORWAY"]),
    "FI": ("FIN", ["FINNLAND", "FINLAND"]),
    "IE": ("IRL", ["IRLAND", "IRELAND"]),
    "GB": ("GBR", ["GROSSBRITANNIEN", "UNITED KINGDOM", "VEREINIGTES KOENIGREICH",
                   "ENGLAND"]),
    "GR": ("GRC", ["GRIECHENLAND", "GREECE"]),
    "RO": ("ROU", ["RUMAENIEN", "ROMANIA"]),
    "BG": ("BGR", ["BULGARIEN", "BULGARIA"]),
    "LT": ("LTU", ["LITAUEN", "LITHUANIA"]),
    "LV": ("LVA", ["LETTLAND", "LATVIA"]),
    "EE": ("EST", ["ESTLAND", "ESTONIA"]),
}
_LAND_NAME = {}
for _iso2, (_iso3, _namen) in LAENDER.items():
    for _n in _namen:
        _LAND_NAME[_n] = _iso2
# Ein-Buchstaben-Kuerzel im Postleitzahl-Praefix ("A-8020", "D-12345")
_PRAEFIX_SONDER = {"A": "AT", "D": "DE"}


def iso3(land_iso2):
    """DHL/DPD-Laendercode (ISO 3166 alpha-3), z.B. 'DE' -> 'DEU'; '' wenn unbekannt."""
    return LAENDER.get(land_iso2, ("", []))[0]


# ==========================================================================
# Text-Bereinigung
# ==========================================================================

def bereinige(s):
    """Text fuer einen CSV-Export saeubern: HTML-Entities aufloesen (real im
    Amicron-Export gesehen: '&#34;' im Firmennamen - das enthaltene Semikolon
    zerriss die Zeile und verschob alle Folgespalten), Semikolons und
    Steuerzeichen entfernen, Leerraum zusammenfassen. Beginnt das Ergebnis mit
    einem Formel-Ausloeser (=, +, -, @), wird ein Apostroph vorangestellt -
    schuetzt vor CSV-/Formel-Injection, falls jemand die Export-Datei zur
    Kontrolle in Excel oeffnet (Namen/Adressen stammen letztlich aus
    Kundeneingaben im Onlineshop)."""
    s = html.unescape(s or "")
    s = s.replace(";", ",")
    s = re.sub(r"[\x00-\x1f\x7f]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if s and s[0] in "=+-@":
        s = "'" + s
    return s


def _norm_land(txt):
    t = (txt or "").upper()
    for a, b in (("Ä", "AE"), ("Ö", "OE"), ("Ü", "UE"), ("ß", "SS"), ("ẞ", "SS")):
        t = t.replace(a, b)
    return re.sub(r"[^A-Z ]", "", t).strip()


# ==========================================================================
# Adresse
# ==========================================================================

# Zeile, die mit (optionalem Laenderpraefix +) PLZ beginnt: "DE-94081 Fuerstenzell",
# "AT-8330 Feldbach", "42651 Solingen", "A-8020 Graz"
_PLZ_ZEILE = re.compile(
    r"^\s*(?:(?P<pre>[A-Za-z]{1,3})\s?-?\s?)?(?P<plz>\d{4,5})(?!\d)\s*(?P<ort>.*?)\s*$")
# Strasse + PLZ + Ort in EINER Zeile ("Laerchenweg 7 15518 Rauen")
_PLZ_IN_ZEILE = re.compile(r"^(?P<vor>.*\S)\s+(?P<plz>\d{5})\s+(?P<ort>\S.*)$")
# Strasse mit Hausnummer am Ende: "Hauptstr. 12", "Weg 15 B", "Ring 36/6",
# "Allee 12-14". Trenner ist normalerweise ein Leerzeichen, real beobachtet
# aber auch ein Doppelpunkt statt Leerzeichen ("Peheimer Str :11", Rechnung
# 1705571) oder GAR KEIN Trenner - die Hausnummer direkt angeklebt
# ("Rohrwangstr.3", Rechnung 1705548; "Heidelstein str.21", Rechnung 1705551) -
# [\s:]* (0 bis n Zeichen) deckt alle drei Faelle ab. ".*?" ist bewusst
# NICHT-gierig, damit bei mehreren Ziffern in der Zeile trotzdem nur die am
# Ende als Hausnummer erkannt wird. Eine Hausnummer-SPANNE ("131-143") darf
# auch OHNE Bindestrich nur mit Leerzeichen stehen ("Hauenhorster Straße 131
# 143", Rechnung 1706911, gemeint "131 bis 143") - das Leerzeichen zaehlt
# deshalb als weiterer gueltiger Trenner zwischen den Zifferngruppen, nicht
# nur "-"/"/". Der Buchstaben-Zusatz einer einzelnen Hausnummer darf auch per
# "/" statt direkt/per Leerzeichen angehaengt sein ("Kaiserpfalzstr 26/a",
# Rechnung 1707158) - NUR "/" (nicht "-", das bleibt dem Spannen-Trenner
# vorbehalten, siehe "Allee 12-14" oben) und NUR wenn direkt ein Buchstabe
# folgt (sonst waere "/" bereits der SPANNEN-Trenner zur naechsten Zahl,
# siehe "36/6" oder "9-15 /3/12"). Auch ein PUNKT vor dem Buchstaben kommt vor
# ("unterm bodenberg 2.a", Rechnung 1707529) - wird unten zu "2a" normalisiert.
# Zieladressen, an die DPD NICHT zustellt (Matthias 2026-10-27, real 1710104 "Postfiliale 511"):
# Packstation (auch "Pack Station"/"Paketstation"), Postfach, Postnummer, Postfiliale/Post-Filiale,
# DHL-Filiale/-Paketshop/-Service Point (alle Schreibweisen). Treffer -> DPD wird zu DHL.
_RE_NICHT_DPD = re.compile(
    r"pack[\s-]?stat?i?on|paketstation|postfach|postnummer|\bpost[\s-]?fil+i?ale\b"
    r"|\bdhl[\s-]?(?:fil+i?ale|paket[\s-]?shop|service[\s-]?point)", re.I)
# Abholstellen, bei denen DPD NUR mit DPD-Paketshop geht, DHL-/Hermes-Shops aber nicht: bleibt DPD,
# bekommt aber einen HINWEIS zur Pruefung (Matthias: "ein DPD Paketshop waere kein Problem, DHL
# schon oder Hermes").
# Zustellung NUR mit DHL-Postnummer (Postfach nicht - dort genuegt die Postfach-Nummer)
# Reine Packstation (ohne Postfach/Filiale/Paketshop im selben Text): kein Pruefhinweis mehr (2026-12-10a).
_RE_PACKSTATION = re.compile(r"pack[\s-]?stat?i?on|paketstation", re.I)
_RE_ANDERE_ABHOLSTELLE = re.compile(
    r"postfach|\bpost[\s-]?fil+i?ale\b|\bdhl[\s-]?(?:fil+i?ale|paket[\s-]?shop|service[\s-]?point)", re.I)
PRUEF_HINWEIS_ABHOLSTELLE = "Packstation/Postfach/Postfiliale/DHL-Filiale - bitte manuell prüfen"
OHNE_POSTNUMMER_FEHLER = "Packstation/Postfiliale ohne Postnummer"


def _ist_reine_packstation(text):
    return bool(_RE_PACKSTATION.search(text or "")) and not _RE_ANDERE_ABHOLSTELLE.search(text or "")


_RE_POSTNR_PFLICHT = re.compile(r"pack[\s-]?stat?i?on|paketstation|\bpost[\s-]?fil+i?ale\b|\bdhl[\s-]?fil+i?ale", re.I)
_RE_POSTNR_TEXT = re.compile(r"(?:post[\s-]?(?:nummer|num\.?|nr\.?|no\.?|n\.?(?=\s*[:.#]?\s*\d))|\bpnr\.?)\s*[:.#]?\s*(\d{6,10})\b", re.I)
_RE_STATION_MIT_PNR = re.compile(
    r"^\s*(pack[\s-]?stat?i?on|paketstation|post[\s-]?fil+i?ale|dhl[\s-]?fil+i?ale)\s*(\d{1,4})\s*[,/;:\s]\s*(\d{6,10})\s*$", re.I)


_RE_STATION_NR = re.compile(r"(pack[\s-]?stat?i?on|paketstation|post[\s-]?fil+i?ale|dhl[\s-]?fil+i?ale)\s*(?:nr\.?\s*)?(\d{1,4})(?!\d)",
                            re.I)


def _station_aus_zusatz(out):
    """Steht "Packstation 464" in einer Zusatz- oder Namenszeile, die Strasse aber ist eine normale Adresse (die der
    Station), wird die Station zur Strasse: Strasse = Packstation/Postfiliale, Nr = Stationsnummer. Rueckgabe True."""
    if _RE_STATION_NR.match(out["strasse"] + " " + out["hausnr"]):
        return False
    for quelle in ("zusatz", "name"):
        zeilen = out["zusatz"] if quelle == "zusatz" else [out["name"]]
        for i, z in enumerate(zeilen):
            m = _RE_STATION_NR.search(z)
            if not m:
                continue
            wort = "Packstation" if re.match(r"pack|paket", m.group(1), re.I) else "Postfiliale"
            alt = ("%s %s" % (out["strasse"], out["hausnr"])).strip()
            rest = (z[:m.start()] + " " + z[m.end():]).strip(" ,;/-")
            rest = re.sub(r"\b(?:dhl)\b", "", rest, flags=re.I).strip(" ,;/-")
            if quelle == "zusatz":
                if rest:
                    out["zusatz"][i] = rest
                else:
                    out["zusatz"].pop(i)
            else:
                out["name"] = rest or out["name"]
            out["strasse"], out["hausnr"] = wort, m.group(2)
            if alt:
                out["hinweise"].append("%s-Adresse: Straße \"%s\" durch \"%s %s\" ersetzt (DHL braucht Station + "
                                       "Postnummer)" % (wort, alt, wort, m.group(2)))
            return True
    return False


def _postnummer_einordnen(out, strasse_roh):
    """Packstation/Postfiliale: Postnummer suchen und als ERSTE Zusatzzeile (DHL "Name 2 / Postnummer") einsetzen.
    Rueckgabe die gefundene Postnummer oder ''."""
    pnr = ""
    _station_aus_zusatz(out)
    # 1) eigene Zusatzzeile, nur die Nummer (ggf. mit "Postnummer:" davor, Satzzeichen egal)
    for z in list(out["zusatz"]):
        m = re.fullmatch(r"[\s,;/-]*(?:(?:post[\s-]?(?:nummer|num\.?|nr\.?|no\.?|n\.?(?=\s*[:.#]?\s*\d))|pnr\.?)\s*[:.#]?\s*)?(\d{6,10})[\s,;/-]*", z, re.I)
        if m:
            pnr = m.group(1)
            out["zusatz"].remove(z)
            break
    # 2) "Postnummer 12345678" innerhalb einer Zusatzzeile oder im Namen
    if not pnr:
        for i, z in enumerate(list(out["zusatz"])):
            m = _RE_POSTNR_TEXT.search(z)
            if m:
                pnr = m.group(1)
                rest = (z[:m.start()] + z[m.end():]).strip(" ,;/-")
                if rest:
                    out["zusatz"][i] = rest
                else:
                    out["zusatz"].pop(i)
                break
    if not pnr:
        m = (_RE_POSTNR_TEXT.search(out["name"]) or re.search(r"\s(\d{6,10})\s*$", out["name"])
             or re.match(r"^\s*(\d{6,10})[\s,;/-]+", out["name"]))
        if m:
            pnr = m.group(1)
            out["name"] = (out["name"][:m.start()] + out["name"][m.end():]).strip(" ,;/-")
    # 3) hinter der Stationsnummer in der Strassenzeile ("Packstation 201 12345678")
    if not pnr:
        m = _RE_STATION_MIT_PNR.match(strasse_roh or "")
        if m:
            pnr = m.group(3)
            out["strasse"] = re.sub(r"\s+", " ", m.group(1)).strip().title().replace("Dhl", "DHL")
            out["hausnr"] = m.group(2)
    if pnr:
        # DHL-Packstation-Adresse ist genau: Name / Postnummer (Name 2) / Packstation NNN / PLZ Ort. Alles andere
        # (Stations-Strasse, "Post-nr.:", Firma ...) verwirrt die Zuordnung -> weglassen und im Hinweis nennen.
        weg = [z for z in out["zusatz"] if z != pnr]
        out["zusatz"] = [pnr]
        if re.search(r"pack|paket", out["strasse"], re.I):
            out["strasse"] = "Packstation"
        elif re.search(r"fil+i?ale", out["strasse"], re.I):
            out["strasse"] = "Postfiliale"
        weg = [w for w in weg if re.sub(r"(?:post[\s-]?(?:nummer|num\.?|nr\.?|no\.?|n\.?(?=\s*[:.#]?\s*\d))|pnr\.?)\s*[:.#]?", "", w, flags=re.I).strip(" ,;:/-")]
        if weg:
            out["hinweise"].append("%s-Adresse: Zusatzangaben weggelassen (DHL braucht nur Postnummer + Station): %s"
                                   % (out["strasse"] or "Packstation", " | ".join(weg)))
    return pnr


_RE_ABHOLSTELLE = re.compile(
    r"pakets?[\s-]?hop|parcel[\s-]?shop|\bhermes\b|abhol[\s-]?(?:station|stelle|punkt)"
    r"|post[\s-]?agentur|pick[\s-]?up[\s-]?(?:point|station|shop)", re.I)
_NR_EINHEIT = r"\d+(?:\s*[/.]?\s*[A-Za-z])?"
# Auch "+"/"&" verbindet zwei Hausnummern ("Poststrasse 6 + 8", real 1707722 - sonst wurde
# "Poststrasse 6 +" zur Strasse und nur "8" zur Hausnummer); die Nummer bleibt wie
# geschrieben ("6 + 8").
_STRASSE_HNR = re.compile(
    r"^(?P<str>.*?\S)[\s:]*(?P<nr>" + _NR_EINHEIT + r"(?:\s*[-/+& ]\s*" + _NR_EINHEIT
    + r")*)[\s,.;]*$")
# Wohnungs-/Tuer-Angabe HINTER der Hausnummer ("Schuetzenstrasse 46g /Top 80", real 1708078 AT;
# "Feldmark 2 Haus 40", real 1707459): "Top/Tuer/Stiege/Haus/Whg ..." + Nummer gehoert in den
# Zusatz, NICHT in die Hausnummer (sonst wurde "80" zur Hausnummer und "Schuetzenstrasse 46g
# /Top" zur Strasse).
_HNR_MIT_WOHNUNG = re.compile(
    r"^(?P<str>.*?\S)\s+(?P<nr>" + _NR_EINHEIT + r"(?:\s*[-/]\s*" + _NR_EINHEIT + r")*)\s*[,/]?\s*"
    r"(?P<rest>(?:top|tür|tuer|stiege|stg|stock|whg|wohnung|haus|apt|app|(?:post)?schlie(?:ß|ss)fach|briefkasten)\b\.?\s*[\w/.-]+"
    r"(?:[\s,/]+(?:top|tür|tuer|stiege|stg|stock|whg|wohnung|haus|apt|app|(?:post)?schlie(?:ß|ss)fach|briefkasten)\b\.?\s*[\w/.-]+)*)\s*$",
    re.I)
# Hausnummer MITTEN in der Zeile, dahinter reiner Text ohne (weitere) Ziffern
# ("In Der Loh 1 Campingplatz", Rechnung 1706290; "Rotterdamer Str. 49 / Im
# Navi falsche St", Rechnung 1706718 - Kunde haengt eine eigene Notiz an):
# Strasse + Hausnummer, der Rest ist Zusatz. Der Rest darf mit IRGENDEINEM
# Zeichen beginnen (nicht nur einem Buchstaben) - bei 1706718 folgt der
# Hausnummer ein "/" ("/ Im Navi"). Nur Fallback, wenn _STRASSE_HNR
# (Hausnummer am Zeilenende) nicht passt.
# Nach einem PUNKT darf das Leerzeichen vor der Hausnummer fehlen ("Junckerstr.26
# EKZ REIZ", Rechnung 1707369 - sonst blieb die Zeile "ohne Hausnummer" und die
# danach stehende Notizzeile wurde faelschlich zur Strasse).
_HNR_MIT_TEXT = re.compile(
    r"^(?P<str>[^\d]*?[A-Za-zÄÖÜäöüß.])(?:\s+|(?<=\.))(?P<nr>\d+[A-Za-z]?)\s+(?P<rest>\S.*)$")
# Eine Zeile, die NUR aus der Hausnummer besteht (Strasse und Hausnummer auf
# zwei eigenen Zeilen, real beobachtet an Rechnung 1705611/1705631: "Wiesenweg"
# / "4", "lindenstrasse" / "8").
_NUR_HAUSNUMMER = re.compile(r"^\d+\s*[A-Za-z]?(?:\s*[-/]\s*\d+\s*[A-Za-z]?)*$")   # auch "19/3", "12-14"
# Ortsteil HINTER der Hausnummer ("Dorf 17 OT Quitzerow", Rechnung 1705888) -
# wuerde sonst die Hausnummer-Erkennung verhindern. Landet im eigenen Feld
# "ortsteil" -> DHL/DPD-CSV Name 3 (NICHT im Ort - damit hat DHL oft Probleme,
# Matthias 2026-09-24).
_ORTSTEIL = re.compile(r"^(?P<str>.*\d\s*[A-Za-z]?)[\s,]+(?P<ot>(?:OT|Ortsteil)\b\.?\s*\S.*)$",
                       re.I)


_OT_IM_ORT = re.compile(r"^(?P<ort>.*?\S)[\s,/-]+(?P<ot>(?:OT|Ortsteil)\b\.?\s*\S.*)$", re.I)
_OT_ZEILE = re.compile(r"^(?:OT|Ortsteil)\b\.?\s*\S", re.I)


def _trenne_ortsteil(zeile):
    """('Dorf 17', 'OT Quitzerow') bzw. (zeile, '') ohne Ortsteil-Anhang."""
    m = _ORTSTEIL.match(zeile or "")
    if m and _STRASSE_HNR.match(m.group("str")):
        return m.group("str").strip(), m.group("ot").strip()
    return zeile, ""


def _finde_strasse(kandidaten):
    """Ermittelt aus den Adresszeilen zwischen Name und PLZ-Zeile, welche die
    Strasse(+Hausnummer) ist - der Rest wird Zusatz. NICHT einfach "die Zeile
    direkt vor der PLZ" (der frueheren Annahme), weil Amicron dort manchmal
    eine ZUSAeTZLICHE Zeile einschiebt: doppelte Strasse ohne Hausnummer,
    Firmenname, Landkreis-Name (real beobachtet an Rechnung 1705605/1705563/
    1705565 - dort stand die zusaetzliche Zeile jeweils NACH der echten
    Strassenzeile, direkt vor der PLZ) - oder Strasse und Hausnummer auf ZWEI
    eigene Zeilen aufteilt (Rechnung 1705611/1705631: "Wiesenweg" / "4").
    Rueckgabe: (strasse_roh, zusatz_liste)."""
    if not kandidaten:
        return "", []
    # 1) Rueckwaerts (naeher an der PLZ zuerst, das ist die ueblichere Position
    #    der echten Strassenzeile) nach der ersten Zeile suchen, die schon fuer
    #    sich allein wie "Strasse + Hausnummer" aussieht.
    #    Eine reine Hausnummer-Zeile zaehlt dabei NICHT (Fix 2026-09-24c, real
    #    an 1705798 "Eickendorf"/"19": "19" passte selbst als Strasse "1" +
    #    Hausnr "9" - die echte Strasse fiel in den Zusatz, Status trotzdem ok).
    for k in range(len(kandidaten) - 1, -1, -1):
        if _NUR_HAUSNUMMER.match(kandidaten[k]):
            continue
        ohne_ot = _trenne_ortsteil(kandidaten[k])[0]
        if _STRASSE_HNR.match(ohne_ot) or _HNR_MIT_TEXT.match(ohne_ot):
            return kandidaten[k], kandidaten[:k] + kandidaten[k + 1:]
    # 2) Keine Zeile passt einzeln - evtl. Strasse und Hausnummer auf zwei
    #    eigenen Zeilen: ist die letzte Zeile NUR die Hausnummer, mit der Zeile
    #    davor zur Strassenzeile verbinden.
    if len(kandidaten) >= 2 and _NUR_HAUSNUMMER.match(kandidaten[-1]):
        return "%s %s" % (kandidaten[-2], kandidaten[-1]), kandidaten[:-2]
    # 3) Nichts erkannt (z.B. Hausnummer mit einem noch nicht abgedeckten
    #    Trenner) - wie bisher die letzte Zeile nehmen, der Hausnummer-Hinweis
    #    in analysiere_adresse() greift dann weiterhin.
    return kandidaten[-1], kandidaten[:-1]


def analysiere_adresse(zeilen):
    """Zerlegt die Adresszeilen einer Rechnung fuer den CSV-Export.

    Erwartet: Zeile 1 = Name, dann optional Firma/c-o/Zusatzzeilen, dann Strasse,
    dann 'PLZ Ort' (mit optionalem Laenderpraefix), optional eine Laenderzeile.
    Rueckgabe dict: name, zusatz (Liste), strasse, hausnr, plz, ort, land (ISO2 oder
    ''), fehler (Liste, blockiert den Export), hinweise (Liste, nur Warnung)."""
    zl = [bereinige(z) for z in (zeilen or [])]
    # Zeilen ganz ohne Buchstaben/Ziffern ("-", ".", "'-") sind Fuellzeichen der
    # Kundeneingabe (real 1706360: Zusatzzeile "-") und gehoeren nicht ins Label.
    zl = [z for z in zl if z and re.search(r"\w", z)]
    out = {"name": "", "zusatz": [], "strasse": "", "hausnr": "", "plz": "",
           "ort": "", "ortsteil": "", "land": "", "fehler": [], "hinweise": [],
           "packstation": False, "abholstelle": []}
    if not zl:
        out["fehler"].append("Keine Adresse auf der Rechnung erkannt")
        return out
    out["name"] = zl[0]

    # --- PLZ-Zeile suchen (von hinten; nie die Namenszeile) ------------------
    idx, m, kombiniert = None, None, False
    for i in range(len(zl) - 1, 0, -1):
        mm = _PLZ_ZEILE.match(zl[i])
        if mm:
            idx, m = i, mm
            break
    if m is None:
        for i in range(len(zl) - 1, 0, -1):
            mm = _PLZ_IN_ZEILE.match(zl[i])
            if mm:
                idx, m, kombiniert = i, mm, True
                break
    if m is None:
        out["fehler"].append("Keine Postleitzahl gefunden")
        out["zusatz"] = zl[1:]
        return out

    out["plz"] = m.group("plz")
    out["ort"] = m.group("ort").strip()
    # Amicron schreibt bei manchen Auslandsadressen die PLZ ein ZWEITES Mal in den
    # Ort und haengt den Laendernamen an ("AT 3380 3380 Ornding - Austria", real
    # 1707439): fuehrende Wiederholung der PLZ und " - <Land>" am Ende entfernen
    # (nur wenn der Rest wirklich ein bekannter Laendername ist - Orte mit
    # Bindestrich wie "Castrop-Rauxel" bleiben unberuehrt).
    ort_land = ""
    if out["plz"]:
        out["ort"] = re.sub(r"^" + re.escape(out["plz"]) + r"\s+(?=\S)", "", out["ort"])
    ml = re.match(r"^(?P<ort>.*?\S)\s+[-–,/]\s+(?P<land>[A-Za-zÄÖÜäöüß .]+)$", out["ort"])
    if ml and _LAND_NAME.get(_norm_land(ml.group("land"))):
        ort_land = _LAND_NAME[_norm_land(ml.group("land"))]
        out["ort"] = ml.group("ort").strip()
    # Langer Ortsname im Rechnungsfeld UMBROCHEN: die Folgezeile(n) gehoeren zum
    # Ort (real 1706203 "Brandenburg An Der" / "Havel", 1706261 "Bad" /
    # "Frankenhausen/Kyffhaeuser OT" / "Esperste"). Nur kurze Zeilen ohne Ziffern,
    # die kein Laendername sind, hoechstens 2 - alles andere bleibt "Unerwartete
    # Zeile". Ein angehaengtes "OT xyz" wird unten wie sonst als Ortsteil abgetrennt.
    # Neues Amicron-Format der abweichenden Lieferadresse (real 1709625/1709769): "DE 92237"
    # und der ORT steht in der naechsten Zeile ("SULZBACH-ROSENBERG") - dann ist diese Zeile
    # der Ort (nur kurzer Text ohne Ziffern, kein Laendername).
    ort_zeile = 0
    if not out["ort"] and idx + 1 < len(zl):
        z0 = zl[idx + 1]
        if (len(z0) <= 40 and not _LAND_NAME.get(_norm_land(z0))
                and re.match(r"^[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß .\-/()']*$", z0)):
            out["ort"] = z0
            ort_zeile = 1
    fortsetzung = []
    if out["ort"]:
        for z in zl[idx + 1 + ort_zeile:idx + 3 + ort_zeile]:
            if (len(z) > 30 or re.search(r"\d", z) or _LAND_NAME.get(_norm_land(z))
                    or not re.match(r"^[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß .\-/()]*$", z)):
                break
            fortsetzung.append(z)
        if fortsetzung:
            out["ort"] = " ".join([out["ort"]] + fortsetzung)
    if kombiniert:
        strasse_roh = m.group("vor")
        zusatz = zl[1:idx]
        out["hinweise"].append("PLZ/Ort stehen in der Strassenzeile - bitte prüfen")
    else:
        strasse_roh, zusatz = _finde_strasse(zl[1:idx])
    # Kunde hat "PLZ Ort" ZUSAETZLICH hinter die Strasse getippt ("Breitenfelderstr
    # 4, 3380 Ornding", real 1707439): steht dort dieselbe PLZ + derselbe Ort wie
    # in der PLZ-Zeile, ist das nur ein Echo und wird entfernt (bei abweichendem
    # Ort bleibt die Zeile unveraendert -> "Keine Hausnummer"-Hinweis wie bisher).
    me = re.match(r"^(?P<s>.*?\S)\s*[,;]\s*(?:[A-Za-z]{1,2}[- ]?)?" + re.escape(out["plz"])
                  + r"\s+(?P<o>\S.*)$", strasse_roh) if out["plz"] and not kombiniert else None
    if me and re.sub(r"\W", "", me.group("o")).lower() == re.sub(r"\W", "", out["ort"]).lower():
        strasse_roh = me.group("s")
    # Ortsteil IMMER ins eigene Feld (-> DHL/DPD Name 3), nie im Ort lassen:
    # hinter der Hausnummer, hinter dem Ort ("Kletzin OT Quitzerow") oder als
    # eigene Zusatzzeile ("OT Quitzerow").
    strasse_roh, ortsteil = _trenne_ortsteil(strasse_roh)
    teile = [ortsteil] if ortsteil else []
    mo = _OT_IM_ORT.match(out["ort"])
    if mo:
        out["ort"] = mo.group("ort").strip()
        teile.append(mo.group("ot").strip())
    teile += [z for z in zusatz if _OT_ZEILE.match(z)]
    zusatz = [z for z in zusatz if not _OT_ZEILE.match(z)]
    out["ortsteil"] = ", ".join(dict.fromkeys(teile))
    # Doppelte Zeilen verwerfen - Amicron wiederholt manchmal die Strasse
    # (1705811 "Seegeritzer Weg 202" 2x) oder den Namen (1705916 Firma 2x);
    # die landeten sonst seit Name 2/3-Export doppelt auf dem Label.
    def _n(t):
        return re.sub(r"[^0-9a-zäöüß]", "", (t or "").lower())
    schon = {_n(out["name"]), _n(strasse_roh), _n(strasse_roh + ortsteil)}
    rein = []
    for z in zusatz:
        if _n(z) not in schon:
            rein.append(z)
            schon.add(_n(z))
    zusatz = rein
    out["zusatz"] = zusatz

    # --- Land -----------------------------------------------------------------
    land = ""
    pre = (m.group("pre") or "") if not kombiniert else ""
    if pre:
        p = pre.upper()
        land = _PRAEFIX_SONDER.get(p, p if p in LAENDER else "")
        if not land:
            out["fehler"].append("Länderkürzel '%s' vor der PLZ unbekannt" % pre)
    if not land and ort_land:
        land = ort_land                     # "... Ornding - Austria" ohne Praefix
    rest = zl[idx + 1 + ort_zeile + len(fortsetzung):]
    if not land and rest:
        cand = _LAND_NAME.get(_norm_land(rest[-1]))
        if cand:
            land = cand
            rest = rest[:-1]
    if rest:
        out["hinweise"].append("Unerwartete Zeile(n) nach der PLZ: %s" % " | ".join(rest))
    if not land:
        # Ohne Laenderkuerzel/-zeile: 5-stellige PLZ -> Deutschland, 4-stellige
        # PLZ -> Oesterreich (beide Defaults, nur als Hinweis - real beobachtet:
        # etliche AT-Rechnungen tragen KEIN "AT-"/keine Laenderzeile, obwohl
        # andere das tun, z.B. Rechnung 1705088 "4595 Waldneukirchen" ohne
        # jeden Hinweis auf Oesterreich). CH/LI haben ebenfalls 4-stellige PLZ,
        # sind hier aber die deutliche Ausnahme - daher AT als Default, mit
        # Hinweis statt stillschweigend, damit es auffaellt.
        if len(out["plz"]) == 5:
            land = "DE"
        elif len(out["plz"]) == 4:
            land = "AT"
            out["hinweise"].append(
                "Kein Länderkürzel/-zeile - 4-stellige PLZ als Österreich angenommen, bitte prüfen")
        else:
            out["fehler"].append("Land unklar (%d-stellige PLZ ohne Länderkürzel/-zeile)"
                                 % len(out["plz"]))
    out["land"] = land
    if land == "DE" and len(out["plz"]) != 5:
        out["fehler"].append("Deutsche PLZ muss 5-stellig sein: %s" % out["plz"])
    if land == "AT" and len(out["plz"]) != 4:
        out["fehler"].append("Österreichische PLZ muss 4-stellig sein: %s" % out["plz"])
    if land and land not in LAENDER:
        out["fehler"].append("Land '%s' nicht in der Länderliste" % land)
    if not out["ort"]:
        out["fehler"].append("Ort fehlt")

    # --- Strasse / Hausnummer -------------------------------------------------
    if not strasse_roh:
        out["fehler"].append("Keine Straße gefunden")
    else:
        # "Strasse Nr, Notiz" - hinter einem Komma steht eine Notiz des Kunden
        # ("Ziegeleiberg 2, Tor an der B86,", real 1707377: die "86" der Notiz
        # wurde sonst als Hausnummer gelesen und die Strasse zerrissen). Nur wenn
        # der Teil VOR dem Komma schon fuer sich "Strasse + Hausnummer" ist und die
        # Notiz Text enthaelt; eine Zusatzzeile, die nur den Strassennamen wiederholt,
        # faellt dabei weg.
        mk = re.match(r"^(?P<s>[^,]*?\S)\s*,\s*(?P<rest>[A-Za-zÄÖÜäöüß].*)$", strasse_roh)
        if (mk and _STRASSE_HNR.match(mk.group("s"))
                and re.search(r"[A-Za-zÄÖÜäöüß]{2}", mk.group("rest"))):
            strasse_roh = mk.group("s")
            notiz = mk.group("rest").strip(" ,;")
            name_ohne_nr = _n(_STRASSE_HNR.match(strasse_roh).group("str"))
            out["zusatz"] = [z for z in out["zusatz"] if _n(z) != name_ohne_nr] + [notiz]
        mw = _HNR_MIT_WOHNUNG.match(strasse_roh)
        ms = None if mw else _STRASSE_HNR.match(strasse_roh)
        mt = None if (mw or ms) else _HNR_MIT_TEXT.match(strasse_roh)
        if mw:
            out["strasse"] = mw.group("str").strip()
            out["hausnr"] = re.sub(r"\s+", " ", mw.group("nr")).strip()
            out["zusatz"] = list(out["zusatz"]) + [mw.group("rest").strip()]
        elif mt:
            out["strasse"] = mt.group("str").strip()
            out["hausnr"] = mt.group("nr")
            out["zusatz"] = list(out["zusatz"]) + [mt.group("rest").strip()]
        elif ms:
            out["strasse"] = ms.group("str").strip()
            out["hausnr"] = re.sub(r"\s+", " ", ms.group("nr")).strip()
            out["hausnr"] = re.sub(r"^(\d+)\.([A-Za-z])$", r"\1\2", out["hausnr"])   # "2.a" -> "2a"
            # Fuellwort "Nr."/"No." vor der Hausnummer gehoert nicht zur Strasse ("An der B5
            # nr. 2", real 1707665 - sonst steht "An der B5 nr." auf dem Label).
            ohne_nr = re.sub(r"[\s,]+(?:nr|no|nummer)\.?$", "", out["strasse"], flags=re.I)
            if ohne_nr:
                out["strasse"] = ohne_nr
            # Komma/Semikolon/Doppelpunkt zwischen Strasse und Hausnummer ("Suederstrasse, 27",
            # real 1706159/1706419/1707611) bleibt sonst am Strassennamen haengen.
            ohne_satz = out["strasse"].rstrip(" ,;:")
            if ohne_satz:
                out["strasse"] = ohne_satz
        else:
            out["strasse"] = strasse_roh
            out["hinweise"].append("Keine Hausnummer erkannt (%s)" % strasse_roh)
        # Bundes-/Landesstrassen-Bezeichnungen (B5, A7, L123, K12) zaehlen nicht als "Ziffer im
        # Strassennamen" ("An der B5", "Zur A7").
        strasse_ohne_bez = re.sub(r"\b[ABLK]\s?\d{1,3}\b", "", out["strasse"], flags=re.I)
        if out["hausnr"] and re.search(r"\d", strasse_ohne_bez):
            # Ziffer im STRASSENNAMEN neben erkannter Hausnummer ("Feldmark 2 Haus" / 40,
            # real 1707459 - gemeint wohl Nr. "2 Haus 40"): selten (2 von 1715 echten
            # Adressen), aber hier liegt die Hausnummer-Erkennung leicht falsch.
            out["hinweise"].append("Straße enthält eine Ziffer (%s) - Hausnummer bitte "
                                   "prüfen" % out["strasse"])
        # Postfiliale (DHL "Postfiliale Direkt", real 1710104 "Postfiliale 511") wird wie eine Packstation
        # behandelt: DPD liefert dort nicht (am 2026-10-21 ging fuer 1710104 faelschlich ein DPD-Label raus).
        # Gesucht wird in Strasse UND Zusatzzeilen (Kunden schreiben "DHL Filiale"/"Paketshop 123"
        # oft in die Zusatzzeile); der NAME wird bewusst nicht durchsucht (Nachname "Hermes").
        such_text = " ".join([strasse_roh] + list(out["zusatz"]))
        reine_packstation = _ist_reine_packstation(such_text + " " + out["name"])   # kein Hinweis (12-10a)
        if _RE_NICHT_DPD.search(such_text):
            out["packstation"] = True
            if not reine_packstation:
                out["hinweise"].append(PRUEF_HINWEIS_ABHOLSTELLE)
        if _RE_POSTNR_PFLICHT.search(such_text + " " + out["name"]) and not out["packstation"]:
            out["packstation"] = True                 # Station nur in der Namenszeile genannt
            if not reine_packstation:
                out["hinweise"].append(PRUEF_HINWEIS_ABHOLSTELLE)
        mit_name = such_text + " " + out["name"]
        postnr_wort = _RE_POSTNR_TEXT.search(mit_name) or re.search(r"post[\s-]?(?:nummer|num|nr|no)\b|post[\s-]?n\.", such_text, re.I)
        if postnr_wort and not _RE_POSTNR_PFLICHT.search(mit_name) and not re.search(r"postfach", such_text, re.I):
            out["packstation"] = True
            out["fehler"].append("Postnummer angegeben, aber keine Packstation-/Filialnummer (z.B. \"Packstation 123\") - "
                                 "DHL hält das für eine Hausadresse (Rücksendung). Beim Kunden Packstation/Filiale "
                                 "erfragen und über \"Adresse bearbeiten\" eintragen")
        if _RE_POSTNR_PFLICHT.search(such_text + " " + out["name"]) and not _postnummer_einordnen(out, strasse_roh):
            out["fehler"].append(OHNE_POSTNUMMER_FEHLER + " - DHL stellt so nicht zu (Rücksendung). "
                                 "Postnummer beim Kunden erfragen und über \"Adresse bearbeiten\" als Zusatzzeile "
                                 "eintragen")
        out["abholstelle"] = sorted({m.group(0).lower() for m in _RE_ABHOLSTELLE.finditer(such_text)})

    # ">2 Zusatzzeilen"-Hinweis ERST HIER (nicht vor der Strasse/Hausnr-Erkennung
    # oben) pruefen - _HNR_MIT_TEXT haengt bei einer Hausnummer MITTEN in der
    # Zeile (z.B. "Rotterdamer Str. 49 / Im Navi", Rechnung 1706718) den Rest
    # NACHTRAEGLICH an out["zusatz"] an; ein Test VOR dieser Ergaenzung wuerde
    # eine zu lange Zusatzliste sonst uebersehen.
    if len(out["zusatz"]) + bool(out["ortsteil"]) > 2:
        # DHL/DPD haben nur Name 2 + Name 3 - ab der 3. Zeile wird in Name 3
        # zusammengefasst (carrier_export._name2_name3), bitte pruefen.
        out["hinweise"].append("Mehr als 2 Zusatzzeilen - bei DHL/DPD in Name 3 "
                               "zusammengefasst: %s" % " | ".join(out["zusatz"][1:]))

    # --- Abgeschnittene Postnummer (Amicron-Adressfeld max. 40 Zeichen) ------------------
    for i, z in enumerate(zl):
        teile = None
        nur_wort = re.search(r"(?:post[\s-]?(?:nummer|num\.?|nr\.?|no\.?|n\.?(?=\s*[:.#]?\s*\d))|pnr\.?)\s*[:.#]?\s*$", z, re.I)
        if nur_wort and i + 1 < len(zl) and re.fullmatch(r"\d{6,10}", zl[i + 1].strip()):
            teile = z.rstrip() + " " + zl[i + 1].strip()
        elif re.search(r"(?:post[\s-]?(?:nummer|num\.?|nr\.?|no\.?|n\.?(?=\s*[:.#]?\s*\d))|pnr\.?)\s*[:.#]?\s*\d{5,10}\s*$", z, re.I):
            teile = z.rstrip()
        if teile and len(teile) >= AMICRON_FELD_MAX:
            out["fehler"].append("Postnummer vermutlich abgeschnitten (Amicron-Adresszeile max. %d Zeichen: \"%s\") - "
                                 "vollständige Postnummer aus der Bestellung (eBay/Shop) über \"Adresse bearbeiten\" "
                                 "eintragen" % (AMICRON_FELD_MAX, teile))
            break

    # --- Feld-Pruefungen ------------------------------------------------------
    felder = [out["name"], out["strasse"], out["ort"]] + list(out["zusatz"])
    if any(len(f) > MAX_ZEILENLAENGE for f in felder):
        out["hinweise"].append("Ein Adressfeld ist länger als %d Zeichen" % MAX_ZEILENLAENGE)
    for f in felder:
        try:
            f.encode("cp1252")
        except UnicodeEncodeError:
            out["hinweise"].append("Sonderzeichen in der Adresse nicht darstellbar (%s)" % f)
            break
    return out


def adresse_zeilen_aus_feldern(name, zusatz, strasse, hausnr, ortsteil, plz, ort, land):
    """Baut aus den Eingabefeldern des Dashboard-Dialogs 'Adresse bearbeiten'
    wieder Rechnungs-Adresszeilen, die analysiere_adresse() genauso auswertet
    wie die Originalzeilen - so laufen manuelle Korrekturen durch dieselbe
    Validierung (PLZ/Land/Hausnummer/Feldlaenge) statt an ihr vorbei.
    zusatz: Liste beliebiger Zusatzzeilen (leere werden ignoriert)."""
    zeilen = [name] + [z for z in (zusatz or []) if (z or "").strip()]
    if (ortsteil or "").strip():
        ot = ortsteil.strip()
        zeilen.append(ot if re.match(r"(?:OT|Ortsteil)\b", ot, re.I) else "OT " + ot)
    zeilen.append(" ".join(t for t in ((strasse or "").strip(), (hausnr or "").strip()) if t))
    land = (land or "").strip().upper()
    plz_ort = " ".join(t for t in ((plz or "").strip(), (ort or "").strip()) if t)
    zeilen.append((land + "-" if land else "") + plz_ort)
    return [z for z in zeilen if z.strip()]


# ==========================================================================
# Carrier-Regeln
# ==========================================================================

def klasse_nach_gewicht(gewicht):
    g = round(gewicht, 5)
    if g < G_BRIEF:
        return BRIEF
    if g < G_GROSSBRIEF:
        return GROSSBRIEF
    if g < G_DPD:
        return DPD
    return DHL


def bestimme_carrier(kennungen, gewicht, land, packstation=False, dhl_zustellung=False, plz=None,
                     abholstelle=None, nur_packstation=False):
    """(carrier|None, grund, fehler, hinweise). carrier ist einer aus KLASSEN.
    plz (optional): Zielort-PLZ - eine DPD-Sendung auf eine zuschlagspflichtige Insel geht per DHL."""
    kenn = sorted({k.lower() for k in (kennungen or []) if k and k.lower() in KENNUNG_KLASSE})
    fehler, hinweise = [], []
    if not kenn:
        fehler.append("Keine Kennung (Pax1/Pox1/Brx1/Wapo) gefunden")
    if gewicht is None:
        fehler.append("Kein Sendungsgewicht auf der Rechnung")
    elif gewicht <= 0:
        fehler.append("Sendungsgewicht ist 0")
    if fehler:
        return None, "", fehler, hinweise
    # Mehrere Kennungen auf einer Rechnung sind der Normalfall (fast jede
    # Bestellung mischt Artikel mit unterschiedlicher Kennung) und die
    # Hoechste-Klasse-gewinnt-Regel loest das zuverlaessig auf - dafuer KEIN
    # Hinweis mehr (frueher hier, stufte den Status unnoetig auf "warn" hoch
    # und musste ohne echten Mehrwert regelmaessig weggeklickt werden). Die
    # gefundenen Kennungen bleiben trotzdem sichtbar, siehe "grund" unten.
    start = max((KENNUNG_KLASSE[k] for k in kenn), key=RANG.get)
    nach_gew = klasse_nach_gewicht(gewicht)
    klasse = start if RANG[start] >= RANG[nach_gew] else nach_gew
    gtxt = ("%.3f" % gewicht).replace(".", ",")
    grund = "Kennung %s → %s" % ("+".join(kenn), start)
    if klasse != start:
        grund += ", Gewicht %s kg → %s" % (gtxt, klasse)
    if klasse == DPD and packstation:
        # DPD liefert nicht an Packstationen/Postfaecher - Matthias bestaetigt
        # (Rechnung 1705540, Wapo -> waere DPD, Packstation -> auf DHL um).
        klasse = DHL
        grund += ", Packstation/Postfach/Postfiliale - DPD nicht möglich → DHL"
    if dhl_zustellung and (klasse == BRIEF or (klasse == GROSSBRIEF and not nur_packstation)):
        # Ein normaler Brief kann NICHT an eine Packstation/Postfiliale (Postnummer) zugestellt
        # werden - nur DHL-Paket/Kleinpaket. Ein Grossbrief dagegen darf direkt an eine
        # PACKSTATION adressiert werden (Matthias 2026-12-02: Gross-/Maxibrief und Warensendung) -
        # nur_packstation=True -> bleibt Grossbrief; Postfiliale/DHL-Filiale/-Paketshop weiter DHL.
        # Ein reines Postfach bleibt davon unberuehrt (Post liefert Briefe ins Postfach).
        klasse = DHL
        grund += ", Packstation/Postfiliale - Brief nicht möglich → DHL"
    if klasse == DPD and land == "DE" and plz and ist_dpd_insel(plz):
        klasse = DHL
        grund += ", DPD-Inselzuschlag (PLZ %s) → DHL" % plz
    if klasse == DPD and land != "DE":
        klasse = DHL
        grund += ", DPD nur Deutschland → DHL"
    if klasse == DPD and abholstelle:
        # Bleibt DPD, aber Abholstelle in der Adresse (Paketshop/Hermes/Postagentur/...): nur ein
        # DPD-Paketshop waere zustellbar, DHL-/Hermes-Shops nicht -> Rueckfrage/Pruefung (Matthias).
        hinweise.append("Abholstelle in der Adresse (%s) - bei DPD nur ein DPD-Paketshop möglich "
                        "(DHL-Filiale/Hermes/Postfiliale nicht) - bitte prüfen" % ", ".join(abholstelle))
    if klasse == DHL and packstation and gewicht <= KLEINPAKET_MAX_KG and "pax1" not in kenn:
        # Gilt unabhaengig davon, WARUM es DHL wurde (DPD->DHL-Umschreibung oben
        # oder Gewicht) - bei DHL-Packstationszustellung muss das Produkt im
        # DHL-System manuell auf "Kleinpaket" umgestellt werden. Nur, wenn es
        # ueberhaupt ein Kleinpaket sein kann: hoechstens 1 kg UND keine Pax1
        # (Pax1 = Paket-Pflicht, Matthias 2026-09-28, Rechnung 1706130 Pax1 4,5 kg).
        hinweise.append(KLEINPAKET_HINWEIS)
    if klasse == DHL and gewicht > G_DHL_MAX:
        # DHL nimmt schwerere Pakete nicht an (Matthias bestaetigt) - blockiert
        # den Export, carrier/grund bleiben aber informativ auf DHL stehen
        # (zeigt, wohin es OHNE das Gewichtsproblem gegangen waere); manuelle
        # Nachbearbeitung noetig (z.B. Spedition oder Aufteilen der Sendung).
        fehler.append("Sendungsgewicht %s kg überschreitet das DHL-Maximalgewicht von %s kg"
                      % (gtxt, ("%.1f" % G_DHL_MAX).replace(".", ",")))
    return klasse, grund, fehler, hinweise


def kennungen_der_rechnung(r):
    """Alle Kennungen einer geparsten Rechnung: Kennungszeilen der Positionen
    plus jede Kennung, die in einem Lagerort-Wert steht ('wapo', 'Regal 8, E0,
    Wapo' - Wapo steht bei euch teils nur dort; ausserdem schluckt der Parser
    eine Kennungszeile direkt unter einem leeren 'Lagerort:' als dessen Wert)."""
    kenn = set()
    for p in r.get("positionen") or []:
        for k in p.get("kennungen") or []:
            kenn.add(k.lower())
        for lo in p.get("lagerorte") or []:
            for m in re.finditer(r"\b(pax1|pox1|brx1|wapo)\b", lo or "", re.IGNORECASE):
                kenn.add(m.group(1).lower())
    return kenn


def _ist_versandposition(p):
    """Lokale Kopie von packliste.ist_versand() - carrier_regeln.py bleibt
    bewusst frei von PDF-Abhaengigkeiten (siehe Modulkopf), deshalb hier
    dupliziert statt importiert. Bei Aenderungen an packliste.ist_versand()
    HIER NACHZIEHEN."""
    art, bez = p.get("art"), p.get("bez")
    if "versandkosten" in (bez or "").lower():
        return True
    if not art and not (bez or "").strip():
        return True
    return False


def warenwert(r):
    """Summe der Positionspreise (G-Preis, wie auf der Rechnung gedruckt) OHNE
    Versandkosten-Zeilen; None, wenn bei einer echten Position der Preis nicht
    gelesen werden konnte (dann laesst sich der Warenwert nicht sicher sagen)."""
    summe = 0.0
    for p in r.get("positionen") or []:
        if _ist_versandposition(p):
            continue
        if p.get("gp") is None:
            return None
        summe += p["gp"]
    return round(summe, 2)


def ist_auslands_kleinpaket(r, kenn, gewicht, land):
    """True, wenn eine DHL-Auslandssendung als Kleinpaket exportiert werden
    soll (Regel siehe Modulkopf). Erwartet, dass der Carrier schon DHL ist.

    Zwei unabhaengige Faelle:
    1) Wapo (Matthias 2026-09-29, real Rechnung 1706545): Wapo waere im
       Inland IMMER DPD, solange das Gewicht unter der DPD-Obergrenze
       G_DPD=1,1 kg bleibt (siehe bestimme_carrier/klasse_nach_gewicht) - DPD
       faehrt aber nicht ins Ausland. Die Auslands-Entsprechung ist dann
       IMMER ein Kleinpaket, OHNE Warenwert-Pruefung und OHNE Untergrenze
       (anders als Fall 2) - es geht nur um denselben Gewichtsschwellwert wie
       im Inland.
    2) Pox1 (2026-09-25, Warenwert-Regel): 0,6-1,0 kg UND Warenwert > 40 EUR.
       Gilt weiterhin unveraendert fuer Pox1 (auch wenn zusaetzlich Wapo
       vorliegt, greift dann aber ohnehin schon Fall 1)."""
    if land not in EU_LAENDER or land == "DE" or gewicht is None:
        return False
    if "pax1" in kenn:
        return False
    if "wapo" in kenn and round(gewicht, 5) < G_DPD:
        return True
    if not (KLEINPAKET_KENNUNGEN & set(kenn)):
        return False
    g = round(gewicht, 5)
    if not (KLEINPAKET_MIN_KG <= g <= KLEINPAKET_MAX_KG):
        return False
    wert = warenwert(r)
    return wert is not None and wert > KLEINPAKET_MIN_WARENWERT


def je_paket_aufteilung(r, gewicht):
    """(pakete|None, grund_zusatz|None) - automatische Paketaufteilung fuer
    eine Rechnung mit GENAU EINER echten Position, die mit "<N>-je-Paket"
    markiert ist (siehe packliste.JE_PAKET_RE, mit Matthias abgestimmt
    2026-09-23). N bezieht sich auf die EFFEKTIVE Stueckzahl (Menge *
    Fach-Artikel-Faktor). Zwei Faelle, je nachdem ob N kleiner oder
    groesser/gleich dem Fach-Artikel-Faktor ist:

    1) N < Fach-Faktor (z.B. "1-je-Paket" bei "2-Fach-Artikel"): der
       Fach-Artikel-Satz selbst wird aufgebrochen und STUECKWEISE verteilt -
       z.B. ein schwerer Doppelpack wird IMMER auf 2 Einzelpakete aufgeteilt.
    2) N >= Fach-Faktor, als Vielfaches gedacht (z.B. "72-je-Paket" bei
       "24-Fach-Artikel" = 3 ganze Kartons je Paket): ganze Kartons werden
       NIE aufgebrochen, nur gebuendelt. Verteilt wird deshalb in ganzen
       Mengen-Einheiten (Kartons), nicht in effektiven Einzelstuecken -
       sonst koennte bei einer ungeraden Kartonzahl ein rechnerischer
       "2,5-Kartons"-Split herauskommen, der physisch nicht packbar ist
       (z.B. 5 Kartons bei "3-je-Paket" -> 3+2 Kartons, NICHT 2,5+2,5).

    In beiden Faellen wird moeglichst GLEICHMAESSIG verteilt (z.B. 4 Kartons
    bei "3-je-Paket" -> 2+2, nicht 3+1). Das Gewicht je Paket wird aus dem
    Rechnungs-Sendungsgewicht abgeleitet - setzt voraus, dass die Rechnung
    AUSSCHLIESSLICH diesen einen Artikel enthaelt (Versandkosten-Zeilen
    zaehlen nicht mit), sonst laesst sich das Gewicht nicht zuverlaessig
    zuordnen.

    (None, None), wenn keine automatische Aufteilung anwendbar/noetig ist -
    u.a. wenn ein Einzelpaket dabei selbst ueber dem DHL-Maximalgewicht laege
    (echter Speditionsfall, keine automatische Loesung moeglich). Dann greift
    weiterhin die normale Gewichtspruefung in bestimme_carrier() plus ggf.
    "Paket aufteilen" von Hand im Dashboard."""
    positionen = [p for p in (r.get("positionen") or []) if not _ist_versandposition(p)]
    if not positionen:
        return None, None
    # Derselbe Artikel auf MEHREREN Positionen (real: Rechnung 1705779, 2x
    # "cc1407/56" je Menge 1) ist keine Mischbestellung - Mengen addieren,
    # sofern Artikelnr, Fach-Faktor und je-Paket-Markierung identisch sind.
    p = positionen[0]
    schluessel = lambda q: ((q.get("art") or "").strip().lower(), q.get("fach") or 1,
                            q.get("je_paket"))
    if not schluessel(p)[0] or any(schluessel(q) != schluessel(p) for q in positionen):
        return None, None
    try:
        menge = sum(q.get("menge") or 0 for q in positionen)
    except TypeError:
        return None, None
    je_paket = p.get("je_paket")
    if not je_paket or je_paket < 1 or not menge or menge <= 0:
        return None, None
    if gewicht is None or gewicht <= 0:
        return None, None
    if abs(menge - round(menge)) > 1e-6:
        return None, None            # keine ganzzahlige Menge - Sonderfall
    menge_i = int(round(menge))
    fach = p.get("fach") or 1
    effektiv = menge_i * fach

    if je_paket < fach:
        # Fall 1: der Fach-Artikel-Satz wird selbst aufgebrochen -
        # auf effektiver Einzelstueck-Ebene verteilen.
        n_pakete = (effektiv + je_paket - 1) // je_paket
        if n_pakete <= 1:
            return None, None        # passt ohnehin in ein Paket
        basis, rest = divmod(effektiv, n_pakete)
        stueckzahlen = [basis + 1] * rest + [basis] * (n_pakete - rest)
    else:
        # Fall 2: "<N>-je-Paket" = N/Fach ganze Mengen-Einheiten (Kartons)
        # je Paket - in ganzen Kartons verteilen, nie aufbrechen. Ist N KEIN
        # Vielfaches des Fach-Faktors (z.B. "72-je-Paket" bei "48-Fach-Artikel"
        # = Schuber aus 2 Kartons a 24), ist die kleinste packbare Einheit
        # ggT(N, Fach) = 24 (ein Karton) - in diesen Teilen verteilen.
        import math
        teil = math.gcd(je_paket, fach)
        einheiten = effektiv // teil
        einheiten_je_paket = je_paket // teil
        if einheiten_je_paket < 1:
            return None, None
        n_pakete = (einheiten + einheiten_je_paket - 1) // einheiten_je_paket
        if n_pakete <= 1:
            return None, None        # passt ohnehin in ein Paket
        basis, rest = divmod(einheiten, n_pakete)
        verteilung = [basis + 1] * rest + [basis] * (n_pakete - rest)
        stueckzahlen = [k * teil for k in verteilung]

    stueckgewicht = gewicht / effektiv
    pakete = [s * stueckgewicht for s in stueckzahlen]
    if any(g > G_DHL_MAX for g in pakete):
        return None, None            # selbst aufgeteilt zu schwer fuer DHL
    grund_zusatz = ("%d-je-Paket (%s) → automatisch %d Pakete"
                    % (je_paket, p.get("art") or "?", n_pakete))
    return pakete, grund_zusatz


def versand_doppelt(r):
    """Anzahl der Versandkosten auf der Rechnung, wenn sie MEHRFACH vorkommen, sonst
    0. Real: kauft ein eBay-Kunde zwei Artikel, erscheint der Versand versehentlich
    2x auf der Rechnung (Matthias 2026-09-28). Gezaehlt werden Versandzeilen MIT
    Betrag; eine einzelne Versandzeile mit Menge >= 2 zaehlt ebenfalls (Menge ist bei
    Versandzeilen sonst immer 1)."""
    zeilen = [p for p in (r.get("positionen") or [])
              if _ist_versandposition(p) and p.get("gp") is not None]
    n = len(zeilen)
    if n == 1 and (zeilen[0].get("menge") or 1) >= 2:
        n = int(zeilen[0]["menge"])
    return n if n >= 2 else 0


def _pruefung_text(r):
    """Text zum Hinweis 'Rechnungsprüfung nicht bestanden' MIT Details (wie die
    Konsolenausgabe der Pickliste_erstellen.bat): welche Zeile nicht aufrechnet,
    Positionssumme gegen Rechnungsbetrag, unvollstaendige Positionen."""
    teile = []
    if not r.get("zeilen_ok", True):
        # Toleranz MUSS mit packliste.CENT (0,005) uebereinstimmen, sonst kann
        # eine Zeile knapp ausserhalb dieser (engeren) Toleranz liegen, obwohl
        # packliste.parse_pdf() sie schon als "zeilen_ok=False" markiert hat -
        # der Hinweis zeigt dann nur "?" statt der betroffenen Position
        # (carrier_regeln.py bleibt bewusst frei von packliste.py-Importen,
        # siehe Modulkopf - deshalb hier dupliziert statt importiert).
        CENT = 0.005
        falsch = []
        for p in r.get("positionen") or []:
            m, ep, gp = p.get("menge"), p.get("ep"), p.get("gp")
            if m is not None and ep is not None and gp is not None and abs(round(m * ep, 2) - gp) > CENT:
                falsch.append("%s (%s × %s ≠ %s)" % (
                    p.get("art") or "?", ("%g" % m).replace(".", ","),
                    ("%.2f" % ep).replace(".", ","), ("%.2f" % gp).replace(".", ",")))
        teile.append("Zeile rechnet nicht auf: " + (", ".join(falsch[:3]) or "?"))
    if not r.get("summe_ok", True):
        s, t = r.get("summe"), r.get("total")
        teile.append("Positionssumme %s ≠ Rechnungsbetrag %s" % (
            ("%.2f" % s).replace(".", ",") if s is not None else "?",
            ("%.2f" % t).replace(".", ",") if t is not None else "?"))
    if not r.get("vollstaendig_ok", True):
        teile.append("unvollständig: " + (", ".join(r.get("unvollstaendig") or []) or "?"))
    return "Rechnungsprüfung nicht bestanden - " + "; ".join(teile)


def bewerte_rechnung(r):
    """Ergebnis-dict fuer eine geparste Rechnung (siehe carrier_dashboard.py).
    status: 'ok' | 'warn' (offener Hinweis - blockiert den Export bis zum
    Quittieren) | 'fehler' (blockiert)."""
    fehler, hinweise = [], []
    rnr = r.get("rnr") or ""
    if not rnr:
        fehler.append("Keine Rechnungsnummer erkannt")
    adr = analysiere_adresse(r.get("adresse_zeilen"))
    fehler += adr["fehler"]
    hinweise += adr["hinweise"]
    kenn = kennungen_der_rechnung(r)
    gewicht = r.get("sendungsgewicht")
    # Briefe/Grossbriefe gehen nicht an Packstation/Postfiliale/DHL-Filiale (ein reines Postfach
    # ist fuer Briefe dagegen in Ordnung) - dieselben Schreibweisen wie _RE_NICHT_DPD, ohne Postfach.
    dhl_zustellung = bool(re.search(
        r"pack[\s-]?stat?i?on|paketstation|\bpost[\s-]?fil+i?ale\b|postnummer|postnr"
        r"|\bdhl[\s-]?(?:fil+i?ale|paket[\s-]?shop|service[\s-]?point)",
        " ".join([adr["strasse"]] + list(adr["zusatz"])), re.I))
    # Nur Packstation (keine Postfiliale/DHL-Filiale/-Paketshop/-Service-Point): Grossbrief zulaessig (02c).
    _ziel_txt = " ".join([adr["strasse"]] + list(adr["zusatz"]))
    nur_packstation = bool(re.search(r"pack[\s-]?stat?i?on|paketstation", _ziel_txt, re.I)) and not re.search(
        r"\bpost[\s-]?fil+i?ale\b|\bdhl[\s-]?(?:fil+i?ale|paket[\s-]?shop|service[\s-]?point)", _ziel_txt, re.I)
    carrier, grund, f2, h2 = bestimme_carrier(kenn, gewicht, adr["land"], adr["packstation"],
                                              dhl_zustellung, adr["plz"], adr["abholstelle"], nur_packstation)
    # Insel: war es OHNE Inselregel DPD? (dann bis 1 kg DHL-Kleinpaket, siehe unten)
    insel_war_dpd = (carrier == DHL and adr["land"] == "DE" and ist_dpd_insel(adr["plz"])
                     and bestimme_carrier(kenn, gewicht, adr["land"], adr["packstation"],
                                          dhl_zustellung)[0] == DPD)
    fehler += f2
    hinweise += h2
    # Versicherungsgrenze: ab DHL_MIN_WARENWERT immer DHL (siehe Konstante).
    wert = warenwert(r)
    if carrier and carrier != DHL:
        if wert is not None and wert >= DHL_MIN_WARENWERT:
            grund += (", Warenwert %s EUR ab %s EUR → DHL (nur dort versichert)"
                      % (("%.2f" % wert).replace(".", ","),
                         ("%.0f" % DHL_MIN_WARENWERT)))
            carrier = DHL
        elif wert is None and any("gp" in q and q["gp"] is None
                                  for q in (r.get("positionen") or [])
                                  if not _ist_versandposition(q)):
            hinweise.append("Warenwert nicht lesbar - Versicherungsgrenze (%s EUR → DHL) "
                            "bitte von Hand prüfen" % ("%.0f" % DHL_MIN_WARENWERT))
    # "<N>-je-Paket"-markierte Artikel (siehe je_paket_aufteilung()) automatisch
    # in mehrere DHL-Pakete aufteilen - loest dabei ggf. den Uebergewichts-
    # Fehler, den bestimme_carrier() oben anhand des GESAMTgewichts gesetzt
    # hat (der einzelne Pakete koennten ja problemlos unter dem Limit liegen).
    pakete = None
    if carrier == DHL:
        pakete, je_paket_grund = je_paket_aufteilung(r, gewicht)
        if pakete is not None:
            fehler = [f for f in fehler if "DHL-Maximalgewicht" not in f]
            grund += ", " + je_paket_grund
    kleinpaket = carrier == DHL and ist_auslands_kleinpaket(r, kenn, gewicht, adr["land"])
    if (insel_war_dpd and carrier == DHL and "pax1" not in kenn and gewicht is not None
            and round(gewicht, 5) <= KLEINPAKET_MAX_KG
            and wert is not None and wert < DHL_MIN_WARENWERT):
        # DPD-Inselzuschlag vermieden: bis 1 kg DHL-Kleinpaket (Inland, Produkt V62KP). Ab Warenwert
        # 50 EUR bleibt es ein versichertes DHL-Paket; Pax1 = Paket-Pflicht.
        kleinpaket = True
        grund += ", bis 1 kg → DHL Kleinpaket"
        hinweise = [h for h in hinweise if h != KLEINPAKET_HINWEIS]
    elif (carrier == DHL and adr["land"] == "DE" and KLEINPAKET_HINWEIS in hinweise
          and pakete is None and wert is not None and wert < DHL_MIN_WARENWERT):
        # Packstation/Postfiliale/DHL-Filiale im Inland, hoechstens 1 kg, keine Pax1 (= Bedingungen des
        # Kleinpaket-Hinweises aus bestimme_carrier): direkt als DHL Kleinpaket (V62KP) exportieren statt
        # den Hinweis zum Umstellen von Hand anzuzeigen (Matthias 2026-11-16). Wie bei der Inselregel:
        # ab 50 EUR Warenwert (oder Wert nicht lesbar) bleibt es beim Hinweis - dann entscheidet der Mensch
        # (versichertes Paket). Der Pruefhinweis "Packstation/... bitte manuell prüfen" bleibt stehen.
        kleinpaket = True
        grund += ", Packstation/Postfiliale bis 1 kg → DHL Kleinpaket"
        hinweise = [h for h in hinweise if h != KLEINPAKET_HINWEIS]
    elif kleinpaket:
        wert_kp = warenwert(r)
        # Warenwert kann hier None sein (Preis nicht lesbar) - die Wapo-Regel
        # braucht ihn gar nicht (siehe ist_auslands_kleinpaket()), der Grundtext
        # darf deshalb nicht an einem fehlenden Wert scheitern.
        wert_txt = ("%.2f" % wert_kp).replace(".", ",") if wert_kp is not None else "?"
        grund += (", DHL Warenpost International = Kleinpaket Ausland (%s kg, Warenwert %s EUR)"
                  % (("%.3f" % gewicht).replace(".", ","), wert_txt))
    if carrier in (DPD, BRIEF) and re.search(r"post|pack", adr["strasse"] or "", re.I):   # Grossbrief nicht (02b)
        nummern = [m for z in (r.get("adresse_zeilen") or []) for m in re.findall(r"\d{6,}", z or "")]
        if nummern:
            # Sicherheitsnetz (2026-12-02a): Schreibweise der Station nicht erkannt ("Packsation 105",
            # "Pakstation" ...), Postnummer aber vorhanden -> DPD/Brief kaeme dort nicht an.
            hinweise.append("Straße \"%s\" enthält Post/Pack und das Adressfeld eine %d-stellige Nummer (%s) - "
                            "evtl. Packstation/Postfiliale mit Postnummer? Dann nicht per %s, sondern DHL - "
                            "bitte prüfen" % (adr["strasse"], len(nummern[0]), nummern[0], carrier))
    n_versand = versand_doppelt(r)
    if n_versand:
        hinweise.append("Versandkosten %dx auf der Rechnung - Rechnung in Amicron überarbeiten "
                        "(Versand nur 1x, doppelte Zeile löschen)" % n_versand)
    if not (r.get("zeilen_ok", True) and r.get("summe_ok", True)
            and r.get("vollstaendig_ok", True)):
        hinweise.append(_pruefung_text(r))
    kdnr = (r.get("kdnr") or "").strip()
    if carrier == DPD and not kdnr:
        # DPD-Export braucht die Kundennummer als Empfaengerreferenz (siehe
        # carrier_export.py) - fehlt sie, blockiert das den Export NICHT
        # (Feld bleibt leer), wird aber angezeigt, damit es auffaellt.
        hinweise.append("Keine Kundennummer erkannt - Empfängerreferenz bleibt beim DPD-Export leer")
    # Postfiliale/DHL-Filiale OHNE Postnummer (2026-12-10a): DHL braucht dann die E-Mail-Adresse des Empfaengers
    # (Benachrichtigung) - steht eine auf der Rechnung, geht sie in den DHL-Export und der Fehler entfaellt.
    empf_email = ""
    if carrier == DHL and any(f.startswith(OHNE_POSTNUMMER_FEHLER) for f in fehler):
        _ziel_name = _ziel_txt + " " + (adr["name"] or "")
        _filiale = re.search(r"\bpost[\s-]?fil+i?ale\b|\bdhl[\s-]?fil+i?ale", _ziel_name, re.I)
        _mail = (r.get("email") or "").strip()
        if _filiale and not _RE_PACKSTATION.search(_ziel_name) and re.match(r"^[^@\s;]+@[^@\s;]+\.[^@\s;]+$", _mail):
            fehler = [f for f in fehler if not f.startswith(OHNE_POSTNUMMER_FEHLER)]
            empf_email = _mail
            grund += ", Postfiliale ohne Postnummer → E-Mail-Adresse an DHL"
    status = "fehler" if fehler else ("warn" if hinweise else "ok")
    return {
        "rnr": rnr, "datei": r.get("datei", ""), "adresse": adr, "empf_email": empf_email,
        "kennungen": sorted(kenn), "gewicht": gewicht, "kdnr": kdnr,
        "carrier": carrier, "ausland": bool(adr["land"]) and adr["land"] != "DE",
        "grund": grund, "fehler": fehler, "hinweise": hinweise, "status": status,
        "pakete": pakete, "kleinpaket": kleinpaket,
    }


# ==========================================================================
# Selbsttest:  py carrier_regeln.py
# ==========================================================================

def selftest():
    n_ok, n_fail = 0, []

    def check(name, ist, soll):
        nonlocal n_ok
        if ist == soll:
            n_ok += 1
        else:
            n_fail.append("%s: erwartet %r, war %r" % (name, soll, ist))

    def carrier(kenn, g, land="DE"):
        return bestimme_carrier(kenn, g, land)[0]

    # Kennung/Gewicht
    check("pax1 leicht", carrier(["pax1"], 0.34), DHL)
    check("Pax1 gross geschrieben", carrier(["Pax1"], 0.34), DHL)
    check("wapo 0,5", carrier(["wapo"], 0.5), DPD)
    check("wapo 1,0", carrier(["wapo"], 1.0), DPD)
    check("wapo genau 1,1", carrier(["wapo"], 1.1), DHL)
    check("wapo 1,5", carrier(["wapo"], 1.5), DHL)
    check("wapo Ausland", carrier(["wapo"], 0.5, "AT"), DHL)
    check("pox1 0,3", carrier(["pox1"], 0.3), GROSSBRIEF)
    check("pox1 genau 0,6", carrier(["pox1"], 0.6), DPD)
    check("pox1 0,7 (2x bestellt)", carrier(["pox1"], 0.7), DPD)
    check("pox1 0,7 Ausland", carrier(["pox1"], 0.7, "AT"), DHL)
    check("pox1 1,5", carrier(["pox1"], 1.5), DHL)
    check("brx1 0,04", carrier(["brx1"], 0.04), BRIEF)
    check("brx1 genau 0,05", carrier(["brx1"], 0.05), GROSSBRIEF)
    check("brx1 0,4", carrier(["brx1"], 0.4), GROSSBRIEF)
    check("brx1 0,7", carrier(["brx1"], 0.7), DPD)
    check("brx1 Ausland 0,03", carrier(["brx1"], 0.03, "AT"), BRIEF)
    check("mehrere: pax1+wapo", carrier(["pax1", "wapo"], 0.2), DHL)
    check("mehrere: wapo+pox1", carrier(["wapo", "pox1"], 0.2), DPD)
    check("mehrere Kennungen -> KEIN Hinweis mehr (Normalfall, Rechnung 1705553)",
          bestimme_carrier(["brx1", "pox1", "pax1"], 0.3746, "DE")[3], [])
    check("mehrere Kennungen -> Kennungen trotzdem im Grund sichtbar",
          "brx1" in bestimme_carrier(["brx1", "pox1", "pax1"], 0.3746, "DE")[1], True)
    check("keine Kennung", carrier([], 0.2), None)
    check("kein Gewicht", carrier(["pax1"], None), None)
    check("Gewicht 0", carrier(["pax1"], 0), None)
    check("Grund pox1 aufgestiegen",
          "Gewicht" in bestimme_carrier(["pox1"], 0.7, "DE")[1], True)

    # DHL-Maximalgewicht 31,5 kg (Kundenvorgabe) - darueber blockiert Fehler
    # den Export, Carrier bleibt informativ auf DHL stehen (real getestet an
    # Rechnung 1705548, Pax1 70,4 kg).
    carrier_schwer, _, fehler_schwer, _ = bestimme_carrier(["pax1"], 70.4, "DE")
    check("pax1 70,4 kg -> ueber DHL-Maximalgewicht -> Fehler, Carrier bleibt DHL",
          (carrier_schwer, bool(fehler_schwer)), (DHL, True))
    check("DHL-Maximalgewicht genau 31,5 kg -> noch OK (Grenze gilt NICHT strikt ueberschritten)",
          bestimme_carrier(["pax1"], 31.5, "DE")[2], [])
    check("DHL-Maximalgewicht 31,6 kg -> Fehler",
          bool(bestimme_carrier(["pax1"], 31.6, "DE")[2]), True)
    check("DPD/Post unterhalb 31,5 kg unbetroffen (kein DHL)",
          bestimme_carrier(["wapo"], 1.0, "DE")[2], [])

    # Packstation/Postfach: DPD kann dort nicht zustellen -> DHL, mit Hinweis
    # auf "Kleinpaket" (real getestet an Rechnung 1705540, Wapo 0,2512 kg)
    carrier_ps, grund_ps, _, hinweise_ps = bestimme_carrier(["wapo"], 0.2512, "DE", packstation=True)
    check("wapo Packstation -> DHL statt DPD", carrier_ps, DHL)
    check("wapo Packstation -> Grund nennt Umschreibung", "Packstation" in grund_ps, True)
    check("wapo Packstation -> Kleinpaket-Hinweis", hinweise_ps,
          ["Achtung bei DHL auf Kleinpaket abändern"])
    check("wapo OHNE Packstation -> weiterhin DPD, kein Hinweis",
          bestimme_carrier(["wapo"], 0.2512, "DE", packstation=False), (DPD, "Kennung wapo → DPD", [], []))
    carrier_pax_ps, _, _, hinweise_pax_ps = bestimme_carrier(["pax1"], 3.0, "DE", packstation=True)
    check("pax1 Packstation 3 kg -> bleibt DHL, KEIN Kleinpaket-Hinweis (Pax1 = Paket)",
          (carrier_pax_ps, hinweise_pax_ps), (DHL, []))
    check("pax1 Packstation 0,3 kg -> ebenfalls kein Kleinpaket-Hinweis",
          bestimme_carrier(["pax1"], 0.3, "DE", packstation=True)[3], [])
    check("wapo Packstation 1,0 kg -> DPD->DHL, Kleinpaket-Hinweis (Grenze inklusive)",
          bestimme_carrier(["wapo"], 1.0, "DE", packstation=True)[3],
          ["Achtung bei DHL auf Kleinpaket abändern"])
    check("wapo Packstation 1,5 kg -> DHL, KEIN Kleinpaket-Hinweis (ueber 1 kg)",
          bestimme_carrier(["wapo"], 1.5, "DE", packstation=True)[3], [])
    check("pax1+wapo Packstation 0,3 kg -> kein Kleinpaket-Hinweis (Pax1 dabei)",
          bestimme_carrier(["pax1", "wapo"], 0.3, "DE", packstation=True)[3], [])

    # Ortsname im Rechnungsfeld umbrochen (real 1706203 / 1706261)
    a = analysiere_adresse(["Souza Lia da", "Eichhorstweg 1b", "DE 14776 Brandenburg An Der", "Havel"])
    check("adr real 1706203 (Ort umbrochen)", (a["ort"], a["plz"], a["land"], a["hinweise"], a["fehler"]),
          ("Brandenburg An Der Havel", "14776", "DE", [], []))
    a = analysiere_adresse(["Majewsky Alex", "Am Anger 19a", "DE 06567 Bad",
                            "Frankenhausen/Kyffhäuser OT", "Esperste"])
    check("adr real 1706261 (Ort umbrochen + Ortsteil)",
          (a["ort"], a["ortsteil"], a["hinweise"], a["fehler"]),
          ("Bad Frankenhausen/Kyffhäuser", "OT Esperste", [], []))
    a = analysiere_adresse(["Jan Pieters", "Rue Haute 5", "1000 Bruxelles", "BELGIEN"])
    check("adr: Laenderzeile wird NICHT als Ortsfortsetzung gelesen", (a["ort"], a["land"]),
          ("Bruxelles", "BE"))
    a = analysiere_adresse(["A B", "Weg 1", "12345 Ort", "Hinterhaus Zimmer 12"])
    check("adr: Zeile mit Ziffern bleibt 'unerwartet'",
          (a["ort"], any("Unerwartete" in h for h in a["hinweise"])), ("Ort", True))

    # Hausnummer mitten in der Zeile, Text dahinter (real 1706290)
    a = analysiere_adresse(["Heitmüller Sabine Möhler", "In Der Loh 1 Campingplatz", "DE 37170 Uslar"])
    check("adr real 1706290 (Hausnr mitten, Zusatz dahinter)",
          (a["strasse"], a["hausnr"], a["zusatz"], a["hinweise"], a["fehler"]),
          ("In Der Loh", "1", ["Campingplatz"], [], []))
    # Punkt direkt vor der Hausnummer, Notiz dahinter, weitere Zeile danach (real 1707369)
    a = analysiere_adresse(["Mark Murray", "Junckerstr.26 EKZ REIZ", "GRILLHÜTTE Aussenbereich",
                            "DE-16816 Neuruppin"])
    check("adr real 1707369 ('Junckerstr.26 EKZ REIZ' + Zusatzzeile)",
          (a["strasse"], a["hausnr"], a["zusatz"], a["hinweise"], a["fehler"]),
          ("Junckerstr.", "26", ["GRILLHÜTTE Aussenbereich", "EKZ REIZ"], [], []))
    # Auslandsadresse mit doppelter PLZ + Laendername im Ort und Echo hinter der Strasse (real 1707439)
    a = analysiere_adresse(["Werner Wimmel", "Breitenfelderstr 4, 3380 Ornding",
                            "AT 3380 3380 Ornding - Austria"])
    check("adr real 1707439 (PLZ-Echo in Strasse, 'PLZ Ort - Austria')",
          (a["strasse"], a["hausnr"], a["plz"], a["ort"], a["land"], a["hinweise"], a["fehler"]),
          ("Breitenfelderstr", "4", "3380", "Ornding", "AT", [], []))
    a = analysiere_adresse(["A B", "Hauptstr 4, 9999 Anderort", "AT 3380 Ornding"])
    check("adr: abweichender Ort hinter der Strasse wird NICHT entfernt",
          (a["strasse"], any("Keine Hausnummer" in h for h in a["hinweise"])),
          ("Hauptstr 4, 9999 Anderort", True))
    a = analysiere_adresse(["A B", "Hauptstr. 4", "45138 Castrop-Rauxel"])
    check("adr: Ort mit Bindestrich bleibt unveraendert", a["ort"], "Castrop-Rauxel")
    a = analysiere_adresse(["A B", "Hauptstr. 4", "4595 Waldneukirchen - Austria"])
    check("adr: Landname im Ort ohne Praefix -> Land AT, Ort bereinigt, kein Land-Hinweis",
          (a["ort"], a["land"], any("Länderkürzel" in h for h in a["hinweise"])),
          ("Waldneukirchen", "AT", False))
    a = analysiere_adresse(["vera beispiel", "unterm bodenberg 2.a", "38271 baddeckenstedt"])
    check("adr real 1707529 ('2.a' -> Hausnr 2a)",
          (a["strasse"], a["hausnr"], a["hinweise"], a["fehler"]),
          ("unterm bodenberg", "2a", [], []))
    a = analysiere_adresse(["A B", "Hauptstr. 12.", "12345 Ort"])
    check("adr: 'Hauptstr. 12.' (Schlusspunkt) unveraendert Hausnr 12",
          (a["strasse"], a["hausnr"]), ("Hauptstr.", "12"))
    # Notiz hinter Komma darf die Hausnummer nicht verfaelschen (real 1707377)
    a = analysiere_adresse(["Raßberg Silvia", "Ziegeleiberg 2, Tor an der B86,", "gegenüber Friedhof",
                            "Ziegeleiberg", "DE 99634 Straußfurt"])
    check("adr real 1707377 (Notiz hinter Komma, doppelter Strassenname)",
          (a["strasse"], a["hausnr"], a["zusatz"], a["fehler"]),
          ("Ziegeleiberg", "2", ["gegenüber Friedhof", "Tor an der B86"], []))
    a = analysiere_adresse(["A B", "Hauptstr. 5, 2. OG", "12345 Ort"])
    check("adr: 'Hauptstr. 5, 2. OG' -> Notiz beginnt mit Ziffer, bleibt wie bisher unveraendert",
          a["hausnr"] == "5" and a["strasse"] == "Hauptstr." or "Keine Hausnummer" in " ".join(a["hinweise"]), True)
    # Brief/Grossbrief + Packstation -> DHL (real 1707360)
    check("Pox1 0,25 kg + Packstation -> DHL + Kleinpaket-Hinweis",
          bestimme_carrier(["pox1"], 0.2532, "DE", True, True)[0::3],
          (DHL, ["Achtung bei DHL auf Kleinpaket abändern"]))
    check("Pox1 0,25 kg + nur Postfach -> bleibt Grossbrief",
          bestimme_carrier(["pox1"], 0.2532, "DE", True, False)[0], GROSSBRIEF)
    r_ps = {"rnr": "1707360", "datei": "x.pdf", "sendungsgewicht": 0.2532,
            "adresse_zeilen": ["Peter Krampe", "Packstation 133", "1017254707",
                               "DE-67065 Ludwigshafen am Rhein"],
            "positionen": [{"kennungen": ["pox1"], "lagerorte": ["F5"]}]}
    b_ps = bewerte_rechnung(r_ps)
    check("Rechnung 1707360 Pox1 an Packstation -> seit 02c Post Grossbrief (direkt an Packstation)",
          b_ps["carrier"], GROSSBRIEF)
    check("bestimme_carrier: Grossbrief + nur Packstation -> bleibt Grossbrief",
          bestimme_carrier(["pox1"], 0.2532, "DE", True, True, nur_packstation=True)[0], GROSSBRIEF)
    check("bestimme_carrier: Brief + nur Packstation -> DHL",
          bestimme_carrier(["brx1"], 0.03, "DE", True, True, nur_packstation=True)[0], DHL)

    def _gb(kenn_, g_, zeilen_):
        return bewerte_rechnung({"rnr": "1799992", "datei": "x.pdf", "sendungsgewicht": g_, "adresse_zeilen": zeilen_,
                                 "positionen": [{"kennungen": [kenn_], "lagerorte": []}]})
    check("Grossbrief an Postfiliale mit Postnummer -> DHL",
          _gb("pox1", 0.25, ["Max Muster", "12345678", "Postfiliale 510", "29320 Hermannsburg"])["carrier"], DHL)
    check("Brief (brx1 0,03) an Packstation mit Postnummer -> DHL",
          _gb("brx1", 0.03, ["Max Muster", "12345678", "Packstation 105", "68307 Mannheim"])["carrier"], DHL)
    b_gbo = _gb("pox1", 0.25, ["Max Muster", "Packstation 105", "68307 Mannheim"])
    check("Grossbrief an Packstation OHNE Postnummer -> Grossbrief, aber Fehler (blockiert)",
          (b_gbo["carrier"], any("ohne Postnummer" in f for f in b_gbo["fehler"])), (GROSSBRIEF, True))
    check("Brx1 0,3 kg (Gewicht -> Grossbrief) an Packstation -> Grossbrief",
          _gb("brx1", 0.3, ["Max Muster", "12345678", "Packstation 105", "68307 Mannheim"])["carrier"], GROSSBRIEF)

    def _ab(kenn_, g_, zeilen_):
        return bewerte_rechnung({"rnr": "1799990", "datei": "x.pdf", "sendungsgewicht": g_,
                                 "adresse_zeilen": zeilen_,
                                 "positionen": [{"kennungen": [kenn_], "lagerorte": []}]})
    # Abholstellen bei DPD: Hinweis (nur DPD-Paketshop moeglich), DHL-Filiale/Packstation -> DHL
    b_ps1 = _ab("wapo", 0.5, ["A B", "Paketshop 4711", "Hauptstr. 5", "12345 Ort"])
    check("Wapo + Paketshop in der Zusatzzeile: bleibt DPD, Hinweis, Status warn",
          (b_ps1["carrier"], any("Abholstelle" in h for h in b_ps1["hinweise"]), b_ps1["status"]),
          (DPD, True, "warn"))
    # Sicherheitsnetz 2026-12-02a: Post/Pack in der Strasse + mind. 6-stellige Nummer -> Hinweis bei DPD/Brief
    b_pp = _ab("wapo", 0.5, ["Max Muster", "12345678", "Packsation 105", "12345 Ort"])
    check("Tippfehler 'Packsation' + Postnummer bei DPD -> Hinweis Post/Pack, warn",
          (b_pp["carrier"], any("Post/Pack" in h for h in b_pp["hinweise"]), b_pp["status"]), (DPD, True, "warn"))
    b_pb = _ab("brx1", 0.03, ["Max Muster", "87654321", "Postfilail 510", "12345 Ort"])
    check("Brief an 'Postfilail' mit Postnummer -> Hinweis Post/Pack",
          (b_pb["carrier"], any("Post/Pack" in h and "Post Brief" in h for h in b_pb["hinweise"])), (BRIEF, True))
    b_pg = _ab("pox1", 0.2, ["Max Muster", "87654321", "Postfilail 510", "12345 Ort"])
    check("Grossbrief an 'Postfilail' mit Postnummer -> KEIN Post/Pack-Hinweis (02b)",
          (b_pg["carrier"], any("Post/Pack" in h for h in b_pg["hinweise"])), (GROSSBRIEF, False))
    check("'Poststraße 5' ohne 6-stellige Nummer -> kein Post/Pack-Hinweis",
          any("Post/Pack" in h for h in _ab("wapo", 0.5, ["Max Muster", "Poststraße 5", "12345 Ort"])["hinweise"]), False)
    check("'Hauptstr. 5' mit 6-stelliger Nummer -> kein Post/Pack-Hinweis",
          any("Post/Pack" in h for h in _ab("wapo", 0.5, ["Max Muster", "123456789", "Hauptstr. 5", "12345 Ort"])["hinweise"]),
          False)
    check("Erkannte Packstation (DHL) -> kein zusaetzlicher Post/Pack-Hinweis",
          any("Post/Pack" in h for h in _ab("wapo", 0.5, ["Max Muster", "12345678", "Packstation 105", "12345 Ort"])["hinweise"]),
          False)
    b_he = _ab("wapo", 0.5, ["A B", "Hermes PaketShop", "Hauptstr. 5", "12345 Ort"])
    check("Hermes PaketShop -> bleibt DPD mit Pruefhinweis",
          (b_he["carrier"], any("hermes" in h.lower() for h in b_he["hinweise"])), (DPD, True))
    # (mit Postnummer - ohne waere es seit 2026-11-18a ein Fehler, siehe Postnummer-Tests)
    for z_, n_ in ((["A B", "12345678", "DHL Filiale 12", "Hauptstr. 5", "12345 Ort"], "DHL Filiale"),
                   (["A B", "12345678", "DHL-Filiale", "Hauptstr. 5", "12345 Ort"], "DHL-Filiale"),
                   (["A B", "12345678", "DHLFiliale 7", "Hauptstr. 5", "12345 Ort"], "DHLFiliale"),
                   (["A B", "DHL Paketshop 9", "Hauptstr. 5", "12345 Ort"], "DHL Paketshop"),
                   (["A B", "12345678", "Paketstation 133", "12345 Ort"], "Paketstation"),
                   (["A B", "12345678", "Pack Station 133", "12345 Ort"], "Pack Station")):
        b_x = _ab("wapo", 0.5, z_)
        _rein = "station" in n_.lower()                 # reine Packstation: kein Pruefhinweis mehr (12-10a)
        check("%s -> DPD nicht moeglich, DHL (%s)" % (n_, "ohne Hinweis" if _rein else "mit Hinweis"),
              (b_x["carrier"], b_x["status"], any("bitte manuell prüfen" in h for h in b_x["hinweise"])),
              (DHL, "ok" if _rein else "warn", not _rein))
    b_nm = _ab("wapo", 0.5, ["Paul Hermes", "Hauptstr. 5", "12345 Ort"])
    check("Nachname Hermes in der Namenszeile: KEIN Abholstellen-Hinweis, bleibt DPD",
          (b_nm["carrier"], any("Abholstelle" in h for h in b_nm["hinweise"])), (DPD, False))
    b_pk = _ab("pox1", 0.3, ["A B", "Paketshop 4711", "Hauptstr. 5", "12345 Ort"])
    check("Abholstellen-Hinweis nur bei DPD (Grossbrief mit Paketshop: kein Hinweis)",
          (b_pk["carrier"], any("Abholstelle" in h for h in b_pk["hinweise"])), (GROSSBRIEF, False))
    b_bd = _ab("pox1", 0.3, ["A B", "DHL Filiale 12", "Hauptstr. 5", "12345 Ort"])
    check("Grossbrief an DHL-Filiale -> DHL (Brief nicht moeglich)", b_bd["carrier"], DHL)
    # Postfiliale (real 1710104, 2026-10-21 faelschlich als DPD-Label raus): wie Packstation -> DHL
    r_pf = {"rnr": "1710104", "datei": "x.pdf", "sendungsgewicht": 0.2512,
            "adresse_zeilen": ["Michal Wolny", "Postfiliale 511", "DE-26188 Edewecht"],
            "positionen": [{"kennungen": ["wapo"], "lagerorte": ["Regal 8, E0", "Wapo"]}]}
    b_pf = bewerte_rechnung(r_pf)
    check("Postfiliale (1710104, ohne Postnummer): Wapo 0,25 kg -> DHL statt DPD, Fehler wegen fehlender Postnummer",
          (b_pf["carrier"], b_pf["adresse"]["packstation"], b_pf["status"]), (DHL, True, "fehler"))
    check("Postfiliale: Pruefhinweis bleibt, automatisch Kleinpaket (statt Umstell-Hinweis), Grund nennt Postfiliale",
          (any("Postfiliale" in h for h in b_pf["hinweise"]), KLEINPAKET_HINWEIS in b_pf["hinweise"],
           b_pf["kleinpaket"], "Postfiliale" in b_pf["grund"]),
          (True, False, True, True))
    check("Postfiliale ohne Postnummer und OHNE E-Mail -> Fehler bleibt, keine E-Mail",
          (b_pf["status"], b_pf["empf_email"]), ("fehler", ""))
    b_pfm = bewerte_rechnung(dict(r_pf, email="kunde@example.org"))
    check("Postfiliale ohne Postnummer MIT E-Mail (12-10a) -> kein Fehler, E-Mail an DHL, Pruefhinweis bleibt",
          (b_pfm["carrier"], b_pfm["status"], b_pfm["fehler"], b_pfm["empf_email"],
           "E-Mail-Adresse an DHL" in b_pfm["grund"]), (DHL, "warn", [], "kunde@example.org", True))
    b_pfa = bewerte_rechnung(dict(r_pf, email="abc123@marketplace.amazon.de",
                                  adresse_zeilen=["Max Muster", "DHL Filiale 512", "DE-26188 Edewecht"]))
    check("DHL-Filiale ohne Postnummer mit (Amazon-)E-Mail -> E-Mail an DHL", (b_pfa["status"], b_pfa["empf_email"]),
          ("warn", "abc123@marketplace.amazon.de"))
    b_pfp = bewerte_rechnung(dict(r_pf, email="kunde@example.org",
                                  adresse_zeilen=["Max Muster", "Packstation 105", "DE-68307 Mannheim"]))
    check("Packstation ohne Postnummer: E-Mail hilft nicht -> Fehler bleibt",
          (b_pfp["status"], b_pfp["empf_email"]), ("fehler", ""))
    b_pfk = bewerte_rechnung(dict(r_pf, email="kein-mail-text",))
    check("Postfiliale: ungueltige E-Mail -> Fehler bleibt", b_pfk["status"], "fehler")
    b_pfn = bewerte_rechnung(dict(r_pf, email="kunde@example.org",
                                  adresse_zeilen=["Max Muster", "12345678", "Postfiliale 511", "DE-26188 Edewecht"]))
    check("Postfiliale MIT Postnummer -> keine E-Mail noetig", (b_pfn["status"], b_pfn["empf_email"]), ("warn", ""))
    for zeilen_, name_ in ((["A B", "Post-Filiale 12", "12345 Ort"], "Post-Filiale"),
                           (["A B", "Post Filiale 12", "12345 Ort"], "Post Filiale"),
                           (["A B", "Postfiliale Direkt 511", "12345 Ort"], "Postfiliale Direkt")):
        check("Erkennung %s -> packstation" % name_, analysiere_adresse(zeilen_)["packstation"], True)
    check("normale Strassen mit 'Post' bleiben DPD-faehig (kein Fehlalarm)",
          [analysiere_adresse(["A B", s_, "12345 Ort"])["packstation"]
           for s_ in ("Postplatz 5", "Poststrasse 12", "Postfilialenweg 3", "Am Postamt 7")],
          [False, False, False, False])
    a = analysiere_adresse(["Erna Bllamuster", "12 tür 4", "Rechte Mürzzeile", "AT-8605 Kapfenberg"])
    check("adr real 1708130 (Tuer vor Strasse vertauscht -> Pruefhinweis 'Ziffer in Strasse')",
          any("enthält eine Ziffer" in h for h in a["hinweise"]), True)
    a = analysiere_adresse(["Ignaz Messer", "An der B5 nr. 2", "DE 19339 Plattenburg"])
    check("adr real 1707665 ('Nr.' raus, B5 kein Ziffern-Hinweis)",
          (a["strasse"], a["hausnr"], a["hinweise"], a["fehler"]), ("An der B5", "2", [], []))
    a = analysiere_adresse(["Kemfack Marie Paule Tamou", "Poststraße 6 + 8", "DE-71093 Weil Im Schönbuch"])
    check("adr real 1707722 ('6 + 8' = eine Hausnummer-Angabe)",
          (a["strasse"], a["hausnr"], a["hinweise"], a["fehler"]), ("Poststraße", "6 + 8", [], []))
    a = analysiere_adresse(["A B", "Hauptstr. 5 & 7", "12345 Ort"])
    check("adr: 'Hauptstr. 5 & 7'", (a["strasse"], a["hausnr"]), ("Hauptstr.", "5 & 7"))
    a = analysiere_adresse(["Gerd Seremuster", "Süderstraße, 27", "DE-25709 Marne"])
    check("adr real 1706159 ('Suederstrasse, 27' -> Komma weg)",
          (a["strasse"], a["hausnr"], a["hinweise"]), ("Süderstraße", "27", []))
    a = analysiere_adresse(["A B", "Hauptstr.: 5", "12345 Ort"])
    check("adr: 'Hauptstr.: 5' -> Doppelpunkt weg, Punkt der Abkuerzung bleibt",
          (a["strasse"], a["hausnr"]), ("Hauptstr.", "5"))
    a = analysiere_adresse(["Franz Sodomuster", "Schützenstraße 46g /Top 80", "AT-6020 Innsbruck"])
    check("adr real 1708078 ('46g /Top 80' -> Hausnr 46g, Zusatz Top 80)",
          (a["strasse"], a["hausnr"], a["zusatz"], a["hinweise"], a["land"]),
          ("Schützenstraße", "46g", ["Top 80"], [], "AT"))
    a = analysiere_adresse(["Wermer Dirk", "Feldmark 2 Haus 40", "DE 48336 Sassenberg"])
    check("adr real 1707459 ('2 Haus 40' -> Hausnr 2, Zusatz Haus 40, kein Ziffern-Hinweis)",
          (a["strasse"], a["hausnr"], a["zusatz"], a["hinweise"]), ("Feldmark", "2", ["Haus 40"], []))
    def _sh(z):
        a_ = analysiere_adresse(z)
        return (a_["strasse"], a_["hausnr"], a_["zusatz"], a_["hinweise"])
    check("AT: 'Gersthofer Straße 12 Stiege 1 Tür 4' (real 1715803) -> Nr 12, Zusatz Stiege/Tür",
          _sh(["Max Muster", "Gersthofer Straße 12 Stiege 1 Tür 4", "AT-1180 Wien"]),
          ("Gersthofer Straße", "12", ["Stiege 1 Tür 4"], []))
    check("AT: 'Hauptstraße 5 Stiege 2 Top 7' -> Nr 5, Zusatz Stiege/Top",
          _sh(["Max", "Hauptstraße 5 Stiege 2 Top 7", "AT-1010 Wien"]), ("Hauptstraße", "5", ["Stiege 2 Top 7"], []))
    check("Hausnummer '19/3' in eigener Zeile (real 1715822) -> mit Strasse verbunden",
          _sh(["Familie Muster", "Steinheimer Strasse", "19/3", "DE-71711 Murr"]),
          ("Steinheimer Strasse", "19/3", [], []))
    check("Hausnummer '12-14' in eigener Zeile",
          _sh(["Max", "Lindenweg", "12-14", "12345 Ort"])[:2], ("Lindenweg", "12-14"))
    a = analysiere_adresse(["A B", "Hauptstr. 5, Tür 12", "12345 Ort"])
    check("adr: 'Hauptstr. 5, Tür 12' -> Hausnr 5, Zusatz Tür 12",
          (a["strasse"], a["hausnr"], a["zusatz"]), ("Hauptstr.", "5", ["Tür 12"]))
    a = analysiere_adresse(["Max Muster", "Ferienpark", "Birnbaumteich 1 Postschließfach 8", "DE 06493 Harzgerode"])
    check("adr 1718008: Postschliessfach hinter Hausnummer -> Zusatz",
          (a["strasse"], a["hausnr"], a["zusatz"], a["hinweise"], a["packstation"]),
          ("Birnbaumteich", "1", ["Ferienpark", "Postschließfach 8"], [], False))
    a = analysiere_adresse(["Max Muster", "Seeweg 4 Schliessfach 12", "12345 Ort"])
    check("adr: Schliessfach (ss) hinter Hausnummer -> Zusatz", (a["strasse"], a["hausnr"], a["zusatz"]),
          ("Seeweg", "4", ["Schliessfach 12"]))
    a = analysiere_adresse(["A B", "Hauptstr. 12 Haus", "12345 Ort"])
    check("adr: 'Hauptstr. 12 Haus' (kein Wohnungsmuster ohne Nummer) bleibt Hausnr 12",
          (a["strasse"], a["hausnr"]), ("Hauptstr.", "12"))
    a = analysiere_adresse(["A B", "Hauptstr. Nr. 5", "12345 Ort"])
    check("adr: 'Hauptstr. Nr. 5' -> Strasse ohne 'Nr.'", (a["strasse"], a["hausnr"]), ("Hauptstr.", "5"))
    a = analysiere_adresse(["A B", "Hauptstr. 12", "12345 Ort"])
    check("adr: normale Strasse -> kein Ziffern-Hinweis",
          any("enthält eine Ziffer" in h for h in a["hinweise"]), False)
    a = analysiere_adresse(["A B", "Hauptstr. 12 B", "12345 Ort"])
    check("adr: 'Hauptstr. 12 B' bleibt Hausnr 12 B (Fallback greift nicht)",
          (a["strasse"], a["hausnr"], a["zusatz"]), ("Hauptstr.", "12 B", []))
    a = analysiere_adresse(["A B", "Am Markt", "12345 Ort"])
    check("adr: ohne Hausnummer weiterhin Hinweis", any("Keine Hausnummer" in h for h in a["hinweise"]), True)

    # Mehrfache Hausnummer-Bestandteile (Oesterreich: Haus-Stiege/Tuer) - 1706384
    a = analysiere_adresse(["Paula Rasch", "Canavesegasse 9-15 /3/12", "AT-1230 Wien"])
    check("adr real 1706384 (Hausnr 9-15 /3/12)", (a["strasse"], a["hausnr"], a["fehler"], a["hinweise"]),
          ("Canavesegasse", "9-15 /3/12", [], []))
    a = analysiere_adresse(["Kurt Nummer", "Ring 36/6", "AT-9991 Kals"])
    check("adr Hausnr 36/6 unveraendert", (a["strasse"], a["hausnr"]), ("Ring", "36/6"))
    # Fuellzeichen-Zeile "-" als Zusatz (1706360)
    a = analysiere_adresse(["Muehlberg Michael", "-", "Radlkoferstr. 15", "DE 81373 München"])
    check("adr real 1706360 (Zeile '-' entfaellt)", (a["zusatz"], a["strasse"], a["hausnr"]),
          ([], "Radlkoferstr.", "15"))

    # Adresse (Faelle aus echten Rechnungen)
    a = analysiere_adresse(["Eva Schmitt", "Jägerwirth 122", "DE-94081 Fürstenzell"])
    check("adr1", (a["name"], a["strasse"], a["hausnr"], a["plz"], a["ort"], a["land"],
                   a["fehler"]),
          ("Eva Schmitt", "Jägerwirth", "122", "94081", "Fürstenzell", "DE", []))
    a = analysiere_adresse(["Michael Höfner", "Mühldorf 414", "AT-8330 Feldbach"])
    check("adr AT", (a["plz"], a["ort"], a["land"], a["fehler"]),
          ("8330", "Feldbach", "AT", []))
    a = analysiere_adresse(["Lumi Atelier", "Ebbelicher Weg 70", "45701 Herten"])
    check("adr ohne Praefix", (a["land"], a["plz"], a["hausnr"]), ("DE", "45701", "70"))
    a = analysiere_adresse(["Andreas Mustermann", "Mustermann Präzisionsteile GmbH",
                            "Feldstraße 16", "DE-86738 Deiningen"])
    check("adr Zusatz", (a["zusatz"], a["strasse"], a["hausnr"]),
          (["Mustermann Präzisionsteile GmbH"], "Feldstraße", "16"))
    a = analysiere_adresse(["Jan Pieters", "Rue Haute 5", "1000 Bruxelles", "BELGIEN"])
    check("adr Laenderzeile", (a["land"], a["plz"], a["ort"], a["fehler"]),
          ("BE", "1000", "Bruxelles", []))
    a = analysiere_adresse(["Mirko Kremer", "Lärchenweg 7 15518 Rauen"])
    check("adr PLZ in Strassenzeile", (a["strasse"], a["hausnr"], a["plz"], a["ort"]),
          ("Lärchenweg", "7", "15518", "Rauen"))
    a = analysiere_adresse(["Erika Mustermeier", "Clara Zetkin Straße 358,", "06464 Nachterstedt"])
    check("adr Komma nach Hausnr", (a["strasse"], a["hausnr"]), ("Clara Zetkin Straße", "358"))
    a = analysiere_adresse(["Kurt Nummer", "Ring 36/6", "AT-9991 Kals"])
    check("adr Hausnr 36/6", a["hausnr"], "36/6")
    # Hausnummer-Spanne OHNE Bindestrich, nur Leerzeichen (real 1706911: Firma
    # Dyckhoff GmbH, "131 bis 143" gemeint) - Leerzeichen zaehlt als weiterer
    # gueltiger Trenner zwischen den Zifferngruppen.
    a = analysiere_adresse(["Vietz Felix", "Dyckhoff Gmbh", "Hauenhorster Straße 131 143",
                            "DE 48431 Rheine"])
    check("adr real 1706911 (Hausnr-Spanne ohne Bindestrich)",
          (a["strasse"], a["hausnr"], a["zusatz"], a["hinweise"]),
          ("Hauenhorster Straße", "131 143", ["Dyckhoff Gmbh"], []))
    a = analysiere_adresse(["X Y", "Hauptstr. 12 B", "12345 Ort"])
    check("adr Hausnr 12 B", a["hausnr"], "12 B")
    # Buchstaben-Zusatz per "/" statt Leerzeichen angehaengt (real 1707158)
    a = analysiere_adresse(["max mustermann", "Kaiserpfalzstr 26/a",
                            "DE 78351 Bodman-Ludwigshafen"])
    check("adr real 1707158 (Hausnr 26/a)", (a["strasse"], a["hausnr"], a["hinweise"]),
          ("Kaiserpfalzstr", "26/a", []))
    a = analysiere_adresse(["A B", "Allee 12-14", "12345 Ort"])
    check("adr Spanne 12-14 bleibt unveraendert (keine Verwechslung mit 26/a-Fall)",
          a["hausnr"], "12-14")
    # Zusaetzliche Zeile NACH der echten Strassenzeile (anders als "adr Zusatz"
    # oben, wo die Zusatzzeile VOR der Strasse steht) - real beobachtet, siehe
    # _finde_strasse()-Docstring.
    a = analysiere_adresse(["Vötter Tobias", "Wilhelmstraße 100", "Wilhelmstraße",
                            "DE-72461 Albstadt"])
    check("adr real 1705605 (doppelte Strasse ohne Hausnr danach)",
          (a["strasse"], a["hausnr"], a["zusatz"], a["hinweise"]),
          ("Wilhelmstraße", "100", ["Wilhelmstraße"], []))
    a = analysiere_adresse(["Roland Schönfeldt", "Gerhart-Hauptmann-Str. 13", "Braumanufaktur",
                            "DE-35321 Laubach"])
    check("adr real 1705563 (Zusatzzeile NACH der Strasse)",
          (a["strasse"], a["hausnr"], a["zusatz"], a["hinweise"]),
          ("Gerhart-Hauptmann-Str.", "13", ["Braumanufaktur"], []))
    # Strasse und Hausnummer auf zwei eigenen Zeilen.
    a = analysiere_adresse(["Keremes Zoran", "Wiesenweg", "4", "DE-85290 Geisenfeld"])
    check("adr real 1705611 (Strasse/Hausnr auf zwei Zeilen)",
          (a["strasse"], a["hausnr"], a["zusatz"], a["hinweise"]),
          ("Wiesenweg", "4", [], []))
    # Strasse + ZWEISTELLIGE Hausnr auf zwei Zeilen (1705798) - "19" darf
    # nicht selbst als Strasse "1" + Hausnr "9" gelten.
    a = analysiere_adresse(["Gerold Neumann", "Eickendorf", "19", "DE-48317 Drensteinfurt"])
    check("adr real 1705798 (zweistellige Hausnr auf eigener Zeile)",
          (a["strasse"], a["hausnr"], a["zusatz"]), ("Eickendorf", "19", []))
    a = analysiere_adresse(["Rudi Pfeifer", "Isingheim", "11a", "DE-59889 Eslohe"])
    check("adr real 1705834 (Hausnr mit Buchstabe auf eigener Zeile)",
          (a["strasse"], a["hausnr"], a["zusatz"]), ("Isingheim", "11a", []))
    # Doppelte Strassen-/Namenszeile nicht in den Zusatz.
    a = analysiere_adresse(["Marlena Rodrigo", "Seegeritzer Weg 202",
                            "Seegeritzer Weg 202", "DE-04349 Leipzig"])
    check("adr real 1705811 (Strasse doppelt)", (a["strasse"], a["hausnr"], a["zusatz"]),
          ("Seegeritzer Weg", "202", []))
    a = analysiere_adresse(["Central Plaza GmbH", "Central Plaza GmbH", "Hauptplatz 5",
                            "DE-86971 Peiting"])
    check("adr real 1705916 (Name doppelt)", a["zusatz"], [])
    # Ortsteil hinter der Hausnummer -> an den Ort (Rechnung 1705888).
    a = analysiere_adresse(["Schefferle Konstanze", "Dorf 17 OT Quitzerow", "17111 Kletzin"])
    check("adr real 1705888 (Ortsteil hinter Hausnr)",
          (a["strasse"], a["hausnr"], a["ort"], a["ortsteil"], a["zusatz"], a["hinweise"]),
          ("Dorf", "17", "Kletzin", "OT Quitzerow", [], []))
    a = analysiere_adresse(["A B", "Dorfstr. 3", "17111 Kletzin OT Quitzerow"])
    check("adr Ortsteil hinter dem Ort", (a["ort"], a["ortsteil"]), ("Kletzin", "OT Quitzerow"))
    a = analysiere_adresse(["A B", "Firma X", "OT Quitzerow", "Dorfstr. 3", "17111 Kletzin"])
    check("adr Ortsteil als eigene Zeile", (a["zusatz"], a["ortsteil"]),
          (["Firma X"], "OT Quitzerow"))
    a = analysiere_adresse(["Max Muster", "Hauptstr. 5a, Ortsteil Oberdorf", "12345 Ort"])
    check("adr Ortsteil ausgeschrieben mit Komma",
          (a["strasse"], a["hausnr"], a["ort"], a["ortsteil"]),
          ("Hauptstr.", "5a", "Ort", "Ortsteil Oberdorf"))
    # Hausnummer mit Doppelpunkt statt Leerzeichen angeklebt.
    a = analysiere_adresse(["Jonas Wanker", "Peheimer Str :11", "DE-49699 Lindern"])
    check("adr real 1705571 (Hausnr mit Doppelpunkt angeklebt)",
          (a["strasse"], a["hausnr"], a["hinweise"]), ("Peheimer Str", "11", []))
    # Hausnummer OHNE jeden Trenner angeklebt.
    a = analysiere_adresse(["Bernd Doemer", "Rohrwangstr.3", "DE-73430 AALEN"])
    check("adr real 1705548 (Hausnr ohne Trenner angeklebt)",
          (a["strasse"], a["hausnr"], a["hinweise"]), ("Rohrwangstr.", "3", []))
    a = analysiere_adresse(["Georg Woringer", "Heidelstein str.21", "DE-36043 Fulda"])
    check("adr real 1705551 (Hausnr ohne Trenner angeklebt, mit Leerzeichen im Strassennamen)",
          (a["strasse"], a["hausnr"], a["hinweise"]), ("Heidelstein str.", "21", []))
    a = analysiere_adresse(["X Y", "Hauptstr. 1"])
    check("adr ohne PLZ -> Fehler", bool(a["fehler"]), True)
    a = analysiere_adresse(["X Y", "Hauptstr. 1", "8330 Feldbach"])
    check("adr 4-stellig ohne Land -> AT-Default mit Hinweis, kein Fehler",
          (a["land"], a["fehler"], bool(a["hinweise"])), ("AT", [], True))
    a = analysiere_adresse(["Gegenmuster Johann", "Bad Haller Straße 56",
                            "4595 Waldneukirchen"])
    check("adr real 1705088 (AT ohne Länderzeile)",
          (a["land"], a["plz"], a["ort"], a["fehler"]), ("AT", "4595", "Waldneukirchen", []))
    a = analysiere_adresse(["X Y", "Hauptstr. 1", "123 Ort"])
    check("adr 3-stellig ohne Land -> weiterhin Fehler", bool(a["fehler"]), True)
    a = analysiere_adresse(["Dienstleistungs-GmbH der WG &#34;Kohle Geiseltal&#34;",
                            "Am Stadion 1", "06242 Braunsbedra"])
    check("HTML-Entity/Semikolon bereinigt", ";" in a["name"] or "&#" in a["name"], False)
    check("bereinige Semikolon", bereinige("A; B"), "A, B")
    check("bereinige Formel-Injection =", bereinige("=HYPERLINK(\"x\")"), "'=HYPERLINK(\"x\")")
    check("bereinige Formel-Injection @", bereinige("@SUM(1)"), "'@SUM(1)")
    check("bereinige normaler Name unveraendert", bereinige("Müller GmbH"), "Müller GmbH")
    a = analysiere_adresse(["Christian Muster", "867653498", "Packstation 105",
                            "DE-68307 Mannheim"])
    check("adr real 1705540 (Packstation) -> packstation=True",
          (a["land"], a["plz"], a["ort"], a["packstation"], a["fehler"]),
          ("DE", "68307", "Mannheim", True, []))
    a = analysiere_adresse(["X Y", "Postfach 12", "12345 Ort"])
    check("adr Postfach -> packstation=True", a["packstation"], True)
    # Postnummer bei Packstation/Postfiliale (Ruecksendungen 11/2026)
    def _ps(z):
        a_ = analysiere_adresse(z)
        return (a_["name"], a_["zusatz"][:1], a_["strasse"], a_["hausnr"], bool([f for f in a_["fehler"] if "Postnummer" in f]))
    check("Packstation Standard (Postnummer eigene Zeile)", _ps(["Alex Beispiel", "981454528", "Packstation 158", "DE-90449 Nürnberg"]),
          ("Alex Beispiel", ["981454528"], "Packstation", "158", False))
    check("Packstation OHNE Postnummer (real 1713997) -> Fehler", _ps(["Feldmann Anna", "Packstation201", "40589 Düsseldorf"])[4], True)
    check("Postnummer in der Namenszeile", _ps(["Max Muster 12345678", "Packstation 201", "40589 Düsseldorf"]),
          ("Max Muster", ["12345678"], "Packstation", "201", False))
    check("Postnummer hinter der Packstationsnummer", _ps(["Max Muster", "Packstation 201 12345678", "40589 Düsseldorf"]),
          ("Max Muster", ["12345678"], "Packstation", "201", False))
    check("'Postnummer: ...' als Zusatzzeile", _ps(["Max Muster", "Postnummer: 12345678", "Packstation 201", "40589 Düsseldorf"]),
          ("Max Muster", ["12345678"], "Packstation", "201", False))
    check("Postnummer nicht als erste Zusatzzeile -> nach vorne (Name 2)",
          _ps(["Max Muster", "Firma X GmbH", "12345678", "Packstation 201", "40589 Düsseldorf"])[1], ["12345678"])
    check("Tippfehler 'Postfilliale 510' (real 1715357) -> als Postfiliale erkannt (nie DPD), Fehler ohne Postnummer",
          (lambda a_: (a_["packstation"], a_["hausnr"], any("ohne Postnummer" in f for f in a_["fehler"])))(
              analysiere_adresse(["Max Muster", "Postfilliale 510", "29320 Hermannsburg"])),
          (True, "510", True))
    check("Tippfehler 'Postfilliale' mit Postnummer -> sauber 'Postfiliale'",
          _ps(["Max Muster", "12345678", "Postfilliale 510", "29320 Hermannsburg"])[:4],
          ("Max Muster", ["12345678"], "Postfiliale", "510"))
    check("Tippfehler 'Packstaion 12' mit Postnummer -> 'Packstation'",
          _ps(["Max Muster", "12345678", "Packstaion 12", "29320 Hermannsburg"])[:4],
          ("Max Muster", ["12345678"], "Packstation", "12"))
    check("Postfiliale ohne Postnummer -> Fehler", _ps(["Max Muster", "Postfiliale 511", "40589 Düsseldorf"])[4], True)
    check("Postfach braucht keine Postnummer", _ps(["Max Muster", "Postfach 1234", "40589 Düsseldorf"])[4], False)
    check("Postnummer + Packstation in der Zusatzzeile, Stations-Strasse (real 1707054) -> umgestellt",
          _ps(["Rieberg Nina", "803583883 , Packstation 464", "Müllerstrasse 123", "DE 13349 Berlin"]),
          ("Rieberg Nina", ["803583883"], "Packstation", "464", False))
    check("DHL Postfiliale in der Zusatzzeile ohne Postnummer (real 1707523) -> Postfiliale 479 + Fehler",
          _ps(["Beispiel Manfred", "Dhl Postfiliale 479", "Sundweg 99", "DE 23774 Heiligenhafen"]),
          ("Beispiel Manfred", [], "Postfiliale", "479", True))
    check("Postnummer bei Strassenadresse ohne Station (real Ruecksendung 1713166) -> Fehler, nie DPD",
          (lambda a_: (a_["packstation"], any("keine Packstation-/Filialnummer" in f for f in a_["fehler"])))(
              analysiere_adresse(["Hellmann Jana", "Felix-wankel-straße 18, Post-nr.:", "106512", "69126 Heidelberg"])),
          (True, True))
    check("Kundennummer o.ä. ohne 'Post' bleibt normale Adresse",
          analysiere_adresse(["Max Muster", "Kd-Nr 12345678", "Hauptstr. 5", "12345 Ort"])["fehler"], [])
    def _dhl(z):
        a_ = analysiere_adresse(z)
        return (a_["name"], a_["zusatz"], a_["strasse"], a_["hausnr"], a_["fehler"])
    check("Ruecksendung 1713166 (Etikett): Dhl Packstation 168 + Stations-Strasse in Name 3 -> nur Postnummer + Packstation",
          _dhl(["Hellmann Jana", "Felix-wankel-straße 18, Post-nr.:", "106512", "Dhl Packstation 168", "69126 Heidelberg"])[:4],
          ("Hellmann Jana", ["106512"], "Packstation", "168"))
    check("Packstation mit Firmenzeile: Firma faellt weg (Hinweis)",
          _dhl(["Max Muster", "Firma X GmbH", "12345678", "Packstation 201", "40589 Düsseldorf"])[1:4],
          (["12345678"], "Packstation", "201"))
    check("Abgeschnittene Postnummer (real 1713166, 40-Zeichen-Grenze) -> Fehler",
          any("abgeschnitten" in f for f in analysiere_adresse(
              ["Hellmann Jana", "Felix-wankel-straße 18, Post-nr.:", "106512", "Dhl Packstation 168", "69126 Heidelberg"])["fehler"]),
          True)
    check("Kurze Zeile mit Postnummer (nicht an der Grenze) -> kein Abschneide-Fehler",
          any("abgeschnitten" in f for f in analysiere_adresse(
              ["Max Muster", "Postnr. 1278907", "Postfiliale 475", "DE-51069 Köln"])["fehler"]), False)
    check("Kurzform 'Postn.' (real 1712395) -> Postnummer erkannt, Stations-Strasse weg",
          _dhl(["Ralf Huhn", "Ascherslebener Str. 1", "Packstation 145 ,Postn.1166101950", "DE-06425 Alsleben (saale)"]),
          ("Ralf Huhn", ["1166101950"], "Packstation", "145", []))
    check("Postnummer vor dem Namen (real 1713526)",
          _dhl(["1466861 Karin Muster", "Packstation 458", "80634 München"]),
          ("Karin Muster", ["1466861"], "Packstation", "458", []))
    check("Packstation im Namen", _ps(["Max Muster Packstation 201", "12345678", "Wegstr. 4", "40589 Düsseldorf"]),
          ("Max Muster", ["12345678"], "Packstation", "201", False))
    check("normale Strasse unberuehrt", _ps(["Max Muster 2", "Hauptstr. 5", "40589 Düsseldorf"]),
          ("Max Muster 2", [], "Hauptstr.", "5", False))
    a = analysiere_adresse(["Eva Schmitt", "Jägerwirth 122", "DE-94081 Fürstenzell"])
    check("adr normale Strasse -> packstation=False", a["packstation"], False)

    # Rechnung komplett (wie parse_pdf sie liefert)
    r = {"rnr": "1705050", "datei": "x.pdf", "sendungsgewicht": 0.34,
         "adresse_zeilen": ["Fritz Fox", "Heidelberger Str. 80a", "DE-12435 Berlin"],
         "positionen": [{"kennungen": ["pax1"], "lagerorte": ["Regal 8, E1", "Topseller"]}],
         "zeilen_ok": True, "summe_ok": True, "vollstaendig_ok": True}
    b = bewerte_rechnung(r)
    check("Rechnung 1705050", (b["carrier"], b["status"], b["ausland"]), (DHL, "ok", False))
    r2 = dict(r, positionen=[{"kennungen": [], "lagerorte": ["wapo"]}], sendungsgewicht=0.4)
    check("Wapo nur als Lagerort", bewerte_rechnung(r2)["carrier"], DPD)
    r3 = dict(r, positionen=[{"kennungen": [], "lagerorte": ["Pax1"]}])
    check("Pax1 als Lagerort-Wert verschluckt", bewerte_rechnung(r3)["carrier"], DHL)
    r4 = dict(r, kdnr="674982", positionen=[{"kennungen": ["wapo"], "lagerorte": []}],
              sendungsgewicht=0.5)
    b4 = bewerte_rechnung(r4)
    check("DPD mit Kundennummer -> ok, kdnr durchgereicht",
          (b4["status"], b4["kdnr"]), ("ok", "674982"))
    r5 = dict(r4, kdnr="")
    b5 = bewerte_rechnung(r5)
    check("DPD ohne Kundennummer -> warn, kdnr leer", (b5["status"], b5["kdnr"]), ("warn", ""))

    r6 = {"rnr": "1705540", "datei": "x.pdf", "sendungsgewicht": 0.2512,
          "adresse_zeilen": ["Christian Muster", "867653498", "Packstation 105",
                             "DE-68307 Mannheim"],
          "positionen": [{"kennungen": ["wapo"], "lagerorte": ["Regal 8, E0"]}],
          "zeilen_ok": True, "summe_ok": True, "vollstaendig_ok": True}
    b6 = bewerte_rechnung(r6)
    check("Rechnung 1705540 (Packstation) -> DHL statt DPD, seit 12-10a ohne Pruefhinweis (ok)",
          (b6["carrier"], b6["status"]), (DHL, "ok"))
    check("Rechnung 1705540 -> automatisch DHL Kleinpaket, kein Umstell-Hinweis mehr (2026-11-16)",
          (b6["kleinpaket"], KLEINPAKET_HINWEIS in b6["hinweise"], "Kleinpaket" in b6["grund"]), (True, False, True))

    # --- Packstation/Postfiliale im Inland bis 1 kg ohne Pax1 -> automatisch DHL Kleinpaket (Matthias 2026-11-16) ---
    def _ps(kenn_, g_, gp_, zeilen_=None):
        return bewerte_rechnung({"rnr": "1799991", "datei": "x.pdf", "sendungsgewicht": g_,
                                 "adresse_zeilen": zeilen_ or ["A B", "123456789", "Packstation 105", "DE-68307 Mannheim"],
                                 "positionen": [{"art": "X1", "bez": "Artikel", "menge": 1, "ep": gp_, "gp": gp_,
                                                 "kennungen": [kenn_], "lagerorte": []}],
                                 "zeilen_ok": True, "summe_ok": True, "vollstaendig_ok": True})
    b_k = _ps("wapo", 0.4, 12.0)
    check("Packstation Wapo 0,4 kg 12 EUR -> DHL Kleinpaket, seit 12-10a ohne Pruefhinweis (ok)",
          (b_k["carrier"], b_k["kleinpaket"], KLEINPAKET_HINWEIS in b_k["hinweise"],
           any("bitte manuell prüfen" in h for h in b_k["hinweise"]), b_k["status"]), (DHL, True, False, False, "ok"))
    check("Packstation Wapo 1,0 kg (Grenze inklusive) -> Kleinpaket", _ps("wapo", 1.0, 12.0)["kleinpaket"], True)
    b_g = _ps("wapo", 1.2, 12.0)
    check("Packstation Wapo 1,2 kg -> DHL-Paket, kein Kleinpaket", (b_g["carrier"], b_g["kleinpaket"]), (DHL, False))
    b_p = _ps("pax1", 0.4, 12.0)
    check("Packstation Pax1 0,4 kg -> DHL-Paket (Pax1 = Paket-Pflicht)", (b_p["carrier"], b_p["kleinpaket"]), (DHL, False))
    b_w = _ps("wapo", 0.4, 60.0)
    check("Packstation Wapo 0,4 kg 60 EUR -> kein Auto-Kleinpaket, Umstell-Hinweis bleibt (Versicherung)",
          (b_w["carrier"], b_w["kleinpaket"], KLEINPAKET_HINWEIS in b_w["hinweise"]), (DHL, False, True))
    b_b = _ps("pox1", 0.25, 8.0)
    check("Packstation Pox1 (Grossbrief) 0,25 kg -> seit 02c Post Grossbrief", (b_b["carrier"], b_b["kleinpaket"]),
          (GROSSBRIEF, False))
    b_bf = _ps("pox1", 0.25, 8.0, ["A B", "12345678", "Postfiliale 511", "DE-26188 Edewecht"])
    check("Postfiliale Pox1 (Grossbrief) 0,25 kg -> DHL Kleinpaket", (b_bf["carrier"], b_bf["kleinpaket"]), (DHL, True))
    b_f = _ps("wapo", 0.3, 9.0, ["A B", "Postfiliale 511", "DE-26188 Edewecht"])
    check("Postfiliale Wapo 0,3 kg -> DHL Kleinpaket", (b_f["carrier"], b_f["kleinpaket"]), (DHL, True))
    b_n = _ps("wapo", 0.4, 12.0, ["A B", "Hauptstr. 5", "DE-68307 Mannheim"])
    check("normale Adresse Wapo 0,4 kg -> bleibt DPD, kein Kleinpaket", (b_n["carrier"], b_n["kleinpaket"]), (DPD, False))

    # --- "<N>-je-Paket" automatische Paketaufteilung (2026-09-23, mit
    # Matthias abgestimmt: Doppelpack-Artikel IMMER einzeln, Kartons-Artikel
    # zu mehreren buendelbar, aber gleichmaessig statt gierig aufgeteilt) ---
    def _pos(art, menge, je_paket=None, fach=None, bez="Artikel"):
        return {"art": art, "bez": bez, "menge": menge, "kennungen": ["pax1"],
                "lagerorte": [], "fach": fach, "je_paket": je_paket}

    r_doppelpack = {"rnr": "1700900", "datei": "x.pdf", "sendungsgewicht": 40.0,
                    "adresse_zeilen": ["A B", "Weg 1", "12345 Ort"],
                    "positionen": [_pos("DP1", 1.0, je_paket=1, fach=2, bez="Schwerer Doppelpack")],
                    "zeilen_ok": True, "summe_ok": True, "vollstaendig_ok": True}
    b_dp = bewerte_rechnung(r_doppelpack)
    check("Doppelpack (1-je-Paket, 2-Fach-Artikel) -> automatisch 2 Pakete",
          b_dp.get("pakete"), [20.0, 20.0])
    check("Doppelpack -> kein Uebergewichts-Fehler mehr (jedes Paket 20 kg)",
          b_dp["fehler"], [])
    check("Doppelpack -> Grund nennt die Aufteilung", "je-Paket" in b_dp["grund"], True)

    # Kartons-Artikel, "3-je-Paket": 4 Kartons -> 2+2 (nicht 3+1), auch wenn
    # das Gesamtgewicht (hier klein) gar keinen Fehler ausgeloest haette.
    r_4kartons = {"rnr": "1700901", "datei": "x.pdf", "sendungsgewicht": 8.0,
                 "adresse_zeilen": ["A B", "Weg 1", "12345 Ort"],
                 "positionen": [_pos("KA1", 4.0, je_paket=3, bez="Karton-Artikel")],
                 "zeilen_ok": True, "summe_ok": True, "vollstaendig_ok": True}
    # sendungsgewicht=8,0 kg / 4 Kartons = 2,0 kg/Karton -> Stueckzahlen [2,2]
    # (gleichmaessig, NICHT [3,1]) -> Paketgewichte je 2x2,0 kg = [4.0, 4.0]
    # Real Rg 1714519: 3 x BP-TILL-48 ("48 Packungen (2 Kartons)", 48-Fach) mit "72-je-Paket", 40,2 kg
    r_till = {"rnr": "1714519", "datei": "x.pdf", "sendungsgewicht": 40.2,
              "adresse_zeilen": ["A B", "Weg 1", "12345 Ort"],
              "positionen": [{"art": "BP-TILL-48", "bez": "TILL 48 Packungen (2 Kartons)", "menge": 3.0, "gp": 284.97,
                              "kennungen": ["pax1"], "lagerorte": [], "fach": 48, "je_paket": 72}],
              "zeilen_ok": True, "summe_ok": True, "vollstaendig_ok": True}
    b_till = bewerte_rechnung(r_till)
    check("72-je-Paket bei 48-Fach (Schuber aus 2 Kartons): 2 Pakete mit je 3 Kartons (20,1 kg)",
          ([round(g, 1) for g in b_till["pakete"] or []], b_till["fehler"]), ([20.1, 20.1], []))
    r_till2 = dict(r_till, sendungsgewicht=26.8,
                   positionen=[dict(r_till["positionen"][0], menge=2.0, gp=189.98)])
    check("72-je-Paket bei 48-Fach, 4 Kartons: 2+2 Kartons", [round(g, 1) for g in bewerte_rechnung(r_till2)["pakete"] or []],
          [13.4, 13.4])
    check("Vielfaches (96-je-Paket bei 48-Fach) bleibt in ganzen Schubern: 3 Schuber -> 2+1",
          [round(g, 1) for g in bewerte_rechnung(dict(r_till, positionen=[dict(r_till["positionen"][0], je_paket=96)]))["pakete"] or []],
          [26.8, 13.4])
    check("4 Kartons bei 3-je-Paket -> 2+2 Stueck (gleichmaessig, nicht 3+1)",
          bewerte_rechnung(r_4kartons)["pakete"], [4.0, 4.0])

    r_6kartons = dict(r_4kartons, rnr="1700902",
                      positionen=[_pos("KA1", 6.0, je_paket=3, bez="Karton-Artikel")],
                      sendungsgewicht=12.0)
    # 12,0 kg / 6 Kartons = 2,0 kg/Karton, Stueckzahlen [3,3] -> [6.0, 6.0]
    check("6 Kartons bei 3-je-Paket -> 3+3 Stueck", bewerte_rechnung(r_6kartons)["pakete"],
          [6.0, 6.0])

    r_5kartons = dict(r_4kartons, rnr="1700903",
                      positionen=[_pos("KA1", 5.0, je_paket=3, bez="Karton-Artikel")],
                      sendungsgewicht=10.0)
    # 10,0 kg / 5 Kartons = 2,0 kg/Karton, Stueckzahlen [3,2] -> [6.0, 4.0]
    check("5 Kartons bei 3-je-Paket -> 3+2 Stueck", bewerte_rechnung(r_5kartons)["pakete"],
          [6.0, 4.0])

    r_3kartons = dict(r_4kartons, rnr="1700904",
                      positionen=[_pos("KA1", 3.0, je_paket=3, bez="Karton-Artikel")],
                      sendungsgewicht=6.0)
    check("3 Kartons bei 3-je-Paket -> passt in 1 Paket, keine Aufteilung",
          bewerte_rechnung(r_3kartons)["pakete"], None)

    # Kombination Fach-Artikel + je-Paket (Brennpasten-Beispiel, mit Matthias
    # verifiziert 2026-09-23: 1 Karton = 24-Fach-Artikel, 3 Kartons pro Paket
    # buendelbar -> "72-je-Paket"). Wichtig: bei 5 bestellten Kartons MUSS in
    # ganzen Kartons (3+2) verteilt werden, NICHT in effektiven Einzelstuecken
    # (das ergaebe rechnerisch 2,5+2,5 Kartons - physisch nicht packbar; das
    # war ein Bug in der ersten Fassung dieser Funktion).
    r_brennpaste = {"rnr": "1700907", "datei": "x.pdf", "sendungsgewicht": 50.0,
                    "adresse_zeilen": ["A B", "Weg 1", "12345 Ort"],
                    "positionen": [_pos("BP24", 5.0, je_paket=72, fach=24, bez="Brennpaste 24er")],
                    "zeilen_ok": True, "summe_ok": True, "vollstaendig_ok": True}
    # 50,0 kg / 120 Stueck = 0,41(6) kg/Stueck; Kartons [3,2] -> [72,48] Stueck
    # -> Paketgewichte [30.0, 20.0] (3/5 bzw. 2/5 von 50 kg, ganze Kartons)
    check("5 Kartons Brennpaste (24-Fach-Artikel) bei 72-je-Paket -> 3+2 Kartons",
          bewerte_rechnung(r_brennpaste)["pakete"], [30.0, 20.0])

    r_brennpaste_3 = dict(r_brennpaste, rnr="1700908",
                          positionen=[_pos("BP24", 3.0, je_paket=72, fach=24, bez="Brennpaste 24er")],
                          sendungsgewicht=30.0)
    check("3 Kartons Brennpaste bei 72-je-Paket -> passt genau in 1 Paket",
          bewerte_rechnung(r_brennpaste_3)["pakete"], None)

    # Derselbe Artikel auf ZWEI Positionen (real: Rechnung 1705779, 2x
    # "cc1407/56" 56-Fach-Artikel/84-je-Paket je Menge 1, 39,8 kg) ->
    # Mengen addieren: 2 Kartons, je Paket 1 ganzer Karton -> 2 Pakete.
    r_zwei_pos = dict(r_brennpaste, rnr="1705779", sendungsgewicht=39.8,
                      positionen=[_pos("cc1407/56", 1.0, je_paket=84, fach=56),
                                  _pos("cc1407/56", 1.0, je_paket=84, fach=56)])
    b_zp = bewerte_rechnung(r_zwei_pos)
    check("real 1705779: gleicher Artikel auf 2 Positionen -> 2 Pakete a 19,9 kg",
          (b_zp["pakete"], b_zp["fehler"]), ([19.9, 19.9], []))
    r_zwei_versch = dict(r_zwei_pos, rnr="1700909",
                         positionen=[_pos("cc1407/56", 1.0, je_paket=84, fach=56),
                                     _pos("cc1407/28", 1.0, je_paket=84, fach=28)])
    check("verschiedene je-Paket-Artikel -> weiterhin keine Auto-Aufteilung",
          bewerte_rechnung(r_zwei_versch)["pakete"], None)

    # Mischbestellung (Einzelversand-Artikel + weiterer echter Artikel) -> KEINE
    # automatische Aufteilung, da sich das Gesamtgewicht nicht zuverlaessig
    # zuordnen laesst.
    r_misch = {"rnr": "1700905", "datei": "x.pdf", "sendungsgewicht": 45.0,
              "adresse_zeilen": ["A B", "Weg 1", "12345 Ort"],
              "positionen": [_pos("DP1", 1.0, je_paket=1, fach=2, bez="Doppelpack"),
                            _pos("K2", 1.0, bez="Kleinteil")],
              "zeilen_ok": True, "summe_ok": True, "vollstaendig_ok": True}
    b_misch = bewerte_rechnung(r_misch)
    check("Mischbestellung mit je-Paket-Artikel -> KEINE Auto-Aufteilung",
          b_misch.get("pakete"), None)
    check("Mischbestellung -> bleibt reeller Uebergewichts-Fehler (45 kg > 31,5 kg)",
          bool(b_misch["fehler"]), True)

    # Selbst aufgeteilt noch zu schwer fuer DHL -> keine automatische Loesung,
    # bleibt Fehler (echter Speditionsfall).
    r_zuschwer = {"rnr": "1700906", "datei": "x.pdf", "sendungsgewicht": 100.0,
                 "adresse_zeilen": ["A B", "Weg 1", "12345 Ort"],
                 "positionen": [_pos("DP1", 1.0, je_paket=1, fach=2, bez="Riesending")],
                 "zeilen_ok": True, "summe_ok": True, "vollstaendig_ok": True}
    b_zuschwer = bewerte_rechnung(r_zuschwer)
    check("Auch aufgeteilt (50+50 kg) noch ueber DHL-Maximalgewicht -> Fehler bleibt",
          (b_zuschwer.get("pakete"), bool(b_zuschwer["fehler"])), (None, True))

    # Adresse bearbeiten (Dashboard-Dialog): Klassiker = Kunde hat die
    # Hausnummer vergessen, Matthias fragt nach und traegt sie nach.
    a0 = analysiere_adresse(["Anna Test", "Wiesenweg", "12345 Musterstadt"])
    check("Adresse ohne Hausnummer -> Hinweis", any("Keine Hausnummer" in h for h in a0["hinweise"]), True)
    zl = adresse_zeilen_aus_feldern("Anna Test", [], "Wiesenweg", "4", "", "12345", "Musterstadt", "DE")
    a1 = analysiere_adresse(zl)
    check("Nachgetragene Hausnummer -> sauber ausgewertet",
          (a1["strasse"], a1["hausnr"], a1["plz"], a1["ort"], a1["land"], a1["fehler"], a1["hinweise"]),
          ("Wiesenweg", "4", "12345", "Musterstadt", "DE", [], []))
    zl = adresse_zeilen_aus_feldern("Hans X", ["Firma Y"], "Dorf", "17", "Quitzerow", "17111", "Kletzin", "")
    a2 = analysiere_adresse(zl)
    check("Zusatz + Ortsteil + leeres Land (5-stellig -> DE)",
          (a2["zusatz"], a2["ortsteil"], a2["ort"], a2["land"], a2["fehler"]),
          (["Firma Y"], "OT Quitzerow", "Kletzin", "DE", []))
    zl = adresse_zeilen_aus_feldern("Karl N", [], "Ring", "36/6", "", "9991", "Kals", "at")
    a3 = analysiere_adresse(zl)
    check("Land klein geschrieben (at) -> AT", (a3["land"], a3["plz"], a3["hausnr"], a3["fehler"]),
          ("AT", "9991", "36/6", []))
    zl = adresse_zeilen_aus_feldern("A B", [], "Weg", "1", "", "1234", "Ort", "DE")
    check("Falsche PLZ-Laenge fuer DE -> weiterhin Fehler",
          bool(analysiere_adresse(zl)["fehler"]), True)
    r_edit = {"rnr": "1700950", "datei": "x.pdf", "sendungsgewicht": 3.0,
              "adresse_zeilen": ["Anna Test", "Wiesenweg", "12345 Musterstadt"],
              "positionen": [_pos("A1", 1.0)], "zeilen_ok": True, "summe_ok": True,
              "vollstaendig_ok": True}
    check("Vor Korrektur: Hinweis (warn)", bewerte_rechnung(r_edit)["status"], "warn")
    b_edit2 = bewerte_rechnung(dict(r_edit, adresse_zeilen=adresse_zeilen_aus_feldern(
        "Anna Test", [], "Wiesenweg", "4", "", "12345", "Musterstadt", "DE")))
    check("Nach Korrektur: ok, DHL", (b_edit2["status"], b_edit2["carrier"]), ("ok", DHL))

    # Versicherungsgrenze: ab 50 EUR Warenwert immer DHL (Matthias 2026-09-28,
    # real 1706171: Wapo 0,66 kg, 69 EUR -> DHL statt DPD)
    def _wv(kennung, gewicht, wert, land_zeilen=("A B", "Weg 1", "12345 Ort")):
        pos = _pos("A1", 1.0)
        pos["kennungen"] = kennung
        pos["gp"] = wert
        ver = {"art": "660", "bez": "Versandkosten", "menge": 1.0, "kennungen": [],
               "lagerorte": [], "gp": 2.9}
        return bewerte_rechnung({"rnr": "1700980", "datei": "x.pdf", "sendungsgewicht": gewicht,
                                 "adresse_zeilen": list(land_zeilen), "positionen": [pos, ver],
                                 "zeilen_ok": True, "summe_ok": True, "vollstaendig_ok": True})
    check("Warenwert 69 EUR, wapo 0,66 kg -> DHL statt DPD", _wv(["wapo"], 0.66, 69.0)["carrier"], DHL)
    check("Warenwert 69 EUR -> Grund nennt die Versicherung", "versichert" in _wv(["wapo"], 0.66, 69.0)["grund"], True)
    check("Warenwert genau 50,00 EUR -> DHL (ab 50)", _wv(["wapo"], 0.66, 50.0)["carrier"], DHL)
    check("Warenwert 49,99 EUR -> weiter DPD", _wv(["wapo"], 0.66, 49.99)["carrier"], DPD)
    check("Warenwert 49 EUR, pox1 0,18 kg -> weiter Grossbrief", _wv(["pox1"], 0.18, 49.0)["carrier"], GROSSBRIEF)
    check("Brx1 Brief mit 60 EUR -> DHL", _wv(["brx1"], 0.03, 60.0)["carrier"], DHL)
    check("Warenwert zaehlt OHNE Versandkosten (45 EUR + 2,90 Versand -> weiter DPD)",
          _wv(["wapo"], 0.66, 45.0)["carrier"], DPD)
    check("Ausland: Grossbrief-Ware 60 EUR -> DHL",
          _wv(["pox1"], 0.3, 60.0, ("A B", "Weg 1", "AT-8330 Feldbach"))["carrier"], DHL)
    check("pax1 bleibt DHL (kein doppelter Grund-Zusatz)", "versichert" in _wv(["pax1"], 3.0, 80.0)["grund"], False)
    b_unl = _wv(["wapo"], 0.66, None)
    check("Warenpreis nicht lesbar -> Carrier bleibt, Hinweis fuer Handpruefung",
          (b_unl["carrier"], any("Warenwert nicht lesbar" in h for h in b_unl["hinweise"])), (DPD, True))

    # Versand doppelt auf der Rechnung (eBay, 2 Artikel)
    def _vd(*versand_zeilen):
        pos = _pos("A1", 1.0)
        pos["gp"] = 20.0
        return bewerte_rechnung({"rnr": "1700960", "datei": "x.pdf", "sendungsgewicht": 0.5,
                                 "adresse_zeilen": ["A B", "Weg 1", "12345 Ort"],
                                 "positionen": [pos] + list(versand_zeilen),
                                 "zeilen_ok": True, "summe_ok": True, "vollstaendig_ok": True})
    v1 = {"art": "660", "bez": "Versandkosten", "menge": 1.0, "gp": 2.9, "kennungen": [], "lagerorte": []}
    v_blank = {"art": "", "bez": "", "menge": 1.0, "gp": 2.9, "kennungen": [], "lagerorte": []}
    check("Versand 1x -> kein Hinweis", any("Versandkosten" in h for h in _vd(v1)["hinweise"]), False)
    check("Versand 1x als leere Zeile -> kein Hinweis", any("Versandkosten" in h for h in _vd(v_blank)["hinweise"]), False)
    b_v2 = _vd(v1, dict(v1))
    check("Versand 2x (2 Zeilen) -> Hinweis, Status warn",
          (any("Versandkosten 2x" in h for h in b_v2["hinweise"]), b_v2["status"]), (True, "warn"))
    check("Versand 2x (Mischform 660 + leere Zeile) -> Hinweis",
          any("Versandkosten 2x" in h for h in _vd(v1, v_blank)["hinweise"]), True)
    check("Versand 1 Zeile mit Menge 2 -> Hinweis",
          any("Versandkosten 2x" in h for h in _vd(dict(v1, menge=2.0))["hinweise"]), True)
    check("Versandzeile ohne Betrag zaehlt nicht", any("Versandkosten" in h for h in _vd(v1, dict(v1, gp=None))["hinweise"]), False)

    # Rechnungspruefung mit Details (Hinweistext)
    r_pr = {"rnr": "1700970", "datei": "x.pdf", "sendungsgewicht": 0.5,
            "adresse_zeilen": ["A B", "Weg 1", "12345 Ort"],
            "positionen": [dict(_pos("A1", 2.0), ep=10.0, gp=21.0),
                           {"art": "", "bez": "", "menge": 1.0, "ep": None, "gp": None,
                            "kennungen": [], "lagerorte": []}],
            "zeilen_ok": False, "summe_ok": False, "vollstaendig_ok": False,
            "summe": 21.0, "total": 23.5, "unvollstaendig": ["? (Betrag)"]}
    b_pr = bewerte_rechnung(r_pr)
    pruef = [h for h in b_pr["hinweise"] if h.startswith("Rechnungsprüfung")]
    check("Rechnungspruefung: Hinweis mit Details (Zeile/Summe/unvollstaendig)",
          (len(pruef) == 1, "A1 (2 × 10,00 ≠ 21,00)" in pruef[0],
           "Positionssumme 21,00 ≠ Rechnungsbetrag 23,50" in pruef[0], "? (Betrag)" in pruef[0]),
          (True, True, True, True))
    # Toleranz muss exakt packliste.CENT (0,005) entsprechen - eine Abweichung
    # von 0,007 liegt UNTER der alten (versehentlich zu laxen) 0,011-Toleranz,
    # aber UEBER 0,005, und muss deshalb weiterhin als "falsch" benannt werden
    # (sonst nur "Zeile rechnet nicht auf: ?" ohne den betroffenen Artikel).
    r_pr2 = dict(r_pr, positionen=[dict(_pos("A2", 1.0), ep=10.0, gp=10.007)],
                zeilen_ok=False, summe_ok=True, vollstaendig_ok=True)
    pruef2 = [h for h in bewerte_rechnung(r_pr2)["hinweise"] if h.startswith("Rechnungsprüfung")]
    check("Rechnungspruefung: 0,007-Abweichung wird weiterhin benannt (Toleranz = packliste.CENT)",
          (len(pruef2) == 1, "A2" in pruef2[0], "?" == pruef2[0].split(": ")[1] if pruef2 else True),
          (True, True, False))

    r_ok = dict(r_pr, zeilen_ok=True, summe_ok=True, vollstaendig_ok=True)
    check("Rechnungspruefung bestanden -> kein Hinweis",
          [h for h in bewerte_rechnung(r_ok)["hinweise"] if h.startswith("Rechnungsprüfung")], [])

    # DHL-Kleinpaket Ausland (Regel von Matthias 2026-09-25)
    def _kp(kennung, gewicht, wert, land_zeilen=("A B", "Weg 1", "AT-8330 Feldbach"),
            art_gp=None):
        pos = _pos("A1", 1.0)
        pos["kennungen"] = kennung
        pos["gp"] = wert
        pos_ver = {"art": "660", "bez": "Versandkosten", "menge": 1.0, "kennungen": [],
                   "lagerorte": [], "gp": 12.5}
        return bewerte_rechnung({"rnr": "1700990", "datei": "x.pdf", "sendungsgewicht": gewicht,
                                 "adresse_zeilen": list(land_zeilen), "positionen": [pos, pos_ver],
                                 "zeilen_ok": True, "summe_ok": True, "vollstaendig_ok": True})
    check("Kleinpaket: AT, pox1, 0,8 kg, 45 EUR -> Kleinpaket (DHL)",
          (_kp(["pox1"], 0.8, 45.0)["carrier"], _kp(["pox1"], 0.8, 45.0)["kleinpaket"]), (DHL, True))
    check("Kleinpaket: Grenze 0,6 kg inklusive", _kp(["pox1"], 0.6, 45.0)["kleinpaket"], True)
    check("Kleinpaket: Grenze 1,0 kg inklusive", _kp(["pox1"], 1.0, 45.0)["kleinpaket"], True)
    check("Kleinpaket: Pox1 0,59 kg -> nein (unter der Untergrenze)", _kp(["pox1"], 0.59, 45.0)["kleinpaket"], False)
    check("Kleinpaket: Pox1 1,05 kg -> nein (ueber der Obergrenze)", _kp(["pox1"], 1.05, 45.0)["kleinpaket"], False)
    check("Kleinpaket: Pox1 Warenwert genau 40 EUR -> nein (strikt darueber)",
          _kp(["pox1"], 0.8, 40.0)["kleinpaket"], False)
    check("Kleinpaket: Pox1 Warenwert 40,01 EUR -> ja", _kp(["pox1"], 0.8, 40.01)["kleinpaket"], True)
    check("Kleinpaket: Pox1 Warenwert zaehlt OHNE Versandkosten (30 EUR + 12,50 Versand -> nein)",
          _kp(["pox1"], 0.8, 30.0)["kleinpaket"], False)
    check("Kleinpaket: Pox1 Warenwert unbekannt (Preis fehlt) -> nein", _kp(["pox1"], 0.8, None)["kleinpaket"], False)
    check("Kleinpaket: mit Pax1 -> nein (Paket-Pflicht)", _kp(["pax1", "wapo"], 0.8, 45.0)["kleinpaket"], False)
    check("Kleinpaket: nur Brx1 -> nein", _kp(["brx1"], 0.8, 45.0)["kleinpaket"], False)
    check("Kleinpaket: Inland -> nein (auch DHL-Packstation)",
          _kp(["pox1"], 0.8, 45.0, ("A B", "Weg 1", "12345 Ort"))["kleinpaket"], False)
    for nicht_eu, zeile in (("CH", "CH-8001 Zuerich"), ("GB", "GB-SW1A 1AA London"),
                            ("NO", "NO-0150 Oslo"), ("LI", "LI-9490 Vaduz")):
        check("Kleinpaket: %s (kein EU-Land) -> nein" % nicht_eu,
              _kp(["pox1"], 0.8, 45.0, ("A B", "Weg 1", zeile))["kleinpaket"], False)
    check("Kleinpaket: NL (EU) -> ja",
          _kp(["pox1"], 0.8, 45.0, ("A B", "Weg 1", "NL-1012 Amsterdam"))["kleinpaket"], True)
    check("Kleinpaket: Grund nennt Kleinpaket", "Kleinpaket" in _kp(["pox1"], 0.8, 45.0)["grund"], True)

    # Wapo Ausland unter 1,1 kg -> IMMER Kleinpaket, OHNE Warenwert-Pruefung und
    # OHNE Untergrenze (Matthias 2026-09-29, real Rechnung 1706545: Wapo,
    # Oesterreich, 0,5 kg, Warenwert nur 17,50 EUR - waere nach der reinen
    # Warenwert-Regel oben NICHT Kleinpaket geworden, muss es laut Matthias aber
    # sein, weil Wapo im Inland bei diesem Gewicht ohnehin immer DPD waere).
    check("Kleinpaket: real 1706545 (wapo, AT, 0,5 kg, 17,50 EUR) -> Kleinpaket",
          _kp(["wapo"], 0.5, 17.5)["kleinpaket"], True)
    check("Kleinpaket: wapo sehr leicht (0,05 kg) -> ja (keine Untergrenze)",
          _kp(["wapo"], 0.05, 5.0)["kleinpaket"], True)
    check("Kleinpaket: wapo knapp unter 1,1 kg (1,09 kg) -> ja",
          _kp(["wapo"], 1.09, 5.0)["kleinpaket"], True)
    check("Kleinpaket: wapo genau 1,1 kg -> nein (Grenze gehoert zur hoeheren Klasse)",
          _kp(["wapo"], 1.1, 45.0)["kleinpaket"], False)
    check("Kleinpaket: wapo 1,15 kg -> nein", _kp(["wapo"], 1.15, 45.0)["kleinpaket"], False)
    check("Kleinpaket: wapo Warenwert unbekannt (Preis fehlt) -> trotzdem ja",
          _kp(["wapo"], 0.5, None)["kleinpaket"], True)
    check("Kleinpaket: wapo Inland (DE) -> nein (bleibt normale DPD-Sendung)",
          _kp(["wapo"], 0.5, 17.5, ("A B", "Weg 1", "12345 Ort"))["kleinpaket"], False)
    check("Kleinpaket: wapo+pax1 unter 1,1 kg -> nein (Paket-Pflicht)",
          _kp(["pax1", "wapo"], 0.5, 17.5)["kleinpaket"], False)

    # DPD-Inselzuschlag (2026-10-19): Inseln aus der DPD-Liste nie per DPD; bis 1 kg DHL-Kleinpaket
    def _insel(kennung, gewicht, wert, plz_zeile="25980 Sylt"):
        return _kp(kennung, gewicht, wert, ("A B", "Weg 1", plz_zeile))
    for plz_, ort_ in (("25980", "Sylt"), ("26757", "Borkum"), ("27498", "Helgoland"), ("25938", "Wyk auf Föhr"),
                       ("26548", "Norderney"), ("18565", "Kloster"), ("25946", "Nebel")):
        check("Insel %s %s: wapo 0,5 kg -> DHL Kleinpaket (statt DPD)" % (plz_, ort_),
              (lambda b_: (b_["carrier"], b_["kleinpaket"]))(_insel(["wapo"], 0.5, 17.5, "%s %s" % (plz_, ort_))),
              (DHL, True))
    b_i = _insel(["wapo"], 0.5, 17.5)
    check("Insel: Grund nennt Inselzuschlag und Kleinpaket",
          ("Inselzuschlag" in b_i["grund"], "Kleinpaket" in b_i["grund"], b_i["status"]), (True, True, "ok"))
    check("Insel: genau 1,0 kg -> Kleinpaket", _insel(["wapo"], 1.0, 17.5)["kleinpaket"], True)
    check("Insel: 1,05 kg -> DHL Paket (kein Kleinpaket)",
          (lambda b_: (b_["carrier"], b_["kleinpaket"]))(_insel(["wapo"], 1.05, 17.5)), (DHL, False))
    check("Insel: 2 kg -> DHL Paket", (lambda b_: (b_["carrier"], b_["kleinpaket"]))(_insel(["wapo"], 2.0, 17.5)), (DHL, False))
    check("Insel: Warenwert 60 EUR -> DHL Paket (versichert, kein Kleinpaket)",
          (lambda b_: (b_["carrier"], b_["kleinpaket"]))(_insel(["wapo"], 0.5, 60.0)), (DHL, False))
    check("Insel: Pax1 -> DHL Paket", (lambda b_: (b_["carrier"], b_["kleinpaket"]))(_insel(["pax1", "wapo"], 0.5, 17.5)), (DHL, False))
    check("Insel: Pox1 0,3 kg bleibt Post Grossbrief (kein DPD betroffen)",
          (lambda b_: (b_["carrier"], b_["kleinpaket"]))(_insel(["pox1"], 0.3, 17.5)), (GROSSBRIEF, False))
    check("Insel: Pox1 0,8 kg (waere DPD) -> DHL Kleinpaket",
          (lambda b_: (b_["carrier"], b_["kleinpaket"]))(_insel(["pox1"], 0.8, 17.5)), (DHL, True))
    check("Festland 25920 (nicht auf der Liste): wapo 0,5 kg bleibt DPD",
          (lambda b_: (b_["carrier"], b_["kleinpaket"]))(_insel(["wapo"], 0.5, 17.5, "25920 Risum")), (DPD, False))
    check("Rügen 18528 / Usedom 17419 / Fehmarn 23769 (Bruecke, nicht auf DPD-Liste) bleiben DPD",
          [_insel(["wapo"], 0.5, 17.5, z)["carrier"] for z in ("18528 Bergen", "17419 Ahlbeck", "23769 Fehmarn")],
          [DPD, DPD, DPD])
    # Ort in eigener Zeile nach "DE 92237" (Lieferadresse im neuen Amicron-Format, real 1709625/1709769)
    a_o = analysiere_adresse(["HEISE ISOLDE", "VILLENSTR. 6A", "DE 92237", "SULZBACH-ROSENBERG"])
    check("Ort in eigener Zeile (1709625): Ort/PLZ/Land/Fehler/Hinweise",
          (a_o["ort"], a_o["plz"], a_o["land"], a_o["fehler"], a_o["hinweise"], a_o["strasse"], a_o["hausnr"]),
          ("SULZBACH-ROSENBERG", "92237", "DE", [], [], "VILLENSTR.", "6A"))
    a_o2 = analysiere_adresse(["Holzhoefer August", "Junkerweg 1", "DE 53809", "Ruppichteroth-Hambuchen"])
    check("Ort in eigener Zeile (1709769)", (a_o2["ort"], a_o2["fehler"], a_o2["hinweise"]),
          ("Ruppichteroth-Hambuchen", [], []))
    a_o3 = analysiere_adresse(["Max Muster", "Weg 1", "DE 12345", "Bad", "Frankenhausen"])
    check("Ort in eigener Zeile + umbrochener Ortsname", a_o3["ort"], "Bad Frankenhausen")
    a_o4 = analysiere_adresse(["Max Muster", "Weg 1", "12345", "Deutschland"])
    check("PLZ allein + nur Laenderzeile -> weiterhin Ort fehlt", a_o4["fehler"], ["Ort fehlt"])
    a_o5 = analysiere_adresse(["Max Muster", "Weg 1", "DE 12345", "Musterstadt", "Deutschland"])
    check("Ort in eigener Zeile + Laenderzeile danach", (a_o5["ort"], a_o5["land"], a_o5["fehler"]),
          ("Musterstadt", "DE", []))
    check("ist_dpd_insel: Grenzen", (ist_dpd_insel("25929"), ist_dpd_insel("25933"), ist_dpd_insel("25934"),
                                     ist_dpd_insel(""), ist_dpd_insel(None)), (True, True, False, False, False))

    if n_fail:
        print("SELBSTTEST FEHLGESCHLAGEN (%d von %d):" % (len(n_fail), n_ok + len(n_fail)))
        for f in n_fail:
            print("  -", f)
        return False
    print("Selbsttest OK (%d Prüfungen)" % n_ok)
    return True


if __name__ == "__main__":
    import sys
    sys.exit(0 if selftest() else 1)
