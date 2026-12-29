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

See `hypha_translate` in [hypha-plugins](https://github.com/HyphaApp/hypha-plugins) for a plugin using these hooks, djp entry points and its own urls, templates and management commands.

## Plugin hooks

Besides DJP's own hooks Hypha has these, defined in `hypha/core/hookspecs.py`. Implement them with `@djp.hookimpl` in the module of the plugin's `djp` entry point, like DJP's hooks. That module is imported while settings load, so import Django and Hypha code inside the hook functions, not at the top of the module.

| Hook | When | Arguments |
|------|------|-----------|
| `form_field_hidden` | For each field when an application form is built: applying and editing a submission. Return `True` to leave the field out of the form; the first plugin to return a value decides. Not called for review, determination or project forms, nor for full name, e-mail, group toggle, file and image fields, which can't be hidden. | `form` (the object building the form: a round, lab or fund page, or a submission), `block` (the field's block), `struct_value` (the field's settings) |
| `submission_clean` | When an application submission is created, once it has its `id` and `public_id`, and on each new revision (edits, saved drafts and previews). Not on other saves, such as status transitions, so every change is in a revision. Form data is keyed by field name (e.g. `form_data["title"]`) and the applicant's account details are applied. Change `submission.form_data` in place. | `submission` |

A hidden field's value is not posted, so set it server side with `submission_clean`. This includes edits: when a submission is edited, the new form data holds only the posted fields, so a hidden field's stored value is dropped unless `submission_clean` sets it again on every edit. The title is the exception: a hidden title keeps its stored value, unless `submission_clean` changes it. See `hypha_auto_title` in [hypha-plugins](https://github.com/HyphaApp/hypha-plugins) for a plugin that uses both.

## URL ordering

URLs contributed through the DJP `urlpatterns()` hook are added to the root urlconf **after** Hypha's own routes but **before** Wagtail's page-serving catch-all (`path("", include(wagtail_urls))`). This means:

- A plugin **cannot** shadow a core Hypha URL (e.g. `apply/`, `admin/`, `account/`) — core routes are matched first.
- A plugin URL **is** reachable even when it is slug-shaped (e.g. `account/country/`). Wagtail's catch-all would otherwise match any such path and return a 404 (*"The current path … matched the last one."*), so plugin URLs are deliberately placed ahead of it.
- A plugin URL takes precedence over a Wagtail page at the same path.

Prefer the `urlpatterns()` hook for adding routes. Only manipulate the root urlconf directly (e.g. from `AppConfig.ready()`) if you need finer control than the hook provides.

## Developing a plugin

Hypha is not an installable package, so plugins are developed and tested inside a Hypha checkout. The `plugins/` directory is git ignored by Hypha and meant for plugin checkouts, e.g. the [hypha-plugins](https://github.com/HyphaApp/hypha-plugins) repo:

```bash
git clone git@github.com:HyphaApp/hypha-plugins.git plugins/hypha-plugins
uv pip install -e plugins/hypha-plugins/hypha_translate
```

Run a plugin's tests from the Hypha root, so Hypha's pytest settings and `conftest.py` are used:

```bash
uv run pytest plugins/hypha-plugins/hypha_translate
```

`uv sync` removes packages that are not in Hypha's lock file, including plugins installed with `uv pip install`. Install them again after it, or use `uv sync --inexact`. `uv run` does not remove them.
