# Clanker Compliance Tracker

Source of truth reviewed: **official Hack Club Clanker page**
`https://clanker.hackclub.com/`, fetched 2026-12-21.
Re-check the page before submission; program rules may change.

Official rules captured at review time (paraphrased with key quoted terms):

- Build anything; work on it for 3 hours; Hackatime keeps count; ship and choose
  an AI plan. Plans start at 3 hours for a $20/month plan; larger plans scale
  (for example $100 = 20h, $200 = 40h). Exact eligible plans and terms must be
  verified on the official site at submission time.
- Eligibility: "You have to be 13 to 18 years old."
- Project can be hardware or software.
- "It has to be open source: a public repo with a README and more than one
  commit."
- "It has to be a personal project, something you build because you want it to
  exist. Nothing made for school, and no paid work."
- Hours: counted with Hackatime, starting **December 14, 2026**.
- Shipping: "it has to work, and anyone has to be able to try it from a link
  without building it themselves. A video doesn't count for software."
- On shipping, Clanker asks for a screenshot, name, birthday and address.

Statuses used: `VERIFIED`, `INCOMPLETE`, `BLOCKED`, `REQUIRES HUMAN ACTION`.
Compliance is never claimed without evidence.

---

## Requirement checklist

### 1. Official rules reviewed
- **Required:** Use the current official Hack Club Clanker rules.
- **Status:** VERIFIED
- **Evidence:** Official page fetched 2026-12-21 at
  `https://clanker.hackclub.com/`; rules above recorded from that page.
- **Remaining:** Re-fetch and re-check before submission; note program end date
  shown as December 31 on the page.
- **Human action:** Not needed now; verify at submission time.

### 2. Age eligibility (13–18)
- **Required:** Participant must be 13 to 18 years old.
- **Status:** REQUIRES HUMAN ACTION
- **Evidence:** Not verifiable from repository; personal eligibility cannot be
  established from code.
- **Remaining:** Human must confirm eligibility.
- **Human action:** Yes.

### 3. Public open-source repository
- **Required:** Public repository with open-source project.
- **Status:** VERIFIED
- **Evidence:** GitHub API
  `https://api.github.com/repos/skidadelpiladel/CachyPilot` returned
  `"private": false`, `"visibility": "public"`, URL
  `https://github.com/skidadelpiladel/CachyPilot`. `pyproject.toml` declares
  MIT license metadata and the root `LICENSE` file contains the MIT text.
- **Remaining:** Optionally add a GitHub repository description to make the
  project purpose clearer (not required to prove public visibility).
- **Human action:** No for visibility; optional metadata improvement.

### 4. README present
- **Required:** Repository README.
- **Status:** VERIFIED
- **Evidence:** Root `README.md` exists and documents capabilities, update
  detection, simulated-only execution architecture, safety model, limitations
  and project structure.
- **Remaining:** Keep README synchronized with behavior.
- **Human action:** No.

### 5. More than one meaningful commit
- **Required:** Public repo with more than one commit.
- **Status:** VERIFIED
- **Evidence:** Remote `origin` default branch `main` was verified via
  `git ls-remote --heads origin` at commit `3f9690c` (after commits `0d0ce84`,
  `3109d7b`, `3f9690c`); local and remote history contains multiple meaningful
  commits. Subsequent verified tasks are committed and pushed as they complete.
- **Remaining:** Keep committing each coherent verified task separately.
- **Human action:** No (agent authorized to commit and push).

### 6. Personal project
- **Required:** Personal project, not school work or paid work.
- **Status:** REQUIRES HUMAN ACTION
- **Evidence:** Repository is not a fork and is owned by an individual account;
  repository evidence alone cannot prove personal motivation or exclude school/
  paid work.
- **Remaining:** Human must attest that it is a personal project.
- **Human action:** Yes.

### 7. Application works
- **Required:** Shipped project has to work.
- **Status:** VERIFIED (read-only/simulation scope)
- **Evidence:** `uv run pytest` passed 337 tests; Ruff lint/format and lock
  checks passed at last update. Application is an explicitly read-only update
  manager; real package execution is intentionally unimplemented and clearly
  labelled simulation-only. Manual/visual desktop verification still needed
  before release claim.
- **Remaining:** Verify GUI behavior interactively/visually on Linux and keep
  tests passing as work continues.
- **Human action:** No for automated verification; manual QA recommended.

### 8. Publicly accessible application or usable demonstration
- **Required:** Anyone must be able to try it from a link without building it
  themselves. A video does not count for software.
- **Status:** INCOMPLETE (currently blocked on distribution decision)
- **Evidence:** Source code is public, but no hosted demo, downloadable binary,
  package, or try-it link exists in the repository; it is a native PySide6
  Linux desktop app and has no release artifacts.
- **Remaining:** Provide a runnable public artifact/link (for example a reviewed
  release/AppImage or an accessible demo environment) that does not require the
  user to build from source. Publishing a GitHub release requires explicit
  human approval under project policy.
- **Human action:** Yes — choose and approve the distribution/demo method.

### 9. Genuine screenshot of the running application
- **Required:** On shipping, Clanker asks for a screenshot.
- **Status:** REQUIRES HUMAN ACTION / INCOMPLETE
- **Evidence:** No screenshot image exists in the repository. Screenshots must
  be genuine captures of the running application; never fabricate one.
- **Remaining:** Capture a real screenshot of the running app for submission
  (and optionally add documentation screenshots after visual QA).
- **Human action:** Yes for submission details; screenshot capture must be from
  the actual running app.

### 10. At least three qualifying hours of Hackatime activity
- **Required:** 3 hours of work for a $20 plan (more for larger plans), counted
  with Hackatime starting December 14, 2026.
- **Status:** REQUIRES HUMAN ACTION
- **Evidence:** Hackatime activity is external account data and cannot be
  verified from this repository. No Hackatime data is present.
- **Remaining:** Confirm Hackatime is tracking this project and has at least the
  required qualifying hours; never fabricate activity. Selected AI plan must
  match the hours logged.
- **Human action:** Yes.

### 11. Accurate project description
- **Required:** Honest, accurate description of the project for repo/submission.
- **Status:** INCOMPLETE
- **Evidence:** `README.md` accurately describes a read-only update manager and
  simulation-only execution. The GitHub API currently reports repository
  `description: null`; the Clanker submission form has not been completed.
- **Remaining:** Keep README accurate; add a short accurate GitHub repository
  description (settings change requires approval) and use an accurate
  description when submitting.
- **Human action:** Yes for GitHub metadata/submission text.

### 12. Shipping, AI plan choice and submission rules
- **Required:** Ship through the official process, choose an eligible AI plan,
  provide requested personal details, and follow current submission rules.
- **Status:** REQUIRES HUMAN ACTION
- **Evidence:** Project has not been submitted. Submission requires personal
  details (name, birthday, address), plan selection and external form access.
- **Remaining:** Human selects plan, provides requested personal details,
  captures/approves screenshot and submits via official Clanker flow. Do not
  submit automatically.
- **Human action:** Yes.

### 13. No fabricated evidence
- **Required:** Never invent Hackatime time, screenshots, demo links or
  compliance claims.
- **Status:** VERIFIED
- **Evidence:** This tracker records only repository/API/test facts and marks
  unverifiable items for human action.
- **Remaining:** Maintain this discipline in future updates.
- **Human action:** No.

---

## Web demonstration hosting

The browser demonstration is a separate static site under `web/`. A GitHub
Actions workflow deploys that directory to GitHub Pages on pushes to
`feature/update-detection`; no backend or system package commands are used.
GitHub Pages must be enabled manually with **Settings → Pages → Build and
deployment → Source → GitHub Actions**. The expected URL is
`https://skidadelpiladel.github.io/CachyPilot/`; do not claim deployment until
the workflow succeeds and the URL is reachable. This site does not distribute
or replace the native desktop application.

## Human actions needed before submission

1. Confirm age eligibility and personal-project status.
2. Ensure Hackatime has tracked at least 3 qualifying hours (or the amount for
   the chosen plan) since December 14, 2026; choose an AI plan accordingly.
3. Decide and approve a public try-it distribution/demo method for the native
   Linux app.
4. Capture a genuine screenshot of the running app and provide name, birthday
   and address in the official submission flow.
5. Re-check the official Clanker page/rules and submit when ready.

The agent will not submit the project, publish releases, change GitHub settings
or fabricate any required evidence without explicit approval.
