# Facilitator quickstart

N4 internet verification is operator-run, not part of ordinary facilitator
flows. See the [signed operator protocol](n4-external-client-protocol.md#signed-operator-agent).

## Before sharing

Network sharing is optional and default-off. Installing its components requires
an explicit opt-in; installation alone does not start sharing. Local play
remains available if you decline installation or sharing is unavailable.
Supported sharing hosts are macOS arm64 (`darwin-arm64`) and Linux arm64
(`linux-arm64`) only. See [supported platforms](supported-platforms.md).

The tracked player-bundle registry is currently empty. Production opt-in fails
closed with `player_bundle_unavailable` until the owner-created `v0.1.0` release
pin is committed. Do not work around this by downloading components manually;
continue with local play.

## Install and start deliberately

When the approved release pin is available, use the opt-in installer action:

```sh
bash install_neverendingquest_macos.sh --install-network-sharing
bash install_neverendingquest_linux.sh --install-network-sharing
```

Run only the installer for your supported host. In the local facilitator UI,
initialize sharing identity if needed, issue player access, explicitly start
sharing, then copy the invitation. The credential is shown once. Send the
invitation and credential only to intended players through a private channel.

Stop sharing when the session ends. Revoke access when it is no longer needed;
rotate it if the credential may have been exposed. See [privacy limits](network-privacy.md),
[failure recovery](failure-recovery.md), and [private issue reporting](private-issue-reporting.md).
