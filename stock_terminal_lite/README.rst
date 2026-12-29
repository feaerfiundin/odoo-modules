===================
Stock Terminal Lite
===================

Pagine leggere per terminali di magazzino (lettori Android, anche con browser
vecchi come Chromium 64), raggiungibili su ``/magazzino``.

Le pagine sono HTML generato dal server, con CSS in linea e pochissimo
JavaScript: non caricano gli asset di Odoo e pesano pochi KB. Lo scanner
lavora come una tastiera e chiude ogni lettura con Invio.

Funzioni
========

Inventario
  Si legge l'ubicazione, poi i prodotti. Ogni lettura aggiunge 1 pezzo, oppure
  la quantità scritta prima. I conteggi vanno in *Inventario fisico*: li
  controlla e applica l'ufficio.

Prelievi e ricevimenti
  Elenco delle consegne e dei ricevimenti da lavorare. Le righe sono ordinate
  per ubicazione. Ogni lettura aumenta la quantità prelevata. Alla validazione,
  se mancano pezzi, si sceglie se tenere aperto il resto.

Trasferimenti interni
  Si sceglie da dove a dove, per esempio dal magazzino a un furgone (se c'è
  ``repair_van_stock`` i furgoni compaiono come pulsanti). Leggendo
  un'ubicazione si cambia lo scaffale da cui si prende o in cui si mette.
  Il movimento registra le ubicazioni esatte lette.

Verifica continua della giacenza
  Prima di validare un prelievo o un trasferimento, per ogni prodotto e
  ubicazione di origine il terminale mostra quanti pezzi dovrebbero restare.
  L'operatore conferma, oppure scrive quanti ne conta. La verifica viene
  scritta nei messaggi del prodotto, con autore e data. Se c'è una differenza,
  il conteggio finisce anche in *Inventario fisico*.

Etichette QR
  Stampa *Etichette QR (A4 70x37)* su prodotti e ubicazioni, su fogli adesivi
  A4 da 3 x 8. Il QR del prodotto contiene il codice a barre, oppure il codice
  interno. L'azione *Genera codici per etichette QR* assegna alle ubicazioni
  senza codice un codice breve (``LOC00123``).

Configurazione
==============

* Gli utenti devono avere il gruppo *Inventario / Utente*.
* Con ``workers = 0`` Odoo chiude le connessioni ferme da più di 2 secondi.
  Con terminali su Wi-Fi debole conviene avviare Odoo con
  ``ODOO_HTTP_SOCKET_TIMEOUT=30``.
* Il menu *Inventario > Terminale* apre le pagine dal PC.

Limiti
======

* Lotti, numeri di serie e colli non sono gestiti.
* Le quantità sono espresse nell'unità di misura del prodotto.
* Se la validazione richiede altre conferme di Odoo (per esempio i controlli
  di qualità), il documento va chiuso dal PC.
