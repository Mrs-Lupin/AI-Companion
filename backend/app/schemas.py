"""HTTP contracts. A settings patch never doubles as its public representation."""
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AuthRegister(Request):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=32,
                                               pattern=r"^[\w\u4e00-\u9fff.-]+$")]
    password: Annotated[str, StringConstraints(strip_whitespace=False, min_length=6, max_length=128)]
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)] | None = None


class AuthLogin(Request):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    password: Annotated[str, StringConstraints(strip_whitespace=False, min_length=1, max_length=128)]


class PublicUser(BaseModel):
    id: str
    username: str
    display_name: str
    role: Literal["admin", "user"]
    created_at: str


class AuthResponse(BaseModel):
    token: str
    user: PublicUser


class AuthState(BaseModel):
    authenticated: bool
    user: PublicUser | None
    has_any_users: bool


class BookmarksResponse(BaseModel):
    character_ids: list[str]


class SettingsPatch(Request):
    api_key: str | None = Field(None, max_length=2048)
    clear_api_key: bool = False
    base_url: Text | None = None
    rp_standard_model: Label | None = None
    rp_limitless_model: Label | None = None
    limitless_api_key: str | None = Field(None, max_length=2048)
    clear_limitless_api_key: bool = False
    limitless_base_url: str | None = Field(None, max_length=8000)
    embedding_model: Label | None = None
    utility_fast_model: Label | None = None
    image_api_key: str | None = Field(None, max_length=2048)
    image_base_url: Text | None = None
    image_model: Label | None = None

    @field_validator("base_url", "limitless_base_url", "image_base_url")
    @classmethod
    def provider_url(cls, value):
        if value:
            parts = urlsplit(value)
            if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.username
                    or parts.password or parts.query or parts.fragment):
                raise ValueError("Expected an HTTP(S) API base URL without credentials or query")
        return value


class SettingsTestRequest(SettingsPatch):
    """Temporary overrides only. Testing never updates saved settings."""
    target: Literal["primary", "limitless"] = "primary"


class SettingsTestResponse(BaseModel):
    ok: bool
    latency_ms: int
    model: str
    preview: str
    error: str | None = None


class PublicSettings(BaseModel):
    has_api_key: bool
    masked_api_key: str
    has_limitless_api_key: bool
    masked_limitless_api_key: str
    limitless_base_url: str
    embedding_model: str
    has_image_api_key: bool
    masked_image_api_key: str
    base_url: str
    rp_standard_model: str
    rp_limitless_model: str
    utility_fast_model: str
    image_base_url: str
    image_model: str


class Compile(Request):
    hook: Text = Field(max_length=600)
    name: Label | None = None
    category: Label | None = None


class PersonaCreate(Request):
    name: Label
    title: str = Field("自定义主角", max_length=120)
    gender: str = Field("未设定", max_length=50)
    appearance_tags: str = Field("", max_length=1000)
    background_story: str = Field("", max_length=4000)
    is_default: bool = False


class NewSession(Request):
    character_id: Label
    persona_id: Label | None = None


class SessionPatch(Request):
    limitless_mode: bool | None = None
    scene_play_mode: bool | None = None
    persona_id: Label | None = None
    pinned_memories: list[Annotated[Text, Field(max_length=500)]] | None = Field(None, max_length=20)


MemoryLine = Annotated[str, Field(max_length=8000)]


class MemorySheet(Request):
    user_profile: list[MemoryLine] = Field(default_factory=list, max_length=100)
    key_events: list[MemoryLine] = Field(default_factory=list, max_length=100)
    items_and_places: list[MemoryLine] = Field(default_factory=list, max_length=100)
    open_threads: list[MemoryLine] = Field(default_factory=list, max_length=100)


class MemorySheetPatch(Request):
    memory_sheet: MemorySheet


class ProactiveRequest(Request):
    simulate_minutes: int = Field(0, ge=0, le=525600)
    reason_hint: str | None = Field(None, max_length=500)


class Turn(Request):
    content: Text
    stream: bool = False


class Swipe(Request):
    active_index: int | None = Field(None, ge=0)
    edited_content: Text | None = None

    @model_validator(mode="after")
    def has_action(self):
        if self.active_index is None and self.edited_content is None:
            raise ValueError("Provide active_index or edited_content")
        return self


class TTSRequest(Request):
    text: Text
    character_id: Label


class TTSResponse(BaseModel):
    audio_url: str | None
    provider: Literal["browser", "doubao-seed-tts-2.0"]


class Photo(Request):
    custom_note: Text | None = Field(None, max_length=300)


class Branch(Request):
    premise: Text = Field(max_length=1000)
    upto_message_id: Label | None = None


class Clue(BaseModel):
    id: str
    title: str


class Variant(BaseModel):
    content: str
    model_used: str
    triggered_lores: list[Clue]
    choices: list[str]
    state_delta: dict | None
    created_at: str


class Message(BaseModel):
    id: str
    session_id: str
    seq: int
    role: Literal["user", "assistant", "system_event"]
    variants: list[Variant]
    active_index: int
    created_at: str


class ProactiveResponse(BaseModel):
    triggered: bool
    reason: str
    elapsed_label: str
    message: Message | None
    session: dict


class TurnResult(BaseModel):
    user_message: Message
    assistant_message: Message
    session: dict
    newly_triggered_lores: list[Clue]
    chapter_just_completed: bool
    new_diary: dict | None
    new_polaroid: dict | None


class SwipeResult(BaseModel):
    message: Message
    session: dict
