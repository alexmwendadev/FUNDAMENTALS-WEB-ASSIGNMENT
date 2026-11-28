import logging
from intasend import APIService
import config

log = logging.getLogger("shamba")

class PaymentGatewayError(Exception):
    """IntaSend could not be reached, rejected the request, or isn't configured."""

_client = None

def _get_client():
    global _client
    if _client is None:
        if not (config.INTASEND_PUBLISHABLE_KEY and config.INTASEND_SECRET_KEY):
            raise PaymentGatewayError("INTASEND_PUBLISHABLE_KEY / INTASEND_SECRET_KEY are not set")
        
        # Debugging: Print the first 12 characters of the secret key to Render logs
        log.info(f"Initializing IntaSend. Secret key starts with: '{config.INTASEND_SECRET_KEY[:12]}...'")
        log.info(f"Test mode is set to: {config.INTASEND_TEST_MODE}")
        
        try:
            _client = APIService(
                token=config.INTASEND_SECRET_KEY,
                publishable_key=config.INTASEND_PUBLISHABLE_KEY,
                test=config.INTASEND_TEST_MODE,
            )
        except Exception as exc:
            raise PaymentGatewayError(f"Could not start the IntaSend client: {exc}") from exc
    return _client

def send_stk_push(phone_number, amount, api_ref, narrative, email):
    """Sends an M-Pesa prompt to the customer's phone. Returns the invoice_id."""
    client = _get_client()
    try:
        response = client.collect.mpesa_stk_push(
            phone_number=phone_number,
            amount=int(float(amount)),
            narrative=narrative,
            api_ref=api_ref,
            email=email
        )
        return response["invoice"]["invoice_id"]
    except Exception as exc:
        raise PaymentGatewayError(f"IntaSend STK Push failed: {exc}") from exc

def fetch_status(invoice_id):
    """Ask IntaSend directly what happened to the payment."""
    client = _get_client()
    try:
        return client.collect.status(invoice_id=invoice_id)
    except Exception as exc:
        raise PaymentGatewayError(f"Could not read the payment status: {exc}") from exc