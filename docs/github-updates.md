# GitHub updates | 0.6.0 (Build 12) | Candidate

Second Brain > Проверить обновления… checks GitHub Releases. Optional launch checks run at most once per day after a successful check. Installation requires confirmation. The updater only manages the signed bundle in ~/Applications. Earlier versions need one initial installation of a build containing the updater.

## Release contract

- Use the existing GitHub repository (numeric ID 1474800593). A different repository needs an explicit code review and a new bootstrap build. No branch, external feed or mirror is accepted.
- Build on Apple Silicon from a clean reviewed commit with ./menubar/build.sh --build-only. Run the macOS checks and test a real restart on an isolated machine. Attach the resulting ZIP as Second-Brain-X.Y.Z-macOS-arm64.zip to the stable release vX.Y.Z. The GitHub asset must include a SHA-256 digest and the bundle build must increase. Publish only after approval.
- The client uses the existing GitHub CLI session when available. Private access needs repository contents read permission. No token is saved by the updater. Without gh only public releases are available via the GitHub API.
- Trust rests on GitHub and the repository's release publishers. A digest from GitHub detects damaged downloads. Local ad-hoc code signing checks integrity and does not authenticate a developer identity. Protect release write access.
- The updater validates the release again after confirmation, waits for the sync lock to be available or reports a busy state, creates a verified application ZIP in Application Support/Second Brain/recovery, exchanges bundles and waits for the local dashboard. If the new process fails the startup check the helper exchanges the bundles back and reopens the previous version.
- Recovery covers application files only. Do not ship incompatible database migrations through this channel without a separate data recovery plan. After a power loss, keep the recovery ZIP and inspect the installed version before retrying.

## Acceptance

Run TEST_BUNDLE_ZIP=menubar/build/Second-Brain.zip /usr/bin/python3 -B -m unittest tests.test_updater on macOS. Also check offline operation, denied private access, active sync, user cancellation, successful restart, startup failure and restart after rollback. Verify the running version in About and the installed Info.plist independently. The workflow does not install, publish, or change production.
