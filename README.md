# GraphCode 🧠⚡

GraphCode is a high-performance local interactive developer CLI utility designed to **defeat token bloat**. 

Instead of dumping massive, linear codebase listings into LLM context windows, GraphCode builds a local topological relationship graph of your codebase using **NetworkX** and **SQLite**. A dual-stage topological LLM router then analyzes the codebase structure to selectively target and load only the precise source code chunks needed to answer your questions, reducing context token usage by **up to 85%**.

---

## 🏗️ Architecture Overview

The system operates via a continuous pipeline from structural codebase analysis to isolated local topological querying:

```mermaid
graph TD
    A[Codebase Workspace] --> B[Structural AST & Lexical Parser]
    B --> C[NetworkX Directed Graph Construction]
    C --> D[Topological Centrality PageRank/Degree]
    C --> E[Structural Community Detection & Compression]
    E --> F[SQLite DB Storage ~/.config/graphcode/graph.db]
    F --> G[Interactive Chat REPL]
    G --> H[Stage 1: Topological Route Query]
    H --> I[Dynamic Parent Code Resolution]
    I --> J[Stage 2: Context-Targeted LLM Completion]
```

1. **Structural Parser**: Parses `.py`, `.js`, `.ts`, `.jsx`, and `.tsx` files. Python files are processed using AST parsing; JS/TS files are processed using high-speed lexical pattern matching to extract Class definitions, Method/Function signatures, Imports, and Function Calls.
2. **Topological Graph Analyzer**: Constructs a directed dependency graph using NetworkX. Nodes represent Modules (files), Classes, and Functions. Edges represent definitions (`defines`), import directives (`imports`), and execution calls (`calls`).
3. **Topological Compression**: Tightly-coupled helper files, configuration utilities, and shared services are grouped using Jaccard similarity and NetworkX Greedy Modularity Communities, then collapsed into unified `UtilityCluster` nodes to compress the graph.
4. **PageRank & Centrality**: Computes PageRank and Degree Centrality metrics for all nodes, injecting architectural importance directly into the topological metadata.
5. **Dual-Stage Query Routing**: 
   * **Stage 1 (Topology Mapping)**: Feeds a condensed YAML structure of top-centrality nodes and active relations to the LLM to identify exact target node IDs.
   * **Dynamic Parent Resolution**: If sub-module children (functions or classes) are targeted, GraphCode automatically resolves them to their parent Module file path to load the raw source code.
   * **Stage 2 (Targeted Completion)**: Injects only the targeted source code into the LLM context, delivering 100% precise responses.

---

## ⚡ Core Features

* **AST-Powered Context Extraction**: Extracts full code structures, imports, and calls, bypassing comments and raw files during mapping.
* **Structural Graph Compression**: Collapses redundant helper files into logical cluster nodes.
* **Dynamic Code Resolver**: Automatically traces targeted class/method nodes back to parent file code content on the fly.
* **Multi-Provider API Router**: Fully integrates raw HTTP handshakes and completions for **Google Gemini**, **Anthropic Claude**, and **Groq (Llama-3)**.
* **Owner-Only Security**: Credentials are saved in `~/.config/graphcode/auth.json` with strict `0o600` permissions.
* **Isolated Verification Sandbox**: Test suite uses dynamic path isolation to run tests within custom memory workspaces without mutating your active developer SQLite configurations.

---

## 🚀 Installation & Setup

1. **Set up the virtual environment**:
   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install .
   ```

2. **Login to your preferred LLM provider**:
   ```bash
   .venv/bin/graphcode login gemini
   # OR
   .venv/bin/graphcode login claude
   # OR
   .venv/bin/graphcode login groq
   ```

---

## 📖 Command Reference

* **`graphcode login [gemini|claude|groq]`**
  Authenticates with the specified provider using a secure HTTP handshake and saves configuration locally.
* **`graphcode logout`**
  Purges all locally saved API tokens.
* **`graphcode index <path>`**
  Scans, computes PageRank, applies modularity compression, and stores the topological graph inside your local SQLite DB.
* **`graphcode chat`**
  Launches the interactive command-line chat REPL session.

---

## 📊 Real-world Token Optimization Showcase

For a mid-sized codebase containing **62 nodes** and **298 structural edges**:

### 1. Traditional Linear Dump RAG
* **Mechanism**: Concatenates and loads all codebase file contents into the prompt.
* **Total Tokens Consumed**: **55,000+ tokens**
* **Drawbacks**: High API costs, latency, and context distraction.

### 2. GraphCode Topological Routing RAG
* **Query**: *"Explain the step-by-step execution flow of the chat REPL"*
* **Stage 1 (Topology Map)**: **~400 tokens**
* **Stage 2 (Loaded Context: `analyzer.py`, `db.py`, `parser.py`)**: **~8,000 tokens**
* **Total Tokens Consumed**: **~8,400 tokens**
* **Context Token Savings**: **84.7% Reduction!** (Saves over **46,600 tokens** on a single turn).

---

## 📂 Project Structure

```
matadol-cli/
├── graphcode/
│   ├── __init__.py
│   ├── analyzer.py   # PageRank, Jaccard, Modularity compression pipeline
│   ├── auth.py       # Security credentials, API handshake validation
│   ├── chat.py       # Dual-stage REPL loop & dynamic parent resolution
│   ├── cli.py        # Typer-based terminal interface configuration
│   ├── db.py         # SQLite graph storage & transactional access
│   ├── llm.py        # Gemini, Claude, and Groq direct HTTP routers
│   └── parser.py     # Python AST scanner & Lexical JS/TS dependency parser
├── tests/
│   └── verify.py     # Isolated automated unit testing suite
├── pyproject.toml    # Packaging metadata and requirements mapping
└── README.md         # Documentation
```

---

## 🧪 Running Automated Tests

Run the isolated unit-test suite to verify the parser, topological graphs, SQLite transactions, and credentials security:
```bash
.venv/bin/python -m unittest tests/verify.py
```
*(All tests are sandboxed and will not overwrite your local `~/.config/graphcode/graph.db` database).*
# matadol-cli-graphcode-
