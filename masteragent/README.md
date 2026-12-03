# Chassis Internal Master Agent 🤖

An autonomous meta-agent built using **LangGraph** that takes natural language requirements, analyzes tools in the `tools/` registry, designs an autonomous agent architecture, generates production-ready LangGraph Python code, and validates it with live test executions.

---

## 📁 Directory Structure

```
chassis-internal/
├── backend/
├── frontend/
└── masteragent/
    ├── __init__.py
    ├── config.py                  # Environment & settings loader
    ├── run.py                     # CLI entrypoint to prompt the Master Agent
    ├── master_graph.py            # The LangGraph implementation of the Master Agent
    ├── tools/
    │   ├── __init__.py            # Tool dispatcher & registry loader
    │   ├── tools.json             # Registry of all available tools
    │   ├── call_llm.py            # LLM tool (Azure OpenAI GPT-4o with deterministic fallback)
    │   ├── email_classifier.py    # Specialized email classifier tool (enquiry, support, other)
    │   ├── gmail_fetch_emails.py  # Gmail inbox reader tool
    │   ├── gmail_send_reply.py    # Gmail sender/reply tool
    │   └── text_summarizer.py     # Text summarizer tool
    ├── templates/
    │   ├── __init__.py
    │   └── agent_builder.py       # LangGraph code synthesizer for generated agents
    ├── generated_agents/          # Destination for agents created by Master Agent
    │   └── gmail_email_classifier_agent/
    │       ├── __init__.py
    │       ├── agent.py           # Self-contained runnable LangGraph agent
    │       └── agent_config.json  # Metadata & tool bindings
    └── tests/
        └── test_masteragent.py    # Automated test suite
```

---

## 🛠️ Tools Available (`masteragent/tools/tools.json`)

1. **`call_llm`**: Invokes Large Language Models (Azure OpenAI GPT-4o) with custom system prompts, temperature, and JSON mode.
2. **`email_classifier`**: Analyzes email subject & body to classify into target categories (`enquiry`, `support`, `other`).
3. **`gmail_fetch_emails`**: Connects to Gmail inbox to fetch unread or queried emails.
4. **`gmail_send_reply`**: Sends replies or dispatches email notifications.
5. **`text_summarizer`**: Summarizes long threads and generates action item bullet points.

---

## 🚀 How to Prompt the Master Agent

You can invoke the Master Agent from the command line:

```bash
./backend/.venv/bin/python masteragent/run.py "I want to make an agent that will be connected through my gmail and it will classify my mails into 3 parts enquiry, support, other"
```

Or run interactively:

```bash
./backend/.venv/bin/python masteragent/run.py
```

### What Happens When You Prompt It:
1. **Requirements Analysis**: Extracts domain, integration source (`gmail`), and target categories (`enquiry`, `support`, `other`).
2. **Tool Selection**: Scans `tools/tools.json` and selects `gmail_fetch_emails`, `email_classifier`, `call_llm`, and `gmail_send_reply`.
3. **LangGraph Architecture Design**: Designs a `StateGraph` with nodes: `fetch_emails` -> `classify_email` -> conditional routing (`handle_enquiry`, `handle_support`, `handle_other`) -> `advance_and_record` -> conditional loop -> `generate_summary` -> `END`.
4. **Code Generation**: Emits a clean, runnable Python agent file at `masteragent/generated_agents/gmail_email_classifier_agent/agent.py`.
5. **Automated Testing**: Compiles the graph and executes test emails to verify accurate classification and routing.

---

## 🏃 Running the Generated Agent Directly

Once created, the generated agent can be run standalone:

```bash
./backend/.venv/bin/python masteragent/generated_agents/gmail_email_classifier_agent/agent.py
```

---

## 🧪 Running the Test Suite

```bash
./backend/.venv/bin/python masteragent/tests/test_masteragent.py
```
