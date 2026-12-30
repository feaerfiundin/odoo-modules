# Changelog

Tutte le modifiche rilevanti di `hr_leave_balance_adjustment`.
Formato [Keep a Changelog](https://keepachangelog.com/it/1.1.0/); le versioni seguono quelle
del manifest (`18.0.x.y.z`). I riferimenti fra parentesi sono i commit.

## [Unreleased]

Prima versione, non ancora rilasciata in produzione (manifest `18.0.1.0.0`).

### Added
- Tab **Ferie e permessi** sulla scheda del dipendente (completa e pubblica): tabella dei saldi
  per tipo di assenza con allocazione e banca ore, elenco dei movimenti (291ee50).
- Procedura **Aggiorna saldo** con "Imposta il saldo a" e "Aggiungi o togli", data, motivo e
  scadenza facoltativa; storico `hr.leave.balance.adjustment` con saldo prima e dopo; menu
  *Ferie > Gestione > Rettifiche dei saldi* (291ee50).
- Permessi: il dipendente vede i propri saldi; responsabile diretto e approvatore ferie
  modificano quelli dei collaboratori; responsabili ferie tutti (291ee50).
- Quantità inseribile in giorni o in ore, con conversione secondo l'orario del dipendente;
  colonna *Inserito* nello storico (6f8df31).
- **Coefficiente di scalatura** sui tipi di assenza (es. ferie 1,2, recupero straordinari
  0,87) e riga *Scalatura* sulla richiesta (aeade5e).
- Opzione per dipendente **Accumula gli straordinari in banca ore** (straordinari pagati)
  (aeade5e).
- **Saldi negativi** tramite la quota separata "Saldo negativo", riportata a zero dalle
  aggiunte successive (fc3a5d9).
- Operazione **Trasferisci ad altro saldo** con coefficiente di conversione e quantità
  indicata, tutto il saldo di origine o quanto basta per azzerare il negativo; movimenti
  collegati e filtro *Trasferimenti* (fc3a5d9).

### Changed
- Le etichette delle unità della procedura guidata sono traducibili (cb2cad5).
- Refactoring senza cambi di comportamento: conversioni, domini delle allocazioni, costanti di
  precisione, tabella dei saldi in `models/balance_summary.py`, riduzione e copertura del saldo
  negativo, controlli e anteprima divisi in funzioni, test per scenario (283158b, 1b94715,
  0de79ec, 023a44c, 98e5fb9, 7ffa798, 17c1dfb, a5a8795, d2d66f2, e5e5cc7, 5b74ce3, b624f05).

### Fixed
- Inserendo ore su un saldo in giorni la quantità veniva arrotondata a 2 decimali
  (es. 1 ora = 0,13 giorni invece di 0,125) (f44eda4).
- Una quota ridotta a zero era riconosciuta con 4 decimali invece di 6 (7872d23).
