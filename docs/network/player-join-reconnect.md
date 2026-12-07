# Player join and reconnect

N4 internet verification is operator-run, not part of ordinary player
flows. See the [signed operator protocol](n4-external-client-protocol.md#signed-operator-agent).

## Join

Ask the facilitator for the invitation and player credential privately. Open
the invitation and enter the credential in the player login screen. Do not
paste either item into a public issue, support request, or screenshot.

Player sessions expire after four hours. Sign in again if the app prompts you.

## Reconnect

The player app attempts to reconnect and requests a fresh state snapshot after
connection. Wait for it to resynchronize before sending another action. If an
action was pending when the connection dropped and its result is uncertain,
confirm the outcome with the facilitator before submitting it again.

If the page says it must be reloaded, refresh it. If you remain logged out or
disconnected, ask the facilitator to check local sharing status or issue/rotate
access. Never send the credential or invitation URL to support.

See [supported platforms](supported-platforms.md), [privacy limits](network-privacy.md),
[failure recovery](failure-recovery.md), and [private issue reporting](private-issue-reporting.md).
