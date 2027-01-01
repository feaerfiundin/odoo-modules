# Copyright 2021 - TODAY, Escodoo
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
# Porting interno dalla 14.0 (OCA/manufacture, mai portato da OCA oltre la 14).
# Stesso nome del modulo: riusa le colonne date_repair/duration e gli XML ID.
# Dalla 17 (repair riscritto dal core):
#  - dipende da OCA repair_service: le "Operazioni" (repair.fee) diventano "Servizi"
#    (copiate dalla migrazione 17.0.1.0.0 del modulo 17);
#  - nome della riparazione modificabile (convenzione RMA/anno/numero/HTticket);
#  - note del preventivo 14-16 (quotation_notes, rimosse dal core) in sola lettura.
# Solo 18: a riparazione completata i servizi risultano consegnati sulla riga d'ordine
# (fatturabili insieme ai ricambi); ubicazione della macchina proposta da dove si trova;
# note interne tolte dalla stampa.
{
    "name": "Base Repair",
    "summary": "Data e durata della riparazione, calendario, servizi, note storiche",
    "version": "18.0.1.2.0",
    "license": "AGPL-3",
    "author": (
        "Escodoo, Agile Business Group, Odoo Community Association (OCA), "
        "feaerfiundin"
    ),
    "website": "https://github.com/OCA/manufacture",
    "category": "Manufacturing",
    "depends": ["repair", "repair_service"],
    "data": ["views/repair_order.xml", "views/report_repair_order.xml"],
    "installable": True,
}
