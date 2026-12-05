# Network-sharing failure recovery

## Optional installation fails

Do not retry with a manual download or an alternate companion. The current
empty player-bundle registry makes production opt-in fail closed with
`player_bundle_unavailable` until the owner-created `v0.1.0` pin is committed.
Keep using local play.

## Sharing or player connection fails

If sharing does not start or its status is degraded, use the local facilitator
controls to inspect status and stop sharing. Do not publish raw diagnostics,
credentials, or invitation URLs. Resume only after the host-side issue is
resolved.

After a player disconnects, allow the app to reconnect and resynchronize. If it
remains disconnected, ask the facilitator to check sharing status. Refresh or
sign in again if prompted. If a pending action is marked uncertain, confirm its
outcome before resubmitting it. Revoke or rotate access if the credential may
have been exposed.

See the [facilitator quickstart](facilitator-quickstart.md),
[player join and reconnect guide](player-join-reconnect.md), and
[privacy limits](network-privacy.md).
