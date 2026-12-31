Feature: Listing GitHub repositories
  Scenario: Listing repositories across namespaces
    Given GitHub namespaces "alpha, bravo"
    And the GitHub API returns repositories "git@github.com:alpha/app.git, git@github.com:bravo/service.git"
    When I run concordat ls for those namespaces
    Then the CLI prints the repository SSH URLs

  Scenario: Listing repositories for the active estate
    Given the GitHub API returns repositories "git@github.com:alpha/app.git"
    And an active estate records github owner "alpha"
    When I run concordat ls without specifying namespaces
    Then the CLI prints the repository SSH URLs

  Scenario: Listing enrolled repositories by language
    Given an enrolled Rust repository and an enrolled undeclared repository
    When I run concordat ls for enrolled Rust repositories by name
    Then only the Rust repository is listed
    And the undeclared repository is named on standard error with a failing status
