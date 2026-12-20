# findyourlocal.business (Local Businesses website + membership list)

Public repo `4x13/findyourlocal.business`. The apps are in the private repo `4x13/Local-Businesses` (`~/Documents/Local Businesses`), whose CLAUDE.md explains the whole system.

- `site/` is deployed to GitHub Pages by `.github/workflows/memberships.yml` (Pages source: GitHub Actions; custom domain findyourlocal.business).
- `site/data/memberships.json` is written only by `membership/verify_memberships.py`. Never edit it by hand. Our own demo businesses (for App Review) are listed in `membership/demo-businesses.json` and added to it.
- Field names in `site/app.js` must match `Shared/Models.swift` and `Config/CloudKitSchema.ckdb` in the app repo.
- `ACCOUNT_TOKEN_NAMESPACE` and `test_token_matches_swift` must match `AppConfig.accountToken(forBusiness:)` in the app repo.
- Secrets: `CLOUDKIT_PRIVATE_KEY`, `APPSTORE_KEY_ID`, `APPSTORE_ISSUER_ID`, `APPSTORE_PRIVATE_KEY` (App Store key is in AsherIO Group LLC, not SevenOTwo). Variables: `CLOUDKIT_ENVIRONMENT` (production, which TestFlight and App Store builds use) and `CLOUDKIT_KEY_ID` (the production server-to-server key; it overrides the older development key ID secret). This repo is public, so never commit keys; keep them in GitHub secrets only.
