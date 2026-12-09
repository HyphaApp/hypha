import datetime as dt
from typing import Tuple

from django.db.models import Q, QuerySet

from hypha.apply.search.query_parser import tokenize_date_filter_value


def apply_date_filter(qs, field, values) -> Tuple[QuerySet, str]:
    """Given a queryset, a field name, and a list of date strings, filter the queryset.

    An invalid date string gives an empty queryset.

    Returns:
        tuple: the filtered queryset and the parsed date range in the format of `[YYYY-MM-DD start date]/[YYYY-MM-DD end date]`.
            The date range is empty if any of the dates is invalid or only a year or a month.

    """
    q_obj = Q()

    date_range = []

    for date_str in values:
        tokens = tokenize_date_filter_value(date_str)
        q = date_filter_tokens_to_q_obj(tokens=tokens, field=field)
        if q is None:
            return (qs.none(), "")

        q_obj &= q

        # The date picker can only show complete dates.
        if len(tokens) == 4:
            date_range.append(dt.date(*tokens[1:]).isoformat())

    if len(date_range) != len(values):
        date_range = []

    return (qs.filter(q_obj), "/".join(date_range))


def date_filter_tokens_to_q_obj(tokens: list, field: str) -> Q | None:
    """Convert a date tokens parsed using `tokenize_date_filter_value` into a
    Q object that can be used to filter a queryset.

    Args:
    - tokens: A list of tokens parsed using `tokenize_date_filter_value`.
    - field: This should be the name of a DateTimeField.

    Returns:
        A Q object, or `None` if there are no valid tokens.
    """
    match tokens:
        case [operator, year, month, day]:
            if operator == ">=":
                return Q(**{f"{field}__date__gte": dt.date(year, month, day)})
            elif operator == "<=":
                return Q(**{f"{field}__date__lte": dt.date(year, month, day)})
            elif operator == ">":
                return Q(**{f"{field}__date__gt": dt.date(year, month, day)})
            elif operator == "<":
                return Q(**{f"{field}__date__lt": dt.date(year, month, day)})
            elif operator == "=":
                return Q(**{f"{field}__date": dt.date(year, month, day)})
            else:
                return Q(**{f"{field}__date": dt.date(year, month, day)})
        case [operator, year, month]:
            if operator == ">=":
                return Q(**{f"{field}__year__gt": year}) | Q(
                    **{f"{field}__year": year, f"{field}__month__gte": month}
                )
            elif operator == "<=":
                return Q(**{f"{field}__year__lt": year}) | Q(
                    **{f"{field}__year": year, f"{field}__month__lte": month}
                )
            elif operator == ">":
                return Q(**{f"{field}__year__gt": year}) | Q(
                    **{f"{field}__year": year, f"{field}__month__gt": month}
                )
            elif operator == "<":
                return Q(**{f"{field}__year__lt": year}) | Q(
                    **{f"{field}__year": year, f"{field}__month__lt": month}
                )
            elif operator == "=":
                return Q(**{f"{field}__year": year, f"{field}__month": month})
            else:
                return Q(**{f"{field}__year": year, f"{field}__month": month})
        case [operator, year]:
            if operator == ">=":
                return Q(**{f"{field}__year__gte": year})
            elif operator == "<=":
                return Q(**{f"{field}__year__lte": year})
            elif operator == ">":
                return Q(**{f"{field}__year__gt": year})
            elif operator == "<":
                return Q(**{f"{field}__year__lt": year})
            elif operator == "=":
                return Q(**{f"{field}__year": year})
            else:
                return Q(**{f"{field}__year": year})
    return None
