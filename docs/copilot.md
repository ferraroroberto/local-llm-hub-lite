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
| Token counts | Copilot shows none or zero: the hub does not forward `stream_options`, so the stream carries no usage. |
| Empty answers | With thinking on, `qwen3.5-4b` sometimes stops inside its reasoning block. The hub strips the block and Copilot says `Error: The model returned an empty response, so the run produced no answer.` Run the prompt again. |
| Responses API (`wireApi: responses`) | Refused: `Model 'qwen3.5-4b' not found on provider at http://127.0.0.1:8020/v1 (HTTP 404).` The model exists; Lite has no `/v1/responses`. Keep the default, `completions`. |
| Anthropic shape (`type: anthropic`, base URL without `/v1`) | Plain text answers only. `/v1/messages` drops the tool definitions, so Copilot cannot read files or run commands. Use `openai`. |

Not checked: interactive sessions, running without `COPILOT_OFFLINE`, and reaching a hub on another computer (which needs the hub token as the API key). Answer quality is the local model's; one file read through a tool is all the check covers.

## VS Code

Not tried; this is what [the VS Code documentation](https://code.visualstudio.com/docs/agent-customization/model-providers) says. **Chat: Manage Language Models → Add Models → Custom Endpoint** accepts a Chat Completions endpoint, here `http://127.0.0.1:8020/v1/chat/completions`, with `toolCalling` set to `true` for agent use. It covers chat and utility tasks, not inline suggestions. Which sign-in or setting it needs depends on the agent harness, and an organisation policy can turn bring-your-own-key off.

## Reference

`copilot help providers-local` and `copilot help providers-env` describe the installed version's options; [GitHub's guide](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/use-byok-models) covers the current one.
