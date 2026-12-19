# Copyright 2021 - TODAY, Escodoo
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
# Porting interno STEDA dalla 14.0 (OCA/manufacture, mai portato da OCA oltre la 14).
# Stesso nome del modulo: riusa le colonne date_repair/duration e gli XML ID.
# Dalla 17 (repair riscritto dal core):
#  - dipende da OCA repair_service: le "Operazioni" (repair.fee) diventano "Servizi";
#    la migrazione 17.0.1.0.0 copia le righe storiche di repair_fee in repair_service;
#  - nome della riparazione modificabile (convenzione RMA/anno/numero/HTticket);
#  - note del preventivo 14-16 (quotation_notes, rimosse dal core) in sola lettura.
{
    "name": "Base Repair",
    "summary": "Data e durata della riparazione, calendario, servizi, note storiche",
    "version": "17.0.1.0.0",
    "license": "AGPL-3",
    "author": "Escodoo, Agile Business Group, Odoo Community Association (OCA), STEDA (porting)",
    "website": "https://github.com/OCA/manufacture",
    "category": "Manufacturing",
    "depends": ["repair", "repair_service"],
    "data": ["views/repair_order.xml"],
    "installable": True,
}
