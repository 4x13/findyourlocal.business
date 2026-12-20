# findyourlocal.business

The website for **Local Businesses**: specials, daily deals and news from local businesses, by zip code. It's served by GitHub Pages at https://findyourlocal.business.

This repo also publishes the **membership list**, `site/data/memberships.json`: the businesses whose subscription Apple has confirmed is paid. The Local Businesses apps and this website show only businesses on that list.

- `site/`: the website (static HTML/JS, reads posts from CloudKit).
- `membership/verify_memberships.py`: asks Apple's App Store Server API about every business's subscription and writes the list. Tests: `python3 -m unittest discover -s membership -v`.
- `.github/workflows/memberships.yml`: runs the check every 15 minutes, commits the list when it changes, and deploys the site.

The app code lives in a separate private repo.
