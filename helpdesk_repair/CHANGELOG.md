# Changelog

Modifiche rilevanti di `helpdesk_repair`. Formato:
[Keep a Changelog](https://keepachangelog.com/it/1.1.0/); le versioni seguono il
manifest (`18.0.x.y.z`). Fra parentesi i commit.

## [Non rilasciato]

### Aggiunto

- Test: riparazione dal ticket e viceversa, copie, nome, hook di collegamento.

### Corretto

- Con un prefisso dei ticket diverso da HT il numero non viene più aggiunto al nome a
  ogni modifica; l'hook, con più ticket con lo stesso numero, prende quello dello stesso
  cliente (dd54f24) e poi quello della stessa azienda (1f1b8e7).
- Ticket e riparazioni creati dai pulsanti nascono nell'azienda del documento di
  partenza (1f1b8e7).
- Nome aziendale tolto da manifest, log, tabella temporanea e chiavi di contesto.
- Etichette, pulsanti, filtri, aiuto e titolo della finestra delle riparazioni erano in
  italiano nel codice, quindi non traducibili: ora sono in inglese, con l'italiano di
  prima in `i18n/it.po`; aggiunto `helpdesk_repair.pot` (43e36d1).
- Anche i titoli delle finestre aperte da _Crea riparazione_ e _Crea ticket_ erano
  rimasti in italiano nel codice: ora sono traducibili, con lo stesso testo italiano.

### Modificato

- Refactoring senza cambi di comportamento: azioni form, ticket di partenza e azienda di
  partenza da helper comuni.
- Commenti del codice (Summary / Parameters / Return, paragrafi).

## [18.0.1.0.0]

### Aggiunto

- Riparazioni dai ticket e ticket dalle riparazioni, numero del ticket nel nome,
  collegamento dello storico all'installazione.
