"""Pseudonymisation of user and device identifiers.

Callers depend only on the ``Pseudonymiser`` protocol. That protocol is the
extension point.

############################################################################
#  PLACEHOLDER: shows the concept only. NOT suitable for production.     #
############################################################################
``SaltedSha256Pseudonymiser`` hashes ``salt + value`` with SHA-256. It is
easy to read and fully deterministic, which is all this exercise needs. A
proper solution is needed before any real data passes through it:

  - IDs such as ``U-10492`` have low entropy. Anyone who learns the static
    salt can brute-force every key in seconds.
  - Production should use a keyed HMAC, or a tokenisation or vault
    service, with the key held in a secret manager. Each record should carry
    a key id so keys can be rotated and old records re-keyed or linked.
  - Pseudonymised health data is still personal data under UK and EU GDPR.
    This reduces risk; it does not make the data anonymous.

Every record carries the ``scheme`` string, so data hashed under this
placeholder can be found and re-processed once the real scheme lands.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Protocol


class Pseudonymiser(Protocol):
    @property
    def scheme(self) -> str: ...

    def pseudonymise(self, value: str) -> str: ...


@dataclass(frozen=True)
class SaltedSha256Pseudonymiser:
    """PLACEHOLDER: see the module docstring before using this anywhere real."""

    salt: str = field(repr=False)
    scheme: str = "salted-sha256-placeholder-v0"

    def pseudonymise(self, value: str) -> str:
        return hashlib.sha256(f"{self.salt}{value}".encode()).hexdigest()
