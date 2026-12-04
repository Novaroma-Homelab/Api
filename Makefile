.PHONY: test tdd cov

# Run the whole suite once (offline: tests/conftest.py sets disposable env and DB).
test:
	python -m pytest -q

# TDD loop: re-run on every save, stop at the first failure, failed tests first.
tdd:
	ptw . --now -- -q -x --ff

# Coverage report with the lines that no test touches.
cov:
	python -m pytest -q --cov=app --cov-report=term-missing
