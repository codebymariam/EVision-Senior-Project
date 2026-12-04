# Public-edition verification

Verified on 5 December 2026 using Python 3.12 in a fresh, isolated environment.

## Automated tests

`python -m pytest -q`: **340 passed, 113 skipped**, plus 5 passing subtests. No failures. Skips cover PostgreSQL-dependent tests and a private research freeze artifact absent from this edition. Existing framework deprecation warnings remain.

The public suite excludes tests tied to private campus files. The complete submission's historical 537-test result does not describe this reduced distribution.

FastAPI is pinned to 0.115.14 because the latest unbounded installation produced an OpenTelemetry compatibility error in this environment. The pinned version passed the public suite.

## Distribution checks

- Campus source files, derived records, private research outputs and measured inventory profiles excluded.
- Seventeen known campus meter/serial identifiers checked against distributable text files; no matches.
- Token/private-key patterns, runtime files, student IDs and machine-specific paths checked.
- Report redactions applied to PDF content and images, not painted over with recoverable text underneath. The public PDF was reopened, text-checked and rendered for visual inspection.
- The captioned walkthrough is included; sampled footage shows the Mall workspace, with the password masked on the sign-in screen. The video contains no audio track.
- Shell launchers pass `bash -n` syntax checks.

## iPad build

Xcode simulator Debug build completed successfully with code signing disabled. This verifies compilation, not a new interactive walkthrough or a physical-device installation.

## Scope

PostgreSQL integration tests were not run against a live server, and physical chargers were not commissioned as part of this public-package verification. Original local submission files were preserved.
