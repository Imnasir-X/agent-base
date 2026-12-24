"""Guards of the agent loop: document text is framed as data, and no new addresses get into a file."""
import re

_ADDRESS = re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)+|(?:[a-z][a-z0-9+.-]*://|www\.|mailto:)[^\s\"'<>()]+", re.I)


def addresses(value) -> set[str]:
    """Email addresses and URLs anywhere inside a string, list or dict."""
    if isinstance(value, dict):
        return addresses(list(value.keys())) | addresses(list(value.values()))
    if isinstance(value, (list, tuple)):
        return set().union(*(addresses(v) for v in value)) if value else set()
    if not isinstance(value, str):
        return set()
    return {found.rstrip(".,;:!?/").lower() for found in _ADDRESS.findall(value)}


def foreign_addresses(args: dict, instruction: str) -> list[str]:
    """Addresses in a tool call that the user's instruction does not contain."""
    return sorted(addresses(args) - addresses(instruction))


def as_data(text: str) -> str:
    """Every line marked, so file text cannot pose as anything outside the data block."""
    return "\n".join("| " + line for line in str(text).splitlines() or [""])
