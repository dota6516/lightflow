import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from lightflow import schema as native
from lightflow.extensions.contracts import (
    Checkpoint, DefinitionHandle, Diagnostic, DiagnosticEnvelope, ErrorCode,
    ExecutionContext, Manifest, OutcomeKind, RunOutcome,
)
from lightflow.extensions.errors import ContractError
from lightflow.extensions.contracts.plan import WorkflowPlanV1
from lightflow.extensions.manifest import load_manifest, parse_manifest
from lightflow.extensions.schemas import parse_document, validate_schema, validate_value

FIXTURES = Path(__file__).parent / "extensions" / "fixtures"
HAS_YAML = importlib.util.find_spec("yaml") is not None
HAS_JSONSCHEMA = importlib.util.find_spec("jsonschema") is not None


@unittest.skipUnless(HAS_YAML and HAS_JSONSCHEMA, "Manifest fixture needs PyYAML and jsonschema")
class ManifestTest(unittest.TestCase):

  def setUp(self):
    self.path = FIXTURES / "manifest-v1.yaml"
    self.raw = parse_document(self.path.read_bytes(), "yaml")

  def assert_invalid(self, raw, path, code=ErrorCode.SCHEMA_INVALID):
    with self.assertRaises(ContractError) as error:
      parse_manifest(json.dumps(raw), "json")
    self.assertEqual(error.exception.diagnostic.json_pointer, path)
    self.assertEqual(error.exception.diagnostic.code, code)
    return error.exception

  def test_native_dispatch_matches_upstream_in_all_formats(self):
    samples = (
        ("yaml", "name: plain\nstages: [{name: review, operator_action: {}}]"),
        ("json", '{"name": "plain","stages":[{"name":"review","operator_action":{}}]}'),
        ("textproto", 'name: "plain" stages { name: "review" operator_action {} }'),
    )
    for fmt, content in samples:
      with self.subTest(fmt=fmt):
        result = parse_manifest(content, fmt)
        self.assertIsInstance(result, native.Lightflow)
        self.assertEqual(native.parse_lightflow_text(content, fmt), result)
    root = Path(__file__).resolve().parents[1] / "examples"
    for path in root.glob("**/lightflow.yaml"):
      self.assertEqual(load_manifest(path), native.load_lightflow(str(path)), path)

  def test_native_rejects_extension_fields_without_opt_in(self):
    self.raw.pop("extension_version")
    self.assert_invalid(self.raw, "/input_schema")
    with self.assertRaises(ValueError):
      native.load_lightflow(str(self.path))

  def test_version_is_exactly_integer_one(self):
    for version in (None, True, 1.0, "1", 0, 2, []):
      with self.subTest(version=version):
        self.raw["extension_version"] = version
        self.assert_invalid(self.raw, "/extension_version")

  def test_pure_parse_compiles_static_and_dynamic_nodes(self):
    with tempfile.TemporaryDirectory() as tmp:
      directory = Path(tmp)
      marker = directory / "imported"
      (directory / "lf004_contract_sentinel.py").write_text(
          "from pathlib import Path\n"
          f"Path({str(marker)!r}).touch()\n"
          "def collect(): raise RuntimeError('must never be executed')\n",
          encoding="utf-8",
      )
      with mock.patch.object(sys, "path", [tmp, *sys.path]):
        self.assertIsNotNone(importlib.util.find_spec("lf004_contract_sentinel"))
        manifest = load_manifest(self.path)
        from_json = parse_manifest(json.dumps(self.raw), "json")
        self.assertFalse(marker.exists())
        self.assertNotIn("lf004_contract_sentinel", sys.modules)
    self.assertIsInstance(manifest, Manifest)
    self.assertEqual(manifest, from_json)
    self.assertEqual(manifest.execution_order, ("prepare", "requirements", "review", "execute"))
    self.assertEqual(manifest.stages[1].workflow_action.workflow.version, "1.0.0")
    self.assertEqual(manifest.stages[1].workflow_action.input_mapping["project_id"].key, "project_id")
    self.assertEqual(manifest.stages[2].review.scope, "review_requirements")
    self.assertEqual(manifest.stages[3].workflow_action.workflow_ref.stage, "prepare")
    self.assertEqual(dict(manifest.stages[3].workflow_action.input_mapping), {})
    self.assertEqual(manifest.to_dict(), self.raw)
    manifest.to_dict()["stages"].clear()
    self.assertEqual(len(manifest.to_dict()["stages"]), 4)

  def test_unknown_fields_have_precise_pointers(self):
    with self.assertRaises(ContractError) as error:
      load_manifest(FIXTURES / "manifest-v1-unknown.json")
    self.assertEqual(error.exception.diagnostic.json_pointer,
                     "/stages/0/workflow_action/input_mappings")
    self.raw["stages"][0]["python_action"] = {"action_id": "collect", "a~/b": 1}
    self.assert_invalid(self.raw, "/stages/0/python_action/a~0~1b")

  def test_mixed_actions_and_review_without_gate_are_rejected(self):
    self.raw["stages"][1]["operator_action"] = {}
    self.assert_invalid(self.raw, "/stages/1/workflow_action")
    self.raw["stages"][1].pop("operator_action")
    self.raw["stages"][1]["x_review"] = {"role": "agent"}
    self.assert_invalid(self.raw, "/stages/1/x_review")

  def test_workflow_target_exclusivity_and_exact_versions(self):
    action = self.raw["stages"][1]["workflow_action"]
    workflow = action.pop("workflow")
    self.assert_invalid(self.raw, "/stages/1/workflow_action")
    action["workflow"] = workflow
    action["workflow_ref"] = {"from": "stage_output", "stage": "prepare", "key": "handle"}
    self.assert_invalid(self.raw, "/stages/1/workflow_action")
    action.pop("workflow_ref")
    for version in ("latest", "^1.0.0", "1.*", "https://example.invalid/a", "../x"):
      with self.subTest(version=version):
        workflow["version"] = version
        self.assert_invalid(self.raw, "/stages/1/workflow_action/workflow/version")

  def test_workflow_ref_has_only_upstream_stage_binding_shape(self):
    action = self.raw["stages"][3]["workflow_action"]
    path = "/stages/3/workflow_action/workflow_ref"
    action["workflow_ref"] = "https://example.invalid/handle"
    self.assert_invalid(self.raw, path, ErrorCode.BINDING_INVALID)
    action["workflow_ref"] = {"from": "literal", "value": "def"}
    self.assert_invalid(self.raw, path + "/from", ErrorCode.BINDING_INVALID)
    action["workflow_ref"] = {"from": "stage_output", "stage": "execute", "key": "def"}
    self.assert_invalid(self.raw, path + "/stage", ErrorCode.BINDING_INVALID)

  def test_binding_sources_and_paths(self):
    workflow = self.raw["stages"][1]["workflow_action"]
    workflow["input_mapping"]["project_id"]["key"] = "nested.project_id"
    self.assert_invalid(self.raw, "/stages/1/workflow_action/input_mapping/project_id/key",
                        ErrorCode.BINDING_INVALID)
    workflow["input_mapping"]["project_id"]["key"] = "project_id"
    workflow["output_mapping"]["requirements_ref"] = {"from": "input", "key": "project_id"}
    self.assert_invalid(self.raw, "/stages/1/workflow_action/output_mapping/requirements_ref/from",
                        ErrorCode.BINDING_INVALID)

  def test_upstream_compiler_enforces_dependencies_and_expressions(self):
    self.raw["stages"][0]["run_after"] = ["missing"]
    self.assert_invalid(self.raw, "/stages/0/run_after", ErrorCode.COMPILE_FAILED)
    self.raw["stages"][0]["run_after"] = ["execute"]
    self.assert_invalid(self.raw, "/stages", ErrorCode.GRAPH_CYCLE)
    self.raw["stages"][0].pop("run_after")
    self.raw["stages"][1]["run_if"] = "payload.outputs.execute.value == 1"
    self.assert_invalid(self.raw, "/stages/1/run_if", ErrorCode.COMPILE_FAILED)

  def test_manifest_graph_limits(self):
    stages = self.raw["stages"]
    self.raw["stages"] = [{"name": f"s{i}", "operator_action": {}} for i in range(101)]
    self.assert_invalid(self.raw, "/stages", ErrorCode.RESOURCE_LIMIT)
    self.raw["stages"] = stages + [
        {"name": f"s{i}", "run_after": ["prepare"] * 100, "operator_action": {}}
        for i in range(6)
    ]
    self.assert_invalid(self.raw, "/stages", ErrorCode.RESOURCE_LIMIT)

  def test_number_coercion_cannot_hide_nonfinite_policy_values(self):
    for value in ("NaN", "+Infinity", "1e999"):
      with self.subTest(value=value):
        self.raw["stages"][0]["retry_policy"] = {"backoff_multiplier": value}
        self.assert_invalid(self.raw, "/stages/0/retry_policy/backoff_multiplier")


class SafeDocumentTest(unittest.TestCase):

  def test_lexical_and_nested_limits(self):
    cases = (
        ('{"items":[{"a":1,"a":2}]}', "json", "/items/0/a", ErrorCode.SCHEMA_INVALID),
        ("items: [{a: 1, a: 2}]", "yaml", "/items/0/a", ErrorCode.SCHEMA_INVALID),
        ("a: &self [*self]", "yaml", "", ErrorCode.SCHEMA_INVALID),
        ("a: !!python/object:module.Class {}", "yaml", "/a", ErrorCode.SCHEMA_INVALID),
        ("a: {<<: {x: 1}}", "yaml", "/a", ErrorCode.SCHEMA_INVALID),
        ('{"a": 1e999}', "json", "/a", ErrorCode.SCHEMA_INVALID),
        ('{"a": NaN}', "json", "/a", ErrorCode.SCHEMA_INVALID),
        ("a: .inf", "yaml", "/a", ErrorCode.SCHEMA_INVALID),
        (b"a: \x00", "yaml", "", ErrorCode.SCHEMA_INVALID),
        ('{"a": "\\ud800"}', "json", "/a", ErrorCode.SCHEMA_INVALID),
        ("a: yes\n---\nb: no", "yaml", "", ErrorCode.SCHEMA_INVALID),
        ("[" * 70 + "0" + "]" * 70, "yaml", "", ErrorCode.RESOURCE_LIMIT),
        ("[" * 70 + "0" + "]" * 70, "json", "/0" * 65, ErrorCode.RESOURCE_LIMIT),
        (b"a" * (1024 * 1024 + 1), "yaml", "", ErrorCode.RESOURCE_LIMIT),
        (b"\xff", "json", "", ErrorCode.SCHEMA_INVALID),
    )
    for content, fmt, path, code in cases:
      with self.subTest(fmt=fmt, length=len(content), prefix=content[:20]):
        if fmt == "yaml" and not HAS_YAML:
          self.skipTest("YAML document checks need PyYAML")
        with self.assertRaises(ContractError) as error:
          parse_document(content, fmt)
        self.assertEqual(error.exception.diagnostic.json_pointer, path)
        self.assertEqual(error.exception.diagnostic.code, code)

  @unittest.skipUnless(HAS_YAML, "YAML document checks need PyYAML")
  def test_yaml_preserves_json_data_types(self):
    self.assertEqual(parse_document("x: {a: true, b: null, c: '1.0'}", "yaml"),
                     {"x": {"a": True, "b": None, "c": "1.0"}})
    self.assertEqual(parse_manifest("# native comment"), native.Lightflow())

  def test_unversioned_json_and_empty_file(self):
    self.assertEqual(parse_manifest(""), native.Lightflow())
    self.assertEqual(parse_manifest('{"name":"plain"}'), native.Lightflow(name="plain"))

  def test_file_size_is_bounded(self):
    with tempfile.NamedTemporaryFile(suffix=".json") as f:
      f.truncate(1024 * 1024 + 1)
      with self.assertRaises(ContractError) as error:
        load_manifest(f.name)
    self.assertEqual(error.exception.diagnostic.code, ErrorCode.RESOURCE_LIMIT)

  def test_missing_extension_dependencies_fail_closed(self):
    manifest = json.dumps({
        "extension_version": 1,
        "name": "x",
        "stages": [{"name": "gate", "operator_action": {"instructions": "'Review'"}}],
    })
    with mock.patch.dict(sys.modules, {"jsonschema": None}), mock.patch(
        "lightflow.extensions.schemas.document.yaml", None
    ):
      self.assertEqual(parse_manifest(manifest).execution_order, ("gate",))
      with self.assertRaisesRegex(ContractError, "PyYAML is required"):
        parse_manifest("extension_version: 1", "yaml")
      with self.assertRaisesRegex(ContractError, "jsonschema is required"):
        validate_schema({"type": "object"})


@unittest.skipUnless(HAS_JSONSCHEMA, "Restricted schema checks need jsonschema")
class RestrictedSchemaTest(unittest.TestCase):

  def test_schema_subset_and_validation(self):
    contract = {
        "type": "object",
        "properties": {
            "names": {"type": "array", "minItems": 1, "maxItems": 2,
                      "items": {"type": "string", "minLength": 1, "maxLength": 5,
                                "enum": ["ok", "yes"]}},
            "count": {"type": "integer", "minimum": 0, "maximum": 3},
            "flag": {"type": "boolean"},
            "ratio": {"type": "number"},
            "empty": {"type": "null"},
        },
        "required": ["names", "count"],
        "additionalProperties": False,
    }
    validate_schema(contract)
    validate_value({"names": ["ok"], "count": 1.0, "flag": False,
                    "ratio": 0.5, "empty": None}, contract)
    for item, path in (
        ({"names": ["ok"]}, "/count"),
        ({"names": ["bad"], "count": 1}, "/names/0"),
        ({"names": ["ok"], "count": True}, "/count"),
        ({"names": [], "count": 1}, "/names"),
        ({"names": ["ok"], "count": 4}, "/count"),
        ({"names": ["ok"], "count": 1, "secret": 1}, "/secret"),
    ):
      with self.subTest(item=item):
        with self.assertRaises(ContractError) as error:
          validate_value(item, contract)
        self.assertEqual(error.exception.diagnostic.json_pointer, path)

  def test_references_and_unapproved_keywords_are_rejected(self):
    for keyword in ("$ref", "$dynamicRef", "$id", "pattern", "allOf",
                    "oneOf", "if", "format", "unevaluatedProperties"):
      with self.subTest(keyword=keyword):
        with self.assertRaises(ContractError) as error:
          validate_schema({"type": "object", "properties": {
              "item": {"type": "string", keyword: "https://example.invalid/schema"},
          }}, path="/input_schema")
        self.assertEqual(error.exception.diagnostic.json_pointer,
                         f"/input_schema/properties/item/{keyword}")

  def test_schema_limits_and_wrong_keyword_types(self):
    deep = {"type": "string"}
    for _ in range(16):
      deep = {"type": "object", "properties": {"child": deep}}
    for contract, code in (
        (deep, ErrorCode.RESOURCE_LIMIT),
        ({"type": "object", "enum": list(range(129))}, ErrorCode.RESOURCE_LIMIT),
        ({"type": "object", "properties": {"a" * 65536: {"type": "string"}}},
         ErrorCode.RESOURCE_LIMIT),
        ({"type": ["object"]}, ErrorCode.SCHEMA_INVALID),
        ({"type": "object", "additionalProperties": {}}, ErrorCode.SCHEMA_INVALID),
        ({"type": "object", "properties": {"item": {"type": "string", "minLength": -1}}},
         ErrorCode.SCHEMA_INVALID),
        ({"type": "object", "required": ["a", "a"]}, ErrorCode.SCHEMA_INVALID),
    ):
      with self.subTest(code=code):
        with self.assertRaises(ContractError) as error:
          validate_schema(contract)
        self.assertEqual(error.exception.diagnostic.code, code)

  @unittest.skipUnless(HAS_YAML, "Manifest fixture needs PyYAML")
  def test_gate_schema_is_checked_even_when_encoded_as_json_string(self):
    path = FIXTURES / "manifest-v1.yaml"
    raw = parse_document(path.read_bytes(), "yaml")
    raw["stages"][2]["operator_action"]["json_schema"] = (
        '{"type":"object","$ref":"https://example.invalid/schema"}'
    )
    with self.assertRaises(ContractError) as error:
      parse_manifest(json.dumps(raw))
    self.assertEqual(error.exception.diagnostic.json_pointer,
                     "/stages/2/operator_action/json_schema/$ref")

  def test_sensitive_values_are_excluded_from_diagnostics(self):
    contract = {"type": "object", "properties": {"token": {"type": "integer"}}}
    with self.assertRaises(ContractError) as error:
      validate_value({"token": "example-sensitive-value"}, contract,
                     path="/output", code=ErrorCode.OUTPUT_INVALID)
    diagnostic = error.exception.diagnostic.to_dict()
    self.assertEqual(diagnostic["code"], "LF_OUTPUT_INVALID")
    self.assertEqual(diagnostic["json_pointer"], "/output/token")
    self.assertNotIn("example-sensitive-value", json.dumps(diagnostic))


class PublicContractsTest(unittest.TestCase):

  def test_workflow_plan_v1_declares_public_fields(self):
    self.assertEqual(WorkflowPlanV1.__required_keys__, {
        "schema_version", "plan_id", "goal", "input_schema", "output_schema",
        "tasks", "outputs",
    })

  def test_definition_handle_is_versioned_and_cannot_carry_a_locator(self):
    digest = "sha256:" + "a" * 64
    data = dict(handle_version=1, definition_id="reqs", definition_digest=digest,
                manifest_digest=digest, registry_digest=digest,
                policy_digest=digest, compiler_version="1.0.0")
    handle = DefinitionHandle.from_dict(data)
    self.assertEqual(handle.to_dict(), data)
    for update, path in (({"uri": "https://example.invalid"}, "/uri"),
                         ({"handle_version": True}, "/handle_version"),
                         ({"definition_id": "../../a"}, "/definition_id"),
                         ({"manifest_digest": "abcd"}, "/manifest_digest")):
      with self.subTest(update=update):
        with self.assertRaises(ContractError) as error:
          DefinitionHandle.from_dict({**data, **update})
        self.assertEqual(error.exception.diagnostic.json_pointer, path)

  def test_outcomes_have_exclusive_payloads_and_diagnostics_are_serializable(self):
    checkpoint = Checkpoint("cp", "root", "child", "review",
                            ("root", "call", "child", "review"), 7, "human",
                            "sha256:" + "a" * 64, "Review", {"type": "object"},
                            "review", ("APPROVE", "REJECT"))
    common = dict(instance_id="child", state_revision=7, native_state_ref="passport")
    waiting = RunOutcome(OutcomeKind.WAITING, **common, checkpoint=checkpoint)
    self.assertEqual(waiting.checkpoint, checkpoint)
    complete = RunOutcome(OutcomeKind.COMPLETED, **common, outputs={})
    self.assertEqual(complete.outputs, {})
    diagnostic = Diagnostic(ErrorCode.EFFECT_UNKNOWN, "Needs reconciliation.",
                            root_id="root", instance_id="child", stage_id="review")
    for kind, fields in (
        (OutcomeKind.WAITING, {"checkpoint": checkpoint, "outputs": {}}),
        (OutcomeKind.FAILED, {"outputs": {"unsafe": 1}}),
        (OutcomeKind.COMPLETED, {}),
        (OutcomeKind.ABORTED, {"error": diagnostic}),
        (OutcomeKind.NEEDS_RECONCILIATION, {}),
    ):
      with self.subTest(kind=kind), self.assertRaises(ValueError):
        RunOutcome(kind, **common, **fields)
    envelope = DiagnosticEnvelope("resume", "NEEDS_RECONCILIATION", root_id="root",
                                  diagnostics=(diagnostic,))
    self.assertEqual(json.loads(json.dumps(envelope.to_dict()))["diagnostics"][0], {
        "code": "LF_EFFECT_UNKNOWN", "message": "Needs reconciliation.",
        "severity": "error", "retriable": False, "root_id": "root",
        "instance_id": "child", "stage_id": "review",
    })
    self.assertEqual(ExecutionContext().permissions, frozenset())
