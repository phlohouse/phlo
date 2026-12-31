### Fixed
- phlo-api: a load of more than about 300 days shows the right time left and the log of the day it is on; Observatory asked about only 200 of the waiting days at a time, so it missed most of those that had finished
- phlo-api: keeping Observatory open no longer slows down a load of hundreds of days, since it reads them in a few pages instead of one by one
- phlo-api: a load of more than 500 days no longer hides older runs that wait for approval under "Checked first"
- phlo-observatory: Jobs shows how the latest days of a long load went, and not the last days, which have not begun
- phlo: the event stream reports the days of a long load as they begin and end, on DBOS and Airflow
