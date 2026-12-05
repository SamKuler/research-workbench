from datetime import date as calendar_date, timezone
from json import dumps
from typing import Annotated, ClassVar, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, FiniteFloat, JsonValue
from pydantic import HttpUrl, StrictBool, StringConstraints, field_validator, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Text = Annotated[str, Field(max_length=100000)]
Count = Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]
Money = Annotated[FiniteFloat, Field(ge=0)]
ExchangeRate = Annotated[FiniteFloat, Field(gt=0)]
Probability = Annotated[FiniteFloat, Field(ge=0, le=1)]
Bit = StrictBool | Annotated[int, Field(strict=True, ge=0, le=1)]
TaskStatus = Literal["todo", "queued", "running", "done", "failed"]
Priority = Literal["p0", "p1", "p2"]
RunStatus = Literal["running", "completed", "failed", "cancelled"]
Kind = Literal["doc", "deck"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    nonnull: ClassVar[tuple[str, ...]] = ()

    @field_validator("config", "metadata", "content", check_fields=False)
    @classmethod
    def finite_json(cls, value):
        dumps(value, allow_nan=False)
        return value

    @model_validator(mode="after")
    def reject_explicit_null(self):
        for field in self.model_fields_set.intersection(self.nonnull):
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self

    def values(self, *, patch=False):
        return self.model_dump(mode="json", exclude_unset=patch)


Username = Annotated[str, StringConstraints(
    strip_whitespace=True, to_lower=True, min_length=1, max_length=40,
    pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$",
)]
Password = Annotated[str, Field(min_length=1, max_length=1024)]
Secret = Annotated[str, Field(min_length=1, max_length=1024)]


class Login(Input):
    token: Secret | None = None
    username: Username | None = None
    password: Password | None = None

    @model_validator(mode="after")
    def credentials(self):
        if self.token is not None and self.username is None and self.password is None:
            return self
        if self.token is None and self.username is not None and self.password is not None:
            return self
        raise ValueError("Supply either a token or a username and password")


class InvitePreview(Input):
    invite_token: Secret


class AcceptInvite(InvitePreview):
    mode: Literal["login", "register"] | None = None
    username: Username | None = None
    display_name: Name | None = None
    password: Password | None = None

    @model_validator(mode="after")
    def credentials(self):
        if self.username is not None and self.password is not None:
            return self
        if all(value is None for value in (
            self.mode, self.username, self.password, self.display_name,
        )):
            return self
        raise ValueError("Supply a username and password or use the current session")


Role = Literal["owner", "editor", "runner", "viewer"]
Permission = Literal["read", "runs:write", "tasks:write", "documents:write", "artifacts:write"]


class MemberPatch(Input):
    role: Role


class InviteCreate(Input):
    role: Literal["editor", "runner", "viewer"]
    expires_hours: Annotated[int, Field(strict=True, gt=0, le=8760)] = 72


class TokenCreate(Input):
    name: Name
    permissions: Annotated[list[Permission], Field(min_length=1, max_length=5)]
    expires_at: AwareDatetime | None = None


class ProjectLink(Input):
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    url: HttpUrl


ProjectLinks = Annotated[list[ProjectLink], Field(max_length=20)]


class ProjectPatch(Input):
    nonnull = ("name", "description", "external_links")
    name: Name | None = None
    description: Text | None = None
    external_links: ProjectLinks | None = None
    budget_usd: Money | None = None


class ProjectCreate(ProjectPatch):
    name: Name
    description: Text = ""
    external_links: ProjectLinks = Field(default_factory=list)


class MilestoneFields(Input):
    nonnull = ("title", "description", "deliverable")
    title: Name | None = None
    description: Text | None = None
    deliverable: Text | None = None
    start_date: calendar_date | None = None
    due_date: calendar_date | None = None

    @model_validator(mode="after")
    def ordered_dates(self):
        if self.start_date and self.due_date and self.start_date > self.due_date:
            raise ValueError("due_date must be on or after start_date")
        return self


class MilestoneCreate(MilestoneFields):
    project_id: UUID
    title: Name
    description: Text = ""
    deliverable: Text = ""


class MilestonePatch(MilestoneFields):
    version: Annotated[int, Field(strict=True, ge=1)]


class TaskFields(Input):
    nonnull = ("project_id", "title", "description", "status", "priority")
    project_id: UUID | None = None
    milestone_id: UUID | None = None
    assignee_user_id: UUID | None = None
    title: Name | None = None
    description: Text | None = None
    status: TaskStatus | None = None
    priority: Priority | None = None
    due_at: AwareDatetime | None = None
    budget_usd: Money | None = None

    def values(self, *, patch=False):
        values = super().values(patch=patch)
        if self.due_at is not None:
            values["due_at"] = self.due_at.astimezone(timezone.utc).isoformat()
        return values


class TaskPatch(TaskFields):
    version: Annotated[int, Field(strict=True, ge=1)]


class TaskClaimPatch(Input):
    version: Annotated[int, Field(strict=True, ge=1)]


class TaskTransfer(TaskClaimPatch):
    assignee_user_id: UUID


class TaskCreate(TaskFields):
    project_id: UUID
    title: Name
    description: Text = ""
    status: TaskStatus = "todo"
    priority: Priority = "p1"


class RunCreate(Input):
    project_id: UUID
    parent_run_id: UUID | None = None
    task_id: UUID | None = None
    name: Name
    total: Count | None = None
    config: dict[str, JsonValue] = Field(default_factory=dict)


class Heartbeat(Input):
    nonnull = ("completed", "cost_usd", "cost_cny", "input_tokens", "output_tokens")
    stage: Name | None = None
    completed: Count | None = None
    total: Count | None = None
    cost_usd: Money | None = None
    cost_cny: Money | None = None
    cny_usd_rate: ExchangeRate | None = None
    input_tokens: Count | None = None
    output_tokens: Count | None = None


class RunPatch(Heartbeat):
    nonnull = Heartbeat.nonnull + ("status",)
    status: RunStatus | None = None
    error: Text | None = None


class Record(Input):
    sample_id: Annotated[str, Field(min_length=1, max_length=300)]
    y_true: Bit | None = None
    y_pred: Bit | None = None
    score: Probability | None = None
    native_score: FiniteFloat | None = None
    weight: Money | None = None
    metadata: JsonValue = None


class RecordBatch(Input):
    records: Annotated[list[Record], Field(max_length=1000)]


class Metric(Input):
    name: Name
    step: Count
    value: FiniteFloat


class MetricBatch(Input):
    metrics: Annotated[list[Metric], Field(max_length=1000)]


class DocumentCreate(Input):
    project_id: UUID
    title: Name
    kind: Kind
    content: JsonValue = None


class DocumentPut(Input):
    nonnull = ("title",)
    title: Name | None = None
    content: JsonValue
    version: Count


class DocumentRestore(Input):
    source_version: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
    version: Count


class DocumentArchive(Input):
    archived: bool
    version: Count


ReadingStatus = Literal["unread", "reading", "read"]
ReferenceURL = HttpUrl | Literal[""]
PublicationYear = Annotated[int, Field(strict=True, ge=1, le=9999)]


class ReferenceCreate(Input):
    project_id: UUID
    title: Name
    authors: Text = ""
    year: PublicationYear | None = None
    venue: Text = ""
    url: ReferenceURL = ""
    doi: Text = ""
    notes: Text = ""
    reading_status: ReadingStatus = "unread"


class ReferencePut(Input):
    nonnull = ("title", "authors", "venue", "url", "doi", "notes", "reading_status")
    version: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
    title: Name | None = None
    authors: Text | None = None
    year: PublicationYear | None = None
    venue: Text | None = None
    url: ReferenceURL | None = None
    doi: Text | None = None
    notes: Text | None = None
    reading_status: ReadingStatus | None = None


ExpenseCategory = Literal["compute", "api", "storage", "other"]
ExpenseDate = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]


class ExpenseFields(Input):
    @field_validator("date", check_fields=False)
    @classmethod
    def valid_date(cls, value):
        if value is not None:
            calendar_date.fromisoformat(value)
        return value

    @model_validator(mode="after")
    def exclusive_amount_fields(self):
        if {"amount", "amount_usd"} <= self.model_fields_set:
            raise ValueError("Supply amount or legacy amount_usd, exclusively")
        if "amount_usd" in self.model_fields_set and self.currency not in (None, "USD"):
            raise ValueError("Legacy amount_usd requires USD currency")
        if self.currency == "USD" and self.usd_rate not in (None, 1):
            raise ValueError("USD currency uses an exchange rate of 1")
        return self


class ExpensePut(ExpenseFields):
    nonnull = ("title", "category", "amount_usd", "amount", "currency", "date", "note")
    version: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
    title: Name | None = None
    category: ExpenseCategory | None = None
    amount_usd: Money | None = None
    amount: Money | None = None
    currency: Literal["USD", "CNY"] | None = None
    usd_rate: ExchangeRate | None = None
    date: ExpenseDate | None = None
    note: Text | None = None


class ExpenseCreate(ExpenseFields):
    nonnull = ("amount", "amount_usd")
    project_id: UUID
    title: Name
    category: ExpenseCategory = "other"
    amount_usd: Money | None = None
    amount: Money | None = None
    currency: Literal["USD", "CNY"] = "USD"
    usd_rate: ExchangeRate | None = None
    date: ExpenseDate
    note: Text = ""

    @model_validator(mode="after")
    def amount_required(self):
        if self.amount is None and self.amount_usd is None:
            raise ValueError("An amount is required")
        return self
