# Changelog

Modifiche rilevanti di `base_repair` (porting 18.0). Formato:
[Keep a Changelog](https://keepachangelog.com/it/1.1.0/); le versioni seguono il
manifest (`18.0.x.y.z`). Fra parentesi i commit.

## [Non rilasciato]

### Aggiunto

- Test: ubicazione cliente, nome modificabile, servizi consegnati a fine riparazione,
  stampa senza note interne (2cac08e).

### Corretto

- Con un seriale si propone l'ubicazione di quella macchina, non di tutte quelle dello
  stesso prodotto; l'ubicazione clienti generica non viene più proposta (4ab9a32).
- Cambiando il seriale nel form, un seriale senza ubicazione cliente riporta l'origine e
  la destinazione al default del tipo operazione.
- Nessun nome aziendale nel repository pubblico (42a8ea8).
- Tre etichette erano scritte in italiano nel codice (note storiche 14-16, servizi della
  riga di vendita, riga di vendita del servizio): ora sono in inglese, e l'italiano
  resta uguale grazie a `i18n/it.po`, che ha anche le voci mancanti (Ordine di
  riparazione, Riferimento riparazione, Servizio della riparazione); aggiunto
  `base_repair.pot` (7fe1f60).

### Modificato

- Refactoring senza cambi di comportamento: ubicazione cliente impostata da un solo
  metodo per origine e destinazione (27eb4c9).
- Commenti del codice (Summary / Parameters / Return, paragrafi).

## [18.0.1.2.0]

### Aggiunto

- Porting dalla 14.0: data e durata, calendario, servizi fatturabili a fine lavoro, nome
  modificabile, note storiche, ubicazione cliente proposta, stampa senza note interne.
