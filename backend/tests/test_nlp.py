"""Verify Phase 3 classification contracts without consuming provider credits."""

import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from backend.app.schemas.nlp import NlpEntities, ResolveFlowIntent
from backend.app.services.intent_mapping import BITEXT_TO_RESOLVEFLOW, map_bitext_intent
from backend.app.services.nlp import analyze_message
from backend.app.services.openrouter_nlp import NlpProviderError, OpenRouterNlpProvider

EXAMPLE = "\u0627\u0644\u0627\u0648\u0631\u062f\u0631 \u0628\u062a\u0627\u0639\u064a \u0627\u062a\u0623\u062e\u0631"


class FakeProvider:
    """Return a fixed result and capture the normalized input."""

    def __init__(self, **fields: object) -> None:
        """Override fields from a valid delivery complaint prediction."""
        self.fields = fields
        self.text = ""

    def analyze(self, text: str) -> dict[str, object]:
        """Capture the input and return a dictionary with prediction fields."""
        self.text = text
        return dict(language="ar", dialect="egyptian", intent="DELIVERY_COMPLAINT",
                    sentiment="negative", urgency="normal", entities={}) | self.fields


def test_arabic_clarification_and_identifier_preservation() -> None:
    """Ask for an order ID only when neither it nor a tracking ID is available."""
    provider = FakeProvider()
    result = analyze_message(EXAMPLE, provider)
    assert (result.language, result.dialect) == ("ar", "egyptian")
    assert result.intent == ResolveFlowIntent.DELIVERY_COMPLAINT
    assert result.missing_entities == ["order_id"]
    assert result.requires_clarification
    provider.fields["entities"] = {"order_id": "#W1234567"}
    assert not analyze_message("  " + EXAMPLE + "   #W1234567  ", provider).requires_clarification
    assert provider.text == EXAMPLE + " #W1234567"


def test_cancellation_clarification_and_validation() -> None:
    """Compute missing cancellation details and reject malformed predictions."""
    provider = FakeProvider(intent="ORDER_CANCELLATION")
    assert analyze_message("Cancel my order", provider).missing_entities == ["order_id", "cancellation_reason"]
    with pytest.raises(ValidationError):
        analyze_message("hello", FakeProvider(entities={"quantity": -1}))
    with pytest.raises(ValidationError):
        analyze_message("hello", FakeProvider(intent="HALLUCINATED"))
    with pytest.raises(ValueError, match="empty"):
        analyze_message("   ", provider)


def test_bitext_mapping_covers_source_taxonomy() -> None:
    """Check that every recorded source intent has an explicit mapping."""
    project = Path(__file__).resolve().parents[2]
    report = json.loads((project / "data/reports/data_quality_report.json").read_bytes())
    assert BITEXT_TO_RESOLVEFLOW.keys() == report["bitext"]["intents"].keys()
    assert map_bitext_intent("return_policy") == ResolveFlowIntent.POLICY_QUESTION
    assert map_bitext_intent("delivery_time") == ResolveFlowIntent.UNKNOWN
    assert map_bitext_intent("unexpected_source_label") == ResolveFlowIntent.UNKNOWN


def test_openrouter_request_and_validated_result() -> None:
    """Exercise the OpenRouter API request and a representative structured response."""
    def respond(request: httpx.Request) -> httpx.Response:
        """Check the outgoing request and return a canned successful response.
        
        Args:
            request: The request captured by the mock HTTP transport.
        
        Returns:
            A OpenRouter API payload containing a valid tracking prediction.
        
        Raises:
            AssertionError: If the request's URL, credentials, body, or strict
                output schema differs from the expected request.
        """
        body = json.loads(request.content)
        assert request.url.host == "openrouter.ai"
        assert request.url.path == "/api/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer fixture-key"
        assert body["model"] == "meta/muse-ember-1.1:free"
        assert body["reasoning"] == {"effort": "low"}
        assert body["max_tokens"] == 4096
        assert body["provider"] == {"require_parameters": True, "data_collection": "deny"}
        assert body["messages"][-1]["content"] == "Track parcel ABC-123"
        assert body["response_format"]["type"] == "json_schema"
        fmt = body["response_format"]["json_schema"]
        assert fmt["strict"] is True
        schema = fmt["schema"]
        assert set(schema["required"]) == set(schema["properties"])
        entities = schema["$defs"]["NlpEntities"]
        assert set(entities["required"]) == set(entities["properties"])
        prediction = dict(language="en", dialect=None, intent="ORDER_TRACKING",
                          sentiment="neutral", urgency="normal",
                          entities=NlpEntities(tracking_id="ABC-123").model_dump())
        return httpx.Response(200, json={"choices": [
            {"finish_reason": "stop", "message": {"content": json.dumps(prediction)}},
        ]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = analyze_message(
            "Track parcel ABC-123", OpenRouterNlpProvider(client, "fixture-key", "meta/muse-ember-1.1:free"),
        )
    assert result.entities.tracking_id == "ABC-123"
    assert not result.requires_clarification


@pytest.mark.parametrize(("status", "part", "error"), [
    ("length", {}, "did not complete"),
    ("stop", {"refusal": "Cannot classify"}, "refused"),
    ("content_filter", {}, "refused"),
    ("stop", {"content": "{}"}, "invalid prediction"),
])
def test_openrouter_rejects_unusable_responses(status: str, part: dict[str, str], error: str) -> None:
    """Reject incomplete responses, refusals, and invalid structured data."""
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={
        "choices": [{"finish_reason": status, "message": part}],
    }))) as client:
        with pytest.raises(NlpProviderError, match=error):
            analyze_message("Help", OpenRouterNlpProvider(client, "fixture-key", "fixture-model"))
