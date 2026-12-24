from email.utils import parseaddr
from urllib.parse import urlparse

import requests
from django.conf import settings


def send_zeptomail(message, html_body):
    endpoint = settings.ZEPTOMAIL_API_URL
    if urlparse(endpoint).scheme != "https":
        raise ValueError("ZeptoMail API URL must use HTTPS.")

    token = settings.ZEPTOMAIL_API_TOKEN
    if token.startswith("Zoho-enczapikey "):
        token = token.removeprefix("Zoho-enczapikey ").strip()
    sender_name, sender_address = parseaddr(message.from_email)
    sender = {"address": sender_address}
    if sender_name:
        sender["name"] = sender_name
    recipients = [{"email_address": {"address": address}} for address in message.to]
    response = requests.post(
        endpoint,
        headers={
            "Authorization": f"Zoho-enczapikey {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        json={
            "from": sender,
            "to": recipients,
            "subject": message.subject,
            "htmlbody": html_body,
            "textbody": message.body,
        },
        timeout=15,
        allow_redirects=False,
    )
    if not 200 <= response.status_code < 300:
        raise RuntimeError(f"ZeptoMail rejected the request (HTTP {response.status_code}).")
