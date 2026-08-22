# Phase 7C.1 Parse Failure Audit

This audit reproduces graph-side source loading and `ast.parse` without modifying source files.

- Failure occurrences: 128
- Affected tasks: 11
- Unique `(repo, file_path)` failures: 26
- Candidate-weighted structural parse coverage: 0.999098610593
- Formal-candidate structural parse coverage: 1.000000000000
- Gold edit file intersections: 0
- Gold edit symbol intersections: 0
- Complete formal Gold intersections: 0
- Gate status: **PASS**

## Causes

- `syntax_incompatible`: 128

## Candidate Shape

- `NO_FORMAL_STRUCTURE_LOSS`: 128
