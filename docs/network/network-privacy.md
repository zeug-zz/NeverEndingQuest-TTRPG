# Network privacy limits

## Protect access material

Treat the invitation URL and player credential as access material. Share them
only with intended players through a private channel. Never post or send them
in an issue, support request, log, or screenshot. Stop sharing and revoke or
rotate access if either may have been exposed.

The facilitator-issued plaintext credential is shown once; the profile stores
its verifier rather than the plaintext. This does not make a copied credential
safe to disclose.

## Know the boundary

The player application uses a separate loopback listener, not the facilitator
interface. OpenTunnel provides encrypted transport to the host-side agent, but
that agent terminates TLS and decrypts application traffic. The host therefore
receives player traffic; this is not end-to-end encryption. Relay availability
and certificate issuance are external dependencies, not an independent audit
or service guarantee.

This guide makes no promise about anonymity, data retention, or availability.
See [failure recovery](failure-recovery.md) and
[private issue reporting](private-issue-reporting.md).
