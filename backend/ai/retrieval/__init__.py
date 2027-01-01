"""Finding passages and grounding answers in them. Nothing here imports Django.

`passages` cuts documents, `keywords` prepares BM25, `encoder` and `server` run the embedding and
reranking models, `client` and `qdrant` talk to the services, `graph` finds references and names,
`planner` reads the question, and `prompts` and `citations` build and check the answer.
"""
