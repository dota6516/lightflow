"""WorkflowPlan IR v1 wire contract shared with the planning layer.

This module declares the shape. Plan parsing, normalization and semantic
validation are performed by the planning layer.
"""

from typing import Any, Literal, TypedDict


LiteralBinding = TypedDict("LiteralBinding", {"from": Literal["literal"], "value": Any})
InputBinding = TypedDict("InputBinding", {"from": Literal["input"], "key": str})
StageOutputBinding = TypedDict(
    "StageOutputBinding", {"from": Literal["stage_output"], "stage": str, "key": str}
)
PlanBinding = LiteralBinding | InputBinding | StageOutputBinding


class CapabilityReference(TypedDict):
  id: str
  version: str


class PlanTask(TypedDict):
  id: str
  capability: CapabilityReference
  depends_on: list[str]
  inputs: dict[str, PlanBinding]


class WorkflowPlanV1(TypedDict):
  schema_version: Literal[1]
  plan_id: str
  goal: str
  input_schema: dict[str, Any]
  tasks: list[PlanTask]
  output_schema: dict[str, Any]
  outputs: dict[str, PlanBinding]
