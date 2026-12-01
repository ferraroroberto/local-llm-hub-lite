# Using Lite from GitHub Copilot

Copilot CLI can use Lite as its own model provider, through `POST /v1/chat/completions` on loopback. It streams, calls Copilot's tools and, in offline mode, needs no GitHub sign-in. Checked with Copilot CLI 1.0.117 on Windows, in non-interactive (`-p`) runs, with `qwen3.5-4b`.

Start the hub and its chat model first. `GET /v1/models` lists the ids you can use.

## One session: environment variables

```powershell
$env:COPILOT_PROVIDER_BASE_URL          = "http://127.0.0.1:8020/v1"
$env:COPILOT_MODEL                      = "qwen3.5-4b"
$env:COPILOT_PROVIDER_MAX_PROMPT_TOKENS = "57344"
$env:COPILOT_PROVIDER_MAX_OUTPUT_TOKENS = "8192"
$env:COPILOT_OFFLINE                    = "true"
copilot
```

No API key is needed on loopback. `COPILOT_OFFLINE=true` stops Copilot reaching GitHub at all, which also turns off sign-in, web tools, the GitHub MCP server and auto-update.

## Saved: `providers.json`

Add Lite to `providers.json` in the Copilot home folder (`~/.copilot` by default). If the file already has providers or models, add to them.

```json
{
  "providers": [
    { "name": "lite", "type": "openai", "baseUrl": "http://127.0.0.1:8020/v1" }
  ],
  "models": [
    { "id": "qwen3.5-4b", "provider": "lite", "maxPromptTokens": 57344, "maxOutputTokens": 8192 }
  ]
}
```

Then run `copilot --model lite/qwen3.5-4b`, or pick the model with `/model`. `COPILOT_PROVIDER_*` variables, when set, override the saved file.

## Token limits

The two limits add up to the model's context size (`-c 65536` in `config/models.yaml`); change them together. Copilot's own instructions and tool definitions take about 18,000 prompt tokens before your first word, so a model with a small context window cannot serve it.

## Limits

| What | Result |
|---|---|
| Chat Completions (`type: openai`, the default) | Works: streaming and tool calls. |
| Token counts | Shown: the hub forwards `stream_options` on streamed requests, so the stream carries llama-server's usage chunk when the client asks for it. |
| Empty answers | With thinking on, `qwen3.5-4b` sometimes stops inside its reasoning block. The hub strips the block and Copilot says `Error: The model returned an empty response, so the run produced no answer.` Use the id `qwen3.5-4b-nothink` instead (`COPILOT_MODEL`, or the model `id` in `providers.json`): the same backend with thinking off, so no reasoning block to stop in. Replaying one Copilot tool-result request, 4 of 20 answers are empty on `qwen3.5-4b` and 0 of 20 on `qwen3.5-4b-nothink`. A PC whose `config/models.local.yaml` sets its own `hosts.local.enabled` list has the id only if that list names `qwen35_4b_nothink`. |
| Responses API (`wireApi: responses`) | Refused: `Model 'qwen3.5-4b' not found on provider at http://127.0.0.1:8020/v1 (HTTP 404).` The model exists; Lite has no `/v1/responses`. Keep the default, `completions`. |
| Anthropic shape (`type: anthropic`, base URL without `/v1`) | Works: streaming and tool calls, checked with one file read on `qwen3.5-4b-nothink`. Copilot warns that it has no token count multiplier for the model. A forced `tool_choice` is refused with a 400. |

Not checked: interactive sessions, running without `COPILOT_OFFLINE`, and reaching a hub on another computer (which needs the hub token as the API key). Answer quality is the local model's; one file read through a tool is all the check covers.

## VS Code

Not tried; this is what [the VS Code documentation](https://code.visualstudio.com/docs/agent-customization/model-providers) says. **Chat: Manage Language Models → Add Models → Custom Endpoint** accepts a Chat Completions endpoint, here `http://127.0.0.1:8020/v1/chat/completions`, with `toolCalling` set to `true` for agent use. It covers chat and utility tasks, not inline suggestions. Which sign-in or setting it needs depends on the agent harness, and an organisation policy can turn bring-your-own-key off.

## Usage card

The admin Hub tab's **Copilot usage** card shows sessions and requests over the last 7 and 30 days, for any Copilot use on this computer, whether or not it goes through Lite. It reads Copilot's own session files when the card opens (`GET /admin/api/copilot/usage`, `src/usage/copilot_usage.py`), never writes them and never calls GitHub.

| Source | Read from | Counted |
|---|---|---|
| Copilot CLI | `session-state/<id>/events.jsonl` in the Copilot home folder (`COPILOT_HOME`, else `~/.copilot`) | A session in which something was asked. Its requests are the model requests in its last `session.shutdown` record, dated by its latest event. |
| VS Code chat | `User/workspaceStorage/<hash>/chatSessions/<id>.jsonl` in the VS Code user data folder | A chat session with a request in the window. Each request is dated by its own timestamp. |

- **Unknown, never zero.** A missing folder, a folder with no session files, or a zero reached while a file could not be read reads `unknown`, with the reason under the table.
- **Running sessions.** The CLI writes its request total when a session ends, so a running session, or one that crashed, counts as a session without its latest requests. The card says how many.
- **Resumed sessions.** The CLI's totals cover the whole session, so all of a resumed session's requests fall on its latest day.
- **Not read.** VS Code Insiders and other forks, chats in a VS Code window with no folder open, the older `.json` chat files, Copilot used in other editors or on github.com, and billing or quota figures.

## Reference

`copilot help providers-local` and `copilot help providers-env` describe the installed version's options; [GitHub's guide](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/use-byok-models) covers the current one.
