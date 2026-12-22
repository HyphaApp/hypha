import datetime as dt
import re
from typing import List, Literal, cast

from django.contrib.auth import get_user_model
from django.db.models import QuerySet
from lark import Lark, Transformer
from lark.exceptions import LarkError

from hypha.apply.funds.reviewers.services import get_all_reviewers
from hypha.apply.search.constants import (
    APPLICANT,
    AT_ME,
    AT_STAFF,
    FLAGGED,
    ID,
    IS,
    LEAD,
    REVIEWED_BY,
    REVIEWER,
    SUBMITTED,
    UPDATED,
)


# Custom transformer to convert parse tree to a dictionary
class QueryTransformer(Transformer):
    def start(self, items):
        filters = {}
        text = []

        for item in items:
            if isinstance(item, tuple):
                key, value = item
                filters.setdefault(key, []).append(value)
            elif item:
                text.append(item)

        return {
            "filters": filters,
            "text": " ".join(text).strip(),
        }

    def filter(self, items):
        token = str(items[0])
        key, value = token.split(":", 1)
        value = self.clean_filter_value(key, value)
        if value:
            return key, value

        # If the filter is not valid treat it as a search query
        return token

    def clean_filter_value(self, filter, value):
        value_map = {
            "reviewer": (self.clean_email_field, {"qs": get_all_reviewers()}),
            "reviewed-by": (self.clean_at_or_email_field, {"qs": get_all_reviewers()}),
            "lead": (
                self.clean_at_or_email_field,
                {"qs": get_user_model().objects.filter(submission_lead__isnull=False)},
            ),
            "id": (self.clean_id, {}),
            "applicant": (
                self.clean_email_field,
                {"qs": get_user_model().objects.applicants()},
            ),
            "submitted": (self.clean_date, {}),
            "updated": (self.clean_date, {}),
        }

        if clean_func_kwargs := value_map.get(filter):
            clean_func, kwargs = clean_func_kwargs
            return clean_func(value, **kwargs)
        return value

    def clean_email_field(self, value: str, qs: None | QuerySet = None) -> None | int:
        """Takes an emails & returns a the user's IDs (if they exist)

        Args:
            value: the email to convert to a user ID
            qs: A `User` queryset to utilize to get user ID from

        Returns:
            A single user ID
        """
        if qs is None:
            qs = get_user_model().objects.all()

        return qs.filter(email=value).distinct().values_list("id", flat=True).first()

    def clean_at_or_email_field(
        self, value: str, qs: None | QuerySet = None
    ) -> int | Literal["@staff", "@me"] | None:
        """Wrapper for `clean_email_field` that also accepts `@...` options (via AT_... constants)"""
        if qs is None:
            qs = get_user_model().objects.all()

        if value in [AT_ME, AT_STAFF]:
            return value
        else:
            return self.clean_email_field(value, qs)

    def clean_id(self, value: str) -> int | None:
        value = value.replace("#", "")  # in case `#` was included before ID
        try:
            return int(value)
        except ValueError:
            return None

    def clean_date(self, value: str) -> str | None:
        """Ensure the date value is of a proper & expected format

                Validates: [operator]YYYY[-MM[-DD]]
        +       Year: 1000-9999, Month: 01-12, Day: 01-31
        """
        if re.match(
            r"^(<=|>=|<|>|=)?([1-9]\d{3})(?:-(0[1-9]|1[0-2]))?(?:-(0[1-9]|[12]\d|3[01]))?$",
            value,
        ):
            return value
        return None

    def text(self, items):
        return str(items[0])


# Define the parser grammar
FILTER_KEYS = "|".join(
    [
        re.escape(SUBMITTED),
        re.escape(UPDATED),
        re.escape(LEAD),
        re.escape(FLAGGED),
        re.escape(REVIEWED_BY),
        re.escape(REVIEWER),
        re.escape(APPLICANT),
        re.escape(IS),
        re.escape(ID),
    ]
)

parser = Lark(
    rf"""
    start: item*

    ?item: filter
         | text

    filter: FILTER
    text: TEXT

    // Filter on only valid filter terms, followed by a colon then non-whitespace chars.
    FILTER: /({re.escape(SUBMITTED)}|{re.escape(UPDATED)}|{re.escape(LEAD)}|{re.escape(FLAGGED)}|{re.escape(REVIEWED_BY)}|{re.escape(REVIEWER)}|{re.escape(APPLICANT)}|{re.escape(IS)}|{re.escape(ID)}):[^\s]+/
    TEXT: /[^@#\-<>\s]+/

    %import common.WS
    %ignore WS
    """,
    parser="lalr",
    transformer=QueryTransformer(),
)


def tokenize_date_filter_value(date_str: str) -> list:
    """Convert a date filter string into a list of tokens.

    Format: [operator][year][-[month]-[day]]
    The tokens are:
    - The operator (>=, <=, >, <) (if present)
    - The year
    - The month (if present)
    - The day (if present)
    """
    # Define the regex pattern
    regex_pattern = r"^(<=|>=|<|>)?(\d{4}(?:-\d{2}(?:-\d{2})?)?(?:-\d{2})?)$"

    # Match the regex pattern to the value
    match = re.match(regex_pattern, date_str)

    if match is None:
        # Invalid date string
        return []

    # Extract the operator and date from the match object
    operator = match.group(1)
    date_str = match.group(2)

    # Convert date_str to a datetime object
    match len(date_str):
        case 4:
            # Date string is only a year
            try:
                return [operator, dt.datetime.strptime(date_str, "%Y").year]
            except ValueError:
                return []
        case 7:
            # Date string is in the format YYYY-MM
            try:
                date = dt.datetime.strptime(date_str, "%Y-%m")
                return [operator, date.year, date.month]
            except ValueError:
                return []
        case _:
            try:
                date = dt.datetime.strptime(date_str, "%Y-%m-%d")
                return [operator, date.year, date.month, date.day]
            except ValueError:
                return []


def parse_search_query(search_query: str) -> dict:
    """
    Parses Gmail-like search query string into a dictionary of filters and
    the remaining text.
    Example: "from:johndoe@example.com to:janedoe@example.com subject:hello world #12"
    would be parsed into:
    {
        "filters": {
            "from": ["johndoe@example.com"],
            "to": ["janedoe@example.com"],
            "subject": ["hello", "world"],
            "id": ["12"]
        },
        "text": "hello world"
    }
    """
    try:
        # QueryTransformer turns the parse tree into a dict.
        return cast(dict, parser.parse(search_query))
    except LarkError:
        return {"filters": {}, "text": search_query}


def filter_non_digits(values: List[str]) -> List[str]:
    """Filter out all non-digit strings from a list

    ie. ['test', '13', 'uh', '78'] -> ['13', '78']

    Args:
        values: a list of strings to be filtered

    Returns:
        list: a filtered list of strings that are all numbers
    """
    return [value for value in values if value.isdigit()]
