### Fixed
- phlo: refuse a project in which two packages have an asset with the same name,
  such as a model called `dlt_orders`. One took the place of the other without a
  word, so a load could stop running
