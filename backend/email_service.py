# Reusable email sending and templates for account, order, and contact notifications.
# requests: sends HTTP calls to Brevo's email service
import requests
# my settings (Brevo key, sender address, frontend address, contact recipient)
import config
# for logging failures to the console
import logging

# shared logger named 'shamba'
log = logging.getLogger("shamba")


# --- Internal helper: sends one email through Brevo ---
# Returns True if sent, False otherwise. Never raises, so email failure
# never breaks the request that triggered it (payments, signups, etc).
# Send one email through Brevo and return whether the provider accepted the request. Errors are logged and reported as False so notification failures do not interrupt the main action.
def _send_email(to_email, subject, html_content):
    url = "https://api.brevo.com/v3/smtp/email"
    headers = {
        "accept": "application/json",
        "api-key": config.BREVO_API_KEY,
        "content-type": "application/json"
    }
    payload = {
        "sender": {"name": "Shamba Fresh", "email": config.BREVO_SENDER_EMAIL},
        "to": [{"email": to_email}],
        "subject": subject,
        "htmlContent": html_content,
    }
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=15)
        response.raise_for_status()
        return True
    except Exception as exc:
        log.error(f"Brevo email error sending '{subject}' to {to_email}: {exc}")
        return False


# --- Shared HTML wrapper: every email uses the same look ---
# Wrap email content in the common Shamba Fresh email layout, including branding, spacing, and footer.
def _wrap_html(title, body_html):
    logo_url = f"{config.FRONTEND_URL}/assets/images/shambafreshlogo.jpg"
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>{title}</title>
    </head>
    <body style="margin: 0; padding: 0; background-color: #f4f6f1; font-family: 'Figtree', 'Segoe UI', Arial, sans-serif; -webkit-font-smoothing: antialiased;">
        <table width="100%" border="0" cellspacing="0" cellpadding="0" style="background-color: #f4f6f1; padding: 40px 20px;">
            <tr>
                <td align="center">
                    <table width="100%" border="0" cellspacing="0" cellpadding="0" style="background-color: #ffffff; border-radius: 12px; overflow: hidden; box-shadow: 0 4px 15px rgba(0,0,0,0.05); max-width: 600px; width: 100%;">
                        <tr>
                            <td align="center" style="background-color: #2c5a37; padding: 30px 20px;">
                                <img src="{logo_url}" alt="Shamba Fresh Logo" width="80" style="display: block; border-radius: 12px; margin-bottom: 10px;">
                                <h1 style="color: #ffffff; font-size: 24px; margin: 0; font-weight: 800; letter-spacing: -0.5px;">Shamba Fresh</h1>
                            </td>
                        </tr>
                        <tr>
                            <td style="padding: 40px 30px;">
                                {body_html}
                            </td>
                        </tr>
                        <tr>
                            <td align="center" style="background-color: #f9fbf6; padding: 20px; border-top: 1px solid #eaeaea;">
                                <p style="color: #999999; font-size: 12px; margin: 0; line-height: 1.5;">
                                    &copy; 2026 Shamba Fresh. All rights reserved.<br>
                                    Tharaka-Nithi, Kenya
                                </p>
                            </td>
                        </tr>
                    </table>
                </td>
            </tr>
        </table>
    </body>
    </html>
    """


# Small reusable button block for the body of emails
# Create a reusable link styled as a button for email content.
def _button(label, href):
    return f"""
    <table border="0" cellspacing="0" cellpadding="0" style="margin-bottom: 24px;">
        <tr>
            <td align="center" style="border-radius: 999px;" bgcolor="#2c5a37">
                <a href="{href}" target="_blank" style="font-size: 16px; font-family: 'Figtree', Arial, sans-serif; color: #ffffff; text-decoration: none; padding: 14px 30px; border-radius: 999px; border: 2px solid #2c5a37; display: inline-block; font-weight: bold;">
                    {label}
                </a>
            </td>
        </tr>
    </table>
    """


# Small key-value summary table reused by order emails
def _summary_table(rows):
    cells = "".join(
        f'<tr><td style="padding: 8px 0; color: #777; font-size: 14px;">{k}</td>'
        f'<td style="padding: 8px 0; color: #33261d; font-size: 14px; font-weight: 600; text-align: right;">{v}</td></tr>'
        for k, v in rows
    )
    return f"""
    <table width="100%" border="0" cellspacing="0" cellpadding="0" style="background: #f9fbf6; border-radius: 8px; padding: 16px; margin-bottom: 24px;">
        {cells}
    </table>
    """


# ============================================================
# PASSWORD RESET
# ============================================================
def send_reset_email(to_email, reset_link):
    """Sends the password reset email."""
    body = f"""
        <h2 style="color: #33261d; font-size: 20px; margin-top: 0; margin-bottom: 16px; font-weight: 700;">Password Reset Request</h2>
        <p style="color: #555555; font-size: 16px; line-height: 1.6; margin-bottom: 24px;">Hello,</p>
        <p style="color: #555555; font-size: 16px; line-height: 1.6; margin-bottom: 30px;">
            We received a request to reset the password for your Shamba Fresh account. Click the button below to choose a new password.
        </p>
        {_button("Reset My Password", reset_link)}
        <p style="color: #777777; font-size: 14px; line-height: 1.6; margin-bottom: 10px;">
            If the button doesn't work, copy and paste this link into your browser:
        </p>
        <p style="color: #2c5a37; font-size: 14px; line-height: 1.6; word-break: break-all; margin-bottom: 30px;">
            <a href="{reset_link}" style="color: #2c5a37;">{reset_link}</a>
        </p>
        <hr style="border: none; border-top: 1px solid #eaeaea; margin-bottom: 24px;">
        <p style="color: #999999; font-size: 14px; line-height: 1.6; margin-bottom: 0;">
            <strong>Didn't request this?</strong> If you did not make this request, you can safely ignore this email. Your password will not be changed until you access the link above and create a new one. This link expires in 1 hour.
        </p>
    """
    return _send_email(to_email, "Reset Your Shamba Fresh Password", _wrap_html("Reset Your Password", body))


# ============================================================
# ORDER CONFIRMED (to customer, after successful payment)
# ============================================================
def send_order_confirmed_email(to_email, order):
    """Sends the customer a receipt once M-Pesa confirms their payment."""
    rows = [
        ("Order", f"#{order.id}"),
        ("Product", order.product_name),
        ("Quantity", f"{order.qty} {order.unit or ''}".strip()),
        ("Total paid", f"KES {float(order.amount):,.2f}".rstrip("0").rstrip(".")),
        ("Delivery to", order.location),
    ]
    body = f"""
        <h2 style="color: #33261d; font-size: 22px; margin-top: 0; margin-bottom: 16px; font-weight: 700;">Order Confirmed 🎉</h2>
        <p style="color: #555555; font-size: 16px; line-height: 1.6; margin-bottom: 20px;">Hi {order.buyer_username},</p>
        <p style="color: #555555; font-size: 16px; line-height: 1.6; margin-bottom: 24px;">
            Your payment has been received. We've notified the farmer, who will prepare your order for delivery.
        </p>
        {_summary_table(rows)}
        <p style="color: #555555; font-size: 16px; line-height: 1.6; margin-bottom: 24px;">
            You can track the status anytime from your dashboard.
        </p>
        {_button("View My Orders", f"{config.FRONTEND_URL}/customer-dashboard.html")}
        <p style="color: #999999; font-size: 13px; line-height: 1.6; margin-bottom: 0;">
            Questions? Just reply to this email and we'll help.
        </p>
    """
    return _send_email(
        to_email,
        f"Order #{order.id} confirmed — Shamba Fresh",
        _wrap_html("Order Confirmed", body),
    )


# ============================================================
# NEW PAID ORDER (to farmer, after payment)
# ============================================================
def send_farmer_new_order_email(to_email, farmer_name, order):
    """Tells the farmer they have a new paid order to deliver."""
    rows = [
        ("Order", f"#{order.id}"),
        ("Buyer", order.buyer_username),
        ("Product", order.product_name),
        ("Quantity", f"{order.qty} {order.unit or ''}".strip()),
        ("Total", f"KES {float(order.amount):,.2f}".rstrip("0").rstrip(".")),
        ("Phone", order.phone or "—"),
        ("Deliver to", order.location),
    ]
    body = f"""
        <h2 style="color: #33261d; font-size: 22px; margin-top: 0; margin-bottom: 16px; font-weight: 700;">New Paid Order 🛒</h2>
        <p style="color: #555555; font-size: 16px; line-height: 1.6; margin-bottom: 20px;">Hi {farmer_name},</p>
        <p style="color: #555555; font-size: 16px; line-height: 1.6; margin-bottom: 24px;">
            A customer just paid for one of your products. Please prepare it for delivery.
        </p>
        {_summary_table(rows)}
        {_button("Open Dashboard", f"{config.FRONTEND_URL}/dashboard.html")}
        <p style="color: #999999; font-size: 13px; line-height: 1.6; margin-bottom: 0;">
            Once delivered, remember to mark the order as delivered in your dashboard.
        </p>
    """
    return _send_email(
        to_email,
        f"New paid order #{order.id} — Shamba Fresh",
        _wrap_html("New Paid Order", body),
    )


# ============================================================
# CONTACT FORM (to admin)
# ============================================================
def send_contact_notification_email(name, from_email, message):
    """Notifies the site owner about a new contact-form message."""
    safe_message = (message or "").replace("\n", "<br>")
    body = f"""
        <h2 style="color: #33261d; font-size: 20px; margin-top: 0; margin-bottom: 16px; font-weight: 700;">New Contact Message</h2>
        <p style="color: #555555; font-size: 15px; line-height: 1.6; margin-bottom: 16px;">
            From <strong>{name}</strong> &lt;{from_email}&gt;
        </p>
        <div style="background: #f9fbf6; padding: 16px; border-left: 4px solid #e9b63a; border-radius: 6px; color: #33261d; font-size: 15px; line-height: 1.6;">
            {safe_message}
        </div>
    """
    return _send_email(
        config.CONTACT_RECIPIENT_EMAIL,
        f"Contact form: message from {name}",
        _wrap_html("New Contact Message", body),
    )