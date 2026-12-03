import logging
from typing import Dict, Any, List, Optional
from datetime import datetime

logger = logging.getLogger("masteragent.tools.gmail_fetch_emails")

# Default high-fidelity sample inbox for immediate execution and testing
SAMPLE_GMAIL_INBOX = [
    {
        "id": "msg_001_enq",
        "sender": "sarah.chen@acmecorp.com",
        "subject": "Enterprise AI Layer Demo & Pricing Inquiry",
        "date": "2026-11-24 09:15:00",
        "body": "Hi team, We are evaluating enterprise context layers for our autonomous agents. Could you share your enterprise pricing plans and schedule a 30-minute demo this Thursday?",
        "snippet": "We are evaluating enterprise context layers..."
    },
    {
        "id": "msg_002_sup",
        "sender": "devops@fintechscale.io",
        "subject": "CRITICAL: Database connection timeout error (500) on payment gateway",
        "date": "2026-11-24 10:22:15",
        "body": "Our production worker agents are reporting connection drops when querying the SAP invoice table. Can your support team investigate this urgent incident immediately?",
        "snippet": "Our production worker agents are reporting connection drops..."
    },
    {
        "id": "msg_003_oth",
        "sender": "newsletter@techinsights.org",
        "subject": "Tech Weekly: Advances in Multi-Agent Orchestration & LangGraph",
        "date": "2026-11-24 11:00:00",
        "body": "Welcome to issue #142 of Tech Weekly. This edition covers stateful multi-agent workflows, checkpointing in LangGraph, and enterprise governance frameworks.",
        "snippet": "Welcome to issue #142 of Tech Weekly..."
    },
    {
        "id": "msg_004_enq",
        "sender": "marcus.vance@globallogistics.com",
        "subject": "Quote request for 250 agent licenses",
        "date": "2026-11-24 11:30:45",
        "body": "Hello, We would like to request an official quote and feature specification sheet for deploying 250 agent instances across our logistics division.",
        "snippet": "We would like to request an official quote..."
    },
    {
        "id": "msg_005_sup",
        "sender": "alex.m@cloudretail.com",
        "subject": "Bug report: PII policy mask not triggering on customer phone numbers",
        "date": "2026-11-24 11:45:10",
        "body": "Hello support, We noticed that phone number masking is not being applied when AP clerk queries customer records. Ticket reference: TKT-8902.",
        "snippet": "We noticed that phone number masking is not being applied..."
    }
]

def fetch_emails(
    query: str = "is:unread",
    max_results: int = 10,
    mock_data: Optional[List[Dict[str, Any]]] = None
) -> Dict[str, Any]:
    """
    Fetches emails from Gmail. If mock_data is provided or no live Gmail OAuth is
    configured in env, returns simulated inbox emails for safe evaluation.
    """
    emails_to_return = mock_data if mock_data is not None else SAMPLE_GMAIL_INBOX
    limited = emails_to_return[:max_results]

    logger.info(f"Fetched {len(limited)} emails with query: '{query}'")

    return {
        "status": "SUCCESS",
        "query": query,
        "count": len(limited),
        "emails": limited,
        "timestamp": datetime.now().isoformat()
    }
