"""RC-38a criteria 3 and 4: sending to a chosen address, the address check, and whether emails can be sent."""
import pytest

import sendemail
from rc38_helpers import APP_PASSWORD, RECEIVER, SENDER, FakeGmail, allow_email

CHOSEN = "chosen@example.com"


@pytest.fixture
def gmail(monkeypatch):
    allow_email(monkeypatch)
    return FakeGmail(monkeypatch)


# ---------------------------------------------------------------- criterion 3


@pytest.mark.parametrize("receiver", [RECEIVER, None], ids=["receiver-set", "to-myself"])
def test_rc38a_c03_without_to_the_message_and_the_receiver_are_those_of_today(monkeypatch, gmail, receiver):
    if receiver is None:
        monkeypatch.delenv("RECEIVER_EMAIL")
    assert sendemail.send_email("Subj", "<b>H</b>", "T") is True
    (message,) = gmail.delivered
    assert (message.sender, message.receivers) == (SENDER, [receiver or SENDER])
    assert sorted(message.parsed.keys()) == ["Content-Type", "From", "MIME-Version", "Subject", "To"]
    assert (message.header("From"), message.header("To"), message.header("Subject")) == (
        SENDER, receiver or SENDER, "Subj"
    )
    assert message.parsed.get_content_type() == "multipart/alternative"
    assert [part.get_content_type() for part in message.parsed.iter_parts()] == ["text/plain", "text/html"]
    assert (message.part("plain"), message.part("html")) == ("T", "<b>H</b>")


def test_rc38a_c03_with_to_it_sends_to_that_address_only(gmail):
    assert sendemail.send_email("Subj", "<b>H</b>", "T", to=CHOSEN) is True
    (message,) = gmail.delivered
    assert (message.sender, message.receivers) == (SENDER, [CHOSEN])
    assert message.header("To") == CHOSEN
    for name in ("Cc", "Bcc"):
        assert message.header(name) == "", name
    assert RECEIVER not in message.parsed.as_string()
    (sender,) = message.parsed["From"].addresses
    assert (sender.display_name, sender.addr_spec) == ("raincheck", SENDER)
    assert gmail.servers == [("smtp.gmail.com", 587, 30)]


def test_rc38a_c03_to_none_is_the_same_as_no_to(gmail):
    assert sendemail.send_email("Subj", "H", "T", to=None) is True
    (message,) = gmail.delivered
    assert message.receivers == [RECEIVER] and message.header("From") == SENDER


def test_rc38a_c03_a_dry_run_with_to_names_that_address(monkeypatch, gmail, capsys):
    monkeypatch.setenv("RAINCHECK_DRY_RUN", "1")
    assert sendemail.send_email("Subj", "H", "T", to=CHOSEN) is True
    printed = capsys.readouterr().out
    assert f"To: {CHOSEN}\n" in printed and RECEIVER not in printed
    assert gmail.attempts == []


def test_rc38a_c03_a_failed_send_to_a_chosen_address_is_false_and_names_no_address(gmail, caplog, capsys):
    gmail.failures = 1
    assert sendemail.send_email("Subj", "H", "made-up-secret-text", to=CHOSEN) is False
    captured = capsys.readouterr()
    for private in (CHOSEN, "made-up-secret-text"):
        assert private not in caplog.text + captured.out + captured.err


# ---------------------------------------------------------------- criterion 4


def asked_email(text):
    import website_accounts

    return website_accounts.asked_email(text)


LONGEST_LOCAL = "a" * 64
# 64 before the @, and 254 characters in all
LONGEST = f"{LONGEST_LOCAL}@{'b' * 63}.{'c' * 63}.{'d' * 57}.com"


@pytest.mark.parametrize(
    "typed, stored",
    [
        ("User@Example.com", "user@example.com"),
        ("user@example.com", "user@example.com"),
        ("First.Last+1@Mail.Example-Site.co.jp", "first.last+1@mail.example-site.co.jp"),
        ("a_b-c&d@example.com", "a_b-c&d@example.com"),
        ("123@example.com", "123@example.com"),
        (LONGEST, LONGEST),
    ],
    ids=["capitals", "plain", "plus-and-subdomains", "usual-signs", "digits", "longest"],
)
def test_rc38a_c04_an_address_is_accepted_and_made_lowercase(typed, stored):
    assert len(LONGEST) == 254
    assert asked_email(typed) == stored


@pytest.mark.parametrize(
    "typed",
    [
        "user@example.com\n", "user@example.com\r\n", "user\n@example.com", "user@example.com\nBcc: b@example.com",
        "a@example.com,b@example.com", "us,er@example.com", "us er@example.com", "user@exam ple.com",
        " user@example.com", "user@example.com ", "user\t@example.com", '"user"@example.com', 'us"er@example.com',
        "<user@example.com>", "us<er@example.com", "user@example.com>", "user@@example.com", "user@one@example.com",
        "userexample.com", "user@localhost", "@example.com", "user@", "", "a" * 65 + "@example.com",
        LONGEST.replace(".com", "d.com"), "us\u0435r@example.com", "user@ex\u0430mple.com",
        "\u212aate@example.com", "user@\u212aate.com", "us\u00e9r@example.com", "user\x00@example.com",
        "user@exa_mple.com", "user@example.com;x",
    ],
    ids=[
        "trailing-newline", "trailing-crlf", "newline-inside", "added-header", "two-receivers", "comma",
        "space", "space-in-domain", "space-before", "space-after", "tab", "quoted", "quote", "angle-brackets",
        "angle-before-at", "angle-after", "two-ats", "second-at", "no-at", "no-dot", "no-local", "no-domain",
        "empty", "65-before-at", "255-characters", "cyrillic-local", "cyrillic-domain", "kelvin-local",
        "kelvin-domain", "accent", "nul", "underscore-in-domain", "semicolon-in-domain",
    ],
)
def test_rc38a_c04_an_address_is_refused(typed):
    assert asked_email(typed) is None


# ---------------------------------------------------------------- whether emails can be sent (piece a's part of 22)


def emails_work():
    import website_mail

    return website_mail.emails_work()


def test_rc38a_c22_emails_work_with_both_settings_and_no_dry_run(monkeypatch):
    allow_email(monkeypatch, receiver=None)
    assert emails_work() is True
    monkeypatch.setenv("RAINCHECK_DRY_RUN", "off")
    assert emails_work() is True


@pytest.mark.parametrize(
    "name, value",
    [
        ("SENDER_EMAIL", None), ("SENDER_EMAIL", ""), ("SENDER_PASSWORD", None), ("SENDER_PASSWORD", ""),
        ("RAINCHECK_DRY_RUN", "1"), ("RAINCHECK_DRY_RUN", "ture"),
    ],
)
def test_rc38a_c22_emails_do_not_work_without_a_setting_or_in_a_dry_run(monkeypatch, capsys, name, value):
    allow_email(monkeypatch)
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)
    assert emails_work() is False
    captured = capsys.readouterr()
    assert APP_PASSWORD not in captured.out + captured.err
