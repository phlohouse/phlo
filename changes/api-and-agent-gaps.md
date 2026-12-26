### Fixed
- phlo-api, phlo-mcp: the list of contracts has the ones that phlo-transform and dbt models carry
  themselves.
- phlo-api, phlo-mcp: `diff_schema` and the API's schema comparison work for models, and on a puddle or
  pond for tables that each run builds again.
- phlo-ducklake: the history of a table that is built again goes back past the last build. Going back to
  an older version of such a table matches columns by name, and the API says which column stops it when
  its type changed.
- phlo-api: old Ask phlo chats and the record of what was sent go after `keep_days`, also when nobody
  asks anything. When rows, errors or logs may no longer be shown, earlier answers that used them are no
  longer sent with the next question.
- phlo: a query with an `ai_` function stops when the model's answers cannot be read ten times in a row.
- phlo: the security record says that a request was allowed when only some of its tables were refused.
- phlo-api: making a service account again works after giving it its role failed.
- phlo-mcp: `phlo mcp install vscode` and `phlo mcp install amp` write to the files that those programs
  read, and leave a settings file with comments alone.
