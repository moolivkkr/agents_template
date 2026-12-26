---
command: deploy
description: Deploy the application. Reads IMPLEMENTATION_GUIDELINES for infra config. Supports local (compose), dev/qa/prod (namespaces on the lab Kubernetes cluster; prod human-only), and staging/prod (Amazon EKS, human or CI only).
arguments:
  - name: target
    required: false
    default: local
    description: "Deployment target: local | ha-local | dev | qa | staging | prod  (dev/qa/prod = namespaces on the Lima k3s lab cluster, prod human-only; staging, and prod when overlays/prod/eks.env exists = Amazon EKS, human or CI only)"
  - name: failover_test
    required: false
    default: false
    description: "Run failover test suite after HA deployment (requires --target=ha-local)"
  - name: phase
    required: false
    description: "Deploy artifacts from a specific phase. Omit to deploy current state."
  - name: dry_run
    required: false
    default: false
    description: "Show what would be deployed without actually deploying"
---

# /deploy — Application Deployment

> **Spawning agents:** follow `~/.claude/skills/core/child-returns.md`. Wait for every agent you spawn before using its result, and act on its first line: `NEEDS_INPUT` (ask the user, or record a default under `--auto`), `NEEDS_DECISION <topic>` (run `debate_moderator`, then relaunch the agent with the decision), or a progress note (re-spawn it, at most twice).

Deploys the application to the specified target using the infrastructure configuration from `docs/IMPLEMENTATION_GUIDELINES.md`.

**⚠ Production deployments always require explicit confirmation.**

---

## Targets `dev`, `qa` and `prod` — namespaces on the Kubernetes lab cluster

For projects with `deploy/k8s/app.env`, each environment is a namespace on the lab cluster (skill:
`infrastructure/lima-k8s-lab.md`): `<app>-dev`, `<app>-qa` and `<app>-prod`. One script does build,
push, migrate, seed, rollout, smoke and evidence, so **Steps 1–5 below do not apply** to these
targets. Agents run dev and qa unattended; the permission guard and RBAC confine them to those two
namespaces. **prod is human-only** (below). A project with `deploy/k8s/overlays/prod/eks.env` runs prod on
Amazon EKS instead (next section).

```bash
TARGET=${ARG_TARGET:-local}
case "$TARGET" in dev|qa)
  [ -f deploy/k8s/app.env ] || { echo "no deploy/k8s/ — deployment_agent instantiates it first (Step 3g)"; exit 1; }
  PHASE="${ARG_PHASE:-}" scripts/k8s/deploy.sh "$TARGET"; RC=$?     # PHASE set → gate sidecar
  cat agent_state/deploy/last-deploy-status.json
  exit $RC ;;
esac
```

| | `dev` | `qa` | `prod` |
|---|---|---|---|
| Who deploys | agents, unattended | agents, unattended | **a human only** (admin kubeconfig; agents have read-only access) |
| Images | built from the working tree, pushed to `localhost:5001`, pinned **by digest** | **promoted**: the newest HEALTHY dev deploy's digests, never rebuilt | **promoted**: the newest HEALTHY qa deploy's digests, never rebuilt |
| Data | own Postgres (PVC) per env; migrate Job then seed Job (static reference data, idempotent) on every deploy | same, separate database | same, separate database; **never reset** |
| URL | `http://<app>-dev.localhost:18080` | `http://<app>-qa.localhost:18080` | `http://<app>-prod.localhost:18080` |
| Verdict | HEALTHY / DEGRADED / FAILED; exit 0 only when HEALTHY | + running pods' image IDs must equal the promoted digests | same as qa |
| Confirmation | none | none | typed `<app>-prod` on a terminal, or `CONFIRM_PROD=<app>-prod` in CI |

- **Evidence (written by the script, not by prose):** `agent_state/deploy/<env>/history.jsonl`,
  `agent_state/deploy/last-deploy-status.json` (read by `/accept` and `/status`), and with `--phase=N`
  `agent_state/phases/N/reports/deploy_<env>.{json,md}` plus a `deploy_<env>` line in that phase's
  `execution.jsonl`. On k8s projects the gate requires both `deploy_dev` and `deploy_qa`, bound to the
  current code commit.
- **Reset** (approved, no prompt): `scripts/k8s/env-reset.sh <dev|qa>` wipes workloads and volumes,
  keeps the namespace, redeploys (dev: same digests; qa: re-promote) and re-seeds. It refuses prod.
- **Rollback:** `scripts/k8s/deploy.sh <env> --rollback` (newest earlier HEALTHY digests; schema is
  forward-only). `/rollback --target=dev|qa` calls it; a prod rollback is the human's
  `scripts/k8s/deploy.sh prod --rollback`.
- **Human-only (the guard denies agents):** creating the cluster (`cluster-up.sh`), creating an app's
  namespaces (`app-namespaces.sh <app>`), anything with the admin kubeconfig. If the namespace is
  missing, stop and ask for `app-namespaces.sh <app>`; do not try to create it.
- **Failure handling:** read the log lines the script prints (it fails fast with the pod's exact
  reason, e.g. `CreateContainerConfigError`, `ImagePullBackOff`, a migrate error); fix the cause;
  re-run. A DEGRADED dev deploy blocks promotion to qa, and only a HEALTHY qa deploy can be promoted
  to prod.

### Lab `prod` — human-only

Agents never deploy prod. RBAC gives the agent's ServiceAccount no write access in `<app>-prod`
(`app-namespaces.sh` binds it `admin` in dev/qa only), and the guard denies `/deploy --target=prod`,
`deploy.sh prod`, `seed.sh prod` and any write to a `*-prod` namespace. Agents can still read prod's
pods, logs and events, but not its Secrets. So for lab prod this command prints the human's steps and
stops:

```bash
case "$TARGET" in prod)
  if [ -f deploy/k8s/app.env ] && [ ! -f deploy/k8s/overlays/prod/eks.env ]; then
    APP="$(sed -n 's/^APP=//p' deploy/k8s/app.env)"
    echo "⛔ /deploy --target=prod is a human step. Run, outside Claude:"
    echo "  0. once: .claude/templates/k8s/scripts/app-namespaces.sh $APP      # dev, qa and prod namespaces"
    echo "  1. check the qa deploy you are promoting is HEALTHY: tail -1 agent_state/deploy/qa/history.jsonl"
    echo "  2. scripts/k8s/deploy.sh prod      # admin kubeconfig; type $APP-prod to confirm"
    echo "     (CI: PROD_KUBECONFIG=<file> CONFIRM_PROD=$APP-prod scripts/k8s/deploy.sh prod)"
    echo "  3. commit deploy/k8s/overlays/prod/kustomization.yaml   # the release record (pinned digests)"
    exit 0
  fi ;;
esac
```

---

## Targets `staging` and `prod` — Amazon EKS (staging: agents through CI; prod: human or CI only)

For projects with `deploy/k8s/overlays/<env>/eks.env` (skill: `infrastructure/eks.md`), staging and
prod run the same kustomize base on EKS. With `overlays/prod/eks.env` present, `prod` means EKS and the
lab `<app>-prod` namespace is not used:
- **Images:** promoted by digest from qa, never rebuilt.
- **Database:** RDS PostgreSQL with the same two roles.
- **Credentials:** from AWS Secrets Manager (External Secrets Operator, Pod Identity).

**Staging is deployed by agents, through CI** (owner decision 2026-12-26): promote the digests, commit the
overlay, let the `deploy-eks` workflow deploy it and read its result. The workflow holds the cluster access;
agents have no EKS kubeconfig, so the by-hand route stays with the human.
**Agents never deploy prod.** The guard refuses it, and this command prints the human's steps and stops.

```bash
case "$TARGET" in staging)
  [ -f "deploy/k8s/overlays/staging/eks.env" ] || { echo "no EKS layer: deployment_agent instantiates it (Step 3h: instantiate.sh . <app> --eks)"; exit 1; }
  scripts/k8s/promote-eks.sh staging || exit 1            # needs the AWS CLI signed in; if it isn't, tell the user and stop
  git add deploy/k8s/overlays/staging && git commit -m "Release to staging" || exit 1
  # Push the way this project does (directly, or a pull request). Reaching main starts the workflow; or start it:
  #   gh workflow run deploy-eks.yml -f env=staging
  # Then wait for it (gh run watch --exit-status). A failed run is a failed deploy: report it, don't work around it.
  ;;
prod)
  [ -f "deploy/k8s/overlays/$TARGET/eks.env" ] || { echo "no EKS layer: deployment_agent instantiates it (Step 3h: instantiate.sh . <app> --eks)"; exit 1; }
  echo "⛔ /deploy --target=$TARGET is a human or CI step. Run, outside Claude:"
  echo "  1. scripts/k8s/promote-eks.sh $TARGET    # copy the verified digests into ECR, pin the overlay"
  echo "  2. commit deploy/k8s/overlays/$TARGET/   # the release record"
  echo "  3. CI: the deploy-eks workflow (prod: approve the run in the protected 'prod' environment)"
  echo "     or by hand: EKS_KUBECONFIG=<kubeconfig> scripts/k8s/deploy.sh $TARGET   (prod asks you to type <app>-prod@<sha>)"
  exit 0 ;;
esac
```

| | `staging` | `prod` |
|---|---|---|
| Images | qa's newest HEALTHY digests, copied into ECR by `promote-eks.sh staging` (same digest, verified) | staging's digests, only if ECR carries their `staging-healthy-<sha>` tag (set by a HEALTHY staging deploy) |
| Data | RDS for PostgreSQL (single-AZ), migrate + seed Jobs as the migrator | RDS Multi-AZ, deletion protection, 14-day backups |
| Confirmation | none: agents, a human or CI | **every time**: typed `<app>-prod@<sha>` on a terminal, or the approved run of the protected GitHub Environment `prod` in CI |
| URL | `https://<APP_HOST>` (ALB + ACM) | same |

- **Steps the script runs and refuses:** preflight (`eks.env` filled, `EKS_KUBECONFIG` is this env's
  cluster and never the lab's, digests exist in ECR), then render, `deploylib.py db-access` and
  `eks-policy`, apply, ExternalSecret sync, db-roles, migrate, seed, the app-role RLS check
  (`db-rls-check`, decision D-001), rollout, smoke over HTTPS, digest parity.
- **Evidence:** the same files as dev/qa (`agent_state/deploy/<env>/history.jsonl`,
  `last-deploy-status.json`), plus the ECR tag `<env>-healthy-<sha>`. In CI, `history.jsonl` is
  uploaded as a workflow artifact.
- **Health is a gate:** a DEGRADED or FAILED staging/prod deploy exits non-zero, writes the marker
  (which `/accept` and `/status` read), and never tags the images healthy.
- **First time (human, once):**
  1. Apply `infra/terraform/envs/state`.
  2. Apply `infra/terraform/envs/<env>` (`plan -out`, review, `apply`).
  3. Run `scripts/k8s/eks-outputs.sh <env>` and commit `eks.env`.
  4. Run `scripts/k8s/eks-bootstrap.sh <env>`, which installs ESO and the namespace, IngressClass and RBAC.
  5. In GitHub, create Environments `staging` and `prod`. Give `prod` required reviewers and restrict
     it to `main`. Set the variable `AWS_DEPLOY_ROLE_ARN` from `terraform output deploy_role_arn`.

---

## Step 0 — Pre-flight Checks

```bash
TARGET=${ARG_TARGET:-local}
echo "▶ Deploying to: $TARGET"
```

Read `docs/IMPLEMENTATION_GUIDELINES.md` §1 (Tech Stack), §3 (Component Inventory), §5 (Local Dev Environment): those sections only, by
line range (`grep -nE '^#+ ' docs/IMPLEMENTATION_GUIDELINES.md` lists where each starts).

### 0a: Service Discovery (DYNAMIC)

Read §3 Component Inventory and classify each service:
- **Stateless** (replicate per region): frontends, APIs, workers
- **Stateful** (per-region or replicated): databases, caches
- **Shared** (single instance): observability, infrastructure

Output: service topology table in deployment report.

### 0b: Port Allocation

Assign ports from `DEPLOY_PORT_BASE` (default 30000) with +5 increments:
- Region 1: base+0, base+5, base+10, ...
- Region 2 (HA only): base+15, base+20, base+25, ...
- Shared: base+30, base+35, ...

### 0c: Gate Check (non-local targets only)

- Latest phase gate must be passed: `agent_state/phases/*/gate.passed`
- All tests must be green: check latest test results
- No HIGH security findings outstanding
- For HA: verify both regions' health endpoints are configured

---

## Step 1 — Build

**Agent:** `deployment_agent`

Reads IMPLEMENTATION_GUIDELINES for build commands. Builds production artifacts:

```bash
# Docker build (if containerized — adjust per IMPLEMENTATION_GUIDELINES)
docker build --no-cache -t <project>:<version> .

# Or language-specific build:
# go build -o bin/app ./cmd/api
# npm run build
# python -m build
```

Verifies build succeeds.

### Build Failure Recovery (CLOSED LOOP)
On failure:
1. Surface error with context (compiler output, missing dependencies)
2. Attempt auto-fix: if error is a missing dependency, run `go mod tidy` / `npm install` / `pip install -r requirements.txt`
3. Re-run build (max 1 retry after auto-fix)
4. If still failing: STOP with clear error and suggest manual fix

---

## Step 2 — Database Migrations

**Agent:** Generated `migration_agent`

Runs pending migrations against the target database:

```bash
# Migration command from IMPLEMENTATION_GUIDELINES
# e.g. goose up, flyway migrate, alembic upgrade head, prisma migrate deploy
```

**Dry run:** shows pending migrations without applying.

### Migration Failure Recovery (CLOSED LOOP)
On failure:
1. STOP — do NOT proceed with deployment
2. Surface error with specific migration file and error message
3. If error is a connection/transient issue (timeout, connection refused):
   - Wait 5 seconds, retry migration (max 2 retries)
   - If still failing: surface connection issue and suggest checking DB status
4. If error is a schema conflict (duplicate column, constraint violation):
   - Surface the conflict with rollback command: `<migration_tool> down 1`
   - Do NOT auto-rollback — require user confirmation
5. Write migration status to `agent_state/reports/migration_status.md`

---

## Step 3 — Deploy

### Local
```bash
docker compose up -d
```

### Local Dev (with hot reload)
```bash
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d
```

### HA Local (multi-region with Route 53)
```bash
docker compose -f docker-compose.yml -f docker-compose.ha.yml up -d
# Wait for ALL regions healthy
# Verify Route 53 records + health checks
# If --failover-test: run scripts/failover-test.sh
```

### Deploy history (every target)
`/rollback` redeploys the previous HEALTHY build from history — for local/staging/prod too — so every
deploy appends one line in the same format `scripts/k8s/deploylib.py` writes for dev/qa:
```bash
mkdir -p "agent_state/deploy/${TARGET}"
python3 -c 'import json,sys,datetime; print(json.dumps({"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "env": sys.argv[1], "git_sha": sys.argv[2], "images": json.loads(sys.argv[3]), "mode": "deploy", "verdict": sys.argv[4]}))' \
  "${TARGET}" "$(git rev-parse --short=12 HEAD)" "${IMAGES_JSON:-{}}" "${VERDICT:-HEALTHY}" >> "agent_state/deploy/${TARGET}/history.jsonl"
```
(`IMAGES_JSON` = `{"<service>": "<repo>@sha256:<digest>"}` for containerized targets; `VERDICT` from Step 4/5.)

### Staging / Production
On Kubernetes projects these are the Amazon EKS targets above: staging through CI, prod human or CI only and
confirmed every time. On a project whose IMPLEMENTATION_GUIDELINES §11 names another platform, the same rules hold:
**agents may deploy staging; prod needs the human's explicit confirmation.** Deploy recorded digests, never
a fresh build, and leave prod's commands for the human.

---

## Step 4 — Health Check

After deployment, verify services are healthy:

```bash
# Health check endpoint (from IMPLEMENTATION_GUIDELINES)
curl -f http://localhost:<PORT>/health || curl -f http://localhost:<PORT>/api/v1/health
```

### Health Check Recovery (CLOSED LOOP)

1. Wait up to 60s for healthy status (poll every 5s)
2. If unhealthy after 60s:
   - Print container logs: `docker logs --tail 50 <container>`
   - Diagnose: check for common issues (port conflict, missing env var, crash loop)
   - If crash loop detected: `docker restart <container>`, wait 30s more (1 retry)
   - If port conflict: surface specific port and conflicting process
3. If still unhealthy after retry:
   - Surface rollback steps:
     ```
     ⛔ Health check failed after retry
     Rollback: docker compose down && git checkout phase-${PHASE}-complete -- docker-compose.yml && docker compose up -d
     Logs: docker logs <container>
     ```
4. Write deployment status to `agent_state/reports/deploy_status.md`

---

## Step 4b — Observability Setup (first deploy to staging/prod only)

**Agent:** `observability_agent`
**When:** Deploying to staging or prod for the first time (`TARGET != local`)

Reads observability config from `docs/IMPLEMENTATION_GUIDELINES.md` §Observability. Verifies:
- Log aggregation is configured and receiving logs
- Metrics endpoints are reachable
- Traces (if configured) are being emitted

Output: `agent_state/reports/observability_setup.md` with pass/fail per check.

---

## Step 4c — CI/CD Pipeline Setup (first deploy only)

**Agent:** `ci_cd_agent`
**When:** `agent_state/reports/cicd_setup.md` does not yet exist (first time only)

Reads CI/CD config from `docs/IMPLEMENTATION_GUIDELINES.md` §CI/CD. Generates or validates:
- Pipeline configuration file (`.github/workflows/`, `.gitlab-ci.yml`, etc.)
- Required environment variables and secrets
- Deploy triggers and environment protection rules

Output: `agent_state/reports/cicd_setup.md`

---

## Step 4d — Reliability / SLO Validation (staging or prod)

**Agent:** `reliability_agent`
**When:** Deploying to staging or prod (`TARGET != local`) AND the project has SLOs defined (a prior
`/plan` Step 3b produced `reliability_review.md`, or NFR-PERF-*/availability targets exist).

Validates the DEPLOYED system against the SLIs/SLOs and error budgets it defined at design time:
health/readiness/liveness endpoints respond correctly, timeout/retry/circuit-breaker behavior is
active, and the SLO measurement (metrics/probes) is wired. Confirms runbook stubs exist for the
top failure modes.

Output: `agent_state/reports/reliability_validation.md` (+ `.json`). BLOCKING findings cap release
readiness at NOT READY (same treatment as an unhealthy deploy).

---

## Step 5 — Post-Deploy Health Validation

After successful deployment, verify the application actually works beyond the basic health endpoint:

1. **Endpoint health check** — curl every route in the phase manifest's `api_routes[]`
   - GET endpoints: verify 200 status + response has expected shape
   - Authenticated endpoints: use test credentials from seed data
   - Timeout: 10s per endpoint
   - Record: status code, response time, response body shape

2. **Contract shape validation** — for each endpoint response:
   - Compare against `data-contracts.md` TypeScript interfaces
   - Verify list endpoints return arrays, single endpoints return objects
   - Verify required fields are present and non-null
   - Flag any CONTRACT_VIOLATION

3. **Performance baseline** — record p95 response times per endpoint
   - Write to `agent_state/deploy/health-check-<timestamp>.json`
   - If a previous health check exists: compare response times
   - If >2x slower than previous deploy: WARNING — investigate before declaring success

4. **On failure:**
   - Surface specific endpoint + failure reason
   - Recommend: `/rollback` or targeted fix + redeploy
   - Do NOT auto-rollback (user decides)
   - Write failure details to health report for debugging
   - **Write a durable status marker so the DEGRADED verdict propagates:**
     ```bash
     mkdir -p agent_state/deploy
     echo "{\"target\":\"${TARGET}\",\"status\":\"DEGRADED\",\"ts\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\",\"failing\":\"<endpoints>\"}" \
       > agent_state/deploy/last-deploy-status.json
     ```

### Health is a gate, not just a signal

An unhealthy deploy must not silently be treated as "done." Enforce by target:

- **`--target=staging` or `--target=production`:** an unhealthy deploy is a HARD STOP.
  `exit 1` after writing the DEGRADED marker and rollback recommendation. Do NOT report the deploy
  as successful. A degraded prod deploy is an incident, not a warning.
- **`--target=local`:** surface DEGRADED and write the marker, but you may proceed (local iteration).
  The marker is what makes it non-silent: `/accept` reads `last-deploy-status.json` and caps release
  readiness at NOT READY when status is DEGRADED (accept.md Step 0a), and `/status` surfaces it under
  OPEN ISSUES. So "proceed locally" never becomes "shipped unnoticed."

Output: `agent_state/deploy/health-report.md`

```markdown
# Post-Deploy Health Report — <timestamp>

## Endpoint Validation
| Endpoint | Status | Response Time | Contract | Result |
|----------|--------|---------------|----------|--------|
| GET /api/v1/health | 200 | 12ms | — | ✅ |
| GET /api/v1/users | 200 | 45ms | ✅ valid | ✅ |
| POST /api/v1/auth | 200 | 80ms | ✅ valid | ✅ |

## Performance Comparison (vs previous deploy)
| Endpoint | Previous p95 | Current p95 | Delta | Status |
|----------|-------------|-------------|-------|--------|

## Failures
[None | list with reproduction details]

## Verdict
HEALTHY — all endpoints responding, contracts valid, performance within bounds
DEGRADED — N endpoints failing or N contract violations (see above)
```

---

## Step 6 — Report

```
✅ Deployment complete — target: <TARGET>

  Build:      ✅ <image>:<version>
  Migrations: ✅ N migrations applied (or: N already up to date)
  Services:   ✅ all healthy

  Endpoints:
    API:  http://localhost:<PORT>/api/v1/
    UI:   http://localhost:<UI_PORT>/        (if frontend)
    Docs: http://localhost:<PORT>/api/docs   (if OpenAPI enabled)

  (or for non-local targets: deployed URLs)
```
