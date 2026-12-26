from math import isfinite
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator, BaseModel, ConfigDict, Field, JsonValue, StrictBool, StrictFloat,
    StrictInt, StrictStr, StringConstraints, model_validator,
)

from .schemas import Input, Name, Text

def finite_number(value):
    try:
        finite = isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        raise ValueError('Numbers must fit the finite double precision range')
    return value


Number = Annotated[StrictInt | StrictFloat, AfterValidator(finite_number)]
MetricName = Annotated[str, StringConstraints(min_length=1, max_length=300)]
Cell = Number | StrictStr | StrictBool | None
ResultKind = Literal['metrics', 'table', 'chart', 'text', 'image', 'file']
Revision = Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]


class MetricsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    values: dict[MetricName, Number | None]
    units: dict[MetricName, str] = Field(default_factory=dict)
    directions: dict[MetricName, Literal['maximize', 'minimize', 'none']] = Field(default_factory=dict)

    @model_validator(mode='after')
    def known_names(self):
        if (self.units.keys() | self.directions.keys()) - self.values.keys():
            raise ValueError('Units and directions must reference metric names in values')
        return self


class Column(Input):
    key: Name
    label: Name | None = None
    type: Literal['number', 'string', 'boolean']


class TablePayload(Input):
    columns: Annotated[list[Column], Field(min_length=1, max_length=100)]
    rows: Annotated[list[dict[str, Cell]], Field(max_length=10000)]

    @model_validator(mode='after')
    def valid_cells(self):
        columns = {column.key: column.type for column in self.columns}
        if len(columns) != len(self.columns):
            raise ValueError('Table column keys must be unique')
        if len(self.rows) * len(columns) > 250000:
            raise ValueError('Table exceeds 250000 cells')
        types = {'number': (int, float), 'string': (str,), 'boolean': (bool,)}
        for index, row in enumerate(self.rows):
            if row.keys() - columns.keys():
                raise ValueError(f'Row {index + 1} contains unknown columns')
            for key, kind in columns.items():
                value = row.setdefault(key, None)
                if value is not None and type(value) not in types[kind]:
                    raise ValueError(f'Row {index + 1}, column {key} requires {kind}')
        return self


class Point(Input):
    x: Number | StrictStr
    y: Number | None


class Series(Input):
    name: Name
    points: Annotated[list[Point], Field(max_length=20000)]


class ChartPayload(Input):
    chart_type: Literal['line', 'bar', 'scatter']
    x_label: str = ''
    y_label: str = ''
    series: Annotated[list[Series], Field(min_length=1, max_length=20)]

    @model_validator(mode='after')
    def point_limit(self):
        if sum(len(series.points) for series in self.series) > 20000:
            raise ValueError('Chart exceeds 20000 points')
        return self


class TextPayload(Input):
    text: Text
    format: Literal['plain', 'markdown'] = 'plain'


class ArtifactPayload(Input):
    artifact_id: UUID
    caption: Text = ''


PAYLOAD_TYPES = {
    'metrics': MetricsPayload, 'table': TablePayload, 'chart': ChartPayload,
    'text': TextPayload, 'image': ArtifactPayload, 'file': ArtifactPayload,
}


class ResultPatch(Input):
    nonnull = ('title',)
    expected_revision: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
    title: Name | None = None
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


class ResultPublish(Input):
    key: Name
    title: Name
    kind: ResultKind
    payload: dict[str, JsonValue]
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    expected_revision: Revision | None = None

    @model_validator(mode='after')
    def validate_result(self):
        if self.key == 'summary' or self.key.startswith('metric:'):
            raise ValueError('Result key is reserved for automatic results')
        self.payload = PAYLOAD_TYPES[self.kind].model_validate(self.payload).model_dump(mode='json')
        return self


class Aggregation(Input):
    column: Name
    op: Literal['count', 'mean', 'std', 'min', 'max', 'sum', 'median', 'rate', 'ci95_low', 'ci95_high']
    alias: Name = Field(alias='as')


class AggregateRequest(Input):
    revision: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
    key: Name
    title: Name
    group_by: Annotated[list[Name], Field(max_length=100)] = Field(default_factory=list)
    aggregations: Annotated[list[Aggregation], Field(min_length=1, max_length=100)]
    expected_revision: Revision | None = None
