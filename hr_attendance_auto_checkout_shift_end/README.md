# Presenze: timbrature dimenticate

Modulo per Odoo 18.0 (dipende da `hr_attendance`).

Corregge in automatico le timbrature dimenticate o doppie e segnala al responsabile le
presenze con ore incerte. Gli esempi usano l'orario 08:00–12:00 / pausa / 13:00–17:00,
tolleranza 1 ora.

Regola generale: **le ore non vengono mai inventate.** Quando non si sa quanto ha
lavorato il dipendente, la presenza vale 0 ore ed è segnalata come anomalia da
verificare.

## Uscita dimenticata a fine giornata

Odoo chiude le presenze aperte oltre le ore previste più la tolleranza (_Uscita
automatica_). Con il modulo **quando** chiudere resta uguale, ma l'uscita registrata
cambia:

| Situazione                                                                               | Odoo standard                                | Con il modulo                      |
| ---------------------------------------------------------------------------------------- | -------------------------------------------- | ---------------------------------- |
| Entrata 10:00, uscita dimenticata                                                        | uscita calcolata con la tolleranza           | uscita alle **17:00** (fine turno) |
| Entrata dopo la fine del turno (es. 17:00, sequenza invertita da un'entrata dimenticata) | uscita alle 22:00, ore e straordinario falsi | uscita = entrata, **0 ore**        |
| Entrata in un giorno senza turno (riposo, festività)                                     | uscita calcolata con la tolleranza           | uscita = entrata, **0 ore**        |
| Fine turno ancora futura (entrata molto anticipata) o presenza successiva già presente   | uscita calcolata con la tolleranza           | uguale, segnalata                  |

## Uscita dimenticata in pausa

Il dipendente entra alle 08:00 e dimentica l'uscita alle 12:00. Al rientro, alle 13:10,
il chiosco gli propone l'uscita: la registra e subito dopo registra l'entrata.

|            | Odoo standard | Con il modulo   |
| ---------- | ------------- | --------------- |
| Mattina    | 08:00–13:10   | 08:00–**12:00** |
| Pomeriggio | 13:10–…       | 13:10–…         |

La correzione scatta all'entrata (chiosco, barra di sistema o badge) solo se:

- l'uscita precedente è stata registrata da non più di _N_ minuti (default 5);
- la presenza chiusa era iniziata prima dell'inizio di una pausa prevista dal
  calendario;
- l'uscita cade tra l'inizio della pausa e l'inizio del turno successivo più _M_ minuti
  (default 60).

La pausa è il buco tra due fasce di lavoro del calendario (la riga "pranzo" non conta
come lavoro). Il ritardo al rientro (13:00–13:10) non viene più accreditato: risulta
come ore mancanti.

## Doppia timbratura al chiosco

Un'uscita timbrata al chiosco entro _N_ secondi dall'entrata (default 60) viene
ignorata: la presenza resta aperta e il chiosco mostra di nuovo il benvenuto. Evita che
un doppio passaggio del badge inverta tutte le timbrature della giornata. Vale solo per
il chiosco, non per la barra di sistema.

## Uscita in un giorno successivo

Se la presenza aperta è di un giorno precedente, la timbratura è l'entrata del nuovo
giorno: la presenza aperta viene chiusa a fine turno (0 ore se era iniziata dopo la fine
del turno o in un giorno senza turno) e si apre una nuova presenza all'ora della
timbratura. Serve soprattutto quando l'uscita automatica è disattivata.

Una timbratura dopo mezzanotte che è più vicina alla fine del turno che all'inizio del
turno successivo (es. straordinario fino alle 00:30 dopo il turno 14–22) resta invece
un'uscita normale.

I turni notturni che proseguono oltre la mezzanotte (una fascia che finisce alle 24:00)
non vengono toccati: la timbratura del mattino resta la loro uscita.

## Uscita dopo la chiusura automatica

Se il cron ha chiuso la presenza mentre il dipendente lavorava ancora (straordinario
oltre la tolleranza, o lavoro in un giorno senza turno chiuso a 0 ore) e il dipendente
timbra in una fascia più vicina alla fine del turno che all'inizio del successivo, la
timbratura è la sua uscita reale: la presenza viene chiusa a quell'ora invece di aprirne
una nuova. Esempio: turno 14–22, tolleranza 1 ora, il cron alle 23:30 chiude alle 22:00;
la timbratura delle 00:29 diventa l'uscita. La mattina dopo, invece, la timbratura è
un'entrata.

## Anomalie

Ogni correzione lascia un messaggio nel registro della presenza e valorizza il campo
**Anomalia**:

| Anomalia                                        | Da verificare | Attività al responsabile |
| ----------------------------------------------- | ------------- | ------------------------ |
| Uscita in pausa corretta                        | no            | no                       |
| Doppia timbratura ignorata                      | no            | no                       |
| Uscita dimenticata: chiusa a fine turno         | sì            | sì                       |
| Uscita dimenticata: chiusa con la tolleranza    | sì            | sì                       |
| Entrata dopo fine turno: 0 ore                  | sì            | sì                       |
| Uscita dimenticata in giorno senza turno: 0 ore | sì            | sì                       |
| Uscita il giorno dopo: chiusa a fine turno      | sì            | sì                       |
| Uscita timbrata dopo la chiusura automatica     | sì            | sì (se non già aperta)   |

- **Attività:** assegnata al _responsabile presenze_ del dipendente (o, se manca,
  all'utente del suo responsabile). Segnarla come fatta chiude anche l'anomalia.
- **Filtri:** "Anomalie da verificare" e "Con anomalia" nelle presenze, "Anomalie da
  verificare" nella gestione degli straordinari; raggruppamento per anomalia.
- **Pulsante** "Segna anomalia come verificata" nella scheda e nella lista.
- **Straordinari:** con la validazione degli straordinari "dal responsabile", una
  presenza con anomalia da verificare torna "Da approvare" se era già approvata. Con
  "nessuna validazione" Odoo approva sempre gli straordinari: per bloccarli serve la
  validazione dal responsabile.

## Scaglioni di straordinari e ritardi

Straordinari e ritardi contano solo a scaglioni interi dell'orologio, nel fuso del
dipendente: con 10 minuti la griglia è 08:00, 08:10, 08:20…; con 15 è 08:00, 08:15,
08:30… Le entrate sono arrotondate **per eccesso**, le uscite **per difetto**; i secondi
non contano.

Due valori separati: **scaglione straordinari** (entrate prima del turno, uscite dopo il
turno, giorni senza turno) e **scaglione ritardi** (entrate in ritardo, anche al rientro
dalla pausa, e uscite anticipate). Con straordinari ogni 15 e ritardi ogni 10:

| Timbratura          | Conta come  | Saldo   |
| ------------------- | ----------- | ------- |
| entrata 08:03       | 08:10       | −10 min |
| entrata 08:00:40    | 08:00       | 0       |
| rientro pausa 13:08 | 13:10       | −10 min |
| uscita 16:55        | 16:50       | −10 min |
| entrata 07:52       | 08:00       | 0       |
| entrata 07:40       | 07:45       | +15 min |
| uscita 17:29        | 17:15       | +15 min |
| sabato 09:03–11:20  | 09:15–11:15 | +2h     |

- Le tolleranze di Odoo (a favore dell'azienda / del dipendente) si applicano **prima**:
  con tolleranza dipendente 5, l'entrata alle 08:04 conta 08:00, quella alle 08:06 conta
  08:10.
- Lo scaglione deve dividere 60 (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60); 0 lo
  disattiva.
- Cambia solo il **saldo straordinari**: le ore lavorate della presenza e la durata
  "reale" dello straordinario restano quelle timbrate.
- Cambiare uno scaglione ricalcola gli straordinari di tutte le presenze dell'azienda,
  come fa Odoo con le tolleranze. Le ore validate modificate a mano non vengono toccate.
- Gli orari flessibili sono esclusi.
- Nei giorni senza turno il giorno va da mezzanotte a mezzanotte **locali**, anche nei
  giorni del cambio d'ora (23 o 25 ore).

## Configurazione

_Presenze › Configurazione › Impostazioni_, per azienda:

- **Uscita automatica › Uscita a fine turno** (attiva): uscita a fine turno e 0 ore
  senza turno. Disattivandola resta il calcolo standard, ma le chiusure vengono comunque
  segnalate.
- **Uscita dimenticata in pausa** (attiva), con i due limiti in minuti.
- **Doppia timbratura al chiosco**: secondi, 0 per disattivare.
- **Uscita in un giorno successivo** (attiva).
- **Attività per le anomalie** (attiva).
- **Straordinari › Scaglioni di arrotondamento**: straordinari ogni _N_ minuti, ritardi
  ogni _M_ minuti (0 = disattivato, default).

Gli orari flessibili restano esclusi, come nello standard.

Consigliato anche, senza codice: validazione degli straordinari "dal responsabile",
soglie di tolleranza in minuti per entrate anticipate e uscite tardive, riga "pranzo" in
tutti i calendari.

## Test

```
odoo -d <db> -i hr_attendance_auto_checkout_shift_end --test-tags /hr_attendance_auto_checkout_shift_end --stop-after-init
```

Con il modulo installato i test standard di `hr_attendance` sull'uscita automatica
falliscono: verificano l'orario calcolato con la tolleranza, che il modulo sostituisce.

I test sono 50. Per lo straordinario conta anche il cambio d'ora: il test sul 29/03/2026
(Roma) verifica che la presenza del sabato sera non finisca nella domenica.

## Struttura

- `models/hr_attendance.py`: uscita automatica, doppia timbratura, uscita in un giorno
  successivo, uscita dopo la chiusura automatica, pausa dimenticata, anomalie e
  attività.
- `models/hr_attendance_rounding.py`: scaglioni di straordinari e ritardi.
- `models/hr_employee.py`: punto d'ingresso delle timbrature (chiosco e pulsante).
- `models/mail_activity.py`: completare l'attività chiude l'anomalia da controllare.
- `models/res_company.py`, `models/res_config_settings.py`: impostazioni per azienda.

## Limiti noti

- Giorno del cambio d'ora di ottobre: se un dipendente timbra sia prima delle 03:00 sia
  dopo, Odoo calcola due inizi del giorno diversi per la stessa data e prova a creare
  due record di straordinario per quel giorno, che il vincolo del database rifiuta. È un
  comportamento di Odoo 18 standard, non di questo modulo.
