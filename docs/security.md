# Security notes

WebAgent Dock is not an operating-system sandbox. It is a local convenience
bridge for a user who is present and deliberately starts a session.

The selected AI service receives the workspace brief and any file contents or
command output returned through the bridge. Treat that as sharing data with the
service. Do not select a workspace that contains secrets, private archives or
credentials unless that exposure is acceptable.

Workspace confinement is the default: file actions and command working
directories must remain under the selected root. WebAgent Dock rejects the home
directory, system directories and volumes as roots. `allow_shell` and
`allow_outside_project` are explicit escape hatches; use them only after
reviewing the exact request.

The `.bridge/` audit trail can contain filenames, command output and results.
It is ignored by Git but should still be treated as sensitive local data.

Web UI automation is inherently brittle. A provider selector that no longer
matches may fail safely, but a selector change should always be tested with a
real session before being marked verified.
