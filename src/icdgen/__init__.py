"""icdgen - Interface Control Documents as code.

Define avionics/embedded message interfaces once in YAML, validate them,
and generate C, Python and Markdown artefacts from that single source.
"""

__version__ = "0.3.0"

from .errors import IcdError
from .model import Field, Icd, Message, load_icd, parse_icd
from .validate import Issue, validate

__all__ = [
    "__version__",
    "IcdError",
    "Field",
    "Icd",
    "Message",
    "load_icd",
    "parse_icd",
    "Issue",
    "validate",
]
