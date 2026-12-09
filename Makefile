PYTHON ?= python
.PHONY: check
check:
	$(PYTHON) -m pytest tests/test_high_risk.py -q --tb=short
