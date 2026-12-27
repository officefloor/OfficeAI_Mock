# OfficeAI_Mock

OfficeAssistant aims to make custom software affordable for small businesses, so junior developers, whose early work AI is taking over, find more work where they can gain experience.

A deterministic mock AI for testing OfficeAssistant end to end.

It has no AI provider. It implements OfficeAssistant's AI interface, and adds a control port that scripts the answers, records the prompts, writes files and calls the MCP tools of OfficeBuild and of OfficeAssistant. Tests can therefore exercise the whole solution without a real AI account, and get the same result every time.

The image is `ghcr.io/officefloor/officeai-mock`.

## Why it exists

The real AI images are checked on their own. This image is for the rest of the solution:

* OfficeBootstrap starts OfficeAssistant and the mock as it does for a real AI.
* OfficeAssistant sends prompts through its normal session interface.
* The mock answers from rules, writes application files and calls MCP tools: OfficeBuild's, and OfficeAssistant's own for the web window.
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
| `GET /record` | Shows every prompt, rule, reply, written file and MCP call, plus sign ins, and the sessions still open |
| `GET /failures` | Shows what the mock failed to do, as `{ "failures": [ { "at", "session", "where", "detail" } ] }`. See When the mock fails |
| `POST /reset` | Clears the rules, records, failures and sessions, and marks the mock signed in |
| `POST /ready` | Sets `{ "ready": true or false }`, to test the sign in area |
| `POST /mcp` | Calls MCP tools directly, as `{ "name": "...", "arguments": { ... } }` or `{ "calls": [ ... ] }`, each with `server` as in a rule |
| `POST /write` | Writes files into the application directly, as `{ "files": [ { "path": "...", "content": "..." } ] }`. The application is the newest session's, or `default` with none, unless `application` names another |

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
| `delaySeconds` | Wait before answering, to test the progress display, or an AI saying nothing. At most 900 |
| `writeFiles` | Files written in the application, with a safe path check. `{ "path", "delete": true }` deletes one instead |
| `mcp` | MCP tools to call, in order, each as `{ "name", "arguments", "server" }`. Each is recorded with its answer, and with `status` when the tool answers a fixed status, such as `take_over` or `saved`, and `files` for each image or file it gives, by its `type`, `mimeType`, `size` and `sha256`, and its `uri` when it has one, so a test checks a file came whole, such as one `examples.read` gives |
| `error` | Fails the turn with an `error` event, `{ "reason": "<reason>" }`. The reason is one of the interface's fixed set: `signed_out`, `billing`, `busy`, `too_many_steps`, `not_understood`, `unanswered`, `tools_unavailable` or `failed`. Any other value is refused. It has no replacements |
| `question` | Ask the person, wait for the answer, then reply |
| `answeredMcp` | MCP tools to call once the `question` is answered, as `mcp`, before replying |

When no rule matches, the reply is `Mock AI received: <prompt>`.

### The MCP servers

A call goes to OfficeBuild's MCP server, at `OFFICEBUILD_MCP_URL`, unless its `server` is `officeassistant`.
Then it goes to OfficeAssistant's own MCP server, at `OFFICEASSISTANT_MCP_URL`, whose tools work the web window, named `web.<tool>`, such as `web.browser_navigate` and `web.save_image`.
`server` is `officebuild` or `officeassistant`. Any other value is refused.
Without `OFFICEASSISTANT_MCP_URL`, as a real AI carries on without the web window, a call to it is recorded as not callable, with `error` `NotGiven`, and kept at `GET /failures`.

A tool's refusal is the rule's to script, not a failure. Pressing a button on a site answers `only_looking`, which the record keeps under `status`, so a rule's `question` asks the person to do that part, and `answeredMcp` takes the window back once they answer, then carries on:

```json
{
  "match": "sign in to my site",
  "mcp": [
    { "name": "web.browser_navigate", "arguments": { "url": "https://example.com/signin" }, "server": "officeassistant" },
    { "name": "web.browser_click", "arguments": { "element": "Sign in", "target": "e7" }, "server": "officeassistant" }
  ],
  "question": { "text": "Please press Browse the web and sign in. Have you finished?", "options": ["Done"], "timeoutSeconds": 300 },
  "answeredMcp": [
    { "name": "web.take_back", "server": "officeassistant" },
    { "name": "web.browser_snapshot", "server": "officeassistant" }
  ],
  "reply": "Thank you. You are signed in, so I can carry on."
}
```

### Scripting a release stage

OfficeAssistant asks for each stage of a release with a fixed instruction, naming the change and `the tests stage`, `the clean code stage` or `the security stage`. A rule matching those words scripts the stage:

* Passing: `writeFiles` writes the tests, or the change again with `changes/<change>/release.json` or `security.json`, and `mcp` calls what the prototype called, such as `add_component`. The test knows the change, so it writes the path.
* The security stage's one follow up names `the security stage's follow up`, which holds the stage's words too, so its rule comes before the stage's. `security.json` lists the attacks on every endpoint, signed out and as each seed user's role.
* Failing its check: `writeFiles` writes a test that fails.
* Ending in error: `error` gives the reason.

A try after one failed ends with `The last try failed: <status>`, so a `regex` rule placed first can answer it differently.

While going live, OfficeAssistant asks in one session it keeps: the person's Get Advice ends `They ask:` and their words, a pause for the Free plan names `AWS's Free plan`, and a failed push or deploy names `.release/going-live.json`, which a rule's `writeFiles` writes with the reason, such as `{"reason":"in_aws"}`.
A question left unanswered fails the turn with `unanswered`. A turn the mock cannot complete fails with `failed`.
The record of a turn keeps the reason under `error`.

## When a request fails

The AI port answers as the AI interface says, in [When a request fails](https://github.com/officefloor/OfficeAssistant/blob/main/docs/ai-interface.md#when-a-request-fails).
An error is a bare status with no body.
`400` is a missing or invalid value, `403` is any request carrying an `Origin` header, `404` is an unknown session or a question not waiting, `409` is a message while signed out, and `415` is a body that is not JSON.
The control port is for tests, so it keeps its words, as `{ "detail": "..." }`.

## When the mock fails

The mock can fail to do what a rule tells it: an MCP tool it could not call, such as while OfficeBuild's server starts, a file it could not write, or an error of its own.
Each is kept at `GET /failures` the moment it happens, with what went wrong, and logged.
`where` is `mcp`, `writeFiles` or `turn`. `detail` names the error and its message, never a group of errors hiding it.
So a test checks `GET /failures` while it waits for an answer, and fails at once with why, instead of waiting for an answer that never comes right.

What a rule asks for is not a failure: an `error` reason, an unanswered question, or a build that fails its tests.

## Sign in

The mock is signed in from the start, so the normal test needs no sign in.
`POST /ready` with `false` makes OfficeAssistant show its AI panel and Sign in button.
While signed out, a message answers `409`. Sessions still start and end.
`POST /api/signin` on the AI port marks the mock signed in again.

## Building and running

```bash
./build-image.sh
./run-image.sh
```

OfficeAssistant must be running, as the mock reaches OfficeBuild's MCP server and OfficeAssistant's own through it.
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
