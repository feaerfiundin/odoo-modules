from odoo.tests import tagged
from odoo.tools import mute_logger

from ..models.openmes_client import OpenmesApiError
from .common import FakeResponse, OpenmesCase

CLIENT_LOGGER = "odoo.addons.openmes_connector.models.openmes_client"


@tagged("post_install", "-at_install")
class TestOpenmesClient(OpenmesCase):
    """Answers of OpenMES that do not follow the documented shape: each one is an
    OpenmesApiError for the user, never a Python error in the cron or the button."""

    def setUp(self):
        """
        Summary: Client of the configured test company
        """
        super().setUp()
        self.client = self.env["openmes.client"]

    @mute_logger(CLIENT_LOGGER)
    def test_422_with_errors_as_list(self):
        """
        Summary: A 422 whose "errors" is a list (not a dict of fields) still gives the
                 messages to the user
        """
        with self.mock_openmes(
            FakeResponse(422, {"message": "invalid", "errors": ["bad row", "bad qty"]})
        ):
            with self.assertRaises(OpenmesApiError) as caught:
                self.client._request("POST", "/orders/import", payload={})
        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn("bad row", str(caught.exception))
        self.assertIn("bad qty", str(caught.exception))

    @mute_logger(CLIENT_LOGGER)
    def test_422_with_field_errors_as_text(self):
        """
        Summary: A field whose errors are one string is not split into characters
        """
        with self.mock_openmes(
            FakeResponse(422, {"errors": {"qty": "must be positive"}})
        ):
            with self.assertRaises(OpenmesApiError) as caught:
                self.client._request("POST", "/orders/import", payload={})
        self.assertIn("qty: must be positive", str(caught.exception))

    def test_import_report_with_non_numeric_counts(self):
        """
        Summary: Counters that are not numbers are read as 0, the rows are kept
        """
        with self.mock_openmes(
            FakeResponse(
                200,
                {
                    "data": {
                        "imported": "many",
                        "updated": None,
                        "skipped": [1],
                        "errors": [{"row": 0, "message": "x"}],
                    }
                },
            )
        ):
            report = self.client._post_import("/orders/import", {})
        self.assertEqual(
            (report["imported"], report["updated"], report["skipped"]), (0, 0, 0)
        )
        self.assertEqual(len(report["errors"]), 1)

    @mute_logger(CLIENT_LOGGER)
    def test_export_with_repeated_cursor(self):
        """
        Summary: An export that answers the same cursor again stops with an error
                 instead of reading the same page for ever
        """
        page = {"data": [{"id": 1}], "meta": {"next_cursor": "c1"}}
        with self.mock_openmes(FakeResponse(200, page), FakeResponse(200, page)):
            with self.assertRaises(OpenmesApiError):
                list(self.client._iter_export("/lines/export"))
