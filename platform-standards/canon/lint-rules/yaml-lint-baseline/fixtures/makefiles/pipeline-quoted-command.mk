YAMLLINT ?= yamllint
ACTIONLINT ?= actionlint
.PHONY: lint yamllint actionlint

lint: yamllint actionlint

yamllint:
	: 'example; git ls-files -z "*.yml" "*.yaml" | xargs -0 -r yamllint --strict -- && echo done'

actionlint:
	$(ACTIONLINT)
