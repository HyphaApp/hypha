from django.urls import path

from .views import partial_translate_answers, translate_submission_modal

app_name = "hypha_translate"

urlpatterns = [
    path(
        "submissions/<int:pk>/",
        translate_submission_modal,
        name="modal",
    ),
    path(
        "submissions/<int:pk>/answers/",
        partial_translate_answers,
        name="answers",
    ),
]
