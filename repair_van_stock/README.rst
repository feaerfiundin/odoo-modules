================
Repair Van Stock
================

Ricambi delle riparazioni prelevati prima dal **furgone** del tecnico e, per
quello che manca, dal magazzino.

Funzionamento
=============

* Ubicazioni: il flag **Furgone** segna le ubicazioni dei mezzi di assistenza
  (filtro "Furgoni" nella ricerca).
* Utenti: il campo **Furgone** (scheda Preferenze) è il furgone del tecnico.
* Riparazioni: il campo **Furgone** è proposto dal Responsabile ed è
  modificabile finché la riparazione è in bozza o confermata. Il furgone deve
  stare dentro l'ubicazione origine componenti (es. ``WH/Stock``): il furgone
  di un tecnico che sta fuori non viene proposto. Cambiando l'origine
  componenti resta il furgone scelto a mano, se ci sta ancora dentro.
* Riserva dei componenti di una riparazione:

  1. prima dal furgone della riparazione (sotto-ubicazioni comprese);
  2. il resto dall'ubicazione origine, **escludendo tutti i furgoni**: una
     riparazione non usa mai la merce di un altro furgone, e una riparazione
     senza furgone usa solo il magazzino.

* Riserva di consegne, trasferimenti e altri movimenti che partono da
  un'ubicazione con furgoni dentro: **prima il magazzino, poi i furgoni**.

* Se su una riparazione confermata cambia il furgone (a mano, cambiando il
  tecnico o l'origine componenti), la riserva dei componenti non ancora
  prelevati viene rifatta.
* Le righe di movimento mostrano l'ubicazione reale di prelievo, quindi le
  giacenze dei furgoni restano corrette.

Limiti
======

* Un ricambio che manca nel furgone della riparazione e in magazzino, ma è
  in un altro furgone, resta non disponibile (scelta voluta): si sposta con
  un trasferimento manuale e poi si controlla la disponibilità.
* La disponibilità prevista dei componenti (colonna e badge della
  riparazione) è quella standard di Odoo e conta anche la merce degli altri
  furgoni: una riparazione può risultare "disponibile" anche se la riserva non
  trova pezzi.
* Prodotti con riserva solo a confezioni intere: il prelievo diviso fra
  furgone e magazzino arrotonda ogni passo per conto suo e può riservare meno
  di quanto basterebbe sommando i due.
* Il rifornimento dei furgoni (trasferimenti magazzino → furgone, regole di
  riordino) resta quello standard di Odoo.

Test
====

``tests/test_repair_van_stock.py``: furgone proposto dal tecnico, prima furgone
poi magazzino, altri furgoni mai usati, riparazione senza furgone, cambio
furgone o tecnico dopo la conferma, furgone scelto che resta cambiando
l'origine, furgone del tecnico fuori dall'origine, giacenze dopo la chiusura,
vincoli; trasferimenti prima dal magazzino e poi dai furgoni. Si lanciano con
``odoo-bin -u repair_van_stock --test-tags /repair_van_stock``.
