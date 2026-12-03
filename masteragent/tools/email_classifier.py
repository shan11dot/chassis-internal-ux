import json
import re
import logging
from typing import Dict, Any, List, Optional
from masteragent.tools.call_llm import call_llm

logger = logging.getLogger("masteragent.tools.email_classifier")

def classify_email(
    subject: str,
    body: str,
    categories: Optional[List[str]] = None,
    sender: Optional[str] = None
) -> Dict[str, Any]:
    """
    Classifies an email into one of the designated categories.
    Default categories: ['enquiry', 'support', 'other'].
    Returns category label, confidence, priority, and reasoning.
    """
    if not categories:
        categories = ["enquiry", "support", "other"]

    categories_normalized = [c.strip().lower() for c in categories]
    cat_list_str = ", ".join(f"'{c}'" for c in categories_normalized)

    prompt = f"""You are an enterprise email classifier. Classify the following email into EXACTLY ONE of these categories: [{cat_list_str}].

Email Sender: {sender or 'Unknown'}
Email Subject: {subject}
Email Body:
\"\"\"
{body}
\"\"\"

Respond strictly in valid JSON format with the following keys:
- "category": (one of: {cat_list_str})
- "confidence": (number between 0.0 and 1.0)
- "priority": ("high", "medium", or "low")
- "reasoning": (one concise sentence explaining why)
"""

    # Try LLM classification first
    llm_res = call_llm(
        prompt=prompt,
        system_prompt="You are an expert customer operations email classification model. Always return valid JSON.",
        temperature=0.1,
        response_format="json"
    )

    if llm_res.get("status") == "SUCCESS":
        try:
            parsed = json.loads(llm_res["content"])
            chosen = str(parsed.get("category", "")).strip().lower()
            if chosen in categories_normalized:
                return {
                    "category": chosen,
                    "confidence": float(parsed.get("confidence", 0.95)),
                    "priority": str(parsed.get("priority", "medium")),
                    "reasoning": str(parsed.get("reasoning", "Classified by GPT-4o.")),
                    "model": llm_res.get("model", "gpt-4o")
                }
        except Exception as e:
            logger.warning(f"Error parsing LLM response: {e}")

    # Deterministic Semantic Heuristic Fallback
    text = f"{subject} {body}".lower()

    # Normalize out publication issues e.g. "issue #142" or "issue 14"
    cleaned_text = re.sub(r'\bissue\s*(?:#|\d+)', 'publication_edition', text)

    # Check for newsletter / digest / general announcement signals
    is_newsletter = bool(re.search(r'\b(newsletter|digest|tech weekly|weekly digest|edition|unsubscribe)\b', cleaned_text))
    has_critical_error = bool(re.search(r'\b(500|crash|outage|down|timeout error|broken)\b', cleaned_text))

    # Rule 1: Support / Technical issues / bugs
    support_keywords = [
        "error", "bug", "broken", "issue", "failure", "fail", "ticket", "crash",
        "down", "problem", "cannot login", "urgent", "not working", "exception",
        "500", "404", "incident", "outage", "troubleshoot", "glitch", "fix"
    ]
    # Rule 2: Enquiry / Sales / Pre-sales / Pricing / Demos
    enquiry_keywords = [
        "quote", "pricing", "price", "demo", "cost", "feature", "sales", "inquire",
        "inquiry", "interested", "purchase", "enterprise", "plan", "trial", "pilot",
        "consultation", "specs", "rfp", "rfi", "onboarding"
    ]

    support_score = sum(1 for kw in support_keywords if re.search(r'\b' + re.escape(kw) + r'\b', cleaned_text))
    enquiry_score = sum(1 for kw in enquiry_keywords if re.search(r'\b' + re.escape(kw) + r'\b', cleaned_text))

    if is_newsletter and not has_critical_error and "other" in categories_normalized:
        return {
            "category": "other",
            "confidence": 0.92,
            "priority": "low",
            "reasoning": "Detected newsletter or periodic technical publication.",
            "model": "heuristic-semantic-classifier"
        }

    chosen_cat = "other"
    confidence = 0.85
    priority = "low"
    reasoning = "Does not exhibit specific technical issue or commercial inquiry signals."

    if support_score > 0 and support_score >= enquiry_score and "support" in categories_normalized:
        chosen_cat = "support"
        confidence = min(0.70 + (support_score * 0.08), 0.98)
        priority = "high" if any(k in text for k in ["urgent", "crash", "outage", "down", "fail"]) else "medium"
        reasoning = f"Detected {support_score} technical support and error-related keywords."
    elif enquiry_score > 0 and "enquiry" in categories_normalized:
        chosen_cat = "enquiry"
        confidence = min(0.70 + (enquiry_score * 0.08), 0.98)
        priority = "medium"
        reasoning = f"Detected {enquiry_score} product inquiry, pricing, or demo request keywords."
    else:
        chosen_cat = "other" if "other" in categories_normalized else categories_normalized[0]

    return {
        "category": chosen_cat,
        "confidence": round(confidence, 2),
        "priority": priority,
        "reasoning": reasoning,
        "model": "heuristic-semantic-classifier"
    }
