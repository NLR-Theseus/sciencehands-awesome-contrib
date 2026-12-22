# Contributing to sciencehands-awesome-contrib

Thank you for your interest in contributing to sciencehands-awesome-contrib,
a community repository for contributing Skills, MCP servers, and more
for customizing ScienceHands agent teams.

This project is developed by researchers at the National Laboratory of the
Rockies (NLR), Pacific Northwest National Laboratory and collaborating
institutions. Contributions from the community are welcome.
We cannot promise that we will be able to accept every contribution.

## Code of Conduct

This project and everyone participating in it is governed by our
[Code of Conduct](./CODE_OF_CONDUCT.md). By participating, you are expected to
uphold this code.

## How Changes Reach This Repository

Community-contributed agent teams and customizations for ScienceHands are developed and shared in this repository. 
Maintainers and outside contributors use the same flow: open an issue or pull request here, and an
accepted pull request is merged here after review. Releases are tags on `main`.

## How to Contribute

### Reporting Bugs

Before creating a bug report, please search existing issues; the problem may
already be known. When filing a new report, use the
[bug report template](.github/ISSUE_TEMPLATE/bug_report.md) and include as much detail as possible:

- A clear and descriptive title
- The exact steps that reproduce the problem
- What you observed, and what you expected instead
- Your environment: OS, Python version, ScienceHands revision, agent-server
  image tag, LLM model, and GitHub host (github.com or GitHub Enterprise Server)
- The output of `sciencehands doctor`
- Logs or tracebacks, with credentials, private repository content and
  internal hostnames redacted

**Do not report security vulnerabilities or exposed secrets as issues.** Follow
[SECURITY.md](./SECURITY.md) instead.

### Suggesting Enhancements

Use the [feature request template](.github/ISSUE_TEMPLATE/feature_request.md).
Describe the current behavior, the proposed behavior, and why the change would
be useful. If it touches anything listed under *Compatibility* below, say so.

### Pull Requests

Open or reference an issue first for anything beyond a small fix. Keep each
pull request to one topic: don't combine cleanup with a behavior change.

Use the [pull request template](.github/pull_request_template.md), which asks
you to describe:

- the user-visible behavior;
- compatibility risks and how existing deployments migrate;
- tests run, and tests intentionally skipped (with the reason);
- any new dependency, with its license;
- documentation changes; and
- whether AI tools were primarily used to produce the change.

Keep commits reviewable, and do not rewrite another contributor's work without
coordinating with them first.

## What Not to Commit

Do not add secrets, GitHub App private keys, LLM or gateway keys, personal
data, private repository content, internal hostnames, home-directory paths, or
third-party code without its license. See [SECURITY.md](./SECURITY.md) for the
full policy and what to do if a secret is committed. Use placeholders such as
`OWNER/REPO` and `/path/to/...` in docs and examples.


## Development Setup

1. Fork and clone this repository:

   ```bash
   git clone https://github.com/<your-username>/sciencehands-awesome-contrib.git
   cd sciencehands-awesome-contrib
   ```

2. Create a branch: `git checkout -b my-change`

3. Set up Python and the test dependencies:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install pytest PyYAML
   ```

   The full suite also needs the OpenHands SDK; use a compatible ScienceHands
   Python environment for that dependency.

4. Make your changes and add tests.
5. Run the checks below.
6. Push and open a pull request.

## Development Checks

Run the test suite and skill validators from the repository root:

```bash
python -m pytest -q tests
python scripts/check_skill_loading.py
python scripts/check_skill_triggers.py
```

These checks are local and need no credentials or ScienceHands runtime. The
MNIST HPC integration test is opt-in: setting `RUN_HPC_MNIST=1` spends LLM
tokens and NERSC GPU time; see its test setup before running it.

## Style Guidelines

### Python

- Follow [PEP 8](https://peps.python.org/pep-0008/) and match the conventions
  of the surrounding code.
- Use type hints where they clarify intent.
- Document public functions, classes and modules.

### Commit Messages

- Imperative mood ("Add feature", not "Added feature")
- First line 72 characters or fewer
- Reference issues and pull requests after the first line

### Documentation

- Markdown, kept current with the code.
- New pages go under `docs/`.
- Link to source files by their GitHub URL, not by a relative path out of
  `docs/`.

## Guidelines for AI/LLM-Assisted Contributions

- **Remain accountable for all your outputs and decisions.** Individuals
  remain fully responsible and accountable for the accuracy, quality,
  appropriateness, and consequences of their work. Use of AI does not transfer
  this responsibility to the AI model, agent, or other tool.
- **Understand your work.** Regardless of how code or a pull request was
  produced, authors must understand every change they propose. Review
  generated code line by line; it is your responsibility to ensure that it is
  correct and that it does not breach copyright. Test and validate
  AI-assisted code at a level appropriate to its impact, and make sure it is
  secure, maintainable, appropriately scoped and documented.
- **Disclose AI-generated or AI-assisted work.** If AI/LLM tools were
  primarily used to generate code or other content, say so in the pull
  request.
- **Use of AI to review pull requests.** Every pull request must be reviewed
  by a human, who is accountable for the review. An LLM review may be used in
  addition, but must not be the only review.
- **Proprietary or personal information.** Never send proprietary or personal
  information to code generators or AI tools. This includes unpublished data,
  credentials, private repository content, and internal hostnames or paths.
- **Be transparent, assume goodwill, and share what you learn.** Be open about
  relevant AI use, engage constructively with others, and share experiences
  and lessons learned with the project.

## Questions?

Open an issue with the `question` label.

Thank you for contributing!
