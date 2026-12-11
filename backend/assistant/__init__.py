"""Lumina Assistant: answers staff questions about customers from Lumina's own data, with a model on our servers.

tools.py   read-only functions the model may ask for, each run as the signed-in user (same masking and roles)
agent.py   the conversation loop: model, tools, answer
prompts.py what the model is told
"""
