import uuid
import logging
from typing import Dict, Any, Optional
from datetime import datetime

logger = logging.getLogger("masteragent.tools.gmail_send_reply")

def send_reply(
    to: str,
    subject: str,
    body: str,
    in_reply_to: Optional[str] = None
) -> Dict[str, Any]:
    """
    Sends an email reply or notification. In demo/sandboxed environment,
    records the transmission with high-fidelity receipt metadata.
    """
    message_id = f"msg_sent_{uuid.uuid4().hex[:12]}"
    
    logger.info(f"Dispatched email to={to}, subject='{subject}', in_reply_to={in_reply_to}")

    return {
        "success": True,
        "status": "SENT",
        "message_id": message_id,
        "recipient": to,
        "subject": subject,
        "in_reply_to": in_reply_to,
        "dispatched_at": datetime.now().isoformat()
    }
