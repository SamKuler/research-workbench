from datetime import date as calendar_date, timezone
from json import dumps
from typing import Annotated, ClassVar, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, FiniteFloat, JsonValue
from pydantic import HttpUrl, StrictBool, StringConstraints, field_validator, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Text = Annotated[str, Field(max_length=100000)]
Count = Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]
Money = Annotated[FiniteFloat, Field(ge=0, le=1e15)]
ExchangeRate = Annotated[FiniteFloat, Field(gt=0, le=1e15)]
UnitSize = Annotated[FiniteFloat, Field(ge=1e-12, le=1e15)]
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
    personal: StrictBool = False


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


def _reject_duplicate_trimmed_keys(value):
    if isinstance(value, dict):
        seen = set()
        for key in value:
            if isinstance(key, str):
                trimmed = key.strip()
                if trimmed in seen:
                    raise ValueError(f"Duplicate metric key: {trimmed}")
                seen.add(trimmed)
    return value


MetricMap = Annotated[dict[Label, Money], BeforeValidator(_reject_duplicate_trimmed_keys), Field(max_length=30)]


class BudgetItem(Input):
    component: Label
    resource: Label
    limits: MetricMap = Field(default_factory=dict)
    budget_usd: Money | None = None


class UsageItem(Input):
    component: Label
    resource: Label
    metrics: MetricMap = Field(default_factory=dict)
    cost_usd: Money | None = None
    cost_source: Literal["reported", "estimated"] | None = None


class PricingRate(Input):
    metric: Label
    unit_size: UnitSize = 1.0
    usd_per_unit: Money


class PricingItem(Input):
    resource: Label
    rates: Annotated[list[PricingRate], Field(min_length=1, max_length=30)]

    @model_validator(mode="after")
    def unique_metrics(self):
        seen = set()
        for rate in self.rates:
            if rate.metric in seen:
                raise ValueError(f"Duplicate pricing metric: {rate.metric}")
            seen.add(rate.metric)
        return self


PricingItemList = Annotated[list[PricingItem], Field(max_length=200)]


class PricingPut(Input):
    items: PricingItemList
    expected_items: PricingItemList | None = None

    @model_validator(mode="after")
    def unique_resources(self):
        seen = set()
        for item in self.items:
            if item.resource in seen:
                raise ValueError(f"Duplicate pricing resource: {item.resource}")
            seen.add(item.resource)
        return self


class TaskFields(Input):
    nonnull = ("project_id", "title", "description", "agent_instructions", "status", "priority")
    project_id: UUID | None = None
    milestone_id: UUID | None = None
    assignee_user_id: UUID | None = None
    title: Name | None = None
    description: Text | None = None
    agent_instructions: Text | None = None
    status: TaskStatus | None = None
    priority: Priority | None = None
    due_at: AwareDatetime | None = None
    budget_usd: Money | None = None
    budget_breakdown: Annotated[list[BudgetItem], Field(max_length=200)] | None = None

    @model_validator(mode="after")
    def unique_budget_items(self):
        if self.budget_breakdown is not None:
            seen = set()
            for item in self.budget_breakdown:
                key = (item.component, item.resource)
                if key in seen:
                    raise ValueError(f"Duplicate budget breakdown item: {item.component}/{item.resource}")
                seen.add(key)
        return self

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
    agent_instructions: Text = ""
    status: TaskStatus = "todo"
    priority: Priority = "p1"


class RunCreate(Input):
    experiment_id: UUID | None = None
    project_id: UUID
    parent_run_id: UUID | None = None
    task_id: UUID | None = None
    task_version: Annotated[int, Field(strict=True, ge=1)] | None = None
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
    usage_breakdown: Annotated[list[UsageItem], Field(max_length=200)] | None = None

    @model_validator(mode="after")
    def unique_usage_items(self):
        if self.usage_breakdown is not None:
            seen = set()
            for item in self.usage_breakdown:
                key = (item.component, item.resource)
                if key in seen:
                    raise ValueError(f"Duplicate usage breakdown item: {item.component}/{item.resource}")
                seen.add(key)
        return self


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


class DocumentPatch(Input):
    title: Name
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


class NewExperimentTask(Input):
    title: Name
    agent_instructions: Text = ""


class LinkedTaskInstructions(Input):
    version: Annotated[int, Field(strict=True, ge=1)]
    agent_instructions: Text


class ExperimentFields(Input):
    nonnull = ("title", "description", "config", "target_runs")
    title: Name | None = None
    description: Text | None = None
    config: dict[str, JsonValue] | None = None
    task_id: UUID | None = None
    task_edit: NewExperimentTask | LinkedTaskInstructions | None = Field(default=None, exclude=True)
    milestone_id: UUID | None = None
    budget_usd: Money | None = None
    budget_cny: Money | None = None
    target_runs: Annotated[int, Field(strict=True, ge=1, le=1000000)] | None = None
    due_at: AwareDatetime | None = None

    @field_validator("due_at")
    @classmethod
    def utc_due_at(cls, value):
        return value.astimezone(timezone.utc) if value else None

    @model_validator(mode="after")
    def check_task_edit(self):
        if isinstance(self.task_edit, NewExperimentTask) and self.task_id is not None:
            raise ValueError("Choose an existing task or create a new one")
        if isinstance(self.task_edit, LinkedTaskInstructions) and self.task_id is None:
            raise ValueError("Editing instructions requires a task_id")
        return self


class ExperimentCreate(ExperimentFields):
    project_id: UUID
    parent_id: UUID | None = None
    title: Name
    description: Text = ""
    config: dict[str, JsonValue] = Field(default_factory=dict)
    target_runs: Annotated[int, Field(strict=True, ge=1, le=1000000)] = 1


class ExperimentPatch(ExperimentFields):
    version: Annotated[int, Field(strict=True, ge=1)]


class RunExperiment(Input):
    experiment_id: UUID | None
