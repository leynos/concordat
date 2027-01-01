# Ubicloud runner toggle

UR-001 checks the runner labels in workflow jobs and the `runner` input of
reusable workflow calls. The check also follows a referenced matrix property,
written with dots or brackets; a guarded selector may take its other arm from
the matrix. An unreadable workflow is indeterminate. A private repository
follows the same rule as a public one. A hosted job needs no toggle.

```yaml
runs-on: >-
  ${{ (github.event.pull_request.head.repo.fork ||
       github.actor == 'dependabot[bot]' ||
       vars.UBICLOUD_RUNNERS == 'off') &&
      'ubuntu-latest' || 'ubicloud-standard-2' }}
```

Use the toggle alone when there is no other guard. In a compound guard, wrap
the whole guard in parentheses and make the toggle one of its `||`
alternatives, in any position; an unset variable reads as empty, so order
changes nothing. Other alternatives may use `&&`. A toggle joined to another
term with `&&`, negated, or compared with anything but `'off'` does not decide,
and fails, as does a Ubicloud label in the "off" arm. The reader needs a
literal hosted label and a literal Ubicloud label. It does not execute
expressions, query repository variables, or decide which jobs ought to use
Ubicloud. A job skipped while the variable is off
(`if: vars.UBICLOUD_RUNNERS != 'off'`, alone or joined with `&&`) also obeys
the switch. Runtime-generated labels without a literal Ubicloud name are
outside its scope. Findings are warnings while enrolled repositories adopt the
toggle.
