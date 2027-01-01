from odoo import api, fields, models


class RepairOrder(models.Model):
    _inherit = "repair.order"

    date_repair = fields.Datetime(
        "Repair Date",
        default=fields.Datetime.now,
        copy=False,
        help="Date of the repair, this field and user_id defines the calendar",
    )
    duration = fields.Float("Repair Duration", help="Duration in hours and minutes.")
    # Nel core 17-18 il nome è sempre in sola lettura: qui si completa a mano
    # con il ticket (RMA/2026/00001/HT00001), come nella 14.
    name = fields.Char(readonly=False)
    # Note del preventivo della 14-16: il core 17-18 ha tolto il campo, la colonna
    # resta. Solo consultazione: nei nuovi documenti non si inseriscono.
    quotation_notes = fields.Html("Notes (history 14-16)", readonly=True, copy=False)

    # La macchina di solito è già registrata presso il cliente: si propone quella
    # ubicazione invece dello stock del magazzino (default del tipo operazione).
    @api.depends("picking_type_id", "product_id")
    def _compute_product_location_src_id(self):
        """
        Summary: Ubicazione di origine del prodotto da riparare: il default del tipo
                 operazione, sostituito dall'ubicazione cliente della macchina se è una
        Return: Il risultato del metodo del core
        """
        res = super()._compute_product_location_src_id()
        self._set_customer_product_location("product_location_src_id")
        return res

    @api.depends("picking_type_id", "product_id")
    def _compute_product_location_dest_id(self):
        """
        Summary: Ubicazione di destinazione del prodotto riparato: come l'origine, la
                 macchina torna dove si trova
        Return: Il risultato del metodo del core
        """
        res = super()._compute_product_location_dest_id()
        self._set_customer_product_location("product_location_dest_id")
        return res

    # lot_id non può stare nelle dipendenze: nel core è calcolato senza precompute e
    # renderebbe vuote le ubicazioni alla creazione. Il seriale indicato alla creazione
    # vale già nel calcolo; il cambio di seriale nel form passa da qui. Si rifà il
    # calcolo completo (default del tipo operazione, poi ubicazione cliente): un seriale
    # senza ubicazione cliente non deve ereditare quella del seriale precedente.
    @api.onchange("lot_id")
    def _onchange_lot_id_customer_location(self):
        """
        Summary: Ricalcola origine e destinazione del prodotto quando il seriale cambia
                 nel form
        """
        self._compute_product_location_src_id()
        self._compute_product_location_dest_id()

    def _set_customer_product_location(self, field_name):
        """
        Summary: Scrive l'ubicazione cliente della macchina nel campo indicato, solo
                 sulle riparazioni per cui ne esiste una sola; le altre restano
                 invariate
        Parameters: field_name - "product_location_src_id" o "product_location_dest_id"
        """
        for repair in self:
            location = repair._get_customer_product_location()
            if location:
                repair[field_name] = location

    def _get_customer_product_location(self):
        """
        Summary: Ubicazione cliente in cui si trova il prodotto da riparare (quel
                 seriale, se indicato), esclusa l'ubicazione clienti generica
        Return: stock.location, vuota se il prodotto manca o le ubicazioni sono zero
                o più di una
        """
        self.ensure_one()
        if not self.product_id:
            return self.env["stock.location"]

        # Giacenze del prodotto presso i clienti, nell'azienda della riparazione
        # (sudo: tutte le giacenze, qualunque siano i permessi dell'utente)
        domain = [
            ("product_id", "=", self.product_id.id),
            ("quantity", ">", 0),
            ("location_id.usage", "=", "customer"),
            ("company_id", "in", (self.company_id.id, False)),
        ]
        if self.lot_id:
            # con il seriale si cerca quella macchina, non tutte quelle dello stesso
            # prodotto
            domain.append(("lot_id", "=", self.lot_id.id))
        quants = self.env["stock.quant"].sudo().search(domain)

        # L'ubicazione clienti generica raccoglie tutto il venduto con le consegne
        # standard: non dice presso quale cliente si trova la macchina.
        generic = self.env.ref(
            "stock.stock_location_customers", raise_if_not_found=False
        )
        location = quants.location_id - generic if generic else quants.location_id
        return location if len(location) == 1 else self.env["stock.location"]
