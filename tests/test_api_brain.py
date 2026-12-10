from hodor.api_brain import HISTORY, ApiBrain


def test_trim_cuts_at_a_user_turn():
    b = ApiBrain.__new__(ApiBrain)
    b.messages = []
    for i in range(HISTORY):
        b.messages += [
            {"role": "user", "content": f"q{i}"},
            {"role": "assistant", "content": [{"type": "tool_use"}]},
            {"role": "user", "content": [{"type": "tool_result"}]},
        ]
    b._trim()
    assert len(b.messages) <= HISTORY
    assert b.messages[0]["role"] == "user" and isinstance(b.messages[0]["content"], str)
