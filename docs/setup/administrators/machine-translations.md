# Machine translations

Machine translation of submissions is available as the `hypha_translate` plugin, using [Argos Translate](https://github.com/argosopentech/argos-translate). Translations run locally on the server, no application content is sent to a third party.

Install it with:

```bash
uv sync --group translate
```

or

```bash
python3 -m pip install -r requirements/translate.txt
```

See [`plugins/hypha_translate/README.md`](https://github.com/HyphaApp/hypha/blob/main/plugins/hypha_translate/README.md) for how to install language packages and more.

Earlier versions of Hypha used the `APPLICATION_TRANSLATIONS_ENABLED` setting. It is no longer used, the feature is enabled when the plugin is installed.
