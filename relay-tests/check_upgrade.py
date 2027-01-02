"""Check a prior npm tarball against the real installer without running its code."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys
import tarfile
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install


def check(archive, integrity, version):
    with archive.open('rb') as stream, tempfile.TemporaryDirectory() as name:
        digest = base64.b64encode(hashlib.sha512(stream.read()).digest()).decode()
        if integrity != 'sha512-' + digest:
            raise ValueError('npm integrity mismatch')
        stream.seek(0)
        home = Path(name).resolve()
        with tarfile.open(fileobj=stream) as tar, patch.object(Path, 'home', return_value=home):
            manifest = tar.getmember('package/package.json')
            if not manifest.isfile():
                raise ValueError('Expected a regular package.json')
            meta = json.load(tar.extractfile(manifest))
            if (meta['name'], meta['version']) != ('context-duet', version):
                raise ValueError('Unexpected package or version')
            names = set(tar.getnames())
            if 'package/relay/scripts/relay.py' not in names:
                raise ValueError('Missing ContextDuet entry point')
            # Only copy regular data to paths chosen by the new installer.
            for path, _, _ in install.changes(False):
                if 'skills' not in path.relative_to(home).parts:
                    continue
                rel = path.relative_to(home).parts[3:]
                source = '/'.join(rel)
                if source.endswith('.cjs'):
                    source = 'relay/bundle/' + source
                elif not source.startswith('web/extension/'):
                    source = 'relay/' + source
                if 'package/' + source not in names:
                    continue  # Newly installed in the next release.
                member = tar.getmember('package/' + source)
                if not member.isfile():
                    raise ValueError(source)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(tar.extractfile(member).read())
            return len(list(install.changes(False)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('integrity', help='npm view context-duet@PREVIOUS dist.integrity')
    parser.add_argument('version', help='Expected previous npm version')
    args = parser.parse_args()
    print('Upgrade preflight passed. Pending files including hook configs', check(args.archive, args.integrity, args.version))
