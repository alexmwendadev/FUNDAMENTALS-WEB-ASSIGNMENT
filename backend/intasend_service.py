# logging for errors
import logging
# IntaSend API service
from intasend import APIService
# my settings (keys, test/live switch)
import config

# shared logger
log = logging.getLogger("shamba")

# the one error type for anything that goes wrong with IntaSend, so main.py only has to catch this
class PaymentGatewayError(Exception):
    """IntaSend could not be reached, rejected the request, or isn't configured."""

# the IntaSend client is created on first use and then reused
_client = None

# returns the shared IntaSend client, creating it the first time
def _get_client():
    global _client
    if _client is None:
        # no keys in .env: say so clearly instead of failing later
        if not (config.INTASEND_PUBLISHABLE_KEY and config.INTASEND_SECRET_KEY):
            raise PaymentGatewayError("INTASEND_PUBLISHABLE_KEY / INTASEND_SECRET_KEY are not set")
        try:
            # log in to IntaSend with my keys
            _client = APIService(
                token=config.INTASEND_SECRET_KEY,
                publishable_key=config.INTASEND_PUBLISHABLE_KEY,
                test=config.INTASEND_TEST_MODE,
            )
        except Exception as exc:
            raise PaymentGatewayError(f"Could not start the IntaSend client: {exc}") from exc
    return _client

# triggers the M-Pesa prompt on the customer's phone
def send_stk_push(phone_number, amount, api_ref, narrative):
    """Sends an M-Pesa prompt to the customer's phone. Returns the invoice_id."""
    client = _get_client()
    try:
        # IntaSend requires the amount to be an integer (whole shillings)
        # and a phone number in the 2547... format
        response = client.collect.mpesa_stk_push(
            phone_number=phone_number,
            amount=int(float(amount)),
            narrative=narrative,
            api_ref=api_ref
        )
        # The invoice_id is used to track this specific payment attempt
        return response["invoice"]["invoice_id"]
    except Exception as exc:
        raise PaymentGatewayError(f"IntaSend STK Push failed: {exc}") from exc

# asks IntaSend directly what happened to a payment. This answer is the only thing I trust
def fetch_status(invoice_id):
    """Ask IntaSend directly what happened to the payment."""
    client = _get_client()
    try:
        return client.collect.status(invoice_id=invoice_id)
    except Exception as exc:
        raise PaymentGatewayError(f"Could not read the payment status: {exc}") from exc