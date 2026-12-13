"""Word scales of the four numeric personality parameters (decision A48). Pure: no I/O.

Each parameter has five words. Each word covers a fixed range of the stored number 0-10,
and the five ranges cover 0-10 with no gap and no overlap. Choosing a word sets the fixed
value of its range, unless the current value is already inside that range.
The stored values and their meaning do not change.
"""

from __future__ import annotations

from dataclasses import dataclass

RANGES: tuple[tuple[int, int], ...] = ((0, 1), (2, 3), (4, 6), (7, 8), (9, 10))
SET_VALUES: tuple[int, ...] = (0, 3, 5, 7, 10)


@dataclass(frozen=True)
class ParamScale:
    """The five words of one parameter, their ranges and the plain text around them."""

    param: str
    label_es: str
    words: tuple[str, str, str, str, str]
    low_end_es: str
    high_end_es: str
    raise_hint_es: str
    ranges: tuple[tuple[int, int], ...] = RANGES
    set_values: tuple[int, ...] = SET_VALUES


SCALES: dict[str, ParamScale] = {
    "persuasibility": ParamScale(
        param="persuasibility",
        label_es="Se deja convencer",
        words=("nada", "poco", "normal", "bastante", "mucho"),
        low_end_es="0 = no se deja convencer nunca",
        high_end_es="10 = cambia de opinión enseguida",
        raise_hint_es="Si lo subes, cambia de idea con más facilidad.",
    ),
    "assertiveness": ParamScale(
        param="assertiveness",
        label_es="Cómo defiende su idea",
        words=("con mucha calma", "con calma", "normal", "con firmeza", "con mucha firmeza"),
        low_end_es="0 = habla con mucha calma y busca el acuerdo",
        high_end_es="10 = defiende su idea con mucha firmeza",
        raise_hint_es="Si lo subes, habla con más firmeza.",
    ),
    "verbosity": ParamScale(
        param="verbosity",
        label_es="Cuánto habla",
        words=("muy poco", "poco", "normal", "bastante", "mucho"),
        low_end_es="0 = respuestas muy cortas",
        high_end_es="10 = respuestas muy largas",
        raise_hint_es="Si lo subes, da respuestas más largas.",
    ),
    "emotionality": ParamScale(
        param="emotionality",
        label_es="Cómo razona",
        words=(
            "solo con la cabeza", "más con la cabeza", "mitad y mitad", "más con el corazón", "solo con el corazón",
        ),
        low_end_es="0 = solo datos y razones",
        high_end_es="10 = sobre todo sentimientos",
        raise_hint_es="Si lo subes, usa más los sentimientos que los datos.",
    ),
}

STYLE_LABEL_ES = "Cómo convence"
# (stored token, plain phrase): the order of the numbered pick.
STYLE_CHOICES: tuple[tuple[str, str], ...] = (
    ("logical", "con lógica"),
    ("anecdotal", "con ejemplos de su vida"),
    ("authority", "citando a quien sabe"),
    ("ethical", "con valores y ética"),
)


def word_index(param: str, value: int) -> int:
    """Index (0-4) of the word whose range holds ``value``. ``ValueError`` outside 0-10."""
    for index, (low, high) in enumerate(SCALES[param].ranges):
        if low <= value <= high:
            return index
    raise ValueError(f"{value} is outside 0-10")


def word_for(param: str, value: int) -> str:
    """The word of ``value``, for example ``"poco"`` for 3."""
    return SCALES[param].words[word_index(param, value)]


def value_for_word(param: str, index: int, current: int | None = None) -> int:
    """The number a chosen word sets. The current value stays when it is already in the word's range."""
    scale = SCALES[param]
    low, high = scale.ranges[index]
    if current is not None and low <= current <= high:
        return current
    return scale.set_values[index]


def describe(param: str, value: int) -> str:
    """The word with the number in brackets, for example ``"poco (3)"``."""
    return f"{word_for(param, value)} ({value})"


def style_phrase(token: str) -> str | None:
    """The plain phrase of a stored style token, or ``None`` when it is not one of the four."""
    return dict(STYLE_CHOICES).get(token)
