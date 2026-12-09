"""Analyze one message from stdin using the configured OpenAI model."""

import json
import os
import sys

import httpx
from dotenv import load_dotenv

from backend.app.services.nlp import MAX_MESSAGE_CHARS, analyze_message
from backend.app.services.openai_nlp import NlpProviderError, OpenAINlpProvider


def main() -> int:
    """Analyze one message from standard input.

    Load local environment settings and call the configured OpenAI
    provider. Write the result as JSON or send an error to standard error.

    Returns:
        Zero on success or one for a configuration, input, or provider error.
    """
    load_dotenv()
    try:
        with httpx.Client() as client:
            provider = OpenAINlpProvider(
                client, os.getenv("OPENAI_API_KEY", ""), os.getenv("NLP_OPENAI_MODEL", ""),
            )
            result = analyze_message(sys.stdin.read(MAX_MESSAGE_CHARS + 1), provider)
    except (ValueError, NlpProviderError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result.model_dump(mode="json"), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
