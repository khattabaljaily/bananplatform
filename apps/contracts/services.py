"""
DeepSeek AI service for Contract Generator.
All public functions return a dict: {'ok': bool, 'content': str, 'error': str|None}
"""

import logging
from apps.credits import llm

logger = logging.getLogger(__name__)

_TIMEOUT = 60


def _chat(system_prompt: str, user_prompt: str, temperature: float = 0.3) -> dict:
    return llm.chat(system_prompt, user_prompt, temperature=temperature, max_tokens=6000, timeout=_TIMEOUT)


def generate_contract(contract) -> dict:
    """
    Generate full contract text for a Contract model instance.
    Returns {'ok': bool, 'content': str, 'error': str|None}
    """
    lang      = contract.language
    lang_name = 'Arabic' if lang == 'ar' else 'English'
    ctype     = contract.get_contract_type_display()
    details   = contract.details or {}

    system = (
        f"You are a professional legal document drafter. "
        f"Write complete, formal, legally-sound contract documents in {lang_name}. "
        f"Use proper legal language and paragraph structure. "
        f"Number all clauses clearly (Article 1, Article 2, etc.). "
        f"Include: preamble, all relevant clauses, signature section. "
        f"Do NOT use markdown formatting: no asterisks (**), no hashtags (#), no dashes for bullet points. "
        f"Do NOT add any explanations or notes outside the contract body. "
        f"Output ONLY the contract text as plain structured text, ready to print."
    )

    details_text = '\n'.join(f'- {k.replace("_", " ").title()}: {v}' for k, v in details.items() if v)

    user = (
        f"Draft a {ctype} with the following information:\n\n"
        f"Contract Title: {contract.title}\n"
        f"Contract Date: {contract.contract_date}\n\n"
        f"PARTY A (First Party):\n"
        f"  Name: {contract.party_a_name}\n"
        f"  ID/CR: {contract.party_a_id or 'N/A'}\n"
        f"  Address: {contract.party_a_address or 'N/A'}\n\n"
        f"PARTY B (Second Party):\n"
        f"  Name: {contract.party_b_name}\n"
        f"  ID/CR: {contract.party_b_id or 'N/A'}\n"
        f"  Address: {contract.party_b_address or 'N/A'}\n\n"
        f"CONTRACT DETAILS:\n{details_text}\n\n"
        f"Write the complete contract in {lang_name}."
    )

    return _chat(system, user, temperature=0.2)
