# Copyright 2026 feaerfiundin
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import lxml.html

from odoo import models

# Sections repeated on every page (see lib/compiler.py, section "position").
HEADER_CLASS = "o_rs_page_header"
FOOTER_CLASS = "o_rs_page_footer"
EXTRA_TOP = "data-report-rs-extra-top"
EXTRA_BOTTOM = "data-report-rs-extra-bottom"


def _klass(name):
    """
    Summary: XPath test for an element with a CSS class
    Parameters: name - class name
    Return: String, XPath condition
    """
    return f"contains(concat(' ', normalize-space(@class), ' '), ' {name} ')"


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    def _prepare_html(self, html, report_model=False):
        """
        Summary: Move the Report Studio sections repeated on every page into the header
                 / footer of their document, before Odoo splits the PDF parts.
                 wkhtmltopdf draws header and footer on every page
        Parameters: html         - HTML of the report
                    report_model - technical name of the model
        Return: The result of the core method
        """
        raw = html if isinstance(html, bytes) else (html or "").encode()
        if HEADER_CLASS.encode() not in raw and FOOTER_CLASS.encode() not in raw:
            return super()._prepare_html(html, report_model=report_model)
        root = lxml.html.fromstring(raw, parser=lxml.html.HTMLParser(encoding="utf-8"))
        extra_top = extra_bottom = 0.0
        for article in root.xpath("//div[{}]".format(_klass("article"))):
            top = bottom = 0.0
            # Documents without header/footer (basic layout): one empty pair per
            # document, so Odoo still matches header/footer and document by index.
            header = article.xpath("preceding::div[{}][1]".format(_klass("header")))
            footer = article.xpath("following::div[{}][1]".format(_klass("footer")))
            # Printing many documents: not the header / footer of another one.
            if header and header[0].xpath(
                "following::div[{}][1]".format(_klass("article"))
            ) != [article]:
                header = []
            if footer and footer[0].xpath(
                "preceding::div[{}][1]".format(_klass("article"))
            ) != [article]:
                footer = []
            for node in article.xpath(f".//div[{_klass(HEADER_CLASS)}]"):
                if not header:
                    header = [lxml.html.Element("div", {"class": "header"})]
                    article.addprevious(header[0])
                node.getparent().remove(node)
                header[0].append(node)
                top += float(node.get("data-rs-height") or 0)
            nodes = article.xpath(f".//div[{_klass(FOOTER_CLASS)}]")
            for node in reversed(nodes):
                if not footer:
                    footer = [lxml.html.Element("div", {"class": "footer"})]
                    article.addnext(footer[0])
                node.getparent().remove(node)
                footer[0].insert(0, node)
                bottom += float(node.get("data-rs-height") or 0)
            extra_top = max(extra_top, top)
            extra_bottom = max(extra_bottom, bottom)
        if extra_top:
            root.set(EXTRA_TOP, f"{extra_top:g}")
        if extra_bottom:
            root.set(EXTRA_BOTTOM, f"{extra_bottom:g}")
        return super()._prepare_html(
            lxml.html.tostring(root, encoding="utf-8"), report_model=report_model
        )

    def _build_wkhtmltopdf_args(self, *args, **kwargs):
        """
        Summary: Enlarge the top / bottom margins for the repeated sections
        Parameters: args   - passed to the core method
                    kwargs - passed to the core method
        Return: List of wkhtmltopdf arguments
        """
        command_args = super()._build_wkhtmltopdf_args(*args, **kwargs)
        specific = kwargs.get("specific_paperformat_args")
        if specific is None and len(args) > 2:
            specific = args[2]
        specific = specific or {}
        for flag, key in (
            ("--margin-top", EXTRA_TOP),
            ("--margin-bottom", EXTRA_BOTTOM),
        ):
            extra = float(specific.get(key) or 0)
            if extra and flag in command_args:
                index = command_args.index(flag) + 1
                command_args[index] = "%g" % (float(command_args[index]) + extra)
        return command_args
