"""Call the OpenRouter Chat Completions API and validate its structured prediction."""

from typing import Any

import httpx

from backend.app.schemas.nlp import NlpPrediction
from backend.app.services.nlp_prompt import CLASSIFY_MESSAGE


class NlpProviderError(RuntimeError):
    """Signal that the provider did not return a usable prediction."""


def _strict_schema(node: dict[str, Any]) -> dict[str, Any]:
    """Adapt a Pydantic JSON schema for strict provider output.

    Modify the schema in place. Require all object properties, preserve
    nullable value types, and leave local value constraints to Pydantic.

    Args:
        node: JSON Schema object, including any nested definitions to adapt.

    Returns:
        The same dictionary after adaptation.
    """
    for field in ("default", "pattern", "minLength", "maxLength", "minimum", "exclusiveMinimum"):
        node.pop(field, None)
    if "properties" in node:
        node["required"] = list(node["properties"])
        node["additionalProperties"] = False
    for value in node.values():
        if isinstance(value, dict):
            _strict_schema(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    _strict_schema(item)
    return node


class OpenRouterNlpProvider:
    """Use a configured model and HTTP client for one prediction at a time."""

    def __init__(self, client: httpx.Client, api_key: str, model: str) -> None:
        """Configure the provider with a caller-owned HTTP client.

        Args:
            client: HTTP client used for requests. The caller owns its lifecycle.
            api_key: Credential for the OpenRouter API.
            model: Model ID that supports structured output.

        Raises:
            ValueError: If the credential or model ID is blank.
        """
        if not api_key.strip() or not model.strip():
            raise ValueError("Configure OPENROUTER_API_KEY and NLP_OPENROUTER_MODEL")
        self.client = client
        self.api_key = api_key
        self.model = model

    def analyze(self, text: str) -> dict[str, object]:
        """Submit one message to OpenRouter and validate the prediction.

        Send the text with a strict response schema and exclude routes that
        collect data. Muse Ember uses a low reasoning setting and a larger
        token budget to leave room for the structured answer. The HTTP
        request uses a 30-second timeout.

        Args:
            text: Normalized customer message to submit to the provider.

        Returns:
            Prediction fields for language, dialect, intent, sentiment, urgency,
            and entities. The caller calculates clarification separately.

        Raises:
            NlpProviderError: If the request fails, the response is incomplete,
                the model refuses, or the prediction fails parsing or validation.
        """
        generation: dict[str, Any] = {"max_tokens": 1500}
        if self.model == "meta/muse-ember-1.1:free":
            generation = {"max_tokens": 4096, "reasoning": {"effort": "low"}}
        try:
            response = self.client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": CLASSIFY_MESSAGE},
                        {"role": "user", "content": text},
                    ],
                    "provider": {"require_parameters": True, "data_collection": "deny"},
                    **generation,
                    "response_format": {"type": "json_schema", "json_schema": {
                        "name": "nlp_prediction", "strict": True,
                        "schema": _strict_schema(NlpPrediction.model_json_schema()),
                    }},
                },
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
            if payload.get("error"):
                raise NlpProviderError("NLP provider returned an error")
            choice = payload["choices"][0]
            message = choice["message"]
            if message.get("refusal") or choice["finish_reason"] == "content_filter":
                raise NlpProviderError("NLP provider refused message analysis")
            if choice["finish_reason"] != "stop":
                raise NlpProviderError("NLP provider response did not complete")
            return NlpPrediction.model_validate_json(message["content"]).model_dump()
        except httpx.HTTPStatusError as exc:
            raise NlpProviderError(f"NLP provider returned HTTP {exc.response.status_code}") from None
        except httpx.RequestError:
            raise NlpProviderError("NLP provider request failed") from None
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            raise NlpProviderError("NLP provider returned an invalid prediction") from None
