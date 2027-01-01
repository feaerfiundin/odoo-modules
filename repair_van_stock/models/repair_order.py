from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class RepairOrder(models.Model):
    _inherit = "repair.order"

    van_location_id = fields.Many2one(
        "stock.location",
        string="Furgone",
        compute="_compute_van_location_id",
        store=True,
        readonly=False,
        index=True,
        check_company=True,
        domain="[('is_van', '=', True), ('id', 'child_of', location_id)]",
        help="I ricambi sono prelevati prima da questo furgone; "
        "quello che manca, dal magazzino.",
    )

    @api.depends("user_id", "location_id")
    def _compute_van_location_id(self):
        """
        Summary: Furgone proposto dal tecnico responsabile, finché la riparazione è in
                 bozza o confermata (o non ha ancora un furgone)
        """
        for repair in self:
            if repair.state in ("draft", "confirmed") or not repair.van_location_id:
                # Furgone del tecnico solo se sta dentro l'origine componenti:
                # altrimenti il vincolo bloccherebbe la riparazione.
                van = repair.user_id.repair_van_location_id
                if van and not (
                    repair.location_id and van._child_of(repair.location_id)
                ):
                    van = van.browse()
                repair.van_location_id = van

    @api.constrains("van_location_id", "location_id")
    def _check_van_location_id(self):
        """
        Summary: Il furgone deve essere un'ubicazione segnata come furgone e stare dentro
                 l'origine componenti; altrimenti ValidationError
        """
        for repair in self.filtered("van_location_id"):
            if not repair.van_location_id.is_van:
                raise ValidationError(
                    _(
                        "L'ubicazione %s non è segnata come furgone.",
                        repair.van_location_id.display_name,
                    )
                )
            if not repair.van_location_id._child_of(repair.location_id):
                raise ValidationError(
                    _(
                        "Il furgone %(van)s deve trovarsi dentro l'ubicazione "
                        "origine componenti %(loc)s.",
                        van=repair.van_location_id.display_name,
                        loc=repair.location_id.display_name,
                    )
                )

    def write(self, vals):
        """
        Summary: Scrittura della riparazione. Se cambia il furgone (direttamente, o col
                 tecnico o l'origine componenti) su una riparazione confermata, la riserva
                 dei componenti non ancora prelevati viene rifatta
        Parameters: vals - valori da scrivere
        Return: Il risultato del write del core
        """
        # Il furgone cambia anche via compute (tecnico o origine componenti).
        if not {"van_location_id", "user_id", "location_id"} & set(vals):
            return super().write(vals)
        old = {r.id: r.van_location_id for r in self}
        res = super().write(vals)

        # Cambia solo l'origine componenti: il compute riproporrebbe il
        # furgone del tecnico. Il furgone scelto resta se è ancora dentro.
        if "location_id" in vals and not {"user_id", "van_location_id"} & set(vals):
            for repair in self:
                van = old[repair.id]
                if (
                    van
                    and repair.van_location_id != van
                    and repair.location_id
                    and van._child_of(repair.location_id)
                ):
                    super(RepairOrder, repair).write({"van_location_id": van.id})

        # Furgone cambiato su una riparazione confermata: rifà la riserva.
        for repair in self.filtered(lambda r: r.state == "confirmed"):
            if old[repair.id] != repair.van_location_id:
                moves = repair.move_ids.filtered(
                    lambda m: m.state
                    in ("confirmed", "partially_available", "assigned")
                    and not m.picked
                )
                moves._do_unreserve()
                moves._action_assign()
        return res
