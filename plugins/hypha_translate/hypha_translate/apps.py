from django.apps import AppConfig


class HyphaTranslateConfig(AppConfig):
    name = "hypha_translate"
    verbose_name = "Hypha translate"

    def ready(self):
        from hypha.core.templatehook import hook

        from .template_hooks import submission_admin_actions, submission_answers_before

        hook.register("submission_admin_actions", submission_admin_actions)
        hook.register("submission_answers_before", submission_answers_before)
