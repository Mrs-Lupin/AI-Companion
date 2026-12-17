"""HTTP contracts. A settings patch never doubles as its public representation."""
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Email = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120,
                                        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]


class EmailCodeRequest(Request):
    email: Email


class EmailCodeSent(BaseModel):
    ok: bool = True
    delivery: Literal["smtp", "local_preview"]
    expires_in: int = 600
    dev_code: str | None = None


class EmailVerifyLogin(EmailCodeRequest):
    code: str = Field(pattern=r"^[0-9]{6}$")
    display_name: str | None = Field(None, min_length=1, max_length=60)


class AuthRegister(Request):
    email: Email | None = None
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=32,
                                               pattern=r"^[\w\u4e00-\u9fff.-]+$")]
    password: Annotated[str, StringConstraints(strip_whitespace=False, min_length=6, max_length=128)]
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)] | None = None


class AuthLogin(Request):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    password: Annotated[str, StringConstraints(strip_whitespace=False, min_length=1, max_length=128)]


class PublicUser(BaseModel):
    credits: int
    vip_expires_at: str | None
    is_vip: bool
    checked_in_today: bool
    email: str | None
    email_verified: bool
    is_disabled: bool
    is_guest: bool = False
    last_active_at: str | None
    id: str
    username: str
    display_name: str
    role: Literal["admin", "user"]
    created_at: str


class ProfilePatch(Request):
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)] | None = None
    current_password: Annotated[str, StringConstraints(strip_whitespace=False, min_length=1, max_length=128)] | None = None
    new_password: Annotated[str, StringConstraints(strip_whitespace=False, min_length=6, max_length=128)] | None = None


class CharacterPatch(Request):
    name: Label | None = None
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    category: Label | None = None
    tags: list[Annotated[Label, Field(max_length=40)]] | None = Field(None, max_length=10)
    tagline: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None = None
    synopsis: Text | None = None
    first_message: Text | None = None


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
    network_mode: Literal["auto", "intranet", "public"] | None = None
    public_api_key: str | None = Field(None, max_length=2048)
    clear_public_api_key: bool = False
    public_base_url: Text | None = None
    public_rp_model: Label | None = None
    public_limitless_model: Label | None = None
    public_utility_model: Label | None = None
    public_image_model: Label | None = None
    public_video_model: Label | None = None
    smtp_host: str | None = Field(None, max_length=255)
    smtp_port: int | None = Field(None, ge=1, le=65535)
    smtp_user: str | None = Field(None, max_length=255)
    smtp_password: str | None = Field(None, max_length=2048)
    smtp_from: str | None = Field(None, max_length=255)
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
    video_model: Label | None = None
    video_audio: bool | None = None

    @field_validator("base_url", "public_base_url", "limitless_base_url", "image_base_url")
    @classmethod
    def provider_url(cls, value):
        if value:
            parts = urlsplit(value)
            if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.username
                    or parts.password or parts.query or parts.fragment or parts.port == 0):
                raise ValueError("Expected an HTTP(S) API base URL without credentials or query")
        return value


class SettingsTestRequest(SettingsPatch):
    """Temporary overrides only. Testing never updates saved settings."""
    target: Literal["primary", "public", "limitless"] = "primary"


class SettingsTestResponse(BaseModel):
    ok: bool
    latency_ms: int
    model: str
    preview: str
    error: str | None = None


class PublicSettings(BaseModel):
    network_mode: Literal["auto", "intranet", "public"]
    active_network_profile: Literal["intranet", "public"]
    has_public_api_key: bool
    masked_public_api_key: str
    public_base_url: str
    public_rp_model: str
    public_limitless_model: str
    public_utility_model: str
    public_image_model: str
    public_video_model: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_from: str
    has_smtp_password: bool
    masked_smtp_password: str
    smtp_configured: bool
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
    video_model: str
    video_audio: bool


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
    active_video_url: str | None = None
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


class SceneChapter(BaseModel):
    index: int
    title: str
    location: str
    goal: str
    transition_options: list[str] = Field(default_factory=list)


class AdvanceSceneRequest(Request):
    choice: str | None = Field(None, max_length=600)
    stream: bool = False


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


class AdminClearAlertsResponse(BaseModel):
    ok: bool
    deleted: int


class AdminUserPatch(Request):
    role: Literal["admin", "user"] | None = None
    is_disabled: bool | None = None
    email_verified: bool | None = None


class AdminCharacterPatch(Request):
    is_public: bool


class TTSRequest(Request):
    session_id: Label | None = None
    text: Text
    character_id: Label
    action_context: str | None = Field(None, max_length=500)
    mood: str | None = Field(None, max_length=120)


class TTSResponse(BaseModel):
    audio_url: str | None
    provider: Literal["browser", "doubao-seed-tts-2.0", "tavern-speech-2.8-turbo"]
    voice_direction: str | None = None


class Photo(Request):
    custom_note: Text | None = Field(None, max_length=300)


class VideoTriggerRequest(Photo):
    pass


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


class LedgerEntry(BaseModel):
    id: str
    user_id: str
    delta: int
    balance_after: int
    kind: str
    note: str
    created_at: str


class WalletStatus(BaseModel):
    credits: int
    is_vip: bool
    vip_expires_at: str | None
    checked_in_today: bool
    daily_reward: int
    pricing: dict[str, int]
    ledger: list[LedgerEntry]


class CheckinResponse(BaseModel):
    reward: int
    wallet: WalletStatus


class RedeemRequest(Request):
    code: Label


class RedeemResponse(BaseModel):
    code: str
    credits_added: int
    vip_days_added: int
    wallet: WalletStatus


class RedeemCodeRow(BaseModel):
    code: str
    batch_name: str
    credits: int
    vip_days: int
    max_uses: int
    used_count: int
    expires_at: str | None
    is_active: bool
    created_by: str | None
    created_at: str


class AdminRedeemCreate(Request):
    count: int = Field(1, ge=1, le=200)
    prefix: str = Field("VELVET", pattern=r"^[a-zA-Z0-9]{1,24}$")
    batch_name: str = Field("", max_length=120)
    custom_code: str | None = Field(None, pattern=r"^[a-zA-Z0-9一-鿿][a-zA-Z0-9一-鿿_-]{0,63}$")
    credits: int = Field(0, ge=0, le=10000000)
    vip_days: int = Field(0, ge=0, le=36500)
    max_uses: int = Field(1, ge=1, le=1000000)
    expires_in_days: int | None = Field(None, ge=1, le=36500)


class AdminRedeemPatch(Request):
    is_active: bool


class AdminRedeemListResponse(BaseModel):
    summary: dict[str, int]
    items: list[RedeemCodeRow]


class AdminCreditAdjust(Request):
    credits_delta: int = Field(0, ge=-10000000, le=10000000)
    vip_days_delta: int = Field(0, ge=-36500, le=36500)
    note: str = Field("", max_length=160)
