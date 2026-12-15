"""Sending ROCKY's emails: sign-up verification codes and password reset codes.

Settings (environment variables, put the password in a Secret):
  ROCKY_SMTP_HOST      SMTP server, e.g. smtp.gmail.com. Unset = no mail: sign-up works without a code
                       (as before) and password reset is off.
  ROCKY_SMTP_PORT      587 (STARTTLS, default) or 465 (SSL)
  ROCKY_SMTP_USER      login name, e.g. the Gmail address
  ROCKY_SMTP_PASSWORD  login password (for Gmail an app password)
  ROCKY_SMTP_FROM      sender shown to members (default ROCKY_SMTP_USER)
  ROCKY_EMAIL_VERIFY   1 (default when SMTP is set) asks new members for an emailed code; 0 keeps mail for
                       password reset only
"""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

CODE_MINUTES = 10


class MailError(Exception):
    """The mail server refused or could not be reached."""


class Mailer:
    def send(self, to: str, subject: str, body: str) -> None:
        raise NotImplementedError


class SmtpMailer(Mailer):
    def __init__(self, host: str, port: int, user: str, password: str, sender: str, timeout: float = 15):
        self.host, self.port, self.user, self.password = host, port, user, password
        self.sender, self.timeout = sender, timeout

    def send(self, to: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"] = formataddr(("ROCKY", self.sender))
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        try:
            context = ssl.create_default_context()
            if self.port == 465:
                with smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout, context=context) as s:
                    self._deliver(s, msg)
            else:
                with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as s:
                    s.starttls(context=context)
                    self._deliver(s, msg)
        except (OSError, smtplib.SMTPException) as e:
            logging.warning("Could not send mail via %s:%s: %s", self.host, self.port, type(e).__name__)
            raise MailError(str(e)) from e

    def _deliver(self, s, msg) -> None:
        if self.user:
            s.login(self.user, self.password)
        s.send_message(msg)


class MemoryMailer(Mailer):
    """Keeps the messages instead of sending them (tests)."""

    def __init__(self, fail: bool = False):
        self.sent: list[tuple[str, str, str]] = []
        self.fail = fail

    def send(self, to: str, subject: str, body: str) -> None:
        if self.fail:
            raise MailError("test failure")
        self.sent.append((to, subject, body))


def mailer_from_env() -> Mailer | None:
    host = os.environ.get("ROCKY_SMTP_HOST", "").strip()
    if not host:
        return None
    user = os.environ.get("ROCKY_SMTP_USER", "").strip()
    sender = os.environ.get("ROCKY_SMTP_FROM", "").strip() or user
    return SmtpMailer(host, int(os.environ.get("ROCKY_SMTP_PORT", "587")), user,
                      os.environ.get("ROCKY_SMTP_PASSWORD", ""), sender)


def email_verification_from_env(mailer: Mailer | None) -> bool:
    return mailer is not None and os.environ.get("ROCKY_EMAIL_VERIFY", "1") != "0"


def code_mail(purpose: str, code: str) -> tuple[str, str]:
    if purpose == "reset":
        subject = f"[ROCKY] 비밀번호 재설정 인증코드 {code}"
        what = "비밀번호를 다시 정하려면"
    else:
        subject = f"[ROCKY] 회원가입 인증코드 {code}"
        what = "회원가입을 마치려면"
    body = (f"{what} 앱에 아래 인증코드를 입력해 주세요.\n\n"
            f"    {code}\n\n"
            f"인증코드는 {CODE_MINUTES}분 동안 쓸 수 있어요.\n"
            "직접 요청하지 않았다면 이 메일은 무시해 주세요.\n\n"
            "ROCKY (SNU SWPP 2026 Team 3)\n")
    return subject, body
