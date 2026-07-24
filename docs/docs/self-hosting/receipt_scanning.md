# Receipt Scanning

When adding an expense, a photo of a receipt can be scanned automatically: the store name, address, date, total amount and individual line items are extracted and used to pre-fill the expense form.

In the app this shows up as two extra buttons next to the regular "add expense" button on the Balances page: a camera button (mobile only) and an upload button (all platforms) to scan a receipt photo instead of entering the expense by hand.

This feature is disabled by default and requires configuring one of two OCR providers below. Since the receipt photo is sent to the configured provider for processing, only enable this if you're comfortable sharing that data with them.

It's a server-wide setting (not something households can individually turn on or off), and every scan performed by any user makes one request to the configured provider, which may incur cost depending on their pricing.

## Choosing a provider

There are two independent ways to run OCR, controlled by which environment variables you set:

1. **Mistral's dedicated OCR endpoint** (`mistral-ocr-latest`) - purpose-built for documents/receipts, generally the most accurate option. Enabled by setting `MISTRAL_API_KEY`.
2. **A generic vision-capable chat model via [litellm](https://github.com/BerriAI/litellm)** - works with many providers (OpenAI, OpenRouter, Ollama, and Mistral too), but as a general-purpose vision model it typically reads receipts somewhat less reliably than Mistral's dedicated OCR model. Enabled by setting `VISION_LLM_MODEL`.

If only one of `MISTRAL_API_KEY` / `VISION_LLM_MODEL` is set, that path is used automatically. If **both** are set, Mistral's dedicated OCR endpoint is used by default (for backwards compatibility). To force a specific path regardless of what else is set, use:

- `OCR_PROVIDER`: `mistral` or `litellm`. If set to a provider whose required variable isn't configured, receipt scanning is treated as disabled (it does **not** silently fall back to the other provider).

### Mistral (dedicated OCR endpoint)

- `MISTRAL_API_KEY`: Your Mistral API key
- `MISTRAL_API_KEY_FILE`: Alternatively, reads the key from a file path (will override `MISTRAL_API_KEY`)

### Mistral (via litellm)

If you'd rather route Mistral through litellm instead of the dedicated OCR endpoint (e.g. to keep all your AI provider config uniform, at the cost of OCR accuracy), set:

- `OCR_PROVIDER`: `litellm`
- `VISION_LLM_MODEL`: `mistral/pixtral-large-latest` (or another [vision-capable Mistral model](https://docs.mistral.ai/getting-started/models/models_overview/))
- `MISTRAL_API_KEY` (see above)

### OpenAI

To use OpenAI you need to set the following environment variables:

- `VISION_LLM_MODEL`: A vision-capable model (e.g. `gpt-4o`)
- `OPENAI_API_KEY`: Your OpenAI API key

### OpenRouter

To use OpenRouter you need to set the following environment variables:

- `VISION_LLM_MODEL`: The model name prefixed with `openrouter` (e.g. `openrouter/mistralai/pixtral-large`)
- `VISION_LLM_API_URL`: `https://openrouter.ai/api/v1`
- `OPENROUTER_API_KEY`: Your OpenRouter API key

### Other providers

Any other vision-capable model [supported by litellm](https://docs.litellm.ai/docs/providers) can be used the same way as for [ingredient parsing](./ingredient_parsing.md) - set `VISION_LLM_MODEL` (and `VISION_LLM_API_URL` if required) accordingly, plus whichever API key environment variable that provider expects.

## Using it in the app

On the Balances page of a household, open the "+" button:

- The camera icon (Android/iOS only) opens the device's document scanner to photograph a receipt directly.
- The upload icon (all platforms, including web) lets you pick an existing photo of a receipt from a file.

Either way, once the scan completes you land on the regular "add expense" form pre-filled with the store name, address, date, total, and a list of items you can edit, split between household members, or remove before saving - nothing is written until you confirm the form. If the amount detected from the receipt total doesn't match the sum of the line items, a warning is shown so you can double check before saving. If scanning fails (provider unreachable, receipt unreadable, or the feature isn't configured on the server), you'll see an error message and can fall back to entering the expense manually.
