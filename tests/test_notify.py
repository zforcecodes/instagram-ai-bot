import os
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from scripts.notify import build_notification, send_notification


class NotificationTests(unittest.TestCase):
    def setUp(self):
        self.environment = {
            "RESULT_JOB_RESULT": "success",
            "RESULT_POST_READY": "false",
            "PREMATCH_JOB_RESULT": "success",
            "PREMATCH_POST_READY": "false",
            "GITHUB_REPOSITORY": "zforcecodes/instagram-ai-bot",
            "GITHUB_RUN_ID": "12345",
        }

    def test_no_email_when_no_post_or_workflow_problem(self):
        self.assertIsNone(build_notification(self.environment))

    def test_success_email_reports_published_pre_match(self):
        self.environment["PREMATCH_POST_READY"] = "true"
        subject, body = build_notification(self.environment)
        self.assertEqual(subject, "[ZForce] Instagram post published successfully")
        self.assertIn("Pre-match publishing: post published", body)
        self.assertIn(
            "https://github.com/zforcecodes/instagram-ai-bot/actions/runs/12345",
            body,
        )

    def test_failure_email_warns_to_check_before_retrying(self):
        self.environment["PREMATCH_JOB_RESULT"] = "failure"
        self.environment["PREMATCH_POST_READY"] = "true"
        subject, body = build_notification(self.environment)
        self.assertEqual(subject, "[ZForce] Instagram automation needs attention")
        self.assertIn("Check the run and Instagram account before retrying", body)

    @patch("scripts.notify.smtplib.SMTP_SSL")
    def test_sends_email_using_gmail_app_password(self, smtp_ssl):
        self.environment.update(
            {
                "PREMATCH_POST_READY": "true",
                "SMTP_USERNAME": "sender@gmail.com",
                "SMTP_APP_PASSWORD": "abcd efgh ijkl mnop",
                "NOTIFICATION_EMAIL": "zforcesportz@gmail.com",
            }
        )
        server = smtp_ssl.return_value.__enter__.return_value
        send_notification(self.environment)
        smtp_ssl.assert_called_once()
        server.login.assert_called_once_with("sender@gmail.com", "abcdefghijklmnop")
        server.send_message.assert_called_once()
        message = server.send_message.call_args.args[0]
        self.assertEqual(message["To"], "zforcesportz@gmail.com")
        self.assertIn("published successfully", message["Subject"])

    def test_missing_email_secret_warns_without_failing_post_workflow(self):
        self.environment["RESULT_JOB_RESULT"] = "failure"
        output = io.StringIO()
        with redirect_stdout(output):
            send_notification(self.environment)
        self.assertIn("::warning::", output.getvalue())
        self.assertIn("SMTP_APP_PASSWORD", output.getvalue())


if __name__ == "__main__":
    unittest.main()
