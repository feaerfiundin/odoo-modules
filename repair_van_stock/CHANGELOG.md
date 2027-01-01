# Changelog

Modifiche rilevanti di `repair_van_stock`. Formato:
[Keep a Changelog](https://keepachangelog.com/it/1.1.0/); le versioni seguono il
manifest (`18.0.x.y.z`). Fra parentesi i commit.

## [Non rilasciato]

### Corretto

- Cambiando tecnico o origine componenti su una riparazione confermata la riserva viene
  rifatta sul nuovo furgone; il furgone del tecnico si propone solo se sta dentro
  l'origine componenti, prima il vincolo impediva di salvare (c500d37).
- Cambiando l'origine componenti resta il furgone scelto a mano, se ci sta dentro
  (7a536e7).
- Etichette, aiuti, filtro Furgoni e i due messaggi di errore erano in italiano nel
  codice: ora sono in inglese, con l'italiano di prima in `i18n/it.po`; aggiunto
  `repair_van_stock.pot` (95fccac).

### Modificato

- Refactoring senza cambi di comportamento: un solo ritorno al prelievo standard e passi
  di prelievo senza duplicati; helper unico dei test per le quantità riservate.
- Commenti del codice (Summary / Parameters / Return, paragrafi).
- README: limiti sulla disponibilità prevista e sulla riserva a confezioni intere.

## [18.0.1.1.0]

### Aggiunto

- Ricambi delle riparazioni prima dal furgone del tecnico, poi dal magazzino;
  trasferimenti prima dal magazzino, poi dai furgoni.
