# Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

## What is signed
`TavernCompanion.exe`, the Windows build of this repository, attached to each
[GitHub release](https://github.com/Voxikai/tavern-companion/releases). It is built by the
[release workflow](.github/workflows/release.yml) on GitHub-hosted runners from the tagged source in this
repository, and nothing else is signed. Third-party libraries bundled by PyInstaller (Python, Pillow, pystray)
come from their upstream projects.

## Team roles
| Role | Members |
|---|---|
| Authors (trusted committers) | [@Voxikai](https://github.com/Voxikai) |
| Reviewers (review outside contributions) | [@Voxikai](https://github.com/Voxikai) |
| Approvers (approve every signing request) | [@Voxikai](https://github.com/Voxikai) |

All members use multi-factor authentication on GitHub and SignPath. Every release signing request is approved
by hand before the signed file is published.

## Privacy
This program sends data to The Tavern service only as described in the [privacy policy](PRIVACY.md), and each
upload can be switched off in Settings.

## Verify a download
Right-click `TavernCompanion.exe`, Properties, Digital Signatures, or in PowerShell:
```powershell
Get-AuthenticodeSignature .\TavernCompanion.exe | Format-List Status, SignerCertificate
```
