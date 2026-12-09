PYTHON ?= python
.PHONY: check check-risk check-full check-security check-perf
check:
	$(PYTHON) -X utf8 -m pytest tests/test_high_risk.py -q --tb=short
check-full:
	$(PYTHON) -X utf8 scripts/check.py all
check-risk:
	$(PYTHON) -X utf8 scripts/check.py risk
check-security:
	$(PYTHON) -X utf8 scripts/check.py security
check-perf:
	$(PYTHON) -X utf8 scripts/check.py perf
