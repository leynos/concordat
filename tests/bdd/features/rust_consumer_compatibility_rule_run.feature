Feature: Rust consumer compatibility
  Audits whether each publicly distributed Rust library says so where a consumer
  check can read it, through the operator's CLI and without running Cargo.

  Scenario Outline: A repository's consumer declarations are audited
    Given a Rust repository that is "<shape>"
    When I audit consumer compatibility
    Then the consumer audit exits successfully
    And the consumer audit output contains "<finding>"

    Examples:
      | shape                          | finding                     |
      | a compliant single library     | compliant                   |
      | a compliant workspace          | compliant                   |
      | an application only            | compliant                   |
      | internal libraries only        | compliant                   |
      | a mixed workspace              | compliant                   |
      | covered by a live exception    | compliant                   |
      | a library that does not say    | leaves publish unset        |
      | public without rust-version    | with no rust-version        |
      | registry-bound without a table | but has no                  |
      | contradictory                  | publish = false and also    |
      | excluding without a reason     | without a reason            |
      | excepted past its date         | review date 2020-01-01 has passed |
      | excepted without an issue      | it links no issue           |
      | excepted for a missing package | has no package              |
      | holding an unreadable member   | could not be read           |
