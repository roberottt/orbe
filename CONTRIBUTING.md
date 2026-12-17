# Contributing to Orbe

Thanks for your interest! The `main` branch is protected: every change lands through a pull
request that the maintainer reviews and approves.

1. Fork the repository and create a branch from `main`.
2. Set up the project (see the README) and make your change.
3. Check that the app still starts: `.venv/bin/orbe`.
4. Open a pull request that explains what changed and why. For UI changes, add a screenshot.

UI strings are written in Spanish in the code and translated in `orbe/i18n_en.py`: if you add a
string, wrap it in `tr()` and add its English translation there.
