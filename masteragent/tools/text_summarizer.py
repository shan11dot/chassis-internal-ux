import logging
from typing import Dict, Any, List
from masteragent.tools.call_llm import call_llm

logger = logging.getLogger("masteragent.tools.text_summarizer")

def summarize_text(text: str, max_bullets: int = 3) -> Dict[str, Any]:
    """
    Summarizes arbitrary text into concise key takeaways and action items.
    """
    prompt = f"""Summarize the following text into at most {max_bullets} concise bullet points.

Text:
\"\"\"
{text}
\"\"\"

Output format:
Bullet points only, each starting with '-'
"""
    res = call_llm(
        prompt=prompt,
        system_prompt="You are a professional executive summarization tool.",
        temperature=0.2
    )

    content = res.get("content", "")
    lines = [line.strip().lstrip("-").strip() for line in content.splitlines() if line.strip()]
    if not lines:
        lines = [text[:100] + "..."]

    return {
        "summary": " ".join(lines[:max_bullets]),
        "key_points": lines[:max_bullets]
    }
