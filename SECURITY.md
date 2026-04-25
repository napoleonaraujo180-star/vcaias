# Security policy

Thank you for taking the time to responsibly disclose issues you find in VCAIAS. VCAIAS is positioned as a security tool — it is held to a higher bar than most developer tooling, and the maintainers take reports seriously.

## Supported versions

VCAIAS is in alpha (v0.1.x). Only the latest minor release on `main` receives fixes.

| Version | Supported |
|---|---|
| 0.1.x | Yes |
| < 0.1.0 | No — please upgrade |

Once VCAIAS reaches a stable 1.x, a formal support matrix will be published here.

## What counts as a security issue

Please report anything that could let an attacker:

- Execute arbitrary code when a user runs `vcaias` against a repository the attacker controls (malicious `.vcaias.yml`, crafted diff, poisoned cache).
- Exfiltrate source code, API keys, or cache contents outside the intended destinations (the primary AI provider, OSV.dev, the local SQLite cache).
- Bypass the commit-blocking logic without using the documented `--force` flag and audit log.
- Escalate plugin privileges beyond the read-only hook contract.
- Cause VCAIAS to send source code to an AI provider when `ai.enabled: false` or when the user configured Ollama as primary with no fallback.

Issues in dependencies that do not have a VCAIAS-specific exploitation path are better reported to the upstream project, but feel free to CC us if unsure.

## What does *not* count

- A custom rule or Bandit rule that misses a real vulnerability in your code — this is a detection-quality issue, not a VCAIAS security issue. Please open a normal GitHub issue.
- The LLM producing incorrect advice. By design, `vcaias commit` shows you every finding and requires your approval; VCAIAS never ships code on the LLM's sole recommendation.
- Findings against third-party code VCAIAS wraps (Bandit, Semgrep, pygit2). Please report those upstream.

## How to report

**Please do not open a public GitHub issue for security reports.** Public disclosure before a fix gives attackers a head start.

Instead, open a **private security advisory** on GitHub:

1. Go to the repository's **Security** tab.
2. Click **Report a vulnerability**.
3. Fill in the form. The advisory is visible only to the maintainers and you until published.

If you cannot use GitHub advisories, email the maintainers (the address is listed in the repository profile). Please include:

- A description of the issue.
- Minimal steps to reproduce, with a proof-of-concept if possible.
- The version of VCAIAS (`vcaias --version`) and your OS / Python version.
- Your assessment of impact (who is affected, what an attacker gains).
- Whether you plan to disclose publicly, and on what timeline.

We aim to **acknowledge reports within 48 hours** and to agree on a fix and disclosure timeline within one week. Straightforward issues are typically fixed within 30 days.

## Disclosure process

1. You report the issue privately.
2. We confirm, triage, and reproduce.
3. We prepare a fix in a private branch, with a regression test.
4. We draft a security advisory describing the issue, affected versions, and the mitigation.
5. We coordinate a release date with you.
6. On release day: we push the fix, publish the advisory, and credit the reporter (unless you prefer to remain anonymous).

## Credits

Researchers who report valid issues are listed in the published advisory and in the `Security` section of the relevant `CHANGELOG.md` entry. If you prefer anonymity, say so in the report.

## Scope notes specific to VCAIAS

A few VCAIAS-specific details worth calling out:

- **API keys** are read from environment variables by default (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`), not from the config file. A PR that causes keys to be read from or written to `.vcaias.yml` is a security issue.
- **Diffs, not whole files,** are sent to AI providers by default. A PR that causes whole-file transmission when the config did not opt in is a security issue.
- **The audit log** at `.vcaias/audit.log` is append-only from VCAIAS's perspective. A PR that clears or rewrites prior audit entries is a security issue.
- **Plugins** run with full process privileges; they are trusted code. Malicious-plugin scenarios are out of scope unless you find a way for a plugin to violate the documented hook contract (e.g., mutating the `Finding` list after the blocking decision).

Thanks again for helping keep VCAIAS safe.
