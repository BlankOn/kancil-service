STATE ?= $(CURDIR)/.dev-state

# Unit tests for the pure modules (policy, ledger, unit names, ...).
test:
	python3 -m unittest discover -s tests -t .

# Run the daemon on your session bus without root, polkit or enforcement:
# it counts time and reports, but never locks sessions or stops apps.
# Drive it with:  python3 -m kancil.ctl --session status
run-dev:
	python3 -m kancil.daemon --session --no-polkit --no-enforce --state-dir $(STATE)

deb:
	./build-deb.sh

.PHONY: test run-dev deb
