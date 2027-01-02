# Your own model call (`model_call`)

With `model_call=`, the modes `quick`, `standard` and `auto` send their model calls to a Python function of yours in place of
a built-in provider: any provider, gateway or local server, or recorded answers. This page is the whole contract. The
option is new and may change in a minor release ([Stability](STABILITY.md)).

The library has been measured with its built-in providers only, not with other models through this option.

## Example

```python
from section_anything import section

def ask(prompt):
    reply = my_client.generate(prompt, max_tokens=prompt.max_output_tokens)  # your own client
    return reply.text, reply.input_tokens, reply.output_tokens

tree = section("paper.pdf", "quick", model_call=ask, model="my-model",
               prices={"my-model": {"input": 0.10, "output": 0.50}})  # USD per 1M tokens
```

It works the same on `asection`, `section_many` and `asection_many`, and on `write_guidance` and `awrite_guidance`. It is not
available on the command line or in the MCP server. The loader packages do not pass it on, and the option has not been tested through them.

## What goes with it

- `model=` is required: the name of the model your function calls. Its price comes from `prices=` or from the built-in
  list. Without a name or a price the run is refused before the PDF is read, as no cost cap could be worked out.
- A price of 0 means no cap, as for local models.
- The arguments `api_key=`, `base_url=` and `provider=` are refused beside it. The same settings in `settings=` or in the
  environment are ignored: they change neither where the calls go nor the estimate of the cost.
- Mode `local` is refused, and so are model names that start with `ollama/` or `browser/`. Mode `free` accepts the option and
  never calls the function.

## What the function gets

One argument, a `str`: the instructions, the answer format and the document text. It also carries its parts:

| Attribute | What it is |
|---|---|
| `prompt.system` | the instructions, with the answer format written out |
| `prompt.user` | the document text of this call; the whole prompt is `system`, a blank line, `user` |
| `prompt.schema` | the JSON schema of the answer, as a dict; a provider's strict mode can ask for changes to it |
| `prompt.max_output_tokens` | the most output tokens the cost cap allows this call |

The prompt holds the document's text, and a document can contain instructions. Call a model without tools, not an agent
that can act, and treat the reply as untrusted. The document's text goes wherever your function sends it.

For type hints, `section_anything.model_call` has `ModelPrompt` (the argument) and `ModelCall` (the function).

`standard` sends up to about 160,000 characters of document text in one call.

## What it returns

- The answer's text as a `str`, or `(text, input_tokens, output_tokens)`.
- A count is a whole number of any integer type (True and False are not counts), up to 10**12, or None when it is not
  known. A count of 0 for text that is not empty is taken as not known.
- The text must hold one JSON object that fits the schema, and no other opening brace outside it. A code fence or words
  around it do no harm, and braces inside the answer's own strings do not count. A second object is refused, whether it
  fits or not, and so is an opening brace in the words around the answer: what stands there could be the real answer, in
  JSON that cannot be read. Strip a model's thinking, drafts and examples in your function. The same object twice counts as one.
- A text that ends inside a JSON object that was never closed counts as cut off, wherever that object began; a stray open
  brace at the very end is one too. So does a text with anything around the object, a code fence included, when your
  function's output count shows that the whole output limit was used: it may have stopped before the real answer. An object
  that was broken off earlier, with words or the answer after it that cannot belong to it, is by itself no cut-off: it is
  refused like any other opening brace outside the answer.
- A text longer than 16 characters for each output token the call was allowed (512,000 characters at 32,000 tokens) is refused
  before it is read. It does not count as cut off.
- An answer that cannot be used is asked for once more; then the call fails with an error that names the problem and never
  quotes the text. In `standard`, a long part of the document whose answer was cut off is then read as two halves.
- A return value of another type is an error and is not tried again.

## Threads

The function must be a plain one, not an async one. Each call runs on a thread of its own, so the function must be safe
to call from several threads at once:

- up to two calls at once for a document, and up to eight with `parallel_windows=True`;
- with `section_many(workers=...)`, up to two for each of the documents read at the same time;
- up to four in `write_guidance`.

A call that takes longer than `SECTIONANY_LLM_TIMEOUT_SECONDS` (300 by default) is given up. It cannot be stopped: it goes on
in its thread, beside the numbers above: while such calls are still running, more than two (or eight) can run at once for a
document, and in a batch they can pile up until the function returns. A call that never returns leaves its thread behind
until the program ends, and threads of calls that were given up are stopped without notice when the program ends. Give your client a time limit of its own.

## The cost cap

The per-document cap is checked before every call, as for a built-in provider, and `prompt.max_output_tokens` is lowered to
what is left of it. The cap holds as far as the function

- passes that limit on to the model,
- returns the real counts of everything that was sent and received,
- sends nothing beyond the prompt: text that it adds is not seen before the call, and is counted afterwards only when the
  counts include it,
- does not raise an error after the model has answered. Return the text and the counts, also for an answer that you find
  unusable, or the cap cannot see that call.

Return the counts when your client has them. Without them:

- **The cost is an estimate, on the high side.** The text is counted at a little more than one token per byte, which is far
  more than ordinary text takes. The reported cost can then be several times the real cost, and it can come out above
  the cap. A long document can reach the cap and step down to a cheaper mode after paying for calls. An answer that is
  empty or seen to be cut off is counted at no less than the call's whole output limit, as it probably used it.
- **The estimate can also be too low.** It does not see reasoning that the model does not show, text that your function
  adds to the prompt, tries that your client makes on its own (turn them off), or anything the model wrote that the
  function does not return.
- **A cut-off can go unseen.** A reply that stopped at the output limit after a draft, before the real answer began, cannot be
  told from a finished one, and the draft is taken.
- **The result says so.** `tree.usage["estimated_calls"]` counts these calls, and `tree.warnings` has a line. The message of a
  run that stopped at the cap says that its figure is an estimate. `write_guidance` returns only text, so it logs the line.

A call is counted at the most it could cost when it was given up at its time limit, when it was cancelled while it ran
(another part of the document failed, or you stopped the run), or when it returned something that is not an answer. A
call that raised an error is counted as not billed.

If the provider had already answered a call that raised, the real cost is higher than shown. So the result tells how many
calls raised an error, also when a later try succeeded: in `tree.usage["raised_calls"]`, and in a line of `tree.warnings`.
`write_guidance` logs the line. The message of a run that stopped at the cap gives the number too; that is the only error
message that does, also for a document that failed in `section_many`.

In `section_many`, the `cost_usd` of a document that failed can be an estimate too. Its error message says so when the run
stopped at the cap.

Pass a new `Usage` for each document. A tally that already holds estimated calls keeps its estimate note in the runs that
use it later, with or without this option.

## Errors

An error that your function raises is tried again by the rules for a provider's errors:

- HTTP status 400, 401, 402, 403, 404, 413 or 422: not tried again.
- HTTP status 429, 503 or 529: waits and is tried again, up to six times. These tries do not use up the one retry of the other errors.
- HTTP status 408, 409 or another one from 500 to 599, or a dropped connection (Python's `ConnectionError`): waits, and is
  tried once more.
- Any other error: tried once more, at once.

So one call of the library is at most eight calls of your function. No try is made that would have less than half of
the time limit left: the tries and waits of one call share twice the time limit.

What is read from the error:

- **The status** is the first whole number from 400 to 599 among `status_code`, `response.status_code`, `status` and `code`.
- **The wait** is the `retry-after` (or `retry-after-ms`) header in `response.headers` or `headers`, in capitals or not. Without
  one, the waits start at about one second and double, up to 30 seconds.
- An error with a status is not tried again when its `code`, `error_code` or `type` is a provider's name for no credit left
  (such as `insufficient_quota`), or when it has the header `x-should-retry: false`.

After the last try the run fails with `LlmCallFailed`, and your exception is its `__cause__`. Two extra calls are the
exception: when the second reading of a part of the document, or the question about headings that the model left out,
fails, the run goes on with what it has. `KeyboardInterrupt` and `SystemExit` are not caught: they end the run as they are.

A printed traceback of the final error, or `logger.exception`, shows your exception and its message too, through `__cause__`.
Keep document text and keys out of your exception messages, or log only `str(error)`.

The library's messages and logs give the type of your exception, and its `status_code` and a short text `code` when it has
them. They do not give its message, which could hold document text, unless it is one of the library's own exceptions.
