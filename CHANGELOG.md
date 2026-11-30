# Changelog

Tutte le modifiche rilevanti di questo progetto sono documentate qui.
Il formato segue [Keep a Changelog](https://keepachangelog.com/it/1.1.0/) e il progetto usa
[Semantic Versioning](https://semver.org/lang/it/).

## [0.2.0] — 2026-11-30

### Corretto

- **Il contatore non crolla più sulle immagini ferme.** Dopo 0,75 s senza cambiamenti la scena
  passa allo stato `static`: l'app mostra l'ultimo FPS stabile con il badge «IMMAGINE FERMA»
  invece di azzerare il valore, e lo indica anche nella barra di stato.
- **Le pause non falsano più le statistiche.** Un intervallo superiore a 1 s chiude il segmento:
  il tempo fermo non finisce in frame time, 1% low, 0,1% low e stutter (prima una pausa produceva
  uno stutter enorme e faceva crollare i percentili).
- **Firme di luminanza a blocchi 4×4** al posto del campionamento a punti: i piccoli oggetti in
  movimento non venivano più rilevati per aliasing, con FPS sottostimati e falsi stutter.
- Il rumore di compressione non genera più cambiamenti (controllo su frazione di celle cambiate e
  delta medio, non solo su un conteggio di pixel).
- `public_metrics()` non va più in errore se riceve un report vuoto.

### Aggiunto

- Stato della sessione `starting` / `live` / `static` esposto nelle metriche e nella UI.
- Card **Acquisizione**: frame/s consegnati dalla cattura, indipendenti dal contenuto
  (`delivery_fps`), con relativo grafico; dimostra che lo stream è vivo anche su scena ferma.
- **Modalità demo** (`Demo` nella UI o `--demo`): feed sintetico deterministico a 60 fps con hitch
  periodici e scena congelata, senza PS5, finestra o scheda di acquisizione.
- Modulo `sources.py` con il generatore di gameplay sintetico condiviso da demo, test e self-test.
- **Self-test headless** (`python -m ps5_frame_analyzer --self-test`, `--verbose`): 8 controlli su
  cadenza 60/30 fps, scena ferma, pause, delivery rate, rumore di compressione, reset e importabilità
  del backend WGC.
- **Export CSV** della sessione (timestamp, stato, fps, held_fps, delivery_fps, frame time, stutter).
- Flag CLI `--version` e `--log-level`; log su file in `%LOCALAPPDATA%\PS5FrameAnalyzer`.
- Test suite `pytest` (analisi, feed sintetico, CLI, UI offscreen) e configurazione `ruff`.
- Metadati di pacchetto in `pyproject.toml` (installabile con `pip install -e .`).
- Workflow GitHub Actions: CI (Ubuntu + Windows: lint, test, self-test), build Windows con
  PyInstaller e release automatica su tag `v*`, deploy della documentazione su GitHub Pages.
- La build di release non pubblica più un EXE senza backend: verifica i binari nativi in `dist`
  (`windows_capture`, pywin32, cv2), esegue `PS5FrameAnalyzer.exe --self-test` e richiede exit code 0,
  allega alla release anche `SHA256SUMS`.
- Sito del progetto su https://blastbeng.github.io/ps5-frame-analyzer/.

### Modificato

- `LiveFrameAnalyzer` riscritto: `AnalyzerConfig` immutabile con le soglie, `reset()`,
  `snapshot()`, gestione esplicita degli intervalli e degli stati.
- Il worker di cattura gira su un `QThread` dedicato (`WorkerThread`) per evitare che il loop di
  acquisizione finisca sul thread grafico e blocchi la finestra.
- Messaggi di errore più esplicativi quando `windows-capture` non è disponibile o la finestra non
  è acquisibile; le finestre dell'app stessa e quelle troppo piccole vengono filtrate.
- `build-exe.ps1` funziona anche senza `.venv` (usa il Python di sistema, come in CI) e risolve i
  pacchetti con `--paths .`.
- README riscritto per GitHub, con screenshot, badge, guida rapida e limiti espliciti.

## [0.1.0] — 2026-11-28

### Aggiunto

- Prototipo: cattura di una finestra con Windows Graphics Capture, stima degli FPS visivi,
  frame time, 1% low e 0,1% low, contatore di frame invariati e stutter.
- Dashboard PySide6 con selettore finestra, anteprima, slider del filtro rumore e due grafici.
- Script `run.ps1` (ambiente `.venv` + avvio) e `build-exe.ps1` (PyInstaller su Windows).

[0.2.0]: https://github.com/blastbeng/ps5-frame-analyzer/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/blastbeng/ps5-frame-analyzer/releases/tag/v0.1.0
