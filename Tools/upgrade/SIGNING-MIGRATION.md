# Elitegram 13.3.1 signing migration

Elitegram 13.3.1 keeps the package name `com.skybotsdeveloper.elitegram` and uses version code `73469` for the universal release. This release starts a new, owner-authorized signing identity. Android requires a one-time fresh installation for copies installed under the old signing identity.

Before removing the old app, save any local files you need and confirm you can sign back into your Telegram accounts. Uninstalling erases device-local sessions, settings, themes, and Elitegram's local deleted-message archives. Telegram cloud chats are available after signing back in. Secret chats and other device-only data do not transfer.

Download the production APK from the official Elitegram GitHub release. Compare its SHA-256 with the published checksum and use Android's installer. After this migration, official updates signed by the new key can install in place. The Elitegram updater will never uninstall an existing app or reset its data.

New production signing certificate, SHA-256:

`305ad0e48f841ebc0012f9a89b26f5d3d3133ceae955a43bf9db1a8ae50cc8cd`
