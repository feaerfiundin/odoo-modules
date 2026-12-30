# Architettura di `hr_leave_balance_adjustment`

Documento per chi mantiene il modulo. L'uso è descritto in `../README.rst`, le modifiche in
`../CHANGELOG.md`.

## 1. Panoramica

Il modulo non ha una contabilità propria dei saldi: **i saldi restano quelli di Odoo**. Le
ferie e i permessi sono la somma delle allocazioni (`hr.leave.allocation`) meno le assenze; la
banca ore è `hr.employee.total_overtime` (Presenze). Ogni rettifica:

1. legge il saldo con le API standard (`hr.leave.type.get_allocation_data`,
   `total_overtime`);
2. modifica o crea **allocazioni marcate `balance_managed`**, oppure crea una rettifica delle
   ore extra (`hr.attendance.overtime`, `adjustment=True`);
3. registra un movimento `hr.leave.balance.adjustment` con saldo prima e dopo.

Così il resto di Odoo (richieste di assenza, report, scadenze, maturazioni) vede saldi
coerenti senza conoscere il modulo.

```
Scheda dipendente (tab Ferie e permessi)
  └─ Aggiorna saldo ─► hr.leave.balance.adjust.wizard (anteprima, conversioni)
                           └─ action_confirm
                                ├─ _apply_adjustment ──┬─ ferie/permessi ─► allocazioni balance_managed
                                │                      └─ banca ore ─────► hr.attendance.overtime (adjustment)
                                └─ _apply_transfer ─── 2 × _apply_adjustment, movimenti collegati
                           ▼
                 hr.leave.balance.adjustment (storico)
```

## 2. Dipendenze

- `hr_holidays_attendance` (porta `hr_holidays`, `hr_attendance`, `hr`, `resource`).
- Nessuna libreria esterna, nessuna azione pianificata, nessun controller.

## 3. Struttura

| Percorso | Contenuto |
|---|---|
| `models/hr_leave_balance_adjustment.py` | Modello dei movimenti e logica: permessi, lettura dei saldi, conversioni, registrazione, allocazioni, trasferimenti |
| `models/balance_summary.py` | Mixin astratto `hr.leave.balance.summary.mixin`: tabella HTML dei saldi, `_unit_label`, `_fmt`, `PREC` |
| `models/hr_employee.py` | Mixin `hr.leave.balance.mixin` (campi calcolati della tab) su `hr.employee` e `hr.employee.public`; opzione `overtime_bank` e calcolo della banca ore |
| `models/hr_leave_allocation.py` | Campo `balance_managed` e vincolo `duration_check` esteso |
| `models/hr_leave_type.py` | Campo `deduction_factor` |
| `models/hr_leave.py` | Coefficiente applicato alla durata delle assenze; nota *Scalatura* |
| `wizards/` | Procedura guidata *Aggiorna saldo* |
| `views/hr_employee_views.xml` | Tab sulle due schede, elenco e menu dei movimenti, campi su tipo e richiesta |
| `security/` | Diritti sui modelli e regole di visibilità dei movimenti |
| `tests/test_balance_adjustment.py` | 11 test (vedi §7) |

## 4. Modelli e campi

### `hr.leave.balance.adjustment` (nuovo)
Movimento di sola lettura per gli utenti: si crea solo da codice (`sudo`) dopo i controlli.

| Campo | Significato |
|---|---|
| `employee_id`, `date`, `reason`, `user_id` | Chi, quando, perché, registrato da |
| `kind` | `leave` (ferie e permessi) o `overtime` (banca ore) |
| `leave_type_id`, `unit` | Tipo di assenza e unità del saldo (`day`/`hour`) |
| `quantity` | Variazione nell'unità del saldo (4 decimali mostrati, 6 calcolati) |
| `entered` | Valore inserito dall'utente con la sua unità (es. "1 giorno") |
| `balance_before`, `balance_after`, `date_to` | Saldo prima e dopo, scadenza della quota aggiunta |
| `allocation_ids`, `overtime_id` | Record di Odoo toccati |
| `balance_name` | Nome del saldo, memorizzato per raggruppare |
| `transfer_id` | L'altro movimento dello stesso trasferimento |

### Estensioni
- `hr.leave.allocation.balance_managed`: allocazione gestita dal modulo. Nomi usati:
  "Saldo e rettifiche", "Residuo con scadenza gg/mm/aaaa", "Saldo negativo".
- `hr.leave.type.deduction_factor` (default 1, > 0).
- `hr.employee.overtime_bank` (default vero, tracciato, gruppo `hr.group_hr_user`).
- `hr.employee` / `hr.employee.public`: `leave_balance_visible`, `leave_balance_can_edit`,
  `leave_balance_html`, `leave_balance_adjustment_ids` (non memorizzati, dipendono da `uid`).

## 5. Flussi

### Rettifica (`_apply_adjustment`)
1. `_check_request`: permessi (`_can_manage`), motivo, tipo.
2. Saldo attuale con `_current_balance`; variazione = quantità (`add`) o quantità − saldo
   (`set`), arrotondata a `QTY_PREC` (6).
3. `_check_delta`: variazione non nulla a 2 decimali, scadenza solo per aggiunte e non
   anteriore alla data.
4. Banca ore: crea `hr.attendance.overtime` con `adjustment=True` e `duration` = variazione.
5. Ferie e permessi: `_add_to_allocations` o `_take_from_allocations` (sotto).
6. Crea il movimento e rilegge il saldo per `balance_after`.

### Aggiunta (`_add_to_allocations`)
1. Senza scadenza: `_cover_negative` riporta verso zero le quote "Saldo negativo"; una quota
   che arriva a zero viene rifiutata.
2. Il resto va sulla quota gestita positiva con la stessa scadenza (o in una nuova,
   `_create_managed_allocation`, approvata subito).

### Riduzione (`_take_from_allocations`)
1. Ordine (`_reduction_order`): quote gestite con scadenza (prima quelle che scadono prima),
   quote gestite senza scadenza, allocazioni a maturazione più recenti. Le allocazioni normali
   create a mano in Odoo non vengono toccate.
2. Da ciascuna si toglie al massimo il **residuo non goduto né richiesto**
   (`_get_consumed_leaves` di Odoo); una quota normale che arriva a zero viene rifiutata.
3. Quello che manca va nel "Saldo negativo" (`_book_negative`).

### Trasferimento (`_apply_transfer`)
Due `_apply_adjustment` in modalità `add` (−origine, +destinazione) nella stessa transazione;
le quantità arrivano già convertite dalla procedura guidata (unità di ciascun saldo e
coefficiente di conversione). I movimenti si puntano a vicenda con `transfer_id`.

### Coefficiente di scalatura (`hr.leave._get_durations`)
Dopo il calcolo standard (giorni arrotondati per eccesso per i tipi a giorni), giorni e ore di
ogni assenza vengono moltiplicati per `deduction_factor`. Poiché `number_of_days` e
`number_of_hours` sono la base di allocazioni, saldi e scalatura della banca ore
(`hr_holidays_attendance` usa `number_of_hours`), il coefficiente vale ovunque senza altre
modifiche.

### Straordinari pagati (`hr.employee._compute_total_overtime`)
Per i dipendenti con `overtime_bank` spento il saldo è la somma delle sole rettifiche
(`adjustment=True`), che comprendono quelle del modulo e le scalature dei recuperi.

## 6. Decisioni

| # | Decisione | Motivo | Alternativa scartata |
|---|---|---|---|
| D1 | Rettifiche come allocazioni e rettifiche di ore extra standard | Il resto di Odoo vede saldi coerenti senza modifiche | Saldo parallelo nel modulo: da sincronizzare con ogni richiesta |
| D2 | Saldo negativo in una quota separata con valore negativo | Le quote positive restano ≥ goduto, quindi non scatta il controllo di Odoo "You cannot reduce the duration below the duration of leaves already taken" | Ridurre le quote sotto il goduto: Odoo lo vieta se il tipo non consente il negativo |
| D3 | Vincolo SQL `duration_check` ridefinito con `OR balance_managed` | Odoo vieta allocazioni ≤ 0 di tipo `regular` | Allocazioni di tipo `accrual` (il vincolo non le limita): richiederebbero un piano di maturazione fittizio |
| D4 | Scritture sulle allocazioni con l'utente di sistema (`_allocation_model`) | `hr_holidays_attendance` vieta, anche in `sudo`, di cambiare la durata di un'allocazione approvata a chi non è responsabile ferie; i permessi sono già verificati da `_can_manage` | Dare ai responsabili diretti il gruppo responsabile ferie: troppi diritti |
| D5 | Procedura guidata collegata a `hr.employee.public` | I responsabili senza diritti sul personale non possono leggere `hr.employee` | Campo nascosto su `hr.employee`: il client legge comunque il nome |
| D6 | Campi della tab con `depends_context("uid")` | Senza, il valore calcolato per un utente restava in cache per un altro | — |
| D7 | Coefficiente applicato in `_get_durations`, non retroattivo | Una sola modifica copre saldi, allocazioni e banca ore; ricalcolare il passato cambierebbe saldi già comunicati | Coefficiente letto al momento della lettura dei saldi |
| D8 | Precisione: 6 decimali nei calcoli (`QTY_PREC`), 2 per mostrare e confrontare (`PREC`) | 1 ora su un saldo in giorni = 0,125; Odoo arrotonda i saldi a 2 | — |
| D9 | Movimenti non modificabili né cancellabili | Lo storico deve restare affidabile; si corregge con un nuovo movimento | — |

## 7. Verifica

Test in `tests/test_balance_adjustment.py` (`post_install`), 11 su 11 superati:

| Test | Copre |
|---|---|
| `test_set_add_and_history` | Imposta/aggiungi, giorni e ore, storico, variazione nulla, negativo e copertura |
| `test_expiring_quota_consumed_first` | Le quote con scadenza si riducono per prime |
| `test_reduce_with_taken_leaves` | Riduzione con assenze godute, negativo senza scendere sotto il goduto |
| `test_negative_initial_and_transfer` | Saldo iniziale negativo, trasferimenti "azzera il negativo" e "tutto il saldo" con coefficiente, banca ore negativa |
| `test_overtime_bank` | Rettifiche della banca ore |
| `test_employee_sees_only_own` | Visibilità del dipendente e dei colleghi |
| `test_manager_edits_collaborator` | Responsabile senza diritti sul personale, dalla scheda pubblica |
| `test_wizard_unit_conversion` | Conversione giorni/ore e precisione a 6 decimali |
| `test_factor_on_days` | Coefficiente 1,2 su giorni e nota *Scalatura* |
| `test_factor_on_overtime_recovery` | Coefficiente 0,87 su un recupero dalla banca ore |
| `test_paid_overtime_not_banked` | Straordinari pagati esclusi dalla banca ore |

Esecuzione (Odoo 18, DB con `hr_holidays_attendance` già installato):

```bash
odoo-bin -c <conf> -d <db_test> -i hr_leave_balance_adjustment --stop-after-init
odoo-bin -c <conf> -d <db_test> -u hr_leave_balance_adjustment \
    --test-tags /hr_leave_balance_adjustment --stop-after-init --http-port=<porta libera>
```

Su un DB nuovo installare prima i moduli e poi lanciare i test con `-u`: con `-i` e
`--test-tags` insieme partono anche i test di `web`, che richiedono `website`.

La procedura guidata è provata con `Form` (comportamento del client simulato); l'aspetto
grafico va verificato a mano nel browser.

## 8. Limiti e debito tecnico

- Coefficiente non retroattivo (D7).
- La tab è definita due volte nelle viste (scheda completa e pubblica): Odoo non permette di
  condividere frammenti di vista fra modelli diversi.
- Le allocazioni gestite risultano scritte dall'utente di sistema (D4); l'autore reale è nel
  movimento.
- Nessuna traduzione `i18n/`: le stringhe sono in italiano nel codice.
- Versione del manifest ancora `18.0.1.0.0`: da incrementare al primo rilascio.
