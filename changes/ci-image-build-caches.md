### Changed
- ci: image build caches are written on `main` only, so a pull request no longer
  spends minutes uploading a cache that no other branch can read
- ci: the release rehearsal tries an image pull up to three times and prints why
  it failed
