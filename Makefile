.PHONY: test tdd cov js-deps

# Run the whole suite once (offline: tests/conftest.py sets disposable env and DB).
test:
	python -m pytest -q

# TDD loop: re-run on every save, stop at the first failure, failed tests first.
tdd:
	ptw . --now -- -q -x --ff

# Coverage report with the lines that no test touches.
cov:
	python -m pytest -q --cov=app --cov-report=term-missing

# jsdom for the endpoint page DOM tests (needs Node); without it that one test is skipped.
js-deps:
	npm install --prefix tests/js
