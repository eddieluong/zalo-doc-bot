"""Picks the AI backend from LLM_PROVIDER (gemini | claude). Both expose the same three functions."""
import config

if config.LLM_PROVIDER == "claude":
    from llm_claude import answer, transcribe_image, transcribe_pdf  # noqa: F401
else:
    from llm_gemini import answer, transcribe_image, transcribe_pdf  # noqa: F401
