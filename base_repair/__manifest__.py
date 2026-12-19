# Copyright 2021 - TODAY, Escodoo
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
# Porting interno STEDA dalla 14.0 (OCA/manufacture), mai portato da OCA oltre la 14.
# Mantiene lo stesso nome del modulo: riusa le colonne date_repair/duration di
# repair_order e gli XML ID della 14, quindi i dati non vengono spostati.
{
    "name": "Base Repair",
    "summary": "Data e durata della riparazione, vista calendario",
    "version": "16.0.1.0.0",
    "license": "AGPL-3",
    "author": "Escodoo, Agile Business Group, Odoo Community Association (OCA), STEDA (porting)",
    "website": "https://github.com/OCA/manufacture",
    "category": "Manufacturing",
    "depends": ["repair"],
    "data": ["views/repair_order.xml"],
    "installable": True,
}
