# Contributing

## Development Setup

No Python package install is required for the current stdlib-only codebase.

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
```

For LLM-backed smoke tests, start `llama.cpp` separately:

```bash
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL --host 127.0.0.1 --port 8080
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b
```

## Pull Request Checklist

- Keep PC1 orchestration separate from PC2 private execution.
- Add or update tests for every new public endpoint or public output type.
- Run the full unittest suite.
- Run `scripts/check_plan_consistency.py`.
- Update docs when command names, environment variables, or safety gates change.
- Do not commit generated files under `runs/`.
- Do not commit model weights, datasets, tokens, or local endpoint evidence.

## Adding A Worker Command

1. Add a `CommandSpec` in `src/pi_agent/worker/commands.py`.
2. Implement the PC2 command handler or addon.
3. Define the public output contract.
4. Add release-validator tests for unsafe nested payloads.
5. Add worker tests for token/auth/allowlist behavior.
6. Add goal/Web API tests if PC1 can trigger the command.
7. Update `docs/pi_agent_addon_authoring.md` and `README.md`.

## Security Review Expectations

Any change touching these areas needs explicit regression tests:

- public release validator,
- artifact ID validation,
- worker URL validation,
- goal ID or trace ID lookup,
- proposal approval,
- local LLM endpoint handling,
- data-analysis card schemas,
- final report assembly.

Do not introduce silent fallback behavior for LLM-backed steps.
