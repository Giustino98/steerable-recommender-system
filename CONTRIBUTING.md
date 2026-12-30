# Contributing to Steerable Cinema

Start with the [local setup](README.md#run-locally) and the [developer guide](docs/architecture.md).
Open a focused pull request against `main`. Describe the behavior you changed and how to reproduce it. For widget changes, check both narrow and wide layouts with synthetic films.

## Before opening a pull request

- Run `make check` for Ruff, mypy and Python tests against a disposable database. Use `make lint` for lint and formatting checks alone.
- Run `make test-widget` for the widget interactions in an isolated Node container.
- Run `make up smoke` for an MCP round trip. No catalog token is required for these checks.
- Use synthetic fixtures. Keep credentials, personal chat logs, traces and database exports out of commits, screenshots and issues.

Only publishing a stable [release](docs/deployment.md#release-to-production) requests a deploy.

## Maintainers

The [main protection preset](.github/protect-main.json) requires a pull request, an up-to-date branch, a passing `verify` check and resolved conversations. It blocks force pushes and deletion, including for admins. It allows a solo maintainer to merge their own PR without a second reviewer.

When branch protection is available, review existing rules first. The following command replaces the classic protection settings for `main` in the current GitHub repository. Committing the preset alone does not activate it.

```sh
gh api --method PUT 'repos/{owner}/{repo}/branches/main/protection' --input .github/protect-main.json
```
