"""Texts of the kiosk page script (static/src/kiosk/kiosk_*.js and kiosk.js).

The script runs outside the Odoo web client, so it cannot use the usual
JavaScript translations: the controller translates these texts in the kiosk's
language and puts them in the page (``data-i18n`` on the body), where ``T()``
in the script reads them. Declaring them here with ``_lt`` lets the
translation export find them. Keep the list in step with the ``T('...')``
calls of the script: ``test_kiosk_i18n_terms`` checks it.
"""

from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)

KIOSK_TERMS = (
    _lt("%s has been told that you are here."),
    _lt("%s waiting to sync"),
    _lt("Badge not recognised"),
    _lt("Based on your answers you cannot sign in."),
    _lt("Choose..."),
    _lt("Connecting..."),
    _lt("Goodbye, %s"),
    _lt("Keep typing to find your name."),
    _lt("Loading workers..."),
    _lt("No one matches that name."),
    _lt("No"),
    _lt("Not signed in"),
    _lt("Offline"),
    _lt("OK"),
    _lt("Online"),
    _lt("Page %s of %s"),
    _lt("Please answer every question marked *."),
    _lt("Please confirm that you have read the privacy notice."),
    _lt("Please enter a valid email address."),
    _lt("Please fill in every field marked *."),
    _lt("Please put visitor badge %s back next to the kiosk."),
    _lt("Please scan your badge or select your name again."),
    _lt("Please see your supervisor."),
    _lt("Please try again or see your supervisor."),
    _lt("Please try again shortly or see your supervisor."),
    _lt("Please try again"),
    _lt("Scan your badge to sign in or out"),
    _lt("Select your name"),
    _lt("Sign In Here"),
    _lt("Sign in is not available."),
    _lt("Sign In"),
    _lt("Sign out at %s first."),
    _lt("Sign Out"),
    _lt("Signed in at %s (offline)"),
    _lt("Signed in at %s since %s"),
    _lt("Signed in at %s"),
    _lt("Signed in here since %s"),
    _lt("Signed in"),
    _lt("Signed out at %s (offline)"),
    _lt("Signed out at %s"),
    _lt("Something went wrong. Please try again."),
    _lt("The camera is not available"),
    _lt("The kiosk has been updated."),
    _lt("The kiosk is offline"),
    _lt("This kiosk needs a connection the first time it starts."),
    _lt("Too many wrong PINs. Please wait a few minutes and try again."),
    _lt("Type part of your name."),
    _lt("Visitor badge: %s"),
    _lt("Visitors can register only when the kiosk is online."),
    _lt("Welcome, %s"),
    _lt("Wrong PIN. Please try again."),
    _lt("Wrong PIN."),
    _lt("Yes"),
    _lt("You cannot sign in here"),
    _lt("You cannot sign in"),
    _lt("You do not have a PIN yet"),
    _lt("You have been signed out of %s."),
    _lt("You must sign out at %s."),
)


def kiosk_translations(env):
    """
    Summary: Translate the texts of the kiosk script in the language of the environment
    Parameters: env - environment whose ``lang`` is the kiosk's language
    Return: Dictionary {English text: translated text}, only for the texts that change
    """
    translations = {}
    for term in KIOSK_TERMS:
        translated = env._(term)
        if translated != term._source:
            translations[term._source] = translated
    return translations
