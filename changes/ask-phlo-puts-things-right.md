### Added
- observatory: Ask phlo's chat reads the project's code and the folders that data comes from, so that it finds why a load failed and not only that it did. A new setting, `assistant.show_files`, turns this off
- observatory: the chat offers to change a file or a model, load tables for a range of days, or run a command. The page shows exactly what would happen, nothing happens until you press the button, and the chat then goes on from how it went. Commands and changes to files other than models work only at the lakehouse's own computer
- observatory: with `assistant.show_rows`, the chat can run a query that only reads, and sees up to 20 rows of it
- phlo-api: `/project-files` lists, reads and searches a project's files, for people who may change the project

### Fixed
- phlo: runs that failed because a file was missing, a different one each day, now count as one reason, and the page says which file and which days
- observatory: the chat hears which days are still not loaded, instead of only how often a load failed
