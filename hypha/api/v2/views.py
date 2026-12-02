from django.conf import settings
from django.http import JsonResponse
from django_ratelimit.decorators import ratelimit

from hypha.apply.funds.models import ApplicationBase, LabBase


@ratelimit(key="ip", rate=settings.DEFAULT_RATE_LIMIT)
def open_calls_json(request):
    """Open calls in JSON format.

    List open calls in JSON format, useful when you want to list open calls on an external site.
    """
    funds = (
        ApplicationBase.objects.order_by_end_date()
        .filter(list_on_front_page=True)
        .specific()
        .with_open_round()
    )
    labs = LabBase.objects.public().live().filter(list_on_front_page=True).specific()

    # Only pass rounds/labs that are open & visible for the front page
    data = [fund.as_json for fund in funds + list(labs)]
    return JsonResponse(data, safe=False)
