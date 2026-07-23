# Receipt Scanning

When adding an expense, a photo of a receipt can be scanned automatically: the store name, address, date, total amount and individual line items are extracted and used to pre-fill the expense form.

This feature is disabled by default. To enable it you need to configure a vision-capable [Large Language Model (LLM)](https://github.com/BerriAI/litellm) that KitchenOwl can send the receipt photo to - multiple providers are supported.

Since the receipt photo is sent to the configured provider for processing, only enable this if you're comfortable sharing that data with them.

### Mistral

To use Mistral you need to set the following environment variables:

- `VISION_LLM_MODEL`: `mistral/pixtral-large-latest` (or another [vision-capable Mistral model](https://docs.mistral.ai/getting-started/models/models_overview/))
- `MISTRAL_API_KEY`: Your Mistral API key
- `MISTRAL_API_KEY_FILE`: Alternatively, reads the key from a file path (will override `MISTRAL_API_KEY`)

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
