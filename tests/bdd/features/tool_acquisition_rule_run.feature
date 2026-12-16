Feature: Tool acquisition rule run
  Auditing a local checkout against the tool-acquisition rule package, through
  the command an operator actually runs. The real policy evaluates the real
  workflow documents: these scenarios exercise the whole boundary from the
  checkout on disk to the rendered table.

  Scenario: a checkout that installs prebuilt tools is clean
    Given a workflow that installs Merman through install-nixie
    When I audit the checkout for tool acquisition
    Then the audit exit status is 0
    And the audit table reports zero findings

  Scenario: a source build of merman-cli is advisory and names install-nixie
    Given a workflow that runs cargo install merman-cli
    When I audit the checkout for tool acquisition
    Then the audit exit status is 0
    And the audit output reports "TA-001" "install-nixie"

  Scenario: an indented, chained install of another tool names install-tool
    Given a workflow that chains cargo install cargo-nextest under a conditional
    When I audit the checkout for tool acquisition
    Then the audit output reports "TA-001" "install-tool"

  Scenario: the repository's own crate is not a consumed tool
    Given a workflow that runs cargo install with a path from the checkout
    When I audit the checkout for tool acquisition
    Then the audit table reports zero findings

  Scenario: a Makefile recipe that installs mdtablefix names install-mdtablefix
    Given a Makefile whose recipe runs cargo install mdtablefix
    When I audit the checkout for tool acquisition
    Then the audit output reports "TA-001" "install-mdtablefix"

  Scenario: a handwritten cargo binstall of merman-cli names install-nixie
    Given a workflow that runs cargo binstall merman-cli
    When I audit the checkout for tool acquisition
    Then the audit output reports "TA-001" "install-nixie"

  Scenario: cargo-binstall installed by a third-party action names install-binstall
    Given a workflow that installs cargo-binstall through taiki-e/install-action
    When I audit the checkout for tool acquisition
    Then the audit output reports "TA-004" "install-binstall"

  Scenario: Mermaid CLI beside install-nixie blocks and names the Merman route
    Given a workflow that installs Mermaid CLI beside install-nixie
    When I audit the checkout for tool acquisition
    Then the audit exit status is 1
    And the audit output reports "TA-005" "nixie --renderer merman"

  Scenario: a Merman-only diagram gate with an unrelated browser test is clean
    Given a workflow that validates diagrams with Merman and tests with Puppeteer
    When I audit the checkout for tool acquisition
    Then the audit exit status is 0
    And the audit table reports zero findings

  Scenario: a Whitaker tool is left to the Whitaker rule
    Given a workflow that runs cargo install cargo-dylint
    When I audit the checkout for tool acquisition
    Then the audit table reports zero findings

  Scenario: a workflow that is not valid YAML is indeterminate
    Given a workflow that is not valid YAML
    When I audit the checkout for tool acquisition
    Then the audit output reports "TA-001" "could not be read"
