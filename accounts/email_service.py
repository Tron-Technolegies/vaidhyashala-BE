import resend
from django.conf import settings


def send_email(to_email, subject, html_content):

    if not settings.RESEND_API_KEY:
        raise ValueError("RESEND_API_KEY is not configured.")

    resend.api_key = settings.RESEND_API_KEY

    params = {
        "from": settings.DEFAULT_FROM_EMAIL,
        "to": [to_email],
        "subject": subject,
        "html": html_content,
    }

    response = resend.Emails.send(params)

    return response