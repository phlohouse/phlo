### Fixed
- phlo-dlt: `pii` also covers a column that the source spells differently or nests. Its
  original value was stored before
- phlo-dlt: refuse a source with several tables instead of mixing them into one
- phlo-dlt: a load no longer picks up rows that a stopped run left behind
- phlo-dlt, phlo-sling: a row without a value in its merge key fails the load instead of
  replacing other such rows
- phlo-dlt: accept declared decimals, 32-bit numbers and times on the first load, and
  whole numbers, dates and empty values that fit the contract
- phlo-dlt: a function that returns `None` fails unless `allow_empty` is set
- phlo-dlt: a function may return one dict, or be an async generator
- phlo-files: read folders with brackets in their name, `.gz` files, forwarded e-mails, very
  long CSV cells and files with an unknown character set
- phlo-files: a file that cannot be read no longer fails the others, and a new parser
  version or a higher `max_file_bytes` reads the files it concerns again
- phlo-files: reconnect when an SFTP server has restarted
