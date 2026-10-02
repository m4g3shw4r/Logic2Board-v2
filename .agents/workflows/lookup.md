---
name: lookup
description: Searches the hardware engineering textbook knowledge base and returns cited answers
arguments:
  - name: question
    description: Hardware engineering, PCB layout, or signal integrity question
    required: true
  - name: limit
    description: Maximum number of citations to retrieve (default: 5)
    required: false
---

# Workflow: `/lookup`

## Purpose
Query the Logic2Board vector knowledge base containing textbook literature on PCB design, signal integrity, power distribution networks, and EMC/EMI control. Retrieves boundary-aware text chunks and provides grounded answers with formal academic/engineering citations.

## Arguments
- `question`: Engineering question or design topic (e.g. "What is the optimal return path via placement for a differential pair?").
- `limit`: Number of citations to return (default: 5).

## Step-by-Step Instructions

1. **Formulate Query**:
   - Extract core technical keywords from the user question (e.g. `'differential pair return path via ground'`).

2. **Query Vector Knowledge Base**:
   - Call the search tool:
     `search_knowledge_base(query="<extracted_keywords>", limit=<limit>, min_score=0.35)`

3. **Synthesize Cited Answer**:
   - Synthesize a comprehensive engineering explanation directly answering the user's question based strictly on the retrieved chunks.
   - For every major technical statement or design rule, provide an explicit bibliographic citation:
     > *Citation: "[Book Title]", Chapter X, Section Y, Page Z (Similarity Score: 0.XX)*
   - Include direct quotes from the text when discussing critical numerical guidelines (e.g. 3W rule, loop inductance formulas, capacitor ESR thresholds).

4. **Suggest Actionable PCB Design Rules**:
   - Translate textbook principles into practical KiCad layout rules (e.g. clearance settings, ground stitching via pitch, trace width calculations).

## Tool Calls
- `search_knowledge_base`
- `list_books`

## Success Criteria
- Direct, clear engineering answer answering the user prompt.
- Every technical recommendation supported by at least one cited textbook chunk with page number.
- No fabricated formulas or rules.

## Failure Handling
- **No Hits Above Threshold**: Lower `min_score` to $0.2$, broaden search terms, or query `list_books` to verify available ingested literature.
- **Ambiguous Question**: Ask user for clarification on operating frequency, voltage domain, or board stackup layer count.
