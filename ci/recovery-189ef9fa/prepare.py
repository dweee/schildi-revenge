"""Construct flat review objects from a recovered v1 manifest and original root NAR."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess

import witness as w


def prepare(system, manifest, nar, directory, root, proof):
    metadata = manifest['metadata']
    closure = w.digest({'roots': [root], 'metadata': metadata})
    w.require(w.digest({'commit': w.COMMIT, 'policy': w.POLICY, 'system': system,
                        'closure': closure}) == proof, 'different original proof')
    w.require(manifest['roots'] == [root] and manifest['archivedPaths'] == [root] and
              manifest['commit'] == w.COMMIT and manifest['system'] == system and
              manifest['policy'] == w.POLICY and manifest['version'] == 1, 'wrong v1 manifest')
    entry = metadata[root]
    prefix = w.witness_header(system, root, entry, proof)
    witness_hash = hashlib.sha256(prefix)
    payload = hashlib.sha256()
    directory.mkdir()
    with nar.open('rb') as source, (directory / 'witness').open('xb') as target:
        target.write(prefix)
        left = entry['narSize']
        while left:
            chunk = source.read(min(left, 1024 * 1024))
            w.require(chunk, 'short historical NAR')
            target.write(chunk)
            payload.update(chunk)
            witness_hash.update(chunk)
            left -= len(chunk)
        w.require(not source.read(1), 'long historical NAR')
    w.require(base64.b64decode(entry['narHash'].removeprefix('sha256-'), validate=True)
              == payload.digest(), 'wrong historical NAR')
    witness = w.fixed_path(witness_hash.hexdigest(), 'schildi-recovery-witness')
    index = w.encode({'format': 'schildi-recovery-index-1', 'commit': w.COMMIT, 'tag': w.TAG,
                      'policy': w.POLICY, 'system': system, 'proof': proof,
                      'roots': [root], 'metadata': metadata, 'witness': witness})
    (directory / 'index').write_bytes(index)
    return {'root': root, 'witness': witness,
            'index': w.fixed_path(hashlib.sha256(index).hexdigest(), 'schildi-recovery-index')}


if __name__ == '__main__':
    subjects = json.loads(w.SUBJECTS.read_bytes())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('system', choices=sorted(subjects))
    parser.add_argument('manifest', type=Path)
    parser.add_argument('nar', type=Path)
    parser.add_argument('new_directory', type=Path)
    args = parser.parse_args()
    raw_tag = subprocess.check_output(['git', 'cat-file', 'tag', w.TAG], cwd=w.SUBJECTS.parent)
    proof = w.tag_record(raw_tag)['proofs'][args.system]
    with args.manifest.open('rb') as stream:
        data = stream.read(256 * 1024)
    w.require(len(data) < 256 * 1024, 'oversized manifest')
    subject = subjects[args.system]
    computed = prepare(args.system, json.loads(data), args.nar, args.new_directory, subject['root'], proof)
    w.require(subject == computed, 'different reviewed object addresses')
    print('Prepared', computed['index'], computed['witness'])
