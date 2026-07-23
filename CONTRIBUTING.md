# Contributing to LuminAI

Thanks for your interest in improving LuminAI. This project is developed at
the AI+HPB Lab at Prairie View A&M University for research on agentic AI in
building performance simulation. Contributions from architects, engineers,
building scientists, and software developers are welcome.

## Ways to contribute

- **Report bugs**: open an issue with steps to reproduce, the input you used
  (text description or sketch), and the resulting parse or error.
- **Suggest features**: open an issue describing the use case first, so we
  can discuss scope before implementation.
- **Submit code**: fork, branch, and open a pull request. Small focused PRs
  are easier to review than large ones.
- **Improve documentation**: fixes to `README.md`, `INSTALL.md`, or inline
  docstrings are always welcome.

## Development setup

Follow the standard install in `INSTALL.md`. For local development you can
skip installing Radiance system-wide and instead point `PATH` at the build
directory.

## Pull request checklist

- [ ] Runs `python app.py` without errors on a fresh Ubuntu install
- [ ] Does not commit any API keys, secrets, or personal identifiers
- [ ] Includes a brief description of what changed and why
- [ ] Tests exercise any new geometry-engine logic or Claude prompt paths
- [ ] Updates `README.md` or `INSTALL.md` if the change affects setup or usage

## Code style

- Python: PEP 8, 4-space indent, snake_case for functions and variables
- JavaScript: 2-space indent, camelCase, no unused imports
- CSS: existing dark-navy + amber theme; extend variables rather than
  hardcoding new colors

## Reporting security issues

Do not open a public issue for security problems. Email `ralabib@pvamu.edu`
directly with details.

## Code of conduct

Be respectful. This is a research project intended to help students and
practitioners; keep interactions constructive and academic in tone.
