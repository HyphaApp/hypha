# Machine translations

Hypha has the ability to utilize [argostranslate](https://github.com/argosopentech/argos-translate) for machine translations of submitted application content. Translations run locally on the server, no application content is sent to a third party. This is disabled by default and the dependencies are not installed by default since they (including [PyTorch](https://pytorch.org/)) are large.


## Installing dependencies

The dependencies for machine translation are in the optional `translate` dependency group. With [uv](https://docs.astral.sh/uv/):

```bash
uv sync --group translate
```

or with pip:

```bash
python3 -m pip install -r requirements/translate.txt
```

Argos Translate runs its models with [CTranslate2](https://github.com/OpenNMT/CTranslate2), PyTorch is only needed by a sentence splitting library it depends on. On Linux the much smaller CPU only build of PyTorch is therefore installed, without any CUDA/GPU packages.


## Installing languages

Argostranslate handles translations via its own packages—e.g., Arabic → English translation is one package, while English → Arabic is another.

You can install/uninstall these packages using the management commands `install_languages` and `uninstall_languages`, respectively. The format for specifying a package is `<from language code>_<to language code>`. For example, to install the Arabic → English and French → English packages:

```bash
python3 manage.py install_languages ar_en fr_en
```

### Additional options

The `install_languages` command supports several options for flexibility:

- **Install all available packages:**
  ```bash
  python3 manage.py install_languages --all
  ```
  > ⚠️ This may install many packages and consume significant disk space.

- **Interactively select packages:**
  ```bash
  python3 manage.py install_languages --select
  ```
  This will present a numbered list of available language packages for you to choose from.

- **Skip confirmation prompts:**
  ```bash
  python3 manage.py install_languages ar_en --noinput
  ```
  This will install the specified packages without asking for confirmation.

You can combine these options as needed. For example, to interactively select packages and skip confirmation:

```bash
python3 manage.py install_languages --select --noinput
```

To remove packages, use `uninstall_languages` with package codes or `--all`:

```bash
python3 manage.py uninstall_languages ar_en
```

Translated answers are cached for a week, keyed on the original text, so a submission is only translated again when its answers change.

## Enabling on the system

To enable machine translations on an instance, the proper configuration variables need to be set. These can be found in the [configuration options](configuration.md#hypha-custom-settings)
