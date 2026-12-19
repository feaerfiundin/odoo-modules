# Ticket helpdesk e riparazioni

Collega i ticket di `helpdesk_mgmt` (OCA) alle riparazioni di Odoo 18 Community.

## Funzioni

- **Dal ticket:** "Crea riparazione" apre una riparazione già compilata con cliente, prodotto e
  descrizione del problema. Un ticket può avere più riparazioni, contate in un pulsante.
- **Dalla riparazione:** campo "Ticket", pulsante per aprirlo e "Crea ticket" se manca.
- **Nome:** il numero del ticket si aggiunge al nome della riparazione
  (`RMA/2026/00002` → `RMA/2026/00002/HT00002`). Un nome che contiene già un numero HT e le
  riparazioni chiuse non vengono toccati.
- **Storico:** all'installazione le riparazioni con un numero HT nel nome vengono collegate al
  ticket, se l'azienda coincide. Le altre si trovano con il filtro "Ticket da controllare".

## Dipendenze

- [OCA/helpdesk](https://github.com/OCA/helpdesk) 18.0: `helpdesk_mgmt`, `helpdesk_product`
- [OCA/repair](https://github.com/OCA/repair) 18.0: `repair_service` (tramite `base_repair`)
- [`base_repair`](../base_repair/) di questo repository

Il modulo ha `auto_install`: si installa da solo quando le dipendenze sono presenti.

## Da fare

- Cambio automatico della fase del ticket quando la riparazione è completata.

Licenza: AGPL-3.
