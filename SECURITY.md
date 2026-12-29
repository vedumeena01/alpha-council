# Security

**Report a problem:** open an issue that only asks for a private contact. Leave the details out of it. Only the `main` branch is supported.

- **Real orders.** The package holds no address for them, and a test fails if one is added. Order code accepts only Dhan's sandbox or this computer.
- **Tokens.** They come from the environment or a hidden prompt. They are not accepted on the command line, not saved, and not written to a log.
- **Dashboard.** It listens on 127.0.0.1, only answers `GET`, opens the account read-only and refuses requests under another host name. It has no login, so do not open it to a network.
- **Local files.** Accounts, records and `alpha.paper.local.json` stay on the computer and are ignored by Git.
- **Data from outside.** Prices, candles and broker answers are checked for size, type, order and age. Anything unclear blocks new orders.

Each change runs the tests, CodeQL, Bandit, pip-audit, npm audit and zizmor.
