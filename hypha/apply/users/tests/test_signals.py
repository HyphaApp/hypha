from unittest.mock import MagicMock

from django.contrib.auth.signals import user_logged_in
from django.core import mail
from django.test import RequestFactory, TestCase, override_settings

from .factories import UserFactory


@override_settings(SEND_MESSAGES=True)
class TestSendLoginNotification(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = UserFactory()

    def _fire_signal(self, user=None, request=None):
        if user is None:
            user = self.user
        if request is None:
            request = self.factory.get("/")
        user_logged_in.send(sender=user.__class__, request=request, user=user)

    def test_sends_email_on_login(self):
        self._fire_signal()
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(self.user.email, mail.outbox[0].to)

    def test_no_email_when_send_messages_disabled(self):
        with self.settings(SEND_MESSAGES=False):
            self._fire_signal()
        self.assertEqual(len(mail.outbox), 0)

    def test_no_email_when_user_has_no_email(self):
        self.user.email = ""
        self.user.save()
        self._fire_signal()
        self.assertEqual(len(mail.outbox), 0)

    def _fire_signal_with_view_name(self, view_name):
        request = self.factory.get("/")
        request.resolver_match = MagicMock(view_name=view_name)
        self._fire_signal(request=request)

    def test_no_email_on_hijack_acquire(self):
        self._fire_signal_with_view_name("hijack:acquire")
        self.assertEqual(len(mail.outbox), 0)

    def test_no_email_on_users_hijack_view(self):
        self._fire_signal_with_view_name("users:hijack")
        self.assertEqual(len(mail.outbox), 0)

    def test_email_sent_for_non_hijack_view(self):
        self._fire_signal_with_view_name("account_login")
        self.assertEqual(len(mail.outbox), 1)
