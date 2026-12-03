# Project Doc Helper

Helps developers create and maintain **Architecture Docs**, **Technical Docs**, and **Weekly Progress Reports** alongside AI tools like Antigravity, Claude, or ChatGPT.

## Workflow
1. **Create / Select a Project** with its start date, target end date, and current phase (`kickoff`, `build`, `pre_release`, `launch`).
2. **Timeline Doc Advisor (`timeline_advisor.py`)**: Automatically inspects project timeline and existing docs to recommend which document should be created right now.
3. **Copy Suggested Prompt (`prompt_library.py`)**: Copies a context-aware prompt to paste into Antigravity, Claude, or any AI tool.
4. **Paste AI Output & Generate (`doc_generator.py`)**: Pastes the AI response back into the portal to persist **Project Context** and generate downloadable `.md` / `.html` Architecture, Technical, or Weekly Report documents under `project-doc-helper/data/docs/`.
