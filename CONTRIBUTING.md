# Contributing to Bambu Loop

The simplest useful contribution is a reproducible case where changing a model affects a print in an unexpected way. Try the [Pocket Control example](examples/pocket-control/) or reduce your project to a few synthetic shapes.

## Report a problem

Include your macOS, Codex CLI and Bambu Studio versions, the mode you used, steps to reproduce, and the expected and observed result. For a slicing issue, say whether you compared the same plate and preset. For a click issue, include whether the source changed after selection.

GitHub issues are public. Keep personal models, printer profiles, device identifiers, absolute paths, private viewer URLs and raw logs out of issues and commits.

## Check a change

From the repository root with uv installed, run the following checks.

```sh
uv sync --locked
uv run --locked ruff check
uv run --locked ruff format --check
uv run --locked pytest
```

Use the [integration tests](docs/verification.md) for affected workflows. Include the command, result and anything you could not verify. A passing digital check cannot establish physical fit.

- Keep the original 3MF byte-identical. Compare a new plate with its reference profile and placement.
- Invalidate old results when source or geometry changes. Keep selection coordinates tied to their original revision.
- Preserve the local boundary. A viewer click selects a point. Only an explicit request can trigger an edit or a trusted rebuild.
- Use small generated fixtures. Keep installed Studio resources and third-party checkouts out of Git.

The [plugin](plugins/bambu-loop/) pins its Python package to a published commit. For a plugin update, publish the tested core first, then update both the MCP configuration and skill launcher to the same SHA. Bump the plugin version and verify a clean install in Codex.

Keep pull requests focused and write commit messages in English.
