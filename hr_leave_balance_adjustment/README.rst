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

Permessi
========

* Il **dipendente** vede i propri saldi e movimenti (anche dalla scheda
  pubblica), non li modifica e non vede quelli dei colleghi.
* Il **responsabile diretto** e l'**approvatore ferie** del dipendente vedono e
  modificano i saldi dei propri collaboratori, anche senza diritti sul
  personale.
* **Responsabili ferie** e amministratori vedono e modificano tutti i saldi.

Dipende da ``hr_holidays_attendance`` (Ferie + Presenze).
