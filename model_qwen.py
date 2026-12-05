"""Local Qwen3-VL-2B-Instruct. Same decide() signature as the stub.

Weights are config.QWEN_DIR and are not committed. Set HARNESS_MODEL=qwen.
The model returns text. Clicks still go out as element ids.
"""
import config
from model_gemini import _parse, _prompt

_model = None
_processor = None


def _load():
    global _model, _processor
    if _model is not None:
        return
    from transformers import AutoProcessor, Qwen3VLForConditionalGeneration
    path = str(config.QWEN_DIR)
    _processor = AutoProcessor.from_pretrained(path, local_files_only=True)
    _model = Qwen3VLForConditionalGeneration.from_pretrained(
        path, dtype="auto", device_map="auto", local_files_only=True
    )


def decide(observation, state):
    _load()
    messages = [{
        "role": "user",
        "content": [
            {"type": "image", "image": observation.som_screenshot_path},
            {"type": "text", "text": _prompt(observation, state)},
        ],
    }]
    inputs = _processor.apply_chat_template(
        messages, tokenize=True, add_generation_prompt=True,
        return_dict=True, return_tensors="pt",
    )
    inputs = inputs.to(_model.device)
    generated = _model.generate(**inputs, max_new_tokens=400)
    trimmed = generated[:, inputs["input_ids"].shape[-1]:]
    text = _processor.batch_decode(trimmed, skip_special_tokens=True)[0]
    return _parse({"candidates": [{"content": {"parts": [{"text": text}]}}]})
