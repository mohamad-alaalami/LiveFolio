"""Validated plans and the single source of supported neural voices."""
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

VOICES = {"en-US": "Joanna", "fr-FR": "Lea", "es-ES": "Lucia", "de-DE": "Vicki",
          "it-IT": "Bianca", "pt-BR": "Camila", "tr-TR": "Burcu", "ar-AE": "Hala"}
LANGUAGES = {"en-US": "English", "fr-FR": "Français", "es-ES": "Español", "de-DE": "Deutsch",
             "it-IT": "Italiano", "pt-BR": "Português", "tr-TR": "Türkçe", "ar-AE": "العربية"}
CARD_LINES = {
    "en-US": ("A quick demo.", "Explore the live demo."),
    "fr-FR": ("Une démonstration.", "Découvrez la démo en ligne."),
    "es-ES": ("Una demostración.", "Explora la demo en línea."),
    "de-DE": ("Eine kurze Demo.", "Entdecke die Live-Demo."),
    "it-IT": ("Una breve demo.", "Esplora la demo online."),
    "pt-BR": ("Uma demonstração.", "Explore a demonstração ao vivo."),
    "tr-TR": ("Kısa bir demo.", "Canlı demoyu keşfedin."),
    "ar-AE": ("عرض سريع.", "استكشف العرض التفاعلي."),
}


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["button", "link", "textbox", "checkbox", "radio", "combobox", "tab"]
    name: str = Field(min_length=1, max_length=180)


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["click", "type", "login", "scroll", "goto"]
    narration: str = Field(min_length=1, max_length=500)
    target: Target | None = None
    value: str | None = Field(default=None, max_length=200)
    path: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def valid_action(self):
        if self.action in {"click", "type"} and self.target is None:
            raise ValueError("Choose a visible control.")
        if self.action == "type" and self.value is None:
            raise ValueError("Enter a sample value.")
        if self.action == "goto":
            path = self.path or ""
            url = urlsplit(path)
            if not path.startswith("/") or path.startswith("//") or "\\" in path or url.netloc or url.scheme:
                raise ValueError("Use a path within the demo.")
        return self


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: str
    steps: list[Step] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def valid_language(self):
        if self.language not in VOICES:
            raise ValueError("Choose a supported language.")
        if estimated_seconds(self.model_dump()) > 60:
            raise ValueError("Shorten the narration to fit one minute.")
        return self


def estimated_seconds(plan):
    return 5 + sum(len(step["narration"].split()) / 2.5 + 0.5 for step in plan["steps"])


def reject_credentials(value, login):
    """Never persist credentials in a plan, caption, card or model input."""
    import json
    text = json.dumps(value, ensure_ascii=False).casefold()
    if any(secret and secret.casefold() in text for secret in (login or {}).values()):
        raise ValueError("Remove the demo login from the video text.")
