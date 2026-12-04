"""Tool-calling interface for RentBasket Payments.

Ku decides what to say inside a sales graph. This agent does not.
A policy may only return a tool name. The runtime executes the tool and is
the only code allowed to phrase an amount or send a template.
"""

from payment_agent.agent.runtime import run_turn

__all__ = ["run_turn"]
