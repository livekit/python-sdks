# Contributing

Thank you for your interest in this project. Sections 1 and 2 apply to contributors without write access to this repository. Maintainers can open pull requests directly. Section 3 applies to all contributors.

## 1. Report a bug or request a feature

- For a bug, open an issue with the "Bug report" template. Give the steps to reproduce it.
- For a feature, open an issue with the "Feature request" template.
- For questions, use the [LiveKit Developer Community](https://community.livekit.io).
- Do not open a public issue for a security vulnerability. Send a report to security@livekit.io.

## 2. Before you open a pull request

A pull request (PR) must link to an issue that has the `accepted` label.

1. Search the existing issues. If no issue describes your change, open one.
2. Describe the problem and the change that you propose.
3. Wait for a maintainer to add the `accepted` label. Only maintainers add this label.
4. After the issue has the label, open the PR. Link the issue in the description, for example `Fixes #123`.

Before the issue is accepted, do not start work. An accepted issue tells you that the maintainers want the change and agree with the approach.

### 2.1. Exemptions

These PRs do not need an accepted issue:

- Typo fixes and documentation fixes with 20 changed lines or fewer. Check the related box in the PR template.
- Dependency version bumps that do not change code.

### 2.2. PRs without an accepted issue

A bot closes the PR with a link to this document. After the issue has the `accepted` label, edit the PR description and link the issue. The bot then opens the PR again.

### 2.3. CLA and AI assistance

- **Sign the CLA.** The CLA bot comments on your first PR with a link. Before you sign the CLA, maintainers do not review the PR.
- **Disclose AI assistance.** State in the PR description each AI tool that wrote or helped write the change. You must understand the code, and you must test it yourself. Maintainers close PRs that the author cannot explain.
- **Write the PR description yourself.** A short description in your own words helps more than a long generated one. It shows the maintainers what you understand about the change.

## 3. Rules for every pull request

### 3.1. Scope

- A PR solves one issue and has one concern.
- Keep refactors, formatting changes and unrelated cleanup in separate PRs.
- For a larger change (a diff of 500 lines or more), use [PR stacks](https://docs.github.com/en/pull-requests/how-tos/stacked-pull-requests).

### 3.2. Tests

- Add tests for new behavior.
- Cover the main expected behavior and the important edge cases. Do not test each possible variation.
- Write tests that a person can read easily. Prefer repeated setup code to abstractions that hide what a test does.

### 3.3. Changeset

A PR that changes a published package needs a changeset. A changeset is a small file with the package name, the bump level and a changelog line. This project releases with [verwalter](https://github.com/livekit/verwalter):

```sh
verwalter changeset
```

You can also write the file by hand. See [.changeset/README.md](.changeset/README.md) for the format, the package names and the levels. A PR that needs no release (docs, CI, tests) gets the `internal` label from a maintainer.

### 3.4. Required checks

Make sure that your change passes these commands:

```sh
make check          # format, lint, type check
pytest tests/api    # the tests of the package that you changed
```

### 3.5. PR description

- Link the issue, for example `Fixes #123`.
- Describe what the change does and why.
- Keep the description short and relevant to reviewers.
- Name the parts that need a close review.
- When you refer to a specific part of the code, include a [permalink](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/creating-a-permanent-link-to-a-code-snippet#linking-to-code) with the line number.

## 4. License

By contributing, you agree that your contributions are licensed under the same terms as this project. See the [LICENSE](LICENSE) file.
