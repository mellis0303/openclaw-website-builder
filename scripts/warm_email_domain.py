"""Send controlled warm-up traffic through the configured sending domain."""

from __future__ import annotations

import argparse
import asyncio
import csv
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.services.email_sender import EmailSender  # noqa: E402

SUBJECTS = [
    "Checking sender health",
    "Domain warmup message",
    "Inbox placement check",
    "Deliverability warmup",
]

BODIES = [
    "This is a warm-up email used to improve sender reputation and measure inbox placement.",
    "Warm-up cycle message to maintain healthy domain reputation. No action required.",
    "Automated deliverability warm-up ping. This validates steady send volume patterns.",
]


async def send_warmup(recipients: list[str], max_emails: int, min_delay: float, max_delay: float) -> None:
    sender = EmailSender()
    sent = 0
    try:
        for email in recipients[:max_emails]:
            subject = random.choice(SUBJECTS)
            body = random.choice(BODIES)
            await sender.send(
                to_email=email,
                subject=subject,
                html_body=f"<p>{body}</p>",
                text_body=body,
            )
            sent += 1
            if sent < min(max_emails, len(recipients)):
                await asyncio.sleep(random.uniform(min_delay, max_delay))
    finally:
        await sender.aclose()

    print(f"Sent {sent} warm-up email(s).")


def load_recipients(csv_path: str) -> list[str]:
    recipients: list[str] = []
    with open(csv_path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if "email" not in (reader.fieldnames or []):
            raise ValueError("CSV must include an email column")
        for row in reader:
            email = (row.get("email") or "").strip()
            if email:
                recipients.append(email)
    if not recipients:
        raise ValueError("No recipients loaded from CSV")
    return recipients


def main() -> None:
    parser = argparse.ArgumentParser(description="Warm up sending domain using controlled Resend traffic")
    parser.add_argument("--recipients", required=True, help="CSV file with email column")
    parser.add_argument("--max-emails", type=int, default=20, help="Max messages to send this run")
    parser.add_argument("--min-delay", type=float, default=8.0, help="Minimum delay between sends")
    parser.add_argument("--max-delay", type=float, default=20.0, help="Maximum delay between sends")
    args = parser.parse_args()

    recipients = load_recipients(args.recipients)
    asyncio.run(send_warmup(recipients, args.max_emails, args.min_delay, args.max_delay))


if __name__ == "__main__":
    main()
