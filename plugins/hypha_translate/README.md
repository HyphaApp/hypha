# Hypha translate

A [DJP](https://djp.readthedocs.io/) plugin for [Hypha](https://github.com/HyphaApp/hypha) that adds machine translation of submissions, using [Argos Translate](https://github.com/argosopentech/argos-translate).

Staff (and finance/contracting users) get a "Translate" button among the submission actions. It translates the free text answers (title, single and multi line text and rich text fields) of a submission for display only, nothing is saved. Translations run locally on the server, no application content is sent to a third party.

Translated answers are cached for a week, keyed on the original text, so a submission is only translated again when its answers change.

## Installing

The plugin is registered through the `djp` entry point, installing it is all that is needed to enable it.

From a Hypha checkout with [uv](https://docs.astral.sh/uv/):

```bash
uv sync --group translate
```

or with pip:

```bash
python3 -m pip install -r requirements/translate.txt
```

Argos Translate runs its models with [CTranslate2](https://github.com/OpenNMT/CTranslate2), PyTorch is only needed by a sentence splitting library (stanza) it depends on. The CPU only build of PyTorch is therefore all that is needed. Hypha's `translate` dependency group and `requirements/translate.txt` use the PyTorch CPU index on Linux.

If you install this plugin in some other way, make sure to do the same, e.g. `pip install --extra-index-url https://download.pytorch.org/whl/cpu ./plugins/hypha_translate`. Otherwise you get the full CUDA build of PyTorch, several GB of extra packages.

## Installing languages

Argos Translate handles translations via its own packages, e.g. Arabic → English is one package and English → Arabic is another.

Install and uninstall these packages with the management commands `install_languages` and `uninstall_languages`. Packages are specified as `<from language code>_<to language code>`. For example, to install the Arabic → English and French → English packages:

```bash
python3 manage.py install_languages ar_en fr_en
```

Other options:

- `--all` installs all available packages (uses a lot of disk space).
- `--select` presents a numbered list of available packages to choose from.
- `--noinput` skips the confirmation prompt.

To remove packages, use `uninstall_languages` with package codes or `--all`:

```bash
python3 manage.py uninstall_languages ar_en
```

## Hypha extension points used

- `{% hook "submission_admin_actions" %}`: the "Translate" button.
- `{% hook "submission_answers_before" %}`: the loading indicator, and loading the translation for URLs like `?fl=ar&tl=en`.
- The answers are in the `#rendered-answers` element, which the plugin replaces with the translated version.

## Running the tests

From the Hypha checkout, with the `translate` group installed:

```bash
uv run pytest plugins/hypha_translate
```
