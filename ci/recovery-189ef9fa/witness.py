"""Offline review of two signed flat-file objects. No network, store import or publication."""
import argparse
import base64
import hashlib
import hmac
import json
from pathlib import Path
import struct
import subprocess

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

COMMIT = '189ef9fab43f98c7f38525cb0f5ed044f1e273df'
TAG = 'dbdf8049489ddbe41f5094aa9ed5b64426b44fc3'
POLICY = '056895746110fda8c685a9f437418527502dd594390dbf154a62d9b4e36b6d36'
KEY_NAME = 'niks3.monke.fail-1'
KEY = base64.b64decode('q13GqiZgAxx7SyoLZInXoJjviZMOdNpfG03xs0VUD2M=')
SUBJECTS = Path(__file__).with_name('subjects.json')


def require(value, reason):
    if not value:
        raise ValueError(reason)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def padded(size):
    return bytes(-size % 8)


def nar_string(data):
    return struct.pack('<Q', len(data)) + data + padded(len(data))


# Nix serialization of a non-executable regular file, see test_native_nar.
PREFIX = b''.join(map(nar_string, (b'nix-archive-1', b'(', b'type', b'regular', b'contents')))
SUFFIX = nar_string(b')')


def fixed_path(hex_hash, name):
    return subprocess.check_output(
        ['nix-store', '--print-fixed-path', 'sha256', hex_hash, name], text=True
    ).strip()


def verify_file(stream, size, expected_path, signature, key, consume):
    """Check a real Nix signature even for a content-addressed, zero-reference file."""
    flat = hashlib.sha256()
    prefix = PREFIX + struct.pack('<Q', size)
    nar = hashlib.sha256(prefix)
    left = size
    while left:
        chunk = stream.read(min(left, 1024 * 1024))
        require(chunk, 'short data object')
        flat.update(chunk)
        nar.update(chunk)
        consume(chunk)
        left -= len(chunk)
    require(not stream.read(1), 'trailing data')
    require(fixed_path(flat.hexdigest(), Path(expected_path).name.partition('-')[2]) == expected_path,
            'wrong content-addressed object')
    suffix = padded(size) + SUFFIX
    nar.update(suffix)
    nix32 = subprocess.check_output(
        ['nix', 'hash', 'convert', '--from', 'base16', '--hash-algo', 'sha256',
         '--to', 'nix32', nar.hexdigest()], text=True
    ).strip()
    nar_size = len(prefix) + size + len(suffix)
    # The empty fifth field asserts an empty reference set for the wrapper.
    message = f'1;{expected_path};sha256:{nix32};{nar_size};'.encode()
    name, sep, data = signature.partition(':')
    require(sep and name == KEY_NAME and len(data) == 88, 'missing Niks3 signature')
    Ed25519PublicKey.from_public_bytes(key).verify(base64.b64decode(data, validate=True), message)


def tag_record(raw):
    header = f'tag {len(raw)}\0'.encode()
    require(hashlib.sha1(header + raw).hexdigest() == TAG, 'wrong immutable tag object')
    fields, annotation = raw.split(b'\n\n', 1)
    require(fields.splitlines()[:3] == [f'object {COMMIT}'.encode(), b'type commit',
                                       f'tag stable-{COMMIT}'.encode()], 'wrong stable release')
    record = json.loads(annotation)
    require(record['commit'] == COMMIT and record['policy'] == POLICY, 'wrong policy or revision')
    return record


def witness_header(system, root, entry, proof):
    return encode({'format': 'schildi-recovery-witness-1', 'commit': COMMIT, 'tag': TAG,
                   'policy': POLICY, 'system': system, 'root': root,
                   'proof': proof, 'entry': entry}) + b'\n'


def check_metadata(index, system, subject, proof):
    root = subject['root']
    metadata = index['metadata']
    expected = {'format': 'schildi-recovery-index-1', 'commit': COMMIT, 'tag': TAG,
                'policy': POLICY, 'proof': proof, 'system': system, 'roots': [root],
                'witness': subject['witness'], 'metadata': metadata}
    require(index == expected, 'wrong index subject')
    closure = digest({'roots': [root], 'metadata': metadata})
    require(digest({'commit': COMMIT, 'policy': POLICY, 'system': system, 'closure': closure}) == proof,
            'closure differs from immutable proof')
    return metadata[root]


def verify_pair(system, subject, tag, directory, key):
    proof = tag_record(tag)['proofs'][system]
    # Only fixed input names are opened. No NAR or archive member is extracted.
    data = bytearray()
    with (directory / 'index').open('rb') as stream:
        size = stream.seek(0, 2)
        require(0 < size < 256 * 1024, 'oversized index')
        stream.seek(0)
        verify_file(stream, size, subject['index'], read_signature(directory / 'index.sig'),
                    key, data.extend)
    index = json.loads(data)
    require(encode(index) == data, 'noncanonical index')
    entry = check_metadata(index, system, subject, proof)
    prefix = witness_header(system, subject['root'], entry, proof)
    raw_nar = hashlib.sha256()
    prefix_left = len(prefix)

    def consume(chunk):
        nonlocal prefix_left
        take = min(len(chunk), prefix_left)
        start = len(prefix) - prefix_left
        require(chunk[:take] == prefix[start:start + take], 'wrong witness subject')
        prefix_left -= take
        raw_nar.update(chunk[take:])

    with (directory / 'witness').open('rb') as stream:
        verify_file(stream, len(prefix) + entry['narSize'], subject['witness'],
                    read_signature(directory / 'witness.sig'), key, consume)
    actual = 'sha256-' + base64.b64encode(raw_nar.digest()).decode()
    require(hmac.compare_digest(actual, entry['narHash']), 'historical NAR differs')


def read_signature(path):
    with path.open('rb') as stream:
        value = stream.read(257)
    require(len(value) <= 256, 'oversized signature')
    return value.decode('ascii').strip()


if __name__ == '__main__':
    subjects = json.loads(SUBJECTS.read_bytes())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('system', choices=sorted(subjects))
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    raw_tag = subprocess.check_output(['git', 'cat-file', 'tag', TAG], cwd=SUBJECTS.parent)
    verify_pair(args.system, subjects[args.system], raw_tag, args.directory, KEY)
    print('Verified recovery objects for', args.system)
