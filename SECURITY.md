# Security and trust boundary

Use trusted synthetic SQL only. Review fixtures, saved cases and SQL transcripts as executable code. A disposable cluster limits accidental contact with live databases. It cannot contain hostile queries. A process running under the same OS account can access private sockets. Use a separate non-root account or a short-lived container with no credentials, no network and no sensitive mounts.

The coordinator creates a private socket directory under /tmp. It disables TCP, rejects PGHOSTADDR and PGSERVICE overrides, uses local trust authentication inside that directory and executes fixture SQL as a nonsuperuser. Its administrative connection creates and removes disposable databases or schemas. There is no user DSN option.

Keep output local. JSON reports and SQL evidence can contain actual bound values and captured rows. Review CI logs before sharing. Do not attach raw artifacts to an issue. Set resource quotas and a supervisor deadline for CI. Timeouts and temporary file limits alone cannot bound all SQL memory use or persistent table size.

For a suspected isolation or data disclosure issue, contact the repository owner privately through a channel you already share. Provide affected versions and a minimal synthetic reproduction. Avoid public reports with sensitive details. This release candidate has no guaranteed support window.
