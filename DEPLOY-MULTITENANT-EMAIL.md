# Trexantiri: database migration and credential emails

The app release remains compatible with a single-center database. A PostgreSQL
administrator must run the one-time schema migration to enable tenant isolation;
the restricted application account cannot grant itself those privileges.
`MULTI_TENANT=true` is an optional strict startup guard, not a way to bypass
the required database migration.

## Container deployment migration

1. Confirm the latest tested application release is running, and that your
   local fallback application also supports multi-tenant operation. Make an
   independent off-host backup before migration.
2. Stop the application, backup scheduler, and public ingress (if any).
   Keep PostgreSQL running. Verify no application clients remain connected.
3. Create a separate temporary Compose application with
   [compose-qnap-migration.example.yml](compose-qnap-migration.example.yml).
   Set its external network to the existing database network and set its
   backup mount to the existing backup directory. Supply the existing database
   administrator credential and a new strong backup-only credential **locally**
   in the container UI. Do not commit any filled configuration or secrets.
   Confirm that the application and backup scheduler have been stopped.
4. The job takes a database dump, restores it into a disposable database for
   verification, and removes only the disposable database. It applies the
   additive email migration and then the tenant migration. Existing data
   belongs to the first center; existing sessions are invalidated. Wait for
   exit code zero; do not continue if a step fails. Preserve the dump.
5. Configure the existing application service environment (locally):
   ```yaml
   MULTI_TENANT: "true"
   SUPER_ADMIN_USERNAME: "platformadmin"
   SUPER_ADMIN_PASSWORD: ""
   ```
   Choose a unique, strong initial platform administrator password. Configure
   the existing backup service to use the restricted `dispatch_backup` role
   and the backup credential set during migration. Do not change data volumes
   or existing database application credentials. Restart the application
   and backup service, delete the temporary migration job (not data or
   backup storage), and verify the health check reports `tenant_mode: true`.
   Log in as platform administrator and change the initial password. Verify
   a subsequent scheduled backup before resuming public access.

For existing multi-tenant installations without email support, apply the
additive [002-user-email.sql](migrations/002-user-email.sql) as a database
administrator before the new application starts. The application adds the
email column automatically in legacy mode. For the complete migration
and rollback procedure, consult the existing migration guide.

## SMTP configuration

Configure the application service's environment locally; do not put real
credentials in version control.

```yaml
SMTP_HOST: ""
SMTP_PORT: "587"
SMTP_SECURITY: "starttls"
SMTP_USERNAME: ""
SMTP_PASSWORD: ""
SMTP_FROM: ""
```

Use a dedicated sender's SMTP credential rather than a personal password.
For implicit TLS use `SMTP_SECURITY: "ssl"` with provider's appropriate port.
Both modes require TLS certificate validation. A configured HTTPS
`PUBLIC_URL` is included in credential emails.

An administrator can set the recipient email when creating or editing an
account. On account creation or password reset, a temporary password is sent
after the database transaction has committed; first-login password change is
mandatory. Successful SMTP acceptance hides the password from the response.
SMTP acceptance does not guarantee inbox delivery. For missing addresses,
missing configuration or SMTP errors, the UI explicitly shows a fallback
temporary password; the previous password has been invalidated. Reset again
after fixing the problem. CSV bulk import retains its existing manual
credential-export flow. Add email addresses to pre-existing accounts
before using automatic reset emails.
