"""Public NIM service recipe versions. Raw documents never appear in a model."""

from datetime import datetime
from typing import List, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from tokenflash.api.exceptions import ClientFacingValidationError

MODE = "TOKENFLASH_NIM_MODE"
RECIPE_ID = "TOKENFLASH_NIM_RECIPE_ID"
DIGEST = "TOKENFLASH_NIM_RECIPE_SHA256"
RECIPE_DIR = "/opt/tokenflash/recipes"
MODEL_PATH = "{{model_path}}"
CONTAINER_FILE = RECIPE_DIR + "/recipe.yaml"
MAX_BYTES = 1024 * 1024


class NimRecipeMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    name: str = Field(min_length=1, max_length=128, pattern=r"^[\w][\w.-]*$")
    version: str = Field(min_length=1, max_length=64, pattern=r"^[\w][\w.+-]*$")
    engine: Literal["vllm", "sglang"]
    description: str = Field(default="", max_length=512)
    temporary: bool = False


class NimRecipeInput(NimRecipeMetadata):
    content: str = Field(min_length=1, max_length=MAX_BYTES, repr=False)

    @model_validator(mode="wrap")
    @classmethod
    def _no_document_echo(cls, value, handler):
        try:
            return handler(value)
        except ValidationError as exc:
            field = ".".join(map(str, exc.errors(include_input=False)[0]["loc"]))
            raise ClientFacingValidationError(
                f"Invalid NIM recipe field: {field}"
            ) from None


class NimRecipeSummary(NimRecipeMetadata):
    id: str = Field(pattern="^[a-f0-9]{32}$")
    digest: str = Field(pattern="^[a-f0-9]{64}$")
    owner_principal_id: int
    created_at: datetime
    disabled: bool = False


class NimRecipePublic(NimRecipeSummary):
    content: str = Field(repr=False, min_length=1, max_length=MAX_BYTES)


class NimRecipeState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    disabled: bool = Field(strict=True)


class NimRecipesPublic(BaseModel):
    owner_principal_id: int
    items: List[NimRecipeSummary]
