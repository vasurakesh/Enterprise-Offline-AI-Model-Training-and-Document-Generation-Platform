"""Decides whether a model can serve inference, be fine-tuned, or needs conversion first.

Two different file types are involved. Ollama runs GGUF files, which are usually quantized.
LoRA and QLoRA training needs a Hugging Face checkpoint in safetensors format. An Ollama model
is therefore never assumed to be trainable.
"""

from dataclasses import asdict, dataclass, field

READY = "ready"
NEEDS_CONVERSION = "needs_conversion"
NEEDS_CHECKPOINT = "needs_checkpoint"
UNSUPPORTED = "unsupported"

# GGUF architecture -> (Hugging Face class, model_type). Only text models that PEFT handles with
# standard linear layers are listed; anything else is reported as unsupported, not guessed.
TRAINABLE = {
    "llama": ("LlamaForCausalLM", "llama"),
    "mistral": ("MistralForCausalLM", "mistral"),
    "mixtral": ("MixtralForCausalLM", "mixtral"),
    "qwen2": ("Qwen2ForCausalLM", "qwen2"),
    "qwen3": ("Qwen3ForCausalLM", "qwen3"),
    "gemma": ("GemmaForCausalLM", "gemma"),
    "gemma2": ("Gemma2ForCausalLM", "gemma2"),
    "gemma3": ("Gemma3ForCausalLM", "gemma3_text"),
    "phi2": ("PhiForCausalLM", "phi"),
    "phi3": ("Phi3ForCausalLM", "phi3"),
    "granite": ("GraniteForCausalLM", "granite"),
    "olmo2": ("Olmo2ForCausalLM", "olmo2"),
}
_TRAINABLE_CLASSES = {hf_class for hf_class, _ in TRAINABLE.values()}
_FULL_PRECISION = {"F32", "F16", "BF16"}


@dataclass
class Verdict:
    status: str
    summary: str
    steps: list[str] = field(default_factory=list)


@dataclass
class Report:
    inference: Verdict
    training: Verdict

    def as_dict(self) -> dict:
        return asdict(self)


def check_runtime_model(architecture: str, quantization: str, capabilities: list[str]) -> Report:
    """A model installed in Ollama."""
    if capabilities and "completion" not in capabilities:
        inference = Verdict(UNSUPPORTED, "This model does not generate text (for example, embeddings only).")
    else:
        inference = Verdict(READY, "Installed in Ollama and ready to run.")

    if architecture not in TRAINABLE:
        training = Verdict(
            UNSUPPORTED,
            f"Fine-tuning is not supported for the '{architecture or 'unknown'}' architecture.",
        )
        return Report(inference, training)

    hf_class = TRAINABLE[architecture][0]
    if quantization.upper() in _FULL_PRECISION:
        training = Verdict(
            NEEDS_CONVERSION,
            f"The weights are full precision ({quantization}) but in GGUF format. "
            "Training needs safetensors.",
            [
                f"Preferred: import the original Hugging Face checkpoint ({hf_class}).",
                "Otherwise, convert this GGUF file to safetensors, then import the result.",
            ],
        )
    else:
        training = Verdict(
            NEEDS_CHECKPOINT,
            f"These weights are quantized ({quantization or 'unknown'}), which discards precision "
            "that training needs. They can't be converted back.",
            [
                f"Get the original Hugging Face checkpoint of the same base model ({hf_class}).",
                "Import it as a model folder with its config, tokenizer and safetensors files.",
                "Select that checkpoint as the base model for fine-tuning.",
            ],
        )
    return Report(inference, training)


def check_checkpoint(info: dict) -> Report:
    """A Hugging Face model folder."""
    inference = Verdict(
        NEEDS_CONVERSION,
        "Ollama can't run this folder directly. It must be converted to GGUF first.",
        ["Convert the checkpoint to GGUF.", "Import the GGUF file to run it in Ollama."],
    )
    problems = []
    if info["architecture"] not in _TRAINABLE_CLASSES:
        problems.append(f"The '{info['architecture'] or 'unknown'}' architecture is not supported.")
    if info["needs_custom_code"]:
        problems.append("The model needs its own Python code to load, which is not allowed.")
    if info["quantization_method"]:
        problems.append(
            f"The weights are already quantized ({info['quantization_method']}). "
            "Import the unquantized checkpoint; QLoRA quantizes it while loading."
        )
    if not info["has_tokenizer"]:
        problems.append("The tokenizer files are missing.")
    if problems:
        return Report(inference, Verdict(UNSUPPORTED, problems[0], problems[1:]))
    steps = [] if info["has_chat_template"] else ["No chat template found: one must be chosen for training."]
    return Report(inference, Verdict(READY, "Has the format LoRA and QLoRA fine-tuning needs.", steps))


def check_adapter(info: dict) -> Report:
    base = info["base_model"] or "its base model"
    return Report(
        Verdict(
            NEEDS_CONVERSION,
            "An adapter can't run alone.",
            [f"Merge it with {base}.", "Convert the merged model to GGUF."],
        ),
        Verdict(UNSUPPORTED, f"An adapter is not a base model. Select {base} instead."),
    )
