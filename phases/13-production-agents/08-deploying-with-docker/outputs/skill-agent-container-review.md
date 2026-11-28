---
name: agent-container-review
description: >
  Review the container and deploy setup of an agent service: base image pinning, non-root user,
  secrets handling, environment config validation, exec-form CMD and SIGTERM draining, probes, grace
  period versus drain time, and runtime hardening. Use before the first deploy, or after runs were
  killed during a deploy or a secret was found in an image.
---

# Agent container review

## Checklist

**Image**
- [ ] The base image is pinned by version (and ideally digest). No `latest`.
- [ ] A non-root `USER` with a fixed uid.
- [ ] No secrets in `ENV`, `ARG`, copied files or layers. `.dockerignore` excludes `.env*`, `.git`, keys and data.
- [ ] Exec-form `CMD`/`ENTRYPOINT`, so the app is PID 1 (or use a tiny init that forwards signals).
- [ ] Dependencies installed without caches; multi-stage if there's a build step.

**Config**
- [ ] Every setting comes from the environment, is validated at startup, and every problem is reported at once.
- [ ] Secrets are injected at run time and redacted in logs.

**Lifecycle**
- [ ] A `SIGTERM` handler stops accepting work, flips readiness to false, drains in-flight runs, and exits 0.
- [ ] The drain time is shorter than the platform's grace period, with margin.
- [ ] Runs longer than the grace period go to a queue with durable execution, not the request path.
- [ ] Liveness and readiness probes are separate.

**Runtime**
- [ ] Read-only root filesystem with a tmpfs for scratch, capabilities dropped, no-new-privileges, and CPU and memory limits.

## Procedure

Read the Dockerfile, ignore file, compose or Kubernetes manifests, and the app's startup and shutdown code. Fill in the checklist with evidence. If you can, run a drill: send a long request, stop the container, and read the logs.
