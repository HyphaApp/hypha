from django.shortcuts import render

from hypha.apply.funds.models import ApplicationBase, LabBase


def home(request):
    """Home page view.

    Displays the list of active rounds and labs to both logged in and logged out users.
    """
    ctx = {}
    funds = (
        ApplicationBase.objects.order_by_end_date()
        .filter(list_on_front_page=True)
        .specific()
        .with_open_round()
    )
    labs = LabBase.objects.public().live().filter(list_on_front_page=True).specific()

    # Only pass rounds/labs that are open & visible for the front page
    ctx["funds"] = funds + list(labs)
    return render(request, "home/home.html", ctx)
