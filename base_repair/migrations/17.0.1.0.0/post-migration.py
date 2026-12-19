"""16.0.1.0.0 -> 17.0.1.0.0: le "Operazioni" (repair_fee, tabella rimasta dopo la
riscrittura del core 17) diventano "Servizi" del modulo OCA repair_service.
Prezzo e imposte non hanno un campo in repair.service: il prezzo si definisce nel
preventivo. La tabella repair_fee resta nel DB come archivio."""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("SELECT to_regclass('repair_fee'), to_regclass('repair_service')")
    fee, service = cr.fetchone()
    if not (fee and service):
        _logger.warning("base_repair: repair_fee o repair_service assente, nessun travaso")
        return
    cr.execute("""
        INSERT INTO repair_service (repair_id, product_id, product_uom, product_uom_qty,
                                    display_name, create_uid, create_date, write_uid, write_date)
        SELECT f.repair_id, f.product_id, f.product_uom, f.product_uom_qty,
               coalesce(nullif(f.name, ''), pt.name->>'it_IT', pt.name->>'en_US'),
               f.create_uid, f.create_date, f.write_uid, f.write_date
          FROM repair_fee f
          JOIN product_product pp ON pp.id = f.product_id
          JOIN product_template pt ON pt.id = pp.product_tmpl_id
         WHERE f.repair_id IN (SELECT id FROM repair_order)
           AND NOT EXISTS (SELECT 1 FROM repair_service s WHERE s.repair_id = f.repair_id)
         ORDER BY f.repair_id, f.id
    """)
    _logger.info("base_repair: %s operazioni (repair_fee) copiate nei servizi", cr.rowcount)
