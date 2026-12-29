#!/usr/bin/env python3
"""Send an email when the scheduled calendar generation fails."""

from email.message import EmailMessage
import os
import smtplib
import ssl


def _required_environment(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"Required GitHub Actions secret is missing: {name}")
    return value


def send_failure_email():
    host = _required_environment("SMTP_HOST")
    port = int(_required_environment("SMTP_PORT"))
    username = _required_environment("SMTP_USERNAME")
    password = _required_environment("SMTP_PASSWORD")
    sender = _required_environment("MAIL_FROM")
    recipient = _required_environment("MAIL_TO")

    repository = os.environ.get("GITHUB_REPOSITORY", "paciog/sky-sport-ics")
    server_url = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    run_attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1")
    run_url = f"{server_url}/{repository}/actions/runs/{run_id}/attempts/{run_attempt}"

    message = EmailMessage()
    message["Subject"] = "[sky-sport-ics] Errore aggiornamento calendario"
    message["From"] = sender
    message["To"] = recipient
    message.set_content(
        "Non è stato possibile aggiornare il calendario sportivo. "
        "Il file ICS esistente non è stato sovrascritto.\n\n"
        f"Repository: {repository}\n"
        f"Workflow run: {run_url}\n"
        "Apri il run per consultare il log e verificare se è cambiata la "
        "struttura del palinsesto SuperGuidaTV."
    )

    if port == 465:
        client_type = smtplib.SMTP_SSL
        client_options = {"context": ssl.create_default_context()}
    else:
        client_type = smtplib.SMTP
        client_options = {}

    with client_type(host, port, timeout=30, **client_options) as client:
        if port != 465:
            client.starttls(context=ssl.create_default_context())
        client.login(username, password)
        client.send_message(message)


if __name__ == "__main__":
    send_failure_email()
