# Public launch preparation

Keep Message Extraction Pipeline private until the maintainer explicitly
approves publication. The planned release contains MIT-licensed source code
and documentation. Wheels, executables and container images require their
own redistribution review.

## Clean repository verification

The initial commit contains an export of the verified source and updated
release documentation. It starts a new Git history using the maintainer's
verified GitHub noreply address. Prior Git objects, hosted records, local
configuration and audit files were excluded from the export.

That initial-snapshot review does not establish that every later commit or
GitHub record is free of personal information. The latest full-reference
review found a personal, non-noreply address in historical commit metadata.
This remains a publication blocker. Do not publish this history unless the
maintainer separately approves an appropriate remediation. This audit did not
rewrite Git history.

Local verification of the clean snapshot used a fresh Python 3.12 environment,
the full test suite, the dependency license inventory and a scan for secrets
and confidential data. See the [verification guide](VERIFICATION.md).

Before publication, verify GitHub Actions on the exact launch commit and
repeat the Git and hosted-data review for any records created since the
initial push. Confirm that the intended source and current settings are
ready for the visibility change.

Final pre-publication checklist:

- [ ] Verify the intended main commit and all four platform/version test jobs, Ruff, Gitleaks and applicable dependency/image checks.
- [ ] Inspect all Git refs and historical objects for credentials, personal information and confidential business material; a scan of the current tree is not sufficient.
- [ ] Inspect PRs, issues, discussions, attachments, releases, Actions logs and artifacts, and commit author metadata. Review repository access and settings. Rotate any exposed credentials at the provider; deletion alone does not revoke them.
- [ ] Confirm that no customer data, private catalog, database, backup, `.env`, live tunnel address or Site secret is included. Use only synthetic examples in public documentation and screenshots.
- [ ] Confirm ownership and redistribution rights for the source, and explicitly approve changing visibility. Keep the backend and any operator Site private and authenticated independently of repository visibility.
- [ ] After publication, verify anonymous clone access and enable the safeguards below as supported by the repository plan.
[GitHub visibility consequences](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility).

## Private-repository audit update (2026-11-29)

- Local `main` and `origin/main` matched at
  `cea6ce917510f0a0eafc2f1f2a4345dff406d510` before this documentation update.
  The post-merge [Tests run](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/46287043092)
  passed all four Windows/Linux and Python 3.12/3.13 jobs, Ruff and the
  full-history Gitleaks step.
- The [dependency and image audit](https://github.com/DOKOS-TAYOS/message-extraction-pipeline/actions/runs/46286099564)
  passed at `d5c50d3`. It was not triggered for `cea6ce9`: that commit changed
  documentation and a test file, outside the audit workflow's path filters.
  The previous run audited resolved Python dependencies and both built images;
  its known Caddy findings remain documented above and in `SECURITY.md`.
- The hosted repository listed nine pull requests, all merged, and no open
  pull requests, releases, separate issues or discussions. Discussions are
  disabled. The Actions API returned no artifacts. I checked the final Tests
  logs and latest dependency/image audit logs; older retained run logs were not
  exhaustively fetched and scanned.
- The available Dependabot alerts endpoint returned zero alerts, and automated
  security fixes are enabled. GitHub reports code scanning is not enabled and
  secret scanning is disabled. The private advisory surface was unavailable
  through the authenticated API, so no zero-finding claim is made for it.
- The repository remains private. The API returned one collaborator and no
  team grants. Repository Actions has no configured secrets, variables or
  environments; only names and configuration were inspected. The default
  workflow token permission is read-only. All Actions are allowed and SHA
  pinning is not required. Branch-protection settings are unavailable for this
  private repository plan.
- All nine pull requests were merged with no open work depending on their
  branches. Stale local remote-tracking refs were pruned, and the merged PR #9
  branch was deleted. `main` was not changed by that cleanup.

Keep the repository private until the historical author metadata issue is
resolved through a separately approved publication approach. Before changing
visibility, also review older retained Actions logs and confirm the safeguards
available on the destination plan. Never copy the personal address into public
documentation or issue text.

## Licensing and prior image findings

The inherited dependency audit reviewed resolved Python distributions and
bundled notices. MIT remains suitable for the original application.
The audit confirmed the dev-only pytest fix in 9.0.3. A prior pip-audit
run on each resolved Linux and Windows inventory found no known
vulnerabilities after the update.
[Dependency inventory and redistribution obligations](DEPENDENCIES.md).

The [image audit](VERIFICATION.md) records the new scans and the
[security guide](SECURITY.md) explains the residual Caddy findings.

- **Source-only publication** depends on CI for the launch commit, a final
  privacy check and maintainer approval.
- **Binary and image distribution** requires fresh digest-specific scanning,
  review of the residual findings and third-party redistribution obligations.
- **Real customer orders** require the live provider and WhatsApp pilot,
  workbook compatibility, restore testing on the intended infrastructure and
  applicable privacy checks.

## GitHub safeguards

Use the dependency graph and Dependabot alerts and security updates.
The version-update configuration covers pip, Docker and GitHub Actions.
Keep Actions workflow permissions read-only, restrict external contributor
workflows and keep production credentials out of CI.

The current private plan restricts the controls below. Apply them when the repository becomes eligible, following separate publication approval.

1. In **Settings → Advanced Security**, enable secret scanning and push
   protection. Under **CodeQL analysis**, select **Set up → Default**,
   confirm Python and verify the first analysis. Enable private vulnerability
   reporting and review Dependabot, code scanning, secret scanning and
   advisory results independently.
2. In **Settings → Branches**, protect main against deletion and force
   pushes. Require PRs, the four platform/version test jobs and
   quality-and-secrets from the Tests workflow. Keep the path-filtered
   audit job conditional. Verify the exact names on a current PR.
3. In **Settings → Actions → General**, require approval for all outside
   collaborators while keeping the default token read-only.

[GitHub security settings](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-security-and-analysis-settings-for-your-repository).
