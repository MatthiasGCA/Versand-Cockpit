# bcc_entfernen.ps1 - nimmt die BCC-Kontrollkopie aus der Rechnungsversand-Konfiguration (2026-12-08)
# Aufruf per Doppelklick auf BCC_entfernen.bat. Aendert NUR die Zeile "bcc", legt vorher eine Sicherung an
# (rechnungsversand_config.json.bak-vor-bcc) und speichert ohne BOM (wie die Programme es erwarten).
param([string]$Pfad = 'C:\Carrier-Dashboard\rechnungsversand_config.json')

if (-not (Test-Path $Pfad)) { Write-Host "Datei nicht gefunden: $Pfad"; exit 1 }
$t = [IO.File]::ReadAllText($Pfad, [Text.Encoding]::UTF8)
if ($t -notmatch '"bcc"\s*:') { Write-Host 'Keine Zeile "bcc" in der Konfiguration - nichts zu tun.'; exit 0 }
$n = $t -replace '("bcc"\s*:\s*)"[^"]*"', '$1""'
if ($n -eq $t) { Write-Host 'BCC ist bereits leer - nichts geaendert.'; exit 0 }
try { $null = $n | ConvertFrom-Json } catch { Write-Host "Abbruch, Ergebnis waere kein gueltiges JSON: $_"; exit 1 }
Copy-Item $Pfad "$Pfad.bak-vor-bcc" -Force
[IO.File]::WriteAllText($Pfad, $n, (New-Object Text.UTF8Encoding $false))
Write-Host 'Erledigt. Neue Zeile:'
Select-String -Path $Pfad -Pattern '"bcc"' | ForEach-Object { Write-Host ('   ' + $_.Line.Trim()) }
Write-Host "Sicherung: $Pfad.bak-vor-bcc"
Write-Host 'Bitte jetzt das Carrier-Dashboard neu starten.'
