PYTHON ?= python
.PHONY: check check-risk check-full check-security check-perf
check:
	$(PYTHON) -X utf8 scripts/check.py all
check-full: check
check-risk:
	$(PYTHON) -X utf8 scripts/check.py risk
check-security:
	$(PYTHON) -X utf8 scripts/check.py security
check-perf:
	$(PYTHON) -X utf8 scripts/bench_matrix.py
