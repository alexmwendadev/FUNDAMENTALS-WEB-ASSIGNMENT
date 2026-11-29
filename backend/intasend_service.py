# Payment-provider adapter that keeps IntaSend-specific operations separate from the API routes.
import logging
from intasend import APIService
import config

log = logging.getLogger("shamba")

# Application-specific exception used to report payment-provider problems consistently to the route layer.
class PaymentGatewayError(Exception):
    """IntaSend could not be reached, rejected the request, or isn't configured."""

_client = None

def _get_client():
    global _client
    if _client is None:
        # Aggressively clean the keys to remove any hidden spaces, newlines, or quotes
        raw_secret = config.INTASEND_SECRET_KEY or ""
        raw_pub = config.INTASEND_PUBLISHABLE_KEY or ""
        
        secret = str(raw_secret).strip().strip('"').strip("'")
        pub = str(raw_pub).strip().strip('"').strip("'")

        if not (pub and secret):
            raise PaymentGatewayError("INTASEND_PUBLISHABLE_KEY / INTASEND_SECRET_KEY are not set")
        
        # Print the length and the last 4 characters to check for hidden spaces
        log.info(f"IntaSend Debug -> Secret Length: {len(secret)}, Ends with: '...{secret[-4:]}'")
        log.info(f"IntaSend Debug -> Publishable Length: {len(pub)}, Ends with: '...{pub[-4:]}'")
        log.info(f"Test mode is set to: {config.INTASEND_TEST_MODE}")
        
        try:
            _client = APIService(
                token=secret,
                publishable_key=pub,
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