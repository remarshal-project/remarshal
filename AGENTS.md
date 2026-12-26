# Repository guide for AI agents

## What this is

Remarshal converts between CBOR, JSON, MessagePack, TOML, and YAML, produces Python literals, and applies Starlark transformations between decoding and encoding.
It is a mature, widely used Python application whose CLI follows semantic versioning.

**Read the relevant parts of `README.md` before making changes.**
It documents conversion rules, limitations, options, Starlark semantics, versioning, and examples.
In particular, conversion is lossless by default: comments and formatting may change, but data should survive a round trip.
If the target cannot represent a value, fail with a clear error.
Only explicit options such as `-k`/`--stringify` enable the documented lossy behavior.
Do not silently stringify, coerce, discard, normalize, or wrap data to make conversion succeed.

Preserve the CLI, including short `format2format` commands, hidden option aliases, and no-op compatibility flags.
Avoid unnecessary changes to exported Python names even though the Python API may change between minor releases.
Dropping an old Python version does not require a major-version bump.

## Toolchain

Python 3.12 or later is required.
The project uses uv, Poe the Poet, Ruff, Pyright, codespell, pytest, and tox.

```shell
uv sync --all-extras
uv tool install poethepoet
poe check
poe test
uv tool install tox --with tox-uv
tox
```

`poe check` runs Ruff formatting, codespell, Ruff linting, and Pyright over `scripts/`, `src/`, and `tests/`.
It **rewrites** files with `ruff format`; inspect the resulting diff.
Try the CLI directly, for example with `uv run python -m remarshal --help`.

See `pyproject.toml` for individual task commands and tool configuration.
Tox targets Python 3.12 through 3.15 and skips missing interpreters; report which environments actually ran.
CI tests on Linux, macOS, Windows, FreeBSD, NetBSD, and OpenBSD; keep file, path, and stream behavior portable.

## Layout

Under `src/remarshal/`:

- `main.py`: CLI parsing, format inference, `format_options()`, the conversion pipeline, and error handling.
- `codec.py` and `codecs/`: `Decoder`/`Encoder` interfaces, registries, and per-format implementations.
  Importing `codecs` registers the built-ins; do not add parallel dispatch.
- `document.py`: the document model, traversal, special-key handling, YAML tags, and `--max-values`.
- `options.py`: defaults and frozen per-format option dataclasses.
- `starlark_transform.py`: conversion between documents and the sandboxed Starlark interpreter.

Elsewhere in the repository:

- `tests/test_remarshal.py` and `tests/test_starlark.py`: conversion, CLI, resource-limit, error, and Starlark tests.
  Adjacent files are conversion fixtures; root example documents are shared by tests and documentation.
- `completions/`: maintained Bash and fish completions.
- `scripts/tasks.py`: Poe tasks, including README usage generation.
- `pyproject.toml`: package scripts, dependencies, tooling, and tox configuration.
- `RELEASE.md`: pending user-facing release notes.

## Commit messages

Use `type(scope): lowercase imperative subject`, such as `fix(cli): preserve the output on conversion failure`.
Common scopes include `cli`, `main`, `yaml`, `json`, `starlark`, `test`, and `readme`; use `*` for cross-cutting changes.
Mark breaking changes explicitly with `!`.
Use the body for details and compatibility reasoning, with backticks around commands, options, filenames, and identifiers.
Link an accepted issue in the body when applicable.
Do not bump the package version in an ordinary fix.

## Style and tests

- Follow existing typing, dataclass, exception, and import patterns, remaining compatible with Python 3.12.
- One sentence per line in Markdown.
  Backtick options, filenames, commands, and identifiers in prose.
- Use the existing Ruff configuration rather than adding blanket suppressions.
- Default to no comments except for non-obvious format or compatibility constraints.
- Keep file I/O binary and UTF-8 based, independently of platform text encoding and newlines.
- Expected operational failures should become `Error: ...` on stderr and status 1; argparse errors use status 2.
  Reserve tracebacks for `--verbose` and avoid new printing in library code.
- Keep changes focused: no unrelated refactoring, fixture churn, reformatting, or fixes.
- Each behavior change ships with a test exercising the new path.
  Test both successful and failing cases, including the actual target format.
- Demonstrate that each new regression test fails for the intended reason against pre-fix code and passes with the fix.
  Use an isolated checkout or another safe method that preserves existing changes; report this verification in the response.
  If you cannot verify the comparison, say so explicitly rather than claiming the test failed without the fix.
- Exercise the public `remarshal()` pipeline or `_parse_command_line()` as appropriate, not only a new helper.
- Reuse `convert_and_read` and `tmp_path`; do not leave test artifacts in the repository.
- Understand dependency-driven fixture changes before accepting them.
  Never rewrite existing tests merely to bless unintended output changes.
- Run the full pytest suite before finishing and tox when practical.
  Report which checks actually ran.

## Carrying changes through

For a CLI option, trace the complete wiring before changing files.
An encoder option normally flows through `_parse_command_line()` → `main()` → `format_options()` → the relevant dataclass and codec.
A pipeline option flows through `main()` → `remarshal()` or a transform builder and need not touch `options.py`.
Update all applicable places, including tests, both completion files, README prose, and `RELEASE.md` for user-visible changes.
Include at least one test that exercises the CLI wiring through to the observable result: separate parser and `remarshal()` tests can pass even when `main()` drops the option.
After changing help, regenerate its embedded copy:

```shell
poe update-readme
```

Adding a format also affects codec registration, format lists, `argv[0]` aliases, extension inference, console scripts, fixtures, and both conversion directions.
Discuss new formats before implementing them; open enhancement issues are not approval for a particular design.
Update `uv.lock` through uv when dependencies change, without unrelated lockfile churn.
For Starlark changes, update its tests and relevant README sections.

## Sharp edges

- **Type handling:** `bool` subclasses `int`, and `datetime.datetime` subclasses `datetime.date`.
  Order checks accordingly and test exact behavior.
  JSON and TOML have different lossless key/value requirements; read the README section “Lossless by default; lossy must be enabled,” then the relevant codec and tests for details.
- **YAML:** bare `yaml` means YAML 1.2.
  Do not alter valid 1.2 scalars for YAML 1.1 readers.
  Keep `ruamel.yaml.YAML(..., pure=True)` because its C and pure-Python implementations have historically differed.
  Preserve the documented tag-envelope heuristic and alias behavior.
- **Resource limits:** count containers as well as scalars, including empty containers; the top-level document does not count.
  Recheck after transforms, which can amplify input.
  Do not add filesystem, network, subprocess, or unrestricted native-object access to Starlark.
- **Files and streams:** finish reading, transforming, and encoding before opening the output.
  Opening earlier truncates existing files on failure and can destroy same-file input.
  Do not close standard output.
- **Compatibility:** short commands infer formats from `argv[0]` and suppress normal format options.
  Do not remove them or legacy flags as cleanup.
  A boolean compatibility flag still needs `action="store_true"` or it consumes the next argument.
- **Help:** `ColorHelpFormatter` intentionally keeps output consistent across Python versions.
  Preserve `NO_COLOR` behavior and the generated README's 80-column wrapping.

Ask before designing user-visible changes with several defensible answers, especially changes to formats, commands, defaults, output, errors, strictness, resource limits, or serializer dependencies.
Internal behavior-preserving refactoring does not require this discussion.

## Attribution requirements

Every AI-assisted commit must identify the model and tool (harness) in an `Assisted-by` footer:

```none
Assisted-by: [model name] via [tool name]
```

Example: `Assisted-by: Claude Opus 4.7 via Claude Code`.
Use actual model identifiers when known, and list every model that materially contributed.
Do not guess missing identifiers: flag them for the committer to resolve.
If you are not making the commit, pass all known attribution metadata to the person or agent who is.
The footer must be commit messages, not only the pull-request description or final summary.
Do not make the model the human author or add this footer to work done without AI assistance.
