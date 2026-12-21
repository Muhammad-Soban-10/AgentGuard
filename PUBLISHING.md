# Repository and release checklist

The project is an internal deliverable. Keep repository access private. Review the contributor agreement and confirm distribution rights before changing visibility, adding collaborators or sharing exports.

## Before pushing changes

- Review the staged paths with `git diff --cached --name-status`. Check the actual diff for local settings and personal data.
- Keep `.env`, `data/model.env`, model weights, uploaded documents, database dumps, backups and generated dependencies outside Git. The example settings and Keycloak realm contain local demo values.
- Use synthetic inputs for screenshots, reports and regression tests. The redaction corpus intentionally includes credential-shaped test strings.
- Run the relevant [validation checks](VALIDATION.md). If an API changes, review the exported contracts and check compatibility.

## Before a release

- Run the full CI workflow and review failures, skipped checks and dependency reports.
- Test a fresh checkout with Docker Desktop. Check the Aurora answer, its supporting passage and document removal.
- Check links to the setup guide, screenshots and PDF. Update the report when results change.
- Inspect the release contents and checksums before transferring them to an approved recipient.
