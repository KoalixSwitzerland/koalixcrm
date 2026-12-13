# Developer commands. Needs Docker (own daemon) and network access to GitHub and
# the vulnerability database. No secrets, no compose file.

VULN_SCAN_REPO := QuantalQ/quaq-tool-001-02-ci-workflows
VULN_SCAN_IMAGES := koalixcrm_django:scan \
	koalixcrm_celery:scan \
	koalixcrm_django_test:scan \
	koalixcrm_celery_test:scan

.PHONY: vuln-scan
vuln-scan: ## scan the shipped and test images like the merge gate (ORG-BE-ADR-0015)
	docker build --pull -f docker/prod/Dockerfile.django -t koalixcrm_django:scan .
	docker build --pull -f docker/prod/Dockerfile.celery -t koalixcrm_celery:scan .
	docker build --pull -f docker/dev/Dockerfile.django -t koalixcrm_django_test:scan .
	docker build --pull -f docker/dev/Dockerfile.celery -t koalixcrm_celery_test:scan .
	@pins=$$(grep -rhoE '$(VULN_SCAN_REPO)/[^@[:space:]]+@[0-9a-f]{40}' .github/workflows | sed 's/.*@//' | sort -u); \
	count=$$(printf '%s' "$$pins" | grep -c .); \
	if [ "$$count" -ne 1 ]; then \
	  echo "vuln-scan: the workflows pin $(VULN_SCAN_REPO) at $$count SHAs, expected exactly one: $$pins" >&2; exit 2; \
	fi; \
	dir="$${XDG_CACHE_HOME:-$$HOME/.cache}/quaq-vulnerability-scan/$$pins"; \
	if [ ! -f "$$dir/scripts/vuln-scan.sh" ]; then \
	  rm -rf "$$dir" && mkdir -p "$$dir" && \
	  curl -fsSL "https://codeload.github.com/$(VULN_SCAN_REPO)/tar.gz/$$pins" | tar -xz -C "$$dir" --strip-components=1; \
	fi; \
	sh "$$dir/scripts/vuln-scan.sh" --repo . $(VULN_SCAN_IMAGES)
