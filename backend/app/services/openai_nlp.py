"""Call the OpenAI Responses API and validate its structured prediction."""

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


class OpenAINlpProvider:
    """Use a configured model and HTTP client for one prediction at a time."""

    def __init__(self, client: httpx.Client, api_key: str, model: str) -> None:
        """Configure the provider with a caller-owned HTTP client.

        Args:
            client: HTTP client used for requests. The caller owns its lifecycle.
            api_key: Credential for the OpenAI API.
            model: Model ID that supports structured output.

        Raises:
            ValueError: If the credential or model ID is blank.
        """
        if not api_key.strip() or not model.strip():
            raise ValueError("Configure OPENAI_API_KEY and NLP_OPENAI_MODEL")
        self.client = client
        self.api_key = api_key
        self.model = model

    def analyze(self, text: str) -> dict[str, object]:
        """Submit one message to OpenAI and validate the prediction.

        Send the text as customer input with a strict response schema and
        request storage disabled. The HTTP request uses a 30-second timeout.

        Args:
            text: Normalized customer message to submit to the provider.

        Returns:
            Prediction fields for language, dialect, intent, sentiment, urgency,
            and entities. The caller calculates clarification separately.

        Raises:
            NlpProviderError: If the request fails, the response is incomplete,
                the model refuses, or the prediction fails parsing or validation.
        """
        try:
            response = self.client.post(
                "https://api.openai.com/v1/responses",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "instructions": CLASSIFY_MESSAGE,
                    "input": [{"role": "user", "content": text}],
                    "store": False,
                    "max_output_tokens": 1500,
                    "text": {"format": {
                        "type": "json_schema", "name": "nlp_prediction", "strict": True,
                        "schema": _strict_schema(NlpPrediction.model_json_schema()),
                    }},
                },
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
            if payload["status"] != "completed":
                raise NlpProviderError("NLP provider response did not complete")
            parts = [
                part for item in payload["output"] if item["type"] == "message"
                for part in item["content"]
            ]
            if any(part["type"] == "refusal" for part in parts):
                raise NlpProviderError("NLP provider refused message analysis")
            output = "".join(part["text"] for part in parts if part["type"] == "output_text")
            return NlpPrediction.model_validate_json(output).model_dump()
        except httpx.HTTPStatusError as exc:
            raise NlpProviderError(f"NLP provider returned HTTP {exc.response.status_code}") from None
        except httpx.RequestError:
            raise NlpProviderError("NLP provider request failed") from None
        except (KeyError, TypeError, ValueError):
            raise NlpProviderError("NLP provider returned an invalid prediction") from None
