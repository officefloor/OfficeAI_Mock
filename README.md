# OfficeAI_Mock

A deterministic mock AI for testing OfficeAssistant end to end.

It has no AI provider. It implements OfficeAssistant's AI interface, and adds a control port that scripts the answers, records the prompts, writes files and calls OfficeBuild's MCP tools. Tests can therefore exercise the whole solution without a real AI account, and get the same result every time.

The image is `ghcr.io/officefloor/officeai-mock`.

## Why it exists

The real AI images are checked on their own. This image is for the rest of the solution:

* OfficeBootstrap starts OfficeAssistant and the mock as it does for a real AI.
* OfficeAssistant sends prompts through its normal session interface.
* The mock answers from rules, writes application files and calls OfficeBuild's MCP tools.
* The test reads the recorded turns and confirms what happened.

The end to end test setup lives in OfficeBootstrap's repository, because OfficeBootstrap is the part that runs on each operating system. OfficeAssistant and this mock run as Linux containers in every environment, so they have one image pipeline each.

## The two ports

| Port | Holds |
| --- | --- |
| `8080` | The AI interface, reached by OfficeAssistant over the Docker network. Never publish it |
| `8090` | The control port, for tests only. Publish it on `127.0.0.1` when testing |

The control port is not protected. Never publish it anywhere but the computer's own `127.0.0.1`, and never use this image for a real person.

## Control API

All requests and answers are JSON.

| Endpoint | Does |
| --- | --- |
| `GET /health` | Says the control port is answering |
| `POST /rules` | Replaces the response rules, as `{ "rules": [ ... ] }` |
| `GET /rules` | Shows the rules |
| `DELETE /rules` | Clears the rules |
| `GET /record` | Shows every prompt, rule, reply, written file and MCP call, plus sign ins |
| `POST /reset` | Clears the rules, records and sessions, and marks the mock signed in |
| `POST /ready` | Sets `{ "ready": true or false }`, to test the sign in area |
| `POST /mcp` | Calls OfficeBuild's MCP tools directly, as `{ "name": "...", "arguments": { ... } }` or `{ "calls": [ ... ] }` |
| `POST /write` | Writes files into the application directly, as `{ "files": [ { "path": "...", "content": "..." } ] }` |

## Rules

A rule matches the prompt and says what to do.

```json
{
  "rules": [
    {
      "match": "hello",
      "reply": "Hello from the mock AI."
    },
    {
      "match": "build a page",
      "reply": "The page is ready.",
      "writeFiles": [
        { "path": "site/index.html", "content": "<h1>Mock page</h1>" }
      ],
      "mcp": [
        { "name": "build", "arguments": { "tests": false } }
      ]
    },
    {
      "match": "ask me",
      "question": {
        "text": "Which colour?",
        "options": ["Blue", "Green"]
      },
      "reply": "You chose {answer}."
    }
  ]
}
```

| Part | Meaning |
| --- | --- |
| `match` | Text to match. Default is a case insensitive contains match |
| `mode` | `contains`, `exact` or `regex` |
| `reply` | What the AI says. `{prompt}`, `{answer}` and `{mcp}` are replaced. `{mcp}` is what the MCP tools answered, such as whether the build passed |
| `delaySeconds` | Wait before answering, to test the progress display |
| `writeFiles` | Files written in the application, with a safe path check |
| `mcp` | OfficeBuild MCP tools to call. Each is recorded with its answer |
| `error` | An error reply for the person, with the same replacements as `reply` |
| `question` | Ask the person, wait for the answer, then reply |

When no rule matches, the reply is `Mock AI received: <prompt>`.

## Sign in

The mock is signed in from the start, so the normal test needs no sign in.
`POST /ready` with `false` makes OfficeAssistant show its AI panel and Sign in button.
`POST /api/signin` on the AI port marks the mock signed in again.

## Building and running

```bash
./build-image.sh
./run-image.sh
```

OfficeAssistant must be running, as the mock reaches OfficeBuild's MCP server through it.
The control port is then at http://127.0.0.1:14502.

## Testing

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

The tests use a stand in MCP runner, so they need no OfficeAssistant.

## What is in this repository

| Path | Holds |
| --- | --- |
| `src/officeai_mock` | The AI interface, rules, control port and MCP calls |
| `tests` | Tests, with a stand in MCP runner |
| `Dockerfile` | The image |
| `.github/workflows/image.yml` | Builds and tests every push and pull request. A build of `main` keeps its image as an artifact, such as `officeai-mock-0.1.1`, for OfficeBootstrap's end to end tests. Run it by hand on `main` to build the artifact again. To try a change on your computer, build the image locally with `./build-image.sh` |
| `.github/workflows/release.yml` | Run by hand. Publishes the version in `VERSION` as that version and `latest`, tags it, and moves `VERSION` to the next patch. Takes a version for a minor or major release |
| `VERSION` | The version in development, which the next release publishes |

## Status

The mock implements interface version 1, with rules, recorded turns, file writes, MCP calls whose answers can be put in the reply, questions and the signed out state.
The end to end tests that use it are in OfficeBootstrap's repository.
