### Added
- observatory: Ask phlo's chat can search the web and read pages, such as the documentation of an API, with OpenAI's or Claude's own search. Its answer links to the pages. Once it has seen rows, errors or logs, you approve each search. The new setting `assistant.search_web` turns this off
- phlo-api: an action request can say `wait`, so that a person decides also where the project lets agents do it
- phlo: a model provider can offer to search the web, with the capability `WebReader`

### Fixed
- observatory: Ask phlo no longer pulls you back down when you scroll up at the moment that its answer grows
- phlo-api: after an agent's step writes a file, the next step waits until every environment has read it. A change to a file that was there already counts too, and a file that adds no table no longer costs 20 seconds. An orchestrator that is away no longer stops the file from being written
- observatory: Ask phlo's note that a page stayed open goes away with the next question
