"""Turns a file into structured text: headings, paragraphs, lists, tables and images, each with its page.

Nothing here imports Django. The web server uses only `formats` (type checks) and `classify`. Everything
that opens a document runs in a separate process through `runner`, because uploaded files are untrusted.
"""
