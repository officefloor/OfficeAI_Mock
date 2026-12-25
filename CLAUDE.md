# OfficeAI_Mock

A deterministic mock AI for testing OfficeAssistant end to end.
It has no AI provider.
It implements OfficeAssistant's AI interface and adds a control port for tests.
The image is `ghcr.io/officefloor/officeai-mock`.

Public repository: https://github.com/officefloor/OfficeAI_Mock. Licence: Apache 2.0.

## Read first

* [OfficeAssistant's architecture](https://github.com/officefloor/OfficeAssistant/blob/main/docs/architecture.md), locally `~/OfficeAssistant/docs/architecture.md`.
* [OfficeAssistant's AI interface](https://github.com/officefloor/OfficeAssistant/blob/main/docs/ai-interface.md), locally `~/OfficeAssistant/docs/ai-interface.md`.
* OfficeBootstrap's [CLAUDE.md](https://github.com/officefloor/OfficeBootstrap/blob/main/CLAUDE.md), locally `~/OfficeBootstrap/CLAUDE.md`. The end to end tests that use this mock live there.

## Where this fits

| Layer | Repository | Holds |
| --- | --- | --- |
| Assistant | `~/OfficeAssistant` | The web interface, OfficeBuild's MCP server, and its own MCP server for the web window |
| AI | `~/OfficeAI_Mock`, this repository | A deterministic AI and its control port |
| Bootstrap | `~/OfficeBootstrap` | Starts OfficeAssistant and the mock, and runs the end to end tests on each operating system |

OfficeAssistant and this mock run as Linux containers in every environment.
The image has one pipeline.
The operating system differences are OfficeBootstrap's.

## What it is made of

* Python 3.12, FastAPI and uvicorn.
* Port 8080 is the AI interface, on the Docker network only.
* Port 8090 is the control port. Tests publish it on `127.0.0.1` only.
* The rules match the prompt and give a reply, write files in `/work`, call OfficeBuild's MCP tools or OfficeAssistant's web window tools, ask a question, or fail the turn with one of the interface's fixed reasons.
* Every turn is recorded, so a test can confirm what the mock received and did.
* The mock is signed in from the start. The control port can mark it signed out, so the sign in area can be tested.
* The mock has no AI provider, no API key and no browser.
* The mock uses the same MCP client as the real AI images, over Streamable HTTP, to reach OfficeBuild's MCP server at `OFFICEBUILD_MCP_URL`, and OfficeAssistant's own at `OFFICEASSISTANT_MCP_URL`, both in OfficeAssistant's container. A rule's call names `server` `officeassistant` for the second.

## Rules

The rules of OfficeCloud apply here too: see `~/OfficeCloud/CLAUDE.md`. In particular:

* Secrets never appear in logs, error messages, code or repositories. This image needs no secrets.
* Never use this image for a real person. The control port is not protected.
* The control port must never be published anywhere but the computer's own `127.0.0.1`.
* All dependencies must be Apache 2.0 compatible. No telemetry. FastAPI is MIT, uvicorn is BSD and the MCP client is MIT, all compatible.
* The same writing style for documents and replies: short sentences, no dashes in prose, plain words.
* Python, 4 spaces, type hints, and a short docstring on each module. Match the surrounding style.

## Building

* `build-local.sh` builds this repository and puts what it makes where local development takes it from, running no tests. `test-local.sh` runs its tests, against every part as built locally. OfficeBootstrap's `build-all.sh` runs them for every repository, in order, so how this repository builds and tests is decided here, in these two scripts.
* `./build-image.sh` builds `ghcr.io/officefloor/officeai-mock:local`.
* `./run-image.sh` runs it against a running OfficeAssistant. The control port is at http://127.0.0.1:14502.
* Tests: `python3 -m venv .venv`, `.venv/bin/pip install -r requirements-dev.txt`, `.venv/bin/python -m pytest`. They use a stand in MCP runner, so they need no OfficeAssistant.
* CI is `.github/workflows/image.yml`. It builds and tests every push, publishing nothing to the registry. Only `.github/workflows/release.yml`, run by hand, publishes a version and `latest`. It releases the version in `VERSION`, or the version given for a minor or major release, tags the code itself, then moves `VERSION` to the next patch once its checks pass, with `.github/to-main.sh`, as `main` takes nothing else. Never push a `v*` tag by hand. Only releases are published to the registry: to try a change, build the image locally with `./build-image.sh`. Each build of `main` keeps its image as an artifact named with the version in `VERSION`, such as `officeai-mock-0.1.1`, for 90 days, so OfficeBootstrap's end to end tests can use a version before it is released. Run the Image workflow by hand on `main` to build it again, skipping the tests for speed.
* Commit directly to `main`, only when asked.

## Status

The mock implements interface version 1, with rules, recorded turns, file writes, MCP calls to OfficeBuild's and OfficeAssistant's servers whose answers, statuses and the digests of the files they give are recorded and can be put in the reply, questions and the signed out state.
The end to end tests that use it are in OfficeBootstrap's repository, covering the operating systems.
