import logging

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    """
    Summary: Collega le riparazioni storiche al ticket scritto nel nome
             (RMA/2026/00001/HT00001). Il numero viene normalizzato a 5 cifre: HT000421
             -> HT00421; con due ticket nel nome vale il primo. Si collega solo se
             l'azienda del cliente coincide; con più ticket con lo stesso numero si
             preferisce quello dello stesso cliente, poi quello della stessa azienda.
             Gli altri casi restano senza ticket, con il motivo in ticket_check (filtro
             "Ticket da controllare"). I nomi delle riparazioni non vengono modificati
    Parameters: env - ambiente Odoo dell'installazione
    """
    # Riparazioni con un numero HT nel nome e ticket corrispondente, una riga per
    # riparazione
    env.flush_all()
    cr = env.cr
    cr.execute(r"""
        CREATE TEMP TABLE helpdesk_repair_ticket_tmp ON COMMIT DROP AS
        SELECT DISTINCT ON (x.id) x.id, x.number, t.id AS ticket_id,
               (pr.commercial_partner_id = pt.commercial_partner_id) IS TRUE
                   AS same_company
          FROM (SELECT id, partner_id, company_id,
                       'HT' || CASE WHEN length(n) < 5 THEN lpad(n, 5, '0') ELSE n END
                           AS number
                  FROM (SELECT id, partner_id, company_id,
                               ltrim(substring(name FROM 'HT([0-9]+)'), '0') AS n
                          FROM repair_order
                         WHERE ticket_id IS NULL AND name ~ 'HT[0-9]+') y) x
          LEFT JOIN helpdesk_ticket t ON t.number = x.number
          LEFT JOIN res_partner pr ON pr.id = x.partner_id
          LEFT JOIN res_partner pt ON pt.id = t.partner_id
         -- numero di ticket ripetuto (sequenze per azienda): una riga per riparazione,
         -- prima il ticket dello stesso cliente, poi quello della stessa azienda della
         -- riparazione
         ORDER BY x.id,
                  (pr.commercial_partner_id = pt.commercial_partner_id) IS TRUE DESC,
                  (t.company_id = x.company_id) IS TRUE DESC, t.id
    """)

    # Collegamento dove il cliente coincide
    cr.execute("""
        UPDATE repair_order r SET ticket_id = x.ticket_id
          FROM helpdesk_repair_ticket_tmp x
         WHERE x.id = r.id AND x.ticket_id IS NOT NULL AND x.same_company
    """)
    linked = cr.rowcount

    # Gli altri casi: motivo in ticket_check
    cr.execute("""
        UPDATE repair_order r
           SET ticket_check = x.number || CASE WHEN x.ticket_id IS NULL
                                               THEN ': ticket non trovato'
                                               ELSE ': cliente diverso dal ticket' END
          FROM helpdesk_repair_ticket_tmp x
         WHERE x.id = r.id AND NOT (x.ticket_id IS NOT NULL AND x.same_company)
    """)
    _logger.info(
        "%s riparazioni collegate al ticket, %s da controllare", linked, cr.rowcount
    )
    env.invalidate_all()
