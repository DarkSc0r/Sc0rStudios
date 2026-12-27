# Testing

Run python -m unittest discover -s tests -v from the Sc0rDev folder. Tests exercise endpoint validation, path traversal and reserved names, scoped replacements, anchor mismatches, and static syntax checks. The live Studio example uses the committed Studio test suite as a baseline and then checks a generated documentation patch. Benchmarks do not merge or publish.

The runner validates changed Python with ast.parse and JSON with parsing. It never launches changed code. lint/type/build/integration execution of generated code requires an independently provisioned isolated runner. Unrecognized validation names stop the task. Validation output is saved locally.
