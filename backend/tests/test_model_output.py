from app.workflow.model_output import unwrap_json_fence


def test_unwraps_only_complete_json_code_fences() -> None:
    assert unwrap_json_fence('```json\n{"ok": true}\n```') == '{"ok": true}'
    assert unwrap_json_fence('{"ok": true}') == '{"ok": true}'
    incomplete = "```json\n{\n"
    assert unwrap_json_fence(incomplete) == incomplete.strip()
