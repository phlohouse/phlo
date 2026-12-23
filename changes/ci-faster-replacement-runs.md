### Changed
- ci: a push that replaces a running one starts its checks about two minutes sooner
- ci: the docs check on a pull request no longer uploads the built site, which took about a minute
- ci: the live-stack checks of a pull request run in rounds, so that the next pull request doesn't wait for runners
