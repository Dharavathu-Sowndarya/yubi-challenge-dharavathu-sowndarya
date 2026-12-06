.PHONY: run local test bench clean

IMAGE := yubi-voice-audit

# One command: build the container and run tests + full pipeline.
run:
	docker build -t $(IMAGE) . && docker run --rm -v "$(CURDIR)/out:/app/out" $(IMAGE)

# Same thing without Docker (needs Python >= 3.11 and pytest).
local:
	PYTHONPATH=src sh scripts/entrypoint.sh

test:
	python -m pytest -q

bench:
	PYTHONPATH=src python -m voice_audit run --calls 100000 --dev-calls 10000

clean:
	rm -rf out .pytest_cache
