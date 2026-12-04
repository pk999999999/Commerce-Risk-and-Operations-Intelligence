"""Registration validation and Google identity boundary tests."""
import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.registration import validate_signup, verification_delivery_ready, verify_google_credential


class RegistrationTests(unittest.TestCase):
    def test_signup_rejects_invalid_tenant_and_market(self):
        with self.assertRaises(HTTPException):
            validate_signup("Bad Name", "Store", "owner@example.com", "US")
        with self.assertRaises(HTTPException):
            validate_signup("good-store", "Store", "owner@example.com", "ZZ")
        validate_signup("good-store", "Store", "owner@example.com", "US")

    def test_production_requires_https_and_mail_configuration(self):
        with patch.dict(os.environ, {"APP_ENV": "production", "PUBLIC_BASE_URL": "http://example.com", "SMTP_HOST": "mail", "SMTP_FROM": "noreply@example.com", "SMTP_USER": "u", "SMTP_PASSWORD": "p"}):
            self.assertFalse(verification_delivery_ready())
        with patch.dict(os.environ, {"APP_ENV": "production", "PUBLIC_BASE_URL": "https://example.com", "SMTP_HOST": "mail", "SMTP_FROM": "noreply@example.com", "SMTP_USER": "u", "SMTP_PASSWORD": "p"}):
            self.assertTrue(verification_delivery_ready())

    def test_google_requires_verified_email_and_configured_audience(self):
        with patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "client-id"}):
            with patch("app.registration.id_token.verify_oauth2_token", return_value={"sub": "stable", "email": "owner@example.com", "email_verified": False}):
                with self.assertRaises(HTTPException):
                    verify_google_credential("credential")
            with patch("app.registration.id_token.verify_oauth2_token", return_value={"sub": "stable", "email": "owner@example.com", "email_verified": True}) as verify:
                self.assertEqual(verify_google_credential("credential")["sub"], "stable")
                self.assertEqual(verify.call_args.args[-1], "client-id")
