import json

from django.test import TestCase

from hypha.apply.funds.tests.factories import (
    FundTypeFactory,
    LabFactory,
    RoundFactory,
    TodayRoundFactory,
)
from hypha.home.factories import ApplySiteFactory

OPEN_CALLS_URL = "/api/v2/open-calls.json"


class TestOpenCallsJson(TestCase):
    def setUp(self):
        ApplySiteFactory()

    def test_returns_empty_list_with_no_open_funds(self):
        response = self.client.get(OPEN_CALLS_URL)
        data = json.loads(response.content)
        self.assertEqual(data, [])

    def test_includes_fund_with_open_round(self):
        fund = FundTypeFactory(parent=None, list_on_front_page=True, description="desc")
        TodayRoundFactory(parent=fund)
        response = self.client.get(OPEN_CALLS_URL)
        data = json.loads(response.content)
        titles = [item["title"] for item in data]
        self.assertIn(fund.title, titles)

    def test_excludes_fund_with_no_open_round(self):
        fund = FundTypeFactory(parent=None, list_on_front_page=True, description="desc")
        RoundFactory(parent=fund, closed=True)
        response = self.client.get(OPEN_CALLS_URL)
        data = json.loads(response.content)
        titles = [item["title"] for item in data]
        self.assertNotIn(fund.title, titles)

    def test_excludes_fund_not_listed_on_front_page(self):
        fund = FundTypeFactory(
            parent=None, list_on_front_page=False, description="desc"
        )
        TodayRoundFactory(parent=fund)
        response = self.client.get(OPEN_CALLS_URL)
        data = json.loads(response.content)
        titles = [item["title"] for item in data]
        self.assertNotIn(fund.title, titles)

    def test_includes_live_lab(self):
        lab = LabFactory(parent=None, list_on_front_page=True, description="desc")
        response = self.client.get(OPEN_CALLS_URL)
        data = json.loads(response.content)
        titles = [item["title"] for item in data]
        self.assertIn(lab.title, titles)

    def test_excludes_lab_not_listed_on_front_page(self):
        LabFactory(parent=None, list_on_front_page=False, description="desc")
        response = self.client.get(OPEN_CALLS_URL)
        data = json.loads(response.content)
        self.assertEqual(data, [])

    def test_response_items_have_expected_keys(self):
        fund = FundTypeFactory(parent=None, list_on_front_page=True, description="desc")
        TodayRoundFactory(parent=fund)
        response = self.client.get(OPEN_CALLS_URL)
        data = json.loads(response.content)
        self.assertEqual(len(data), 1)
        # An exact match also guards against leaking private fields.
        self.assertEqual(
            set(data[0]),
            {"title", "description", "image", "weight", "next_deadline", "url"},
        )
