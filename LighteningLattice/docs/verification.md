# Original release verification

The release tested geometry and the Fusion API adapter offline. Native Fusion sketch solving and solid cutting were listed as pending.

| Release | Reported checks |
| --- | --- |
| 1.0.0 | 28 automated tests passed with standalone Python 3.12.10 and Fusion's Python 3.14.7. The SDK exposed all 88 API members checked. Eight PNG, SVG, DXF, and JSON example sets were generated. |
| 1.0.1 | Reproduced the reported invalid command ID error in the stub, switched registration IDs to underscores, and passed 30 tests. Moved settings and the smoke-test report into package-local directories. |
| 1.0.2 | Moved the panel to the Solid tab, opened the dialog on manual start, and added messages for missing designs, active sketches, and rejected dialogs. Passed 35 tests on both Python versions and verified 97 referenced SDK members. |

For native testing, add [FusionSmokeTest](../tools/FusionSmokeTest/) as a Fusion script, then follow the [acceptance checklist](acceptance.md).
