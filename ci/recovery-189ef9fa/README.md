# Schildi stable recovery proposal

This directory is an offline format proposal for stable commit
`189ef9fab43f98c7f38525cb0f5ed044f1e273df`. The annotated tag object is
`dbdf8049489ddbe41f5094aa9ed5b64426b44fc3`. No workflow calls these programs.

## Original bytes

The recovery audit verified the SHA-256 of the release assets below, the
reassembled Darwin ZIP, each embedded gzip checksum, and the size, SHA-256 and
exported references of every NAR. It took the transitive closure of the single
application root for each system, normalized the three metadata fields as the
channel verifier does, and reproduced each proof inside the immutable tag.

| System | Package release | Complete ZIP SHA-256 | NARs in export | Paths in release proof |
| --- | --- | --- | ---: | ---: |
| aarch64-darwin | packages-42984672271 | d27669f2644eb101da5f9ff76a2fe61d68d9428220a11b4cb1b230dc20c95744 | 3417 | 6 |
| aarch64-linux | packages-42984672312 | 977b454571566ef5e9455d74e01d75fe2a401e1ddae7693d96edf9068efeb716 | 3458 | 106 |
| x86_64-linux | packages-42984672312 | 7cedf34c7a7c460245993c393c35ee47aceb9dd05d5e0b78657263d3cd07a0da | 3449 | 106 |

The Darwin part hashes, in order, are
`e53b42fea273a758585607a322a2b7942f81ff880108588ca85bb2eefe8529bf` and
`e36d7e8d58700a26efb119dadc2ddb4e699db3e06064ced2f8cd779b6663326c`.
Only the application root in each proof had different metadata in Niks3. All
three original roots had empty signature sets. Searching the 151 durable ZIP
manifests available on 2026-12-02 found no signed copy of any exact root.
For each reconstructed v1 cache, Nix read the raw NAR and rejected the root
as untrusted with `nix store verify --sigs-needed 1`.

## What approval would authorize

A successful witness would establish that the present-day Niks3 signer signed
two data objects which identify and contain the bytes committed to by the old
tag. Historical root signatures remain unavailable. Reviewers must decide
whether this evidence can satisfy retention for these three subjects.

The witness is a non-executable flat file. Its first line binds the tag object,
commit, policy, system, original proof, original store path and original
metadata (including references). The remaining bytes are precisely the original
NAR. The second flat file, the index, names that witness and carries the complete
original closure metadata. Both wrappers have an empty Nix reference set.
Their six exact store paths are committed in `subjects.json`; rebuilding them
needs neither a cache writer nor a signing key.

The offline verifier requires **two actual Ed25519 Niks3 signatures** over the
standard Nix fingerprints of those wrappers. Content-addressed status alone
cannot satisfy this check. It computes both fingerprints from the flat data
and its canonical regular-file NAR serialization. It also independently hashes
the historical payload and recomputes the closure and system proof from the
index. A normal publisher can ask the cache to sign its own data. Changing a
byte or wrapper subject changes its reviewed address. Even if a caller supplies
new addresses, changing a root, reference set, system or policy must reproduce
the proof in the specific tag object. Replaying another tag object fails its
Git object ID check.

## Reproduce the offline checks

Use Python 3.11 or later with `cryptography`, Git and Nix with nix-command
enabled. Run from this directory. Supply the recovered v1 manifest and raw
root NAR as data. A successful prepare compares both computed addresses with
the reviewed values. A failed prepare can leave partial files in the new
directory.

```sh
python3 test_witness.py
python3 prepare.py "$system" "$original_manifest" "$original_root_nar" "$new_directory"
python3 witness.py "$system" "$new_directory"
```

The last command requires `index.sig` and `witness.sig`, each containing the
Niks3 signature from its respective published narinfo. It fails on the current
unsigned staging data. Synthetic tests use a disposable in-memory Ed25519 key
and Nix's own NAR writer. They sign replacement objects before exercising the
tag, proof, root, size, contents and reference checks.

## Production work requiring separate review

1. Reproduce all six addresses from the original checksummed assets in an
   unprivileged job using reviewed recovery code. Treat every historical NAR
   as opaque data. Keep the normal release targets and promotion policy intact.
2. Only after independent review, use an exact-revision, default-branch-only
   publisher with no caller-selected revisions, outputs or store paths. Use
   the normal Niks3 publication path for the six flat files. Pin **each**
   separately because neither flat file has Nix references. Cold-read their
   narinfos and NARs directly from Niks3, enforcing the Niks3 key, the exact
   uncompressed NAR hashes/sizes and both explicit signatures.
3. Integrate in the owning controller as a distinct retained-proof format
   limited to this tag object, these systems and these six reviewed addresses.
   Preserve v1 archive checks. The read path must validate the current tag object
   and proof, verify the witness pair, read and verify every other closure member
   from its normal origin, and recheck the full original proof before counting
   retention. The offline verifier alone does not perform this cold audit.
4. Only after publication, pin verification, and controller integration, record
   the verified selections and regenerate the owner helpers. Run the ordinary
   retention checks on the resulting default-branch commit.
