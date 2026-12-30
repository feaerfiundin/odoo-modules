============================
HR Leave Balance Adjustment
============================

Scheda **Ferie e permessi** sul dipendente per vedere e correggere i saldi di
ferie, permessi e banca ore senza passare dalle singole allocazioni di Odoo.
Ogni correzione resta nello storico con motivo, data, utente e saldo prima e
dopo.

Odoo 18 Community. Dipende da ``hr_holidays_attendance`` (Ferie + Presenze).
Documentazione tecnica in ``docs/ARCHITECTURE.md``, modifiche in
``CHANGELOG.md``.

Installazione
=============

#. Rendere disponibili i sorgenti di ``hr_holidays``, ``hr_attendance`` e
   ``hr_holidays_attendance`` e mettere il modulo nell'``addons_path``.
#. Installare **HR Leave Balance Adjustment** da *Applicazioni* (oppure
   ``odoo-bin -i hr_leave_balance_adjustment``).

Non crea azioni pianificate né dati iniziali.

Configurazione
==============

Tipi di assenza
---------------

In *Ferie > Configurazione > Tipi di assenza*:

* **Unità** (standard): giorni per le ferie, ore per permessi e recuperi.
  La scheda e le rettifiche usano l'unità del tipo.
* **Coefficiente di scalatura** (nuovo, predefinito 1): quanto scala ogni
  giorno o ora *lavorativa* di assenza. Esempi: 1,2 se il contratto conta
  ogni giorno di ferie come 1,2; 0,87 per un recupero straordinari che scala
  dalla banca ore meno di un'ora per ogni ora di assenza. La richiesta di
  assenza mostra la riga *Scalatura* (es. "5 giorni lavorativi × 1,2").
* **Consenti saldo negativo** (standard): serve solo se il dipendente deve
  poter *chiedere* assenze oltre il saldo. Le rettifiche del modulo possono
  portare un saldo in negativo anche senza.

Dipendenti
----------

Nella scheda *Ferie e permessi* (visibile all'ufficio personale):

* **Accumula gli straordinari in banca ore** (attivo di default). Spento, gli
  straordinari restano nelle presenze, da pagare, ma non entrano nella banca
  ore, che contiene solo le rettifiche manuali.

Uso
===

Scheda Ferie e permessi
-----------------------

Sulla scheda del dipendente, tab **Ferie e permessi**:

* tabella dei saldi: per ogni tipo con allocazione assegnato, goduto,
  richiesto, residuo (in rosso se negativo) e prossima scadenza; in fondo la
  **Banca ore**;
* elenco dei **Movimenti** (le rettifiche registrate);
* pulsante **Aggiorna saldo** per chi può modificare.

Aggiorna saldo
--------------

Tre operazioni:

**Imposta il saldo a**
  Il saldo diventa il valore indicato; viene registrata la differenza. Per i
  saldi iniziali (dal cedolino) e per allineare un saldo.

**Aggiungi o togli**
  Variazione positiva o negativa. Per le aggiunte si può indicare una
  **scadenza** (es. residui degli anni precedenti): quella quota viene
  consumata per prima e azzerata da Odoo alla scadenza.

**Trasferisci ad altro saldo**
  Toglie da un saldo e aggiunge a un altro in un'unica operazione (es. dalla
  banca ore ai riposi compensativi), con un **coefficiente di conversione**
  (predefinito 1) e tre modi di indicare la quantità: quella scritta, *tutto
  il saldo di origine*, *quanto basta per azzerare il negativo della
  destinazione*. I due movimenti restano collegati.

In tutte le operazioni:

* la quantità si inserisce in **giorni** o in **ore**; se diversa dall'unità
  del saldo viene convertita con le ore giornaliere dell'orario del
  dipendente (es. 8);
* la finestra mostra saldo attuale e saldo dopo (anche della destinazione) e
  avvisa se un saldo diventa negativo;
* data e **motivo** sono obbligatori.

Saldi negativi
--------------

Una riduzione che supera il saldo porta il saldo in negativo: la parte
mancante va in una quota separata **"Saldo negativo"**, che le aggiunte
successive riportano prima a zero. Le quote già usate da assenze godute o
richieste non vengono toccate. Anche la banca ore può andare in negativo.

Storico
-------

*Ferie > Gestione > Rettifiche dei saldi* (responsabili ferie): tutti i
movimenti, raggruppabili per dipendente o saldo, con il filtro
*Trasferimenti*. Ogni movimento riporta il valore inserito (es. "1 giorno"),
la variazione nell'unità del saldo, saldo prima e dopo, motivo e utente. I
movimenti non si modificano né si cancellano: un errore si corregge con un
nuovo movimento.

Permessi
========

* **Il dipendente** vede i propri saldi e movimenti (anche dalla scheda
  pubblica), non li modifica e non vede quelli dei colleghi.
* **Il responsabile diretto e l'approvatore ferie** del dipendente vedono e
  modificano i saldi dei propri collaboratori, anche senza diritti sul
  personale.
* **Responsabili ferie e amministratori** vedono e modificano tutti i saldi.

L'opzione *Accumula gli straordinari in banca ore* è modificabile solo
dall'ufficio personale.

Limiti noti
===========

* Il coefficiente di scalatura vale per le richieste nuove o di cui si
  cambiano le date: le assenze già registrate non vengono ricalcolate.
* Odoo mostra i saldi con 2 decimali; le quantità sono salvate con 6.
* Riattivando *Accumula gli straordinari in banca ore* rientrano nel saldo
  anche gli straordinari passati.
* Le allocazioni create dal modulo risultano modificate dall'utente di
  sistema (OdooBot): l'autore reale è nello storico delle rettifiche.

Licenza
=======

AGPL-3 (vedi ``LICENSE``).
