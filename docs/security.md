# Security

- Repository URL handling is HTTPS GitHub-only in the public clone manager; refs are validated before Git receives them.
- Repository scanner and clone limits bound file count, depth, per-file bytes, total bytes, and command duration. Symlinks are excluded from scanning.
- Baseline execution is opt-in, bounded, and performed in a disposable copy. This is workspace isolation, not an OS security sandbox.
- Factory transformations run only against a disposable copy and are restricted to declared source paths.
- Harbor task agents run in Docker. The generated task runtime sets `network_mode = "no-network"`; the Docker build needs network access to fetch Click and pinned Python dependencies.
- Tests do not receive model keys. `.env` is ignored, and `.env.example` contains no credentials.
- Repository content and generated instructions are untrusted inputs. This version uses deterministic recipes rather than executing model-generated source.
