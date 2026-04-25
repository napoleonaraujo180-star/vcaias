# `ai/` — LLM provider abstraction

Everything VCAIAS sends to a language model goes through this module. The point of the abstraction is that the rest of the codebase never imports an SDK directly — it asks the registry for a completion and the registry handles provider selection, fallback, and timeout.

| File | Responsibility |
|---|---|
| `base.py` | The `AIProvider` ABC and the `AIMessage` / `AIResponse` data types. |
| `registry.py` | The `ProviderRegistry`. Implements primary → fallback chain logic. |
| `prompt_builder.py` | Templates for each analysis type. Returns provider-agnostic message lists. |
| `response_parser.py` | Parses LLM JSON output back into `Finding` Pydantic models, with regex fallback. |
| `confidence.py` | Heuristic scoring of finding confidence (0.0–1.0). |
| `providers/anthropic.py` | Claude (default primary). |
| `providers/openai.py` | GPT (default fallback). |
| `providers/ollama.py` | Local inference. |

## The provider interface

`AIProvider` is an async ABC. All providers implement:

```python
async def complete(
    self,
    messages: list[AIMessage],
    *,
    temperature: float = 0.0,
    max_tokens: int = 4096,
    response_format: Literal["text", "json"] = "text",
    timeout: float = 8.0,
) -> AIResponse: ...
```

`AIMessage` is `{role, content}` where `role` is `system`, `user`, or `assistant`.

`AIResponse` is `{content, model, token_usage, latency_ms}`.

If a call fails, the provider raises `AIProviderError` (from `utils.errors`). The registry catches it and tries the next provider.

## How the registry decides who to call

`ProviderRegistry.complete_with_fallback(messages, ...)`:

1. Calls the **primary** provider from `ai.primary_provider`.
2. If it raises or times out, walks `ai.fallback_order` in sequence.
3. If every provider fails, returns `None` and logs a warning.

Returning `None` is a deliberate choice — callers (like `AnalysisOrchestrator`) treat it as "no AI signal available" and fall back to static analysis only. Pre-commit never blocks just because an LLM was unreachable.

## Prompt templates

`prompt_builder.py` exposes one builder per analysis type:

| Function | Used by | Returns |
|---|---|---|
| `build_pre_commit_messages(file_contexts)` | `AnalysisOrchestrator` | Messages asking the LLM to find bugs in a list of diffs. |
| `build_merge_messages(merge_context)` | `MergePredictor` | Messages asking whether two diffs conflict semantically. |
| `build_security_messages(file_contexts)` | `SecurityScanner` | Messages asking the LLM to review/augment security findings. |
| `build_doc_messages(doc_context)` | `DocGenerator` | Messages asking for documentation drafts. |

Each builder returns a `list[AIMessage]` that asks for a **JSON-only** response. We chose JSON over function-calling because it works identically across all three providers — no special-casing.

The context dataclasses (`FileContext`, `MergeContext`, `DocContext`) carry exactly what the prompt needs and nothing more. Diffs, not whole files.

## Parsing responses

`response_parser.parse_findings_response(raw)` does:

1. Tries `json.loads(raw)`.
2. If that fails, runs a regex to extract a JSON object from inside markdown fences.
3. Validates against the `Finding` Pydantic schema.
4. Drops any items the schema rejects (logged at debug level).

This means well-behaved providers get a fast path, and chatty ones still produce structured output instead of crashing the pipeline.

## Confidence scoring

`confidence.score_finding(finding, corroborated_by)` returns a number in `[0.0, 1.0]` based on:

- A **base score** per category (e.g., security findings start higher than style).
- A **corroboration bonus** if both static and AI analysis flagged the same location.
- A **specificity penalty** for vague findings ("this could be improved" scores low).

`apply_confidence_scores(findings)` runs this across the merged finding set and writes the result back into each `Finding.confidence`. Findings below a confidence threshold are dropped from the displayed report (but kept in the cache, for debugging).

## Swapping providers

Pick your provider in `.vcaias.yml`:

```yaml
ai:
  primary_provider: openai
  fallback_order: [anthropic, ollama]
```

For a fully offline setup, install [Ollama](https://ollama.com/), pull a code model, and:

```yaml
ai:
  primary_provider: ollama
  fallback_order: []
  providers:
    ollama:
      model: codellama:13b
      host: http://localhost:11434
```

To disable AI entirely (static analysis only):

```yaml
ai:
  enabled: false
```

## Adding a new provider

The shortest path is to write an `AIProviderPlugin` (see [plugin-development.md](../plugin-development.md)). The plugin implements `AIProvider`, declares an entry point under `vcaias.plugins`, and is auto-discovered on install. No fork required.

Built-in providers live in `src/vcaias/ai/providers/`. Each is one file, ~150 lines, and is a good template if you want to vendor a new provider into the core.

## Privacy notes

- VCAIAS sends **diffs, not whole files**, by default — typically 100 lines per file rather than the whole source.
- No code is sent if `ai.enabled: false`.
- If you need fully on-device, use the Ollama provider as primary with `fallback_order: []`.
- The HTTP transport for cloud providers is the official SDK (`anthropic`, `openai`), which uses HTTPS.
