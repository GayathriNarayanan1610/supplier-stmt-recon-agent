"""Rate limits: the client waits as Gemini asks, stops on a used-up daily quota, and the live
evaluation resumes after an interruption without paying for finished calls again."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from google.genai import errors

import recon.llm as llm
from recon.llm import GeminiClient, MappingProposal, QuotaExhausted

ROOT = Path(__file__).resolve().parent.parent
ANSWER = MappingProposal(ref_column="Ref", amount_column="Amount", currency_column="Cur", currency_in_amount=False,
                         amount_basis="net", ignored_columns=[], note="")


def rate_limited(quota_id="GenerateRequestsPerMinutePerProjectPerModel-FreeTier", delay="7s"):
    return errors.ClientError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": quota_id,
                                              "details": [{"retryDelay": delay}]}})


def response():
    return SimpleNamespace(parsed=ANSWER, text="", usage_metadata=SimpleNamespace(
        prompt_token_count=170, candidates_token_count=90, thoughts_token_count=0))


def client_with(outcomes):
    """A GeminiClient whose network call returns or raises the given outcomes in turn."""
    client = object.__new__(GeminiClient)
    client.model, client.thinking = "gemini-3.1-flash-lite", "minimal"
    client._config = lambda schema: None
    queue = list(outcomes)

    def generate_content(**_):
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
    client.client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    return client


@pytest.fixture
def waits(monkeypatch):
    slept = []
    monkeypatch.setattr(llm.time, "sleep", slept.append)
    return slept


def test_per_minute_limit_waits_as_asked_then_succeeds(waits):
    answer, usage = client_with([rate_limited(), rate_limited(), response()]).generate("p", MappingProposal)
    assert answer == ANSWER and usage.input_tokens == 170
    assert waits == [8.0, 8.0]                       # Gemini's retryDelay plus a second of margin


def test_without_a_delay_hint_it_backs_off(waits):
    client_with([rate_limited(delay=""), response()]).generate("p", MappingProposal)
    assert waits == [5]


def test_daily_quota_stops_at_once(waits):
    with pytest.raises(QuotaExhausted):
        client_with([rate_limited("GenerateRequestsPerDayPerProjectPerModel-FreeTier")]).generate("p", MappingProposal)
    assert waits == []


def test_gives_up_after_the_retry_limit(waits):
    with pytest.raises(errors.ClientError):
        client_with([rate_limited()] * (llm.MAX_RETRIES + 1)).generate("p", MappingProposal)
    assert len(waits) == llm.MAX_RETRIES


def test_live_eval_resumes_without_repeating_calls(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    import eval_mapping_live as live

    monkeypatch.setattr(live, "OUT", tmp_path / "mapping_eval.csv")
    monkeypatch.setattr(live.time, "sleep", lambda s: None)
    calls = {"n": 0}

    class Client:
        def __init__(self, model, thinking, stop_after=None):
            self.model = model

        def generate(self, prompt, schema):
            calls["n"] += 1
            if calls["n"] == 5 and not calls.get("resumed"):
                raise QuotaExhausted("daily quota used up")
            return ANSWER, llm.Usage(170, 90, 0)

    monkeypatch.setattr(live, "GeminiClient", Client)
    monkeypatch.setattr(sys, "argv", ["eval_mapping_live.py"])
    assert live.main() == 1                          # stopped by the quota
    assert len(live.load_done()) == 4                # the 4 finished calls were saved

    calls.update(n=0, resumed=True)
    assert live.main() == 0
    total = len(live.MODELS) * len(live.LAYOUTS)
    assert calls["n"] == total - 4                   # only the remaining calls were made
    assert len(live.load_done()) == total