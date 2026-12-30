==================
Auth Session Guard
==================

Sicurezza delle sessioni di Odoo 18.

Chiusura per inattività
=======================

* Nel browser un timer, condiviso fra le schede, conta il tempo senza attività
  dell'utente (mouse, tastiera, tocco). Prima della scadenza compare un avviso
  con il pulsante *Continua*. Alla scadenza la pagina esegue il logout e torna
  al login, anche se nessuno la ricarica.
* Sul server ogni richiesta controlla l'ultima attività della sessione: le
  schede chiuse e i PC spenti scadono lo stesso.
* Le richieste automatiche del browser (websocket, notifiche, immagini) non
  contano come attività.
* Le pagine del terminale (``/magazzino`` di ``stock_terminal_lite``) possono
  avere un tempo proprio.

Sessioni contemporanee
======================

Massimo *N* sessioni attive per ogni coppia utente + indirizzo IP (2 di
default). Al nuovo accesso si chiude la sessione usata meno di recente; chi la
usava torna al login. Da IP diversi ogni dispositivo ha le sue *N* sessioni.

Le schede dello stesso browser condividono la stessa sessione e contano come
una sola.

Configurazione
==============

*Impostazioni > Sessioni*:

* minuti di inattività e secondi di preavviso (0 = mai);
* minuti per le pagine del terminale e loro indirizzi;
* sessioni per utente e IP (0 = nessun limite);
* utenti esclusi dalla scadenza e utenti esclusi dal limite;
* prefissi delle richieste automatiche.

*Impostazioni > Utenti e aziende > Sessioni* elenca le sessioni, con stato,
IP, ultima attività e motivo di chiusura; quelle attive si possono chiudere.

Note
====

* Dietro un proxy (nginx) attivare ``proxy_mode`` perché Odoo veda l'IP reale.
* Un'azione pianificata ogni ora segna come scadute le sessioni ferme e
  cancella lo storico più vecchio di 90 giorni.
