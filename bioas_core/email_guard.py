import os
from django.conf import settings
from django.core.mail import get_connection
from django.core.mail.backends.base import BaseEmailBackend

class SandboxGovGuardEmailBackend(BaseEmailBackend):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        real_backend = getattr(settings, "REAL_EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
        self.inner = get_connection(real_backend, fail_silently=self.fail_silently)

    def send_messages(self, email_messages):
        if not email_messages:
            return 0
        live_gov = getattr(settings, "DILG_LIVE_DISPATCH", False)
        sandbox_to = getattr(settings, "SANDBOX_INTERCEPT_EMAIL", "Abuanwillyval24@gmail.com")
        for msg in email_messages:
            if not live_gov:
                gov_targets = [a for a in (list(msg.to) + list(msg.cc) + list(msg.bcc)) if a and a.lower().strip().endswith(".gov.ph")]
                if gov_targets:
                    msg.to = [a for a in msg.to if not a.lower().strip().endswith(".gov.ph")]
                    msg.cc = [a for a in msg.cc if not a.lower().strip().endswith(".gov.ph")]
                    msg.bcc = [a for a in msg.bcc if not a.lower().strip().endswith(".gov.ph")]
                    if sandbox_to and sandbox_to not in msg.to:
                        msg.to.append(sandbox_to)
                    msg.subject = f"[SANDBOX INTERCEPT -> {chr(44).join(gov_targets)}] {msg.subject}"
        return self.inner.send_messages(email_messages)
