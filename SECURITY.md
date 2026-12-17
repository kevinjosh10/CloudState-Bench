# Security Policy

## Reporting a Vulnerability

If you discover a sandbox escape, path-jail bypass, or grading-cheat vector in **CloudState-Bench**, please **do not** open a public issue. Instead, report it privately via GitHub Security Advisories (`Security -> Advisories -> Report a vulnerability`) or contact the maintainer directly.

## Sandbox & Evaluation Isolation

- **Air-gapped execution:** Containerized evaluations (`docker/docker-compose.yml`) run on an internal Docker bridge (`internal: true`) with zero external internet egress.
- **Path-jailed agent tools:** `AgentWorkspace` enforces `Path.resolve().relative_to(workdir)` on all file operations, blocks tampering with `cloudstate_override.tf.json`, and restricts Terraform CLI execution to an explicit subcommand allowlist.
- **Never run untrusted benchmark code against real AWS credentials:** Always use the isolated `MotoSandbox` or `LocalStackSandbox` backends.
