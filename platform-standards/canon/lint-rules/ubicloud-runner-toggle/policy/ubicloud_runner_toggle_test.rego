package canon.lint_rules.ubicloud_runner_toggle

import rego.v1

test_toggle if safe(data.fixtures.guarded)

test_bare if not safe(data.fixtures.runner)

test_wrong_envelope if {
	results := deny with input as {}
	count(results) == 1
}
