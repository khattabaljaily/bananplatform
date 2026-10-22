"""
DeepSeek AI service for Contract Generator.
All public functions return a dict: {'ok': bool, 'content': str, 'error': str|None}
"""

import logging
from apps.credits import llm
from . import document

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

    role_a, role_b = document.party_roles(contract.contract_type, lang)
    roles = (f"Party A is the {role_a} and Party B is the {role_b}. " if role_a else "")
    if lang == 'ar':
        heading_style = "المادة (1): <عنوان المادة>, المادة (2): <عنوان المادة>"
        sub_style = "(أ), (ب), (ج)"
    else:
        heading_style = "Article 1: <Heading>, Article 2: <Heading>"
        sub_style = "(a), (b), (c)"

    system = (
        f"You are a senior legal drafter. Write the body of a complete, formal, enforceable contract in {lang_name}. "
        f"The document layout already prints the contract title, reference, date, a parties table, a key-terms table "
        f"and the signature block, so do NOT write any of those: no title line, no party detail lists, "
        f"no signature, witness or date lines.\n\n"
        f"Structure:\n"
        f"1. One or two opening paragraphs (the preamble) naming the parties and their roles and stating the purpose.\n"
        f"2. Numbered articles. Put each article heading on its own line exactly like: {heading_style}.\n"
        f"3. Under each article, numbered clauses on separate lines (1.1, 1.2 ... in the article's number), "
        f"and sub-items on separate lines as {sub_style}.\n"
        f"4. Finish with a single closing sentence stating the parties have signed in agreement (e.g. 'IN WITNESS WHEREOF ...').\n\n"
        f"Cover every topic this contract type needs, such as: definitions where useful, subject matter, term, price and "
        f"payment, obligations of each party, delivery or handover, warranties, liability, confidentiality where relevant, "
        f"termination, force majeure, notices, governing law and dispute resolution, and general provisions "
        f"(entire agreement, amendments, severability, counterparts). Use every detail provided, exactly as given; "
        f"write amounts with their currency when one is given. Never invent names, ID numbers, or amounts not provided. "
        f"{roles}\n"
        f"Plain text only: no markdown, no asterisks, no hashtags, no bullet dashes, no notes or explanations "
        f"outside the contract body."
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
        f"Write the contract body in {lang_name}, following the required structure."
    )

    return _chat(system, user, temperature=0.2)
