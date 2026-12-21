YAMLLINT ?= yamllint
ACTIONLINT ?= actionlint
.PHONY: lint yamllint actionlint

lint: yamllint actionlint

yamllint:
	@tmp=$$(mktemp) || exit 1 git ls-files -z '*.yml' '*.yaml' >"$$tmp" && xargs -0 -r $(YAMLLINT) --strict -- <"$$tmp"

actionlint:
	$(ACTIONLINT)