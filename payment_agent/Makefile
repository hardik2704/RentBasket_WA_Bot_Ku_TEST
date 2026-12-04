.PHONY: dev check test

ROOT := $(abspath ..)
export PYTHONPATH := $(ROOT)
PYTHON ?= python3

dev:
	PAY_STORE=memory PAY_PORT=8090 $(PYTHON) -m payment_agent.server

check:
	bash scripts/verify.sh

test: check
