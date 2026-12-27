# Known issues

- 0.1 proposes existing-file replacements only; new files, dependency updates and validation-system edits are outside automated scope.
- No OS sandbox for running generated code is configured. Approval is supported for Markdown proposals only. Command execution defaults to disabled and trusted baseline support initially covers Studio unittest.
- Overnight uses the same sequential CLI with different limits. Scheduled queue orchestration, automatic commits and branch creation are not part of the prototype.
- Cancellation is cooperative between requests unless the process is interrupted; model calls have a configured timeout. VRAM can be unavailable from the Windows counter. Capacity gating then uses the remaining measurements and model-size limits.
- Broad static context search is lexical, with size and file-count limits. It cannot guarantee identifying every relevant source file.
