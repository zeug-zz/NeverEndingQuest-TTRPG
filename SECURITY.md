# Security Policy

[![Security Audit](https://github.com/zeug-zz/NeverEndingQuest-TTRPG/actions/workflows/security-audit.yml/badge.svg)](https://github.com/zeug-zz/NeverEndingQuest-TTRPG/actions/workflows/security-audit.yml)
[![Pre-commit: gitleaks](https://img.shields.io/badge/pre--commit-gitleaks-brightgreen)](.pre-commit-config.yaml)
[![Pre-commit: bandit](https://img.shields.io/badge/pre--commit-bandit-brightgreen)](.pre-commit-config.yaml)
[![Dependabot](https://img.shields.io/badge/dependabot-active-blue)](.github/dependabot.yml)
[![pip-audit](https://img.shields.io/badge/pip--audit-passing-brightgreen)](requirements-lock.txt)

**Last audit:** 2026-06-22 · **Status:** 0 secrets · 0 SAST findings · pip-audit gate passing with no accepted tornado exceptions; mitmproxy moved to optional `requirements-forwarder.txt`

---

## Supported Versions

| Version | Supported |
| ------- | --------- |
| main    | ✅        |
| < 1.0   | ❌        |

## Reporting a Vulnerability

**Do NOT open a public GitHub issue for security vulnerabilities.**

Use GitHub's private vulnerability reporting:
https://github.com/zeug-zz/NeverEndingQuest-TTRPG/security/advisories/new

Expect a response within 72 hours. Please include:

- Description of the vulnerability
- Steps to reproduce
- Affected versions
- Any potential mitigations you've identified

## Scope

This policy covers:

- Application code and its dependencies
- API key handling and configuration management
- CI/CD pipeline security
- Dependency supply chain
- Agent and automation tooling

---

## Defense Layers

| Layer                | Tool                    | Where                  |
| -------------------- | ----------------------- | ---------------------- |
| Secret detection     | Gitleaks                | Pre-commit + CI        |
| SAST (Python)        | Bandit                  | Pre-commit + CI        |
| SAST (framework)     | Semgrep (Flask, Python) | CI only                |
| Dependency CVEs      | pip-audit               | CI only                |
| Supply chain updates | Dependabot              | Weekly (pip + Actions) |
| Threat intelligence  | threat-monitor skill    | On-demand              |

---

## Best Practices for Contributors

### Secrets

- **Never commit `config.py`.** It's in `.gitignore`. Use `config_template.py` as a reference.
- **Never hardcode keys** in source files. All API keys go in `config.py`.
- **Rotate keys immediately** if they appear in any commit, even a private branch.
- The Gitleaks pre-commit hook blocks accidental secret commits. Do not bypass it.

### Dependencies

- **Pin versions** in `requirements-lock.txt`. Use `pip-audit` before adding new packages.
- **Keep the lock resolvable.** `requirements-lock.txt` must `pip install --dry-run` cleanly. `mitmproxy` pins hard caps on `aioquic`, `msgpack`, `tornado`, `typing_extensions`, and `urwid` only in `requirements-forwarder.txt` — bumping those above mitmproxy's range makes the forwarder requirements unresolvable. Reconcile pins to the working installed set or upgrade mitmproxy first.
- **Run `pip install --upgrade -r requirements.txt`** monthly and regenerate the lock file.
- **Dependabot PRs** are opened weekly on Mondays. Review and merge within 48 hours for CVEs.

### Code

- **All `requests.get()` calls must include `timeout=`.** This is enforced by Bandit (B113).
- **Use `usedforsecurity=False`** for MD5/SHA1 hashing used for caching/seeding (not crypto).
- **Avoid shell execution of user input.** MCP tools and subprocess calls must sanitize inputs.
- **Flask debug mode must remain off** in production. `0.0.0.0` binding is accepted for local use only.

### CI/CD

- **GitHub Actions are pinned to commit SHA**, not tags or branches.
- **Review third-party action provenance** before adding new workflows.
- The `security-audit.yml` workflow runs on every push and PR to `main`.

---

## Key Rotation Policy

| Key          | Location      | Rotation                                  |
| ------------ | ------------- | ----------------------------------------- |
| All API keys | `config.py` | Every 90 days or after suspected exposure |

Rotation procedure:

1. Generate new key at provider portal
2. Update `config.py`
3. Verify application starts and makes API calls
4. Revoke old key at provider portal
5. Run `gitleaks detect` to confirm old key is not in git history

---

## Audit Cadence

| Activity                  | Frequency               | Trigger                              |
| ------------------------- | ----------------------- | ------------------------------------ |
| Pre-commit scan           | Every commit            | Automatic (gitleaks + bandit)        |
| Full security audit       | Weekly                  | `audit security`                   |
| Audit report              | After audit             | `audit report`                     |
| Dependency CVE scan       | Weekly (CI) + on-demand | CI pipeline +`audit dependencies`  |
| Threat intelligence check | Every 3 days            | `threat check` + `threat report` |
| Threat landscape report   | With audit reports      | Auto-refreshed if >3 days stale      |
| Key rotation              | Every 90 days           | Manual                               |

---

## Accepted Risks

| Date       | Finding                    | Severity | Rationale                                                                            |
| ---------- | -------------------------- | -------- | ------------------------------------------------------------------------------------ |
| 2026-05-25 | allow_unsafe_werkzeug=True | MEDIUM   | Required for Flask-SocketIO; local-only app. Review during v2 client hardening.      |
| 2026-05-25 | 0.0.0.0 binding            | MEDIUM   | Historical LAN configuration; current default is loopback. Future network exposure is tracked in `plans/v2-server-client-network.md`. |
| 2026-05-25 | python-engineio CORS       | LOW      | Flask-SocketIO default; review with v2 CORS hardening.                               |
| 2026-11-03 | tornado 6.5.10 (CVE-2026-115927/116577/116578/126347) | MEDIUM | RESOLVED 2026-11-15: moved mitmproxy to optional `requirements-forwarder.txt`; core install no longer includes tornado. Forwarder installs still carry capped tornado for local-only use. Earlier msgpack and tornado 6.5.5 findings were resolved by upgrading mitmproxy to 12.3.x (lock regenerated 2026-11-03). |
| 2026-11-18 | picomatch <= 4.0.7 (GHSA-fc5q-39xc-vjpf) | HIGH | ACCEPTED (dev-only) 2026-11-18: ReDoS via repeated extglobs; reached only through dev dependencies vite/vitest (picomatch -> fdir -> tinyglobby), not in the shipped client (runtime deps: react, react-dom, socket.io-client). No patched version exists. `frontend-dependency-audit` now blocks on production dependencies (`--omit=dev`) and runs the full audit as advisory. Remove the exception and restore the blocking full audit when a patched picomatch is available; review at each dependency update. |
| 2026-12-25 | Pillow 13.0.0 (GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940) | MEDIUM | Accepted by the repository owner 2026-12-25: crash only, limited to ImageMath integer division and modulo, which are not used by first-party code. No patched version exists; remove when a patched Pillow is released. |

---

## Audit Trail

Structured audit data: `scripts/security/last-audit.json`
Markdown audit reports: `plans/security/audit_report-YYYYMMDD.md` (gitignored)
Threat assessments: `plans/security/risk_assessment-YYYYMMDD.md` (gitignored)

---

## Related Documentation

- `plans/v2-server-client-network.md` — OpenTunnel-first v2 player security, React client, and network deployment plan
- `.github/workflows/security-audit.yml` — CI security pipeline
- `docs/security/` — Security tooling documentation (gitignored)
