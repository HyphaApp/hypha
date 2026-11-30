Hypha implements DJP: Django Plugins. A plugin system for Django.

See https://djp.readthedocs.io/ for more information.

## Some tips

You can set the `DJP_PLUGINS_DIR` environment variable to point to a directory which contains *.py files implementing plugins. Good for development and when you do not want to publish the plugin on PyPI.

Since DJP allow a plugin to override any setting you can tell Hypha to look for templates in a directory inside your plugin. This allows the plugin to override any template in Hypha.

## Template hook points

Plugins can add content to these places in Hypha's templates by registering a callback with `hypha.core.templatehook.hook`, see [TemplateHook](template-hooks.md). The callback gets the template context, e.g. `context["request"]` and `context["object"]`.

| Hook | Where | Context |
|------|-------|---------|
| `user_account_profile` | The profile column of the account page | `request` |
| `submission_admin_actions` | The staff actions in the submission sidebar | `request`, `object` (the submission) |
| `submission_answers_before` | Before the submission answers, which are in the `#rendered-answers` element | `request`, `object` (the submission) |

See `plugins/hypha_translate` for a plugin using these hooks, djp entry points and its own urls, templates and management commands.

## URL ordering

URLs contributed through the DJP `urlpatterns()` hook are added to the root urlconf **after** Hypha's own routes but **before** Wagtail's page-serving catch-all (`path("", include(wagtail_urls))`). This means:

- A plugin **cannot** shadow a core Hypha URL (e.g. `apply/`, `admin/`, `account/`) — core routes are matched first.
- A plugin URL **is** reachable even when it is slug-shaped (e.g. `account/country/`). Wagtail's catch-all would otherwise match any such path and return a 404 (*"The current path … matched the last one."*), so plugin URLs are deliberately placed ahead of it.
- A plugin URL takes precedence over a Wagtail page at the same path.

Prefer the `urlpatterns()` hook for adding routes. Only manipulate the root urlconf directly (e.g. from `AppConfig.ready()`) if you need finer control than the hook provides.
