# Security policy

This project is a **local, single-user application**. It is not hardened for
public or multi-tenant exposure. See [`docs/en/security.md`](docs/en/security.md)
and [`docs/fa/security.md`](docs/fa/security.md) for the threat model,
offline guarantees and hardening checklist.

## Supported versions

The `master` branch is the only supported line. Security fixes are applied there
and in the next tagged release; old snapshots are not maintained.

## Reporting a vulnerability

Please **do not open a public issue** for a vulnerability that could expose
documents, local files or the host. Instead:

1. Use GitHub's private *Report a vulnerability* advisory flow on this
   repository, or contact the maintainer through the address listed on the
   repository profile.
2. Include the affected version/commit, a minimal reproduction, and the impact
   you observed.
3. Do **not** attach private documents, `.env` files, model weights or logs that
   contain personal data.

This is a volunteer open-source project: there is no bug bounty and no
guaranteed response time, but valid reports will be acknowledged and fixed on a
best-effort basis.

## Scope

In scope:

- outbound network activity at runtime (the project promises none);
- path traversal, unsafe upload handling or orphaned document data;
- authentication/authorization flaws in an optional deployment mode;
- the Exit/supervisor endpoint killing processes other than its own tree;
- prompt-injection or citation-verification bypasses that produce unsupported
  answers treated as grounded.

Out of scope:

- attacks that require the operator to expose the loopback port publicly;
- vulnerabilities in third-party parsers/models (report upstream, but tell us);
- hallucination by direct-model mode, which is explicitly labelled ungrounded;
- denial of service by uploading a huge file when the operator has disabled the
  size limits.

## Safe defaults

- Binds to `127.0.0.1`; no telemetry, CDN or cloud API at runtime.
- `.env` is gitignored; the sample file contains placeholders only.
- `python manage.py check --deploy` is worth running before any non-local use.
- Keep the dependency and model manifest pinned; see
  [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).
