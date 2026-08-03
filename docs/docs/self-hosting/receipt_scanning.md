# Receipt Scanning

When adding an expense, a photo of a receipt can be scanned automatically: the store name, address, date, total amount and individual line items are extracted and used to pre-fill the expense form.

In the app this shows up as two extra buttons next to the regular "add expense" button on the Balances page: a camera button (mobile only) and an upload button (all platforms) to scan a receipt photo instead of entering the expense by hand.

This feature is disabled by default and is enabled by setting `OCR_MODEL`. Since the receipt photo is sent to the configured provider for processing, only enable this if you're comfortable sharing that data with them.

It's a server-wide setting (not something households can individually turn on or off), and every scan performed by any user makes one request to the configured provider, which may incur cost depending on their pricing.

## Choosing a model

Everything goes through [litellm](https://github.com/BerriAI/litellm), which offers two different APIs for reading a receipt. They are not interchangeable, so `OCR_MODE` decides which one `OCR_MODEL` is called through:

| `OCR_MODE` | litellm API | Models |
| --- | --- | --- |
| `document` | `litellm.ocr()` | Dedicated document/OCR endpoints. Only a few providers offer one (Mistral, Azure AI, Vertex AI), but they are purpose-built for documents/receipts and generally read small print more reliably. |
| `vision` | `litellm.completion()` | Any vision-capable chat model - OpenAI, OpenRouter, Ollama, Mistral, ... As general-purpose models they typically read receipts somewhat less reliably. |

If `OCR_MODE` is left unset it's guessed from the model name: names containing `ocr` use the document API, everything else uses the vision API. That covers the OCR models offered today, so you normally don't need to set it. If you do set it to anything other than `document` or `vision`, receipt scanning is treated as disabled rather than silently guessing.

### Common settings

- `OCR_MODEL`: The model to read receipts with, in litellm's `provider/model` notation. Setting it enables the feature.
- `OCR_MODE`: `document` or `vision`. Optional, see above.
- `OCR_API_KEY` / `OCR_API_KEY_FILE`: API key for `OCR_MODEL`. Optional - if unset, litellm falls back to whichever variable the provider expects (`OPENAI_API_KEY`, `MISTRAL_API_KEY`, ...). It deliberately does **not** fall back to `LLM_API_KEY`, since that key belongs to the ingredient-parsing model and may well be for a different provider.
- `OCR_API_URL`: Base URL, if the provider needs one. Falls back to `LLM_API_URL` so a self-hosted gateway serving both models only has to be configured once - set it explicitly if the two models live at different URLs.

### Mistral (dedicated OCR endpoint)

- `OCR_MODEL`: `mistral/mistral-ocr-latest`
- `OCR_API_KEY`: Your Mistral API key

### Mistral (vision chat)

- `OCR_MODEL`: `mistral/pixtral-large-latest` (or another [vision-capable Mistral model](https://docs.mistral.ai/getting-started/models/models_overview/))
- `OCR_API_KEY`: Your Mistral API key

### OpenAI

- `OCR_MODEL`: A vision-capable model (e.g. `gpt-4o`)
- `OCR_API_KEY`: Your OpenAI API key

### OpenRouter

- `OCR_MODEL`: The model name prefixed with `openrouter` (e.g. `openrouter/mistralai/pixtral-large`)
- `OCR_API_URL`: `https://openrouter.ai/api/v1`
- `OCR_API_KEY`: Your OpenRouter API key

### Other providers

Any other model [supported by litellm](https://docs.litellm.ai/docs/providers) can be used the same way as for [ingredient parsing](./ingredient_parsing.md) - set `OCR_MODEL` (and `OCR_API_URL`/`OCR_API_KEY` if required) accordingly.

## Using it in the app

On the Balances page of a household, open the "+" button:

- The camera icon (Android/iOS only) opens the device's document scanner to photograph a receipt directly.
- The upload icon (all platforms, including web) lets you pick an existing photo of a receipt from a file.

Either way, once the scan completes you land on the regular "add expense" form pre-filled with the store name, address, date, total, and a list of items you can edit, split between household members, or remove before saving - nothing is written until you confirm the form. If the amount detected from the receipt total doesn't match the sum of the line items, a warning is shown so you can double check before saving. If scanning fails (provider unreachable, receipt unreadable, or the feature isn't configured on the server), you'll see an error message and can fall back to entering the expense manually.
