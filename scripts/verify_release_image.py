"""Verify release bytes against a prebuilt public multiarchitecture image."""
import json
import os
from pathlib import Path
import subprocess
import tempfile


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def main():
    metadata = json.loads(Path('release-image.json').read_text())
    image, digest = metadata['image'], metadata['digest']
    if os.environ['RELEASE_TAG'] != 'v' + metadata['version']:
        raise SystemExit('Release tag must match release-image.json')
    latest = run('docker', 'buildx', 'imagetools', 'inspect', image + ':latest', '--format', '{{json .Manifest}}')
    if json.loads(latest)['digest'] != digest:
        raise SystemExit('latest moved; reconcile the canonical image before releasing')
    index = json.loads(run('docker', 'buildx', 'imagetools', 'inspect', image + '@' + digest, '--raw'))
    manifests = {m.get('platform', {}).get('architecture'): m for m in index['manifests']
                 if m.get('platform', {}).get('os') == 'linux'}
    if not {'amd64', 'arm64'} <= manifests.keys():
        raise SystemExit('Both AMD64 and ARM64 are required')
    for arch in ('amd64', 'arm64'):
        ref = image + '@' + manifests[arch]['digest']
        subprocess.run(['docker', 'pull', '--platform', 'linux/' + arch, ref], check=True)
        container = run('docker', 'create', '--platform', 'linux/' + arch, ref)
        try:
            with tempfile.TemporaryDirectory() as directory:
                for name in ('bridge.py', 'requirements.txt'):
                    target = Path(directory) / name
                    subprocess.run(['docker', 'cp', container + ':/app/' + name, str(target)], check=True)
                    if target.read_bytes() != Path(name).read_bytes():
                        raise SystemExit(f'{arch}: {name} differs from released source')
        finally:
            subprocess.run(['docker', 'rm', container], check=True)
        print(f'{arch}: released application and dependency bytes match {ref}')


if __name__ == '__main__':
    main()
