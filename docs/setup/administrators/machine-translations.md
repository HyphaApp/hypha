# Machine translations

Machine translation of submissions is available as the `hypha_translate` plugin in [hypha-plugins](https://github.com/HyphaApp/hypha-plugins), using [Argos Translate](https://github.com/argosopentech/argos-translate). Translations run locally on the server, no application content is sent to a third party.

Install it into Hypha's Python environment, e.g. by adding this to your deployment's requirements file:

```
--extra-index-url https://download.pytorch.org/whl/cpu
hypha-translate @ git+https://github.com/HyphaApp/hypha-plugins@hypha_translate-v1.0.0#subdirectory=hypha_translate
```

The PyTorch CPU index avoids installing the several GB larger CUDA build of PyTorch, which is not needed.

See the [hypha_translate README](https://github.com/HyphaApp/hypha-plugins/blob/main/hypha_translate/README.md) for installing with uv, installing language packages and more.

Earlier versions of Hypha had this feature built in, enabled with the `APPLICATION_TRANSLATIONS_ENABLED` setting. That setting is no longer used, the feature is enabled when the plugin is installed.
