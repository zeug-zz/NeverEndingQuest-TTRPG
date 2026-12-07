// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { createHash } from "node:crypto";

export const APPROVED_AGENT_FILE_DIGESTS = Object.freeze({
  "agent/agent-cli.mjs": "b5a354f30af05842a4e8c9166378c02e59e68cb70fbccb25499475b5ce652eb0",
  "agent/agent-main.mjs": "77815f0e579f31cf7e860b4b39d62a30bf772d06d596ce513076658f3efd4b9d",
  "agent/authorization.mjs": "fa6e5a477336bfb0cb63f0f5cf0d35575e7cdcf5771e01d6bfb4e89292e86302",
  "agent/canonical-json.mjs": "e4c41e9af3fc9554f54b8ec74e2582ec5af3be4009e6a697746a3d179b49dcb5",
  "agent/no-echo-prompt.mjs": "fea4ac78ecd0fea85e74ac6544fdc2f1bc67e1dafc956feb297e0994b3e69b11",
  "agent/real/bundle-writer.mjs": "e262fd5a7a98b360a41829c64fb3be630f8e45e155be871fb205db6360c4fd42",
  "agent/real/https-client.mjs": "d3c83484b5d4aa8a5f3e884c5e3f4dac456582fc17715da4bc4149e7cbf4b75e",
  "agent/real/ledger-fs.mjs": "2c4ae0a5ebb09be03bf3838334153c5ebd450c436d25ba907ec91fc1999b322f",
  "agent/real/pinned-origin.mjs": "0fcd4f689e5e52d656121b83fcb98ce1bf8951fd16973460ee4169b8c1167ec2",
  "agent/real/player-client.mjs": "e403e3446fd374a6e851ebf6458394ffaf268eaaedc5b6ce1420b5400bf8ec22",
  "agent/real/protocol-version.mjs": "cdaa00a939e09277c50e3026b51b800c3921edf1630a45730b87e75ae6da1a44",
  "agent/real/tty-prompt.mjs": "804a3f50669155f97dc6cc9080d7604b83595c16acbd0376d9df7c610c3c7c80",
  "agent/real/windows-private-acl.mjs": "bfb5a509cc2d597e6d942cf180e4c0c756572f44c5b1485c8dd5d8babd8f067f",
  "agent/real/ws-client.mjs": "fcd1aa62af8026be50a688819117b45d88cfd1c9b174058538e94c1b87cf7fff",
  "agent/step-runner.mjs": "bc343fef52de098fd3246f063e8901d471e054fd3d4b21f31aa8d1685e054c22",
  "agent/step-script-schema.mjs": "b00862f6b184d25e1f17cd1d1ebd3b5fde8fe2e28c2aacd68087514b9ad264c2",
  "agent/token.mjs": "bc8302d5d45de76df1195ac8810e3d5aafd01e2e8fae80c53a84bc0cf9e4db8b",
  "agent/verify-script.mjs": "1c7d693ee632eacafbb5b31c10acd4b98c26ea38085b8eaa1ca270234ac2af25",
  "contracts.mjs": "f937ad67f4bfc53274c195163410bb452690d4fa41895ab7782389f6c9354734",
});

const SHA256 = /^[a-f0-9]{64}$/;

function integrityError(code) {
  const error = new TypeError(code);
  error.code = code;
  return error;
}

export async function verifyApprovedAgentFiles({
  readFile,
  approvedDigests = APPROVED_AGENT_FILE_DIGESTS,
} = {}) {
  if (typeof readFile !== "function" ||
      approvedDigests === null ||
      typeof approvedDigests !== "object" ||
      Array.isArray(approvedDigests)) {
    throw integrityError("agent_integrity_configuration_invalid");
  }
  const entries = Reflect.ownKeys(approvedDigests);
  if (entries.length === 0 ||
      entries.some((path) => typeof path !== "string" ||
        !/^(?:agent\/[A-Za-z0-9._/-]+|contracts\.mjs)$/.test(path) ||
        path.split("/").some((part) => part === "." || part === "..") ||
        !SHA256.test(approvedDigests[path]))) {
    throw integrityError("agent_integrity_configuration_invalid");
  }

  for (const path of entries.sort()) {
    let bytes;
    try {
      bytes = await readFile(path);
    } catch {
      throw integrityError("agent_integrity_file_unavailable");
    }
    if (!(bytes instanceof Uint8Array)) {
      throw integrityError("agent_integrity_file_invalid");
    }
    const actual = createHash("sha256").update(bytes).digest("hex");
    if (actual !== approvedDigests[path]) {
      throw integrityError("agent_integrity_digest_mismatch");
    }
  }
  return Object.freeze({
    verified: true,
    fileCount: entries.length,
  });
}
