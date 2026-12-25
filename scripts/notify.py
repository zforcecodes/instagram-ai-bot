import os
import smtplib
import ssl
from email.message import EmailMessage


SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465


def build_notification(environment):
    jobs = (
        (
            "Final-result publishing",
            environment.get("RESULT_JOB_RESULT", "unknown"),
            environment.get("RESULT_POST_READY") == "true",
        ),
        (
            "Pre-match publishing",
            environment.get("PREMATCH_JOB_RESULT", "unknown"),
            environment.get("PREMATCH_POST_READY") == "true",
        ),
    )
    failures = [job for job in jobs if job[1] != "success"]
    published = [job[0] for job in jobs if job[1] == "success" and job[2]]
    prepared_before_failure = [
        job[0] for job in jobs if job[1] != "success" and job[2]
    ]
    if not failures and not published:
        return None

    if failures:
        subject = "[ZForce] Instagram automation needs attention"
    else:
        subject = "[ZForce] Instagram post published successfully"

    lines = []
    for name, result, post_ready in jobs:
        status = "post published" if result == "success" and post_ready else result
        if result == "success" and not post_ready:
            status = "no post scheduled"
        lines.append(f"{name}: {status}")

    if published:
        lines.append("")
        lines.append("Successfully published: " + "; ".join(published))
    if prepared_before_failure:
        lines.extend(
            [
                "",
                "A post was prepared, but its workflow did not finish successfully: "
                + "; ".join(prepared_before_failure),
                "Check the run and Instagram account before retrying to avoid a duplicate.",
            ]
        )

    repository = environment.get("GITHUB_REPOSITORY", "")
    run_id = environment.get("GITHUB_RUN_ID", "")
    if not repository or not run_id:
        raise ValueError("GitHub repository and run ID are required for notification links.")
    lines.extend(
        [
            "",
            f"Workflow run: https://github.com/{repository}/actions/runs/{run_id}",
        ]
    )
    return subject, "\n".join(lines)


def send_notification(environment=None):
    environment = environment or os.environ
    notification = build_notification(environment)
    if notification is None:
        print("No email needed: no post was published and no workflow problem occurred.")
        return

    username = environment.get("SMTP_USERNAME", "").strip()
    password = environment.get("SMTP_APP_PASSWORD", "").replace(" ", "")
    recipient = environment.get("NOTIFICATION_EMAIL", "").strip()
    if not username or not password:
        print(
            "::warning:: Email alert not sent. Add SMTP_APP_PASSWORD as a "
            "GitHub Actions secret to enable email notifications."
        )
        return
    if not recipient:
        raise RuntimeError("NOTIFICATION_EMAIL must be configured.")

    subject, body = notification
    message = EmailMessage()
    message["From"] = username
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)

    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=context, timeout=30) as server:
        server.login(username, password)
        server.send_message(message)
    print(f"Sent workflow notification to {recipient}.")


if __name__ == "__main__":
    send_notification()
