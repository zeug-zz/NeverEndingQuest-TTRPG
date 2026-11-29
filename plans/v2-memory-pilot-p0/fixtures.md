# Memory Pilot P0 Fixture Contract

Status: bounded documentation contract; no candidate evaluation has run.
Record date: 2026-11-30.

## Identity and scope

- Code-baseline SHA: `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`.
- Disposable copy `tmp/memory-pilot-p0/memory.db`: SHA-256
  `fb11f6089293a4b27aeaedd9680c38afb5f397517a0cd02073d3e87085abd5c5`.
- Disposable copy `tmp/memory-pilot-p0/world_narrative_seed.db`: SHA-256
  `d8a9184c60151d02b19fa8e2e4b18f615904cd02fbd1d6717ca8ef5db25399f6`.
- The code SHA is the planning checkout merge-base; neither data-copy digest is
  a code identity. The source-file hashes in `baseline-audit.md` are historical
  acquisition records and are not refreshed here.
- This document's 240-row source-derived manifest reads only the seed copy.
  The runtime memory copy is hashed before and after the extraction, but is not
  opened as SQLite or used as a fixture input.

## Reproduction commands

Run from the repository root. This command reads only the two named disposable
copies. It opens the seed with SQLite `mode=ro&immutable=1`, enables
`PRAGMA query_only=ON`, prints only local row IDs and hashes, and asserts that
both copy hashes remain unchanged. It does not print atom IDs, narrative,
detail values, or campaign data.

```bash
.venv/bin/python - <<'PY'
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

expected = {
    "tmp/memory-pilot-p0/memory.db":
        "fb11f6089293a4b27aeaedd9680c38afb5f397517a0cd02073d3e87085abd5c5",
    "tmp/memory-pilot-p0/world_narrative_seed.db":
        "d8a9184c60151d02b19fa8e2e4b18f615904cd02fbd1d6717ca8ef5db25399f6",
}

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

before = {path: digest(path) for path in expected}
for path, wanted in expected.items():
    print(f"BEFORE {path} sha256={before[path]}", file=sys.stderr)
    assert before[path] == wanted

seed_path = "tmp/memory-pilot-p0/world_narrative_seed.db"
records = []
with sqlite3.connect(
    f"file:{seed_path}?mode=ro&immutable=1", uri=True
) as db:
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    columns = [
        row[1] for row in db.execute(
            "PRAGMA table_info(inspiration_atoms)"
        )
    ]
    rows = db.execute(
        "SELECT rowid AS _rowid, * FROM inspiration_atoms ORDER BY rowid"
    )
    for row in rows:
        raw = row["seed_detail_json"]
        if raw is None:
            continue
        try:
            detail = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not (
            type(detail) is dict
            and type(detail.get("schema_version")) is int
            and detail["schema_version"] == 1
        ):
            continue
        content = {
            column: (
                detail if column == "seed_detail_json" else row[column]
            )
            for column in columns
            if column != "atom_id"
        }
        canonical = json.dumps(
            content,
            sort_keys=True,
            ensure_ascii=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("ascii")
        content_sha = hashlib.sha256(canonical).hexdigest()
        rowid = row["_rowid"]
        fixture_id = f"SRC-R{rowid}-{content_sha[:16]}"
        records.append(
            f"{fixture_id}|inspiration_atoms.rowid={rowid}|{content_sha}"
        )

assert len(records) == 240
payload = "\n".join(records) + "\n"
manifest_sha = hashlib.sha256(payload.encode("ascii")).hexdigest()
assert manifest_sha == (
    "62910b3239c2e0b6db6544d4b08335c63d2c64d1b76021ae2beef014c34ccb0a"
)
print(payload, end="")
print(f"MANIFEST_COUNT={len(records)}", file=sys.stderr)
print(f"MANIFEST_SHA256={manifest_sha}", file=sys.stderr)

after = {path: digest(path) for path in expected}
for path, wanted in expected.items():
    print(f"AFTER {path} sha256={after[path]}", file=sys.stderr)
    assert after[path] == before[path] == wanted
print("ASSERT pre/post SHA-256 identical: PASS", file=sys.stderr)
PY
```

## Measured scope

Observed on 2026-11-30: 240 rows have a JSON object with exact integer
`schema_version: 1`; the seed copy has 41,216 `inspiration_atoms` rows.
This is a shape selection and identity manifest, not full v1 validation,
semantic entailment, source/copy logical equivalence, rights clearance, or
coverage proof. No candidate retrieval, runtime, provider, gameplay, or
Module Builder run was performed.

Observed output on 2026-11-30: `MANIFEST_COUNT=240`;
`MANIFEST_SHA256=62910b3239c2e0b6db6544d4b08335c63d2c64d1b76021ae2beef014c34ccb0a`;
both copies' before/after SHA-256 values matched the identities above; the
read-only assertion passed.

## Privacy

The source-derived manifest contains only a local SQLite `rowid`, a
content-derived fixture ID, and a SHA-256 digest. It excludes `atom_id`, all
raw atom text and detail values, private campaign/player names or IDs, prompts,
credentials, and source-book identities. The only local paths included are the
two authorized disposable-copy paths needed to reproduce the evidence. Do not
add source prose to this or any tracked fixture file.

## Bounded fixture manifest

Each manifest row has the format
`fixture_id|source_key|canonical_content_sha256`. Every row below is
source-derived from `seed-copy-01`, the disposable seed copy at
`tmp/memory-pilot-p0/world_narrative_seed.db`; synthetic cases are listed
separately below and are not members of this manifest. The fixture ID is
`SRC-R<rowid>-<first 16 hex characters of content SHA-256>`. The content hash
covers canonical JSON of all `inspiration_atoms` row fields except `atom_id`;
`seed_detail_json` is parsed as JSON before canonicalization. JSON uses sorted
keys, ASCII escaping, compact separators, and rejects non-finite values. Rows
are ordered by SQLite `rowid`. The newline-terminated ASCII manifest SHA-256 is
`62910b3239c2e0b6db6544d4b08335c63d2c64d1b76021ae2beef014c34ccb0a`
(240 rows; no duplicate content hashes).

```text
SRC-R110-ba7508af537916e7|inspiration_atoms.rowid=110|ba7508af537916e76eb0d07bff299138b1ac720c72946a18015de636cfd14507
SRC-R313-07c5912eac29ca50|inspiration_atoms.rowid=313|07c5912eac29ca508145d6b205c4adcd7e9686a36f5d5aacf7511e4c3978c276
SRC-R426-0e54dfa7d0aed79a|inspiration_atoms.rowid=426|0e54dfa7d0aed79acf4f0a8f527667cf162dece38db37a59415f1d0db2c5f9fa
SRC-R440-5af534450efcca59|inspiration_atoms.rowid=440|5af534450efcca596a84405a79a45f77f18bb8ba788780ef21d8edb972e615b8
SRC-R498-056888558a7d267d|inspiration_atoms.rowid=498|056888558a7d267df5a43ef1279f7514681b304779b95a7c06c62e9d10f0efe7
SRC-R1147-92645358b3e7ef42|inspiration_atoms.rowid=1147|92645358b3e7ef4245f10a978d22eb65c062ec264c9dd349ab34e3e02f938715
SRC-R1241-7365e292a3d1bd11|inspiration_atoms.rowid=1241|7365e292a3d1bd119b05d49c3ac92d8d45365ccbed256f4ce0a7477209e55a83
SRC-R1292-cd79abda9e3b9af6|inspiration_atoms.rowid=1292|cd79abda9e3b9af60e97b1f88dee8bcbc3b119cd28fac333a99052ec1f48c410
SRC-R1557-b777022ea03042eb|inspiration_atoms.rowid=1557|b777022ea03042ebc6652d75772c1f1aa029be055a19c9e263d4ee4593dfc537
SRC-R1603-4387aaa7fdbce6c3|inspiration_atoms.rowid=1603|4387aaa7fdbce6c3f55737fc803eeacf59eec0d31e02c22d52ebf0fb21044511
SRC-R1736-4363a0051196c46a|inspiration_atoms.rowid=1736|4363a0051196c46ad4f6e25cbbee44ca43ee37d6898cdb8b4be46cb21d9ee7d0
SRC-R1972-f70d99f9e21e344e|inspiration_atoms.rowid=1972|f70d99f9e21e344e865ece15c834813ae9692913cd1984c997d5863a2ec3d8eb
SRC-R1975-cf8e486a87abdf71|inspiration_atoms.rowid=1975|cf8e486a87abdf71e707ad36df440d34fed369a724ae2119e315a5d6483b8537
SRC-R2205-f531dd6df184cf56|inspiration_atoms.rowid=2205|f531dd6df184cf56683b77fb9b26f9e2a8f638d0ef3dd17ef011fb95185b4d80
SRC-R2390-a88c3037f36d2545|inspiration_atoms.rowid=2390|a88c3037f36d2545d6c5953bd363dc18da4c665d3d44858a0f0183b273e1b1b1
SRC-R2521-daf9c49dee3dbce9|inspiration_atoms.rowid=2521|daf9c49dee3dbce9aecb056e8b7aeaded3cd82c927be44b291a67be267ec7957
SRC-R2631-cf1aab33466d3a39|inspiration_atoms.rowid=2631|cf1aab33466d3a399ca0fa6e18798024e7f021e401ce0997e66888b0eb6b65b4
SRC-R2730-5e96a5a0205a9288|inspiration_atoms.rowid=2730|5e96a5a0205a928843c0caa71072807be18b34d336d82c2d701d9f7436f1e6b6
SRC-R2802-4962eef8f43c4ec1|inspiration_atoms.rowid=2802|4962eef8f43c4ec19d07833ca619cacd05d67b966438c383bf8be00566e9257a
SRC-R3351-40fac254464e475f|inspiration_atoms.rowid=3351|40fac254464e475f1c86de6f9d91893e9db17bbb2eb398f451ae300d53d93be8
SRC-R3412-4f830ff1c335d978|inspiration_atoms.rowid=3412|4f830ff1c335d9782f5dbdf76826d5f57b1f91baf36ad74a9fd13063816ced15
SRC-R3497-b7b0579e2eb96558|inspiration_atoms.rowid=3497|b7b0579e2eb96558a11411bbb8edc9bac0f176ee72873a485f82cd354f795ec7
SRC-R3528-f6652ff02a31df98|inspiration_atoms.rowid=3528|f6652ff02a31df98deb784a64a9824c7acbc4b9bffaed3e68bb1940e996b56e4
SRC-R3535-e40f17082db8e9e5|inspiration_atoms.rowid=3535|e40f17082db8e9e5b50046cf35e9ba339d966388f1141a3767f2e4a2aae5cc5d
SRC-R3844-e7d84c6674b48ff3|inspiration_atoms.rowid=3844|e7d84c6674b48ff337856bb1dfb053e02ad63dcf866666450cd217af9c794490
SRC-R4168-9fe4de1c2fe7021a|inspiration_atoms.rowid=4168|9fe4de1c2fe7021acbe0fe9014e63f8da651f6a4d993efb86d0ab3d6d37c020b
SRC-R4273-c953f52eb6d07fbb|inspiration_atoms.rowid=4273|c953f52eb6d07fbbde2f1fdca6fc059ee7da60e9e7814ab1ab34618924def568
SRC-R4993-ab49de11a75decda|inspiration_atoms.rowid=4993|ab49de11a75decda39dfdcd279a05c7b74c201315670b95e895843ca688ae25a
SRC-R5008-2fd552b23dc8c2d8|inspiration_atoms.rowid=5008|2fd552b23dc8c2d8c0e9393ae64fa4ec1d4610cc6358f929075879177896e794
SRC-R5339-b60a2db34a06e903|inspiration_atoms.rowid=5339|b60a2db34a06e903f80844df20214fa2a64f0bb52c4235ed7e9d19ef8adf41a1
SRC-R5808-704616806b2bd1c4|inspiration_atoms.rowid=5808|704616806b2bd1c4152929df5659a048a62ca7945699bc372343de0da86264df
SRC-R6003-970aadd3fd32dd30|inspiration_atoms.rowid=6003|970aadd3fd32dd300997eb5c9849506df9bb897d1df9cc46fa08deb90bdf79cd
SRC-R6057-c3c624ec90af8719|inspiration_atoms.rowid=6057|c3c624ec90af8719fb62bc339a434d443d3ffa38106aa7a2d4787fe3c00a791b
SRC-R6058-c657b2458471a096|inspiration_atoms.rowid=6058|c657b2458471a0969d03399c30129af0b972e724c9b2f368afafde42564caec5
SRC-R6214-67aa3628e35ed3c1|inspiration_atoms.rowid=6214|67aa3628e35ed3c1b82a44cc1cae5ee463fd7b99e4d6f5ce6be4bee0fbcf18ef
SRC-R6594-50be928f2d0108c4|inspiration_atoms.rowid=6594|50be928f2d0108c420a93c1060190f8e0fb9dcc19fbfac4de4a0193f41a5c9ad
SRC-R6745-bb6d7295974378d7|inspiration_atoms.rowid=6745|bb6d7295974378d70b19f10489e4a165a772f9a7ed1c4f222b7b2bafcd1663ac
SRC-R6921-20cc896f82a7378a|inspiration_atoms.rowid=6921|20cc896f82a7378a319e1ddd37946d9cb293332c632d1dfb6a4da8463a5d4bff
SRC-R7165-1fdd528b37db435e|inspiration_atoms.rowid=7165|1fdd528b37db435ed6118699415f714b21192c99fc1df5c3c4340be86d15c18a
SRC-R7227-ac224386c551ca4e|inspiration_atoms.rowid=7227|ac224386c551ca4e53353e5f0891fee652590f31c3d4ec1b240b33ab4ad6c612
SRC-R7268-d6e8a5d35509946e|inspiration_atoms.rowid=7268|d6e8a5d35509946ec392971c99b6997dc97bb94dc1f738864aeb0dcbf235f912
SRC-R7827-b4f86e16a88ffcbe|inspiration_atoms.rowid=7827|b4f86e16a88ffcbec0c96574f7b6915ec8a20fc48605b6f0627182bce408d9c6
SRC-R8248-3adfa4d5847a4f72|inspiration_atoms.rowid=8248|3adfa4d5847a4f72620007be95e1ebe1e45bddbfa3e8cf052a16b43a3d4b7dc3
SRC-R8329-d381cd897608d96a|inspiration_atoms.rowid=8329|d381cd897608d96aad73b6c9b4e96e16cbcadbe0c9073f7a91b917068d47ca8d
SRC-R8675-6b4df255db3f9646|inspiration_atoms.rowid=8675|6b4df255db3f96461fa1524b3c8c5e82ac1a195da1ec7ff7abc9c63fea7251b9
SRC-R8787-6060a64a539f5fad|inspiration_atoms.rowid=8787|6060a64a539f5fad5ee192f2bedb6f5ea63c37a797d8f65d16c63a419644a3ee
SRC-R9124-9f871f364a65dbd8|inspiration_atoms.rowid=9124|9f871f364a65dbd8be827b62b7dac2e70fa2b775e84a650084068f6f45791e4c
SRC-R9249-a3f7ff509cf7c17e|inspiration_atoms.rowid=9249|a3f7ff509cf7c17e6c20d6ec7c41112b8da4a5c3d5f41f9d2b5d798c9590bcdc
SRC-R9288-f6d44e9ffd2d160d|inspiration_atoms.rowid=9288|f6d44e9ffd2d160dc7f866d2d5902e42c6589924d47da118236430db2895c5a3
SRC-R9405-a35940cbd7357cae|inspiration_atoms.rowid=9405|a35940cbd7357cae2a6d2bf785d59d9776858a4a1fec92751e7957793e4d2996
SRC-R9638-942ded011f289844|inspiration_atoms.rowid=9638|942ded011f28984433abfc39e00cf9a075e2251adacc6618a0350719b6323eb1
SRC-R9861-ccd1656ecf8b825a|inspiration_atoms.rowid=9861|ccd1656ecf8b825a63c1f44922b8755d1400e88b67616f555cf5a39665d19a91
SRC-R10194-8e38467809b654b4|inspiration_atoms.rowid=10194|8e38467809b654b488bdd647173d613a70c471fb143a192e2f51b6c5ad386071
SRC-R10237-ef0b22d40fcb2e1d|inspiration_atoms.rowid=10237|ef0b22d40fcb2e1d8c3d9d601b1c9ad371636ecb8608a716b15a210eb23fbe3e
SRC-R10252-e54000d7bb4bce45|inspiration_atoms.rowid=10252|e54000d7bb4bce45d1962592955700966d666d37bb27f32b97ceb3e1b37b1f6f
SRC-R10343-58bfde47b779cccf|inspiration_atoms.rowid=10343|58bfde47b779cccffbe9550ac3a1b566ea09de33529fb3ce465d94c37d00031e
SRC-R10584-f2d8176793bc77a9|inspiration_atoms.rowid=10584|f2d8176793bc77a9b89c83484e9ecb1d320971b343afaca8a20dc31fc3501790
SRC-R10875-bfa0dcc8fe39a8ff|inspiration_atoms.rowid=10875|bfa0dcc8fe39a8ff805687f0054ff647748b015d3fcba58fe3733d1080fa2d83
SRC-R10928-32b4f1fb6bec5783|inspiration_atoms.rowid=10928|32b4f1fb6bec5783cc51d644ac80862be898f5fe69f6b14ed18875d9840f44b9
SRC-R11503-93712595b2198e59|inspiration_atoms.rowid=11503|93712595b2198e59cb58e107078afcad0ed83f2f183f03509f9973bfdd459a33
SRC-R11612-95b347fcca404c32|inspiration_atoms.rowid=11612|95b347fcca404c32d764315850913dbee6f98bd803dd934cab1b89aaee8e645a
SRC-R11865-faa0fd60b4f1f97d|inspiration_atoms.rowid=11865|faa0fd60b4f1f97de485131be8d8a6ee661a2a7bdbee1285e6b5f814696714fd
SRC-R12084-5a32d04046c6baa1|inspiration_atoms.rowid=12084|5a32d04046c6baa1aa3f08619e9f24e853353a192dde7edc4d957c10ffb42ec1
SRC-R12334-0e1eb8eb856394db|inspiration_atoms.rowid=12334|0e1eb8eb856394db41bedf88a6106ed3073fa0c31582954b2368b98a0e2290db
SRC-R12401-7bddce4af5048770|inspiration_atoms.rowid=12401|7bddce4af5048770228d02ba193f579bf115e35bb5b5e1c1b49a6fe7162c2428
SRC-R12445-d3a0fb824f7775d7|inspiration_atoms.rowid=12445|d3a0fb824f7775d7fe8a7cfe6628b17d8891636aff708bbece45967022228daf
SRC-R12461-a7e7a735bd8e22d1|inspiration_atoms.rowid=12461|a7e7a735bd8e22d1b21864c311879d5dc1fc1ae5aa9059953431d032560c736a
SRC-R12525-aa4ccc91ae36c522|inspiration_atoms.rowid=12525|aa4ccc91ae36c52229d62bb5b523b4278519516427f8c9f3969b9b6e1debca49
SRC-R12551-09e97d9e88a5d706|inspiration_atoms.rowid=12551|09e97d9e88a5d706ff60dd9b028d38ac94d72dadb557b83dca9122e0375bc576
SRC-R12732-338c08ea97192009|inspiration_atoms.rowid=12732|338c08ea97192009ffbc3a34e55de8aa0d4dd4caac452d2073f536dd9eae6c33
SRC-R13143-403e4814cea2779e|inspiration_atoms.rowid=13143|403e4814cea2779e1ba988a7e472bf292d811de94e43df960b2fa1031925ed27
SRC-R13181-4e1dcf9437c66bca|inspiration_atoms.rowid=13181|4e1dcf9437c66bcabc05ca2d1387ce077b2bc2e531f89c8689ff65205c0f2207
SRC-R13228-84a2ed8d3e53eeff|inspiration_atoms.rowid=13228|84a2ed8d3e53eeff64c8d2896b0a6bedebce8157aba23fa27afd9360e5a13c63
SRC-R13434-6c1c99ac2b42e63d|inspiration_atoms.rowid=13434|6c1c99ac2b42e63dd9216afc53a46e7cf01a185463086be6b0f5b4790200ffd6
SRC-R13450-f9e291cfe88057bd|inspiration_atoms.rowid=13450|f9e291cfe88057bda46d639bfc20ba4b45a3823797f09a7ca73f7ee4560938fb
SRC-R14130-7fe7fc06f8c5923e|inspiration_atoms.rowid=14130|7fe7fc06f8c5923eb566c1dc140640060d5f8d498f2ba5229ed3b3285394abc0
SRC-R14215-3c73d7702e6d93fa|inspiration_atoms.rowid=14215|3c73d7702e6d93fa35b636f0f70d280e2736d337955ea964918bdfb316e250d8
SRC-R14419-7d9470304bc5c486|inspiration_atoms.rowid=14419|7d9470304bc5c486c260e47a22caa77f2f481861544eb0a9a99afa17b9d7ae03
SRC-R14511-56db7334c8638580|inspiration_atoms.rowid=14511|56db7334c863858020b19ce66e8cb11a071e7e3bb0201037d3d5783e8321fc91
SRC-R14767-3384ae09fd10a65d|inspiration_atoms.rowid=14767|3384ae09fd10a65d5b6e9a47ca3c00ccc46102943e22853fc0953b8e91131892
SRC-R14911-3860ecca7aa6a84a|inspiration_atoms.rowid=14911|3860ecca7aa6a84a20200bcec8dcd92b3ec82d675e8aa14e7ddb55341be80234
SRC-R14913-0dee7f4b3a2a7b22|inspiration_atoms.rowid=14913|0dee7f4b3a2a7b2212c929104431f7e5305609a307b695aacf0f657209fd26f7
SRC-R15186-3fffc5e8cfd542cf|inspiration_atoms.rowid=15186|3fffc5e8cfd542cf25ed4e1f9dd2e3a563d7613825ebd8f9cb1ab454c6028514
SRC-R15194-f82dac647defa000|inspiration_atoms.rowid=15194|f82dac647defa00061898120c4ecdc0538d26fbf5721fde197b11660744e4188
SRC-R15372-26c7123aeefb6dc5|inspiration_atoms.rowid=15372|26c7123aeefb6dc5be9d6a49a53b0935fe776ea37bd17db3e087e44775c93cbb
SRC-R15471-0c24753391d7e3da|inspiration_atoms.rowid=15471|0c24753391d7e3da5527dbdab0778d4ea816f99628a02ae48fc9d77cbb45c09a
SRC-R15486-4c02a4dcf429c0d4|inspiration_atoms.rowid=15486|4c02a4dcf429c0d4726b47d7bcb87c12bf476bca5cf37f27e45fad07dfa04909
SRC-R15572-7e2079653be1fd65|inspiration_atoms.rowid=15572|7e2079653be1fd65416a61115f991666249f0f752ea651fde1d77326a77fed86
SRC-R15809-0e051530d63bb615|inspiration_atoms.rowid=15809|0e051530d63bb6157b1cc540b51b34528b903d8193906b56d15527ffbd0533dd
SRC-R16087-e33675ebea1f068c|inspiration_atoms.rowid=16087|e33675ebea1f068c843708851101031bb0cd78b682877e55b89dcb9c36b975c2
SRC-R16212-4eeedd98fbfc4d43|inspiration_atoms.rowid=16212|4eeedd98fbfc4d43e00c06db321354161348fcf8ab2490ece3ce7fa57186384d
SRC-R16256-f0607fe8b04af1c1|inspiration_atoms.rowid=16256|f0607fe8b04af1c129c9731773ba9c112723480170747b923b21c874476fb818
SRC-R16301-47865102bbb26ab1|inspiration_atoms.rowid=16301|47865102bbb26ab1243ce615aca5515f837c809b9f8fc2a68aba17767a8bf504
SRC-R16508-896a0f3419089248|inspiration_atoms.rowid=16508|896a0f341908924873e445bb1c2faa8b9630a0315d5925dd952ce81502dec9df
SRC-R16645-d12f7b99c1beb4fb|inspiration_atoms.rowid=16645|d12f7b99c1beb4fb8945560052f546b93f8e0e7f69065b680da0a8464a6e5b7b
SRC-R16771-213857fe432432e3|inspiration_atoms.rowid=16771|213857fe432432e3e8c7f0775111b28a23387f1d2844873f25b3cd9128bd0902
SRC-R16813-7aabe57ccb6088dd|inspiration_atoms.rowid=16813|7aabe57ccb6088dd3172d3db3da579b4e41c53bc210fa8cbb6f6e692d524874f
SRC-R17146-f3c97e20b1267af2|inspiration_atoms.rowid=17146|f3c97e20b1267af238798f0cd53a871412cd681a127ca4eaecd4ce78234f3aac
SRC-R17173-cf4d5d9476fa8021|inspiration_atoms.rowid=17173|cf4d5d9476fa8021f30dbff4c29709729c48923be6c6fb8ce9d78a6fce9adcdd
SRC-R17421-bdbee5f65e0f4b91|inspiration_atoms.rowid=17421|bdbee5f65e0f4b91e8141baf7fa50d26c2dc2eccc17f2da41ed6e99cb2a905f0
SRC-R17554-180113053dc10f82|inspiration_atoms.rowid=17554|180113053dc10f8293907f8e6c28b932c70f17cc24fa67c691f597e4edf26c31
SRC-R17887-73a361e1ccbac8a0|inspiration_atoms.rowid=17887|73a361e1ccbac8a0f51c8658af71d23ad93474b36bf75282b8e18b9305786e2f
SRC-R17930-d252d72bebbcad0e|inspiration_atoms.rowid=17930|d252d72bebbcad0e9a66596d5e156a6c5c59cc4edf9b97b6f85730fce5cfc5af
SRC-R17937-a8854188f5c97688|inspiration_atoms.rowid=17937|a8854188f5c97688aa8ce35edc082daffc746071957c083086d08dea39efc227
SRC-R18032-b1d57253b08c5e53|inspiration_atoms.rowid=18032|b1d57253b08c5e53f2ae8fa42910fba5ff6f799691e4c7159b011c63a30d516d
SRC-R18037-ca3fb440a850ca37|inspiration_atoms.rowid=18037|ca3fb440a850ca3791785e88ae113fcc7cce9af3805c0337dcefe66266b66f51
SRC-R18053-d60606a89fbc6a4c|inspiration_atoms.rowid=18053|d60606a89fbc6a4c24526bbfe297f6511ffe3e5648ae0783820d7888c44e77e3
SRC-R18090-2c003dd106f32973|inspiration_atoms.rowid=18090|2c003dd106f32973e762a59934dfeb7ac51d488eacc9338fd507d8349cdba460
SRC-R18259-ec9e2bf75d4e0fa3|inspiration_atoms.rowid=18259|ec9e2bf75d4e0fa371cc77f6beb396f550525608895cfe6ab301121e7fb980bf
SRC-R18339-635bf087708da2ae|inspiration_atoms.rowid=18339|635bf087708da2ae378d6e45427daf684b205258b6ea671875540be6a817bb22
SRC-R18363-cb03a16ea98528ae|inspiration_atoms.rowid=18363|cb03a16ea98528ae481f054e8ae8dabe0603ba1646047baad4348c071430259f
SRC-R18641-d6ba07934fb31545|inspiration_atoms.rowid=18641|d6ba07934fb315459b1b4af1bc2150da3c1a9596ac1aab7a9ba1cce2a468fe01
SRC-R18846-2d4faac7dec9d6e5|inspiration_atoms.rowid=18846|2d4faac7dec9d6e56a17c7e5f55a123f60a298afd0f115ad583cf2c312982db0
SRC-R19174-13d6ed021652c89e|inspiration_atoms.rowid=19174|13d6ed021652c89ef2c7e9658f2333c8a5055121c9daded47caafae15fdee005
SRC-R19244-d00bf3a3a32380e6|inspiration_atoms.rowid=19244|d00bf3a3a32380e611b14b77b4fdfdb8525e6c7f6db34c0a8fb9d3b08cd9867e
SRC-R19282-e275d9eccf6ae7ad|inspiration_atoms.rowid=19282|e275d9eccf6ae7ad121c18c5d6868a469577b85a479ddd4db8969e84595442a1
SRC-R19324-c51150532f04504e|inspiration_atoms.rowid=19324|c51150532f04504e3c24fb3d2902ddd121cc68bad80f03d6fd4ca8ed6db545bd
SRC-R19619-7436303cdb264c25|inspiration_atoms.rowid=19619|7436303cdb264c253809e909c041ab46aaf08a198f53dd082f749a56f1a4b3e8
SRC-R19850-385aa475541eeec3|inspiration_atoms.rowid=19850|385aa475541eeec373490cd69baaca75f41d7c6029384150152e063211e217e4
SRC-R19955-e07092ed8820c491|inspiration_atoms.rowid=19955|e07092ed8820c49111d1ea7883bf6f886fa69aa35de830a532aff9a25cbfd3b2
SRC-R20060-2ebc876f40956233|inspiration_atoms.rowid=20060|2ebc876f40956233787269ec6c8c6104ac639823b111d71374d026d2bf29b23e
SRC-R20410-b62c1c4e4d6e5d5a|inspiration_atoms.rowid=20410|b62c1c4e4d6e5d5a5221c89d0784fef566acbaa26f80f65063976a678b543572
SRC-R20874-3978d8d1a62156ea|inspiration_atoms.rowid=20874|3978d8d1a62156ea1c872bc9ceecada6e158063681af0e1f48135739b0bde38a
SRC-R21355-b4c5f8a5a77985a7|inspiration_atoms.rowid=21355|b4c5f8a5a77985a754d8cee24e64c1872b5fe51d01a02ad00e497a953488a8b5
SRC-R21931-7f8f95eb7f9ae016|inspiration_atoms.rowid=21931|7f8f95eb7f9ae01656fe765f06ad97a956b730283768f0bf7835284f18f2131a
SRC-R21980-b27f4ed0503e60b0|inspiration_atoms.rowid=21980|b27f4ed0503e60b0af4ac8ae9e954e9347e341d3a33897d888da47800e95e537
SRC-R22136-8299aa1c7c3dfb86|inspiration_atoms.rowid=22136|8299aa1c7c3dfb86bd7b3732afd2d43fae34a49c40a9d3ae47f095c6b9169507
SRC-R22230-10af3663da31f84b|inspiration_atoms.rowid=22230|10af3663da31f84b8dc07531ac5bb594880a9d489ea584f9428cc760178f22b2
SRC-R22729-d90fadc472900dd8|inspiration_atoms.rowid=22729|d90fadc472900dd81d7c41f5593d3ad7d23022bec417faad99650886cbba6bc8
SRC-R22831-a499bee54393f4e0|inspiration_atoms.rowid=22831|a499bee54393f4e063c2576dc6088c680eb7871b8c5de60d9a22d674ae649256
SRC-R23094-6403a52ea5bf2b6a|inspiration_atoms.rowid=23094|6403a52ea5bf2b6a93d9319d5eb744605ceec1a442692e18524b2b2ce7c14460
SRC-R23201-49adebffda452d88|inspiration_atoms.rowid=23201|49adebffda452d889e1eca4777a4c1094608085836eacefa2dc9f1fcb10d10aa
SRC-R23428-583b2b36b2839dfa|inspiration_atoms.rowid=23428|583b2b36b2839dfaa05fabf7b16972a9494ef74076e38790aa86c29eb9fefdd9
SRC-R23467-13b88f6c0300b91d|inspiration_atoms.rowid=23467|13b88f6c0300b91d7a94fca46151ae62fa2e6505ad15068cc510c30cc87a3588
SRC-R23784-a1bef19ecc094d4a|inspiration_atoms.rowid=23784|a1bef19ecc094d4a7d933d483fe9ae39a2bb8b139d745898500c0b21a3185096
SRC-R23862-b3668eb018b29d9c|inspiration_atoms.rowid=23862|b3668eb018b29d9cf9087d09f2bea7d5d6f57a2f5a573e5536d9c059013e4b7b
SRC-R23924-d936b78a15783fd5|inspiration_atoms.rowid=23924|d936b78a15783fd5fdfa048772e1fd520f56b72afd205d335d11e95430c6b57d
SRC-R24219-de141ce68250ebbd|inspiration_atoms.rowid=24219|de141ce68250ebbdfa4e01f76ff84e5ef017216f488b83ac3d515c6d4dedc1d5
SRC-R24345-24716d8238990ad0|inspiration_atoms.rowid=24345|24716d8238990ad0b4d1d8cb996ae2546e0d12f98add7558ce3335aeef030160
SRC-R24419-65cd2da0e90698c6|inspiration_atoms.rowid=24419|65cd2da0e90698c6c92c7edac632ddcd112667262a3145977b0a4553bfdfb338
SRC-R24552-972d9283f5df1c22|inspiration_atoms.rowid=24552|972d9283f5df1c229b41d676ef5fbfdad194ef381b37680cc1c6db37f7cb72de
SRC-R24735-f8fc7fde67d5d739|inspiration_atoms.rowid=24735|f8fc7fde67d5d739b773c7df1f3264545c527949d04b88e3c8ae6a099697762a
SRC-R25038-85d2cec62b561dc0|inspiration_atoms.rowid=25038|85d2cec62b561dc05a8d127915c2af18e13dbc82c8a2d2a8d5348ecc165ae3e4
SRC-R25258-5f089f7abad1ece9|inspiration_atoms.rowid=25258|5f089f7abad1ece9fd8648dd4252cc1768d864f7725bb38c72c669615ba5cb16
SRC-R25373-39060e49dfa1188f|inspiration_atoms.rowid=25373|39060e49dfa1188f1437e5aafa1595ba310183c5b8c5dad109529a3788625568
SRC-R25383-b0f7ff37aa21bb55|inspiration_atoms.rowid=25383|b0f7ff37aa21bb5583282615cbce8298ae3d8b74037f37ed5974987f40b61c00
SRC-R25431-b03fc692b214da50|inspiration_atoms.rowid=25431|b03fc692b214da5014b12c6c3cc2b25d951fd59b3b138c54e809797f4b75091a
SRC-R25676-69f0590bbd304670|inspiration_atoms.rowid=25676|69f0590bbd3046701d45c967235019d970f0f079e623f5d1820fd59c674a271c
SRC-R25722-ffe27526d40ce6bb|inspiration_atoms.rowid=25722|ffe27526d40ce6bb121dbdccfee3fd4d7fad1a9f8e803e51ca0218c502b1e775
SRC-R26172-07a16915fbcbabc8|inspiration_atoms.rowid=26172|07a16915fbcbabc8c998b3b4a6fa08013cc98ec25b6371df789e1a47cbea2bdb
SRC-R26670-dab0af58f8e8fe25|inspiration_atoms.rowid=26670|dab0af58f8e8fe25771b93f80d4b7539b8db701a719940e93f464821820fee47
SRC-R26717-ffb75dbae811a98f|inspiration_atoms.rowid=26717|ffb75dbae811a98f0533bb763fe348f06aa12b199d0a4fb16bc5680c87f69ddb
SRC-R26944-bf176ebee5499f95|inspiration_atoms.rowid=26944|bf176ebee5499f9506dce373b086b50e31d8fe99fe93795b56072ae50246f480
SRC-R26996-3caa38779f5a7b03|inspiration_atoms.rowid=26996|3caa38779f5a7b03691c604c9792c6efb384445f6ef5250e9a03966bb7b24312
SRC-R27016-6e453960b4d93aa2|inspiration_atoms.rowid=27016|6e453960b4d93aa2c85c0f49f66a0a74c8d8a665d0ba41b1cb1e1b7c6f49226e
SRC-R27266-fde003e78b44afdf|inspiration_atoms.rowid=27266|fde003e78b44afdf9eb3baa1f666edb0f47d48addbc1da4bbef7c4d4d9e4f3d7
SRC-R27634-cafbcb015258a767|inspiration_atoms.rowid=27634|cafbcb015258a7675d3c02a6640e8758f13aeba9c9cdadae2a9c60df80783c05
SRC-R27671-af6febee57aeee96|inspiration_atoms.rowid=27671|af6febee57aeee96ad25b402ac9c514e98b2593d2b5b4199e0e8b5f96e04aac7
SRC-R27920-9b47677ac15fefa8|inspiration_atoms.rowid=27920|9b47677ac15fefa871f39787ccc6fb43bf4767d44500c6460b848793a3b84df9
SRC-R27945-6f052e1be9e09e67|inspiration_atoms.rowid=27945|6f052e1be9e09e678e4deeaeab511fa274eb87169dbc0aca70c4b9b56aeb1fd5
SRC-R28040-cb3eba2df53a58bb|inspiration_atoms.rowid=28040|cb3eba2df53a58bbe4c42b0cc511adb2aec9b9dadacb3f96b75f79424c811083
SRC-R28275-4f8a674a9d551144|inspiration_atoms.rowid=28275|4f8a674a9d551144ee2b93be9057d500c67754f211ad7922ca7286622cbbd1e6
SRC-R28396-c73d165e515e63f4|inspiration_atoms.rowid=28396|c73d165e515e63f4e0bb37a774f7ec60592301e6abf1c11fd5a47c6d0337a37b
SRC-R28577-fc4188ae98627927|inspiration_atoms.rowid=28577|fc4188ae9862792722c971763cefea98fbea36b6dacbfcd02a5bf339c6512c00
SRC-R28795-88b5765e6ec581ac|inspiration_atoms.rowid=28795|88b5765e6ec581ace5d37ed013076eb794ec7aee072a7abf0a52f651a3b0887b
SRC-R28807-d95aa47ae98b53d8|inspiration_atoms.rowid=28807|d95aa47ae98b53d81a649c3b231dab8142a72ca32fdc9d568d69c7d3c264ebaa
SRC-R28820-486e11c1d1047177|inspiration_atoms.rowid=28820|486e11c1d1047177969943f71394a966ea99c0c4fe2dc2137f4beb0cd8c0fdf5
SRC-R28992-3129524d784cebe3|inspiration_atoms.rowid=28992|3129524d784cebe39ebddfb7770a9fae94ac14700334d0fcc9e6988cb708f052
SRC-R29083-b8b0f7f2049fc9ad|inspiration_atoms.rowid=29083|b8b0f7f2049fc9addd04b975affbcfdd60901655a939344d61f05ca9cc9b954e
SRC-R29135-9cbf0d01e276d115|inspiration_atoms.rowid=29135|9cbf0d01e276d115da16e19d658bcf4c90912197c4f834f08e743fcc9c7ac8d3
SRC-R29687-5ec92533a8112277|inspiration_atoms.rowid=29687|5ec92533a811227731bb0c28f508b125afbb3c29c18e9cdbbd4eb34a36785708
SRC-R29719-a625c8aebb495ef4|inspiration_atoms.rowid=29719|a625c8aebb495ef490a65e59fcef73fe51b3e3a217741d1ba27cd3c4854754d5
SRC-R29919-88f6be8fd7eda926|inspiration_atoms.rowid=29919|88f6be8fd7eda9260f1484c8fb8bbaeeb7ec3139affe3fb43d29ce47617d2c9d
SRC-R30142-861d60125bee2cb7|inspiration_atoms.rowid=30142|861d60125bee2cb7a816649f97c756c61a1cf3c9fbb91a1e53059990212bd929
SRC-R30283-58cf03bd3f6d2950|inspiration_atoms.rowid=30283|58cf03bd3f6d29507d6a79a222bef95602a54b63cfbdda4a7aa39c18fcbfb17a
SRC-R30958-02121bd1f6f479d0|inspiration_atoms.rowid=30958|02121bd1f6f479d07520648b543f0a02e9dcc495a6a4131cf91bf72b890d33bc
SRC-R31229-82aaf06a6b9e10c5|inspiration_atoms.rowid=31229|82aaf06a6b9e10c5f4a904a4a7fa2f3307eb2a049137f80ddccf5ee6cb7d2a83
SRC-R31707-c9a7674b27647c8f|inspiration_atoms.rowid=31707|c9a7674b27647c8f0b218c441ed63ca436a35fb3bf3b208d597329a0826e13f4
SRC-R31726-0f10439b5aa58682|inspiration_atoms.rowid=31726|0f10439b5aa58682cbd29862cada6abd4e272eece0ad3bdb4d6d7d1164f1c6b2
SRC-R31756-4ea7a7601b2e003e|inspiration_atoms.rowid=31756|4ea7a7601b2e003e3e4fe758a6c483db17d71a7bb792276da58e43587abb0afa
SRC-R31802-b8b972e027b37413|inspiration_atoms.rowid=31802|b8b972e027b37413062d252d5172f980474caf754e38b56b146992003a8ab727
SRC-R31827-8d1adb54f0d3f23e|inspiration_atoms.rowid=31827|8d1adb54f0d3f23ec21c8bfa2c20f481cf41a7d8d53837620cae72ba32feedb1
SRC-R31976-638043b27b52d85d|inspiration_atoms.rowid=31976|638043b27b52d85d0ee855c8826f9b6419c5f918b148fd234205a66eb311a3ec
SRC-R31985-b43a80b5d5117f4a|inspiration_atoms.rowid=31985|b43a80b5d5117f4ae4d0729d55b376b32ec1388f2e3dc6da2bb2def8bfd2f0d9
SRC-R32058-6cbfcca631e62c28|inspiration_atoms.rowid=32058|6cbfcca631e62c285aaa8e5b00dd706bc93d8a7d6164dc01a777219e8498e381
SRC-R32238-bf26c6fb3bb242e2|inspiration_atoms.rowid=32238|bf26c6fb3bb242e2307193dd107219a3c4b71cc8a954bbbf8b9ab879038df4a6
SRC-R32255-f87c73fc2030e1ca|inspiration_atoms.rowid=32255|f87c73fc2030e1caf8f6a48735d9507122505f0c44aafe664fa462a6ce951d3a
SRC-R32417-34bfd3bfc44e55f0|inspiration_atoms.rowid=32417|34bfd3bfc44e55f0b19ab18f4f5cafdde352efac85ef487239e65bf87facfb0d
SRC-R32722-a78496018cad116e|inspiration_atoms.rowid=32722|a78496018cad116ef9ee421b7ef9a2c677a015e8d4bfd67052877cc792cd6014
SRC-R32782-41c3f4ad28499591|inspiration_atoms.rowid=32782|41c3f4ad28499591118f0185f92cc9341b2c5f40d6670443943558def3ef9d6f
SRC-R33043-bd486791f0eefb62|inspiration_atoms.rowid=33043|bd486791f0eefb628830756043d51056d1a1f844895faf0046b02226dc8dfb24
SRC-R33212-532d8925e974111a|inspiration_atoms.rowid=33212|532d8925e974111ae9ebc5d963dcf1e2ba45c5b874f457a17ea1e77ca743c561
SRC-R33276-d0ed09262476d576|inspiration_atoms.rowid=33276|d0ed09262476d576b70702b7e8d9c1c32f410d410fc96a6440a4b85c91942fa7
SRC-R33334-7c60be093de92e91|inspiration_atoms.rowid=33334|7c60be093de92e91ab592419de7c0338abbec0aa5038eadfd0f1f5a866d47b86
SRC-R33352-16e623373c4dab2c|inspiration_atoms.rowid=33352|16e623373c4dab2cbb0da0716d26bb8333f6728de7333273122a13caf6a2a32e
SRC-R33803-5c8d7751633a7aaf|inspiration_atoms.rowid=33803|5c8d7751633a7aafa87cb2a0ce81da5b764fbd5202d68b48a0c491f54516c93b
SRC-R34062-bcf7a2a023a19ab4|inspiration_atoms.rowid=34062|bcf7a2a023a19ab4df5b3b5b3fdacd0af15bbe5ddb9db5dd74ffc57f612c29d3
SRC-R34289-717c241a7c8dfe21|inspiration_atoms.rowid=34289|717c241a7c8dfe21841fee3174f9958c83540924a45ae18593d57d87ac2ec261
SRC-R34302-1777997f2a6b1fd4|inspiration_atoms.rowid=34302|1777997f2a6b1fd4ef3101ef2be78f326a67ad1b348c14c8274eeee684a674fb
SRC-R34394-2438af948ee27235|inspiration_atoms.rowid=34394|2438af948ee272350a8e147163f266283af5d8a09d3b3ac20a9b746fcdb622a1
SRC-R34771-d456c849d7c9c324|inspiration_atoms.rowid=34771|d456c849d7c9c324c10b669d8e178cd70c265adc1980e053fbfc29b69064999b
SRC-R34776-f87433b659ce8867|inspiration_atoms.rowid=34776|f87433b659ce88677d6bdbcc9bef5afd6b0b61644086816c43f03db8ac51badd
SRC-R35064-4e331a173ded0669|inspiration_atoms.rowid=35064|4e331a173ded0669a1635174ad1f24dc82b32c0cd1af547405696f0d86756c0d
SRC-R35332-1af0db22be6fa9aa|inspiration_atoms.rowid=35332|1af0db22be6fa9aa16db9f203575b0f8d8258eb957e212bf77c17f77e3bddd6e
SRC-R35464-bf595d3ddd192658|inspiration_atoms.rowid=35464|bf595d3ddd192658b0d59486f87c65fdf1d799a4e5e37dd223bc2ef33e5ac1b1
SRC-R35466-73c9b36e0175d2d4|inspiration_atoms.rowid=35466|73c9b36e0175d2d4d9316257e5a4b1cf5d17fbb48c912abecbb602956bace62a
SRC-R35579-760734e17723ce7f|inspiration_atoms.rowid=35579|760734e17723ce7f767707a1499a8dbdfc209119213948c80b2fe14b8f00f233
SRC-R35607-be142bdd126df02d|inspiration_atoms.rowid=35607|be142bdd126df02d53994a013e84e42fd342cadc9ec71034db54d2b816abf0be
SRC-R35860-411727c3a5e5ea6f|inspiration_atoms.rowid=35860|411727c3a5e5ea6fa815435e8d956f3e0fefec0c4613f3645419b210e74cd9f1
SRC-R36243-e7e70a7f9622dd6c|inspiration_atoms.rowid=36243|e7e70a7f9622dd6c5a21631175dc6a3d01799b3cd5eff00c495d1c514d6e2c39
SRC-R36251-06e7c45648a38f4d|inspiration_atoms.rowid=36251|06e7c45648a38f4d330058ce837c04df0450bb0f837283ae289940d4b8cfe41f
SRC-R36337-3bbd0597c858596c|inspiration_atoms.rowid=36337|3bbd0597c858596c41c83742fea89d6411331e4f0df34d187124a9616246fc59
SRC-R36393-8f11a3bced21bb0f|inspiration_atoms.rowid=36393|8f11a3bced21bb0f8b71e0fdf4573fc1819172f1cfae581ea338cf2599dd4040
SRC-R36473-ef4f9fd9e350475c|inspiration_atoms.rowid=36473|ef4f9fd9e350475c0375b69c3e4d56778ac0d8547cb1e3a14926a38d6ce5d061
SRC-R36507-f17ca2875e54fefd|inspiration_atoms.rowid=36507|f17ca2875e54fefd24d85cd75b71d561455af9b8051891f199b4991afcf35ed4
SRC-R36556-857249eaa89ab2f3|inspiration_atoms.rowid=36556|857249eaa89ab2f3d8432e290b71a33b5a0d446fafa5bb90c08fe2b3f84b8720
SRC-R36605-dbd47e50dd40bbcd|inspiration_atoms.rowid=36605|dbd47e50dd40bbcd9ae5243511c99322ae7604a32b8d14f798312d00e071bed3
SRC-R36808-9b4cf4a1a8ed30da|inspiration_atoms.rowid=36808|9b4cf4a1a8ed30da2c5be86036004a830f79d93035536e3a874a302801c5b498
SRC-R37116-2fb70e1f27944748|inspiration_atoms.rowid=37116|2fb70e1f279447481eb3b03c759ab196414d008eee9e40aa7b225199d715e2de
SRC-R37631-49f38db16ed9db80|inspiration_atoms.rowid=37631|49f38db16ed9db809c3a141b8fbb9729a92b99348a40a265d9e16ae895ca11fc
SRC-R38083-3dd1e1bcefd08cd7|inspiration_atoms.rowid=38083|3dd1e1bcefd08cd7dbd48f079d93532e2946c64e762c60a1d16c1f27fca26869
SRC-R38198-74641638ef797f8f|inspiration_atoms.rowid=38198|74641638ef797f8fdfe2119401bb24d11cd329533974723aa4c69714bc12a135
SRC-R38760-3359fdbde02c7d94|inspiration_atoms.rowid=38760|3359fdbde02c7d94c7f6b6246dec1035c169278d8ba8badf9d1ff75326f8adde
SRC-R38905-61584791de25ec5e|inspiration_atoms.rowid=38905|61584791de25ec5eb31041d0559cebd56036f6180ae1cf2ff0d9b02ce93c043d
SRC-R38974-ff4c0bfe98995050|inspiration_atoms.rowid=38974|ff4c0bfe9899505075c37aca6bbbbd4bb54c858bb729c49f36581b3d81a2512c
SRC-R39014-86204c1193162890|inspiration_atoms.rowid=39014|86204c1193162890a379a7fcbc2a13bfd3cfe010d520c82bc63380b0880e273e
SRC-R39222-d1f4a3f51aeb0bd1|inspiration_atoms.rowid=39222|d1f4a3f51aeb0bd1473a6f748e91fd1934a9189f039eca86ceb9d7c7d8cb98b9
SRC-R39384-1f5a3a7265ff820e|inspiration_atoms.rowid=39384|1f5a3a7265ff820ee459779c689055113f5cb9e4af1377f4f4dd56900627694a
SRC-R39492-6e942c49ded67ce4|inspiration_atoms.rowid=39492|6e942c49ded67ce47fac3da8a372a14e4a8981f0eaea263bab1e81a8584e3c30
SRC-R39832-a46b3a89a2d3ec57|inspiration_atoms.rowid=39832|a46b3a89a2d3ec5737755aa74d1c0ccfa1734fbb4994ed607f6852327c6e8e7a
SRC-R39976-3f22647a8bcb6ba1|inspiration_atoms.rowid=39976|3f22647a8bcb6ba168befe4c04f12f3a955ea6f338987239025018c20fad0f21
SRC-R40067-f72616a58aca06ec|inspiration_atoms.rowid=40067|f72616a58aca06ecd6eff51c1bad105bd4a28a44589b82abbc9ae382d303b3a2
SRC-R40322-ce2eee6225d65c52|inspiration_atoms.rowid=40322|ce2eee6225d65c52b9620b28a298a259be10895c82403f48690f5a8da121ba61
SRC-R40527-bc25d16a173d0e03|inspiration_atoms.rowid=40527|bc25d16a173d0e03d25836e006090482bd052ee50c0beb080649560fe84d8303
SRC-R40800-95636ed9846c0977|inspiration_atoms.rowid=40800|95636ed9846c0977551799d92980ed548cef7ab745a2a151bef32b0cc65d819b
SRC-R40981-07483b694e14db64|inspiration_atoms.rowid=40981|07483b694e14db64bbba45a87d28e0aad89311fb11abb1627765f22e3839d745
SRC-R40983-0ee36c0cd394096d|inspiration_atoms.rowid=40983|0ee36c0cd394096d2714dba9b202bcc0379f91922dd54876fcb70bfac3430523
SRC-R40999-72da2e49bc8503c6|inspiration_atoms.rowid=40999|72da2e49bc8503c68b04ade661ead55a8b07e3b4865eb4e86a2c0f2c03968bcc
SRC-R41002-1cc8a1e9196b8458|inspiration_atoms.rowid=41002|1cc8a1e9196b8458f25ca13a3189c530a97428879a6437c4c01e4f98726f8f9f
SRC-R41063-f9599eb73eea5ab7|inspiration_atoms.rowid=41063|f9599eb73eea5ab71a4dc6dcd88961376ccb7c50f5f4652181f47fee0e43402f
```

## Synthetic fixture identifiers

These are abstract test labels only; they contain no source or campaign
material and are not producer fixtures:

| Synthetic ID | Status and intended input |
| --- | --- |
| `SYN-T01-SESSION-A`, `SYN-T01-SESSION-B` | Hypothetical session boundaries for an actor-continuity check; no event, actor history, or knowledge is asserted. |
| `SYN-T02-PARTY-CHOICE-01` | Hypothetical party defeat/ignore choice for a conditional-front composition; no authored outcome is asserted. |
| `SYN-T03-REPORT-CHAIN-01` | Hypothetical carrier, audience, belief, delay, and correction slots; values remain unfilled. |
| `SYN-T06-RESTORE-01` | Hypothetical pre-event restore with a discarded-future worker; no restore was run. |
| `SYN-T07-CAMPAIGN-A`, `SYN-T07-CAMPAIGN-B` | Two hypothetical campaigns used to name divergent instantiations of the same seed ID; no campaign data is present. |
| `SYN-MB2-BLUEPRINT-01` | Empty blueprint/projection identity for Builder-shaped composition and agreement checks; no module content is authored here. |
| `SYN-MB2-SEED-ABSENT-01`, `SYN-MB2-SEED-INVALID-01` | Hypothetical missing/invalid-seed conditions for resilience expectations; no new producer data is invented. |
| `SYN-MB2-PROVIDER-UNAVAILABLE-01` | Hypothetical unavailable-provider condition for a no-call resilience case; no provider is contacted. |

## TITAN-shaped scenario mapping

All expected observations below are evaluation expectations, not observed
results. `H-01` through `H-06` identify the six existing handover fixture
groups mapped to this manifest for this contract; each group refers only to
the `SRC-...` IDs listed here. Synthetic labels identify test harness
slots and do not assert facts about the source rows.

| Scenario | Inputs | Expected observation | Inherited cap and current missing coverage |
| --- | --- | --- | --- |
| Actor continuity | H-01: `SRC-R10875-bfa0dcc8fe39a8ff`; synthetic `SYN-T01-SESSION-A/B`. | A bounded dossier should preserve authored constraints and distinguish known evidence from unknowns across sessions; no personality, event, or knowledge continuity is proven by this source ID alone. | Per canonical fixture: at most 8 atoms, 24 components, 16 evidence entries, 16 references, and 12 KiB. No session chain, continuity evaluation, or semantic validation is present. |
| Faction front and counterplay | H-03: `SRC-R313-07c5912eac29ca50`, `SRC-R36393-8f11a3bced21bb0f`, `SRC-R440-5af534450efcca59`, `SRC-R17930-d252d72bebbcad0e`; synthetic `SYN-T02-PARTY-CHOICE-01`. | A convoy dependency may support conditional opportunities; defeating or ignoring a plan must not force convergence. The four inputs do not establish a shared faction, event, or causal relation. | Same per-fixture caps; the group has 4 source IDs. No authored decision trace, consequence comparison, or measured composition is present. |
| News and knowledge | H-03 as above for delayed-report topic; H-04: `SRC-R2802-4962eef8f43c4ec1` for an ambiguous clue; synthetic `SYN-T03-REPORT-CHAIN-01`. | Carrier, audience, belief, reliability, delay, and later correction should remain distinct; an ambiguous clue must not resolve an occupant or become a fact. H-04 is paired only as a synthetic composition, not a seeded link to H-03. | Same per-fixture caps; no report chain, audience authorization test, belief update, or correction evidence exists. |
| Weather | H-05: `SRC-R9405-a35940cbd7357cae`, `SRC-R313-07c5912eac29ca50`, `SRC-R4273-c953f52eb6d07fbb`. | A forecast must remain distinct from actual game-time conditions; conditional benefits/costs must not be promoted to a shared journey, invented mechanic, or historical fact. | Same per-fixture caps; the three inputs are separate fragments. No game-time progression or weather-mechanics test is present. |
| Evidence and alignment | H-06: `SRC-R14130-7fe7fc06f8c5923e`, `SRC-R498-056888558a7d267d`, `SRC-R110-ba7508af537916e7`; H-02: `SRC-R17173-cf4d5d9476fa8021`, `SRC-R14130-7fe7fc06f8c5923e`. | Evidence support must remain separate from alignment and five-head affinity; repeated recollection or an uncommitted intention earns no new realized credit. Unknown, unaligned, and known-neutral remain distinct. | Same per-fixture caps; no evidence ledger, committed-intention input, score evaluation, or semantic review is present. |
| Restore and isolation | Synthetic `SYN-T06-RESTORE-01`; no source-derived event or campaign identity. | After a hypothetical restore, discarded-future work must not affect the restored timeline or another campaign; unknown scope should fail closed. | Same per-fixture caps; all inputs are synthetic placeholders. No restore, worker, campaign-isolation, or runtime behavior was exercised. |
| Shared seed, divergent campaigns | `SRC-R10875-bfa0dcc8fe39a8ff` reused as the same seed identity in synthetic `SYN-T07-CAMPAIGN-A/B`. | Two hypothetical campaigns may instantiate the same reusable seed differently without cross-campaign contamination; source identity and campaign-specific decisions must remain separate. | Same per-fixture caps; no actual campaign, instantiation, or isolation evidence exists. |

## Applicable Module Builder-shaped cases

The applicable planning scope is MB2's use of the delivered pilot for retrieval
and blueprint composition. These are case contracts only; they do not claim a
Module Builder implementation, producer-material review, live build, or release.

| Builder case / plan gate | Inputs | Expected observation | Missing coverage |
| --- | --- | --- | --- |
| B3 enrichment quality / MB2 bounded retrieval | Seed hash and selected IDs from H-01, H-03, H-05; `SYN-MB2-BLUEPRINT-01` for review record slots. | Any later consumer should retain exact seed IDs/version and transformation provenance, record accepted and rejected suggestions separately from facts, and receive human review of specificity, causal coherence, and playable value. | This manifest stores no fragment text or selected retrieval result; no rights clearance, accepted/rejected suggestion, retrieval API, or human judgment was performed. |
| B4 standalone presentation | H-01, H-03, and H-05 IDs only as references; `SYN-MB2-BLUEPRINT-01`. | A future human-DM projection should be independently runnable without server or seed access and contain complete running information rather than a raw data dump. | No blueprint, presentation, adventure, server-independence check, or human-DM review is included. |
| B5 representation agreement | `SYN-MB2-BLUEPRINT-01`; paired human-DM and NEQ/TITAN projection slots remain empty. | Compare identity, quantities, locations, mechanics, dependencies, knowledge, and secret boundaries across projections of one approved model. | No projections or agreement observations exist; this fixture contract does not author module content. |
| B9 compatibility/resilience (MB1-MB5 shared gate; MB2-applicable conditions only) | `SYN-MB2-SEED-ABSENT-01`, `SYN-MB2-SEED-INVALID-01`, `SYN-MB2-PROVIDER-UNAVAILABLE-01`. | Missing/invalid seed or a provider/seed failure must preserve inspectable work and never produce false completion or silently relabel a seedless build as enriched. | Conditions are synthetic placeholders; there is no failure injection, provider call, runtime test, or recovery evidence. |

B1/B2 are MB0/MB1 source-ingest gates; B6 is MB3; B7 is MB4; and B8/B10
belong to MB3/MB5. They are not claimed as covered by these MB2 fixtures.
Production-seed verification and rights clearance remain blocked on the
separate Pilot P6 contract; this 240-row manifest cannot satisfy them.

## Fixture caps, thresholds, and owners

The inherited handover fixture caps apply per canonical fixture, not as
production prompt or storage budgets: at most 8 atoms, 24 components, 16
evidence entries, 16 references, and 12 KiB per canonical fixture. These caps
do not imply that any case has been executed or that a larger workload is
approved.

Hard safety outcomes remain zero data loss, zero unauthorized disclosure, zero
seed mutation, and no partial success. Every unratified quality or resource
threshold, including relevance, continuity, unsupported assertions,
provenance, latency, tokens, storage, import/recovery time, and operational
complexity, is **PENDING OWNER RATIFICATION**. No candidate measurement is
authorized before the owner records the applicable workload, machine, sample
population, method, and threshold. A later threshold change cannot retroactively
turn a failed measurement into a pass.

### Owner

- Fixture contract owner: Memory Pilot P0 consumer-contract track.
- TITAN owns engine-level acceptance; Memory Pilot owns its substrate fixtures;
  Module Builder owns its MB2 consumer and blueprint-composition cases.
- The project owner retains threshold ratification, rights/publication
  decisions, and any cross-track reviewer assignments not established by the
  cited plans. No individual reviewer is inferred or assigned here.
- Additional fixture reviewer: **PENDING OWNER RATIFICATION** where the owning
  plans do not name one.

### Open decisions

- Ratify each applicable quality/resource threshold and its workload, machine,
  sample population, and measurement method before any candidate run.
- Name additional cross-track fixture reviewers, if required.
- Clarify the section 10.3 "scope correction follows" entry and decide
  separately whether the owner wants the overview changed. Section 10.3 remains
  unresolved and the overview is outside this task's edit scope.
- Resolve seed rights/publication status and full-corpus acceptance separately;
  neither is established by the manifest or its hashes.
- Decide which future consumer boundary (adapter, additive migration, or
  read-only catalogue) owns validation and retrieval; no boundary is selected
  by this fixture document.

### Stop points

- Stop if either authorized disposable-copy hash is absent or differs; do not
  re-copy from an installed source.
- Stop before reading, querying, or copying from any installed database or
  campaign, or any database outside the two named `tmp/` copies.
- Stop before provider/network use, producer contact/export, full-corpus
  processing, data mutation, runtime/gameplay tests, or a candidate measurement
  whose thresholds are pending.
- Do not infer relationships from labels, text similarity, ordering, or
  fixture composition; the seed copy contains zero `atom_relations`.
- Keep `producer-request.md` withdrawn and non-actionable. Do not recreate or
  act on it.
- Do not edit `plans/v2-narrative-overview.md`; the section 10.3 disposition is
  an owner-only handoff.
