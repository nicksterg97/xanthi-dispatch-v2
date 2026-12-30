import os
import unittest
from unittest.mock import patch, MagicMock

import mailer


class CredentialMailTests(unittest.TestCase):
    def test_validate_recipient(self):
        self.assertEqual(mailer.email_address(" user+one@example.com "), "user+one@example.com")
        self.assertEqual(mailer.email_address(None), "")
        for address in ("user@example.com,other@example.com", "user@example.com\nBcc: other@example.com", "a@localhost", ["a@example.com"]):
            with self.assertRaises(ValueError):
                mailer.email_address(address)

    @patch.dict(os.environ, {"SMTP_HOST":"smtp.example.test", "SMTP_PORT":"587", "SMTP_SECURITY":"starttls",
                            "SMTP_FROM":"trexantiri@example.com", "SMTP_USERNAME":"smtp-user",
                            "SMTP_PASSWORD":"fake-smtp-secret", "PUBLIC_URL":"https://app.trexantiri.example.com"}, clear=True)
    @patch("mailer.smtplib.SMTP")
    def test_tls_and_success_no_plaintext_response(self, smtp):
        client=smtp.return_value
        client.send_message.return_value={}
        r=mailer.credential_result("driver@example.com","driver1","Temp-test-secret!")
        self.assertEqual(r, {"email_status":"sent","email_sent":True,"temporary_password":None})
        client.starttls.assert_called_once()
        client.login.assert_called_once_with("smtp-user","fake-smtp-secret")
        message=client.send_message.call_args.args[0]
        self.assertEqual(message["To"],"driver@example.com")
        self.assertEqual(message["Subject"],"Trexantiri – Ο λογαριασμός σας")
        self.assertTrue(message.get_content().strip().endswith("Trexantiri"))
        self.assertIn("Temp-test-secret!",message.get_content())
        self.assertIn("https://app.trexantiri.example.com",message.get_content())
        self.assertNotIn("fake-smtp-secret",message.get_content())
        client.close.assert_called_once()

    @patch.dict(os.environ, {"SMTP_HOST":"smtp.example.test", "SMTP_SECURITY":"ssl", "SMTP_FROM":"trexantiri@example.com"}, clear=True)
    @patch("mailer.smtplib.SMTP_SSL")
    def test_failure_fallback(self, smtp):
        smtp.return_value.send_message.side_effect=OSError("sensitive exception")
        with self.assertLogs("dispatch",level="WARNING") as logs:
            r=mailer.credential_result("driver@example.com","driver1","Temp-secret",reset=True)
        self.assertEqual(r["email_status"],"failed")
        self.assertEqual(r["temporary_password"],"Temp-secret")
        self.assertNotIn("sensitive exception"," ".join(logs.output))
        smtp.assert_called_once()
        smtp.return_value.close.assert_called_once()

    @patch.dict(os.environ,{},clear=True)
    def test_missing_config(self):
        self.assertEqual(mailer.credential_result("","x","y")["email_status"],"missing_email")
        self.assertEqual(mailer.credential_result("user@example.com","x","y")["email_status"],"not_configured")
