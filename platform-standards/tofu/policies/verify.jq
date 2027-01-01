# Conftest emits one entry per assertion. A successful empty run is insufficient.
[.[] | select(.successes > 0) | .filename | split("/")[-1]] as $files
| ["branch_test.rego", "repository_test.rego", "team_test.rego"]
| map(. as $name | {suite: ., passed: ([$files[] | select(. == $name)] | length)})
| if all(.passed > 0) then . else error("missing OpenTofu assertions: \(.)") end
