import os
import logging
from django.conf import settings

try:
    from twilio.rest import Client
    _TWILIO_AVAILABLE = True
except Exception:
    _TWILIO_AVAILABLE = False


def normalize_phone_number(phone_number: str) -> str:
    """Convert a local number into a Twilio-friendly E.164 number when possible."""
    raw_number = (phone_number or '').strip().replace(' ', '').replace('-', '')

    if raw_number.startswith('+'):
        return raw_number

    default_country_code = os.environ.get('DEFAULT_PHONE_COUNTRY_CODE') or getattr(settings, 'DEFAULT_PHONE_COUNTRY_CODE', '91')
    digits_only = ''.join(ch for ch in raw_number if ch.isdigit())

    if len(digits_only) == 10:
        return f'+{default_country_code}{digits_only}'

    if digits_only.startswith(default_country_code) and len(digits_only) > 10:
        return f'+{digits_only}'

    return f'+{digits_only}' if digits_only else raw_number


def send_otp_sms(phone_number: str, otp_code: str) -> bool:
    """Send OTP via Twilio if configured, otherwise fallback to logging/console.

    Returns True if message send was attempted via Twilio successfully, False otherwise.
    """
    message = f"Your VotingSystem OTP is {otp_code}. Do not share this code with anyone."
    normalized_phone = normalize_phone_number(phone_number)

    # Prefer environment variables; fall back to Django settings if present
    account_sid = os.environ.get('TWILIO_ACCOUNT_SID') or getattr(settings, 'TWILIO_ACCOUNT_SID', None)
    auth_token = os.environ.get('TWILIO_AUTH_TOKEN') or getattr(settings, 'TWILIO_AUTH_TOKEN', None)
    from_number = os.environ.get('TWILIO_FROM_NUMBER') or getattr(settings, 'TWILIO_FROM_NUMBER', None)

    if _TWILIO_AVAILABLE and account_sid and auth_token and from_number:
        try:
            client = Client(account_sid, auth_token)
            client.messages.create(body=message, from_=from_number, to=normalized_phone)
            logging.info(f"Sent OTP to {normalized_phone} via Twilio")
            return True
        except Exception:
            logging.exception("Failed to send SMS via Twilio")
            return False

    # Fallback for development: log and print OTP
    logging.warning(f"Twilio not configured or unavailable. OTP for {normalized_phone}: {otp_code}")
    print(f"[SMS FALLBACK] OTP for {normalized_phone}: {otp_code}", flush=True)
    return False
