import os
import json
import logging
from uuid import UUID

from groq import AsyncGroq
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, AliasChoices

from app.auth import require_roles
from app.database import SessionLocal
from app.models import User, Role, Order
from app.support_tools import get_order_facts
from app.delay import classify_delay
from app.rate_limit import enforce_rate_limit

router = APIRouter(
    prefix="/api/support",
    tags=["AI Support"]
)

logger = logging.getLogger(__name__)


# Validate the customer's question
class SupportRequest(BaseModel):

    order_id: UUID

    question: str = Field(
        min_length=1,
        max_length=500,
        validation_alias=AliasChoices(
            "question", "message"
        )
    )


# Describe the available tool to the AI
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_order_facts",
            "description": (
                "Retrieve the authenticated customer's "
                "verified order status, ETA and delay information."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question_type": {
                        "type": "string",
                        "enum": ["location", "delay", "both"]
                    }
                },
                "required": ["question_type"],
                "additionalProperties": False
            }
        }
    }
]


@router.post("/ask")
async def ask_support(
    request: SupportRequest,
    user: User = Depends(require_roles(Role.CUSTOMER))
):

    # Enforce rate limiting
    await enforce_rate_limit(
        scope="support",
        user_id=user.id,
        limit=5,
        window_seconds=60
    )

    # Verify order ownership before contacting the AI
    async with SessionLocal() as db:
        order = await db.get(Order, request.order_id)

        if order is None:
            raise HTTPException(404, "Order not found")

        if order.customer_id != user.id:
            raise HTTPException(403, "Access denied")

    # Safe defaults if the AI service is unavailable
    question_type = "both"
    mode = "fallback"

    api_key = os.getenv("GROQ_API_KEY")

    if api_key:
        try:
            async with AsyncGroq(
                api_key=api_key,
                timeout=8.0,
                max_retries=0
            ) as client:

                completion = await client.chat.completions.create(
                    model=os.getenv(
                        "GROQ_MODEL",
                        "openai/gpt-oss-20b"
                    ),
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "You are a food delivery support assistant. "
                                "Identify whether the customer asks about "
                                "location, delay, or both. "
                                "Always call get_order_facts."
                            )
                        },
                        {
                            "role": "user",
                            "content": request.question
                        }
                    ],
                    tools=TOOLS,
                    tool_choice="required"
                )

                message = completion.choices[0].message

                # Read the function call requested by the AI
                for call in message.tool_calls or []:

                    if call.function.name == "get_order_facts":

                        arguments = json.loads(
                            call.function.arguments
                        )

                        intent = arguments.get("question_type")

                        if intent in ("location", "delay", "both"):
                            question_type = intent
                            mode = "ai_tool_call"
                            break

        except Exception as error:

            # Continue serving verified information
            # even when Groq is unavailable
            logger.warning(
                "AI fallback activated: %s",
                type(error).__name__
            )

    # Execute the actual database retrieval tool
    facts = await get_order_facts(
        request.order_id,
        user.id
    )

    # Classify the operational reason
    delay = classify_delay(facts)

    # Construct the answer from verified data only
    answer = delay["reason"]

    if facts["status"] not in ("DELIVERED", "CANCELLED"):

        if facts["eta_seconds"] is not None:
            minutes = round(facts["eta_seconds"] / 60, 1)
            answer += f" Estimated arrival: {minutes} minutes."

        elif facts["rider_online"] is False:
            answer += " A reliable live ETA is unavailable."

    if question_type in ("delay", "both"):
        answer += (
            " No promised delivery deadline is available, "
            "so we cannot confirm whether the order is late."
        )

    return {
        "order_id": facts["order_id"],
        "answer": answer,
        "status": facts["status"],
        "eta_seconds": facts["eta_seconds"],
        "delay_reason": delay["code"],
        "question_type": question_type,
        "tool_used": "get_order_facts",
        "mode": mode
    }