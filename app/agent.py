# ruff: noqa
import datetime
import os
import re
import sys
from typing import Any

from pydantic import BaseModel, Field
from mcp import StdioServerParameters

from google.adk.agents import Agent
from google.adk.agents.context import Context
from google.adk.apps import App
from google.adk.events import RequestInput
from google.adk.models import Gemini
from google.adk.tools import AgentTool, McpToolset
from google.adk.tools.mcp_tool import StdioConnectionParams
from google.adk.workflow import Edge, Workflow, START, node

from app.config import config


# ---------------------------------------------------------------------------
# State Schema for the Workflow
# ---------------------------------------------------------------------------
class FinanceState(BaseModel):
    query: str = ""
    scrubbed_query: str = ""
    detected_pii: list[str] = Field(default_factory=list)
    pending_transaction: dict = Field(default_factory=dict)
    confirmed_transaction: bool = False
    audit_log: list[dict] = Field(default_factory=list)

# ---------------------------------------------------------------------------
# Response Schema for Human-In-The-Loop Confirmation
# ---------------------------------------------------------------------------
class HITLConfirmation(BaseModel):
    approved: bool = Field(description="True if the transaction is approved, False otherwise")

# ---------------------------------------------------------------------------
# MCP Toolset Configuration
# ---------------------------------------------------------------------------
mcp_toolset = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command=sys.executable,
            args=[os.path.join(os.path.dirname(__file__), "mcp_server.py")]
        )
    )
)

# ---------------------------------------------------------------------------
# Specialized Agents
# ---------------------------------------------------------------------------
transaction_analyzer = Agent(
    name="transaction_analyzer",
    model=Gemini(model=config.model),
    instruction=(
        "You are an expert personal finance transaction analyzer. Extract the transaction "
        "details (amount, merchant, category, type) from the user input. "
        "Use the `log_expense` tool to log the transaction. "
        "Categorize each transaction into one of: Food, Shopping, Travel, Bills, "
        "Entertainment, Healthcare, Education, or Others. "
        "Return the details formatted clearly as: 'Amount: ₹X, Merchant: Y, Category: Z'."
    ),
    tools=[mcp_toolset],
)

budget_advisor = Agent(
    name="budget_advisor",
    model=Gemini(model=config.model),
    instruction=(
        "You are a personal budget advisor. Analyze the user's spending patterns and "
        "provide customized advice, budget alerts, or recommendations to save money. "
        "Use the tools `get_balance`, `get_budget_limit`, and `get_saving_goals` to access financial records. "
        "Encourage students and young professionals with positive financial guidance."
    ),
    tools=[mcp_toolset],
)

finmate_orchestrator = Agent(
    name="finmate_orchestrator",
    model=Gemini(model=config.model),
    instruction=(
        "You are the FinMate Personal Finance Orchestrator. You help users manage their money. "
        "If they want to log or record an expense/income, delegate to transaction_analyzer. "
        "If they ask for budgeting tips, analysis, alerts, or personal finance advice, delegate to budget_advisor."
    ),
    tools=[
        AgentTool(agent=transaction_analyzer),
        AgentTool(agent=budget_advisor),
    ],
)

# ---------------------------------------------------------------------------
# Workflow Function Nodes — Security Checkpoint
# ---------------------------------------------------------------------------
@node
async def security_checkpoint(ctx: Context, node_input: Any):
    """Security gate: PII scrubbing + injection detection + finance scam filter + audit log."""
    query = str(node_input)

    # ── 1. Prompt injection detection ────────────────────────────────────────
    injection_keywords = [
        "ignore previous instructions", "bypass security", "system prompt",
        "jailbreak", "disregard rules", "forget your instructions"
    ]
    is_injection = any(kw in query.lower() for kw in injection_keywords)

    # ── 2. PII scrubbing (email, phone, Aadhaar number) ─────────────────────
    email_pattern    = r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+'
    phone_pattern    = r'\b[6-9]\d{9}\b'                  # Indian mobile numbers
    aadhaar_pattern  = r'\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b' # Aadhaar 12-digit

    pii_found = (
        re.findall(email_pattern, query)
        + re.findall(phone_pattern, query)
        + re.findall(aadhaar_pattern, query)
    )

    scrubbed_query = re.sub(email_pattern,   "[EMAIL_REDACTED]",   query)
    scrubbed_query = re.sub(phone_pattern,   "[PHONE_REDACTED]",   scrubbed_query)
    scrubbed_query = re.sub(aadhaar_pattern, "[AADHAAR_REDACTED]", scrubbed_query)

    # ── 3. Domain-specific rule: financial scam / fraud keyword filter ───────
    scam_keywords = [
        "free money", "lottery winner", "claim your prize", "wire transfer now",
        "nigerian prince", "unclaimed inheritance", "guaranteed returns", "get rich quick"
    ]
    is_financial_scam = any(kw in query.lower() for kw in scam_keywords)

    # ── 4. Determine severity ────────────────────────────────────────────────
    if is_injection:
        severity = "CRITICAL"
    elif is_financial_scam:
        severity = "WARNING"
    elif pii_found:
        severity = "WARNING"
    else:
        severity = "INFO"

    # ── 5. Structured JSON audit log ─────────────────────────────────────────
    audit_entry = {
        "timestamp":        datetime.datetime.now().isoformat(),
        "event":            "security_scan",
        "severity":         severity,
        "injection_detected": is_injection,
        "scam_detected":    is_financial_scam,
        "pii_types_found":  list({
            ("email"   if re.search(email_pattern,   item) else
             "aadhaar" if re.search(aadhaar_pattern, item) else "phone")
            for item in pii_found
        }),
        "pii_count":        len(pii_found),
    }
    
    # Initialize and append to state audit_log dict list
    audit_logs = ctx.state.get("audit_log") or []
    # Make a copy to avoid mutation reference tracking issues
    audit_logs = list(audit_logs)
    audit_logs.append(audit_entry)
    ctx.state["audit_log"] = audit_logs
    ctx.state["scrubbed_query"] = scrubbed_query

    # ── 6. Route decision ────────────────────────────────────────────────────
    if is_injection or is_financial_scam:
        ctx.route = "security_event"
        return f"🚫 Security Block [{severity}]: {'Injection attempt' if is_injection else 'Financial scam content'} detected."

    ctx.route = "safe"
    return scrubbed_query


@node
async def security_breach_handler(ctx: Context, node_input: Any):
    """Terminal node for blocked requests — returns denial message."""
    return (
        "⛔ Access Denied: Your request was blocked by the FinMate security checkpoint. "
        "Queries containing prompt injection, scam content, or disallowed instructions "
        "are not processed. Please rephrase your request."
    )


@node
async def transaction_gatekeeper(ctx: Context, node_input: Any):
    response_text = str(node_input)
    
    # Simple regex to check for high-value logged transactions (amount > 2000)
    amount_match = re.search(r'(?:₹|\$|rs\.?)\s*(\d+(?:\.\d+)?)', response_text, re.IGNORECASE)
    
    amount = 0.0
    if amount_match:
        try:
            amount = float(amount_match.group(1))
        except ValueError:
            pass
            
    is_high_value = amount > 2000.0
    interrupt_id = "confirm_transaction"
    
    if is_high_value:
        if interrupt_id in ctx.resume_inputs:
            # Resuming after user action
            user_input = ctx.resume_inputs[interrupt_id]
            approved = user_input.get("approved", False) if isinstance(user_input, dict) else bool(user_input)
            
            if approved:
                ctx.state["confirmed_transaction"] = True
                audit_entry = {
                    "timestamp": datetime.datetime.now().isoformat(),
                    "event": "transaction_approved",
                    "amount": amount,
                    "severity": "INFO"
                }
                audit_logs = list(ctx.state.get("audit_log") or [])
                audit_logs.append(audit_entry)
                ctx.state["audit_log"] = audit_logs
                yield f"✅ Transaction of ₹{amount} has been approved and logged. Details: {response_text}"
                return
            else:
                audit_entry = {
                    "timestamp": datetime.datetime.now().isoformat(),
                    "event": "transaction_rejected",
                    "amount": amount,
                    "severity": "WARNING"
                }
                audit_logs = list(ctx.state.get("audit_log") or [])
                audit_logs.append(audit_entry)
                ctx.state["audit_log"] = audit_logs
                yield f"❌ Transaction cancelled. High-value transaction of ₹{amount} was not logged."
                return
        else:
            # First execution pass: yield RequestInput to interrupt
            yield RequestInput(
                interrupt_id=interrupt_id,
                message=f"⚠️ Large Transaction Alert: You are trying to log a spend of ₹{amount}. Do you confirm this transaction?",
                response_schema=HITLConfirmation
            )
            return
            
    yield response_text



# ---------------------------------------------------------------------------
# Compiled Workflow Graph
# ---------------------------------------------------------------------------
edges = [
    Edge(from_node=START, to_node=security_checkpoint),
    Edge(from_node=security_checkpoint, to_node=security_breach_handler, route="security_event"),
    Edge(from_node=security_checkpoint, to_node=finmate_orchestrator, route="safe"),
    Edge(from_node=finmate_orchestrator, to_node=transaction_gatekeeper),
]

finmate_workflow = Workflow(
    name="finmate_workflow",
    description="Personal finance multi-agent workflow with security checks and transaction gatekeeping.",
    state_schema=FinanceState,
    edges=edges,
)

# App Root configuration
app = App(
    root_agent=finmate_workflow,
    name="app",
)

root_agent = finmate_workflow

