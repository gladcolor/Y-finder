"""A local model behind an OpenAI-compatible server runs the conversation without a response chain
(no language model calls; the local client is faked)."""
from yfinder import agent
from yfinder.session import Session


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeLocal:
    """Step 1 asks for a tool that does not exist; step 2 answers. Rejects previous_response_id like such servers do."""

    def __init__(self):
        self.calls = []

    def create(self, **kw):
        assert "previous_response_id" not in kw, "local servers have no response chain"
        self.calls.append(kw)
        done = _Obj(type="response.completed", response=_Obj(id=f"resp_local{len(self.calls)}", usage=None))
        if len(self.calls) % 2 == 1:
            call = _Obj(type="function_call", call_id=f"call_{len(self.calls)}", name="no_such_tool", arguments="{}")
            return iter([_Obj(type="response.output_item.done", item=call), done])
        return iter([_Obj(type="response.output_text.delta", delta="Here are the data."), done])


def test_local_model_sends_the_whole_conversation(monkeypatch):
    fake = FakeLocal()
    monkeypatch.setattr(agent, "LOCAL_MODEL", "local-model")
    monkeypatch.setattr(agent, "LOCAL_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setattr(agent, "_local_client", _Obj(responses=fake))
    monkeypatch.setattr(agent, "client", lambda: (_ for _ in ()).throw(AssertionError("OpenAI client used")))
    s = Session(sid="local-test")
    evs = list(agent.run_turn(s, "Tree canopy for New Haven?", model="local-model", web=False))
    assert evs[-1]["type"] == "done" and len(fake.calls) == 2
    second = fake.calls[1]["input"]
    assert second[0]["role"] == "user" and "Tree canopy" in second[0]["content"]
    assert second[1] == {"type": "function_call", "call_id": "call_1", "name": "no_such_tool", "arguments": "{}"}
    assert second[2]["type"] == "function_call_output" and second[2]["call_id"] == "call_1"
    assert all(t.get("type") == "function" for t in fake.calls[0]["tools"])
    assert s.prev_response_id is None and s.local_history[-1] == {"role": "assistant", "content": "Here are the data."}
    # the next turn starts from the whole first turn
    list(agent.run_turn(s, "And for 2024?", model="local-model", web=False))
    third = fake.calls[2]["input"]
    assert third[:4] == s.local_history[:4] and "And for 2024?" in third[-1]["content"]


def test_other_models_keep_the_response_chain(monkeypatch):
    monkeypatch.setattr(agent, "LOCAL_MODEL", "local-model")
    monkeypatch.setattr(agent, "LOCAL_BASE_URL", "http://127.0.0.1:9/v1")
    assert agent.is_local("local-model") and not agent.is_local("gpt-6.1-terra")
    monkeypatch.setattr(agent, "LOCAL_BASE_URL", "")
    assert not agent.is_local("local-model")
