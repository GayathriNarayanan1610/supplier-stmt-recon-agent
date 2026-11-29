"""Turn the model's raw answer into a Mapping. Shared by the agent and the live evaluation,
so the evaluation measures exactly what production does.

Plain code only: the model saw cleaned header names, so they are mapped back to the
file's real headers here, and a currency written only in the amount header is filled
in by code when the model left it empty.
"""

from recon.llm import MappingProposal
from recon.mapping import Mapping, fingerprint
from recon.normalise import currency_in_header
from recon.security import PreparedSample


def to_mapping(answer: MappingProposal, safe: PreparedSample, supplier: str,
               headers: list[str]) -> tuple[Mapping, str]:
    """Returns the proposed mapping and the note to show the reviewer."""

    def real(name):
        return safe.original_header.get(name, name) if name else name

    fields = answer.model_dump(exclude={"note"})
    for key in ("ref_column", "amount_column", "currency_column"):
        fields[key] = real(fields[key])
    fields["ignored_columns"] = [real(c) for c in fields["ignored_columns"]]
    note = answer.note

    if not fields["currency_column"] and not fields["currency_in_amount"] and not fields["fixed_currency"]:
        found = currency_in_header(fields["amount_column"] or "")
        if found:
            fields["fixed_currency"] = found
            note = f"{note} Currency {found} taken from the amount header.".strip()

    return Mapping(supplier=supplier, **fields, header_fingerprint=fingerprint(headers)), note
