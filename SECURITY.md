# Security and data handling

AgentGuard is a local demonstration. Use synthetic documents and fictional transactions. The Compose setup uses local HTTP, shared demo credentials and loopback port bindings. Keep the services on your own machine.

## Data retained locally

PostgreSQL stores extracted document text. People using the same demo account share its library. Removing a document clears its passages from the library. Earlier backups and audit records may remain. The launcher puts the model and a generated service token under `data/`.

## Reporting a concern

Contact the repository owner privately. Include the affected commit, component, expected result and observed behavior. Use a minimal synthetic example. Remove tokens, uploaded content and personal information from logs and screenshots.

If a real credential enters version control, revoke or rotate it promptly and notify the owner. Removing the file alone leaves earlier commits intact.
