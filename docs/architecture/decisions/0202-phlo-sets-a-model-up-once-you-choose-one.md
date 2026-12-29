# ADR 0202: phlo sets a language model up, once you choose one

## Status

Accepted (2026-12-27). Amends [ADR 0190](0190-people-can-ask-a-model-of-their-choice.md), points 1 and 2.

- Decision owner: phlo project maintainers
- Applies to `phlo assistant`, the `model_server` capability, the `ollama` service, the OpenAI provider, and the setup of Ask phlo in Observatory.

## Context

Ask phlo was off, and turning it on was left to people: install a model server, pick and download a model, raise how much it reads, find its address, type both into Settings. For the chat they saved a key under the right name on one page, and typed the name of a company's model on another. Nothing led from one step to the next. The button for the chat stayed hidden until everything was right, without a word about what was missing.

A model that reads too little answers with an error, and Ollama's default depends on the graphics memory: 4,096 tokens with less than 24 GiB, and more above that.

OpenAI's newest models take tools only over its Responses API, so the chat could not look anything up with them.

## Decision

1. **It stays off, and people choose.** phlo still turns nothing on by itself. It suggests a model, and shows what it downloads, where questions go and what that costs before anything happens.
2. **After the choice, phlo does the rest.** `phlo assistant use here` finds a model server that runs already, or adds one as a service. It gets the model, makes it read 16,384 tokens where the default is less, and asks it something.
3. **Settings change last.** They and the key are saved only after the model has answered. If anything fails, the project is as it was. Downloads are kept for the next try.
4. **A model server is a capability.** A package names its server, its service and the models it recommends for each kind of query engine. phlo's own is Ollama, in `phlo-core-plugins`.
5. **On a Mac the server is a process, also beside containers.** A container there cannot use the graphics processor, and a model without it is too slow.
6. **One guided setup.** Observatory asks who writes SQL, then who answers in the chat, tries the key, lists the models that it opens, and ends with the open chat. Every place that shows a part of this leads to it. The commands do the same.
7. **The button shows whenever Ask phlo is on.** Without a model for the chat it says so, and sets one up.
8. **OpenAI is asked over its Responses API.** Nothing is stored there, and the model's sealed thoughts go back with what it looked up. Other servers keep to chat completions.

## Consequences

- phlo names two models and their sizes, which have to be looked at again when better ones come out.
- A copy of the model with a longer reading length is made in Ollama. It shares the files of the first, and other programs that use the same Ollama are not affected.
- The models are not in a backup, because they can be downloaded again.
- A key that someone saved before choosing a company is offered to the one they choose, and kept until it is used.
- Tried live on Linux, with and without containers. The Mac process, OpenAI and Anthropic were tried only against stand-ins or refused keys.

## Alternatives considered

- **Bring a model with phlo.** Still rejected: it is gigabytes that most projects never use.
- **Install Ollama's app.** Rejected: it needs an administrator, changes the whole computer and updates itself. phlo keeps the program in its own folder.
- **Raise `OLLAMA_CONTEXT_LENGTH`.** Rejected: it changes every model of a server that may be somebody's own.
- **A model in a container on every computer.** Rejected: on a Mac it takes minutes for one answer.
