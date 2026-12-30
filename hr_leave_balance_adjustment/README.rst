============================
HR Leave Balance Adjustment
============================

Scheda **Ferie e permessi** sul dipendente, per gestire saldi e rettifiche
senza passare dalle singole allocazioni.

* **Saldi**: per ogni tipo di assenza con allocazione (ferie in giorni, ROL,
  ex festività e permessi in ore) mostra assegnato, goduto, richiesto,
  residuo e la prossima scadenza; in fondo il saldo della **banca ore**
  (Presenze).
* **Aggiorna saldo**: "Imposta il saldo a" (es. saldo iniziale dal cedolino)
  oppure "Aggiungi o togli", con data, motivo e scadenza facoltativa
  (residui degli anni precedenti da godere entro una data).
* Le aggiunte finiscono in un'allocazione approvata "Saldo e rettifiche"
  (una per tipo e scadenza); le riduzioni tolgono prima dalle quote che
  scadono prima, poi dalle rettifiche, poi dalle allocazioni a maturazione,
  senza mai scendere sotto quanto già goduto o richiesto. La banca ore usa le
  rettifiche delle ore extra di Presenze.
* **Movimenti**: ogni rettifica resta nello storico con saldo prima e dopo,
  motivo, data e utente. Elenco completo in *Ferie > Gestione > Rettifiche
  dei saldi*.

Saldi negativi e trasferimenti
==============================

* I saldi possono andare **in negativo** (es. saldo iniziale negativo dei
  riposi, anticipo di ferie): la parte mancante finisce in un'allocazione
  separata "Saldo negativo", e le aggiunte successive la riportano prima verso
  zero. Le quote positive non scendono mai sotto quanto già goduto. Anche la
  banca ore può essere negativa. Perché il dipendente possa *chiedere* assenze
  oltre il saldo serve l'opzione standard "Consenti saldo negativo" sul tipo.
* **Trasferisci ad altro saldo**: in un'unica operazione toglie da un saldo e
  aggiunge a un altro (es. dalla banca ore ai riposi compensativi), con
  coefficiente di conversione e tre modalità: quantità indicata, tutto il
  saldo di origine, quanto basta per azzerare il negativo della destinazione.
  I due movimenti restano collegati nello storico.

Coefficiente di scalatura
=========================

Sul tipo di assenza (*Ferie > Configurazione > Tipi di assenza*) il campo
**Coefficiente di scalatura** indica quanto scala ogni giorno o ora lavorativa
di assenza: con 1,2 un giorno di ferie scala 1,2 giorni, con 0,87 un'ora di
recupero scala 0,87 ore di banca ore. La richiesta mostra la durata lavorativa
e il coefficiente (es. "5 giorni lavorativi × 1,2"). Le assenze già registrate
non cambiano se il coefficiente viene modificato in seguito.

Straordinari pagati
===================

Sulla scheda del dipendente l'opzione **Accumula gli straordinari in banca ore**
(attiva di default) si può spegnere per chi preferisce farsi pagare gli
straordinari: restano nelle presenze ma non entrano nella banca ore, che
contiene solo le rettifiche manuali.

Permessi
========

* Il **dipendente** vede i propri saldi e movimenti (anche dalla scheda
  pubblica), non li modifica e non vede quelli dei colleghi.
* Il **responsabile diretto** e l'**approvatore ferie** del dipendente vedono e
  modificano i saldi dei propri collaboratori, anche senza diritti sul
  personale.
* **Responsabili ferie** e amministratori vedono e modificano tutti i saldi.

Dipende da ``hr_holidays_attendance`` (Ferie + Presenze).
