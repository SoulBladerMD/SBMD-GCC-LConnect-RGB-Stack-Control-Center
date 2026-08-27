# Contributing

Thanks for helping improve the bridge. Bug fixes, new verified effect mappings,
device compatibility reports, tests, translations, and UI improvements are
welcome.

## Development setup

1. Install Python 3.11 or newer on Windows.
2. Clone the repository.
3. Run `python -m unittest discover -s tests -v`.
4. Start the UI with `30-Open-Control-Center.cmd` for manual validation.

The core bridge uses the Python standard library. `cuesdk` is optional and is
needed only for the separate iCUE probe.

## Pull requests

- Keep changes focused and add tests for protocol or routing changes.
- Preserve L-Connect fan/PWM control and vendor-managed LCD behavior.
- Do not commit `config.json`, `startup-config.json`, logs, captures, vendor
  binaries, real MAC addresses, USB serials, credentials, or personal paths.
- Redact diagnostic fixtures and use locally administered example MAC addresses
  such as `02:00:00:00:00:01`.
- Update both `README.md` and `README_BG.md` for user-visible behavior.

Contributions are accepted under GNU GPL version 3 only. By submitting a pull
request, you confirm that you have the right to contribute the code under that
license.

