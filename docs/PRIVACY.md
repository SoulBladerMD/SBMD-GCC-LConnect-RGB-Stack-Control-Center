# Privacy and diagnostic data

The bridge operates locally. Its configured service URL defaults to
`http://127.0.0.1:11021/`, and it does not require an online account or telemetry
service.

Local runtime data may contain:

- L-Wireless group MAC addresses;
- local executable and installation paths;
- GCC lighting state;
- process names and startup timing;
- L-Connect controller identifiers in logs.

Runtime configuration is stored beside the application. Bridge and startup logs
are stored under `%LOCALAPPDATA%\SBMD-GCC-LConnect-Bridge`.

Before posting diagnostics publicly, replace MAC addresses, USB/HID serials,
user-profile paths, account names, tokens, and unrelated vendor-log content.
The repository's issue form reminds reporters to redact these values.

