import base64
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import witness as w


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.system = 'aarch64-darwin'
        self.root = '/nix/store/' + '1' * 32 + '-fixture'
        self.nar = b'synthetic historical bytes'
        self.metadata = {self.root: {'narHash': 'sha256-' + base64.b64encode(
            hashlib.sha256(self.nar).digest()).decode(), 'narSize': len(self.nar), 'references': []}}
        self.proof = w.digest({'commit': w.COMMIT, 'policy': w.POLICY, 'system': self.system,
                               'closure': w.digest({'roots': [self.root], 'metadata': self.metadata})})
        self.tag = (f'object {w.COMMIT}\ntype commit\ntag stable-{w.COMMIT}\n\n'.encode() +
                    w.encode({'commit': w.COMMIT, 'policy': w.POLICY,
                              'proofs': {self.system: self.proof}}))
        self.enterContext(patch.object(w, 'TAG', hashlib.sha1(
            f'tag {len(self.tag)}\0'.encode() + self.tag).hexdigest()))
        self.signer = Ed25519PrivateKey.generate()
        self.key = self.signer.public_key().public_bytes_raw()
        self.header = w.witness_header(self.system, self.root, self.metadata[self.root], self.proof)
        self.index = {'format': 'schildi-recovery-index-1', 'commit': w.COMMIT, 'tag': w.TAG,
                      'policy': w.POLICY, 'proof': self.proof, 'system': self.system,
                      'roots': [self.root], 'metadata': self.metadata}

    def signed(self, name, content):
        file = self.d / name
        file.write_bytes(content)
        path = w.fixed_path(hashlib.sha256(content).hexdigest(), 'schildi-recovery-' + name)
        # Independent encoding oracle: sign the bytes the native Nix writer emitted.
        nar = subprocess.check_output(['nix', 'nar', 'pack', file])
        nix32 = subprocess.check_output(['nix', 'hash', 'convert', '--to', 'nix32',
                                         'sha256-' + base64.b64encode(hashlib.sha256(nar).digest()).decode()],
                                        text=True).strip()
        signature = self.signer.sign(f'1;{path};sha256:{nix32};{len(nar)};'.encode())
        (self.d / (name + '.sig')).write_text(w.KEY_NAME + ':' + base64.b64encode(signature).decode())
        return path

    def materialize(self):
        witness = self.signed('witness', self.header + self.nar)
        self.index['witness'] = witness
        return {'root': self.root, 'witness': witness,
                'index': self.signed('index', w.encode(self.index))}

    def verify(self, subject):
        w.verify_pair(self.system, subject, self.tag, self.d, self.key)

    def test_native_nar(self):
        self.verify(self.materialize())

    def test_signed_different_nar(self):
        self.nar = self.nar[::-1]
        with self.assertRaisesRegex(ValueError, 'historical NAR differs'):
            self.verify(self.materialize())

    def test_signed_different_size(self):
        self.nar += b'x'
        with self.assertRaisesRegex(ValueError, 'trailing data'):
            self.verify(self.materialize())

    def test_signed_other_references(self):
        self.metadata[self.root]['references'] = [self.root]
        with self.assertRaisesRegex(ValueError, 'closure differs'):
            self.verify(self.materialize())

    def test_signed_subject_replay(self):
        for field in ('system', 'tag', 'commit', 'policy', 'proof', 'roots'):
            with self.subTest(field=field), patch.dict(self.index, {field: ['other'] if field == 'roots' else 'other'}):
                with self.assertRaisesRegex(ValueError, 'wrong index subject'):
                    self.verify(self.materialize())

    def test_signed_witness_for_other_subject(self):
        header = json.loads(self.header)
        for field in ('system', 'root', 'tag', 'proof', 'commit', 'policy', 'entry'):
            with self.subTest(field=field):
                self.header = w.encode(dict(header, **{field: 'other'})) + b'\n'
                with self.assertRaisesRegex(ValueError, 'wrong witness subject'):
                    self.verify(self.materialize())

    def test_immutable_tag_replay(self):
        subject = self.materialize()
        self.tag += b'\n'
        with self.assertRaisesRegex(ValueError, 'wrong immutable tag'):
            self.verify(subject)

    def test_missing_or_wrong_signatures(self):
        for name in ('index', 'witness'):
            for mode in ('missing', 'empty', 'other key'):
                with self.subTest(name=name, mode=mode):
                    self.signer = Ed25519PrivateKey.generate()
                    self.key = self.signer.public_key().public_bytes_raw()
                    subject = self.materialize()
                    sig = self.d / (name + '.sig')
                    if mode == 'missing':
                        sig.unlink()
                    elif mode == 'empty':
                        sig.write_text('')
                    else:
                        self.signer = Ed25519PrivateKey.generate()
                        self.signed(name, (self.d / name).read_bytes())
                    with self.assertRaises((FileNotFoundError, ValueError, InvalidSignature)):
                        self.verify(subject)

    def test_unapproved_content_address(self):
        subject = self.materialize()
        for field in ('witness', 'index'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.verify(dict(subject, **{field: subject[field].replace('/store/', '/other/')}))


if __name__ == '__main__':
    unittest.main()
