# Testing

Run python -m unittest discover -s tests -v from the Sc0rDev folder. Tests exercise endpoint validation, path traversal and reserved names, scoped replacements, anchor mismatches, and static syntax checks. The live Studio example uses the committed Studio test suite as a baseline and then checks a generated documentation patch. Benchmarks do not merge or publish.

The runner validates changed Python with ast.parse and JSON with parsing. For isolated Studio unit tests, it executes checked code only in the configured Docker runner after a live probe. Lint, type, build and browser execution of generated code require a separately supported isolated check. Unrecognized validation names stop the task. Validation output is saved locally.
