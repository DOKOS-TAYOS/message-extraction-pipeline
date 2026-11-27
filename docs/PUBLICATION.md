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

Local verification of the clean snapshot used a fresh Python 3.12 environment,
the full test suite, the dependency license inventory and a scan for secrets
and confidential data. See the [verification guide](VERIFICATION.md).

Before publication, verify GitHub Actions on the exact launch commit and
repeat the Git and hosted-data review for any records created since the
initial push. Confirm that the intended source and current settings are
ready for the visibility change.
[GitHub visibility consequences](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility).

## Licensing and prior image findings

The inherited dependency audit reviewed resolved Python distributions and
bundled notices. MIT remains suitable for the original application.
The audit confirmed the dev-only pytest fix in 9.0.3. A prior pip-audit
run on each resolved Linux and Windows inventory found no known
vulnerabilities after the update.
[Dependency inventory and redistribution obligations](DEPENDENCIES.md).

The prior Trivy 0.76.2 scan covered Linux amd64 images. The application
image contained 225 Debian vulnerability records (54 high) and six
bundled pip records. The Caddy image contained 11 Alpine and 10 Go records
(two high total). Both scans reported zero critical findings. The prior
scan counts describe the images examined at the time. Build and rescan
the exact images you intend to deploy or distribute, then triage the
findings. The live pilot, workbook compatibility, restore testing and
applicable privacy checks also remain open.

## GitHub safeguards

Use the dependency graph and Dependabot alerts and security updates.
The version-update configuration covers pip, Docker and GitHub Actions.
Keep Actions workflow permissions read-only, restrict external contributor
workflows and keep production credentials out of CI.

Apply the following settings when GitHub makes them available on this
repository:

1. In **Settings → Advanced Security**, enable secret scanning and push
   protection. Under **CodeQL analysis**, select **Set up → Default**,
   confirm Python and verify the first analysis. Enable private vulnerability
   reporting and review Dependabot, code scanning, secret scanning and
   advisory results independently.
2. In **Settings → Branches**, protect main against deletion and force
   pushes. Require PRs and the successful GitHub Actions test check from
   the Tests workflow. Verify the rule on a current PR.
3. In **Settings → Actions → General**, require approval for all outside
   collaborators while keeping the default token read-only.

[GitHub security settings](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-security-and-analysis-settings-for-your-repository).
