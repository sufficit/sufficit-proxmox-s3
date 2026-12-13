# SPDX-License-Identifier: MIT-0
VERSION := $(shell /usr/bin/python3 -I bin/sufficit-s3-manage --version)
PACKAGE := sufficit-proxmox-s3
DEB := dist/$(PACKAGE)_$(VERSION)_all.deb
PYTHON ?= python3
BUILD_PYTHON ?= /usr/bin/python3
ifndef SOURCE_DATE_EPOCH
SOURCE_DATE_EPOCH := $(shell date -u +%s)
endif
export SOURCE_DATE_EPOCH

.PHONY: all test deb release
all: deb

test:
	$(PYTHON) -B tests/run.py
	$(PYTHON) -B tests/maintenance.py
	$(PYTHON) -B tests/providers.py
	$(PYTHON) -B tests/google_oauth.py

deb:
	@set -eu; umask 022; stage=$$(mktemp -d); trap 'rm -rf "$$stage"' EXIT; \
	install -Dm644 lib/PVE/Storage/Custom/SufficitS3Plugin.pm "$$stage/usr/share/perl5/PVE/Storage/Custom/SufficitS3Plugin.pm"; \
	sdk="$$stage/usr/lib/sufficit-s3/sdk"; \
	$(BUILD_PYTHON) -m pip --isolated --disable-pip-version-check install --quiet --no-compile \
	    --require-hashes --only-binary=:all: --target "$$sdk" -r debian/runtime.lock; \
	chmod -R u+rwX,go+rX,go-w "$$sdk"; \
	install -Dm644 lib/gcs_oauth.py "$$stage/usr/lib/sufficit-s3/gcs_oauth.py"; \
	install -Dm755 bin/sufficit-s3 "$$stage/usr/libexec/sufficit-s3"; \
	sed -i '1s/python3 -I$$/python3 -IS/' "$$stage/usr/libexec/sufficit-s3"; \
	install -dm700 "$$stage/var/cache/sufficit-s3" "$$stage/var/cache/sufficit-s3/jobs"; \
	install -Dm755 bin/sufficit-s3-hook "$$stage/usr/libexec/sufficit-s3-hook"; \
	install -Dm755 bin/sufficit-s3-admin "$$stage/usr/libexec/sufficit-s3-admin"; \
	install -Dm644 -t "$$stage/usr/share/pve-manager/templates/default" debian/sufficit-s3-*.hbs; \
	install -Dm644 debian/cache.cron "$$stage/etc/cron.d/sufficit-proxmox-s3"; \
	install -Dm755 bin/sufficit-s3-manage "$$stage/usr/sbin/sufficit-s3-manage"; \
	install -Dm644 ui/sufficit-s3.js "$$stage/usr/share/pve-manager/js/sufficit-s3.js"; \
	install -Dm644 LICENSE "$$stage/usr/share/doc/$(PACKAGE)/copyright"; \
	install -Dm644 debian/runtime.lock "$$stage/usr/share/doc/$(PACKAGE)/runtime.lock"; \
	install -Dm644 README.md "$$stage/usr/share/doc/$(PACKAGE)/README.md"; \
	install -Dm644 -t "$$stage/usr/share/doc/$(PACKAGE)/docs" docs/compatibility.md docs/installation.md; \
	install -Dm755 debian/prerm "$$stage/DEBIAN/prerm"; \
	install -Dm755 debian/postinst "$$stage/DEBIAN/postinst"; \
	install -Dm644 debian/triggers "$$stage/DEBIAN/triggers"; \
	sed 's/@VERSION@/$(VERSION)/' debian/control > "$$stage/DEBIAN/control"; \
	chmod 755 "$$stage"; mkdir -p dist; \
	dpkg-deb --root-owner-group -Zxz -z3 --build "$$stage" $(DEB)

release: deb
	tar -czf dist/$(PACKAGE)_$(VERSION).tar.gz --owner=0 --group=0 \
	    --mtime="@$(SOURCE_DATE_EPOCH)" --no-recursion --verbatim-files-from \
	    --transform='s,^,$(PACKAGE)/,' --files-from=tools/source.files
	cd dist && sha256sum $(PACKAGE)_$(VERSION)_all.deb $(PACKAGE)_$(VERSION).tar.gz > SHA256SUMS

.PHONY: apt-repo test-apt test-dpkg
apt-repo:
	@test -n "$(SIGNING_KEY)" && test -n "$(APT_OUTPUT)" || { echo 'Informe SIGNING_KEY e APT_OUTPUT'; exit 1; }
	/usr/bin/python3 -I tools/apt-repo.py --key "$(SIGNING_KEY)" --version "$(VERSION)" --output "$(APT_OUTPUT)"

test-apt:
	/usr/bin/python3 -IB tests/distribution.py

test-dpkg:
	/usr/bin/python3 -IB tests/distribution.py --dpkg $(if $(PREVIOUS_DEB),--previous "$(PREVIOUS_DEB)")
