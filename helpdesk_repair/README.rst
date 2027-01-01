=============================
Ticket helpdesk e riparazioni
=============================

Collega i ticket di ``helpdesk_mgmt`` (OCA) alle riparazioni di Odoo 18 Community.

Funzioni
========

* **Dal ticket:** "Crea riparazione" apre una riparazione già compilata con cliente,
  prodotto e descrizione del problema. Un ticket può avere più riparazioni, contate in
  un pulsante.
* **Dalla riparazione:** campo "Ticket", pulsante per aprirlo e "Crea ticket" se manca.
* **Nome:** il numero del ticket si aggiunge al nome della riparazione (``RMA/2026/00002``
  → ``RMA/2026/00002/HT00002``). Un nome che contiene già un numero HT e le riparazioni
  chiuse non vengono toccati. Cambiando ticket a una riparazione che ha già un numero
  nel nome, il nome resta quello di prima.
* **Azienda:** ticket e riparazioni creati dai pulsanti nascono nell'azienda del
  documento di partenza, se l'utente vi ha accesso.
* **Storico:** all'installazione le riparazioni con un numero HT nel nome vengono
  collegate al ticket, se l'azienda del cliente coincide. Con più ticket con lo stesso
  numero si preferisce quello dello stesso cliente, poi quello della stessa azienda. Le
  altre si trovano con il filtro "Ticket da controllare".

Dipendenze
==========

* `OCA/helpdesk <https://github.com/OCA/helpdesk>`_ 18.0: ``helpdesk_mgmt``,
  ``helpdesk_product``
* `OCA/repair <https://github.com/OCA/repair>`_ 18.0: ``repair_service`` (tramite
  ``base_repair``)
* ``base_repair`` (../base_repair/) di questo repository

Il modulo ha ``auto_install``: si installa da solo quando le dipendenze sono presenti.

Struttura
=========

* ``models/repair_order.py``, ``models/helpdesk_ticket.py``: campi, pulsanti, valori
  predefiniti dal documento di partenza (chiavi di contesto ``helpdesk_repair_from_*``,
  non ``default_*``, che passerebbero anche ai ricambi).
* ``models/tools.py``: azione che apre un form, azienda del documento di partenza.
* ``hooks.py``: collegamento dello storico all'installazione (SQL).
* Test: ``odoo-bin -u helpdesk_repair --test-tags /helpdesk_repair``.

Il modulo nasce con la 18: nella migrazione di un database si installa da solo con le
sue dipendenze (``auto_install``) e collega lo storico.

Da fare
=======

* Cambio automatico della fase del ticket quando la riparazione è completata.

Licenza: AGPL-3.
