"""The website's emails (RC-38): their words, and the one background thread that sends them.

A request only hands an email over and answers, so a slow Gmail does not hold up a page, and the time of an
answer cannot tell who has an account. The queue is in memory: an email that is lost can be asked for again.
The same thread deletes old codes and requests, when it starts and every hour, so that a GET writes nothing.
Nothing here logs an address or a code.
"""

import collections
import contextlib
import datetime as dt
import html
import os
import threading

import db
import sendemail

RETRY_AFTER = dt.timedelta(seconds=30)
CLEANUP_EVERY = dt.timedelta(hours=1)
# how long a stop waits for the email that is being sent
STOP_SECONDS = 5


def utc_now():
    """The real clock; a module-level function so tests can replace it."""
    return dt.datetime.now(dt.timezone.utc)


def wait(event, seconds):
    """The thread's only timed wait, so tests can replace it too."""
    return event.wait(seconds)


def emails_work() -> bool:
    """
    Whether the settings allow sending. A dry run counts as no, because send_email would print the address
    and the code into the website's log.
    """
    return bool(
        not sendemail.is_dry_run() and os.environ.get("SENDER_EMAIL") and os.environ.get("SENDER_PASSWORD")
    )


def _words(subject, *lines):
    """(subject, html, text) with the same words in both."""
    markup = "".join(f"<p>{html.escape(line)}</p>" for line in lines)
    return subject, markup, "\n\n".join(lines)


def _message(kind, email, code):
    """(subject, html, text) of what this address gets, or None for no email."""
    if kind == "changed":
        return _words(
            "your raincheck password was changed",
            "the password of your account was changed, and every browser was logged out. "
            "if it was not you, tell the person who runs raincheck.",
        )
    # the admin's answer to a request. no link, because 127.0.0.1 means the reader's own computer
    if kind == "approved":
        return _words("your raincheck account is approved", "your account is approved. you can log in now.")
    if kind == "declined":
        return _words("your raincheck request", "your request for a raincheck account was declined.")
    # to the admin, on whose Mac the link works. the address is the one that asks
    if kind == "asks":
        return _words(
            "raincheck: somebody asks for an account",
            f"{email} asks for an account. approve or decline on the mac: http://127.0.0.1:8734/requests",
        )
    if kind == "create":
        if db.get_website_admin_flag(email) is not None:  # any account
            return _words(
                "your raincheck account",
                "somebody asked for an account with this address, but it already has one. log in, or use "
                "forgot password after a wrong password.",
                "if it was not you, ignore this email.",
            )
        # so that one person cannot ask the admin again every day
        if db.website_request_is_declined(email, utc_now()):
            return None
        return _code_words(code)
    if kind != "forgot":
        return None
    admin = db.get_website_admin_flag(email)
    if admin is None:  # no account, so no email
        return None
    # a mailbox must not be enough to become the admin, so no code, only how to do it on the Mac
    if admin:
        return _words(
            "your raincheck password",
            "somebody asked to change the password of this admin account. that works only on the mac, with: "
            ".venv/bin/python src/website_accounts.py password <email>",
            "if it was not you, ignore this email.",
        )
    return _code_words(code)


def _code_words(code):
    """The email with the code, the same for both purposes."""
    return _words(
        "your raincheck code",
        f"your code is {code[:3]} {code[3:]}. it works for 15 minutes, in the browser where you asked for it.",
        "if you did not ask for it, ignore this email. never give the code to anybody.",
    )


class Mailer:
    """put() returns at once; the thread sends one email after the other."""

    def __init__(self, log):
        self._write_log = log
        self._queue = collections.deque()
        # set by put() and stop(), to end the thread's wait
        self._wake = threading.Event()
        self._stopping = threading.Event()
        # daemon, so that a Gmail that hangs cannot keep the process from ending
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def put(self, kind, email, code=None, token_hash=None):
        """
        kind is the purpose of the ask, "changed" for the notice of a new password, "approved" or "declined" for
        the answer to a request, or "asks" to tell the admin about the request of email.
        With token_hash, the key of the ask in the database, a code that was used or replaced is not sent.
        The code's 15 minutes start now; an email without a code does not run out.
        """
        over_at = None if code is None else utc_now() + db.CODE_LIFETIME
        self._queue.append((kind, email, code, token_hash, over_at))
        self._wake.set()

    def stop(self):
        self._stopping.set()
        self._wake.set()
        self._thread.join(STOP_SECONDS)

    def _log(self, line):
        # an error here must neither end the thread nor make an email that was sent look like a failed one
        with contextlib.suppress(Exception):
            self._write_log(line)

    def _run(self):
        next_cleanup = utc_now()
        # failed emails with the time of their second try. the wait is always the same, so the first is due first
        later = collections.deque()
        while True:
            # cleared before looking for work, so that a put() from here on ends the wait below
            self._wake.clear()
            if self._stopping.is_set():
                return
            now = utc_now()
            if now >= next_cleanup:
                self._clean_up(now)
                next_cleanup = now + CLEANUP_EVERY
            # also when the wait looks longer than it can be, because the clock was set back
            elif later and not dt.timedelta(0) < later[0][0] - now <= RETRY_AFTER:
                _, message = later.popleft()
                self._deliver(*message)
            elif self._queue:
                message = self._queue.popleft()
                # a failed one waits on the side, so that it does not hold up the emails of other people
                if not self._deliver(*message, last_try=False):
                    later.append((utc_now() + RETRY_AFTER, message))
            else:
                next_work = min(next_cleanup, later[0][0]) if later else next_cleanup
                wait(self._wake, (next_work - now).total_seconds())

    def _clean_up(self, now):
        try:
            db.clean_website_accounts(now)
        except Exception:  # the database may be locked or missing; the next hour tries again
            self._log("cleanup failed")

    def _deliver(self, kind, email, code, token_hash, over_at, *, last_try=True):
        """Try once to send this email. False when a second try could help."""
        # nobody can use a code that is over, and without the settings a second try is no better
        if (over_at is None or utc_now() < over_at) and emails_work():
            try:
                # after a second ask, the old code would arrive last and look like the one to use
                if token_hash is not None and not db.website_code_is_open(token_hash):
                    self._log("email not sent")
                    return True
                message = _message(kind, email, code)
                if message is None:
                    return True
                # the notice of a request goes where the daily email goes; every other one to the address itself
                to = email
                if kind == "asks":
                    to = os.environ.get("RECEIVER_EMAIL") or os.environ.get("SENDER_EMAIL")
                if sendemail.send_email(*message, to=to):
                    self._log("email sent")
                    return True
            except Exception:  # its text could hold the address, so only the line below is logged
                pass
            if not last_try:
                return False
        self._log("email not sent")
        return True
