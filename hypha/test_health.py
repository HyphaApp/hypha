from unittest.mock import patch

from django.db import OperationalError
from django.test import TestCase
from django.urls import reverse


class TestHealthCheck(TestCase):
    def test_returns_200_when_db_healthy(self):
        response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")

    def test_returns_500_when_db_unavailable(self):
        with patch(
            "hypha.health.connection.ensure_connection",
            side_effect=OperationalError("connection refused"),
        ):
            response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.content, b"failed")

    def test_exception_detail_not_exposed_in_response(self):
        # Internal DB details (host, credentials) must never reach the client.
        with patch(
            "hypha.health.connection.ensure_connection",
            side_effect=OperationalError("secret-db-host:5432 password=hunter2"),
        ):
            response = self.client.get(reverse("health"))
        self.assertNotIn(b"secret-db-host", response.content)
        self.assertNotIn(b"hunter2", response.content)
