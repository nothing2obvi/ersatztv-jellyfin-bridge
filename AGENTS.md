# Project workflow

- Keep application source, tests, dependencies and generic documentation synchronized with the canonical implementation before publication.
- Keep personal URLs, credentials, local paths and deployment settings out of tracked files and image layers. Keep config.yml ignored.
- Preserve the README vibecoding disclaimer and use generic examples.
- Never run scripts/sync_private.py: it targets a retired deployment. Release operations do not authorize deployment.
- Release tags and titles contain only the version, for example v0.3.0.
- Run all bridge tests with FFmpeg/FFprobe before publication.
- Publish AMD64 and ARM64 version tags by verifying and reusing the immutable index in release-image.json. The canonical builder owns latest. Never rebuild or overwrite latest from this repository.
