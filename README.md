# PS5 Frame Analyzer

**Sito e guida rapida → https://blastbeng.github.io/ps5-frame-analyzer/**

[![CI](https://github.com/blastbeng/ps5-frame-analyzer/actions/workflows/ci.yml/badge.svg)](https://github.com/blastbeng/ps5-frame-analyzer/actions/workflows/ci.yml)
[![Windows build](https://github.com/blastbeng/ps5-frame-analyzer/actions/workflows/build-windows.yml/badge.svg)](https://github.com/blastbeng/ps5-frame-analyzer/actions/workflows/build-windows.yml)
[![Docs](https://github.com/blastbeng/ps5-frame-analyzer/actions/workflows/pages.yml/badge.svg)](https://blastbeng.github.io/ps5-frame-analyzer/)
[![Release](https://img.shields.io/github/v/release/blastbeng/ps5-frame-analyzer?sort=semver)](https://github.com/blastbeng/ps5-frame-analyzer/releases/latest)
![Platform](https://img.shields.io/badge/platform-Windows%2011%20x64-0a7ea4)
![Python](https://img.shields.io/badge/python-3.12%2B-3776ab)

Misura quanti fotogrammi **visualmente distinti** il PC mostra davvero in uno stream di gioco
(PS5 via Chiaki-ng, remote play, player video). Cattura la finestra visibile con Windows Graphics
Capture e stima la cadenza reale dell'immagine: nessuna telemetria della console, nessun aggancio
al motore di gioco.

![Dashboard](docs/img/dashboard.png)

> _Modalità demo: feed sintetico a 60 fps con due micro-stutter inseriti di proposito._

## Perché esiste

Un contatore che misura i cambiamenti dell'immagine va a zero quando l'immagine non cambia. È
corretto e inutile: un menù, una cutscene o una schermata di pausa continuano a renderizzare a
60 fps anche se nessun pixel si muove. In più, se una pausa viene registrata come intervallo tra
frame, l'1% low crolla insieme al contatore.

La versione 0.2.0 risolve entrambe le cose:

- dopo **0,75 s** senza cambiamenti la scena passa allo stato `static` e l'app mostra **l'ultimo
  FPS stabile** con il badge «IMMAGINE FERMA», invece di azzerare il numero;
- le pause **non entrano mai** nelle statistiche: oltre 1 s di inattività si chiude il segmento e
  il tempo fermo viene escluso da frame time, percentili e stutter;
- una card dedicata, **Acquisizione**, continua a mostrare i frame/s consegnati dalla cattura: la
  prova che lo stream è vivo anche quando l'immagine è ferma.

## Indice

- [Installazione](#installazione)
- [Uso](#uso)
- [Metriche](#metriche)
- [Come funziona](#come-funziona)
- [Modalità demo e self-test](#modalità-demo-e-self-test)
- [Sviluppo](#sviluppo)
- [Build dell'eseguibile](#build-delleseguibile)
- [Limiti](#limiti)
- [Roadmap](#roadmap)
- [Changelog](CHANGELOG.md)

## Installazione

### EXE per Windows (consigliato)

Scarica `PS5FrameAnalyzer-win64.zip` dall'[ultima release](https://github.com/blastbeng/ps5-frame-analyzer/releases/latest),
scompattalo e avvia `PS5FrameAnalyzer.exe`. Tieni l'intera cartella: accanto all'EXE ci sono le
librerie Qt necessarie. La release pubblica anche `SHA256SUMS`: confrontalo con
`Get-FileHash PS5FrameAnalyzer-win64.zip -Algorithm SHA256`.

Serve **Windows 11 x64**. La build viene prodotta da GitHub Actions a ogni tag `v*`.

### Da sorgente

Con Python 3.12 a 64 bit (PowerShell):

```powershell
git clone https://github.com/blastbeng/ps5-frame-analyzer
cd ps5-frame-analyzer
Set-ExecutionPolicy -Scope Process Bypass
.\run.ps1
```

`run.ps1` crea `.venv`, installa le dipendenze e avvia la GUI. Il log finisce in
`%LOCALAPPDATA%\PS5FrameAnalyzer\ps5-frame-analyzer.log` (su Linux in
`$XDG_STATE_HOME/PS5FrameAnalyzer/`), con `--log-level DEBUG` per i dettagli.

Manualmente:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m ps5_frame_analyzer
```

## Uso

1. Apri Chiaki-ng e connettiti alla console (oppure qualunque app che riproduce uno stream).
2. Premi **Aggiorna finestre** e seleziona la finestra del client.
3. Premi **Avvia monitor**. Il pannello mostra FPS visivi, percentili, frame time, acquisizione,
   frame invariati e stutter, con tre grafici e l'anteprima.
4. Regola **Filtro rumore**: più alto = ignora gli artefatti di compressione, più basso = rileva
   movimenti più sottili (default 12 su 16).
5. **Esporta CSV** salva tutti i campioni pubblicati della sessione.

La finestra catturata deve restare visibile: se la minimizzi o la copri completamente, WGC può
smettere di consegnare frame (lo vedi nella card «Acquisizione»).

## Metriche

| Metrica | Significato |
| --- | --- |
| **FPS visivi stimati** | Cambiamenti distinti al secondo nell'ultimo secondo di scena attiva. |
| **Media cambiamenti/s** | Media della sessione, solo sui segmenti attivi. |
| **1% low / 0,1% low** | FPS corrispondenti al 99° e 99,9° percentile dei tempi tra cambiamenti. |
| **Frame time medio** | Tempo medio tra due cambiamenti visivi consecutivi (ms). |
| **Acquisizione** | Frame consegnati dalla cattura ogni secondo: misura il flusso, non il contenuto. |
| **Frame invariati** | Frame acquisiti senza cambiamento rilevato (percentuale e conteggio). |
| **Stutter stimati** | Intervalli oltre 1,5× la mediana oppure 8 ms sopra la mediana. |
| **Stato** | `starting` → `live` → `static` (nessun cambiamento da 0,75 s). |

## Come funziona

```
finestra Windows ──WGC──▶ frame BGRA ──▶ firma luminanza ──▶ rilevamento cambi ──▶ statistiche
  (thread dedicato)          (copia)      ROI centrale,        celle cambiate +       intervalli,
                                          blocchi 4×4          delta medio            percentili,
                                                                                      stato, storico
```

- `ps5_frame_analyzer/windows.py` — enumera le finestre top-level visibili con Win32.
- `ps5_frame_analyzer/capture.py` — backend WGC e backend demo in un `QThread` dedicato; analizza
  ogni frame nella callback (il buffer nativo scade al ritorno) e limita l'anteprima a ~12 Hz.
- `ps5_frame_analyzer/analysis.py` — firma di luminanza a blocchi (niente aliasing), soglie di
  rumore, stati della scena, gestione dei segmenti e metriche di sessione.
- `ps5_frame_analyzer/sources.py` — feed sintetico deterministico (starfield, HUD, particelle,
  proiettili) usato da demo, self-test e test.
- `ps5_frame_analyzer/ui.py` — dashboard PySide6, grafici, export CSV, avvio CLI.
- `ps5_frame_analyzer/selftest.py` — 8 controlli headless: pipeline di misura e backend WGC.

Un frame conta come nuovo se cambia almeno l'1,2% delle celle **e** la differenza media supera
1,5 livelli: il rumore di compressione (±6 livelli per pixel) non produce cambiamenti, i movimenti
veri sì.

## Modalità demo e self-test

Nessuna PS5, nessuna finestra, nessuna scheda di acquisizione: il feed demo riproduce 16 s di
movimento, uno stutter ogni 8 s e 4 s di immagine congelata ogni 20 s.

```powershell
python -m ps5_frame_analyzer --demo        # GUI con feed sintetico
python -m ps5_frame_analyzer --self-test   # JSON con l'esito degli 8 controlli (exit code 0/1)
python -m ps5_frame_analyzer --version
```

Il self-test verifica cadenza 60 fps e 30 fps, tenuta dell'FPS su scena ferma, pause non conteggiate
come frame time, frame/s di acquisizione, rumore di compressione ignorato, reset di sessione e
l'importabilità del backend WGC (su Windows: è lo stesso controllo che la build di release esegue
sull'EXE pubblicato).

## Sviluppo

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
pytest
ruff check .
```

I test girano anche senza display (`QT_QPA_PLATFORM=offscreen`) e senza Windows: i test della
cattura WGC sono esclusi automaticamente, quelli della UI usano la piattaforma offscreen. La CI
esegue lint, test e self-test su Ubuntu e Windows per ogni push e pull request.

## Build dell'eseguibile

```powershell
.\build-exe.ps1
# → dist\PS5FrameAnalyzer\PS5FrameAnalyzer.exe
```

Lo script usa `.venv` se esiste, altrimenti il Python di sistema, e chiama PyInstaller con
`--onedir --windowed --collect-all windows_capture`. Il workflow
[`build-windows.yml`](.github/workflows/build-windows.yml) fa la stessa cosa su `windows-latest`:
verifica che nella cartella `dist` ci siano i binari nativi (`windows_capture`, pywin32, cv2 usato
dal backend), esegue `PS5FrameAnalyzer.exe --self-test` e richiede exit code 0, poi crea lo zip e
`SHA256SUMS`. A ogni tag `v*` allega entrambi alla release.

## Automazioni

| Workflow | Quando | Cosa fa |
| --- | --- | --- |
| [`ci.yml`](.github/workflows/ci.yml) | push su `main`, pull request | ruff + pytest + self-test su Ubuntu e Windows |
| [`build-windows.yml`](.github/workflows/build-windows.yml) | push su `main`, tag `v*`, manuale | test, PyInstaller, verifica backend WGC, smoke test del binario, zip + `SHA256SUMS` come artifact; su tag li allega alla release |
| [`pages.yml`](.github/workflows/pages.yml) | modifiche a `docs/` su `main` | pubblica il sito su GitHub Pages |

Per attivare tutto su un fork servono due impostazioni: **Settings → Pages → Source: GitHub Actions**
e un tag `v0.2.0` per far partire la prima build dell'EXE (`git tag v0.2.0 && git push --tags`).

## Limiti

- La misura descrive **il flusso visualizzato**, non il rendering interno della console.
- Compressione video, frame duplicati dal codificatore, refresh del monitor, compositor di Windows
  e occlusione della finestra entrano nel risultato.
- Scene quasi statiche con micro-animazioni (HUD, particelle) possono essere lette come movimento:
  agisci sul filtro rumore e confronta condizioni simili tra loro.
- Su finestre protette o superfici non condivisibili WGC può restituire frame vuoti o interrompersi.
- I percentili 1%/0,1% sono stime sui tempi tra cambiamenti visivi, non sui frame del motore.

## Roadmap

- Registrazione sessione (JSON/Parquet) con riepilogo comparabile tra run.
- Overlay sempre-in-primo-piano con FPS e 1% low.
- Preset di sensibilità per bitrate/scene e confronto automatico tra due sessioni.
- Cattura multi-monitor e ritaglio manuale della ROI.

## Licenza

Nessuna licenza esplicita è ancora stata scelta: il repository è pubblico per consultazione e uso
personale. Apri una issue se ti serve una licenza per un uso diverso.
