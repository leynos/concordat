# Ubicloud runner toggle

UR-001 checks the runner labels in workflow jobs and the `runner` input of
reusable workflow calls. The check also follows a referenced matrix axis. An
unreadable workflow is indeterminate. A private repository follows the same
rule as a public one. A hosted job needs no toggle.

```yaml
runs-on: >-
  ${{ (github.event.pull_request.head.repo.fork ||
       github.actor == 'dependabot[bot]' ||
       vars.UBICLOUD_RUNNERS == 'off') &&
      'ubuntu-latest' || 'ubicloud-standard-2' }}
```

Use the toggle alone when there is no other guard. In a compound condition put
the GitHub event checks first so they can short-circuit the variable lookup.
The reader recognises a disjunction of GitHub field checks followed by the
toggle, with a literal hosted label and a literal Ubicloud label. It does not
execute expressions, query repository variables, or decide which jobs ought to
use Ubicloud. Runtime-generated labels without a literal Ubicloud name are
outside its scope.
