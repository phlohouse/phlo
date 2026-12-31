### Fixed
- phlo-api: Flo no longer ends with "The model had no answer" when it writes something
  long, such as several reports at once. It has room for 64,000 tokens instead of 8,000,
  and goes on in smaller pieces when that is still not enough
- phlo-api: when Flo has no answer, it says why: the answer was too long, it had looked
  up as much as it may, or the model stopped by itself after it was asked twice
- phlo: say that the account of the model reached its spend limit or has no credit left,
  and say so when the connection to Claude breaks off in the middle of an answer
