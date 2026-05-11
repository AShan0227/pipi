from pathlib import Path

import pytest

from apis.comfyui_client import (
    ComfyUIError,
    first_image_ref_from_history,
    load_workflow_template,
    workflow_with_placeholders,
)


def test_workflow_with_placeholders_preserves_types():
    workflow = {
        "1": {
            "inputs": {
                "text": "{{PROMPT}}",
                "negative": "avoid {{NEGATIVE_PROMPT}}",
                "width": "{{WIDTH}}",
                "height": "{{HEIGHT}}",
                "seed": "{{SEED}}",
                "prefix": "pipi_{{CACHE_BUST}}",
            }
        }
    }

    filled = workflow_with_placeholders(
        workflow,
        prompt="AI news concept",
        negative_prompt="fake screenshot",
        width=720,
        height=1280,
        seed=42,
    )

    inputs = filled["1"]["inputs"]
    assert inputs["text"] == "AI news concept"
    assert inputs["negative"] == "avoid fake screenshot"
    assert inputs["width"] == 720
    assert inputs["height"] == 1280
    assert inputs["seed"] == 42
    assert inputs["prefix"].startswith("pipi_")
    assert "{{CACHE_BUST}}" not in inputs["prefix"]


def test_first_image_ref_from_history_handles_nested_comfy_response():
    history = {
        "prompt_id": {
            "outputs": {
                "7": {
                    "images": [
                        {"filename": "pipi.png", "subfolder": "run_1", "type": "output"}
                    ]
                }
            }
        }
    }

    assert first_image_ref_from_history(history) == {
        "filename": "pipi.png",
        "subfolder": "run_1",
        "type": "output",
    }


def test_load_workflow_template_rejects_missing_file(tmp_path):
    with pytest.raises(ComfyUIError):
        load_workflow_template(Path(tmp_path) / "missing.json")


def test_bundled_empty_image_workflow_loads():
    workflow = load_workflow_template(
        Path(__file__).resolve().parents[1] / "config" / "comfyui_workflows" / "empty_image_api.json"
    )

    filled = workflow_with_placeholders(workflow, prompt="unused", width=320, height=568, seed=1)
    assert filled["1"]["class_type"] == "EmptyImage"
    assert filled["1"]["inputs"]["width"] == 320
    assert filled["1"]["inputs"]["height"] == 568
