---
command: review
description: Run code review on current changes or a specific phase. Style + architecture + security.
arguments:
  - name: phase
    required: false
    description: "Phase to review. Omit to review uncommitted changes."
  - name: security_only
    required: false
    default: false
    description: "Run security review only"
  - name: arch_only
    required: false
    default: false
    description: "Run architecture review only"
  - name: isolation_only
    required: false
    default: false
    description: "Run tenant isolation verification only"
---

# /review — Code Review

> **Spawning agents:** follow `~/.claude/skills/core/child-returns.md`. Wait for every agent you spawn before using its result, and act on its first line: `NEEDS_INPUT` (ask the user, or record a default under `--auto`), `NEEDS_DECISION <topic>` (run `debate_moderator`, then relaunch the agent with the decision), or a progress note (re-spawn it, at most twice).

Runs the four-layer review pipeline: style/idioms → architecture compliance → tenant isolation → security.

---

## Step 0 — Determine Scope

```bash
if [ -n "$ARG_PHASE" ]; then
  # Review all code produced in the specified phase (from manifest artifacts)
  SCOPE=$(cat agent_state/phases/${ARG_PHASE}/manifest.json | jq -r '.artifacts.code[]')
else
  # Review uncommitted changes
  SCOPE=$(git diff --name-only HEAD)
fi
echo "Review scope: $SCOPE"
```

Load context (the reviewers get the BRD, guidelines and spec text in their own briefs, so don't open those documents for them; name the
phase and the component in each prompt):
- `agent_state/agent_registry.json` (for active skill packs)

---

## Step 0.5 — Spec Compliance (if phase specified)

**Runs when:** `$ARG_PHASE` is set (reviewing a phase, not just uncommitted changes)
**Skip when:** reviewing uncommitted changes (no specs to compare against)

Independently verify the implementation matches the phase specs. Uses explicit distrust:
> "The implementer's manifest reports success. Verify everything independently by reading the actual code."

Checks:
- Every interface contract in specs has a matching implementation
- Every behavior described in spec flow sections is implemented (not stubbed)
- Every edge case in specs has handling code
- API contracts match wireframe API bindings (if UI phase)

On mismatch: log as `spec_deviation` with file, expected, actual.

Writes: `agent_state/review/spec_compliance_review.md`

---

## Step 1 — Correctness (`code_reviewer_I`)

**Agent:** `code_reviewer_I`
**Reads:** the changed code with its callers (`sdlc-graph.py diff-context --base <sha>`, then `consumers <symbol>`), Design Constraints, and the spec if there is one

Checks:
- Logic, boundary and state errors; concurrency, transactions, partial failure, retries, resource leaks
- Swallowed errors, unchecked casts and nulls on reachable paths
- **Security-adjacent idioms (checked first, BLOCKING):**
  - Auth context extracted but actor discarded (`_, ok` pattern; result thrown away)
  - Unsafe double-cast (`as unknown as` in TypeScript; bare type assertion without comma-ok in Go)
  - Raw error messages (`err.Error()`, `exception.message`) in HTTP responses
  - Placeholder values in privileged actions (approve, reject)
- Breaches of IMPLEMENTATION_GUIDELINES §Design Constraints

Naming, formatting and unused code are the linter's job; run the project's lint command and report its result.

Severity: BLOCKING (must fix) / WARNING (should fix) / INFO (consider)

Writes: `agent_state/review/code_review_I.md`

---

## Step 2 — Architecture Compliance (`code_reviewer_II`)

**Agent:** `code_reviewer_II`
**Reads:** `docs/IMPLEMENTATION_GUIDELINES.md`

Checks:
- **Authorization chain integrity (checked first, VIOLATION):**
  - Every service method with resource ID has tenantID in signature
  - tenantID forwarded from handler through service into every data access call
  - In-memory stores for multi-tenant data have ownership check on every read
  - In-memory stores have concurrency protection (mutex/lock)
- Repository pattern respected (no direct DB in handlers)
- API versioning convention followed
- Service layer has no framework-specific types
- Dependency direction (domain ← service ← handler, never reversed)
- No circular dependencies
- Component boundaries respected (from component inventory)

Writes: `agent_state/review/code_review_II.md`

---

## Step 2.5 — Tenant Isolation Verification (`tenant_isolation_verifier`)

**Agent:** `tenant_isolation_verifier`
**Runs:** In parallel with Step 2, or immediately after if sequential

This is a single-purpose mechanical tracer. For every route that accepts a resource ID parameter:

1. Confirms auth context extraction result is NOT discarded
2. Traces tenantID from auth context into every service call
3. Traces tenantID from service signature into every data access call
4. Confirms data access WHERE clause includes ownership predicate
5. For in-memory stores: confirms ownership check before returning data

Produces a per-route PASS/FAIL table.

**CRITICAL findings block the phase gate immediately.** Do not proceed to Step 3 if any route fails.

Writes: `agent_state/review/tenant_isolation.md`

---

## Step 3 — Security (`security_reviewer`)

**Agent:** `security_reviewer`
**Reads:** `~/.claude/skills/core/security-owasp.md`, IMPLEMENTATION_GUIDELINES, `agent_state/review/tenant_isolation.md`

Checks (adversarial property verification + OWASP Top 10):
- **IDOR chain trace** — for every ID-based route, tenantID flows from auth context through every data access (references tenant_isolation.md)
- **In-memory store audit** — multi-tenant stores have ownership check and concurrency protection
- **Response leakage** — no `err.Error()` or internal details in API error responses
- **Frontend/backend limit drift** — query param names and value ranges match between frontend client and backend handler
- **Unsafe casts** — `as unknown as` (TypeScript), unguarded type assertions
- **Query validation completeness** — if project has SQL builder: allowlist wired into validation, UNION/INTO/RETURNING in blocklist
- Input validation at all API boundaries
- Auth checks on all protected routes; token validated (expiry + signature + claims)
- No secrets in code; PII not logged
- CORS policy explicitly configured; not wildcard
- CSRF protection on state-changing endpoints
- Rate limiting on auth endpoints

Severity: HIGH (blocking), MEDIUM (should fix), LOW (informational)

Writes: `agent_state/review/security_review.md`

---

## Step 4 — Report

```
Code Review Results

  Style & Idioms:       PASS / N warnings / N blocking
  Architecture:         PASS / N violations
  Tenant Isolation:     PASS / N CRITICAL (gate blocked if any)
  Security:             PASS / N HIGH / N MEDIUM / N LOW

  Blocking issues (must fix before merge):
    ❌ [file:line] <issue> — <recommendation>

  Warnings (should fix):
    ⚠  [file:line] <issue> — <recommendation>

  Reports:
    agent_state/review/code_review_I.md
    agent_state/review/code_review_II.md
    agent_state/review/tenant_isolation.md
    agent_state/review/security_review.md
```

**Gate policy:**
- CRITICAL tenant isolation findings → phase gate BLOCKED immediately; fix before proceeding
- HIGH security findings → phase gate BLOCKED; must fix before merge
- BLOCKING style issues → phase gate BLOCKED; must fix before merge
- VIOLATION architecture findings → phase gate BLOCKED; must fix before merge

---

## Step 5 — Fix and Re-Verify Loop (CLOSED LOOP)

**When:** ANY BLOCKING, VIOLATION, CRITICAL, or HIGH findings exist from Steps 1-3

This step converts `/review` from a read-only reporter into a **closed feedback loop**.

### Iteration Protocol

```
For each BLOCKING/CRITICAL/HIGH finding:
  1. Route finding to the appropriate implementation agent:
     - Style/idiom → backend_developer or ui_developer (depending on file)
     - Architecture → backend_developer or api_developer
     - Tenant isolation → api_developer + backend_developer
     - Security → security-relevant agent (whoever owns the file)
  2. Agent fixes the specific issue (targeted fix, not refactor)
  3. Re-run ONLY the reviewer that found the issue (not all reviewers)
  4. If fixed → mark as RESOLVED in report
  5. If still failing → retry (max 2 rounds total per finding)
  6. After 2 rounds: log as unresolved in report
```

### Max Iteration Limits
- **Per finding:** 2 fix-and-verify rounds
- **Per review session:** 10 total fix cycles (across all findings)
- **If limit exceeded:** Stop fixing, report remaining blockers with `⚠ UNRESOLVED after max retries`

### Updated Report (after iteration)

```
Code Review Results (after fix iteration)

  Style & Idioms:       PASS — 2 BLOCKING fixed (round 1: 1, round 2: 1)
  Architecture:         PASS — 1 VIOLATION fixed
  Tenant Isolation:     PASS — 0 CRITICAL
  Security:             1 HIGH unresolved after 2 rounds

  Fixed in this session:
    ✅ [file:line] <issue> — fixed in round N
    ✅ [file:line] <issue> — fixed in round N

  Remaining blockers:
    ❌ [file:line] <issue> — unresolved after 2 attempts

  Reports:
    agent_state/review/code_review_I.md (updated)
    agent_state/review/code_review_II.md (updated)
    agent_state/review/tenant_isolation.md (updated)
    agent_state/review/security_review.md (updated)
```

**Anti-rationalization:** "The fix looks right, no need to re-run the reviewer" → Wrong. The reviewer must independently verify. Authors don't catch their own mistakes.
