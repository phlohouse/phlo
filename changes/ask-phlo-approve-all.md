### Added
- phlo-observatory, phlo-api: in a chat with Ask phlo, choose **Approve all actions** instead of
  **Ask for every action**. The chat then does what it would offer, sees how it went and goes on. It
  still waits for signatures, passwords and reviews. The choice holds for that chat,
  and a new one asks again.
- phlo-api: `POST /api/v1/assistant/asks` takes `approve_all`, and the decision about an agent request
  takes `ahead`, which marks it as approved before anybody saw it.
- phlo-api: rejecting an agent request that runs ends it after the step that it is at.

### Fixed
- phlo-observatory: an answer that was stopped shows what it had done or offered until then.
- phlo-observatory: a chat whose answer makes phlo start again follows it when phlo is back, and no longer
  stays stuck.
