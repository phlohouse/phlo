### Fixed
- phlo-observatory: when you make one of the models that Ask phlo suggested, the others stay. So do
  suggested metrics and drafted descriptions. They are still there after you leave the page or load
  it again, and those that you made link to their change.
- phlo-observatory: leaving the page no longer stops the model while it writes suggestions.

### Added
- phlo-api: `GET /api/v1/assistant/suggestions` lists what was suggested to you and what became of
  it, and `POST /api/v1/assistant/asks/{ask_id}/settle` says what you decided.
