"""Local password generation and strength estimation without storing inputs."""

import secrets
import string

from zxcvbn import zxcvbn

CHARACTER_SETS = {
    "lowercase": string.ascii_lowercase,
    "uppercase": string.ascii_uppercase,
    "digits": string.digits,
    "symbols": string.punctuation,
}

STRENGTH_LABELS = ("Very weak", "Weak", "Fair", "Strong", "Very strong")


def generate_password(length: int, groups: list[str]) -> str:
    alphabet = "".join(groups)
    # Rejection sampling keeps valid outputs equally likely and includes every enabled group.
    while True:
        candidate = "".join(secrets.choice(alphabet) for _ in range(length))
        if all(any(char in group for char in candidate) for group in groups):
            return candidate


def estimate_strength(password: str) -> int:
    # The full result contains the input and matched fragments. Return only the score.
    return zxcvbn(password)["score"]
