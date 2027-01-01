# Transient scope lifecycle (TS-001)

Run the read-only survey from a Concordat checkout with
`concordat artefact rule run transient-scope-lifecycle --repo /path/to/project`.
Warning findings locate the launcher. A missing collector, incompatible
`--wait` or masked status needs attention. Review indeterminate findings before
adopting any automatic change. This package makes no edits.

## Choose a lifetime

Use [automatic collection](examples/automatic.sh) when a launcher status, scope
name and persistent log suffice. Call the script with Bash and the payload as
arguments. Archive the named log before clearing temporary files. Restrict log
access and retention to the needs of the investigation.

Use the [deferred probe](examples/deferred.sh) only to test a real timeout. The
probe verifies the live load state and result, then resets that exact unit on
exit even after an assertion fails. An already unloaded unit cannot prove a
timeout. A launcher status cannot establish the manager's result. Do not run a
manager-wide reset. Neither example requires a live manager during the
regression tests.

## Evidence limits

The audit recognizes reviewed whole-script digests. A changed script requires
review of the complete control flow and another digest after testing. A dynamic
command name, external reusable workflow or programmatic launcher can escape
this survey. Extend the sensor with language-specific argument and cleanup
facts before enforcing those surfaces. The survey cannot verify that an
external log archive persisted or that an abrupt host loss ran a trap.
