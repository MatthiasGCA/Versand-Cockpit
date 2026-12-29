# -*- coding: utf-8 -*-
"""
carrier_dashboard.py - Carrier-Dashboard
============================================================================
Liest alle Rechnungs-PDFs eines Pool-Ordners, ordnet jede Bestellung einem
Versanddienstleister zu (DHL / DPD / Deutsche Post Brief / Grossbrief, je
Inland und Ausland) und zeigt das Ergebnis samt allen Fehlern an. Erst nach
einem zweiten, manuellen Schritt werden Pickliste, Bruecken-CSVs und
Carrier-CSVs tatsaechlich geschrieben und die eingelesenen PDFs archiviert.

  Schritt 1 "1. Bestellungen zuordnen": nur LESEN + ZUORDNEN, zeigt das
      Ergebnis inkl. aller Fehler/Hinweise. Es wird NICHTS geschrieben oder
      verschoben - die PDFs bleiben liegen, beliebig oft wiederholbar.
  Schritt 2 "2. Pickliste + CSV erstellen" (diese Version): baut aus dem
      Ergebnis von Schritt 1 die Pickliste (Layout unveraendert, wie
      packliste.baue_pdf) + die fuenf Bruecken-CSVs (wie packliste.main()),
      schreibt die Carrier-CSVs (carrier_export.exportiere) und archiviert
      die eingelesenen Rechnungs-PDFs (packliste.archiviere). NUR Rechnungen
      mit status == "ok" UND zugeordnetem Carrier landen in einer Carrier-CSV
      - Fehler UND noch nicht quittierte Hinweise blockieren das gleichermassen
      (siehe Button "Hinweis quittieren"); alle anderen werden trotzdem
      gepackt (Pickliste), aber NICHT automatisch exportiert (manuelle
      Nachbearbeitung noetig). Bei
      jedem Schritt-2-Lauf werden zusaetzlich automatisch eine Kg-Statistik je
      Carrier (carrier_statistik.log_lauf) UND eine Artikelanzahl-Statistik
      je Bestellung (carrier_statistik.log_artikel) mitgeschrieben - Anzeige
      ueber den Button "Statistik". Sicherung gegen Doppel-Verarbeitung:
      kommt eine Rechnungsnummer mehrfach im aktuellen Pool ODER laut
      Statistik-Historie schon in einem frueheren Lauf vor, verlangt Schritt 2
      eine EXPLIZITE Bestaetigung (Vorbelegung "Nein"), bevor irgendetwas
      gepackt/exportiert/archiviert wird. Filter: die Kacheln in der
      Zusammenfassung (DHL/DPD/.../Fehler/Hinweise) sind klickbar und
      schraenken nur die ANZEIGE ein ("Alle anzeigen" setzt zurueck).
      Schritt 2 verarbeitet seit 2026-11-23a immer ALLE Rechnungen ohne
      Fehler/offenen Hinweis, egal welcher Filter aktiv ist. Button
      "Hinweis quittieren": markiert die ausgewaehlte Zeile mit offenem
      Hinweis als geprueft (setzt status auf "ok") - sie zaehlt danach nicht
      mehr in der Hinweise-Kachel/im Hinweise-Filter (Meldungstext bleibt mit
      "[Quittiert]"-Praefix sichtbar) UND wird dadurch erst carrier-
      exportierbar (siehe carrier_export.py). Gilt nur fuer die laufende
      GUI-Sitzung, bleibt aber ueber einen erneuten Schritt-1-Lauf hinweg
      erhalten (rnr-basiert). Button "Paket aufteilen": bei einer DHL-
      Sendung ueber dem Maximalgewicht (siehe G_DHL_MAX in carrier_regeln.py)
      koennen beliebig viele (mindestens zwei) manuell gewogene Einzelgewichte
      eingetragen werden - loest den Gewichts-Fehler auf (macht daraus einen
      quittierbaren Hinweis) und erzeugt beim Export je EINE DHL-CSV-Zeile pro
      Paket mit dem gleichen Sendungsbezug (Matthias bestaetigt: alle Pakete
      tragen dieselbe Rechnungsnummer als Sendungsreferenz). Die Pickliste
      bleibt unveraendert (EIN Packvorgang) - die Pakete werden vorab manuell
      gepackt/gewogen, die Software muss nicht wissen, welcher Artikel in
      welches Paket kommt. Zusaetzlich AUTOMATISCH (kein Knopfdruck noetig):
      Artikel mit der Markierung "<N>-je-Paket" (packliste.JE_PAKET_RE) werden
      von carrier_regeln.je_paket_aufteilung() eigenstaendig auf mehrere
      DHL-Pakete verteilt (gleichmaessig, inkl. Fach-Artikel-Faktor), sofern
      die Rechnung ausschliesslich diesen einen Artikel enthaelt - siehe
      carrier_regeln.py Modulkopf.
  Automatisches Einlesen: das Dashboard beobachtet den Pool (Haken "Neue
      Rechnungen automatisch einlesen", Vorgabe an) und liest neue/geaenderte
      PDFs - erst nach AUTO_RUHE_S Ruhe, der Amicron-Export liefert ca. 1 PDF
      pro Sekunde - INKREMENTELL nach (nur die neuen; Filter, Auswahl, Quit-
      tierungen, Adress-/Paketbearbeitung der uebrigen Zeilen bleiben erhalten).
      Verschwundene PDFs werden aus der Tabelle genommen. Schritt 2 startet
      NIE automatisch; der Button "1. Bestellungen zuordnen" liest weiterhin
      alles komplett neu (Notfallknopf).
  Schritt 4 (spaeter, optional): Warnung in scan_druck.py bei Carrier-
      Abweichung zwischen Label und dieser Zuordnung.

Die Regeln stehen in carrier_regeln.py, der CSV-Export in carrier_export.py,
die Kg-Statistik in carrier_statistik.py, das Auslesen/die Pickliste in
packliste.py - alle fuenf Dateien muessen im selben Ordner liegen.

Darkmode (auf Kundenwunsch, 2026-09-23): Fenster + Windows-Titelleiste dunkel
(angelehnt an die Farbpalette aus scan_druck.py fuer ein einheitliches Bild
zwischen Carrier-Dashboard und Versand-Cockpit), Ladebalken in Orange
(#F38808, aus Carrier-Dashboard.ico ausgezaehlt). Siehe _dunkles_theme()/
_dunkle_titelleiste() am Modulkopf.

Start:  py carrier_dashboard.py  (oder per Carrier-Dashboard_starten.vbs)

Die Ordner (Pool/Ausgabe/Archiv/Carrier-Export) sind bewusst FEST im Code
unten (POOL_ORDNER usw.) und NICHT im Dashboard waehlbar/aenderbar - sie
werden nicht von Lauf zu Lauf gewechselt. Zum Anpassen (z.B. beim Umzug auf
den Faktura-PC) einfach die Konstanten unten im Quelltext bearbeiten, genau
wie bei Pickliste_erstellen.bat.
"""

import collections
import glob
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import font as tkfont
from tkinter import messagebox, simpledialog, ttk

import carrier_regeln as regeln

VERSION = "2026-12-29a"
# 2026-12-29a: Konfiguration "pickliste_duplex": true -> Pickliste mit Leerseiten fuer beidseitigen Druck
#   (packliste.baue_pdf(duplex=...), siehe packliste.duplex_plan()). Standard aus. Der Drucker muss dafuer in
#   seinen Windows-Druckeinstellungen auf beidseitig (lange Kante) stehen.
# 2026-12-04b: Umsatz-Ueberwachung (umsatz_ueberwachung.py): Kopfzeile meldet in Orange, wenn ein Artikel aus
#   umsatz_ueberwachung.txt (Netzordner Paketscheine) in den letzten 7 Tagen >= 20 % weniger Umsatz hatte als in den
#   7 Tagen davor (Matthias: Konkurrent auf Amazon-Angebot, Einbruch lange unbemerkt). Pruefung beim Start und alle
#   30 Minuten im Hintergrund; Klick zeigt Details und kann den Hinweis fuer heute ausblenden.
# 2026-12-04a: Detailfeld unten wird geleert, sobald keine Zeile mehr ausgewaehlt ist (Tabelle neu aufgebaut: nach
#   "Hinweis quittieren", neuem Lauf, Filterwechsel). Vorher blieb der Text der alten Zeile stehen (Matthias: Hinweis
#   "Keine Hausnummer" quittiert, im naechsten Lauf weg - unten standen aber noch dessen Daten).
# 2026-12-03a: Titelzeile zeigt auch die Pickliste-Version (packliste.py) - packliste wird nur beim Start geladen, ein
#   offenes Dashboard druckt nach dem Einspielen sonst unbemerkt mit der alten Version (real 03.12.: alter Listenkopf).
# 2026-11-23a: Schritt 2 "Pickliste + CSV erstellen" verarbeitet IMMER alle Rechnungen ohne Fehler/offenen Hinweis -
#   unabhaengig vom Kachel-Filter (der ist nur noch Anzeige; eigener DPD-Lauf wird nicht mehr gebraucht, Matthias)
#   und ohne Rueckfrage. Zurueckgestellte (Fehler/Hinweis/unlesbar) bleiben in der Tabelle, Anzahl in der Statuszeile.
# 2026-11-16e: Rechnungsversand-Fenster: "ignoriert (eigene Adresse)" grau.
# 2026-11-16d: Knopf "Doch senden" heisst jetzt "Trotzdem senden" (Wunsch Matthias).
# 2026-11-16c: Rechnungsversand - OFFENE FAELLE: Ansicht "Offene Fälle" im Fenster (nicht versendete Problem-Rechnungen
#   bleiben, bis sie von Hand erledigt sind), Knoepfe "Erledigt" und "Doch senden ..." (Adresse vorbelegt bzw. eingeben,
#   nie an Amazon); Statuszeile zeigt "N offen" (gelb), solange etwas offen ist.
# 2026-11-16b: Rechnungsversand-Fenster: "ausgeschlossen" (nie_senden.txt) grau.
# 2026-11-16a: STORNO-SPERRE (wc_storno.py). Schritt 1 markiert Shop-Rechnungen, fuer die der WooCommerce-Auftragsimport schon
#   einen Warnauftrag (-ST) geschrieben hat, als FEHLER "STORNIERT". Schritt 2 prueft unmittelbar vor dem Packen jede Shop-
#   Rechnung LIVE im Shop; stornierte werden markiert und Schritt 2 bricht ab (nichts verarbeitet). Shop nicht erreichbar ->
#   Rueckfrage (Vorbelegung Nein). exportiere_alles() bricht zusaetzlich ab, wenn eine laut Statusdatei stornierte Rechnung
#   im Lauf ist (ausser Schritt 2 hat sie eben live freigegeben). Ist der Shop erreichbar, entscheidet der LIVE-Status: eine
#   im Shop wieder auf "processing" gesetzte Bestellung wird in Schritt 2 freigegeben. Config-Schluessel "wc_storno_config"
#   (Standard C:\Scripts\wc_auftragsimport_config.json).
# 2026-11-11a: Rechnungsversand-Fenster: "zurueckgestellt" (ueber der Hoechstzahl je Lauf) grau statt gelb.
# 2026-11-06a: Rechnungsversand-Rueckfrage zeigt zusaetzlich "Sonstige" (neuer Kanal im Rechnungsversand: jede einzelne echte
#   Kundenadresse ausser Amazon-Adressen).
# 2026-10-26a: Bruecken-CSVs: "[WinError 5] Zugriff verweigert" beim Ersetzen von mengen_zuordnung.csv im Netzordner
#   (real 26.10.2026 08:23 - die Datei war in dem Moment von einem anderen Programm geoeffnet, z.B. scan_druck beim
#   Einlesen oder Virenscanner; os.replace geht dann nicht). Jetzt: bis zu 6 Wiederholungen mit wachsender Pause
#   (zusammen ca. 10 s); klappt es dann immer noch nicht, wird der Inhalt direkt ueberschrieben (Leser halten die
#   Datei mit Schreib-, aber ohne Loesch-Freigabe offen). Erst wenn auch das scheitert, kommt die Fehlermeldung.
#   Ausserdem: konnte eine Statistik-Datei nicht geschrieben werden (z.B. in Excel geoeffnet), nennt der Fertig-
#   Dialog sie - die Zeilen sind lokal gesichert und werden beim naechsten Lauf nachgetragen (carrier_statistik).
# 2026-10-22a: Rechnungsversand (rechnungsversand.py) im Dashboard: Statuszeile "Rechnungsversand ..." (gruen/
#   orange/rot, Klick oeffnet das Fenster), Fenster mit Ergebnisliste des letzten Laufs, Knoepfe "Pruefen",
#   "Entwuerfe erstellen" und "Jetzt senden" (nur wenn "modus" in rechnungsversand_config.json = "senden";
#   vorher Bericht + Rueckfrage, Standard Nein). Ein Lauf der Aufgabenplanung (15:00) mit Fehlern/unklaren
#   Rechnungen meldet sich bei geoeffnetem Dashboard einmal kurz per Dialog. Nur aktiv, wenn
#   rechnungsversand_config.json vorhanden ist (Konfig-Schluessel "rechnungsversand_config" fuer anderen Pfad).
# 2026-10-20a: Code-Review-Fix: die Statistik-Schreibvorgaenge (Kg/Artikel/Verkaeufe) in Schritt 2 sind
#   doppelt abgesichert (_stat) - ein Fehler dort (z.B. kaputtes Byte in artikel_verkaeufe.csv) brach
#   den Export bisher NACH Pickliste/Carrier-CSV, aber VOR dem Archivieren ab; ein Wiederholungslauf
#   haette Pickliste und DHL-Label-Zeilen doppelt erzeugt. Zugehoerig: carrier_statistik 2026-10-20a.
# 2026-10-15a: weniger Meldungen: keine Rueckfrage "Jetzt ausfuehren?" mehr bei sauberem Lauf (nur
#   noch, wenn Rechnungen zurueckgestellt werden); der Fertig-Dialog erscheint nur noch bei
#   Problemen (nicht archiviert, Bruecken-CSV/WC-Kopie fehlgeschlagen, Druck/Oeffnen fehlgeschlagen,
#   gesperrte/uebersprungene Rechnungen) - sonst nur eine Zeile in der Statusleiste. Ordnerpfade
#   (Pool/Bruecken-Ziel) oben im Dashboard entfernt.
# 2026-10-09b: Schritt 2 verarbeitet Rechnungen mit Fehler oder noch nicht quittiertem Hinweis
#   GAR NICHT mehr (vorher: gepackt + archiviert, aber ohne Carrier-CSV/Label - z.B. nach Klick
#   auf die Kachel "Hinweise" + Schritt 2). Sie bleiben im Pool/in der Tabelle, bis sie behoben
#   bzw. quittiert sind; ohne eine einzige exportierbare Rechnung bricht Schritt 2 mit Meldung ab.
# 2026-10-09a: Schritt 2 pflegt zusaetzlich die Stueckfaktor-Tabelle (artikel_stueckfaktor.csv,
#   carrier_statistik.merke_stueckfaktoren) fuer die Stueck-Auswertung (Packungen -> Stueck).
# 2026-10-08b: automatische Aufraeumung (aufraeumen.py) - einmal taeglich beim Dashboard-Start,
#   nur wenn in der Konfiguration "aufraeumen": true steht (Standard aus).
# 2026-10-08a: Bestseller-Auswertung: Schritt 2 schreibt jede Rechnungsposition in
#   artikel_verkaeufe.csv (carrier_statistik.log_verkaeufe), neuer Button "Top-Artikel"
#   (Zeitraum/Sortierung waehlbar, CSV-Export). Rueckwaerts-Auswertung: artikel_auswertung_archiv.py.
# 2026-10-06c: fester Druckername fuer die Pickliste (Konfiguration pickliste_drucker): Der
#   "print"-Befehl des Acrobat Reader druckte auf den zuletzt benutzten statt den Standard-
#   drucker; jetzt os.startfile(..., "printto", Druckername) - faellt bei Fehler auf "print" zurueck.
# 2026-10-06b: Pickliste nach Schritt 2 automatisch oeffnen und/oder drucken (Konfiguration
#   pickliste_oeffnen / pickliste_drucken, Standard aus - siehe zeige_pickliste()).
# 2026-10-06a: Inbetriebnahme Faktura-PC: (1) optionale Konfigurationsdatei
#   carrier_dashboard_config.json neben dem Programm ueberschreibt die Ordner (Pool/Ausgabe/
#   Archiv/Carrier-Export/WC-Sync) - ohne Datei unveraendertes Verhalten (Laptop-Test);
#   (2) "bruecken_ziel": nach jedem Schritt 2 werden die vier Bruecken-CSVs (post_/sammel_/
#   mengen_/ean_zuordnung.csv) wie bisher die Pickliste_erstellen.bat in den Netzordner
#   kopiert, den scan_druck.py ueberwacht (atomar, mit Fehlermeldung im Fertig-Dialog).
# 2026-10-05b: Referenz-Absicherung: jede Rechnungsnummer hoechstens EINMAL in den Carrier-
#   CSVs (auch ueber Laeufe hinweg: laut Carrier-Statistik schon exportiert -> keine neue
#   Zeile, Meldung im Dialog; carrier_statistik.exportierbare/bereits_exportiert).
# 2026-10-05a: Doppelte Rechnungsnummer im Pool -> jede KOPIE (alle ausser der Datei mit dem
#   alphabetisch ersten Namen) ist jetzt ein FEHLER und wird in Schritt 2 wie eine nicht lesbare
#   PDF behandelt: nicht gepackt (nicht auf der Pickliste), nicht exportiert, nicht archiviert,
#   bleibt im Pool, bis sie geloescht wird. Anlass: Rg 1707360 lag 2x im Pool (08:30/08:31),
#   der Hinweis wurde quittiert -> doppelte Pickliste (80 statt 40 Stueck) + 2 Label-Zeilen.
# 2026-10-02b: Button "Gewicht bearbeiten" - das Sendungsgewicht einer Rechnung kann von
#   Hand korrigiert werden (Anlass: im Artikelgewicht ist teils der Karton schon
#   enthalten; bei 70 Stueck desselben Artikels war das Rechnungsgewicht stark
#   verfaelscht). Wirkt wie die Adresskorrektur: Carrier/Klasse/N-je-Paket werden mit dem
#   neuen Gewicht neu bewertet; die Korrektur gilt bis Export bzw. Programmende.

# Fenster-/Taskleisten-Symbol (siehe gui() unten) - liegt im selben Ordner
# wie dieses Skript, damit es unveraendert auch nach einem Umzug funktioniert.
ICON_PFAD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Carrier-Dashboard.ico")

# ----------------------------------------------------------------------------
# DARKMODE-Farben - angelehnt an die Palette aus scan_druck.py (BG/CARD/FG/
# MUTED/ROT), damit Carrier-Dashboard und Versand-Cockpit einheitlich
# aussehen. ORANGE ist die tatsaechliche Farbe aus Carrier-Dashboard.ico
# (per Pixel-Auszaehlung ermittelt, 2026-09-23), fuer den Ladebalken.
# ----------------------------------------------------------------------------
BG = "#1E1E24"
CARD = "#2A2A33"
FG = "#ECECEC"
MUTED = "#9AA0A6"
BORDER = "#3A3A45"
ROT = "#E53935"
ROT_ZEILE = "#4A2020"
GOLD = "#FFD54F"
GOLD_ZEILE = "#4A3A12"
ORANGE = "#F38808"
GRUEN = "#81C784"


class RundButton(tk.Canvas):
    """Button mit abgerundeten Ecken (ttk kennt das nicht). Bedienung wie ein
    ttk.Button: text/command/state ("normal"/"disabled"), configure(),
    cget()/["state"], invoke(), pack(). stil "primaer" = orange + fett (Schritt
    1/2), "normal" = dunkle Karte."""

    _STILE = {
        "primaer": dict(font=("Segoe UI", 11, "bold"), pad=(20, 10), radius=16,
                        fill=ORANGE, hover="#FFA033", text=BG, rand=ORANGE),
        "normal": dict(font=("Segoe UI", 9), pad=(14, 6), radius=11,
                       fill=CARD, hover=BORDER, text=FG, rand=BORDER),
    }

    def __init__(self, parent, text, command=None, state="normal", stil="normal"):
        st = self._STILE[stil]
        self._st = st
        self._text = text
        self._command = command
        self._state = state
        self._hover = False
        f = tkfont.Font(font=st["font"])
        w = f.measure(text) + 2 * st["pad"][0]
        h = f.metrics("linespace") + 2 * st["pad"][1]
        super().__init__(parent, width=w, height=h, bg=BG, highlightthickness=0, bd=0)
        self._breite, self._hoehe = w, h
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._losgelassen)
        self._zeichne()

    def _set_hover(self, wert):
        self._hover = wert
        self._zeichne()

    def _losgelassen(self, evt):
        if 0 <= evt.x <= self._breite and 0 <= evt.y <= self._hoehe:
            self.invoke()

    def _zeichne(self):
        st, aus = self._st, self._state == "disabled"
        self.delete("all")
        if aus:
            fill, rand, text = (CARD if st is self._STILE["primaer"] else BG), BORDER, MUTED
        else:
            fill = st["hover"] if self._hover else st["fill"]
            rand, text = st["rand"], st["text"]
        r, x2, y2 = st["radius"], self._breite - 1, self._hoehe - 1
        pts = [r, 0, x2 - r, 0, x2, 0, x2, r, x2, y2 - r, x2, y2, x2 - r, y2,
               r, y2, 0, y2, 0, y2 - r, 0, r, 0, 0]
        self.create_polygon(pts, smooth=True, splinesteps=24, fill=fill, outline=rand)
        self.create_text(self._breite // 2, self._hoehe // 2, text=self._text, fill=text,
                         font=st["font"])
        self.configure(cursor="arrow" if aus else "hand2")

    def invoke(self):
        if self._state != "disabled" and self._command:
            self._command()

    def configure(self, cnf=None, **kw):
        neu = dict(cnf or {}, **kw)
        eigen = False
        for k in ("state", "command", "text"):
            if k in neu:
                v = neu.pop(k)
                setattr(self, "_" + k, v)
                eigen = True
        if neu:
            super().configure(**neu)
        if eigen:
            self._zeichne()

    config = configure

    def cget(self, key):
        if key in ("state", "command", "text"):
            return getattr(self, "_" + key)
        return super().cget(key)

    __getitem__ = cget


def _dunkle_titelleiste(root):
    """Dunkler Windows-Fenstertitel (Windows 10 1809+/11) - rein kosmetisch,
    schlaegt auf aelteren Windows-Versionen/anderen Betriebssystemen still
    fehl, das Fenster laeuft dann trotzdem (nur mit hellem Titelbalken)."""
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        wert = ctypes.c_int(1)
        for attr in (20, 19):        # DWMWA_USE_IMMERSIVE_DARK_MODE: neu/alt
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(wert), ctypes.sizeof(wert)) == 0:
                break
    except Exception:
        pass


def _dunkles_theme(root):
    """ttk-Style auf Darkmode umstellen (Theme "clam", einziges eingebautes
    Theme, das Farb-Overrides auf Windows tatsaechlich anwendet - "vista"/
    "winnative" ignorieren die meisten davon). Rueckgabe: die Style-Instanz,
    falls weitere Styles gebraucht werden (siehe ORANGE-Ladebalken unten)."""
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=BG, foreground=FG, fieldbackground=CARD,
                    bordercolor=BORDER, lightcolor=BG, darkcolor=BG)
    style.configure("TFrame", background=BG)
    style.configure("TLabel", background=BG, foreground=FG)
    style.configure("TLabelframe", background=BG, foreground=FG, bordercolor=BORDER)
    style.configure("TLabelframe.Label", background=BG, foreground=FG)
    style.configure("TButton", background=CARD, foreground=FG, bordercolor=BORDER,
                    focuscolor=BG)
    style.map("TButton", background=[("active", BORDER), ("disabled", BG)],
              foreground=[("disabled", MUTED)])
    style.configure("TCheckbutton", background=BG, foreground=FG, focuscolor=BG)
    style.map("TCheckbutton", background=[("active", BG)],
              indicatorcolor=[("selected", ORANGE), ("!selected", CARD)])
    style.configure("TPanedwindow", background=BG)
    style.configure("Treeview", background=CARD, foreground=FG, fieldbackground=CARD,
                    bordercolor=BORDER, rowheight=22)
    style.configure("Treeview.Heading", background=BG, foreground=FG, bordercolor=BORDER)
    style.map("Treeview.Heading", background=[("active", BORDER)])
    style.map("Treeview", background=[("selected", ORANGE)], foreground=[("selected", BG)])
    style.configure("TScrollbar", background=CARD, troughcolor=BG, bordercolor=BORDER,
                    arrowcolor=FG)
    style.configure("Orange.Horizontal.TProgressbar", troughcolor=CARD, background=ORANGE,
                    bordercolor=BORDER, lightcolor=ORANGE, darkcolor=ORANGE)
    return style

# ----------------------------------------------------------------------------
# ORDNER - hier fest eintragen, nicht im Dashboard waehlbar (die Ordner
# aendern sich nicht von Lauf zu Lauf). Beim Umzug auf den Faktura-PC einfach
# diese vier Zeilen anpassen.
# ----------------------------------------------------------------------------
POOL_ORDNER = r"C:\Carrier-Dashboard\Pool"
AUSGABE_ORDNER = r"C:\Carrier-Dashboard\Pool\Pickliste"
ARCHIV_ORDNER = r"C:\Carrier-Dashboard\Pool\Archiv"
CARRIER_EXPORT_ORDNER = r"C:\Carrier_Export"
# Eingangsordner des WooCommerce-Sendungsnummer-Syncs (wc_sendungsnummer_sync.py).
# Jeder Export kopiert wc_bestellnummern.csv (Rechnungsnr -> WC-Bestellnr) als
# "wc_bestellnummern_dashboard.csv" dorthin - EIGENER Dateiname, damit die Kopie
# der Pickliste_erstellen.bat ("wc_bestellnummern.csv") nicht ueberschrieben wird
# und umgekehrt; der Sync liest alle wc_bestellnummern*.csv. Ohne diese Kopie
# fehlte die Zuordnung fuer alle ueber das Dashboard verarbeiteten Rechnungen
# (real 2026-09-28: Bestellung 25662/Rg 1706406 blieb ohne Sendungsnummer).
WC_SYNC_ORDNER = r"C:\Scripts\Sendungsnummern_WC"

# Netzordner, den scan_druck.py ueberwacht (post_/sammel_/mengen_/ean_zuordnung.csv). Leer =
# nichts kopieren (Laptop-Test). Auf dem Faktura-PC per Konfigurationsdatei setzen, siehe
# _lade_config() - NICHT hier im Quelltext, damit dieselbe .py auf beiden PCs laufen kann.
BRUECKEN_ZIEL = ""
# Pickliste nach Schritt 2 automatisch im Standard-PDF-Programm oeffnen / auf dem Windows-
# Standarddrucker drucken. Standard aus (Laptop-Test) - auf dem Faktura-PC per Konfiguration
# ("pickliste_oeffnen": true, "pickliste_drucken": true).
PICKLISTE_OEFFNEN = False
PICKLISTE_DRUCKEN = False
# Fester Druckername (wie in Windows "Drucker & Scanner") - leer = Windows-Standarddrucker.
# Hintergrund: der "print"-Befehl des Acrobat Reader nimmt oft den ZULETZT BENUTZTEN statt den
# Standarddrucker; "printto" mit Druckername ist eindeutig.
PICKLISTE_DRUCKER = ""
# Pickliste fuer beidseitigen Druck aufbereiten (Leerseiten, 2026-12-29a) - Konfiguration "pickliste_duplex".
PICKLISTE_DUPLEX = False
# Automatisches Aufraeumen alter Archive/Logs (aufraeumen.py), hoechstens einmal je 20 Stunden,
# im Hintergrund beim Start. Standard aus (Laptop-Test) - Faktura-PC: "aufraeumen": true.
# "aufraeumen_tage" ueberschreibt Aufbewahrungsfristen, z.B. {"rechnungs_archiv": 60}.
AUFRAEUMEN = False
AUFRAEUMEN_TAGE = {}
BRUECKEN_DATEIEN = ("post_zuordnung.csv", "sammel_zuordnung.csv", "mengen_zuordnung.csv",
                    "ean_zuordnung.csv")
CONFIG_PFAD = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "carrier_dashboard_config.json")
CONFIG_FEHLER = ""
RECHNUNGSVERSAND_CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                       "rechnungsversand_config.json")
# Storno-Sperre (wc_storno.py): Konfig des WooCommerce-Auftragsimports (Lese-Schluessel + Pfad der
# Statusdatei). Leer = wc_storno.STANDARD_CONFIG (C:\Scripts\wc_auftragsimport_config.json).
WC_STORNO_CONFIG = ""


def _lade_config(pfad=None):
    """Liest die optionale carrier_dashboard_config.json (UTF-8-JSON, neben dem Programm) und
    ueberschreibt damit die Ordner-Konstanten oben. Schluessel (alle optional):
    pool_ordner, ausgabe_ordner, archiv_ordner, carrier_export_ordner, wc_sync_ordner,
    bruecken_ziel. Fehlende Datei = Standardwerte. Eine kaputte Datei bricht NICHT ab: die
    Standardwerte bleiben, der Fehlertext steht in CONFIG_FEHLER (wird beim Start gezeigt).
    Rueckgabe: Liste der ueberschriebenen Schluessel."""
    global POOL_ORDNER, AUSGABE_ORDNER, ARCHIV_ORDNER, CARRIER_EXPORT_ORDNER
    global WC_SYNC_ORDNER, BRUECKEN_ZIEL, CONFIG_FEHLER, PICKLISTE_OEFFNEN, PICKLISTE_DRUCKEN
    global PICKLISTE_DRUCKER, AUFRAEUMEN, AUFRAEUMEN_TAGE, PICKLISTE_DUPLEX
    import json
    pfad = pfad or CONFIG_PFAD
    if not os.path.exists(pfad):
        return []
    try:
        with open(pfad, encoding="utf-8-sig") as f:
            cfg = json.load(f)
        if not isinstance(cfg, dict):
            raise ValueError("Wurzel muss ein JSON-Objekt sein")
    except (OSError, ValueError) as e:
        CONFIG_FEHLER = "%s: %s" % (os.path.basename(pfad), e)
        return []
    ziele = {"pool_ordner": "POOL_ORDNER", "ausgabe_ordner": "AUSGABE_ORDNER",
             "archiv_ordner": "ARCHIV_ORDNER", "carrier_export_ordner": "CARRIER_EXPORT_ORDNER",
             "wc_sync_ordner": "WC_SYNC_ORDNER", "bruecken_ziel": "BRUECKEN_ZIEL",
             "pickliste_drucker": "PICKLISTE_DRUCKER",
             "rechnungsversand_config": "RECHNUNGSVERSAND_CONFIG",
             "wc_storno_config": "WC_STORNO_CONFIG"}
    gesetzt = []
    for schluessel, name in ziele.items():
        wert = cfg.get(schluessel)
        if isinstance(wert, str) and wert.strip():
            globals()[name] = wert.strip()
            gesetzt.append(schluessel)
    for schluessel, name in (("pickliste_oeffnen", "PICKLISTE_OEFFNEN"),
                             ("pickliste_drucken", "PICKLISTE_DRUCKEN"),
                             ("pickliste_duplex", "PICKLISTE_DUPLEX")):
        if isinstance(cfg.get(schluessel), bool):
            globals()[name] = cfg[schluessel]
            gesetzt.append(schluessel)
    if isinstance(cfg.get("aufraeumen"), bool):
        AUFRAEUMEN = cfg["aufraeumen"]
        gesetzt.append("aufraeumen")
    if isinstance(cfg.get("aufraeumen_tage"), dict):
        AUFRAEUMEN_TAGE = {k: v for k, v in cfg["aufraeumen_tage"].items()
                           if isinstance(v, int) and not isinstance(v, bool) and v >= 7}
    return gesetzt


_lade_config()

REFRESH_MS = 5000
# Automatisches Einlesen neuer Rechnungen (siehe auto_scan() in gui()): Pool
# alle AUTO_MS pruefen, erst AUTO_RUHE_S nach der letzten neuen/geaenderten
# Datei einlesen (Amicron-Export liefert ca. 1 PDF/Sekunde).
AUTO_MS = 2000
UMSATZ_MS = 30 * 60 * 1000       # Umsatz-Ueberwachung alle 30 Minuten neu pruefen (2026-12-04b)
AUTO_RUHE_S = 5.0

# Reihenfolge und Beschriftung der Zusammenfassung
GRUPPEN = [
    ("DHL", "DHL"),
    ("DPD", "DPD"),
    ("Post Großbrief|DE", "Großbrief Inland"),
    ("Post Großbrief|AUS", "Großbrief Ausland"),
    ("Post Brief|DE", "Brief Inland"),
    ("Post Brief|AUS", "Brief Ausland"),
]
# Zusaetzliche, nicht-carrier-spezifische Filter/Zusammenfassungs-Kacheln -
# zusammen mit GRUPPEN die Basis fuer die klickbaren Filter im Dashboard.
FILTER_TITEL = dict(GRUPPEN, FEHLER="Fehler", HINWEISE="Hinweise")


def gruppen_schluessel(b):
    """Zusammenfassungs-Schluessel eines Ergebnisses (None bei Fehler)."""
    c = b["carrier"]
    if c is None or b["status"] == "fehler":
        return None
    if c in (regeln.BRIEF, regeln.GROSSBRIEF):
        return "%s|%s" % (c, "AUS" if b["ausland"] else "DE")
    return c


def hat_offenen_hinweis(b):
    """True, wenn b einen Hinweis hat, der noch NICHT quittiert wurde (siehe
    Button 'Hinweis quittieren' im Dashboard). Ein quittierter Hinweis bleibt
    im Ergebnis-dict erhalten (Meldungstext/Detailansicht) - er zaehlt nur
    nicht mehr fuer die Hinweise-Kachel/den Hinweise-Filter."""
    return bool(b["hinweise"]) and not b.get("quittiert")


def ohne_label(b):
    """True, wenn zu b in Schritt 2 KEINE Carrier-CSV-Zeile entstehen wuerde (Fehler oder
    noch nicht quittierter Hinweis; dieselbe Bedingung wie carrier_statistik.exportierbare).
    Solche Rechnungen werden in Schritt 2 gar nicht verarbeitet (nicht gepackt, nicht
    archiviert) und bleiben bis zur Korrektur/Quittierung im Pool."""
    return b["status"] != "ok" or not b["carrier"]


def braucht_paketaufteilung(b):
    """True, wenn b eine DHL-Sendung ueber dem Maximalgewicht ist (siehe
    regeln.G_DHL_MAX) - unabhaengig davon, ob schon eine Aufteilung
    (b["pakete"]) eingetragen wurde, damit der Button "Paket aufteilen" auch
    zum NACHTRAEGLICHEN Anpassen einer bereits eingetragenen Aufteilung
    nutzbar bleibt. b["gewicht"] ist immer das GESAMTgewicht laut Rechnung,
    das bleibt beim Aufteilen unveraendert (siehe paket_aufteilen())."""
    return b.get("carrier") == regeln.DHL and (b.get("gewicht") or 0) > regeln.G_DHL_MAX


def filter_treffer(schluessel, b):
    """True, wenn Ergebnis b zum Filter-Schluessel passt (fuer die klickbaren
    Kacheln in der Zusammenfassung). schluessel None = kein Filter, alles
    passt. 'HINWEISE' ist unabhaengig von 'FEHLER' (eine Rechnung kann beides
    gleichzeitig haben)."""
    if schluessel is None:
        return True
    if schluessel == "FEHLER":
        return b["status"] == "fehler"
    if schluessel == "HINWEISE":
        return hat_offenen_hinweis(b)
    return gruppen_schluessel(b) == schluessel


def _sig(st):
    """Signatur einer Datei (mtime in ms, Groesse) - erkennt neue/geaenderte PDFs."""
    return (int(st.st_mtime * 1000), st.st_size)


def lese_datei(pfad):
    """Liest+bewertet EINE PDF. Rueckgabe (r, b): r = parse_pdf()-Ergebnis (mit
    "datei"/"quelle") oder None bei Lese-/Auswertungsfehler, b = Ergebnis-dict
    (bei Fehler eine _fehlerzeile()). b["quelle"]/b["sig"] identifizieren die
    Datei fuer das automatische, inkrementelle Einlesen (siehe gui())."""
    import packliste
    name = os.path.basename(pfad)
    try:
        sig = _sig(os.stat(pfad))
    except OSError:
        sig = None

    def fehler(text, rnr=""):
        b = _fehlerzeile(name, text, rnr)
        b["quelle"], b["sig"] = pfad, sig
        return None, b

    try:
        r = packliste.parse_pdf(pfad)
    except Exception as e:
        return fehler("PDF nicht lesbar: %s" % e)
    sperre = packliste.pruefe_belegnummer(r.get("rnr"))
    if sperre and not (r.get("rnr") or "").strip() and not r.get("positionen"):
        sperre = None      # weder Nummer noch Positionen: Meldung unten ("keine Rechnung?")
    if not r.get("positionen") and not sperre:
        return fehler("Keine Positionen erkannt (keine Rechnung?)", r.get("rnr", ""))
    if sperre:
        # Gutschrift/Auftragsbestaetigung/unbekannter Beleg: wie eine nicht lesbare
        # PDF behandeln (Fehlerzeile, r=None) - wird in Schritt 2 NICHT gepackt,
        # exportiert oder archiviert und bleibt im Pool liegen.
        return fehler(sperre, r.get("rnr", ""))
    r["datei"] = name
    r["quelle"] = pfad
    try:
        b = regeln.bewerte_rechnung(r)
    except Exception as e:
        return fehler("Auswertung fehlgeschlagen: %s: %s" % (type(e).__name__, e),
                      r.get("rnr", ""))
    b["quelle"], b["sig"] = pfad, sig
    # Storno-Sperre, Schritt 1: nur die Statusdatei des Auftragsimports (schnell, ohne
    # Netz). Die Live-Abfrage im Shop folgt unmittelbar vor dem Packen (starte_export).
    try:
        gesperrt, _ = storno_pruefung().pruefe([r], live=False)
    except Exception:
        gesperrt = {}
    if r.get("rnr") in gesperrt:
        markiere_storno(b, gesperrt[r["rnr"]])
    return r, b


def storno_pruefung():
    import wc_storno
    return wc_storno.StornoPruefung(WC_STORNO_CONFIG or None)


def markiere_storno(b, text):
    """Stornierte Shop-Bestellung: als FEHLER markieren - Fehler werden in Schritt 2
    weder gepackt noch exportiert noch archiviert und bleiben im Pool (siehe
    starte_export(): ohne_label)."""
    if b.get("storniert"):
        return
    b["storniert"] = text
    b["status_vor_storno"] = b["status"]
    b["fehler"].insert(0, text)
    b["status"] = "fehler"


def hebe_storno_auf(b):
    """Bestellung ist live wieder in Ordnung (z.B. im Shop zurueck auf "processing")."""
    text = b.pop("storniert", None)
    if not text:
        return
    if text in b["fehler"]:
        b["fehler"].remove(text)
    b["status"] = b.pop("status_vor_storno", "fehler" if b["fehler"] else "ok")


def _sortiere_paare(paare):
    """Nach Rechnungsnummer sortieren (Fehler ohne Nummer am Ende)."""
    paare.sort(key=lambda t: (not t[1]["rnr"], t[1]["rnr"], t[1]["datei"]))


def lese_pool(ordner, melde=None):
    """Liest alle PDFs des Ordners und bewertet sie. Rueckgabe: (rechnungen_roh,
    ergebnisse) - zwei gleich lange, gemeinsam nach Rechnungsnummer sortierte
    Listen (Fehler ohne Nummer am Ende). rechnungen_roh[i] ist das komplette
    parse_pdf()-Ergebnis (inkl. "quelle" fuer die spaetere Archivierung) oder
    None, wenn diese Zeile nur ein Fehler ist (PDF nicht lesbar/keine
    Positionen) - dann ist ergebnisse[i] eine _fehlerzeile() ohne Carrier."""
    pdfs = sorted(glob.glob(os.path.join(ordner, "*.pdf")))
    treffer = []                      # Liste von (r_oder_None, b)
    for i, pfad in enumerate(pdfs, 1):
        if melde:
            melde(i, len(pdfs), os.path.basename(pfad))
        treffer.append(lese_datei(pfad))
    _sortiere_paare(treffer)
    ergebnisse = [t[1] for t in treffer]
    _markiere_pool_duplikate(ergebnisse)
    return [t[0] for t in treffer], ergebnisse


_DUP_PREFIX = "ACHTUNG: Rechnungsnummer kommt"
_DUP_FEHLER = "Doppelt:"


def _markiere_pool_duplikate(ergebnisse):
    """Rechnungsnummer MEHRFACH (mit unterschiedlichen Dateien) im selben Pool:
    JEDE Zeile bekommt einen Hinweis (schon in der Schritt-1-Tabelle sichtbar),
    zusaetzlich ist jede KOPIE - alle ausser der Datei mit dem alphabetisch ersten
    Namen - ein FEHLER ("Doppelt: ...") und als b["dup_kopie"] markiert: Schritt 2
    verarbeitet sie nicht (siehe starte_export()), sie bleibt im Pool, bis die
    doppelte Datei geloescht/verschoben wird. Einen Fehler kann man NICHT
    wegquittieren - frueher reichte der quittierbare Hinweis, und beide Dateien
    wurden gepackt (Rg 1707360: doppelte Pickliste + 2 Label-Zeilen).
    IDEMPOTENT (beim automatischen Nachladen wiederholt aufrufbar): alte
    Duplikat-Meldungen werden ersetzt/entfernt, ein neu hinzukommender Hinweis
    macht eine schon quittierte Zeile wieder offen."""
    import carrier_statistik
    doppelt = carrier_statistik.doppelte_im_lauf([b["rnr"] for b in ergebnisse])
    erste = {}                       # rnr -> (sortierschluessel, b) der ersten Datei
    for b in ergebnisse:
        if b["rnr"] in doppelt:
            k = (b.get("datei") or "", b.get("quelle") or "")
            if b["rnr"] not in erste or k < erste[b["rnr"]][0]:
                erste[b["rnr"]] = (k, b)
    for b in ergebnisse:
        alt = [h for h in b["hinweise"] if h.startswith(_DUP_PREFIX)]
        alt_f = [f for f in b["fehler"] if f.startswith(_DUP_FEHLER)]
        neu = ("%s %dx im Pool vor (mögliche Doppel-Verarbeitung)"
               % (_DUP_PREFIX, doppelt[b["rnr"]])) if b["rnr"] in doppelt else None
        kopie = b["rnr"] in doppelt and erste[b["rnr"]][1] is not b
        neu_f = ["%s Rechnungsnummer %s liegt schon als '%s' im Pool - diese Kopie wird NICHT "
                 "verarbeitet (doppelte Datei löschen oder verschieben)"
                 % (_DUP_FEHLER, b["rnr"], erste[b["rnr"]][1].get("datei") or "?")] if kopie else []
        if alt == ([neu] if neu else []) and alt_f == neu_f:
            continue
        b["hinweise"] = [h for h in b["hinweise"] if not h.startswith(_DUP_PREFIX)]
        b["fehler"] = [f for f in b["fehler"] if not f.startswith(_DUP_FEHLER)] + neu_f
        b["dup_kopie"] = kopie
        if neu:
            b["hinweise"].append(neu)
            b["quittiert"] = False
        if b["fehler"]:
            b["status"] = "fehler"
        elif b["hinweise"] and not b.get("quittiert"):
            b["status"] = "warn"
        else:
            b["status"] = "ok"


def zeige_pickliste(pfad, oeffnen=None, drucken=None):
    """Oeffnet die Pickliste-PDF im Windows-Standardprogramm und/oder druckt sie auf dem
    Windows-Standarddrucker (os.startfile mit Verb "print" - das Standard-PDF-Programm
    druckt dabei still). Best effort: ein Fehler (kein Programm mit Druckverb, kein Drucker)
    bricht NIE ab, sondern steht in "fehler". oeffnen/drucken None = PICKLISTE_*-Konfiguration.
    Rueckgabe {"geoeffnet": bool, "gedruckt": bool, "fehler": [texte]}."""
    oeffnen = PICKLISTE_OEFFNEN if oeffnen is None else oeffnen
    drucken = PICKLISTE_DRUCKEN if drucken is None else drucken
    erg = {"geoeffnet": False, "gedruckt": False, "fehler": []}
    if not (oeffnen or drucken):
        return erg
    if not hasattr(os, "startfile"):
        erg["fehler"].append("nur unter Windows moeglich")
        return erg
    if oeffnen:
        try:
            os.startfile(pfad)
            erg["geoeffnet"] = True
        except OSError as e:
            erg["fehler"].append("Öffnen: %s" % e)
    if drucken:
        if PICKLISTE_DRUCKER:
            try:
                os.startfile(pfad, "printto", '"%s"' % PICKLISTE_DRUCKER)
                erg["gedruckt"] = True
                erg["drucker"] = PICKLISTE_DRUCKER
                return erg
            except OSError as e:
                erg["fehler"].append("Drucken auf '%s' nicht moeglich (%s) - Standarddrucker "
                                     "wird versucht" % (PICKLISTE_DRUCKER, e))
        try:
            os.startfile(pfad, "print")
            erg["gedruckt"] = True
        except OSError as e:
            erg["fehler"].append("Drucken: %s" % e)
    return erg


def _ersetze_mit_wiederholung(tmp, ziel, versuche=6, pause=0.5, schlafen=None):
    """os.replace(tmp, ziel) mit Wiederholungen (Ziel kurz von einem Leser geoeffnet -> WinError 5/32).
    Rueckfall: Inhalt direkt ueberschreiben und tmp loeschen. Rueckgabe "ersetzt" | "ueberschrieben";
    wirft OSError, wenn beides scheitert."""
    import shutil
    schlafen = schlafen or time.sleep
    for i in range(versuche):
        try:
            os.replace(tmp, ziel)
            return "ersetzt"
        except OSError:
            if i < versuche - 1:
                schlafen(pause * (i + 1))
    shutil.copyfile(tmp, ziel)
    try:
        os.remove(tmp)
    except OSError:
        pass
    return "ueberschrieben"


def kopiere_bruecken(quell_ordner, ziel_ordner):
    """Kopiert die vier Bruecken-CSVs (BRUECKEN_DATEIEN) aus quell_ordner in ziel_ordner (den
    Netzordner, den scan_druck.py ueberwacht) - wie bisher Pickliste_erstellen.bat. Jede Datei
    wird erst als ".tmp" geschrieben und dann ATOMAR ersetzt (scan_druck.py liest die Dateien
    im Dauerbetrieb und soll nie eine halbe Datei sehen). Best effort: ein Fehler bricht den
    Export NIE ab. Rueckgabe None = nicht konfiguriert, sonst
    {"ziel": ordner, "kopiert": [namen], "fehler": [texte]}."""
    import shutil
    if not ziel_ordner:
        return None
    erg = {"ziel": ziel_ordner, "kopiert": [], "fehler": []}
    if not os.path.isdir(ziel_ordner):
        erg["fehler"].append("Zielordner nicht erreichbar: %s" % ziel_ordner)
        return erg
    for name in BRUECKEN_DATEIEN:
        quelle = os.path.join(quell_ordner, name)
        ziel = os.path.join(ziel_ordner, name)
        tmp = ziel + ".tmp"
        try:
            shutil.copyfile(quelle, tmp)
            _ersetze_mit_wiederholung(tmp, ziel)
            erg["kopiert"].append(name)
        except OSError as e:
            erg["fehler"].append("%s: %s" % (name, e))
            try:
                os.remove(tmp)
            except OSError:
                pass
    return erg


def kopiere_wc_bestellnummern(quelle, ziel_ordner):
    """Kopiert wc_bestellnummern.csv (kumulativ) als wc_bestellnummern_dashboard.csv
    in den Eingangsordner des WooCommerce-Sendungsnummer-Syncs. Best effort: ein
    fehlender/nicht beschreibbarer Ordner darf den Export NIE abbrechen. Rueckgabe:
    None = nicht noetig/Ordner fehlt, True = kopiert, False = Fehler."""
    import shutil
    if not ziel_ordner or not os.path.isdir(ziel_ordner):
        return None
    try:
        shutil.copyfile(quelle, os.path.join(ziel_ordner, "wc_bestellnummern_dashboard.csv"))
        return True
    except OSError:
        return False


def exportiere_alles(rechnungen, ergebnisse, ausgabe_pfad, archiv_ordner, carrier_ordner,
                     gesperrt=(), storno_frei=()):
    """Schritt 2: rechnungen (gueltige parse_pdf()-Dicts, "quelle" gesetzt) UND
    ergebnisse (dazu bewertete Carrier-Ergebnisse, GLEICHE Reihenfolge/Laenge)
    -> Pickliste-PDF + fuenf Bruecken-CSVs (wie packliste.main(), Layout/Logik
    unveraendert) im Ordner von ausgabe_pfad, Carrier-CSVs nach carrier_ordner
    (carrier_export.exportiere - exportiert nur status == 'ok' MIT
    Carrier), danach Archivierung der eingelesenen PDFs nach archiv_ordner
    (packliste.archiviere - verschiebt nur, was erfolgreich verarbeitet wurde).
    Gibt einen Berichts-dict zurueck; einzelne Archiv-Fehler werfen KEINE
    Exception, sondern stehen im Bericht (siehe packliste.archiviere)."""
    import carrier_export
    import carrier_statistik
    import packliste

    # Letzte Sicherung (die Tabelle laesst solche Belege nie bis hierher durch,
    # siehe lese_datei()): ein Beleg ohne aktuelle Rechnungsnummer bricht den
    # GANZEN Lauf ab, BEVOR irgendetwas geschrieben/verschoben wird.
    for r in rechnungen:
        sperre = packliste.pruefe_belegnummer(r.get("rnr"))
        if sperre:
            raise ValueError("%s: %s" % (r.get("datei") or r.get("rnr"), sperre))
    # Letzte Storno-Sicherung (ohne Netz, nur Statusdatei des Auftragsimports): eine als
    # storniert bekannte Shop-Bestellung bricht den ganzen Lauf ab, BEVOR etwas gepackt wird.
    storniert, _ = storno_pruefung().pruefe(rechnungen, live=False)
    # Was Schritt 2 eben LIVE als in Ordnung geprueft hat (z.B. im Shop wieder auf
    # "processing" gesetzt), zaehlt mehr als ein alter Warnvermerk der Statusdatei.
    storniert = {k: v for k, v in storniert.items() if k not in set(storno_frei)}
    if storniert:
        raise ValueError("Stornierte Shop-Bestellung im Lauf - nichts wurde gepackt:\n"
                         + "\n".join("Rg %s: %s" % kv for kv in sorted(storniert.items())))

    out_dir = os.path.dirname(os.path.abspath(ausgabe_pfad))
    os.makedirs(out_dir, exist_ok=True)

    gruppen_roh = packliste.finde_sammelgruppen(rechnungen)
    heute_str = datetime.now().strftime("%d.%m.%Y")
    for g in gruppen_roh:
        g["datum"] = heute_str
    sammel_pfad = os.path.join(out_dir, "sammel_zuordnung.csv")
    gruppen, gruppen_fuer_csv = packliste.merge_sammelgruppen(gruppen_roh, sammel_pfad)
    # DPD-Bestellungen sollen auf der Pickliste vor allen anderen stehen (frueherer
    # Abholtermin als DHL, Matthias 2026-10-01) - carrier_je_rnr geht NUR in
    # baue_pdf() ein, packliste.py bleibt sonst frei von carrier_regeln-Bezug.
    carrier_je_rnr = {b["rnr"]: b["carrier"] for b in ergebnisse if b.get("rnr")}
    packliste.baue_pdf(rechnungen, ausgabe_pfad, gruppen, carrier_je_rnr, duplex=PICKLISTE_DUPLEX)

    packliste.schreibe_csv(rechnungen, os.path.join(out_dir, "post_zuordnung.csv"))
    packliste.schreibe_sammel_csv(gruppen_fuer_csv, sammel_pfad)
    packliste.schreibe_mengen_csv(rechnungen, os.path.join(out_dir, "mengen_zuordnung.csv"))
    packliste.schreibe_ean_csv(rechnungen, os.path.join(out_dir, "ean_zuordnung.csv"))
    wc_pfad = os.path.join(out_dir, "wc_bestellnummern.csv")
    wc_neu = packliste.schreibe_wc_bestellnummern_csv(rechnungen, wc_pfad)
    wc_kopie = kopiere_wc_bestellnummern(wc_pfad, WC_SYNC_ORDNER)
    bruecken = kopiere_bruecken(out_dir, BRUECKEN_ZIEL)

    # gesperrt = Rechnungsnummern, die laut Carrier-Statistik schon in einem frueheren
    # Lauf exportiert wurden: gepackt/archiviert wird (nach Bestaetigung), aber KEINE
    # zweite Label-Zeile (eine Referenz darf nie doppelt bei DHL/DPD/Post landen).
    carrier_gesperrt = sorted({b["rnr"] for b in ergebnisse
                               if b.get("rnr") and b["rnr"] in set(gesperrt)
                               and b["status"] == "ok" and b["carrier"]})
    carrier_dateien = carrier_export.exportiere(ergebnisse, carrier_ordner, gesperrt=gesperrt)
    # Kg-/Artikel-Statistik im Hintergrund mitschreiben (Nice-to-have, blockiert
    # bei Schreibfehlern - z.B. Netzlaufwerk kurz weg - NIE den eigentlichen
    # Export, siehe carrier_statistik.log_lauf()/log_artikel()). Kg nur fuer die
    # carrier-zugeordneten Rechnungen (dieselbe Basis wie die Carrier-CSVs),
    # Artikelanzahl fuer ALLE verarbeiteten Rechnungen (ein Adressfehler
    # aendert nichts an der bestellten Menge).
    def _stat(fn, *a, **kw):
        # Doppelte Absicherung (die log_*-Funktionen fangen selbst schon alles ab): eine
        # Statistik darf den Export NIE zwischen Carrier-CSV und Archivierung abbrechen -
        # sonst bleiben die Rechnungen im Pool und ein Wiederholungslauf wuerde Pickliste
        # und DHL-Label-Zeilen doppelt erzeugen.
        try:
            return fn(*a, **kw)
        except Exception:
            return 0

    del carrier_statistik.SCHREIB_WARNUNGEN[:]
    kg_geloggt = _stat(carrier_statistik.log_lauf, ergebnisse, gesperrt=gesperrt)
    artikel_geloggt = _stat(carrier_statistik.log_artikel, rechnungen)
    verkaeufe_geloggt = _stat(carrier_statistik.log_verkaeufe, rechnungen)
    try:
        carrier_statistik.merke_stueckfaktoren(rechnungen)
    except Exception:                                  # Nice-to-have, darf den Export NIE stoeren
        pass

    statistik_nachtrag = list(carrier_statistik.SCHREIB_WARNUNGEN)
    verschoben, archiv_fehler, archiv_ziel = 0, [], None
    if archiv_ordner:
        verschoben, archiv_fehler, archiv_ziel = packliste.archiviere(rechnungen, archiv_ordner)

    return {
        "pickliste": ausgabe_pfad, "anzahl": len(rechnungen), "gruppen": gruppen,
        "wc_neu": wc_neu, "wc_kopie": wc_kopie,
        "carrier_dateien": carrier_dateien, "kg_geloggt": kg_geloggt,
        "carrier_gesperrt": carrier_gesperrt, "bruecken": bruecken,
        "artikel_geloggt": artikel_geloggt, "verkaeufe_geloggt": verkaeufe_geloggt,
        "archiviert": verschoben, "archiv_fehler": archiv_fehler, "archiv_ziel": archiv_ziel,
        "statistik_nachtrag": statistik_nachtrag,
    }


def _fehlerzeile(datei, text, rnr=""):
    adr = regeln.analysiere_adresse([])
    return {"rnr": rnr, "datei": datei, "adresse": adr, "kennungen": [],
            "gewicht": None, "carrier": None, "ausland": False, "grund": "",
            "fehler": [text], "hinweise": [], "status": "fehler", "quelle": "",
            "pakete": None, "sig": None}


def zaehle(ergebnisse):
    """(z, fehler, hinweise) - z ist {gruppen_schluessel: anzahl}, fehler/
    hinweise sind Gesamtzahlen. Eine Rechnung kann in fehler UND hinweise
    gleichzeitig gezaehlt werden (siehe filter_treffer()); quittierte
    Hinweise (siehe hat_offenen_hinweis()) zaehlen nicht mehr mit."""
    z = {k: 0 for k, _ in GRUPPEN}
    fehler = hinweise = 0
    for b in ergebnisse:
        k = gruppen_schluessel(b)
        if k is None:
            fehler += 1
        else:
            z[k] = z.get(k, 0) + 1
        if hat_offenen_hinweis(b):
            hinweise += 1
    return z, fehler, hinweise


def detailtext(b):
    a = b["adresse"]
    zeilen = ["Rechnung:  %s   (%s)" % (b["rnr"] or "?", b["datei"])]
    zeilen.append("Kennung:   %s" % (", ".join(b["kennungen"]) or "-"))
    g = b["gewicht"]
    zeilen.append("Gewicht:   %s%s" % (
        ("%.3f kg" % g).replace(".", ",") if g is not None else "-",
        ("   (manuell korrigiert, Rechnung: %s kg)" % ("%.3f" % b["gewicht_rechnung"]).replace(".", ","))
        if b.get("gewicht_bearbeitet") and b.get("gewicht_rechnung") is not None else ""))
    if b.get("pakete"):
        zeilen.append("Pakete:    %s (%d DHL-Sendungen, gleiche Rechnungsnummer als Referenz)"
                      % (" + ".join(("%.3f kg" % p).replace(".", ",") for p in b["pakete"]),
                         len(b["pakete"])))
    zeilen.append("Carrier:   %s%s" % (
        b["carrier"] or "-", "  (Ausland)" if b["carrier"] and b["ausland"] else ""))
    if b["grund"]:
        zeilen.append("Grund:     %s" % b["grund"])
    zeilen.append("")
    zeilen.append("Adresse (manuell bearbeitet):" if b.get("adresse_bearbeitet")
                  else "Adresse laut Auswertung:")
    zeilen.append("  Name:     %s" % (a["name"] or "-"))
    for z in a["zusatz"]:
        zeilen.append("  Zusatz:   %s" % z)
    zeilen.append("  Straße:   %s   Hausnr.: %s" % (a["strasse"] or "-", a["hausnr"] or "-"))
    zeilen.append("  PLZ/Ort:  %s %s   Land: %s" % (a["plz"], a["ort"], a["land"] or "?"))
    if b["fehler"]:
        zeilen.append("")
        zeilen.append("FEHLER (blockiert den Export):")
        zeilen += ["  - " + f for f in b["fehler"]]
    if b["hinweise"]:
        zeilen.append("")
        zeilen.append("Hinweise (quittiert - vom Nutzer bestätigt):"
                      if b.get("quittiert") else "Hinweise:")
        zeilen += ["  - " + h for h in b["hinweise"]]
    return "\n".join(zeilen)


def _frage_gewicht(root, titel, prompt, minvalue, maxvalue, initialvalue=None):
    """Fragt ein Gewicht in kg ab - anders als simpledialog.askfloat() (das
    NUR den englischen Punkt als Dezimaltrennzeichen versteht und bei einem
    deutschen Komma die kryptische Meldung "Not a floating point value"
    zeigt) akzeptiert dieser Dialog sowohl Komma als auch Punkt. Fragt bei
    ungueltiger Eingabe (kein Zahlenformat ODER ausserhalb min/max) mit einer
    klaren deutschen Fehlermeldung erneut, bis eine gueltige Zahl eingegeben
    oder abgebrochen wird (dann None)."""
    vorgabe = ("%.3f" % initialvalue).replace(".", ",") if initialvalue is not None else None
    while True:
        text = simpledialog.askstring(titel, prompt, parent=root, initialvalue=vorgabe)
        if text is None:
            return None
        text_bereinigt = text.strip().replace(",", ".")
        try:
            wert = float(text_bereinigt)
            if wert != wert:                    # "nan" passiert sonst beide Grenzvergleiche
                raise ValueError
        except ValueError:
            messagebox.showerror(titel,
                                 "\"%s\" ist keine gültige Zahl. Bitte z.B. 25,5 oder "
                                 "25.5 eingeben." % text)
            vorgabe = text
            continue
        if wert < minvalue or wert > maxvalue:
            messagebox.showerror(
                titel, "Wert muss zwischen %s und %s kg liegen."
                % (("%.3f" % minvalue).replace(".", ","), ("%.1f" % maxvalue).replace(".", ",")))
            vorgabe = text
            continue
        return wert


# ==========================================================================
# GUI
# ==========================================================================

def _rv_lade_config():
    """(rechnungsversand-Modul, cfg, fehlertext). Ohne Konfigurationsdatei: (None, None, "") = Funktion aus."""
    import json
    if not os.path.exists(RECHNUNGSVERSAND_CONFIG):
        return None, None, ""
    try:
        import rechnungsversand as rv
        with open(RECHNUNGSVERSAND_CONFIG, encoding="utf-8-sig") as f:
            cfg = json.load(f)
        if not isinstance(cfg, dict) or not cfg.get("ausgabe_ordner"):
            raise ValueError("ausgabe_ordner fehlt")
        return rv, cfg, ""
    except Exception as e:
        return None, None, "%s: %s" % (os.path.basename(RECHNUNGSVERSAND_CONFIG), e)


def rv_status_text(st, cfg=None, jetzt=None, n_offen=None):
    """(Text, Art) fuer die Statuszeile; Art: ok | warn | fehler | neutral. n_offen (Anzahl offener Faelle) ersetzt
    die "unklar"-Zahl des letzten Laufs - offene Faelle bleiben bis zur Erledigung sichtbar."""
    jetzt = jetzt or datetime.now()
    cfg = cfg or {}
    if not st:
        return "Rechnungsversand: noch kein Lauf", "neutral"
    if st.get("laeuft_bereits"):
        return "Rechnungsversand: läuft gerade", "neutral"
    try:
        z = datetime.strptime(st.get("zeit", ""), "%Y-%m-%d %H:%M:%S")
        wann = (z.strftime("%H:%M") if z.date() == jetzt.date() else z.strftime("%d.%m. %H:%M"))
    except ValueError:
        z, wann = None, "?"
    if st.get("fehler"):
        return "Rechnungsversand %s: FEHLER - %s" % (wann, str(st["fehler"])[:80]), "fehler"
    modus = st.get("modus", "")
    n_ges, n_ent = st.get("gesendet", 0), st.get("entworfen", 0)
    wuerde = st.get("zaehler", {}).get("würde senden", 0)
    unklar, fehler = st.get("unklar", 0), st.get("fehlerzahl", 0)
    if modus == "senden" and str(st.get("zaehler", {})).find("TEST gesendet") >= 0:
        txt = "Rechnungsversand %s (TEST): %d an Testadresse" % (wann, n_ges)
    elif modus == "senden":
        txt = "Rechnungsversand %s: %d gesendet" % (wann, n_ges)
    elif modus == "entwurf":
        txt = "Rechnungsversand %s (Entwürfe): %d" % (wann, n_ent)
    else:
        txt = "Rechnungsversand %s (Probelauf): %d würden gesendet" % (wann, wuerde)
    art = "ok"
    if n_offen is not None:
        unklar = n_offen
    if unklar:
        txt += ", %d offen" % unklar if n_offen is not None else ", %d unklar" % unklar
        art = "warn"
    if fehler:
        txt += ", %d Fehler" % fehler
        art = "fehler"
    # Geplanter Lauf verpasst? (Werktag, 30 Min nach der Uhrzeit, noch kein Lauf heute)
    uhr = str(cfg.get("lauf_uhrzeit", "15:00"))
    try:
        h, m = [int(x) for x in uhr.split(":")]
        faellig = jetzt.replace(hour=h, minute=m, second=0, microsecond=0) + timedelta(minutes=30)
        if jetzt.weekday() < 5 and jetzt > faellig and (z is None or z.date() < jetzt.date()):
            return "Rechnungsversand: heute noch kein Lauf (geplant %s)" % uhr, "warn"
    except ValueError:
        pass
    return txt, art


def _rechnungsversand_dialog(root, rv, cfg, nach_lauf=None):
    """Fenster 'Rechnungsversand': Ergebnisse des letzten Laufs, Knoepfe Pruefen / Entwuerfe / Jetzt senden."""
    import queue as _queue
    aus = cfg["ausgabe_ordner"]
    dlg = tk.Toplevel(root)
    dlg.title("Rechnungsversand (Onlineshop + eBay, nie Amazon)")
    dlg.configure(bg=BG)
    dlg.geometry("1020x640")
    dlg.transient(root)
    _dunkle_titelleiste(dlg)
    farben = {"ok": GRUEN, "warn": GOLD, "fehler": ROT, "neutral": MUTED}
    status_lbl = tk.Label(dlg, text="", bg=BG, fg=FG, font=("Segoe UI", 12, "bold"), anchor="w", justify="left")
    status_lbl.pack(fill="x", padx=12, pady=(10, 2))
    modus_lbl = tk.Label(dlg, bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="w")
    modus_lbl.pack(fill="x", padx=12)
    nur_var = tk.BooleanVar(value=False)
    ansicht_var = tk.StringVar(value="lauf")
    leiste = ttk.Frame(dlg)
    leiste.pack(fill="x", padx=12, pady=(4, 0))
    ttk.Radiobutton(leiste, text="Letzter Lauf", value="lauf", variable=ansicht_var,
                    command=lambda: fuelle()).pack(side="left")
    rb_offen = ttk.Radiobutton(leiste, text="Offene Fälle", value="offen", variable=ansicht_var,
                               command=lambda: fuelle())
    rb_offen.pack(side="left", padx=(12, 24))
    ttk.Checkbutton(leiste, text="Nur Unklares / Fehler anzeigen", variable=nur_var,
                    command=lambda: fuelle()).pack(side="left")
    spalten = ("rnr", "kanal", "entscheidung", "grund", "empfaenger")
    tv = ttk.Treeview(dlg, columns=spalten, show="headings", selectmode="browse")
    for sp, txt, br in (("rnr", "Rechnung", 90), ("kanal", "Kanal", 70), ("entscheidung", "Entscheidung", 170),
                        ("grund", "Grund", 460), ("empfaenger", "Empfänger", 210)):
        tv.heading(sp, text=txt)
        tv.column(sp, width=br, anchor="w")
    tv.tag_configure("gesendet", foreground=GRUEN)
    tv.tag_configure("sendet", foreground="#64B5F6")
    tv.tag_configure("amazon", foreground=MUTED)
    tv.tag_configure("unklar", foreground=GOLD)
    tv.tag_configure("fehler", foreground=ROT)
    sb = ttk.Scrollbar(dlg, orient="vertical", command=tv.yview)
    tv.configure(yscrollcommand=sb.set)
    unten = ttk.Frame(dlg)
    unten.pack(side="bottom", fill="x", padx=10, pady=8)
    sb.pack(side="right", fill="y", pady=6)
    tv.pack(fill="both", expand=True, padx=(12, 0), pady=6)
    busy = {"an": False}
    q = _queue.Queue()

    def rang(z):
        e = z["entscheidung"]
        if e.startswith("FEHLER"):
            return 0
        if e.startswith("NICHT gesendet") and "Amazon" not in e and "bereits" not in e:
            return 1
        if e in ("gesendet", "würde senden", "Entwurf erstellt"):
            return 2
        return 3

    def fuelle():
        st = rv.lade_status(aus)
        offen = rv.lade_offen(aus)
        text, art = rv_status_text(st, cfg, n_offen=len(offen))
        status_lbl.configure(text=text, fg=farben[art])
        rb_offen.configure(text="Offene Fälle (%d)" % len(offen))
        if ansicht_var.get() == "offen":
            modus_lbl.configure(text="Nicht versendete Rechnungen - bleiben hier, bis sie \"Erledigt\" (z.B. von Hand "
                                     "verschickt) oder per \"Trotzdem senden\" versendet sind.")
            tv.delete(*tv.get_children())
            for f in sorted(offen.values(), key=lambda f: f.get("rnr", "")):
                tag = "fehler" if (f.get("entscheidung") or "").startswith("FEHLER") else "unklar"
                tv.insert("", "end", iid="offen_" + f["rnr"],
                          values=(f["rnr"], f.get("kanal", ""), "offen seit %s" % f.get("erstmals", "?"),
                                  f.get("grund", ""), f.get("empfaenger", "")), tags=(tag,))
            return
        modus_lbl.configure(text="Eingestellter Modus: %s   |   Sendung wird nur im Modus \"senden\" freigegeben   |   "
                                 "geplanter Lauf: täglich %s Uhr" % (cfg.get("modus", "bericht"),
                                                                    cfg.get("lauf_uhrzeit", "15:00")))
        tv.delete(*tv.get_children())
        for z in sorted((st or {}).get("ergebnisse", []), key=lambda z: (rang(z), z["rnr"])):
            if nur_var.get() and rang(z) > 1:
                continue
            e = z["entscheidung"]
            tag = ("fehler" if e.startswith("FEHLER") else "gesendet" if e == "gesendet" or e.startswith("TEST")
                   else "sendet" if e in ("würde senden", "Entwurf erstellt")
                   else "amazon" if "Amazon" in e or "bereits" in e or e.startswith(("zurückgestellt", "ausgeschlossen", "ignoriert")) else "unklar")
            tv.insert("", "end", values=(z["rnr"], z["kanal"], e, z["grund"], z["empfaenger"]), tags=(tag,))
        if st and st.get("fehler"):
            tv.insert("", 0, values=("-", "-", "FEHLER", st["fehler"], ""), tags=("fehler",))

    def lauf_async(modus, dann=None):
        if busy["an"]:
            return
        busy["an"] = True
        status_lbl.configure(text="Läuft ... (%s)" % modus, fg=MUTED)
        for b in knoepfe:
            b.configure(state="disabled")

        def arbeit():
            try:
                q.put(("fertig", rv.fuehre_aus(cfg, modus, "manuell"), dann))
            except Exception as e:
                q.put(("fehler", str(e), dann))
        threading.Thread(target=arbeit, daemon=True).start()
        dlg.after(200, abfrage)

    def abfrage():
        try:
            art, wert, dann = q.get_nowait()
        except _queue.Empty:
            dlg.after(200, abfrage)
            return
        busy["an"] = False
        for b in knoepfe:
            b.configure(state="normal")
        if art == "fehler":
            messagebox.showerror("Rechnungsversand", wert, parent=dlg)
        elif wert.get("laeuft_bereits"):
            messagebox.showinfo("Rechnungsversand", "Es läuft gerade ein anderer Lauf (z.B. die geplante Aufgabe). "
                                                    "Bitte später erneut versuchen.", parent=dlg)
        fuelle()
        if nach_lauf:
            nach_lauf()
        if art == "fertig" and dann and not wert.get("laeuft_bereits") and not wert.get("fehler"):
            dann(wert)

    def pruefen():
        lauf_async("bericht")

    def entwuerfe():
        lauf_async("entwurf")

    def senden_nach_pruefung(st):
        erg = st.get("ergebnisse", [])
        wuerde = [z for z in erg if z["entscheidung"] == "würde senden"]
        if not wuerde:
            messagebox.showinfo("Rechnungsversand", "Nichts zu senden.", parent=dlg)
            return
        n_shop = sum(1 for z in wuerde if z["kanal"] == "SHOP")
        n_ebay = sum(1 for z in wuerde if z["kanal"] == "EBAY")
        n_sonst = len(wuerde) - n_shop - n_ebay
        n_amz = sum(1 for z in erg if "Amazon" in z["entscheidung"])
        n_unklar = st.get("unklar", 0)
        test_an = (cfg.get("test_empfaenger") or "").strip()
        wohin = ("als TEST an %s (NICHT an die Kunden)" % test_an) if test_an else "an die Kunden"
        if messagebox.askyesno("Rechnungsversand - jetzt senden?",
                               "%d Rechnung(en) werden JETZT per E-Mail %s versendet:\n   Onlineshop: %d\n   "
                               "eBay: %d\n   Sonstige: %d\n\nNicht gesendet: Amazon %d, unklar %d.\n\nJetzt senden?"
                               % (len(wuerde), wohin, n_shop, n_ebay, n_sonst, n_amz, n_unklar),
                               icon="warning", default=messagebox.NO, parent=dlg):
            lauf_async("senden")

    def senden():
        if cfg.get("modus") != "senden":
            messagebox.showinfo("Rechnungsversand",
                                "Der Versand ist noch nicht freigegeben.\nIn rechnungsversand_config.json steht "
                                "modus = \"%s\" (Freigabe nur mit \"senden\")." % cfg.get("modus", "bericht"),
                                parent=dlg)
            return
        lauf_async("bericht", dann=senden_nach_pruefung)

    def gewaehlter_fall():
        sel = tv.selection()
        if ansicht_var.get() != "offen" or not sel or not str(sel[0]).startswith("offen_"):
            messagebox.showinfo("Rechnungsversand", "Bitte oben \"Offene Fälle\" wählen und eine Rechnung anklicken.",
                                parent=dlg)
            return None
        return rv.lade_offen(aus).get(str(sel[0])[len("offen_"):])

    def erledigt():
        f = gewaehlter_fall()
        if not f:
            return
        if messagebox.askyesno("Rechnungsversand - erledigt?",
                               "Rechnung %s als ERLEDIGT markieren (z.B. von Hand verschickt oder soll nicht verschickt "
                               "werden)?\n\nSie verschwindet aus den offenen Fällen und wird nie automatisch versendet."
                               % f["rnr"], default=messagebox.NO, parent=dlg):
            try:
                rv.markiere_erledigt(cfg, f["rnr"])
            except OSError as e:
                messagebox.showerror("Rechnungsversand", "Konnte nicht speichern: %s" % e, parent=dlg)
            fuelle()
            if nach_lauf:
                nach_lauf()

    def doch_senden():
        f = gewaehlter_fall()
        if not f:
            return
        from tkinter import simpledialog
        adr = simpledialog.askstring("Rechnungsversand - trotzdem senden",
                                     "Rechnung %s\nGrund: %s\n\nAn diese E-Mail-Adresse senden:"
                                     % (f["rnr"], f.get("grund", "")),
                                     initialvalue=f.get("empfaenger", ""), parent=dlg)
        if not adr:
            return
        adr = adr.strip()
        fehlt = rv.pruefe_adresse(adr)
        if fehlt:
            messagebox.showwarning("Rechnungsversand", "Nicht gesendet: %s." % fehlt, parent=dlg)
            return
        test_an = (cfg.get("test_empfaenger") or "").strip()
        hinweis = ("\n\nACHTUNG: Testbetrieb - die Mail geht an %s." % test_an) if test_an else ""
        if not messagebox.askyesno("Rechnungsversand - jetzt senden?",
                                   "Rechnung %s JETZT an %s senden?%s" % (f["rnr"], adr, hinweis),
                                   icon="warning", default=messagebox.NO, parent=dlg):
            return
        status_lbl.configure(text="Sende Rechnung %s ..." % f["rnr"], fg=MUTED)
        dlg.update_idletasks()
        try:
            ok, txt = rv.sende_einzeln(cfg, f["rnr"], adr)
        except Exception as e:
            ok, txt = False, str(e)
        (messagebox.showinfo if ok else messagebox.showwarning)(
            "Rechnungsversand", ("Rechnung %s: %s" % (f["rnr"], txt)), parent=dlg)
        fuelle()
        if nach_lauf:
            nach_lauf()

    def bericht_oeffnen():
        st = rv.lade_status(aus)
        pfad = (st or {}).get("bericht") or ""
        try:
            os.startfile(pfad if pfad and os.path.exists(pfad) else aus)
        except OSError as e:
            messagebox.showwarning("Rechnungsversand", "Konnte nicht öffnen: %s" % e, parent=dlg)

    knoepfe = [RundButton(unten, text="Prüfen (Bericht)", command=pruefen),
               RundButton(unten, text="Entwürfe erstellen", command=entwuerfe),
               RundButton(unten, text="Jetzt senden ...", command=senden, stil="primaer"),
               RundButton(unten, text="Bericht öffnen", command=bericht_oeffnen)]
    if hasattr(rv, "lade_offen"):
        knoepfe += [RundButton(unten, text="Erledigt", command=erledigt),
                    RundButton(unten, text="Trotzdem senden ...", command=doch_senden)]
    for b in knoepfe:
        b.pack(side="left", padx=(0, 8))
    RundButton(unten, text="Schließen", command=dlg.destroy).pack(side="right")
    fuelle()
    return dlg


def _top_artikel_dialog(root, zeilen):
    """Fenster 'Top-Artikel': Bestseller-Liste aus den Artikel-Verkaeufen (zeilen = Ergebnis von
    carrier_statistik._lies_verkaeufe) - Zeitraum und Sortierung waehlbar, Export als CSV."""
    import carrier_statistik as cs
    from datetime import date, timedelta
    from tkinter import filedialog
    dlg = tk.Toplevel(root)
    dlg.title("Top-Artikel")
    dlg.configure(bg=BG)
    dlg.geometry("900x620")
    dlg.transient(root)
    _dunkle_titelleiste(dlg)
    heute = date.today()
    zeitraeume = {
        "Laufender Monat": (heute.replace(day=1).isoformat(), None),
        "Letzte 30 Tage": ((heute - timedelta(days=30)).isoformat(), None),
        "Laufendes Jahr": (heute.replace(month=1, day=1).isoformat(), None),
        "Alles": (None, None),
    }
    zr_var = tk.StringVar(value="Laufender Monat")
    so_var = tk.StringVar(value="bestellungen")
    kopf = ttk.Frame(dlg)
    kopf.pack(fill="x", padx=10, pady=(10, 4))
    ttk.Label(kopf, text="Zeitraum:").pack(side="left")
    box = ttk.Combobox(kopf, textvariable=zr_var, values=list(zeitraeume), state="readonly", width=18)
    box.pack(side="left", padx=(6, 16))
    ttk.Label(kopf, text="Sortieren nach:").pack(side="left")
    for wert, text in (("bestellungen", "Bestellungen"), ("menge", "Stückzahl"), ("umsatz", "Umsatz")):
        ttk.Radiobutton(kopf, text=text, value=wert, variable=so_var).pack(side="left", padx=(8, 0))
    text = tk.Text(dlg, font=("Consolas", 10), wrap="none", bg=CARD, fg=FG, relief="flat",
                   insertbackground=FG, selectbackground=ORANGE, selectforeground=BG)
    sb = ttk.Scrollbar(dlg, orient="vertical", command=text.yview)
    text.configure(yscrollcommand=sb.set)
    unten = ttk.Frame(dlg)
    unten.pack(side="bottom", fill="x", padx=10, pady=8)
    sb.pack(side="right", fill="y")
    text.pack(fill="both", expand=True, padx=(10, 0), pady=4)

    def auswahl(n):
        von, bis = zeitraeume[zr_var.get()]
        return cs.top_artikel(von=von, bis=bis, sortierung=so_var.get(), n=n, zeilen=zeilen)

    def aktualisiere(*_a):
        titel = "Meistverkaufte Artikel - %s, nach %s (Menge wie auf der Rechnung)" % (
            zr_var.get(), cs.SORTIERUNG[so_var.get()])
        text.configure(state="normal")
        text.delete("1.0", "end")
        text.insert("1.0", cs.top_text(auswahl(50), titel))
        text.configure(state="disabled")

    def speichern():
        name = "Artikel-Ranking_%s_%s.csv" % (zr_var.get().replace(" ", "-"), heute.isoformat())
        pfad = filedialog.asksaveasfilename(parent=dlg, defaultextension=".csv", initialfile=name,
                                            filetypes=[("CSV (Excel)", "*.csv")])
        if not pfad:
            return
        try:
            cs.schreibe_ranking_csv(pfad, auswahl(None))
        except OSError as e:
            messagebox.showerror("Top-Artikel", "Konnte nicht speichern: %s" % e, parent=dlg)
            return
        messagebox.showinfo("Top-Artikel", "Gespeichert: %s" % pfad, parent=dlg)

    box.bind("<<ComboboxSelected>>", aktualisiere)
    so_var.trace_add("write", aktualisiere)
    RundButton(unten, text="Als CSV speichern", command=speichern).pack(side="left")
    RundButton(unten, text="Schließen", command=dlg.destroy).pack(side="right")
    ttk.Label(unten, text="%d Positionszeilen in der Datenbasis" % len(zeilen),
              foreground=MUTED).pack(side="left", padx=14)
    aktualisiere()


def _adress_dialog(root, a, rnr):
    """Modaler Dialog 'Adresse bearbeiten' - Felder mit den aktuell ausgewerteten
    Werten vorbelegt. Rueckgabe: dict der Felder (name, zusatz[Liste], strasse,
    hausnr, ortsteil, plz, ort, land) oder None bei Abbruch."""
    dlg = tk.Toplevel(root)
    dlg.title("Adresse bearbeiten - Rechnung %s" % (rnr or "?"))
    dlg.configure(bg=BG)
    dlg.transient(root)
    dlg.resizable(False, False)
    _dunkle_titelleiste(dlg)
    zusatz = list(a.get("zusatz") or [])
    felder = [
        ("name", "Name", a.get("name", "")),
        ("z1", "Zusatz 1 (Firma/c/o)", zusatz[0] if len(zusatz) > 0 else ""),
        ("z2", "Zusatz 2", zusatz[1] if len(zusatz) > 1 else ""),
        ("strasse", "Straße", a.get("strasse", "")),
        ("hausnr", "Hausnummer", a.get("hausnr", "")),
        ("ortsteil", "Ortsteil (optional)", a.get("ortsteil", "")),
        ("plz", "PLZ", a.get("plz", "")),
        ("ort", "Ort", a.get("ort", "")),
        ("land", "Land (2 Buchstaben, z.B. DE/AT)", a.get("land", "")),
    ]
    if len(zusatz) > 2:                       # weitere Zusatzzeilen nicht verlieren
        felder[2] = ("z2", "Zusatz 2", " | ".join(zusatz[1:]))
    vars_ = {}
    for i, (key, label, wert) in enumerate(felder):
        ttk.Label(dlg, text=label).grid(row=i, column=0, sticky="w", padx=(12, 8), pady=3)
        v = tk.StringVar(value=wert)
        vars_[key] = v
        e = tk.Entry(dlg, textvariable=v, width=42, bg=CARD, fg=FG, insertbackground=FG,
                     relief="flat", highlightthickness=1, highlightbackground=BORDER,
                     highlightcolor=ORANGE)
        e.grid(row=i, column=1, padx=(0, 12), pady=3)
        if key == "hausnr":
            e.focus_set()
            e.select_range(0, "end")
    ergebnis = {"werte": None}

    def ok(_evt=None):
        w = {k: v.get().strip() for k, v in vars_.items()}
        ergebnis["werte"] = {
            "name": w["name"], "zusatz": [w["z1"], w["z2"]], "strasse": w["strasse"],
            "hausnr": w["hausnr"], "ortsteil": w["ortsteil"], "plz": w["plz"],
            "ort": w["ort"], "land": w["land"]}
        dlg.destroy()

    knoepfe_f = ttk.Frame(dlg)
    knoepfe_f.grid(row=len(felder), column=0, columnspan=2, pady=10)
    RundButton(knoepfe_f, text="Übernehmen", command=ok).pack(side="left", padx=6)
    RundButton(knoepfe_f, text="Abbrechen", command=dlg.destroy).pack(side="left", padx=6)
    dlg.bind("<Return>", ok)
    dlg.bind("<Escape>", lambda _e: dlg.destroy())
    dlg.grab_set()
    root.wait_window(dlg)
    return ergebnis["werte"]


def gui():
    root = tk.Tk()
    import packliste
    root.title("Carrier-Dashboard  (Version %s / Regeln %s / Pickliste %s)"
               % (VERSION, regeln.VERSION, getattr(packliste, "VERSION", "?")))
    root.geometry("1100x720")
    root.configure(bg=BG)
    _dunkle_titelleiste(root)
    _dunkles_theme(root)
    if os.path.exists(ICON_PFAD):
        try:
            root.iconbitmap(ICON_PFAD)
        except Exception:
            pass                      # z.B. falsches Format - Fenster laeuft trotzdem
    if CONFIG_FEHLER:
        root.after(300, lambda: messagebox.showwarning(
            "Carrier-Dashboard - Konfiguration",
            "Die Konfigurationsdatei konnte nicht gelesen werden - es gelten die "
            "STANDARD-Ordner (nicht die der Konfiguration)!\n\n%s" % CONFIG_FEHLER))

    pool_anz = tk.StringVar(value="")
    status_var = tk.StringVar(value="Noch nicht zugeordnet.")
    ergebnisse = []
    rechnungen_roh = []
    q = queue.Queue()
    laeuft = {"an": False}
    export_info = {"uebersprungen": 0, "verarbeitete_indizes": set()}
    filter_state = {"schluessel": None}
    # rnr -> Hinweistexte, die der Nutzer per Button quittiert hat (nur genau
    # DIESE Texte gelten nach einem neuen Lauf weiter als quittiert; ein neu
    # hinzugekommener Hinweis macht die Zeile wieder offen) -
    # bleibt ueber einen erneuten Schritt-1-Lauf hinweg erhalten (wird nach
    # jedem Lese-Lauf erneut angewendet, siehe abfrage()), damit ein Nachlade-
    # Lauf mit neuen PDFs nicht bereits quittierte Hinweise wieder aufleben
    # laesst. Nur fuer die aktuelle GUI-Sitzung (kein Speichern auf Platte).
    quittiert = {}
    # rnr -> manuell korrigierte Adresszeilen (Button "Adresse bearbeiten"); wird
    # nach jedem Schritt-1-Lauf erneut angewendet, damit die Nachtragung (z.B.
    # Hausnummer nach Rueckfrage beim Kunden) nicht verloren geht.
    adress_korrekturen = {}
    # rnr -> von Hand korrigiertes Sendungsgewicht in kg (Button "Gewicht bearbeiten")
    gewicht_korrekturen = {}
    auto = {"gesehen": {}, "letzte": 0.0}     # Zustand des automatischen Einlesens
    busy = {"n": 0}                           # >0: Dialog/Schritt-2-Vorbereitung offen

    def mit_busy(fn):
        """Waehrend ein Dialog offen ist (Adresse/Paket/Schritt 2) darf das
        automatische Einlesen die Tabelle NICHT umsortieren - die Dialoge halten
        Zeilenindizes bzw. -objekte fest."""
        busy["n"] += 1
        try:
            fn()
        finally:
            busy["n"] -= 1

    # --- Kopf: Pool-Ordner (fest, nur zur Information) + Zaehler -------------
    # Die Ordner sind bewusst NICHT hier waehlbar, siehe Modul-Kopf/Konstanten
    # oben - der Platz bleibt frei fuer spaetere Erweiterungen.
    kopf = ttk.Frame(root, padding=8)
    kopf.pack(fill="x")
    zaehler = tk.Label(kopf, textvariable=pool_anz, font=("Segoe UI", 18, "bold"),
                       anchor="w", bg=BG, fg=FG)
    zaehler.pack(anchor="w", pady=(8, 0))

    # --- Umsatz-Ueberwachung (2026-12-04b) ------------------------------------
    try:
        import umsatz_ueberwachung as uu
    except Exception:                  # Modul fehlt (nicht eingespielt) -> Zeile bleibt leer
        uu = None
    umsatz_var = tk.StringVar(value="")
    umsatz_lbl = tk.Label(kopf, textvariable=umsatz_var, font=("Segoe UI", 11, "bold"),
                          anchor="w", bg=BG, fg=MUTED, cursor="hand2")
    umsatz_lbl.pack(anchor="w", pady=(2, 0))
    # erg = letztes Pruefergebnis; ausgeblendet = (datum, Artikel) - gilt nur, solange heute dieselben Artikel melden
    umsatz = {"erg": None, "neu": None, "ausgeblendet": None}

    def _umsatz_schluessel(e):
        return (datetime.now().date(), tuple(sorted(w["anzeige"] for w in e["warnungen"])))

    def zeige_umsatz():
        e = umsatz["erg"]
        if e is None:
            umsatz_var.set("")
            return
        if e["warnungen"] and umsatz["ausgeblendet"] != _umsatz_schluessel(e):
            umsatz_var.set(uu.kurztext(e))
            umsatz_lbl.configure(fg=ORANGE)
        elif e["warnungen"]:
            umsatz_var.set("Umsatz-Überwachung: Rückgang für heute ausgeblendet (Klick für Details)")
            umsatz_lbl.configure(fg=MUTED)
        else:
            umsatz_var.set(uu.kurztext(e))
            umsatz_lbl.configure(fg=MUTED)

    def umsatz_klick(_ev=None):
        e = umsatz["erg"]
        if e is None or not (e["ergebnisse"] or e["hinweis"]):
            return
        text = uu.detailtext(e)
        if e["warnungen"] and umsatz["ausgeblendet"] != _umsatz_schluessel(e):
            if messagebox.askyesno("Umsatz-Überwachung", text + "\n\nHinweis für heute ausblenden?",
                                   icon="warning"):
                umsatz["ausgeblendet"] = _umsatz_schluessel(e)
        else:
            messagebox.showinfo("Umsatz-Überwachung",
                                text + "\n\nÜberwachte Artikel und Schwelle:\n" + uu.UEBERWACHUNG_DATEI)
        zeige_umsatz()

    umsatz_lbl.bind("<Button-1>", umsatz_klick)

    def umsatz_pruefen():
        """Liest Konfiguration + Verkaeufe im Hintergrund (Netzlaufwerk) - darf NIE stoeren."""
        def arbeit():
            try:
                umsatz["neu"] = uu.pruefe_datei()
            except Exception:
                umsatz["neu"] = None

        umsatz["neu"] = "laeuft"
        threading.Thread(target=arbeit, daemon=True).start()
        root.after(1000, umsatz_abholen)
        root.after(UMSATZ_MS, umsatz_pruefen)

    def umsatz_abholen(n=0):
        if umsatz["neu"] == "laeuft":
            if n < 300:                              # hoechstens 5 Minuten warten
                root.after(1000, lambda: umsatz_abholen(n + 1))
            return
        umsatz["erg"] = umsatz["neu"]
        zeige_umsatz()

    if uu is not None:
        root.after(3000, umsatz_pruefen)

    def aktualisiere_zaehler():
        if os.path.isdir(POOL_ORDNER):
            n = len(glob.glob(os.path.join(POOL_ORDNER, "*.pdf")))
            pool_anz.set("Rechnungen im Pool: %d" % n)
        else:
            pool_anz.set("Pool-Ordner nicht gefunden: %s" % POOL_ORDNER)

    def tick():
        if not laeuft["an"]:
            aktualisiere_zaehler()
        rv_aktualisieren()
        root.after(REFRESH_MS, tick)

    # --- Buttons -------------------------------------------------------------
    schritte = ttk.Frame(root, padding=(8, 0))
    schritte.pack(fill="x")
    # Rechnungsversand (optional, nur mit rechnungsversand_config.json): Statuszeile rechts
    rv_mod, rv_cfg, rv_fehler = _rv_lade_config()
    rv_state = {"sig": "-", "dlg": None}
    rv_farben = {"ok": GRUEN, "warn": GOLD, "fehler": ROT, "neutral": MUTED}
    rv_lbl = tk.Label(schritte, text="", bg=BG, fg=MUTED, cursor="hand2", font=("Segoe UI", 10, "bold"))

    def rv_dialog_oeffnen(_e=None):
        if rv_mod is None:
            messagebox.showwarning("Rechnungsversand", "Konfiguration nicht lesbar:\n%s" % rv_fehler)
            return
        d = rv_state["dlg"]
        if d is not None:
            try:
                if d.winfo_exists():
                    d.lift()
                    return
            except tk.TclError:
                pass
        rv_state["dlg"] = _rechnungsversand_dialog(root, rv_mod, rv_cfg, nach_lauf=rv_aktualisieren)

    def rv_aktualisieren():
        if rv_mod is None:
            if rv_fehler:
                rv_lbl.configure(text="Rechnungsversand: Konfiguration fehlerhaft", fg=ROT)
            return
        st = rv_mod.lade_status(rv_cfg["ausgabe_ordner"])
        n_off = len(rv_mod.lade_offen(rv_cfg["ausgabe_ordner"])) if hasattr(rv_mod, "lade_offen") else None
        text, art = rv_status_text(st, rv_cfg, n_offen=n_off)
        rv_lbl.configure(text=text, fg=rv_farben[art])
        sig = (st or {}).get("zeit")
        vorher, rv_state["sig"] = rv_state["sig"], sig
        if vorher != "-" and sig and sig != vorher and (st.get("quelle") == "geplant"):
            d = rv_state["dlg"]
            offen = False
            try:
                offen = d is not None and d.winfo_exists()
            except tk.TclError:
                pass
            if not offen and (st.get("fehler") or st.get("fehlerzahl") or st.get("unklar")):
                messagebox.showwarning("Rechnungsversand",
                                       "%s\n\nDetails: auf die Zeile oben rechts klicken." % text)

    if rv_mod is not None or rv_fehler:
        rv_lbl.pack(side="right", padx=8)
        rv_lbl.bind("<Button-1>", rv_dialog_oeffnen)
    btn_zuordnen = RundButton(schritte, text="1. Bestellungen zuordnen", stil="primaer")
    btn_zuordnen.pack(side="left")
    btn_export = RundButton(schritte, text="2. Pickliste + CSV erstellen", state="disabled",
                            stil="primaer")
    btn_export.pack(side="left", padx=12)
    ttk.Label(schritte, textvariable=status_var).pack(side="left", padx=12)
    knoepfe = ttk.Frame(root, padding=(8, 8, 8, 0))
    knoepfe.pack(fill="x")

    wartet = {"an": False}

    def im_hintergrund(fn, timeout=20.0, warte_text="Lese Statistik-Dateien ..."):
        """Fuehrt fn (z.B. Lesezugriff auf das Netzlaufwerk mit den Statistik-
        Dateien) in einem Thread aus, waehrend die GUI weiter Ereignisse
        verarbeitet - ein nicht erreichbarer UNC-Pfad kann sonst das ganze
        Fenster minutenlang einfrieren. Rueckgabe (True, wert) oder (False,
        None) bei Fehler/Zeitueberschreitung. Waehrenddessen sind die
        Hauptbuttons gesperrt (kein erneuter Klick moeglich)."""
        erg = {}

        def lauf():
            try:
                erg["wert"] = fn()
            except Exception as e:
                erg["fehler"] = e

        t = threading.Thread(target=lauf, daemon=True)
        t.start()
        fertig = tk.BooleanVar(value=False)
        start = time.monotonic()

        def poll():
            if not t.is_alive() or time.monotonic() - start > timeout:
                fertig.set(True)
            else:
                root.after(50, poll)

        alter_status = status_var.get()
        wartet["an"] = True
        btn_zuordnen.configure(state="disabled")
        btn_export.configure(state="disabled")
        status_var.set(warte_text)
        root.after(50, poll)
        root.wait_variable(fertig)
        wartet["an"] = False
        # Zustand NEU ableiten statt den alten wiederherzustellen: waehrend des
        # Wartens kann ein Lese-/Export-Lauf fertig geworden sein (Handler laufen
        # in der Warte-Ereignisschleife) - ein Zurueckschreiben des alten Zustands
        # wuerde die Buttons dauerhaft sperren bzw. den Fertig-Status ueberschreiben.
        frei = not laeuft["an"]
        btn_zuordnen.configure(state="normal" if frei else "disabled")
        btn_export.configure(state="normal" if frei and ergebnisse else "disabled")
        if status_var.get() == warte_text:
            status_var.set(alter_status)
        if t.is_alive() or "fehler" in erg:
            return False, None
        return True, erg["wert"]

    def zeige_statistik():
        import carrier_statistik
        if wartet["an"]:
            return
        ok, text = im_hintergrund(carrier_statistik.statistik_text)
        if not ok:
            messagebox.showwarning("Carrier-Dashboard - Statistik",
                                   "Die Statistik-Dateien sind gerade nicht erreichbar "
                                   "(Netzlaufwerk?). Bitte spaeter erneut versuchen.")
            return
        messagebox.showinfo("Carrier-Dashboard - Kg-Statistik", text)

    RundButton(knoepfe, text="Statistik", command=zeige_statistik).pack(side="left", padx=(0, 8))

    def zeige_top_artikel():
        import carrier_statistik
        if wartet["an"]:
            return
        ok, zeilen = im_hintergrund(
            lambda: carrier_statistik._lies_verkaeufe(carrier_statistik.ARTIKEL_VERKAEUFE_DATEI))
        if not ok:
            messagebox.showwarning("Carrier-Dashboard - Top-Artikel",
                                   "Die Artikel-Verkäufe sind gerade nicht erreichbar "
                                   "(Netzlaufwerk?). Bitte später erneut versuchen.")
            return
        _top_artikel_dialog(root, zeilen)

    RundButton(knoepfe, text="Top-Artikel", command=zeige_top_artikel).pack(side="left", padx=(0, 8))
    if rv_mod is not None or rv_fehler:
        RundButton(knoepfe, text="Rechnungsversand", command=rv_dialog_oeffnen).pack(side="left", padx=(0, 8))

    def filter_zuruecksetzen():
        wende_filter(None)

    RundButton(knoepfe, text="Alle anzeigen", command=filter_zuruecksetzen).pack(
        side="left", padx=(0, 8))

    btn_quittieren = RundButton(knoepfe, text="Hinweis quittieren", state="disabled")
    btn_quittieren.pack(side="left", padx=(0, 8))
    btn_aufteilen = RundButton(knoepfe, text="Paket aufteilen", state="disabled")
    btn_aufteilen.pack(side="left", padx=(0, 8))
    btn_adresse = RundButton(knoepfe, text="Adresse bearbeiten", state="disabled")
    btn_adresse.pack(side="left", padx=(0, 8))
    btn_gewicht = RundButton(knoepfe, text="Gewicht bearbeiten", state="disabled")
    btn_gewicht.pack(side="left", padx=(0, 8))
    auto_var = tk.BooleanVar(value=True)
    ttk.Checkbutton(knoepfe, text="Neue Rechnungen automatisch einlesen",
                    variable=auto_var).pack(side="left", padx=(12, 0))
    prog = ttk.Progressbar(root, mode="determinate", style="Orange.Horizontal.TProgressbar")
    prog.pack(fill="x", padx=8, pady=(6, 0))

    # --- Zusammenfassung (Kacheln sind klickbar -> Filter, siehe fuelle()) --
    zf = ttk.LabelFrame(root, text="Zuordnung", padding=6)
    zf.pack(fill="x", padx=8, pady=8)
    zlabels = {}
    for i, (k, titel) in enumerate(GRUPPEN + [("FEHLER", "Fehler"), ("HINWEISE", "Hinweise")]):
        titel_lbl = ttk.Label(zf, text=titel, cursor="hand2")
        titel_lbl.grid(row=0, column=i, padx=10)
        lb = tk.Label(zf, text="-", font=("Segoe UI", 16, "bold"), cursor="hand2",
                      bg=BG, fg=FG)
        lb.grid(row=1, column=i, padx=10)
        for w in (titel_lbl, lb):
            w.bind("<Button-1>", lambda _evt, s=k: wende_filter(s))
        zlabels[k] = lb
        zf.columnconfigure(i, weight=1)
    # Ergebnis der Rechnungspruefung (Betraege/Vollstaendigkeit) - ersetzt das
    # "OK" hinter jeder Rechnungsnummer in der Ausgabe der Pickliste_erstellen.bat.
    pruef_lbl = tk.Label(zf, text="", bg=BG, fg=FG, anchor="w", font=("Segoe UI", 9))
    pruef_lbl.grid(row=2, column=0, columnspan=len(GRUPPEN) + 2, sticky="w", padx=10,
                   pady=(6, 0))

    # --- Tabelle + Detail ---------------------------------------------------
    pan = ttk.PanedWindow(root, orient="vertical")
    pan.pack(fill="both", expand=True, padx=8, pady=(0, 8))
    spalten = ("rnr", "carrier", "land", "gewicht", "kennung", "status", "meldung")
    tv = ttk.Treeview(pan, columns=spalten, show="headings", selectmode="browse")
    for sp, titel, br in (("rnr", "Rechnung", 90), ("carrier", "Carrier", 130),
                          ("land", "Land", 50), ("gewicht", "kg", 70),
                          ("kennung", "Kennung", 90), ("status", "Status", 70),
                          ("meldung", "Grund / Meldung", 560)):
        tv.heading(sp, text=titel)
        tv.column(sp, width=br, anchor="w", stretch=(sp == "meldung"))
    tv.tag_configure("fehler", background=ROT_ZEILE, foreground=FG)
    tv.tag_configure("warn", background=GOLD_ZEILE, foreground=FG)
    tv.tag_configure("ok", background=CARD, foreground=FG)
    sb = ttk.Scrollbar(tv, orient="vertical", command=tv.yview)
    tv.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    pan.add(tv, weight=3)
    detail = tk.Text(pan, height=12, font=("Consolas", 10), wrap="word", state="disabled",
                     bg=CARD, fg=FG, insertbackground=FG, relief="flat",
                     selectbackground=ORANGE, selectforeground=BG)
    pan.add(detail, weight=1)

    def leere_detail():
        detail.configure(state="normal")
        detail.delete("1.0", "end")
        detail.configure(state="disabled")

    def zeige_detail(_evt=None):
        sel = tv.selection()
        if not sel:
            btn_quittieren.configure(state="disabled")
            btn_adresse.configure(state="disabled")
            btn_gewicht.configure(state="disabled")
            leere_detail()                      # keine Auswahl -> kein veralteter Text (2026-12-04a)
            return
        idx = int(sel[0])
        b = ergebnisse[idx]
        btn_adresse.configure(state=("normal" if rechnungen_roh[idx] is not None else "disabled"))
        btn_gewicht.configure(state=("normal" if rechnungen_roh[idx] is not None else "disabled"))
        detail.configure(state="normal")
        detail.delete("1.0", "end")
        detail.insert("1.0", detailtext(b))
        detail.configure(state="disabled")
        # Nur quittierbar, wenn die Zeile gerade einen offenen (noch nicht
        # quittierten) Hinweis hat - ein Fehler blockiert weiterhin den
        # Export und wird hier bewusst NICHT wegquittierbar gemacht.
        btn_quittieren.configure(state=("normal" if hat_offenen_hinweis(b) else "disabled"))
        btn_aufteilen.configure(state=("normal" if braucht_paketaufteilung(b) else "disabled"))

    tv.bind("<<TreeviewSelect>>", zeige_detail)

    def quittiere_auswahl():
        sel = tv.selection()
        if not sel:
            return
        idx = int(sel[0])
        b = ergebnisse[idx]
        if not hat_offenen_hinweis(b):
            return
        b["quittiert"] = True
        if b["status"] == "warn":
            b["status"] = "ok"
        if b["rnr"]:
            quittiert[b["rnr"]] = frozenset(b["hinweise"])
        fuelle()

    btn_quittieren.configure(command=quittiere_auswahl)

    def bewerte_mit_korrektur(r, b_alt):
        """Bewertet r mit der gemerkten Adresskorrektur neu (gleiche Validierung
        wie im Original) und uebernimmt die Pool-Duplikat-Hinweise aus b_alt."""
        rnr = r["rnr"]
        if rnr in adress_korrekturen:
            r["adresse_zeilen"] = adress_korrekturen[rnr]
        # Originalgewicht der Rechnung einmalig merken (Rueckkehr zum Rechnungsgewicht
        # = Korrektur wieder entfernen, siehe gewicht_bearbeiten()).
        r.setdefault("gewicht_rechnung", r.get("sendungsgewicht"))
        if rnr in gewicht_korrekturen:
            r["sendungsgewicht"] = gewicht_korrekturen[rnr]
        else:
            r["sendungsgewicht"] = r["gewicht_rechnung"]
        b = regeln.bewerte_rechnung(r)
        b["quelle"] = r.get("quelle", "")
        b["sig"] = b_alt.get("sig")
        b["adresse_bearbeitet"] = rnr in adress_korrekturen
        if rnr in gewicht_korrekturen:
            b["gewicht_bearbeitet"] = True
            b["gewicht_rechnung"] = r["gewicht_rechnung"]
            g0 = r["gewicht_rechnung"]
            b["grund"] += (", Gewicht manuell korrigiert (Rechnung: %s kg)"
                           % (("%.3f" % g0).replace(".", ",") if g0 is not None else "?"))
        dup = [h for h in b_alt["hinweise"] if h.startswith("ACHTUNG: Rechnungsnummer kommt")]
        if dup:
            b["hinweise"] += dup
            if b["status"] == "ok":
                b["status"] = "warn"
        dup_f = [f for f in b_alt["fehler"] if f.startswith(_DUP_FEHLER)]
        if dup_f:                                    # Kopie bleibt Kopie (siehe _markiere_pool_duplikate)
            b["fehler"] += dup_f
            b["dup_kopie"] = True
            b["status"] = "fehler"
        return b

    def adresse_bearbeiten():
        sel = tv.selection()
        if not sel:
            return
        idx = int(sel[0])
        r, b = rechnungen_roh[idx], ergebnisse[idx]
        if r is None:
            return
        if not r.get("rnr"):
            messagebox.showinfo("Carrier-Dashboard", "Ohne Rechnungsnummer nicht bearbeitbar.")
            return
        w = _adress_dialog(root, b["adresse"], r["rnr"])
        if w is None:
            return
        adress_korrekturen[r["rnr"]] = regeln.adresse_zeilen_aus_feldern(
            w["name"], w["zusatz"], w["strasse"], w["hausnr"], w["ortsteil"],
            w["plz"], w["ort"], w["land"])
        idx = next((i for i, x in enumerate(ergebnisse) if x is b), None)
        if idx is None:
            return
        ergebnisse[idx] = bewerte_mit_korrektur(r, b)
        quittiert.pop(r["rnr"], None)                 # neue Adresse -> Hinweise erneut pruefen
        fuelle()

    btn_adresse.configure(command=lambda: mit_busy(adresse_bearbeiten))

    def gewicht_bearbeiten():
        sel = tv.selection()
        if not sel:
            return
        idx = int(sel[0])
        r, b = rechnungen_roh[idx], ergebnisse[idx]
        if r is None:
            return
        if not r.get("rnr"):
            messagebox.showinfo("Carrier-Dashboard", "Ohne Rechnungsnummer nicht bearbeitbar.")
            return
        g_rechnung = r.get("gewicht_rechnung", r.get("sendungsgewicht"))
        g_rtxt = ("%.3f" % g_rechnung).replace(".", ",") if g_rechnung is not None else "unbekannt"
        neu = _frage_gewicht(
            root, "Carrier-Dashboard - Gewicht bearbeiten",
            "Rechnung %s: Gewicht laut Rechnung %s kg.\n\nGesamtgewicht der Sendung in kg "
            "(inkl. Verpackung, wie es tatsächlich versendet wird):" % (r["rnr"], g_rtxt),
            minvalue=0.001, maxvalue=1000.0,
            initialvalue=b["gewicht"] if b["gewicht"] is not None else g_rechnung)
        if neu is None:
            return
        if g_rechnung is not None and abs(neu - g_rechnung) < 0.0005:
            gewicht_korrekturen.pop(r["rnr"], None)    # wieder = Rechnungsgewicht
        else:
            gewicht_korrekturen[r["rnr"]] = neu
        idx = next((i for i, x in enumerate(ergebnisse) if x is b), None)
        if idx is None:
            return
        ergebnisse[idx] = bewerte_mit_korrektur(r, b)
        quittiert.pop(r["rnr"], None)                 # neues Gewicht -> Hinweise erneut pruefen
        fuelle()

    btn_gewicht.configure(command=lambda: mit_busy(gewicht_bearbeiten))

    def paket_aufteilen():
        sel = tv.selection()
        if not sel:
            return
        idx = int(sel[0])
        b = ergebnisse[idx]
        if not braucht_paketaufteilung(b):
            return
        gesamt = b["gewicht"]
        gtxt = ("%.3f" % gesamt).replace(".", ",")
        maxtxt = ("%.1f" % regeln.G_DHL_MAX).replace(".", ",")
        vorgabe = b.get("pakete") or []
        # Kein fest verdrahtetes Limit auf zwei Pakete - carrier_export.
        # _dhl_zeilen()/carrier_statistik.log_lauf() verarbeiten b["pakete"]
        # ohnehin als beliebig lange Liste (z.B. bei sehr schweren Sendungen,
        # die selbst in zwei Pakete a 31,5 kg nicht mehr passen, real
        # beobachtet an Rechnung 1705548 mit 70,4 kg -> 2x31,5=63 reicht nicht).
        # Mindestens zwei Pakete werden immer verlangt (ein einzelnes Paket
        # waere keine Aufteilung).
        pakete = []
        n = 1
        while True:
            if n == 1:
                prompt = ("Rechnung %s: Gesamtgewicht laut Rechnung %s kg "
                          "(DHL-Maximalgewicht %s kg PRO Paket).\n\nAlle Pakete "
                          "vorab packen und wiegen, dann hier eintragen.\n\n"
                          "Gewicht Paket 1 (kg):" % (b["rnr"], gtxt, maxtxt))
            else:
                prompt = "Gewicht Paket %d (kg):" % n
            vorgabe_n = vorgabe[n - 1] if len(vorgabe) >= n else None
            g = _frage_gewicht(
                root, "Carrier-Dashboard - Paket aufteilen", prompt,
                minvalue=0.001, maxvalue=regeln.G_DHL_MAX, initialvalue=vorgabe_n)
            if g is None:
                return                          # Abbruch - nichts wird uebernommen
            pakete.append(g)
            summe = sum(pakete)
            if n == 1:
                n += 1
                continue                        # immer mindestens 2 Pakete verlangen
            reicht_aus = summe >= gesamt - 0.001
            weiter = messagebox.askyesno(
                "Carrier-Dashboard - Paket aufteilen",
                "Bisher %d Pakete erfasst, Summe %s kg von %s kg laut Rechnung.\n\n"
                "Noch ein weiteres Paket hinzufügen?"
                % (n, ("%.3f" % summe).replace(".", ","), gtxt),
                default=(messagebox.NO if reicht_aus else messagebox.YES))
            if not weiter:
                break
            n += 1

        summe = sum(pakete)
        summe_txt = ("%.3f" % summe).replace(".", ",")
        # Grobe Plausibilitaetspruefung (kein hartes Blockieren - laut Matthias
        # ist eine exakt gleiche/passende Aufteilung nicht immer moeglich,
        # z.B. wegen Verpackungsmaterial) - faengt aber Tippfehler ab (z.B.
        # Gramm statt Kilogramm eingetragen).
        abweichung = abs(summe - gesamt)
        if abweichung > max(2.0, gesamt * 0.1):
            if not messagebox.askyesno(
                "Carrier-Dashboard - Gewicht prüfen",
                "Summe der %d Pakete (%s kg) weicht deutlich vom Rechnungsgewicht "
                "(%s kg) ab. Trotzdem übernehmen?" % (len(pakete), summe_txt, gtxt),
                icon="warning", default=messagebox.NO):
                return
        b["pakete"] = pakete
        b["fehler"] = [f for f in b["fehler"] if "DHL-Maximalgewicht" not in f]
        b["hinweise"] = [h for h in b["hinweise"] if not h.startswith("Sendung manuell in")]
        pakete_txt = " + ".join(("%.3f" % g).replace(".", ",") for g in pakete)
        b["hinweise"].append(
            "Sendung manuell in %d Pakete aufgeteilt: %s kg (Summe %s kg, "
            "Rechnung: %s kg)" % (len(pakete), pakete_txt, summe_txt, gtxt))
        b["quittiert"] = False                  # neue Aufteilung -> erneut quittieren
        quittiert.pop(b["rnr"], None)
        b["status"] = "fehler" if b["fehler"] else ("warn" if b["hinweise"] else "ok")
        fuelle()

    btn_aufteilen.configure(command=lambda: mit_busy(paket_aufteilen))

    def wende_filter(schluessel):
        filter_state["schluessel"] = schluessel
        fuelle()

    def fuelle():
        tv.delete(*tv.get_children())
        btn_quittieren.configure(state="disabled")     # Auswahl ist durch delete() weg
        btn_aufteilen.configure(state="disabled")
        btn_adresse.configure(state="disabled")
        btn_gewicht.configure(state="disabled")
        leere_detail()                                 # Detailfeld gehoert zur alten Auswahl (2026-12-04a)
        schluessel = filter_state["schluessel"]
        angezeigt = 0
        for i, b in enumerate(ergebnisse):
            if not filter_treffer(schluessel, b):
                continue
            angezeigt += 1
            if b["fehler"]:
                meldung = "; ".join(b["fehler"])
            elif b["hinweise"]:
                meldung = b["grund"] + "  |  " + "; ".join(b["hinweise"])
                if b.get("quittiert"):
                    meldung = "[Quittiert] " + meldung
            else:
                meldung = b["grund"]
            g = b["gewicht"]
            gtxt = ("%.3f" % g).replace(".", ",") if g is not None else "-"
            if b.get("pakete"):
                gtxt += " (%d Pakete)" % len(b["pakete"])
            c = b["carrier"] or "-"
            if b.get("kleinpaket"):
                c += " Kleinpaket"
            if b["carrier"] in (regeln.BRIEF, regeln.GROSSBRIEF):
                c += " Ausland" if b["ausland"] else " Inland"
            tv.insert("", "end", iid=str(i), tags=(b["status"],), values=(
                b["rnr"] or "?", c, b["adresse"]["land"] or "?", gtxt,
                ",".join(b["kennungen"]) or "-",
                {"ok": "OK", "warn": "Hinweis", "fehler": "FEHLER"}[b["status"]], meldung))
        z, fehler, hinweise = zaehle(ergebnisse)
        for k, _ in GRUPPEN:
            zlabels[k].configure(text=str(z.get(k, 0)), fg=FG)
        zlabels["FEHLER"].configure(text=str(fehler), fg=(ROT if fehler else FG))
        zlabels["HINWEISE"].configure(text=str(hinweise), fg=(GOLD if hinweise else FG))
        p_ok = p_warn = p_unles = 0
        for r_i, b_i in zip(rechnungen_roh, ergebnisse):
            if r_i is None:
                p_unles += 1
            elif any(h.startswith("Rechnungsprüfung") for h in b_i["hinweise"]):
                p_warn += 1
            else:
                p_ok += 1
        pruef_lbl.configure(
            text="Rechnungsprüfung (Beträge/Vollständigkeit):  %d OK,  %d Warnung(en)%s"
                 % (p_ok, p_warn, (",  %d nicht lesbar" % p_unles) if p_unles else ""),
            fg=(GOLD if p_warn or p_unles else GRUEN) if ergebnisse else FG)
        if schluessel is None:
            zf.configure(text="Zuordnung")
        else:
            zf.configure(text="Zuordnung  -  Anzeige: %s (%d von %d) - Schritt 2 verarbeitet trotzdem "
                              "alle ohne Fehler/Hinweis - \"Alle anzeigen\" setzt zurueck"
                         % (FILTER_TITEL.get(schluessel, schluessel), angezeigt, len(ergebnisse)))

    # --- Schritt 1 im Hintergrund --------------------------------------------
    def arbeite(ordner):
        try:
            roh, erg = lese_pool(ordner, lambda i, n, name: q.put(("fortschritt", i, n, name)))
            q.put(("fertig", roh, erg))
        except Exception as e:                       # z.B. reportlab/pdfplumber fehlt
            q.put(("abbruch", "%s: %s" % (type(e).__name__, e)))

    def starte():
        if laeuft["an"]:
            return
        if not os.path.isdir(POOL_ORDNER):
            status_var.set("Pool-Ordner nicht gefunden: %s" % POOL_ORDNER)
            return
        laeuft["an"] = True
        btn_zuordnen.configure(state="disabled")
        btn_export.configure(state="disabled")
        prog.configure(value=0)
        status_var.set("Lese Rechnungen ...")
        threading.Thread(target=arbeite, args=(POOL_ORDNER,), daemon=True).start()
        root.after(100, abfrage)

    def wende_sitzung_an(r, b):
        """Adresskorrektur + quittierte Hinweise dieser GUI-Sitzung auf ein frisch
        gelesenes Ergebnis anwenden (rnr-basiert)."""
        if r is not None and (r.get("rnr") in adress_korrekturen
                              or r.get("rnr") in gewicht_korrekturen):
            b = bewerte_mit_korrektur(r, b)
        if b["hinweise"] and set(b["hinweise"]) <= quittiert.get(b["rnr"], frozenset()):
            b["quittiert"] = True
            if b["status"] == "warn":
                b["status"] = "ok"
        return b

    def arbeite_inkrement(pfade):
        try:
            neue = []
            for i, pfad in enumerate(pfade, 1):
                q.put(("fortschritt", i, len(pfade), os.path.basename(pfad)))
                neue.append(lese_datei(pfad))
            q.put(("inkrement", neue))
        except Exception as e:
            q.put(("abbruch", "%s: %s" % (type(e).__name__, e)))

    def starte_inkrement(pfade, entfernt):
        auto["entfernt"] = entfernt
        laeuft["an"] = True
        btn_zuordnen.configure(state="disabled")
        btn_export.configure(state="disabled")
        prog.configure(value=0)
        status_var.set("Lese %d neue Rechnung(en) ..." % len(pfade))
        threading.Thread(target=arbeite_inkrement, args=(pfade,), daemon=True).start()
        root.after(100, abfrage)

    def auto_scan():
        """Beobachtet den Pool: neue/geaenderte PDFs werden erst nach AUTO_RUHE_S
        Ruhe (kein weiteres neues/geaendertes PDF) inkrementell eingelesen -
        bereits gelesene Zeilen samt manueller Bearbeitung bleiben unberuehrt.
        Schritt 2 startet NIE automatisch."""
        root.after(AUTO_MS, auto_scan)
        if (not auto_var.get() or laeuft["an"] or wartet["an"] or busy["n"]
                or not os.path.isdir(POOL_ORDNER)):
            return
        aktuell = {}
        try:
            with os.scandir(POOL_ORDNER) as it:
                for e in it:
                    if e.name.lower().endswith(".pdf") and e.is_file():
                        aktuell[e.path] = _sig(e.stat())
        except OSError:
            return
        bekannt = {b["quelle"]: b.get("sig") for b in ergebnisse if b.get("quelle")}
        offen = {pf: sg for pf, sg in aktuell.items() if bekannt.get(pf) != sg}
        entfernt = {pf for pf in bekannt if pf not in aktuell}
        jetzt = time.monotonic()
        for pf, sg in offen.items():
            if auto["gesehen"].get(pf) != sg:
                auto["letzte"] = jetzt
        auto["gesehen"] = dict(offen)
        if not offen and not entfernt:
            return
        if offen and jetzt - auto["letzte"] < AUTO_RUHE_S:
            status_var.set("%d neue Rechnung(en) erkannt - warte auf das Ende des Exports ..."
                           % len(offen))
            return
        starte_inkrement(sorted(offen), entfernt)

    def abfrage():
        if busy["n"]:                       # Dialog offen: Ergebnis erst danach uebernehmen
            root.after(200, abfrage)
            return
        try:
            while True:
                m = q.get_nowait()
                if m[0] == "fortschritt":
                    _, i, n, name = m
                    prog.configure(maximum=max(n, 1), value=i)
                    status_var.set("Lese %d/%d: %s" % (i, n, name))
                elif m[0] == "inkrement":
                    entfernt = auto.pop("entfernt", set())
                    neue_pfade = {b["quelle"] for _, b in m[1]}
                    paare = [(r, b) for r, b in zip(rechnungen_roh, ergebnisse)
                             if b.get("quelle") not in neue_pfade
                             and b.get("quelle") not in entfernt]
                    paare += [(r, wende_sitzung_an(r, b)) for r, b in m[1]]
                    _sortiere_paare(paare)
                    sel = tv.selection()
                    sel_b = ergebnisse[int(sel[0])] if sel else None
                    rechnungen_roh[:] = [r for r, _ in paare]
                    ergebnisse[:] = [b for _, b in paare]
                    _markiere_pool_duplikate(ergebnisse)
                    fuelle()                          # Filter bleibt bewusst erhalten
                    if sel_b is not None:
                        for i, b in enumerate(ergebnisse):
                            if b is sel_b and tv.exists(str(i)):
                                tv.selection_set(str(i))
                                tv.see(str(i))
                                break
                    laeuft["an"] = False
                    btn_zuordnen.configure(state="normal")
                    btn_export.configure(state=("normal" if ergebnisse else "disabled"))
                    z, fehler, hinweise = zaehle(ergebnisse)
                    status_var.set("Automatisch eingelesen: %d neu, %d entfernt - gesamt %d, "
                                   "%d Fehler, %d Hinweis(e)"
                                   % (len(m[1]), len(entfernt), len(ergebnisse), fehler, hinweise))
                    aktualisiere_zaehler()
                    return
                elif m[0] == "fertig":
                    rechnungen_roh[:] = m[1]
                    ergebnisse[:] = m[2]
                    # Adresskorrekturen + frueher (in dieser Sitzung) quittierte
                    # Hinweise wieder anwenden, falls die betroffene Rechnung
                    # erneut auftaucht - sonst muesste man dieselbe Rechnung
                    # jedes Mal neu bearbeiten/quittieren.
                    for i, (r, b) in enumerate(zip(rechnungen_roh, ergebnisse)):
                        ergebnisse[i] = wende_sitzung_an(r, b)
                    filter_state["schluessel"] = None     # frischer Lauf -> kein alter Filter
                    fuelle()
                    laeuft["an"] = False
                    btn_zuordnen.configure(state="normal")
                    btn_export.configure(state=("normal" if ergebnisse else "disabled"))
                    z, fehler, _ = zaehle(ergebnisse)
                    status_var.set("Fertig: %d Rechnung(en), %d Fehler. Es wurde nichts "
                                   "geschrieben oder verschoben." % (len(ergebnisse), fehler))
                    aktualisiere_zaehler()
                    return
                elif m[0] == "abbruch":
                    laeuft["an"] = False
                    btn_zuordnen.configure(state="normal")
                    btn_export.configure(state=("normal" if ergebnisse else "disabled"))
                    status_var.set("ABBRUCH: %s" % m[1])
                    return
        except queue.Empty:
            pass
        root.after(100, abfrage)

    # --- Schritt 2 im Hintergrund ---------------------------------------------
    def arbeite_export(rechnungen, ergebnisse_gueltig, ausgabe_pfad, archiv_ordner, carrier_ordner,
                       gesperrt=(), storno_frei=()):
        try:
            bericht = exportiere_alles(rechnungen, ergebnisse_gueltig, ausgabe_pfad,
                                       archiv_ordner, carrier_ordner, gesperrt, storno_frei)
            q.put(("export_fertig", bericht))
        except Exception as e:
            q.put(("export_abbruch", "%s: %s" % (type(e).__name__, e)))

    def starte_export():
        if laeuft["an"]:
            return
        import carrier_export
        import carrier_statistik
        # Schritt 2 verarbeitet IMMER alle Zeilen ohne Fehler/offenen Hinweis - der Kachel-Filter
        # ist nur Anzeige (2026-11-23a, frueher: nur sichtbare Zeilen = eigener DPD-Lauf).
        sichtbare_indizes = set(range(len(ergebnisse)))
        alle = list(enumerate(zip(rechnungen_roh, ergebnisse)))
        # Kopien einer doppelten Rechnungsnummer (b["dup_kopie"], siehe
        # _markiere_pool_duplikate) zaehlen wie nicht lesbare PDFs: nicht verarbeiten.
        # Rechnungen ohne moegliche Carrier-CSV-Zeile (Fehler / offener Hinweis) werden
        # ebenfalls NICHT verarbeitet: sonst waeren sie gepackt + archiviert, aber ohne Label.
        zurueckgestellt = [b for i, (r, b) in alle
                           if r is not None and not b.get("dup_kopie")
                           and i in sichtbare_indizes and ohne_label(b)]
        paare = [(r, b) for i, (r, b) in alle
                 if r is not None and not b.get("dup_kopie") and i in sichtbare_indizes
                 and not ohne_label(b)]
        # Rechnungen, deren PDF gar nicht erst gelesen werden konnte (kein Positionen
        # erkannt / PDF nicht lesbar) - die werden von Schritt 2 komplett uebersprungen
        # (nicht gepackt, nicht archiviert) und bleiben unveraendert im Pool liegen.
        uebersprungen = [b for i, (r, b) in alle
                         if (r is None or b.get("dup_kopie")) and i in sichtbare_indizes]
        verarbeitete_indizes = {i for i, (r, b) in alle
                                if r is not None and not b.get("dup_kopie")
                                and i in sichtbare_indizes and not ohne_label(b)}
        # Storno-Sperre, Schritt 2: unmittelbar vor dem Packen jede Onlineshop-Rechnung
        # LIVE im Shop pruefen (wc_storno.py). Stornierte werden als Fehler markiert und
        # bleiben im Pool - Schritt 2 bricht ab, damit die Tabelle neu angesehen wird.
        # Bereits als storniert markierte Zeilen gehen mit in die Abfrage: steht die Bestellung
        # im Shop inzwischen wieder auf "processing", wird die Sperre aufgehoben.
        storno_zeilen = [(r, b) for i, (r, b) in alle
                         if r is not None and b.get("storniert") and i in sichtbare_indizes]

        def _storno_lauf():
            sp = storno_pruefung()
            g, ng = sp.pruefe([r for r, _ in paare + storno_zeilen])
            return g, ng, sp.live_frei

        # (steht VOR "if not paare": auch wenn nur gesperrte Zeilen uebrig sind, muss eine
        # im Shop wieder freigegebene Bestellung freikommen koennen)
        if paare or storno_zeilen:
            ok_st, st_erg = im_hintergrund(_storno_lauf, timeout=120.0,
                                           warte_text="Pruefe Shop-Bestellungen auf Storno ...")
        else:
            ok_st, st_erg = True, ({}, {}, set())
        storniert, nicht_geprueft, storno_frei = st_erg if ok_st else ({}, None, set())
        wieder_frei = [b["rnr"] for r, b in storno_zeilen if r.get("rnr") in storno_frei]
        if wieder_frei:
            for r, b in storno_zeilen:
                if r.get("rnr") in storno_frei:
                    hebe_storno_auf(b)
            fuelle()
        storniert = {k: v for k, v in storniert.items()
                     if k in {r.get("rnr") for r, _ in paare}}
        if wieder_frei and not storniert:
            messagebox.showinfo(
                "Carrier-Dashboard",
                "Diese Bestellung(en) stehen im Shop wieder auf \"In Bearbeitung\" - die "
                "Storno-Sperre ist aufgehoben:\n\n%s\n\nEs wurde noch nichts verarbeitet - "
                "bitte Schritt 2 erneut starten." % "\n".join("Rg %s" % x for x in wieder_frei))
            return
        if storniert:
            for r, b in paare:
                if r.get("rnr") in storniert:
                    markiere_storno(b, storniert[r["rnr"]])
            fuelle()
            messagebox.showwarning(
                "Carrier-Dashboard - STORNIERT",
                "%d Onlineshop-Bestellung(en) sind im Shop storniert/nicht mehr bezahlt:\n\n%s"
                "\n\nSie sind jetzt als FEHLER markiert und werden NICHT gepackt, exportiert "
                "oder archiviert. Es wurde noch nichts verarbeitet - bitte Schritt 2 erneut "
                "starten." % (len(storniert), "\n".join(
                    "Rg %s: %s" % kv for kv in sorted(storniert.items()))))
            return
        if nicht_geprueft is None or nicht_geprueft:
            n = "alle" if nicht_geprueft is None else str(len(nicht_geprueft))
            grund = ("Zeitueberschreitung" if nicht_geprueft is None
                     else sorted(set(nicht_geprueft.values()))[0])
            if not messagebox.askyesno(
                    "Carrier-Dashboard - Storno-Pruefung nicht moeglich",
                    "Fuer %s Onlineshop-Rechnung(en) konnte NICHT im Shop geprueft werden, ob die "
                    "Bestellung inzwischen storniert ist:\n%s\n\nBereits bekannte Stornos "
                    "(Warnauftrag -ST) sind trotzdem gesperrt.\n\nTrotzdem mit Schritt 2 "
                    "fortfahren?" % (n, grund), icon="warning", default=messagebox.NO):
                return

        if not paare:
            if zurueckgestellt:
                messagebox.showwarning(
                    "Carrier-Dashboard",
                    "Keine exportierbare Rechnung dabei - es wird NICHTS gepackt oder "
                    "archiviert.\n\n%d Rechnung(en) haben einen Fehler oder einen noch nicht "
                    "quittierten Hinweis. Bitte zuerst beheben bzw. \"Hinweis quittieren\" "
                    "und dann Schritt 2 erneut starten." % len(zurueckgestellt))
            else:
                messagebox.showinfo("Carrier-Dashboard",
                                    "Keine gueltigen Rechnungen zum Verarbeiten - bitte zuerst "
                                    "Schritt 1 erneut ausfuehren.")
            return

        # Sicherung gegen Doppel-Verarbeitung: dieselbe Rechnungsnummer zweimal
        # im aktuellen Pool ODER laut Statistik-Historie schon einmal in einem
        # frueheren Schritt-2-Lauf verarbeitet - beides nur mit EXPLIZITER
        # Bestaetigung (Vorbelegung "Nein"), sonst kompletter Abbruch (nichts
        # wird gepackt/exportiert/archiviert).
        rnr_liste = [r.get("rnr") or "" for r, _ in paare]
        doppelt_intern = carrier_statistik.doppelte_im_lauf(rnr_liste)
        ok_hist, hist = im_hintergrund(
            lambda: (carrier_statistik.bereits_verarbeitet(rnr_liste),
                     carrier_statistik.bereits_exportiert(rnr_liste)))
        doppelt_historie, schon_exportiert = hist if ok_hist else ({}, {})
        if not ok_hist:
            if not messagebox.askyesno(
                    "Carrier-Dashboard - Statistik nicht erreichbar",
                    "Die Statistik-Historie ist gerade nicht erreichbar (Netzlaufwerk?) - "
                    "eine Doppel-Verarbeitung frueherer Laeufe kann NICHT geprueft werden "
                    "(Doppelte im aktuellen Pool werden weiterhin erkannt).\n\n"
                    "Trotzdem mit Schritt 2 fortfahren?", icon="warning",
                    default=messagebox.NO):
                return
            doppelt_historie = {}
        if doppelt_intern or doppelt_historie or schon_exportiert:
            warnung = ["MÖGLICHE DOPPEL-VERARBEITUNG ERKANNT:", ""]
            if doppelt_intern:
                warnung.append("Rechnungsnummer(n) mehrfach im aktuellen Pool:")
                warnung += ["  %s (%dx)" % (rnr, n) for rnr, n in sorted(doppelt_intern.items())]
                warnung.append("")
            if doppelt_historie:
                warnung.append("Rechnungsnummer(n) laut Statistik bereits früher verarbeitet:")
                warnung += ["  %s (zuletzt %s)" % (rnr, max(daten))
                            for rnr, daten in sorted(doppelt_historie.items())]
                warnung.append("")
            if schon_exportiert:
                warnung.append("Für diese Rechnungsnummer(n) wurde laut Carrier-Statistik schon "
                               "früher eine Label-Zeile erzeugt - sie wird NICHT erneut in eine "
                               "Carrier-CSV geschrieben (sonst doppeltes Label):")
                warnung += ["  %s (%s)" % (rnr, ", ".join("%s %s" % (d, c) for d, c in sorted(v)))
                            for rnr, v in sorted(schon_exportiert.items())]
                warnung.append("")
            warnung.append("Trotzdem mit Schritt 2 fortfahren?")
            if not messagebox.askyesno("Carrier-Dashboard - Doppel-Verarbeitung?",
                                       "\n".join(warnung), icon="warning",
                                       default=messagebox.NO):
                return

        ausgabe_ordner = AUSGABE_ORDNER
        archiv_ordner = ARCHIV_ORDNER
        carrier_ordner = CARRIER_EXPORT_ORDNER
        if os.path.abspath(ausgabe_ordner) == os.path.abspath(POOL_ORDNER):
            # Defensive Pruefung falls die Konstanten oben im Quelltext mal
            # falsch abgeaendert werden - die Pickliste wuerde sonst beim
            # naechsten Lauf als Rechnung mit eingelesen.
            messagebox.showerror("Carrier-Dashboard",
                                 "AUSGABE_ORDNER darf nicht gleich POOL_ORDNER sein - bitte "
                                 "im Quelltext (carrier_dashboard.py, Kopf) korrigieren.")
            return
        # Fehler und offene (NICHT quittierte) Hinweise liefern keine Carrier-CSV-Zeile
        # (carrier_export.exportiere(): nur status "ok") - solche Rechnungen sind oben
        # schon aus paare herausgenommen (zurueckgestellt) und bleiben im Pool.
        n_fehler = sum(1 for b in zurueckgestellt if b["status"] == "fehler")
        n_hinweis_offen = len(zurueckgestellt) - n_fehler
        os.makedirs(ausgabe_ordner, exist_ok=True)
        # Sekundengenauer, kollisionssicherer Dateiname (dateiname() haengt bei
        # Bedarf _2/_3/... an) - eine Minute allein reichte nicht aus und liess
        # zwei Laeufe binnen derselben Minute die vorige Pickliste ueberschreiben.
        ausgabe_pfad = carrier_export.dateiname(ausgabe_ordner, "Pickliste", ext="pdf")
        # Keine Rueckfrage mehr (2026-11-23a): Fehler / offene Hinweise / unlesbare PDFs bleiben einfach in der
        # Tabelle und im Pool - die Statuszeile nennt sie nach dem Lauf.
        teile = []
        if n_fehler:
            teile.append("%d mit Fehler" % n_fehler)
        if n_hinweis_offen:
            teile.append("%d mit Hinweis" % n_hinweis_offen)
        if uebersprungen:
            teile.append("%d nicht lesbar/doppelt" % len(uebersprungen))
        export_info["zurueck_text"] = ", ".join(teile)
        export_info["uebersprungen"] = len(uebersprungen)
        export_info["verarbeitete_indizes"] = verarbeitete_indizes
        laeuft["an"] = True
        btn_zuordnen.configure(state="disabled")
        btn_export.configure(state="disabled")
        status_var.set("Erstelle Pickliste + CSVs ...")
        rechnungen_g = [r for r, _ in paare]
        ergebnisse_g = [b for _, b in paare]
        threading.Thread(target=arbeite_export,
                         args=(rechnungen_g, ergebnisse_g, ausgabe_pfad, archiv_ordner,
                               carrier_ordner, set(schon_exportiert), set(storno_frei)),
                         daemon=True).start()
        root.after(100, abfrage_export)

    def abfrage_export():
        try:
            while True:
                m = q.get_nowait()
                if m[0] == "export_fertig":
                    bericht = m[1]
                    laeuft["an"] = False
                    btn_zuordnen.configure(state="normal")
                    # NUR die tatsaechlich verarbeiteten Indizes entfernen - alles
                    # andere (uebersprungene PDFs UND durch einen Filter nicht
                    # sichtbare Zeilen) bleibt in der Tabelle stehen, weil es
                    # weder gepackt noch archiviert wurde (siehe starte_export()).
                    verarbeitet = export_info["verarbeitete_indizes"]
                    rechnungen_roh[:] = [r for i, r in enumerate(rechnungen_roh)
                                         if i not in verarbeitet]
                    ergebnisse[:] = [b for i, b in enumerate(ergebnisse) if i not in verarbeitet]
                    for k in set(adress_korrekturen) - {b["rnr"] for b in ergebnisse}:
                        del adress_korrekturen[k]
                    for k in set(gewicht_korrekturen) - {b["rnr"] for b in ergebnisse}:
                        del gewicht_korrekturen[k]
                    for k in set(quittiert) - {b["rnr"] for b in ergebnisse}:
                        del quittiert[k]
                    filter_state["schluessel"] = None    # Indizes verschoben -> Filter zuruecksetzen
                    fuelle()
                    # Bleiben Zeilen stehen (Filter/uebersprungen), kann direkt ein
                    # weiterer Teil-Lauf gestartet werden, ohne erst Schritt 1 neu
                    # auszufuehren - Button muss dafuer wieder aktiv sein.
                    btn_export.configure(state=("normal" if ergebnisse else "disabled"))
                    aktualisiere_zaehler()
                    verbleibend = len(ergebnisse)
                    # Nur Wichtiges melden: ein Dialog erscheint ausschliesslich bei Problemen,
                    # sonst genuegt die Zeile in der Statusleiste.
                    pl = zeige_pickliste(bericht["pickliste"])
                    probleme = []
                    if pl["fehler"]:
                        probleme.append("Pickliste: %s - bitte von Hand öffnen/drucken."
                                        % "; ".join(pl["fehler"]))
                    if bericht["archiv_fehler"]:
                        probleme.append("NICHT archiviert (%d): %s" %
                                        (len(bericht["archiv_fehler"]),
                                         "; ".join(bericht["archiv_fehler"])))
                    if bericht["wc_kopie"] is False:
                        probleme.append("wc_bestellnummern.csv konnte NICHT nach %s kopiert werden "
                                        "(WooCommerce-Sync ohne Zuordnung)." % WC_SYNC_ORDNER)
                    br = bericht.get("bruecken")
                    if br is not None and br["fehler"]:
                        probleme.append("Brücken-CSVs NICHT vollständig nach %s kopiert - scan_druck "
                                        "arbeitet mit ALTEN Daten! Schritt 2 NICHT wiederholen, "
                                        "Dateien von Hand aus %s kopieren: %s"
                                        % (br["ziel"], os.path.dirname(bericht["pickliste"]),
                                           "; ".join(br["fehler"])))
                    if bericht.get("carrier_gesperrt"):
                        probleme.append("Nicht erneut in eine Carrier-CSV geschrieben (laut Statistik "
                                        "schon früher exportiert): %s"
                                        % ", ".join(bericht["carrier_gesperrt"]))
                    if bericht.get("statistik_nachtrag"):
                        probleme.append("Statistik gerade nicht beschreibbar (%s - evtl. in Excel geöffnet?). "
                                        "Die Daten sind lokal gesichert und werden beim nächsten Lauf automatisch "
                                        "nachgetragen - bitte die Datei schließen."
                                        % ", ".join(bericht["statistik_nachtrag"]))
                    if bericht["anzahl"] and not bericht["carrier_dateien"]:
                        probleme.append("Keine Carrier-CSV geschrieben.")
                    je_carrier = collections.OrderedDict()
                    for pfad_, n_ in bericht["carrier_dateien"].items():
                        k_ = re.sub(r"_\d{4}-\d{2}-\d{2}.*$", "", os.path.splitext(os.path.basename(pfad_))[0])
                        je_carrier[k_] = je_carrier.get(k_, 0) + n_
                    kurz = "Fertig: %d Rechnung(en)" % bericht["anzahl"]
                    if je_carrier:
                        kurz += " - " + ", ".join("%s %d" % (k_.replace("_", " "), n_)
                                                  for k_, n_ in je_carrier.items())
                    if verbleibend:
                        zt_ = export_info.get("zurueck_text") or ""
                        kurz += " (%d bleiben in der Tabelle%s)" % (verbleibend, (": " + zt_) if zt_ else "")
                    status_var.set(kurz + (" - ACHTUNG, siehe Meldung" if probleme else "."))
                    if probleme:
                        messagebox.showwarning("Carrier-Dashboard", "\n\n".join(probleme))
                    return
                elif m[0] == "export_abbruch":
                    laeuft["an"] = False
                    btn_zuordnen.configure(state="normal")
                    btn_export.configure(state=("normal" if ergebnisse else "disabled"))
                    status_var.set("ABBRUCH: %s" % m[1])
                    messagebox.showerror("Carrier-Dashboard - Fehler", m[1])
                    return
        except queue.Empty:
            pass
        root.after(100, abfrage_export)

    btn_zuordnen.configure(command=starte)
    btn_export.configure(command=lambda: mit_busy(starte_export))
    aktualisiere_zaehler()
    rv_aktualisieren()
    root.after(REFRESH_MS, tick)
    root.after(AUTO_MS, auto_scan)

    # --- Automatische Aufraeumung (aufraeumen.py) ---------------------------------------------
    aufr = {"text": None}

    def starte_aufraeumen():
        base = os.path.dirname(os.path.abspath(__file__))

        def arbeit():
            try:
                import aufraeumen
                import carrier_statistik
                pfade = {
                    "archiv": ARCHIV_ORDNER, "ausgabe": AUSGABE_ORDNER,
                    "carrier_export": CARRIER_EXPORT_ORDNER,
                    "label_archiv": os.path.join(BRUECKEN_ZIEL, "Archiv") if BRUECKEN_ZIEL else None,
                    "sync_archiv": os.path.join(WC_SYNC_ORDNER, "Archiv") if WC_SYNC_ORDNER else None,
                    "verkaeufe_csv": carrier_statistik.ARTIKEL_VERKAEUFE_DATEI,
                    "dashboard_log": os.path.join(base, "Carrier-Dashboard.log"),
                }
                b = aufraeumen.lauf_wenn_faellig(
                    pfade, AUFRAEUMEN_TAGE, marker=os.path.join(base, "aufraeumen_letzter_lauf.txt"),
                    log_pfad=os.path.join(base, "aufraeumen.log"))
                if b is not None:
                    n, byt = b.summe()
                    aufr["text"] = "Aufräumen: %d Datei(en) gelöscht (%.0f MB), Protokoll: aufraeumen.log" % (
                        n, byt / 1048576.0)
            except Exception as e:                      # Aufraeumen darf NIE stoeren
                aufr["text"] = "Aufräumen fehlgeschlagen: %s: %s" % (type(e).__name__, e)

        threading.Thread(target=arbeit, daemon=True).start()
        root.after(2000, zeige_aufraeumen)

    def zeige_aufraeumen(n=0):
        if aufr["text"] is None:
            if n < 600:                                   # hoechstens 20 Minuten lang nachsehen
                root.after(2000, lambda: zeige_aufraeumen(n + 1))
            return
        if not laeuft["an"]:
            status_var.set(aufr["text"])
        aufr["text"] = None

    if AUFRAEUMEN:
        root.after(30000, starte_aufraeumen)
    root.mainloop()


if __name__ == "__main__":
    gui()
    sys.exit(0)
