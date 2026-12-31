# odoo-modules

Moduli Odoo 18.0 di feaerfiundin, raccolti in un unico repository (stile OCA:
un modulo per cartella, branch `18.0`). Tutti i nuovi moduli Odoo vanno aggiunti qui.

## Moduli

| Modulo | Descrizione | Licenza |
|---|---|---|
| [attendance_kiosks](attendance_kiosks/) | Più chioschi presenze, uno per ingresso, ognuno con URL, dipendenti ammessi, regole, questionari, uscita automatica, avvisi e registrazione dei visitatori con badge riutilizzabili; pagina per tablet con 21 nomi per pagina e ricerca (fork per la 18 di attendance_kiosks di [dan-cliff/system](https://github.com/dan-cliff/system)) | LGPL-3 |
| [auth_session_guard](auth_session_guard/) | Chiusura delle sessioni inattive anche nella pagina aperta (avviso e logout nel browser), limite di sessioni per utente e IP, impostazioni e elenco sessioni | AGPL-3 |
| [base_repair](base_repair/) | Riparazioni: data, durata, calendario, servizi fatturabili a fine lavoro, ubicazione del prodotto (porting da [OCA/manufacture](https://github.com/OCA/manufacture/tree/14.0/base_repair) 14.0; richiede `repair_service` di OCA/repair) | AGPL-3 |
| [hr_attendance_auto_checkout_shift_end](hr_attendance_auto_checkout_shift_end/) | Timbrature dimenticate, uscita automatica a fine turno, anomalie, scaglioni straordinari/ritardi | LGPL-3 |
| [hr_leave_balance_adjustment](hr_leave_balance_adjustment/) | Scheda Ferie e permessi sul dipendente: saldi di ferie, ROL, ex festività e banca ore, saldo iniziale e rettifiche con storico, coefficiente di scalatura per tipo (es. ferie 1,2), straordinari pagati o in banca ore per dipendente; il dipendente vede, responsabili e ufficio personale modificano | AGPL-3 |
| [openmes_connector](openmes_connector/) | Connettore OpenMES: ordini di lavoro, richieste di modifica, webhook, magazzino e anagrafiche (fork di [Mes-Open/OpenMES-Odoo-integration](https://github.com/Mes-Open/OpenMES-Odoo-integration)) | LGPL-3 |
| [openmes_costing](openmes_costing/) | Costo mediano dei prodotti dai consuntivi OpenMES, approvazioni e analisi anomalie | LGPL-3 |
| [repair_van_stock](repair_van_stock/) | Riparazioni: ricambi prelevati prima dal furgone del tecnico, il resto dal magazzino, senza usare gli altri furgoni | AGPL-3 |
| [report_studio](report_studio/) | Designer visuale a blocchi per report QWeb/PDF, con versioni | AGPL-3 |
| [report_studio_override](report_studio_override/) | Stampa e invia i report di Report Studio al posto di quelli standard | AGPL-3 |
| [stock_terminal_lite](stock_terminal_lite/) | Pagine leggere `/magazzino` per terminali (anche browser vecchi): inventario, prelievi, ricevimenti, trasferimenti con verifica continua della giacenza; etichette QR | AGPL-3 |
| [web_responsive_app_badge](web_responsive_app_badge/) | Contatore dei messaggi da leggere sull'icona di Comunicazioni e schermata delle icone dopo il login (richiede `web_responsive` di OCA/web) | AGPL-3 |
| [startup_setup](startup_setup/) | Installazione e configurazione guidata dei moduli da `modules.txt` | AGPL-3 |
| [steda_helpdesk_repair](steda_helpdesk_repair/) | Riparazioni dai ticket helpdesk e viceversa, collegate fra loro (richiede `helpdesk_mgmt` e `helpdesk_product` di OCA/helpdesk) | AGPL-3 |

## Strumenti di progetto

Script, test e documentazione che non sono moduli Odoo stanno in `tools/<progetto>/`:

- [tools/hr_attendance_auto_checkout_shift_end](tools/hr_attendance_auto_checkout_shift_end/) — generatore di dati di prova
- [tools/odoo_startup](tools/odoo_startup/) — `odoo_startup_tools`: pubblicazione sicura delle release Odoo
- [tools/openmes_connector](tools/openmes_connector/) — documentazione del connettore
- [tools/openmes_costing](tools/openmes_costing/) — `run-tests.sh`
- [tools/report_studio](tools/report_studio/) — test UI con Playwright

## Uso

In `repos.txt` di docker_odoo_openmes (o di odoo_startup):

    https://github.com/feaerfiundin/odoo-modules.git 18.0

Storia: i moduli provengono dai repository ora archiviati
`hr_attendance_auto_checkout_shift_end`, `odoo_startup`, `OpenMES-Odoo-integration`,
`odoo_openmes_costing` e `odoo_report_studio`; la storia dei commit è conservata
(`git log --follow <file>`).
