"""WhatsApp click-to-chat helpers for NEXORA CRM.

Honest scope: this builds https://wa.me/<number>?text=... links that open
WhatsApp (app or web) with the message pre-filled. It is NOT the WhatsApp
Business API — nothing is sent automatically; the user presses send inside
WhatsApp. No API key or paid service is involved.
"""
import re
from urllib.parse import quote

# India is the default market for NEXORA CRM, so bare 10-digit numbers are
# treated as Indian mobiles and get the 91 country code.
DEFAULT_COUNTRY_CODE = "91"


def normalize_phone(raw):
    """Normalize a phone number to wa.me digits, or return None if invalid.

    Rules:
    - Strip spaces, dashes, parentheses, dots and a leading '+'.
    - 10 digits            -> prefix country code 91 (India default).
    - 11 digits starting 0 -> drop the 0, prefix 91.
    - 12+ digits           -> already has a country code; use digits as-is
                              (a leading 00 international prefix is dropped).
    - The result must be 11-15 digits (ITU E.164 range); anything else,
      empty input, or input containing letters returns None.
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if re.search(r"[A-Za-z]", text):
        return None
    digits = re.sub(r"\D", "", text)
    if digits.startswith("00") and len(digits) > 12:
        digits = digits[2:]
    if len(digits) == 10:
        digits = DEFAULT_COUNTRY_CODE + digits
    elif len(digits) == 11 and digits.startswith("0"):
        digits = DEFAULT_COUNTRY_CODE + digits[1:]
    if 11 <= len(digits) <= 15:
        return digits
    return None


def build_wa_url(raw_phone, message):
    """Return the wa.me click-to-chat URL, or None if the number is invalid."""
    number = normalize_phone(raw_phone)
    if not number:
        return None
    url = f"https://wa.me/{number}"
    message = (message or "").strip()
    if message:
        url += f"?text={quote(message)}"
    return url


# Message templates. {name} = lead/contact name, {company} = the sender's
# company (tenant) name, {sender} = the logged-in user's display name.
WHATSAPP_TEMPLATES = [
    ("greeting", "General greeting",
     "Hello {name}, this is {sender} from {company}. How can we help you today?"),
    ("follow_up", "Follow-up",
     "Hello {name}, this is {sender} from {company}. Following up on our earlier "
     "conversation — is now a good time to talk?"),
    ("quotation", "Quotation sent",
     "Hello {name}, this is {sender} from {company}. We have sent you our quotation. "
     "Please let us know if you would like any changes or have questions."),
    ("payment", "Payment reminder",
     "Hello {name}, this is {sender} from {company}. This is a gentle reminder about "
     "your pending payment. Please let us know if you need the invoice details again."),
    ("meeting", "Meeting reminder",
     "Hello {name}, this is {sender} from {company}. This is a reminder about our "
     "upcoming meeting. Please confirm if the time still works for you."),
]

TEMPLATE_LABELS = {key: label for key, label, _ in WHATSAPP_TEMPLATES}


def render_whatsapp_templates(name, company, sender):
    """Return [{key, label, message}] with placeholders filled in."""
    values = {"name": name or "there", "company": company or "our team",
              "sender": sender or "our team"}
    return [{"key": key, "label": label, "message": text.format(**values)}
            for key, label, text in WHATSAPP_TEMPLATES]
