# Rechnungsversand (Onlineshop + eBay, nie Amazon)

Ein normales Programm auf dem Faktura-PC – **keine KI**. Es läuft täglich um 15:00 (Windows-Aufgabenplanung),
liest die Rechnungs-PDFs aus `Ausgangsrechnungen` und verschickt sie gesammelt per E-Mail – ausschließlich an
Onlineshop- und eBay-Kunden.

## Wie Amazon sicher ausgeschlossen wird
**Regel (seit 2026-11-06a): Es entscheidet die E-Mail-Adresse.** Gesendet wird an jede einzelne echte Kundenadresse –
nur **nie an eine Amazon-Adresse** (`…@marketplace.amazon.de` o. Ä.), weil die über das Amazon-Nachrichtensystem läuft.
Hat eine Amazon-Bestellung ausnahmsweise eine echte Kundenadresse, darf die Rechnung gesendet werden.
Die Adresse und der Fremdbeleg stehen auf der **Packliste** (Rechnungsnummer = Verbindung):

| Kanal | Erkennung | Aktion |
|---|---|---|
| **Onlineshop** | genau eine Kunden-Adresse **und** Fremdbeleg = genau 4–6 Ziffern | senden |
| **eBay** | genau eine Adresse `@members.ebay.com` | senden |
| **Sonstige** | genau eine andere echte Kunden-Adresse (kein Amazon) | senden |
| **Amazon** | eine Adresse mit „amazon“/„marketplace“ in Packliste oder Rechnung – **oder** ein Amazon-Merkmal (Bestellnummer/Wort) und keine einzelne echte Adresse | **nie senden** (ruhig, kein Hinweis) |
| **unklar** | keine Packliste, keine oder mehrere Adressen, Fremdbeleg der Rechnung weicht von der Packliste ab (Ausnahme Mischfall, s. u.) | **nicht senden**, im Bericht melden |

**Mischfall (seit 2026-11-06b):** Bestellt ein eBay-Kunde später direkt im Shop, zieht Amicron den alten eBay-Namen in die Packliste, die Rechnung zeigt aber die Shop-Nummer. Das wird als **Onlineshop gesendet**, wenn die Rechnung eine 4–6-stellige Shop-Nummer, die Packliste einen Namen und genau eine **echte** Adresse nennt (keine eBay-Relay-, keine Amazon-Adresse – eine Relay-Adresse im alten Kundensatz könnte veraltet sein). Der Mailtext nennt die Shop-Nummer der Rechnung. Alle anderen Abweichungen bleiben „unklar“ (von Hand in Amicron senden).

Weitere Sicherungen: Pflicht-Startnummer `ab_rechnungsnummer` (keine alten Rechnungen), Höchstzahl Mails je Lauf,
`nie_senden.txt` (eine Rechnungsnummer pro Zeile), Sendeprotokoll `gesendet.csv` (nie doppelt; ein Versuch ohne
Bestätigung wird **nie** blind wiederholt), Gutschriften/Storno/Duplikate/Auftragsbestätigungen werden ignoriert,
Rechnungs-PDF mit internen Angaben (Lagerort/Kennung) wird nicht gesendet, bei jedem Fehler wird nicht gesendet.

**Storno-Prüfung (seit 2026-12-23a):** Jede Onlineshop-Rechnung wird vor dem Senden live im Shop geprüft (dieselbe Prüfung wie die Storno-Sperre der Pickliste, `wc_storno.py` muss neben `rechnungsversand.py` liegen und liest `C:\Scripts\wc_auftragsimport_config.json`). Storniert/erstattet/wieder unbezahlt → **nicht senden**, offener Fall „NICHT gesendet (storniert)“ (Gutschrift prüfen, dann „Erledigt“). Shop nicht erreichbar → zurückgestellt, der nächste Lauf prüft erneut. Prüfung nicht möglich (Datei/Konfig fehlt) → Shop-Rechnungen werden nicht gesendet. „Doch senden“ verweigert eine stornierte Bestellung. eBay und sonstige Kunden sind nicht betroffen.

## Einrichten (Faktura-PC)
1. Die Dateien `rechnungsversand.py`, `rechnungsmail_vorlage.html`, `Rechnungsversand_starten.bat` und `rechnungsversand_config.example.json` in den
   **Programmordner des Carrier-Dashboards** kopieren (dort, wo `carrier_dashboard.py` liegt) – dann erkennt das
   Dashboard den Rechnungsversand automatisch. Zusätzlich die neue `carrier_dashboard.py` austauschen.
2. `rechnungsversand_config.example.json` kopieren nach **`rechnungsversand_config.json`** und anpassen:
   Absender/SMTP, **`ab_rechnungsnummer`** (= erste Rechnung, die das Programm bearbeiten soll – die nächste noch nicht
   per Amicron versendete), Betreff/Text. **Modus zuerst auf `"bericht"` lassen.** (`lauf_uhrzeit` ist nur die Anzeige-
   Uhrzeit im Dashboard – die echte Startzeit steht in der Aufgabenplanung, Schritt 7.)
3. SMTP-Passwort **nicht** in die Datei schreiben, sondern als Windows-Umgebungsvariable
   `RECHNUNGSVERSAND_SMTP_PASSWORT` setzen (Eingabeaufforderung: `setx RECHNUNGSVERSAND_SMTP_PASSWORT "…"`).
   Postfach (DomainFactory): `onlinerechnung@gasecenter-onlineshop.de`, SMTP `sslout.de`, Port 465, `sicherheit` = `ssl`
   (in der Vorlage schon eingetragen; Verbindung am 26.10.2026 geprüft: Server erreichbar, Anmeldung per PLAIN/LOGIN).
4. Test ohne Versand: im Dashboard auf **„Rechnungsversand“ → „Prüfen (Bericht)“** klicken (oder
   `py rechnungsversand.py --trocken`). Prüfen: Amazon-Rechnungen stehen als „NICHT gesendet (Amazon)“, Shop/eBay als
   „würde senden“.
5. Mehrere Tage Modus `"entwurf"` bzw. im Fenster **„Entwürfe erstellen“**: es entstehen fertige `.eml`-Dateien
   (`Ausgabe\Entwuerfe\<Datum>`), die du in Outlook öffnen und ansehen kannst.
5b. **Testversand über den echten Mailserver:** `"test_empfaenger": "Dokumente@Gasecenter.info"` und Modus `"senden"` –
   dann gehen ALLE Mails an diese Adresse (Betreff „[TEST für kunde@…] …“), kein Kunde bekommt etwas; das blockiert den
   späteren echten Versand nicht. Danach `"test_empfaenger": ""`.
6. Erst danach in der Konfiguration Modus `"senden"`. **Wichtig:** Ab dann die Rechnungen für Onlineshop/eBay **nicht mehr
   zusätzlich** in Amicron per „Belege per Email versenden“ verschicken, sonst bekommen Kunden sie doppelt.
7. Aufgabenplanung (täglich 15:00), Eingabeaufforderung als Administrator (Pfad anpassen):
   `schtasks /create /f /tn "Rechnungsversand" /tr "wscript.exe \"C:\Carrier-Dashboard\Rechnungsversand_starten.vbs\"" /sc daily /st 15:00`
   (seit 16.11.2026 über die .vbs: läuft OHNE Konsolenfenster – ein geschlossenes Fenster hatte einen Lauf mitten im Versand beendet)
   Die Aufgabe muss unter dem Benutzer laufen, der Zugriff auf `Ausgangsrechnungen` hat und die Umgebungsvariable besitzt.

## E-Mail-Text und Signatur
- **Kontrollkopie:** In der Anfangszeit geht jede Rechnungsmail zusätzlich als Blindkopie (BCC) an
  `Dokumente@Gasecenter.info` (`"bcc"` in der Konfiguration; der Kunde sieht das nicht). Später einfach leeren: `"bcc": ""`.
- Die Mail geht als **HTML mit Firmensignatur und Logo** raus (Vorlage `rechnungsmail_vorlage.html`, liegt neben dem
  Programm) plus einem Klartext-Teil (`text` in der Konfiguration) für Mailprogramme ohne HTML.
- Platzhalter in Betreff, Text und Vorlage: `{rnr}` (Rechnungsnummer), `{rechnungsdatum}`, `{bestellung}` – wird je nach
  Kanal zu „Ihre Bestellung Nr. 25623 in unserem Onlineshop“ bzw. „Ihre Bestellung bei eBay“.
- Text ändern: `rechnungsmail_vorlage.html` mit einem Editor öffnen (nicht Word), nur die Sätze oben anpassen, Platzhalter
  stehen lassen. Fehlt die Vorlage, wird **keine** Mail gebaut (Meldung im Bericht).
- Ansicht: `Beispiel_Rechnungsmail_Shop.html` im Browser bzw. `Beispiel_Rechnungsmail_eBay.eml` in Outlook öffnen.

## Im Carrier-Dashboard
- **Statuszeile oben rechts** („Rechnungsversand 15:00: 38 gesendet, 2 unklar“): grün = alles gut, gelb = unklare
  Rechnungen oder heute noch kein Lauf, rot = Fehler. Klick öffnet das Fenster.
- **Fenster „Rechnungsversand“:** Liste des letzten Laufs (Fehler/Unklares oben), Knöpfe **Prüfen (Bericht)**,
  **Entwürfe erstellen**, **Jetzt senden …** (nur wenn `modus` = `"senden"`; es folgt erst ein Bericht und eine Rückfrage,
  Standard Nein), **Bericht öffnen**.
- Hat der geplante Lauf Fehler oder unklare Rechnungen, meldet sich das Dashboard (falls geöffnet) einmal kurz per Dialog.
- Läuft gerade ein anderer Lauf (z. B. die geplante Aufgabe), wird ein zweiter nicht gestartet (Sperre).

## Täglich
Nach 15:00 kurz `Ausgabe\Bericht_*.csv` / `rechnungsversand.log` ansehen. Zeilen „NICHT gesendet (unklar)“ bitte prüfen
und bei Bedarf von Hand in Amicron versenden. Rechnungen, die nach 15:00 entstehen, gehen am nächsten Tag raus
(Bereitstellung `max_alter_tage`, Standard 4 Tage).
